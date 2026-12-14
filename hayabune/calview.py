"""Week view styled like the rice's popups: one bordered card per day."""
import calendar as pycal
from datetime import date, datetime, timedelta

from gi.repository import GLib, Gtk, Pango

from .gcal import week_start
from .widgets import Fieldset, button, clear, hbox, label, vbox

STATUS = {"accepted": (" going", "green"), "tentative": ("? maybe", "yellow"),
          "declined": (" declined", "red"), "needsAction": ("awaiting reply", "muted")}


class CalPage(Gtk.Box):
    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.win = win
        self.cals = []
        self.off = set(win.settings.get("calendars_off", []))
        self.week = week_start(date.today())
        self.mini_month = date.today().replace(day=1)
        self.events = []
        self._seq = 0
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
        head.append(button("", "Previous week  (h)", "icon outlined", self.shift, -7))
        head.append(button("today", "This week  (t)", "outlined", self.go_today))
        head.append(button("", "Next week  (l)", "icon outlined", self.shift, 7))
        main.append(head)

        self.days = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.days.set_homogeneous(True)
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_child(self.days)
        sc.set_vexpand(True)
        main.append(sc)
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
        start = datetime.combine(self.week, datetime.min.time()).astimezone()
        end = start + timedelta(days=7)
        ids = [c.id for c in self.cals if c.id not in self.off]
        self.range.set_text(self._range_text())
        self.win.busy("calendar")

        def done(evs):
            if seq != self._seq:
                return
            self.events = evs
            self._draw_week()
            errs = getattr(self.win.calendar, "last_errors", [])
            if errs:
                self.win.error(f"{len(errs)} calendar(s) could not be loaded: {errs[0][1]}")
            else:
                self.win.synced()
        self.win.cal.run(self.win.calendar.events, ids, start, end, done=done, error=self.win.error)

    def _range_text(self):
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
        self.week += timedelta(days=days)
        self.mini_month = self.week.replace(day=1)
        self._draw_mini()
        self.load()

    def go_today(self):
        self.week = week_start(date.today())
        self.mini_month = date.today().replace(day=1)
        self._draw_mini()
        self.load()

    def go_date(self, d):
        self.week = week_start(d)
        self._draw_mini()
        self.load()

    def focus_quick(self):
        self.quick.grab_focus()

    def _tick(self):
        if self.get_mapped() and self.events:
            self._draw_week()
        return True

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
                if self.week <= d < self.week + timedelta(days=7):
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

    def _draw_week(self):
        clear(self.days)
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
        return b

    # ── event details ───────────────────────────────────────────────────
    def _popover(self, anchor, e):
        pop = Gtk.Popover()
        pop.set_parent(anchor)
        pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
        box = vbox(6)
        box.set_size_request(340, -1)
        box.append(label(e.summary, "pop-title", wrap=True))
        if e.all_day:
            days = (e.end - e.start).days
            when = f"{e.start:%A %d %B}" + (f" – {(e.end - timedelta(days=1)):%A %d %B}" if days > 1 else "") + " · all day"
        else:
            when = f"{e.start:%A %d %B · %H:%M} – {e.end:%H:%M}"
        box.append(label("  " + when, "pop-meta", wrap=True))
        if e.location:
            box.append(label("  " + e.location, "pop-meta", wrap=True))
        cal = next((c for c in self.cals if c.id == e.cal_id), None)
        if cal:
            box.append(label(f"  {cal.name}", f"pop-dim cal{self.color_index(e.cal_id)}"))
        if e.guests:
            going = sum(1 for a in e.guests if a.get("responseStatus") == "accepted")
            box.append(label(f"  {len(e.guests)} guests · {going} going", "pop-meta"))
        if e.description:
            from .textutil import html_to_text
            d = label(html_to_text(e.description)[:400], "pop-dim", wrap=True)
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
        if cal and cal.writable and (not e.organizer or e.organizer == self.win.me or e.organizer == e.cal_id):
            dl = button("  delete", "Delete event (guests are notified)", "danger", self._delete, e, pop)
            dl.set_halign(Gtk.Align.END)
            box.append(dl)
        pop.set_child(box)
        pop.popup()

    def _open(self, uri):
        Gtk.UriLauncher.new(uri).launch(self.win, None, None, None)

    def _rsvp(self, e, status, pop):
        pop.popdown()
        e.my_status = status
        self._draw_week()
        self.win.cal.run(self.win.calendar.rsvp, e, status,
                         done=lambda _r: self.win.flash("response sent"), error=self.win.error)

    def _delete(self, e, pop):
        pop.popdown()
        self.events = [x for x in self.events if x is not e]
        self._draw_week()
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
