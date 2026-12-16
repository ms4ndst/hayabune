"""Calendar: week (one bordered card per day, like the rice's popups), month and agenda."""
import calendar as pycal
from datetime import date, datetime, time, timedelta

from gi.repository import Gdk, GLib, GObject, Gtk, Pango

from .gcal import week_start
from .widgets import Fieldset, button, clear, hbox, label, vbox

STATUS = {"accepted": (" going", "green"), "tentative": ("? maybe", "yellow"),
          "declined": (" declined", "red"), "needsAction": ("awaiting reply", "muted")}

POP_CHARS = 48  # widest line in the event popover


class CalPage(Gtk.Box):
    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.win = win
        self.cals = []
        self.off = set(win.settings.get("calendars_off", []))
        self.week = week_start(date.today())
        self.mini_month = date.today().replace(day=1)
        self.events = []
        self.mode = win.settings.get("cal_mode", "week")
        self.month = date.today().replace(day=1)
        self.agenda_from = date.today()
        self._seq = 0
        self._drag = {}          # drag key -> Event, for drag-to-reschedule
        self._build()
        GLib.timeout_add_seconds(60, self._tick)

    def _build(self):
        side = vbox(10)
        side.set_size_request(250, -1)
        side.set_margin_start(14)
        side.set_margin_end(6)
        side.set_margin_top(10)
        self.mini = vbox(4, cls="mini")
        self.month_box = Fieldset("month", self.mini)
        side.append(self.month_box)
        self.cal_list = vbox(2)
        side.append(Fieldset("calendars", self.cal_list))
        self.append(side)

        main = vbox(6)
        main.set_hexpand(True)
        main.set_margin_start(8)
        main.set_margin_end(14)
        main.set_margin_top(10)
        head = hbox(8)
        head.append(label("  CALENDAR", "cal-title"))
        self.range = label("", "cal-range", hexpand=True)
        self.range.set_margin_start(14)
        head.append(self.range)
        self.quick = Gtk.Entry()
        self.quick.set_placeholder_text("\uf067  new event — e.g. lunch with Mira friday 12:00")
        self.quick.set_size_request(340, -1)
        self.quick.connect("activate", self._quick_add)
        head.append(self.quick)
        head.append(button("\uf067  event", "New event  (shift+n)", "outlined", self.new_event))
        seg = hbox(0)
        self.seg = {}
        for i, (m, key) in enumerate((("week", "w"), ("month", "m"), ("agenda", "d"))):
            b = button(m, f"{m.title()} view  ({key})", "seg" + (" first" if i == 0 else " last" if i == 2 else ""),
                       self.set_mode, m)
            self.seg[m] = b
            seg.append(b)
        head.append(seg)
        head.append(button("\uf053", "Previous  (h)", "icon outlined", self.shift, -7))
        head.append(button("today", "Today  (t)", "outlined", self.go_today))
        head.append(button("\uf054", "Next  (l)", "icon outlined", self.shift, 7))
        main.append(head)

        self.days = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.days.set_homogeneous(True)
        self.sc = sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_child(self.days)
        sc.set_vexpand(True)
        main.append(sc)
        self._mark_mode()
        self.append(main)
        self._draw_mini()

    # ── data ────────────────────────────────────────────────────────────
    def load(self):
        if not self.cals:
            def got(cals):
                self.cals = cals
                if "calendars_off" not in self.win.settings:  # follow Google's own visibility
                    self.off = {c.id for c in cals if not c.selected}
                self._draw_cals()
                self.load()
            self.win.cal.run(self.win.calendar.calendars, done=got, error=self.win.error)
            return
        self._seq += 1
        seq = self._seq
        a, b = self._span()
        start = datetime.combine(a, datetime.min.time()).astimezone()
        end = datetime.combine(b, datetime.min.time()).astimezone()
        ids = [c.id for c in self.cals if c.id not in self.off]
        self.range.set_text(self._range_text())
        self.win.busy("calendar")

        def done(evs):
            if seq != self._seq:
                return
            self.events = evs
            self.draw()
            errs = getattr(self.win.calendar, "last_errors", [])
            if errs:
                self.win.error(f"{len(errs)} calendar(s) could not be loaded: {errs[0][1]}")
            else:
                self.win.synced()
        self.win.cal.run(self.win.calendar.events, ids, start, end, done=done, error=self.win.error)

    def _span(self):
        """[first, last) dates the current view shows."""
        if self.mode == "month":
            weeks = pycal.Calendar(0).monthdatescalendar(self.month.year, self.month.month)
            return weeks[0][0], weeks[-1][-1] + timedelta(days=1)
        if self.mode == "agenda":
            return self.agenda_from, self.agenda_from + timedelta(days=30)
        return self.week, self.week + timedelta(days=7)

    def _range_text(self):
        if self.mode == "month":
            return f"{self.month:%B %Y}"
        if self.mode == "agenda":
            a, b = self.agenda_from, self.agenda_from + timedelta(days=29)
            return f"{a:%d %b} – {b:%d %b %Y}   ·   next 30 days"
        a, b = self.week, self.week + timedelta(days=6)
        wk = self.week.isocalendar().week
        if a.month == b.month:
            return f"{a.day} – {b.day} {a:%B %Y}   ·   week {wk}"
        return f"{a:%d %b} – {b:%d %b %Y}   ·   week {wk}"

    def color_index(self, cal_id):
        for i, c in enumerate(self.cals):
            if c.id == cal_id:
                return i % 7
        return 0

    # ── navigation ──────────────────────────────────────────────────────
    def shift(self, days):
        """h / l: a week, a month or 30 days back or forward, by view."""
        fwd = days > 0
        if self.mode == "month":
            y, m = self.month.year, self.month.month + (1 if fwd else -1)
            y, m = (y - 1, 12) if m == 0 else (y + 1, 1) if m == 13 else (y, m)
            self.go_date(date(y, m, 1))
        elif self.mode == "agenda":
            self.go_date(self.agenda_from + timedelta(days=30 if fwd else -30))
        else:
            self.go_date(self.week + timedelta(days=days))

    def go_today(self):
        self.go_date(date.today())

    def go_date(self, d):
        self.week = week_start(d)
        self.month = d.replace(day=1)
        self.agenda_from = d
        self.mini_month = d.replace(day=1)
        self._draw_mini()
        self.load()

    def set_mode(self, mode):
        if mode == self.mode:
            return
        anchor = {"week": self.week, "month": self.month}.get(self.mode, self.agenda_from)
        today = date.today()
        if self._span()[0] <= today < self._span()[1]:
            anchor = today
        self.mode = mode
        self.win.settings["cal_mode"] = mode
        self.win.save_settings()
        self._mark_mode()
        self.go_date(anchor)

    def _mark_mode(self):
        for m, b in self.seg.items():
            (b.add_css_class if m == self.mode else b.remove_css_class)("on")

    def new_event(self, when=None):
        from .eventform import EventForm
        EventForm(self.win, self, when).present()

    def edit_event(self, e, pop=None):
        from .eventform import EventForm
        if pop:
            pop.popdown()
        EventForm(self.win, self, e.start, event=e).present()

    def editable(self, e):
        """Events you can change: on a calendar you can write to, organized by you."""
        cal = next((c for c in self.cals if c.id == e.cal_id), None)
        return bool(cal and cal.writable and (not e.organizer or e.organizer in (self.win.me, e.cal_id)))

    # ── drag an event to another day ────────────────────────────────────
    def _draggable(self, w, e):
        if not self.editable(e):
            return
        key = f"{e.cal_id}\n{e.id}"
        self._drag[key] = e
        src = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        src.connect("prepare", lambda _s, _x, _y: Gdk.ContentProvider.new_for_value(key))
        src.connect("drag-begin", lambda s, _d: s.set_icon(Gtk.WidgetPaintable.new(w), 0, 0))
        w.add_controller(src)

    def _droppable(self, w, d):
        t = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        t.connect("enter", lambda _t, _x, _y: (w.add_css_class("drop-hover"), Gdk.DragAction.MOVE)[1])
        t.connect("leave", lambda _t: w.remove_css_class("drop-hover"))
        t.connect("drop", lambda _t, key, _x, _y: (w.remove_css_class("drop-hover"), self._move_event(key, d))[1])
        w.add_controller(t)

    def _move_event(self, key, d):
        """Same time, another day; z undoes it for a few seconds before Google hears of it."""
        e = self._drag.get(key)
        if not e:
            return False
        days = (d - e.start.date()).days
        if not days:
            return False
        old = (e.start, e.end)
        start = datetime.combine(e.start.date() + timedelta(days=days),
                                 time() if e.all_day else e.start.time()).astimezone()
        end = start + (e.end - e.start)
        e.start, e.end = start, end
        self.draw()

        def run():
            self.win.cal.run(self.win.calendar.update, e, None, start, end, e.all_day,
                             done=lambda _r: self.win.refresh_next_up(),
                             error=lambda err: (self.win.error(err), self.load()))

        def undo():
            e.start, e.end = old
            self.draw()
        note = " · guests notified" if e.guests else ""
        self.win.defer(f"moved {e.summary} to {d:%a %d %b}{note} · z to undo", run, undo)
        return True

    def focus_quick(self):
        self.quick.grab_focus()

    def _tick(self):
        if self.get_mapped() and self.events and self.mode == "week":
            self._draw_week()
        return True

    def draw(self):
        self._drag = {}
        {"month": self._draw_month, "agenda": self._draw_agenda}.get(self.mode, self._draw_week)()

    # ── drawing ─────────────────────────────────────────────────────────
    def _draw_mini(self):
        clear(self.mini)
        m = self.mini_month
        nav = hbox(4)
        nav.append(button("", None, "icon", self._mini_shift, -1))
        nav.append(label(f"{m:%B %Y}", "mini-month", xalign=0.5, hexpand=True))
        nav.append(button("", None, "icon", self._mini_shift, 1))
        self.mini.append(nav)
        grid = Gtk.Grid()
        grid.set_column_homogeneous(True)
        grid.set_row_spacing(2)
        grid.set_column_spacing(2)
        for i, d in enumerate(("mo", "tu", "we", "th", "fr", "sa", "su")):
            grid.attach(label(d, "mini-head", xalign=0.5), i, 0, 1, 1)
        today = date.today()
        weeks = pycal.Calendar(0).monthdatescalendar(m.year, m.month)
        for r, wk in enumerate(weeks):
            for c, d in enumerate(wk):
                b = Gtk.Button(label=str(d.day))
                if d.month != m.month:
                    b.add_css_class("other")
                lo, hi = self._span()
                if self.mode == "week" and lo <= d < hi or \
                        self.mode == "month" and (d.year, d.month) == (self.month.year, self.month.month):
                    b.add_css_class("inweek")
                if d == today:
                    b.add_css_class("today")
                b.connect("clicked", lambda _b, d=d: self.go_date(d))
                grid.attach(b, c, r + 1, 1, 1)
        self.mini.append(grid)

    def _mini_shift(self, delta):
        y, mo = self.mini_month.year, self.mini_month.month + delta
        if mo == 0:
            y, mo = y - 1, 12
        elif mo == 13:
            y, mo = y + 1, 1
        self.mini_month = date(y, mo, 1)
        self._draw_mini()

    def _draw_cals(self):
        clear(self.cal_list)
        for i, c in enumerate(self.cals):
            row = Gtk.Button()
            row.add_css_class("calrow")
            if c.id in self.off:
                row.add_css_class("off")
            b = hbox(8)
            dot = label("" if c.id not in self.off else "", f"dot cal{i % 7}")
            b.append(dot)
            b.append(label(c.name, "name", ellipsize=True, hexpand=True))
            row.set_child(b)
            row.connect("clicked", lambda _b, c=c: self._toggle_cal(c))
            self.cal_list.append(row)

    def _toggle_cal(self, c):
        (self.off.discard if c.id in self.off else self.off.add)(c.id)
        self.win.settings["calendars_off"] = sorted(self.off)
        self.win.save_settings()
        self._draw_cals()
        self.load()

    def _day_events(self, d):
        day_start = datetime.combine(d, datetime.min.time()).astimezone()
        day_end = day_start + timedelta(days=1)
        evs = [e for e in self.events if e.start < day_end and e.end > day_start]
        return day_start, sorted(evs, key=lambda e: (not e.all_day, e.start))

    def _draw_month(self):
        grid = Gtk.Grid(column_homogeneous=True, row_homogeneous=True, column_spacing=6, row_spacing=6)
        heads = Gtk.Box(spacing=6, homogeneous=True)
        for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun"):
            heads.append(label(d, "mini-head", xalign=0.5))
        today = date.today()
        weeks = pycal.Calendar(0).monthdatescalendar(self.month.year, self.month.month)
        per = 4 if len(weeks) <= 5 else 3
        for r, wk in enumerate(weeks):
            for c, d in enumerate(wk):
                cell = vbox(2, cls="month-cell")
                cell.set_size_request(-1, 108)
                if d.month != self.month.month:
                    cell.add_css_class("other")
                if d == today:
                    cell.add_css_class("today")
                day_btn = Gtk.Button()
                day_btn.add_css_class("bare")
                day_btn.set_child(label(str(d.day), "month-day"))
                day_btn.set_halign(Gtk.Align.START)
                day_btn.set_tooltip_text("Open this week")
                day_btn.connect("clicked", lambda _b, d=d: self._open_week(d))
                cell.append(day_btn)
                day_start, evs = self._day_events(d)
                for e in evs[:per]:
                    cell.append(self._chip(e, day_start))
                if len(evs) > per:
                    more = Gtk.Button(label=f"+{len(evs) - per} more")
                    more.add_css_class("more-link")
                    more.set_halign(Gtk.Align.START)
                    more.connect("clicked", lambda _b, d=d: self._open_week(d))
                    cell.append(more)
                self._droppable(cell, d)
                grid.attach(cell, c, r, 1, 1)
        self.sc.set_child(vbox(6, heads, grid))

    def _open_week(self, d):
        self.mode = "week"
        self.win.settings["cal_mode"] = "week"
        self._mark_mode()
        self.go_date(d)

    def _chip(self, e, day_start):
        b = Gtk.Button()
        b.add_css_class("chip")
        b.add_css_class(f"cal{self.color_index(e.cal_id)}")
        if e.my_status == "declined":
            b.add_css_class("declined")
        t = "" if e.all_day else (f"{e.start:%H:%M} " if e.start >= day_start else "… ")
        b.set_child(label(t + (e.summary or "(no title)"), ellipsize=True, xalign=0))
        b.connect("clicked", lambda btn: self._popover(btn, e))
        self._draggable(b, e)
        return b

    def _draw_agenda(self):
        box = vbox(10)
        box.set_margin_end(4)
        today = date.today()
        now = datetime.now().astimezone()
        any_ev = False
        for i in range(30):
            d = self.agenda_from + timedelta(days=i)
            day_start, evs = self._day_events(d)
            evs = [e for e in evs if e.all_day or e.end > now or d != today]
            if not evs:
                continue
            any_ev = True
            rows = vbox(4)
            for e in evs:
                b = Gtk.Button()
                b.add_css_class("agenda-row")
                b.add_css_class(f"cal{self.color_index(e.cal_id)}")
                if e.all_day:
                    t = "all day"
                else:
                    t = (f"{e.start:%H:%M}" if e.start >= day_start else "…") + f" – {e.end:%H:%M}"
                line = hbox(12, label(t, "agenda-time", xalign=0))
                title = label((e.summary or "(no title)") + ("   \uf03d" if e.meet else ""), "agenda-title",
                              ellipsize=True, hexpand=True, xalign=0)
                if e.my_status == "declined":
                    title.add_css_class("muted")
                line.append(title)
                if e.location:
                    line.append(label(e.location, "agenda-loc", ellipsize=True))
                b.set_child(line)
                b.connect("clicked", lambda btn, e=e: self._popover(btn, e))
                rows.append(b)
            tag = "  · today" if d == today else "  · tomorrow" if d == today + timedelta(days=1) else ""
            wrap = vbox(0, Fieldset(f"{d:%A %d %B}" + tag, rows), cls="agenda-day")
            if d == today:
                wrap.add_css_class("today")
            box.append(wrap)
        if not any_ev:
            box.append(label("nothing in the next 30 days", "muted"))
        self.sc.set_child(box)

    def _draw_week(self):
        self.days = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.days.set_homogeneous(True)
        self.sc.set_child(self.days)
        today = date.today()
        now = datetime.now().astimezone()
        for i in range(7):
            d = self.week + timedelta(days=i)
            col = vbox(5)
            fs = Fieldset(f"{d:%a} {d.day}" + ("  · today" if d == today else ""), col)
            fs.set_valign(Gtk.Align.START)
            wrap = vbox(0)
            wrap.add_css_class("day-col")
            if d == today:
                wrap.add_css_class("today")
            elif d < today:
                wrap.add_css_class("past")
            wrap.append(fs)
            self._droppable(wrap, d)
            day_start = datetime.combine(d, datetime.min.time()).astimezone()
            day_end = day_start + timedelta(days=1)
            evs = [e for e in self.events if e.start < day_end and e.end > day_start]
            alld = [e for e in evs if e.all_day]
            timed = [e for e in evs if not e.all_day]
            for e in alld:
                col.append(self._allday(e))
            now_drawn = d != today
            for e in timed:
                if not now_drawn and e.start > now:
                    col.append(label(f" now {now:%H:%M}", "now-line"))
                    now_drawn = True
                col.append(self._event(e, day_start))
            if not now_drawn:
                col.append(label(f" now {now:%H:%M}", "now-line"))
            if not evs:
                col.append(label("free", "muted"))
            self.days.append(wrap)

    def _allday(self, e):
        i = self.color_index(e.cal_id)
        b = Gtk.Button()
        lb = label(e.summary, f"allday cal{i}", ellipsize=True)
        b.set_child(lb)
        b.add_css_class("bare")
        b.connect("clicked", lambda btn: self._popover(btn, e))
        self._draggable(b, e)
        return b

    def _event(self, e, day_start):
        i = self.color_index(e.cal_id)
        b = Gtk.Button()
        b.add_css_class("event")
        b.add_css_class(f"cal{i}")
        if e.my_status in ("declined", "tentative"):
            b.add_css_class(e.my_status)
        box = vbox(1)
        t = f"{e.start:%H:%M}" if e.start >= day_start else "…"
        t += f" – {e.end:%H:%M}"
        if e.meet:
            t += "  "
        box.append(label(t, "event-time"))
        title = label(e.summary, "event-title", wrap=True)
        title.set_lines(3)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        box.append(title)
        b.set_child(box)
        b.connect("clicked", lambda btn: self._popover(btn, e))
        self._draggable(b, e)
        b.set_tooltip_text("Drag to another day to move it" if self.editable(e) else None)
        return b

    # ── event details ───────────────────────────────────────────────────
    def _popover(self, anchor, e):
        pop = Gtk.Popover()
        pop.set_parent(anchor)
        pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
        box = vbox(6)
        box.set_size_request(340, -1)
        box.append(label(e.summary, "pop-title", wrap=True, max_chars=POP_CHARS))
        if e.all_day:
            days = (e.end - e.start).days
            when = f"{e.start:%A %d %B}" + (f" – {(e.end - timedelta(days=1)):%A %d %B}" if days > 1 else "") + " · all day"
        else:
            when = f"{e.start:%A %d %B · %H:%M} – {e.end:%H:%M}"
        box.append(label("  " + when, "pop-meta", wrap=True, max_chars=POP_CHARS))
        if e.location:
            box.append(label("  " + e.location, "pop-meta", wrap=True, max_chars=POP_CHARS))
        cal = next((c for c in self.cals if c.id == e.cal_id), None)
        if cal:
            box.append(label(f"  {cal.name}", f"pop-dim cal{self.color_index(e.cal_id)}"))
        if e.guests:
            going = sum(1 for a in e.guests if a.get("responseStatus") == "accepted")
            box.append(label(f"  {len(e.guests)} guests · {going} going", "pop-meta"))
        if e.description:
            from .textutil import html_to_text
            d = label(html_to_text(e.description)[:400], "pop-dim", wrap=True, max_chars=POP_CHARS)
            d.set_margin_top(4)
            box.append(d)
        acts = hbox(6)
        acts.set_margin_top(8)
        if e.meet:
            acts.append(button("  join meet", "Open the video call", "primary", self._open, e.meet))
        if e.link:
            acts.append(button("open in google", None, "outlined", self._open, e.link))
        box.append(acts)
        if e.my_status:
            rs = hbox(6)
            rs.set_margin_top(4)
            rs.append(label("going?", "pop-dim"))
            for st, text, cls in (("accepted", "yes", "yes"), ("tentative", "maybe", "maybe"), ("declined", "no", "no")):
                b = button(text, None, f"pill {cls}" + (" on" if e.my_status == st else ""),
                           self._rsvp, e, st, pop)
                rs.append(b)
            box.append(rs)
        if self.editable(e):
            ed = hbox(6)
            ed.set_halign(Gtk.Align.END)
            ed.set_margin_top(4)
            ed.append(button("\uf044  edit", "Change time, title, guests…", "outlined", self.edit_event, e, pop))
            ed.append(button("\uf1f8  delete", "Delete event (guests are notified)", "danger", self._delete, e, pop))
            box.append(ed)
        pop.set_child(box)
        pop.popup()

    def _open(self, uri):
        Gtk.UriLauncher.new(uri).launch(self.win, None, None, None)

    def _rsvp(self, e, status, pop):
        pop.popdown()
        e.my_status = status
        self.draw()
        self.win.cal.run(self.win.calendar.rsvp, e, status,
                         done=lambda _r: self.win.flash("response sent"), error=self.win.error)

    def _delete(self, e, pop):
        pop.popdown()
        self.events = [x for x in self.events if x is not e]
        self.draw()
        self.win.cal.run(self.win.calendar.delete, e, done=lambda _r: self.win.flash("event deleted"),
                         error=lambda err: (self.win.error(err), self.load()))

    def _quick_add(self, entry):
        text = entry.get_text().strip()
        if not text:
            return
        entry.set_text("")

        def done(ev):
            self.win.flash(f"added · {ev.summary} · {ev.start:%a %d %b %H:%M}")
            self.go_date(ev.start.date())
            self.win.refresh_next_up()
        self.win.cal.run(self.win.calendar.quick_add, text, done=done, error=self.win.error)
