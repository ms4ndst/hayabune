"""Left rail: brand, mail views, labels, calendar and a "next up" card."""
from datetime import datetime

from gi.repository import Gtk

from .gmail import VIEWS
from .widgets import Fieldset, clear, hbox, label, vbox


class NavRow(Gtk.ListBoxRow):
    def __init__(self, key, title, glyph):
        super().__init__()
        self.key, self.title = key, title
        b = hbox(10)
        g = label(glyph, "glyph")
        b.append(g)
        b.append(label(title, ellipsize=True, hexpand=True))
        self.count = label("", "count")
        b.append(self.count)
        self.set_child(b)

    def set_count(self, n):
        self.count.set_text(str(n) if n else "")


class Sidebar(Gtk.Box):
    def __init__(self, on_select, email):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add_css_class("sidebar")
        self.add_css_class("on-mantle")
        self.set_size_request(230, -1)
        self.on_select = on_select
        self._lists = []
        self._muted = False

        head = vbox(2)
        head.set_margin_top(14)
        head.set_margin_start(16)
        head.set_margin_bottom(6)
        head.append(label("\uf21a  HAYABUNE", "brand"))
        head.append(label(email, "brand-sub", ellipsize=True))
        self.append(head)

        self.rows = {}
        self.nav = self._list()
        for key, title, glyph, _role in VIEWS:
            if key == "important":
                continue
            self._add(self.nav, key, title, glyph)
            if key == "starred":
                self._add(self.nav, "snoozed", "Snoozed", "\uf017")
            if key == "sent":
                self._add(self.nav, "scheduled", "Scheduled", "\uf1da")
        self.append(self._pad(self.nav))

        self.cal_nav = self._list()
        self._add(self.cal_nav, "calendar", "Calendar", "")
        self.append(self._pad(self.cal_nav))

        self.labels_list = self._list()
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_child(self.labels_list)
        sc.set_propagate_natural_height(True)
        sc.set_max_content_height(260)
        self.labels_box = Fieldset("labels", sc)
        self.append(self._pad(self.labels_box))

        spacer = Gtk.Box()
        spacer.set_vexpand(True)
        self.append(spacer)

        self.next_box = vbox(2)
        self.nextup = Fieldset("next up", self.next_box)
        self.nextup.set_margin_bottom(12)
        self.set_next(None)
        self.append(self._pad(self.nextup))

    def _pad(self, w):
        w.set_margin_start(10)
        w.set_margin_end(10)
        return w

    def _list(self):
        lb = Gtk.ListBox()
        lb.add_css_class("nav")
        lb.set_selection_mode(Gtk.SelectionMode.SINGLE)
        lb.connect("row-selected", self._selected)
        self._lists.append(lb)
        return lb

    def _add(self, lb, key, title, glyph):
        r = NavRow(key, title, glyph)
        lb.append(r)
        self.rows[key] = r
        return r

    def set_labels(self, labels):
        # Hayabune's own snooze label has its own row above
        labels = [l for l in labels if l not in ("Hayabune", "Hayabune/Snoozed")]
        self.labels = list(labels)
        for k in [k for k, r in self.rows.items() if r.get_parent() is self.labels_list]:
            del self.rows[k]
        clear(self.labels_list)
        for name in labels:
            depth = name.count("/")
            r = self._add(self.labels_list, name, ("  " * depth) + name.split("/")[-1], "")
            r.set_tooltip_text(name)
        self.labels_box.set_visible(bool(labels))

    def _selected(self, lb, row):
        if self._muted or row is None:
            return
        self._muted = True
        for other in self._lists:
            if other is not lb:
                other.unselect_all()
        self._muted = False
        self.on_select(row.key, row.title.strip())

    def select(self, key, notify=True):
        row = self.rows.get(key)
        if not row:
            return
        if not notify:
            self._muted = True
        for lb in self._lists:
            if lb is not row.get_parent():
                lb.unselect_all()
        row.get_parent().select_row(row)
        self._muted = False

    def clear_selection(self):
        self._muted = True
        for lb in self._lists:
            lb.unselect_all()
        self._muted = False

    def set_count(self, key, n):
        if key in self.rows:
            self.rows[key].set_count(n)

    def set_next(self, ev):
        clear(self.next_box)
        if not ev:
            self.next_box.append(label("nothing scheduled", "nextup-meta"))
            return
        now = datetime.now().astimezone()
        if ev.all_day:
            when = "all day"
        elif ev.start <= now:
            when = f"now · until {ev.end:%H:%M}"
        elif ev.start.date() == now.date():
            mins = int((ev.start - now).total_seconds() // 60)
            when = f"{ev.start:%H:%M} · in {mins // 60}h {mins % 60}m" if mins >= 60 else f"{ev.start:%H:%M} · in {mins} min"
        else:
            when = ev.start.strftime("%a %H:%M")
        self.next_box.append(label(when, "nextup-time"))
        self.next_box.append(label(ev.summary, "nextup-title", ellipsize=True))
        meta = ev.location or ("google meet" if ev.meet else "")
        if meta:
            self.next_box.append(label(meta, "nextup-meta", ellipsize=True))
