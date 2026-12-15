"""Attachment preview: images, PDFs and text inside Hayabune; anything else
can be opened in its own app or saved.

Images and PDFs are decoded locally (GDK and Poppler), like any desktop viewer
does; nothing is sent anywhere. "open in app" writes a private copy under
$XDG_RUNTIME_DIR/hayabune (readable only by you, gone at logout).
"""
import os
import re

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from .textutil import human_size  # noqa: E402
from .widgets import FreeingWindow, button, hbox, label, vbox  # noqa: E402

MAX_PDF_PAGES = 60
MAX_TEXT = 1024 * 1024
TEXT_TYPES = ("application/json", "application/xml", "application/x-yaml", "application/x-sh",
              "application/javascript", "text/calendar")


def kind(att):
    ct = (att.ctype or "").lower()
    name = att.filename.lower()
    if ct.startswith("image/") and ct not in ("image/tiff",) or name.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
        return "image"
    if ct == "application/pdf" or name.endswith(".pdf"):
        return "pdf"
    if ct.startswith("text/") or ct in TEXT_TYPES or name.endswith((".txt", ".csv", ".md", ".log", ".json")):
        return "text"
    return "other"


def thumbnail(att, size=360):
    """A small PNG of an image attachment for the reader, or None."""
    if hasattr(att, "_thumb"):
        return att._thumb
    att._thumb = None
    if kind(att) == "image" and att.size <= 25 * 1024 * 1024:
        try:
            from gi.repository import GdkPixbuf
            loader = GdkPixbuf.PixbufLoader()
            loader.write(att.data)
            loader.close()
            pb = loader.get_pixbuf()
            if pb:
                s = min(1.0, size / max(pb.get_width(), pb.get_height()))
                pb = pb.scale_simple(max(1, int(pb.get_width() * s)), max(1, int(pb.get_height() * s)),
                                     GdkPixbuf.InterpType.BILINEAR)
                ok, buf = pb.save_to_bufferv("png", [], [])
                att._thumb = bytes(buf) if ok else None
        except GLib.Error:
            att._thumb = None
    return att._thumb


def open_in_app(att, parent):
    """A private copy, opened with the default app for its type."""
    d = os.path.join(GLib.get_user_runtime_dir(), "hayabune", "open")
    os.makedirs(d, mode=0o700, exist_ok=True)
    name = re.sub(r"[/\\\0]", "_", att.filename).lstrip(".") or "attachment"
    path = os.path.join(d, name)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(att.data)
    Gtk.FileLauncher.new(Gio.File.new_for_path(path)).launch(parent, None, None, None)


class Preview(FreeingWindow):
    """One conversation's attachments, one at a time: ← → to move."""

    def __init__(self, win, atts, index, on_save):
        super().__init__(title="Hayabune · attachment")
        self.win, self.atts, self.i, self.on_save = win, atts, index, on_save
        self.set_transient_for(win)
        self.set_default_size(1100, 820)
        self.add_css_class("preview")
        self._job = None

        head = hbox(8)
        head.add_css_class("preview-head")
        self.prev_btn = button("", "Previous  (←)", "icon", self.step, -1)
        self.next_btn = button("", "Next  (→)", "icon", self.step, 1)
        self.name = label("", "preview-name", ellipsize=True)
        self.meta = label("", "muted", hexpand=True, xalign=0)
        head.append(self.prev_btn)
        head.append(self.next_btn)
        head.append(self.name)
        head.append(self.meta)
        head.append(button("  open in app", "Open with its app  (o)", "outlined", self.open_app))
        head.append(button("  save", "Save  (s)", "outlined", self.save))
        head.append(button("", "Close  (esc)", "icon", self.close))

        self.body = Gtk.ScrolledWindow()
        self.body.set_vexpand(True)
        self.set_child(vbox(0, head, self.body))

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        self.show_att()

    def _key(self, _c, kv, _code, state):
        if kv == Gdk.KEY_Escape:
            self.close()
        elif kv in (Gdk.KEY_Left, Gdk.KEY_k, Gdk.KEY_h):
            self.step(-1)
        elif kv in (Gdk.KEY_Right, Gdk.KEY_j, Gdk.KEY_l):
            self.step(1)
        elif kv == Gdk.KEY_s:
            self.save()
        elif kv == Gdk.KEY_o:
            self.open_app()
        else:
            return False
        return True

    def step(self, d):
        if len(self.atts) > 1:
            self.i = (self.i + d) % len(self.atts)
            self.show_att()

    def save(self):
        self.on_save(self.atts[self.i])

    def open_app(self):
        try:
            open_in_app(self.atts[self.i], self)
        except OSError as e:
            self.meta.set_text(str(e))

    # ── the attachment itself ───────────────────────────────────────────
    def show_att(self):
        if self._job:
            GLib.source_remove(self._job)
            self._job = None
        a = self.atts[self.i]
        self.name.set_text(a.filename)
        many = len(self.atts) > 1
        self.prev_btn.set_visible(many)
        self.next_btn.set_visible(many)
        self.meta.set_text(human_size(a.size) + (f"  ·  {self.i + 1} of {len(self.atts)}" if many else ""))
        self.kind = kind(a)
        try:
            getattr(self, "_show_" + self.kind)(a)
        except (ValueError, ImportError) as e:
            if self.kind != "pdf":
                raise
            self._show_other(a, "PDF preview needs Poppler: sudo dnf install poppler-glib")
        except Exception as e:  # a broken file: say so, keep save / open
            self._show_other(a, f"can't show this file here ({e.__class__.__name__})")

    def _show_image(self, a):
        tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(a.data))
        pic = Gtk.Picture.new_for_paintable(tex)
        pic.set_content_fit(Gtk.ContentFit.SCALE_DOWN)
        pic.set_can_shrink(True)
        pic.add_css_class("preview-paper")
        self.body.set_child(pic)

    def _show_pdf(self, a):
        gi.require_version("Poppler", "0.18")
        from gi.repository import Poppler
        doc = Poppler.Document.new_from_bytes(GLib.Bytes.new(a.data), None)
        pages = vbox(16)
        pages.set_halign(Gtk.Align.CENTER)
        pages.set_margin_top(16)
        pages.set_margin_bottom(16)
        self.body.set_child(pages)
        n = doc.get_n_pages()
        self.meta.set_text(self.meta.get_text() + f"  ·  {n} page{'s' if n != 1 else ''}")
        state = {"p": 0}

        def next_page():  # one page per idle turn: the window stays responsive
            p = state["p"]
            if p >= min(n, MAX_PDF_PAGES):
                if n > MAX_PDF_PAGES:
                    pages.append(label(f"the first {MAX_PDF_PAGES} pages · open in app for the rest", "muted"))
                self._job = None
                return False
            pages.append(self._pdf_page(doc.get_page(p)))
            state["p"] = p + 1
            return True
        self._job = GLib.idle_add(next_page)

    def _pdf_page(self, page):
        import cairo
        w, h = page.get_size()
        scale = 860 / w * max(1, self.get_scale_factor())
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(w * scale), int(h * scale))
        cr = cairo.Context(surf)
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.scale(scale, scale)
        page.render(cr)
        surf.flush()
        tex = Gdk.MemoryTexture.new(surf.get_width(), surf.get_height(), Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                                    GLib.Bytes.new(bytes(surf.get_data())), surf.get_stride())
        pic = Gtk.Picture.new_for_paintable(tex)
        pic.set_size_request(860, int(860 * h / w))
        pic.set_can_shrink(False)
        pic.add_css_class("preview-paper")
        return pic

    def _show_text(self, a):
        tv = Gtk.TextView()
        tv.set_editable(False)
        tv.set_monospace(True)
        tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        tv.add_css_class("preview-text")
        text = a.data[:MAX_TEXT].decode("utf-8", errors="replace")
        if a.size > MAX_TEXT:
            text += "\n\n… (the first 1 MB; open in app for the rest)"
        tv.get_buffer().set_text(text)
        self.body.set_child(tv)

    def _show_other(self, a, note=None):
        box = vbox(10)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)
        box.append(label("", "preview-icon"))
        box.append(label(a.filename, "preview-name"))
        box.append(label(note or f"{a.ctype or 'file'} · no preview here", "muted"))
        box.append(hbox(8, button("  open in app", "Open with its app  (o)", "primary", self.open_app),
                        button("  save", "Save  (s)", "outlined", self.save)))
        self.body.set_child(box)
