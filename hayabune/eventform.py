"""New-event form: title, time, guests, place, Meet link, and "find a time"
from Google's free/busy for you and your guests."""
import re
from datetime import date, datetime, time, timedelta
from email.utils import getaddresses

from gi.repository import Gdk, GLib, Gtk

from .recipients import RecipientEntry
from .widgets import Fieldset, FreeingWindow, button, hbox, label, vbox

DAY_FROM, DAY_TO = 7, 19          # hours the availability strip shows
WORK_FROM, WORK_TO = 8, 18        # hours "find a time" proposes slots in


def parse_time(text):
    t = text.strip().lower().replace(".", ":")
    m = re.fullmatch(r"(\d{1,2})(?::?(\d{2}))?\s*(am|pm)?", t)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if m.group(3) == "pm" and h < 12:
        h += 12
    if m.group(3) == "am" and h == 12:
        h = 0
    return time(h, mi) if h < 24 and mi < 60 else None


def free_slot(busy_lists, day, minutes, not_before):
    """First gap of `minutes` on `day` within working hours that nobody is busy in."""
    tz = datetime.now().astimezone().tzinfo
    start = datetime.combine(day, time(WORK_FROM), tz)
    end = datetime.combine(day, time(WORK_TO), tz)
    if not_before > start:
        q = 15  # round up to the next quarter hour
        start = not_before + timedelta(minutes=(q - not_before.minute % q) % q)
        start = start.replace(second=0, microsecond=0)
    blocks = sorted(b for lst in busy_lists for b in lst)
    t = start
    for b0, b1 in blocks:
        if b1 <= t:
            continue
        if b0 - t >= timedelta(minutes=minutes):
            break
        t = max(t, b1)
    return t if t + timedelta(minutes=minutes) <= end else None


class EventForm(FreeingWindow):
    """New event, or with event= an existing one to change."""

    def __init__(self, win, page, when=None, event=None):
        super().__init__(transient_for=win, title="Hayabune · " + ("edit event" if event else "new event"))
        self.win, self.page = win, page
        self.event = event
        self.span_days = 0      # a timed event that ends on a later day
        self.allday_days = 1    # an all-day event's length
        self.set_default_size(720, 720)
        bar = Gtk.HeaderBar()
        bar.set_title_widget(label("EDIT EVENT" if event else "NEW EVENT", "view-title"))
        self.set_titlebar(bar)
        now = datetime.now().astimezone()
        if when is None:
            when = (now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
        self.day = when.date()
        self.busy, self.hidden, self.people = {}, [], []

        root = vbox(12, cls="compose")
        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        r = 0

        def row(name, widget, extra=None):
            nonlocal r
            grid.attach(label(name, "field-label"), 0, r, 1, 1)
            widget.set_hexpand(True)
            if extra:
                grid.attach(widget, 1, r, 1, 1)
                grid.attach(extra, 2, r, 1, 1)
            else:
                grid.attach(widget, 1, r, 2, 1)
            r += 1
        self.title = Gtk.Entry(placeholder_text="what's happening")
        row("title", self.title)

        self.cals = [c for c in page.cals if c.writable] or page.cals
        names = [c.name for c in self.cals]
        self.cal_dd = Gtk.DropDown.new_from_strings(names or ["primary"])
        prim = next((i for i, c in enumerate(self.cals) if c.primary), 0)
        self.cal_dd.set_selected(prim)
        row("calendar", self.cal_dd)

        self.date_btn = Gtk.MenuButton()
        self.date_btn.add_css_class("outlined")
        cal = Gtk.Calendar()
        cal.select_day(GLib.DateTime.new_local(self.day.year, self.day.month, self.day.day, 0, 0, 0))
        cal.connect("day-selected", self._picked_day)
        pop = Gtk.Popover()
        pop.set_child(cal)
        self.date_btn.set_popover(pop)
        self.start = Gtk.Entry(text=f"{when:%H:%M}", width_chars=6, max_width_chars=6)
        self.end = Gtk.Entry(text=f"{when + timedelta(hours=1):%H:%M}", width_chars=6, max_width_chars=6)
        self.start.connect("changed", lambda *_: self._draw_strip())
        self.end.connect("changed", lambda *_: self._draw_strip())
        self.allday = Gtk.CheckButton(label="all day")
        self.allday.connect("toggled", lambda b: (self.start.set_sensitive(not b.get_active()),
                                                  self.end.set_sensitive(not b.get_active())))
        when_box = hbox(8, self.date_btn, self.start, label("–", "muted"), self.end, self.allday)
        row("when", when_box)
        self._set_day(self.day)

        self.guests = RecipientEntry(win.book, "", "guests, comma separated (they get an invitation)")
        self.guests.connect("changed", lambda *_: self._guests_changed())
        row("guests", self.guests)
        self.location = Gtk.Entry(placeholder_text="room, address or link")
        row("where", self.location)
        self.meet = Gtk.CheckButton(label="add a Google Meet video call")
        row("video", self.meet)
        self.desc = Gtk.TextView()
        self.desc.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.desc.add_css_class("desc")
        dsc = Gtk.ScrolledWindow()
        dsc.set_child(self.desc)
        dsc.set_size_request(-1, 90)
        dsc.add_css_class("compose-field")
        row("notes", dsc)
        root.append(Fieldset("event", grid))

        av = vbox(8)
        top = hbox(8)
        self.find_btn = button("  find a time", "Check when you and your guests are free",
                               "outlined", self.find_time)
        top.append(self.find_btn)
        self.slot = label("", "slot", hexpand=True)
        top.append(self.slot)
        self.use_btn = button("use it", None, "pill on", self._use_slot)
        self.use_btn.set_visible(False)
        top.append(self.use_btn)
        av.append(top)
        self.strip = Gtk.DrawingArea()
        self.strip.set_content_height(40)
        self.strip.set_draw_func(self._paint)
        av.append(self.strip)
        self.av_note = label("your calendar and your guests' (where Google lets you see them)", "muted", wrap=True)
        av.append(self.av_note)
        root.append(Fieldset("availability", av))

        foot = hbox(8)
        self.hint = label("ctrl+enter save  ·  esc close", "hints", hexpand=True)
        foot.append(self.hint)
        foot.append(button("cancel", None, "outlined", self.destroy))
        self.save_btn = button("  save", "Save  (ctrl+enter)", "primary", self.save)
        foot.append(self.save_btn)
        root.append(foot)
        self.set_child(root)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        self._proposal = None
        if event:
            self._prefill(event)
        GLib.idle_add(lambda: (self.title.grab_focus(), False)[1])
        self.find_time(quiet=True)

    def _prefill(self, ev):
        from .textutil import html_to_text
        self.title.set_text("" if ev.summary == "(no title)" else ev.summary)
        if not any(c.id == ev.cal_id for c in self.cals):
            self.cals += [c for c in self.page.cals if c.id == ev.cal_id]
            self.cal_dd.set_model(Gtk.StringList.new([c.name for c in self.cals]))
        self.cal_dd.set_selected(next((i for i, c in enumerate(self.cals) if c.id == ev.cal_id), 0))
        self.cal_dd.set_sensitive(False)
        self.cal_dd.set_tooltip_text("An event stays in its calendar")
        self.allday.set_active(ev.all_day)
        if ev.all_day:
            self.allday_days = max(1, (ev.end - ev.start).days)
        else:
            self.span_days = (ev.end.date() - ev.start.date()).days
            self.start.set_text(f"{ev.start:%H:%M}")
            self.end.set_text(f"{ev.end:%H:%M}")
        self._set_day(ev.start.date())
        me = self.win.me.lower()
        self._orig_guests = sorted((a.get("email") or "").lower() for a in ev.guests
                                   if not a.get("self") and (a.get("email") or "").lower() != me)
        self.guests.set_text(", ".join(self._orig_guests))
        self.location.set_text(ev.location or "")
        desc = ev.description or ""
        self._orig_desc = html_to_text(desc).strip() if "<" in desc else desc.strip()
        self.desc.get_buffer().set_text(self._orig_desc)
        if ev.meet:
            self.meet.set_active(True)
            self.meet.set_sensitive(False)
            self.meet.set_label("has a Google Meet video call")
        if ev.raw.get("recurringEventId"):
            self.hint.set_text("a repeating event: changes apply to this occurrence only  ·  ctrl+enter save")
        self.save_btn.set_tooltip_text("Save changes  (ctrl+enter)" + ("; guests are notified" if ev.guests else ""))

    # ── fields ──────────────────────────────────────────────────────────
    def _set_day(self, d):
        self.day = d
        self.date_btn.set_label(f"{d:%a %d %b %Y}")
        self._draw_strip()

    def _picked_day(self, cal):
        dt = cal.get_date()
        self.date_btn.get_popover().popdown()
        self._set_day(date(dt.get_year(), dt.get_month(), dt.get_day_of_month()))
        if self.busy:
            self.find_time(quiet=True)

    def _guest_list(self):
        return [a.lower() for _n, a in getaddresses([self.guests.get_text()]) if "@" in a]

    def _guests_changed(self):
        self.slot.set_text("")
        self.use_btn.set_visible(False)

    def _times(self):
        if self.allday.get_active():
            s = datetime.combine(self.day, time()).astimezone()
            return s, s + timedelta(days=self.allday_days)
        a, b = parse_time(self.start.get_text()), parse_time(self.end.get_text())
        if not a or not b:
            return None
        s = datetime.combine(self.day, a).astimezone()
        e = datetime.combine(self.day + timedelta(days=self.span_days), b).astimezone()
        if e <= s:
            e += timedelta(days=1)  # ends after midnight
        return s, e

    # ── availability ────────────────────────────────────────────────────
    def find_time(self, quiet=False):
        people = [self.win.me] + [g for g in self._guest_list() if g != self.win.me.lower()]
        tz = datetime.now().astimezone().tzinfo
        a = datetime.combine(self.day, time(0), tz)
        b = a + timedelta(days=7)
        if not quiet:
            self.slot.set_text("checking…")

        def done(res):
            busy, hidden = res
            if self.event and not self.event.all_day:  # editing: its own slot isn't "busy"
                ev = self.event
                for who in list(busy):
                    busy[who] = [b for b in busy[who] if not (b[0] >= ev.start and b[1] <= ev.end)] \
                        if who.lower() == self.win.me.lower() else busy[who]
            self.busy, self.hidden, self.people = busy, hidden, people
            self._draw_strip()
            if self.hidden:
                self.av_note.set_text("can't see the calendar of: " + ", ".join(self.hidden))
            else:
                self.av_note.set_text("your calendar and your guests'")
            if not quiet:
                self._propose()

        def fail(e):
            self.slot.set_text(f"free/busy unavailable: {e}")
        self.win.cal.run(self.win.calendar.freebusy, people, a, b, done=done, error=fail)

    def _propose(self):
        t = self._times()
        minutes = int((t[1] - t[0]).total_seconds() / 60) if t and not self.allday.get_active() else 60
        now = datetime.now().astimezone()
        lists = list(self.busy.values())
        for i in range(7):
            d = self.day + timedelta(days=i)
            if d.weekday() >= 5:
                continue
            s = free_slot(lists, d, minutes, now)
            if s:
                self._proposal = (d, s, s + timedelta(minutes=minutes))
                day = "" if d == self.day else f"{d:%a %d %b} "
                self.slot.set_text(f"everyone's free {day}{s:%H:%M}–{s + timedelta(minutes=minutes):%H:%M}")
                self.use_btn.set_visible(True)
                return
        self._proposal = None
        self.slot.set_text("no common free time in the next week")
        self.use_btn.set_visible(False)

    def _use_slot(self):
        if not self._proposal:
            return
        d, s, e = self._proposal
        self.allday.set_active(False)
        self.start.set_text(f"{s:%H:%M}")
        self.end.set_text(f"{e:%H:%M}")
        self._set_day(d)
        self.use_btn.set_visible(False)
        self.slot.set_text(f" {d:%a %d %b} {s:%H:%M}–{e:%H:%M}")

    def _draw_strip(self):
        if not hasattr(self, "strip"):
            return
        n = max(1, len(self.people) or 1)
        self.strip.set_content_height(14 + 18 * n)
        self.strip.queue_draw()

    def _paint(self, _area, cr, w, h):
        p = self.win.palette
        rgba = Gdk.RGBA()

        def color(key, alpha=1.0):
            rgba.parse(p[key])
            cr.set_source_rgba(rgba.red, rgba.green, rgba.blue, alpha)
        name_w = 150
        tz = datetime.now().astimezone().tzinfo
        d0 = datetime.combine(self.day, time(DAY_FROM), tz)
        span = (DAY_TO - DAY_FROM) * 3600
        x_of = lambda t: name_w + (w - name_w) * max(0, min(1, (t - d0).total_seconds() / span))  # noqa: E731
        # hour ticks
        color("muted")
        cr.set_font_size(9)
        for hr in range(DAY_FROM, DAY_TO + 1, 2):
            x = x_of(datetime.combine(self.day, time(hr), tz))
            cr.move_to(x + 2, 10)
            cr.show_text(f"{hr:02d}")
            color("surface0")
            cr.rectangle(x, 12, 1, h - 12)
            cr.fill()
            color("muted")
        people = self.people or [self.win.me]
        for i, who in enumerate(people):
            y = 14 + i * 18
            color("subtext")
            cr.move_to(0, y + 11)
            cr.show_text((who if who != self.win.me else "you")[:24])
            color("surface0", 0.6)
            cr.rectangle(name_w, y, w - name_w, 14)
            cr.fill()
            if who in self.hidden:
                continue
            color("red", 0.75)
            for b0, b1 in self.busy.get(who, []):
                if b1.date() < self.day or b0.date() > self.day:
                    continue
                x0, x1 = x_of(b0), x_of(b1)
                if x1 > x0:
                    cr.rectangle(x0, y, x1 - x0, 14)
                    cr.fill()
        t = self._times()
        if t and not self.allday.get_active():
            x0, x1 = x_of(t[0]), x_of(t[1])
            color("accent", 0.35)
            cr.rectangle(x0, 12, max(2, x1 - x0), h - 12)
            cr.fill()
            color("accent")
            cr.rectangle(x0, 12, 2, h - 12)
            cr.fill()

    # ── save ────────────────────────────────────────────────────────────
    def _key(self, _c, keyval, _code, state):
        ctrl = state & Gdk.ModifierType.CONTROL_MASK
        if keyval == Gdk.KEY_Escape and not self.guests.pop.get_visible():
            self.destroy()
            return True
        if ctrl and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_s):
            self.save()
            return True
        return False

    def _say(self, text, cls="error"):
        self.hint.set_text(text)
        self.hint.add_css_class(cls)

    def save(self):
        title = self.title.get_text().strip()
        t = self._times()
        if not title:
            self._say("give it a title")
            self.title.grab_focus()
            return
        if not t:
            self._say("times look like 09:30 or 14:00")
            return
        cal = self.cals[self.cal_dd.get_selected()] if self.cals else None
        cal_id = cal.id if cal else "primary"
        buf = self.desc.get_buffer()
        desc = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False).strip()
        guests = self._guest_list()
        if self.event:
            self._save_edit(title, t, desc, guests)
            return
        self.save_btn.set_sensitive(False)
        self.hint.remove_css_class("error")
        self.hint.set_text("saving…" + (" and inviting guests" if guests else ""))

        def done(ev):
            self.win.flash(f"added · {ev.summary} · {ev.start:%a %d %b %H:%M}"
                           + (f" · {len(guests)} invited" if guests else ""))
            self.win.book.learn([("", g) for g in guests])
            self.page.go_date(ev.start.date())
            self.win.refresh_next_up()
            self.destroy()

        def fail(e):
            self.save_btn.set_sensitive(True)
            self._say(f"couldn't save: {e}")
        self.win.cal.run(self.win.calendar.create, cal_id, title, t[0], t[1], self.allday.get_active(),
                         self.location.get_text().strip(), desc, guests, self.meet.get_active(),
                         done=done, error=fail)

    def _save_edit(self, title, t, desc, guests):
        """Send only what changed."""
        ev = self.event
        changes = {}
        if title != ev.summary:
            changes["summary"] = title
        allday = self.allday.get_active()
        if allday != ev.all_day or t[0] != ev.start or t[1] != ev.end:
            changes.update(start=t[0], end=t[1], all_day=allday)
        loc = self.location.get_text().strip()
        if loc != (ev.location or ""):
            changes["location"] = loc
        if desc != self._orig_desc:
            changes["description"] = desc
        if sorted(guests) != self._orig_guests:
            changes["guests"] = guests
        add_meet = self.meet.get_active() and not ev.meet
        if not changes and not add_meet:
            self.destroy()
            return
        notify = bool(ev.guests or guests)
        self.save_btn.set_sensitive(False)
        self.hint.remove_css_class("error")
        self.hint.set_text("saving…" + (" and updating guests" if notify else ""))

        def done(new):
            self.win.flash(f"updated · {new.summary}" + (" · guests notified" if notify else ""))
            if guests:
                self.win.book.learn([("", g) for g in guests])
            self.page.go_date(new.start.date())
            self.win.refresh_next_up()
            self.destroy()

        def fail(e):
            self.save_btn.set_sensitive(True)
            self._say(f"couldn't save: {e}")
        self.win.cal.run(lambda: self.win.calendar.update(ev, add_meet=add_meet, **changes),
                         done=done, error=fail)
