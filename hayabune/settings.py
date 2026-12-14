"""Settings window: the email signature."""
from gi.repository import Gdk, GLib, Gtk

from .editor import FormatBar, RichEditor
from .widgets import Fieldset, button, hbox, label, vbox


class SettingsWindow(Gtk.Window):
    def __init__(self, win):
        super().__init__(transient_for=win, title="Hayabune · settings")
        self.win = win
        self.set_default_size(760, 560)
        bar = Gtk.HeaderBar()
        bar.set_title_widget(label("SETTINGS", "view-title"))
        self.set_titlebar(bar)

        root = vbox(12, cls="compose")
        body = vbox(8)
        body.append(label(f"Added to the messages you send from {win.me}. Format it, insert a logo, "
                          "or paste the signature you use in Gmail.", "muted", wrap=True))
        self.editor = RichEditor(win.palette, win.settings.get("signature_html", ""),
                                 placeholder="your name · title · phone…", remote_images=True)
        self.fmt = FormatBar(self.editor, self, on_error=self._error)
        body.append(self.fmt)
        frame = vbox(0, self.editor, cls="compose-body")
        frame.set_size_request(-1, 220)
        frame.set_vexpand(True)
        frame.set_overflow(Gtk.Overflow.HIDDEN)
        body.append(frame)
        self.new = Gtk.CheckButton(label="Add to new messages")
        self.new.set_active(win.settings.get("signature_new", True))
        self.reply = Gtk.CheckButton(label="Add to replies and forwards")
        self.reply.set_active(win.settings.get("signature_reply", True))
        body.append(hbox(18, self.new, self.reply))
        sig = Fieldset("signature", body)
        sig.set_vexpand(True)
        root.append(sig)

        foot = hbox(8)
        self.hint = label("ctrl+s save  ·  esc close", "hints", hexpand=True)
        foot.append(self.hint)
        foot.append(button("close", None, "outlined", self.close))
        foot.append(button("  save", "Save  (ctrl+s)", "primary", self.save))
        root.append(foot)
        self.set_child(root)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        self.connect("close-request", self._close_request)
        self._saved = None
        self._closing = False
        self.editor.get_html(lambda h: setattr(self, "_saved", h))  # baseline, once loaded
        GLib.timeout_add(250, lambda: (self.editor.focus(at_start=False), False)[1])

    def _key(self, _c, keyval, _code, state):
        if state & Gdk.ModifierType.CONTROL_MASK and keyval == Gdk.KEY_s:
            self.save()
            return True
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        return self.fmt.handle_key(keyval, state)

    def _error(self, msg):
        self.hint.set_text(msg)
        self.hint.add_css_class("error")

    def save(self, then_close=False):
        def got(html):
            from .textutil import html_to_text
            empty = not html_to_text(html).strip() and "<img" not in html
            s = self.win.settings
            s["signature_html"] = "" if empty else html
            s["signature_new"] = self.new.get_active()
            s["signature_reply"] = self.reply.get_active()
            self.win.save_settings()
            self._saved = html
            self.hint.remove_css_class("error")
            self.hint.set_text("saved ")
            if then_close:
                self._closing = True
                self.destroy()
        self.editor.get_html(got)

    def _close_request(self, _w):
        if self._closing:
            return False
        s = self.win.settings
        toggles_changed = (self.new.get_active() != s.get("signature_new", True)
                           or self.reply.get_active() != s.get("signature_reply", True))

        def got(html):
            if html == self._saved and not toggles_changed:
                self._closing = True
                self.destroy()
            else:
                self.save(then_close=True)  # closing keeps your edits, like Gmail's settings
        self.editor.get_html(got)
        return True
