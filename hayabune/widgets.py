"""Shared widgets: the rice's boxed "fieldset" panel and small helpers."""
from gi.repository import GObject, Gtk, Pango

from . import collect


def label(text="", cls=None, xalign=0.0, ellipsize=False, wrap=False, hexpand=False, markup=False, max_chars=0):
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
    if max_chars:  # without this a wrapping label still asks for its longest line
        lb.set_max_width_chars(max_chars)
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


_CONTAINERS = (Gtk.Box, Gtk.Overlay, Gtk.Grid, Gtk.CenterBox, Gtk.FlowBox, Gtk.FlowBoxChild,
               Gtk.ListBox, Gtk.ListBoxRow, Gtk.Stack, Gtk.Revealer, Gtk.Frame, Gtk.Paned)


def _parts(w):
    """The children to tear down ourselves: those of plain containers and of
    our own widget classes; a button's or popover's content. Other widgets
    (entries, calendars, scrolled windows with the viewport they made...)
    dispose their own insides."""
    if isinstance(w, (Gtk.ScrolledWindow, Gtk.Viewport)):
        return []
    if isinstance(w, (Gtk.Button, Gtk.Popover, Gtk.MenuButton)):
        c = w.get_child() if not isinstance(w, Gtk.MenuButton) else w.get_popover()
        return [c] if c is not None else []
    if not (isinstance(w, _CONTAINERS) or type(w).__module__.startswith("hayabune")):
        return []
    kids, ch = [], w.get_first_child()
    while ch is not None:
        kids.append(ch)
        ch = ch.get_next_sibling()
    return kids


def _dispose_tree(w):
    """Dispose a detached widget tree, parents first: a disposed widget lets
    go of its children, then each child goes too, with its controllers and
    handlers, so cycles through GTK (handlers that are our methods) come apart."""
    kids = _parts(w)
    w.run_dispose()
    # controllers (drop targets, key handlers) stay until the widget is freed,
    # and their handlers are often ours: take them off, with the widget's own
    ctrls = w.observe_controllers()
    for c in [ctrls.get_item(i) for i in range(ctrls.get_n_items())]:
        GObject.signal_handlers_destroy(c)
        w.remove_controller(c)
    GObject.signal_handlers_destroy(w)
    for k in kids:
        if k.get_parent() is not None:
            continue  # still held by a parent that keeps it (its own business)
        _dispose_tree(k)


class FreeingWindow(Gtk.Window):
    """A window that lets go of its widgets when it closes.

    Each widget holds its signal handlers, and handlers like a button's
    "clicked" are methods of the window: a cycle through GTK that Python's
    garbage collector can't break while the widgets hang off the window. So a
    closed window, editor and all, stayed in memory for good (about 2.5 MB per
    compose window). On close this takes the widget tree and our own event
    controllers off the window (and the focus, which GTK holds a chain of
    references for), which breaks the cycle, and everything is freed.
    """

    def add_controller(self, controller):
        self.__dict__.setdefault("_own_controllers", []).append(controller)
        super().add_controller(controller)

    def do_close_request(self):
        # runs only if no close-request handler kept the window open
        self.destroy()
        return True

    def destroy(self):
        if getattr(self, "_freed", False):
            return
        self._freed = True
        self.set_focus(None)  # GTK keeps the focus chain (window to focused field) referenced
        tree = self.get_child()
        super().destroy()
        self.set_child(None)
        if tree is not None:
            _dispose_tree(tree)
        for c in self.__dict__.pop("_own_controllers", []):  # keys, drag and drop: their handlers are ours too
            self.remove_controller(c)
        GObject.signal_handlers_destroy(self)  # e.g. our close-request handler, a method of this window
        collect.soon()  # free it now the cycle is broken, on this thread (see collect.py)
