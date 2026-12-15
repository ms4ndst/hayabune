"""Rich-text editor: a contenteditable page in WebKit plus a GTK format bar.

The page has a strict Content-Security-Policy (no scripts at all), so pasted
or quoted HTML can never run code. Our own commands run in an isolated
script world ("hayabune"), which shares the DOM but isn't bound by the page's
CSP. The editing surface is the same light "paper" the reader uses for HTML
mail, so what you see is close to what the recipient gets.
"""
import base64
import json
import mimetypes
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
gi.require_version("JavaScriptCore", "6.0")
from gi.repository import Gdk, GLib, Gtk, WebKit  # noqa: E402

from .widgets import button, hbox, label, vbox  # noqa: E402

WORLD = "hayabune"
MAX_IMAGE = 5 * 1024 * 1024


def _page(p, html, placeholder, remote_images):
    img = "data: blob: cid:" + (" https: http:" if remote_images else "")
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src {img}; style-src 'unsafe-inline'; font-src data:;">
<style>
html,body{{margin:0;height:100%;background:{p['paper']};}}
#ed{{min-height:100%;box-sizing:border-box;padding:14px 18px 40px 18px;outline:none;color:{p['ink']};
  font:14px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;overflow-wrap:anywhere;caret-color:{p['accent']};}}
#ed:empty:before{{content:attr(data-ph);color:#8b8b8b;}}
#ed img{{max-width:100%;height:auto;}}
#ed img[data-hb-src]{{display:inline-block;min-width:16px;min-height:16px;background:#eee;}}
#ed blockquote{{margin:0 0 0 .8ex;border-left:2px solid #c9c9c9;padding-left:1ex;color:#555;}}
#ed a{{color:#1a62c7;}}
#ed .gmail_signature{{color:#555;}}
::selection{{background:{p['accent']}55;}}
</style></head><body><div id="ed" contenteditable="true" spellcheck="true" data-ph="{placeholder}">{html}</div></body></html>"""


class RichEditor(Gtk.Box):
    def __init__(self, palette, html="", placeholder="", remote_images=True):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.remote_images = remote_images
        self.placeholder = placeholder
        self._ready = False
        self._released = False
        self._queue = []
        self.web = WebKit.WebView(network_session=WebKit.NetworkSession.new_ephemeral())
        s = self.web.get_settings()
        s.set_enable_javascript(True)          # page CSP still blocks every page script
        s.set_enable_javascript_markup(False)  # and <script> tags are ignored outright
        s.set_javascript_can_access_clipboard(False)
        s.set_enable_developer_extras(False)
        s.set_enable_page_cache(False)
        self.web.set_vexpand(True)
        self.web.set_hexpand(True)
        self._handlers = [self.web.connect("decide-policy", self._decide),
                          self.web.connect("context-menu", self._context_menu),
                          self.web.connect("load-changed", self._loaded)]
        self.append(self.web)
        self.set_content(palette, html)

    def release(self):
        """End this editor's web process (60-80 MB) as its window closes,
        rather than whenever WebKit gets round to it, and let go of the view's
        handlers, which WebKit keeps past the window."""
        if self._released:
            return
        self._released, self._ready = True, False
        self._queue.clear()
        self.web.terminate_web_process()
        # WebKit keeps the view referenced past its window; without these
        # handlers it no longer holds the editor (and its window) in memory
        for h in self._handlers:
            self.web.disconnect(h)
        self._handlers = []

    # content
    def set_content(self, palette, html):
        self._ready = False
        self.web.set_background_color(_rgba(palette["paper"]))
        self.web.load_html(_page(palette, html, self.placeholder, self.remote_images), None)

    def _loaded(self, _w, event):
        if event == WebKit.LoadEvent.FINISHED:
            self._ready = True
            self._js("document.execCommand('styleWithCSS', false, false);"
                     "document.execCommand('defaultParagraphSeparator', false, 'div');")
            for js, cb in self._queue:
                self._js(js, cb)
            self._queue.clear()

    def _decide(self, _w, decision, kind):
        if kind == WebKit.PolicyDecisionType.RESPONSE:
            return False
        uri = decision.get_navigation_action().get_request().get_uri() or ""
        if kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION and uri.startswith(("about:", "data:")):
            return False
        decision.ignore()  # links and dropped files never navigate the editor
        return True

    def _context_menu(self, _w, menu, _hit):
        # Keep spelling suggestions and clipboard items; drop "open link", "inspect" etc.
        keep = {WebKit.ContextMenuAction.SPELLING_GUESS, WebKit.ContextMenuAction.NO_GUESSES_FOUND,
                WebKit.ContextMenuAction.IGNORE_SPELLING, WebKit.ContextMenuAction.LEARN_SPELLING,
                WebKit.ContextMenuAction.CUT, WebKit.ContextMenuAction.COPY,
                WebKit.ContextMenuAction.PASTE, WebKit.ContextMenuAction.PASTE_AS_PLAIN_TEXT,
                WebKit.ContextMenuAction.SELECT_ALL, WebKit.ContextMenuAction.UNDO,
                WebKit.ContextMenuAction.REDO, WebKit.ContextMenuAction.INPUT_METHODS,
                WebKit.ContextMenuAction.UNICODE}
        for item in list(menu.get_items()):
            if item.get_stock_action() not in keep and not item.is_separator():
                menu.remove(item)
        return False

    def _js(self, js, cb=None):
        if self._released:
            return
        if not self._ready:
            self._queue.append((js, cb))
            return

        def done(web, res):
            try:
                val = web.evaluate_javascript_finish(res)
            except GLib.Error as e:
                print("editor js:", e.message)
                val = None
            if cb:
                cb(val.to_string() if val is not None and not val.is_undefined() else "")
        self.web.evaluate_javascript(js, -1, WORLD, None, None, done)

    def get_html(self, cb):
        self._js("document.getElementById('ed').innerHTML", cb)

    def focus(self, at_start=True):
        self.web.grab_focus()
        js = ("var e=document.getElementById('ed');e.focus();"
              "var r=document.createRange();r.selectNodeContents(e);r.collapse(%s);"
              "var s=getSelection();s.removeAllRanges();s.addRange(r);") % ("true" if at_start else "false")
        self._js(js)

    # commands
    def exec(self, cmd, arg=None):
        self.web.grab_focus()
        self._js("document.getElementById('ed').focus();document.execCommand(%s,false,%s);"
                 % (json.dumps(cmd), json.dumps(arg)))

    def insert_text(self, text):
        self.exec("insertText", text)

    def insert_html(self, html):
        self.exec("insertHTML", html)

    def block(self, tag):
        self.exec("formatBlock", tag)

    def link(self, url):
        url = url.strip()
        if not url:
            return
        if "@" in url and ":" not in url:
            url = "mailto:" + url
        elif ":" not in url:
            url = "https://" + url
        u = json.dumps(url)
        self.web.grab_focus()
        self._js("document.getElementById('ed').focus();var s=getSelection();"
                 f"if(s.isCollapsed){{var a=document.createElement('a');a.href={u};a.textContent={u};"
                 "s.getRangeAt(0).insertNode(a);s.collapse(a,1);}"
                 f"else{{document.execCommand('createLink',false,{u});}}")

    def insert_image_file(self, path, on_error=None):
        try:
            size = os.path.getsize(path)
            if size > MAX_IMAGE:
                raise ValueError(f"{os.path.basename(path)} is larger than 5 MB")
            ctype = mimetypes.guess_type(path)[0] or ""
            if not ctype.startswith("image/"):
                raise ValueError(f"{os.path.basename(path)} is not an image")
            with open(path, "rb") as f:
                data = base64.b64encode(f.read()).decode()
        except (OSError, ValueError) as e:
            if on_error:
                on_error(str(e))
            return
        self.insert_html(f'<img src="data:{ctype};base64,{data}" alt="{json.dumps(os.path.basename(path))[1:-1]}">')


class FormatBar(Gtk.Box):
    """Toolbar driving a RichEditor. Buttons don't take focus, so the
    editor keeps its selection while you click them."""

    def __init__(self, editor, parent_window, on_error=None, extra=None):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        self.add_css_class("formatbar")
        self.ed = editor
        self.win = parent_window
        self.on_error = on_error or (lambda _m: None)
        groups = [
            [("", "Bold  (ctrl+b)", lambda: editor.exec("bold")),
             ("", "Italic  (ctrl+i)", lambda: editor.exec("italic")),
             ("", "Underline  (ctrl+u)", lambda: editor.exec("underline")),
             ("", "Strikethrough", lambda: editor.exec("strikeThrough"))],
            [("", "Bulleted list", lambda: editor.exec("insertUnorderedList")),
             ("", "Numbered list", lambda: editor.exec("insertOrderedList")),
             ("", "Quote", lambda: editor.block("blockquote")),
             ("", "Clear formatting", self._clear)],
            [("", "Link  (ctrl+k)", self.ask_link),
             ("", "Insert image", self.pick_image),
             ("", "Emoji  (ctrl+.)", self.emoji)],
        ]
        for i, g in enumerate(groups):
            if i:
                sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
                sep.set_margin_start(4)
                sep.set_margin_end(4)
                self.append(sep)
            for glyph, tip, cb in g:
                b = button(glyph, tip, "icon fmt", cb)
                b.set_focus_on_click(False)
                b.set_can_focus(False)
                self.append(b)
                if glyph == "":
                    self._link_btn = b
                if glyph == "":
                    self._emoji_btn = b
        if extra:
            spacer = Gtk.Box()
            spacer.set_hexpand(True)
            self.append(spacer)
            for w in extra:
                self.append(w)

    def _clear(self):
        self.ed.exec("removeFormat")
        self.ed.block("div")

    def emoji(self, target_entry=None):
        chooser = Gtk.EmojiChooser()
        chooser.set_parent(self._emoji_btn)
        chooser.connect("closed", lambda c: GLib.idle_add(c.unparent))

        def picked(_c, text):
            if target_entry is not None:
                pos = target_entry.get_position()
                target_entry.insert_text(text, pos)
                target_entry.set_position(pos + len(text))
            else:
                self.ed.insert_text(text)
        chooser.connect("emoji-picked", picked)
        chooser.popup()

    def ask_link(self):
        pop = Gtk.Popover()
        pop.set_parent(self._link_btn)
        pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
        entry = Gtk.Entry()
        entry.set_placeholder_text("https://…  or  name@example.com")
        entry.set_size_request(320, -1)

        def apply(*_a):
            url = entry.get_text()
            pop.popdown()
            self.ed.link(url)
        entry.connect("activate", apply)
        box = vbox(6, label("LINK", "fieldset-title"), entry)
        box.append(hbox(6, button("add link", None, "primary", apply)))
        pop.set_child(box)
        pop.popup()
        entry.grab_focus()

    def pick_image(self):
        d = Gtk.FileDialog()
        f = Gtk.FileFilter()
        f.set_name("Images")
        f.add_mime_type("image/*")
        from gi.repository import Gio
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(f)
        d.set_filters(filters)

        def done(dialog, res):
            try:
                gf = dialog.open_finish(res)
            except GLib.Error:
                return
            self.ed.insert_image_file(gf.get_path(), self.on_error)
        d.open(self.win, None, done)

    def handle_key(self, keyval, state):
        """Shortcuts WebKit doesn't provide itself. Returns True if handled."""
        if not state & Gdk.ModifierType.CONTROL_MASK:
            return False
        if keyval == Gdk.KEY_k:
            self.ask_link()
            return True
        if keyval in (Gdk.KEY_period, Gdk.KEY_semicolon):
            self.emoji()
            return True
        return False


def _rgba(h):
    c = Gdk.RGBA()
    c.parse(h)
    return c
