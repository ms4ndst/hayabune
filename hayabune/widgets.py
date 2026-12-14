"""Shared widgets: the rice's boxed "fieldset" panel and small helpers."""
from gi.repository import Gtk, Pango


def label(text="", cls=None, xalign=0.0, ellipsize=False, wrap=False, hexpand=False, markup=False):
    lb = Gtk.Label()
    if markup:
        lb.set_markup(text)
    else:
        lb.set_text(text)
    lb.set_xalign(xalign)
    if ellipsize:
        lb.set_ellipsize(Pango.EllipsizeMode.END)
    if wrap:
        lb.set_wrap(True)
        lb.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if hexpand:
        lb.set_hexpand(True)
    for c in (cls or "").split():
        lb.add_css_class(c)
    return lb


def button(text, tooltip=None, cls=None, cb=None, *args):
    b = Gtk.Button(label=text)
    if tooltip:
        b.set_tooltip_text(tooltip)
    for c in (cls or "").split():
        b.add_css_class(c)
    if cb:
        b.connect("clicked", lambda _b: cb(*args))
    return b


def hbox(spacing=6, *children, cls=None):
    b = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing)
    for c in children:
        b.append(c)
    for c in (cls or "").split():
        b.add_css_class(c)
    return b


def vbox(spacing=6, *children, cls=None):
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
    for c in children:
        b.append(c)
    for c in (cls or "").split():
        b.add_css_class(c)
    return b


def clear(box):
    child = box.get_first_child()
    while child:
        nxt = child.get_next_sibling()
        box.remove(child)
        child = nxt


class Fieldset(Gtk.Overlay):
    """A bordered box whose title sits in the top border, like the rice's popups."""

    def __init__(self, title, child=None, accent=False):
        super().__init__()
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.box.add_css_class("fieldset")
        self.box.set_margin_top(8)
        self.set_child(self.box)
        self.title = Gtk.Label(label=title.upper())
        self.title.add_css_class("fieldset-title")
        self.title.set_halign(Gtk.Align.START)
        self.title.set_valign(Gtk.Align.START)
        self.title.set_margin_start(12)
        self.add_overlay(self.title)
        self.set_accent(accent)
        if child:
            self.box.append(child)

    def set_title(self, t):
        self.title.set_text(t.upper())

    def set_accent(self, on):
        for w in (self.box, self.title):
            (w.add_css_class if on else w.remove_css_class)("accent")

    def append(self, w):
        self.box.append(w)
