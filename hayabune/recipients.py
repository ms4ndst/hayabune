"""Recipient field with address-book suggestions (comma-separated list)."""
from email.utils import getaddresses

from gi.repository import Gdk, GLib, Gtk

from .textutil import show_addr
from .widgets import clear, hbox, label, vbox


class RecipientEntry(Gtk.Entry):
    def __init__(self, book, text="", placeholder=""):
        super().__init__()
        self.book = book
        self.set_text(text)
        self.set_placeholder_text(placeholder)
        self._hits = []
        self._sel = 0
        self._muted = False
        self.pop = Gtk.Popover()
        self.pop.set_autohide(False)
        self.pop.set_has_arrow(False)
        self.pop.set_position(Gtk.PositionType.BOTTOM)
        self.pop.set_parent(self)
        self.pop.add_css_class("suggest")
        self.list = vbox(0)
        self.pop.set_child(self.list)
        self.connect("changed", self._changed)
        self.connect("destroy", lambda *_: self.pop.unparent())
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        focus = Gtk.EventControllerFocus()
        focus.connect("leave", lambda *_: GLib.timeout_add(150, self._hide))
        self.add_controller(focus)

    def _token(self):
        text = self.get_text()
        cut = max(text.rfind(","), text.rfind(";"))
        return text[cut + 1:].strip(), cut

    def _changed(self, *_):
        if self._muted or not self.book:
            return
        tok, _cut = self._token()
        have = {a.lower() for _n, a in getaddresses([self.get_text()]) if a}
        self._hits = self.book.search(tok, exclude=have) if len(tok) >= 1 else []
        self._sel = 0
        self._draw()

    def _draw(self):
        clear(self.list)
        if not self._hits:
            self.pop.popdown()
            return
        for i, (name, addr) in enumerate(self._hits):
            row = Gtk.Button()
            row.set_can_focus(False)
            row.add_css_class("suggest-row")
            if i == self._sel:
                row.add_css_class("sel")
            b = hbox(10)
            b.append(label(name or addr, "suggest-name", ellipsize=True))
            if name:
                b.append(label(addr, "suggest-addr", ellipsize=True, hexpand=True))
            row.set_child(b)
            row.connect("clicked", lambda _b, i=i: self._accept(i))
            self.list.append(row)
        self.pop.set_size_request(max(self.get_width(), 360), -1)
        self.pop.popup()
        self.pop.present()  # already open: popup() alone does not ask for the new size

    def _hide(self):
        self.pop.popdown()
        return False

    def _accept(self, i):
        name, addr = self._hits[i]
        text = self.get_text()
        _tok, cut = self._token()
        head = text[:cut + 1] if cut >= 0 else ""
        new = (head + " " if head else "") + show_addr(name, addr) + ", "
        self._muted = True
        self.set_text(new.lstrip())
        self.set_position(-1)
        self._muted = False
        self._hits = []
        self.pop.popdown()
        self.grab_focus_without_selecting()

    def _key(self, _c, keyval, _code, _state):
        if not self._hits or not self.pop.get_visible():
            return False
        if keyval in (Gdk.KEY_Down, Gdk.KEY_Up):
            self._sel = (self._sel + (1 if keyval == Gdk.KEY_Down else -1)) % len(self._hits)
            self._draw()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_Tab):
            self._accept(self._sel)
            return True
        if keyval == Gdk.KEY_Escape:
            self._hits = []
            self.pop.popdown()
            return True
        return False
