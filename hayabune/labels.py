"""Label picker popover: toggle labels on a conversation, or move it."""
from gi.repository import Gdk, GLib, Gtk

from .widgets import clear, hbox, label, vbox


class LabelPicker(Gtk.Popover):
    """mode "label": check/uncheck labels (applied at once).
    mode "move": pick one label; the conversation gets it and leaves the inbox."""

    def __init__(self, anchor, labels, current, mode, on_toggle, on_move, on_create):
        super().__init__()
        self.labels, self.current, self.mode = list(labels), set(current), mode
        self.on_toggle, self.on_move, self.on_create = on_toggle, on_move, on_create
        self.set_parent(anchor)
        self.add_css_class("labelpicker")
        self.connect("closed", lambda p: GLib.idle_add(p.unparent))
        box = vbox(6)
        box.set_size_request(300, -1)
        box.append(label("MOVE TO" if mode == "move" else "LABELS", "fieldset-title"))
        self.entry = Gtk.Entry()
        self.entry.set_placeholder_text("filter or create…")
        self.entry.connect("changed", lambda *_: self._draw())
        self.entry.connect("activate", self._activate)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.entry.add_controller(keys)
        box.append(self.entry)
        self.rows = vbox(0)
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_propagate_natural_height(True)
        sc.set_max_content_height(320)
        sc.set_child(self.rows)
        box.append(sc)
        box.append(label("enter apply · esc close", "hints"))
        self.set_child(box)
        self._sel = 0
        self._shown = []
        self._draw()

    def _draw(self):
        clear(self.rows)
        f = self.entry.get_text().strip().lower()
        self._shown = [l for l in self.labels if f in l.lower()]
        exact = any(l.lower() == f for l in self.labels)
        self._sel = min(self._sel, max(0, len(self._shown) - (0 if (f and not exact) else 1)))
        for i, name in enumerate(self._shown):
            b = Gtk.Button()
            b.set_can_focus(False)
            b.add_css_class("pick-row")
            if i == self._sel:
                b.add_css_class("sel")
            on = name in self.current
            glyph = ("" if on else "") if self.mode == "label" else ""
            row = hbox(8, label(glyph, "accent-text" if on else "muted"), label(name, ellipsize=True, hexpand=True))
            b.set_child(row)
            b.connect("clicked", lambda _b, n=name: self._pick(n))
            self.rows.append(b)
        if f and not exact:
            b = Gtk.Button()
            b.set_can_focus(False)
            b.add_css_class("pick-row")
            if self._sel == len(self._shown):
                b.add_css_class("sel")
            b.set_child(hbox(8, label("", "accent-text"),
                             label(f'create "{self.entry.get_text().strip()}"', ellipsize=True)))
            b.connect("clicked", lambda _b: self._create())
            self.rows.append(b)

    def _pick(self, name):
        if self.mode == "move":
            self.popdown()
            self.on_move(name)
            return
        on = name not in self.current
        (self.current.add if on else self.current.discard)(name)
        self.on_toggle(name, on)
        self._draw()

    def _create(self):
        name = self.entry.get_text().strip()
        if not name:
            return
        self.popdown()
        self.on_create(name, self.mode)

    def _activate(self, *_):
        if self._sel < len(self._shown):
            self._pick(self._shown[self._sel])
        else:
            self._create()

    def _key(self, _c, keyval, _code, _state):
        n = len(self._shown) + (1 if self.entry.get_text().strip() and
                                not any(l.lower() == self.entry.get_text().strip().lower() for l in self.labels) else 0)
        if keyval in (Gdk.KEY_Down, Gdk.KEY_Up) and n:
            self._sel = (self._sel + (1 if keyval == Gdk.KEY_Down else -1)) % n
            self._draw()
            return True
        if keyval == Gdk.KEY_Escape:
            self.popdown()
            return True
        return False

    def open(self):
        self.popup()
        self.entry.grab_focus()
