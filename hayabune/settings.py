"""Settings window: signature, theme, meeting reminders, default mail app."""
import subprocess

from gi.repository import Gdk, GLib, Gtk

from . import theme

from .editor import FormatBar, RichEditor
from .widgets import Fieldset, FreeingWindow, button, hbox, label, vbox


class SettingsWindow(FreeingWindow):
    def __init__(self, win):
        super().__init__(transient_for=win, title="Hayabune · settings")
        self.win = win
        self.set_default_size(780, 860)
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
        root.append(Fieldset("general", self._general()))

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
        self.closed = False
        self.editor.get_html(lambda h: setattr(self, "_saved", h))  # baseline, once loaded
        GLib.timeout_add(250, lambda: (self.editor.focus(at_start=False), False)[1])

    def destroy(self):
        # end the editor's web process now; FreeingWindow then frees the rest
        self.editor.release()
        super().destroy()
        if getattr(self.win, "_settings_win", None) is self:
            self.win._settings_win = None

    def _general(self):
        grid = Gtk.Grid(column_spacing=14, row_spacing=10)
        # theme: applies at once (config.toml is watched)
        self.themes = theme.available()
        cur = theme.selected()
        if cur not in self.themes:
            self.themes.append(cur)
        names = [t + ("  (desktop rice)" if t == "rice" else "") for t in self.themes]
        dd = Gtk.DropDown.new_from_strings(names)
        dd.set_selected(self.themes.index(cur))
        dd.connect("notify::selected", self._theme_changed)
        grid.attach(label("theme", "field-label"), 0, 0, 1, 1)
        grid.attach(dd, 1, 0, 1, 1)
        note = "follows your desktop" if cur == "rice" else ""
        self.theme_note = label(note, "muted", hexpand=True)
        grid.attach(self.theme_note, 2, 0, 1, 1)
        # reminders
        self.remind_opts = [0, 1, 5, 10, 15, 30]
        rd = Gtk.DropDown.new_from_strings(["off"] + [f"{m} min before" for m in self.remind_opts[1:]])
        cur_m = int(self.win.settings.get("reminder_minutes", 5))
        rd.set_selected(self.remind_opts.index(cur_m) if cur_m in self.remind_opts else 2)
        rd.connect("notify::selected", self._remind_changed)
        grid.attach(label("reminders", "field-label"), 0, 1, 1, 1)
        grid.attach(rd, 1, 1, 1, 1)
        self.remind_note = label("", "muted", wrap=True)
        self._remind_note()
        grid.attach(self.remind_note, 2, 1, 1, 1)
        # read state
        self.read_opts = ["open", "manual"]
        rd2 = Gtk.DropDown.new_from_strings(["when I open it", "only when I mark it"])
        rd2.set_selected(1 if self.win.settings.get("mark_read", "open") == "manual" else 0)
        rd2.connect("notify::selected", self._read_changed)
        grid.attach(label("mark read", "field-label"), 0, 4, 1, 1)
        grid.attach(rd2, 1, 4, 1, 1)
        grid.attach(label("ctrl+i / shift+i mark read, shift+u unread", "muted"), 2, 4, 1, 1)
        # remote images
        self.img_opts = ["always", "ask"]
        im = Gtk.DropDown.new_from_strings(["load automatically", "ask first"])
        im.set_selected(1 if self.win.settings.get("remote_images", "always") == "ask" else 0)
        im.connect("notify::selected", self._images_changed)
        grid.attach(label("images", "field-label"), 0, 2, 1, 1)
        grid.attach(im, 1, 2, 1, 1)
        grid.attach(label("remote images in mail (never in spam; no cookies or referrer sent)", "muted"), 2, 2, 1, 1)
        # default mail app
        self.mailto_btn = button("make default", "Open mailto: links in Hayabune", "outlined", self._make_default)
        self.mailto_note = label("", "muted")
        grid.attach(label("mail links", "field-label"), 0, 3, 1, 1)
        grid.attach(self.mailto_btn, 1, 3, 1, 1)
        grid.attach(self.mailto_note, 2, 3, 1, 1)
        self._check_default()
        # spelling (compose + signature)
        from . import spell
        self.spell_btn = Gtk.MenuButton()
        self.spell_btn.add_css_class("outlined")
        box = vbox(2)
        langs = spell.installed()
        chosen = set(spell.chosen(self.win.settings))
        self._spell_checks = {}
        for code in langs:
            cb = Gtk.CheckButton(label=spell.name(code))
            cb.set_active(code in chosen)
            cb.connect("toggled", self._spell_changed)
            self._spell_checks[code] = cb
            box.append(cb)
        if not langs:
            box.append(label("no dictionaries installed", "muted"))
        box.append(label("more: sudo dnf install hunspell-sv\n(Swedish; hunspell-de, -fr, -nb … likewise)",
                         "muted", wrap=True))
        pop = Gtk.Popover()
        pop.set_child(box)
        self.spell_btn.set_popover(pop)
        self._spell_label()
        grid.attach(label("spelling", "field-label"), 0, 5, 1, 1)
        grid.attach(self.spell_btn, 1, 5, 1, 1)
        grid.attach(label("languages checked as you write (pick several for mixed mail)", "muted"), 2, 5, 1, 1)
        # closing the window
        bg = Gtk.DropDown.new_from_strings(["keep running", "quit"])
        bg.set_selected(0 if self.win.settings.get("background", True) else 1)
        bg.connect("notify::selected", self._background_changed)
        grid.attach(label("when closed", "field-label"), 0, 6, 1, 1)
        grid.attach(bg, 1, 6, 1, 1)
        grid.attach(label("keeps notifications, reminders and the bar going · ctrl+q quits", "muted"), 2, 6, 1, 1)
        # inbox tabs
        self.tab_opts = ["auto", "on", "off"]
        tb = Gtk.DropDown.new_from_strings(["when Gmail sorts mail", "always", "off"])
        tb.set_selected(self.tab_opts.index(self.win.settings.get("inbox_tabs", "auto")))
        tb.connect("notify::selected", self._tabs_changed)
        grid.attach(label("inbox tabs", "field-label"), 0, 7, 1, 1)
        grid.attach(tb, 1, 7, 1, 1)
        grid.attach(label("primary, promotions, social, updates, forums · the count shows primary", "muted"),
                    2, 7, 1, 1)
        return grid

    def _spell_label(self):
        from . import spell
        on = [spell.name(c) for c, cb in self._spell_checks.items() if cb.get_active()]
        self.spell_btn.set_label(" + ".join(on) if on else "off")

    def _spell_changed(self, _cb):
        from . import spell
        self.win.settings["spell_langs"] = [c for c, cb in self._spell_checks.items() if cb.get_active()]
        self.win.save_settings()
        spell.apply(self.win.settings)  # open editors follow at once
        self._spell_label()

    def _background_changed(self, dd, _p):
        self.win.settings["background"] = dd.get_selected() == 0
        self.win.save_settings()

    def _tabs_changed(self, dd, _p):
        self.win.settings["inbox_tabs"] = self.tab_opts[dd.get_selected()]
        self.win.save_settings()
        self.win.tabs_changed()

    def _theme_changed(self, dd, _p):
        name = self.themes[dd.get_selected()]
        theme.set_selected(name)  # the theme watcher re-themes the app
        self.theme_note.set_text("follows your desktop" if name == "rice" else "")

    def _read_changed(self, dd, _p):
        self.win.settings["mark_read"] = self.read_opts[dd.get_selected()]
        self.win.save_settings()

    def _images_changed(self, dd, _p):
        self.win.settings["remote_images"] = self.img_opts[dd.get_selected()]
        self.win.save_settings()

    def _remind_note(self):
        if self.win.desktop_reminds():
            self.remind_note.set_text("your desktop's reminder daemon covers these; pick a time to use Hayabune's")
        else:
            self.remind_note.set_text("desktop notification before meetings, with a Join button")

    def _remind_changed(self, dd, _p):
        self.win.settings["reminder_minutes"] = self.remind_opts[dd.get_selected()]
        self.win.settings["reminders_own"] = True  # chosen here: Hayabune reminds, not the desktop
        self.win.save_settings()
        self._remind_note()

    def _check_default(self):
        try:
            cur = subprocess.run(["xdg-mime", "query", "default", "x-scheme-handler/mailto"],
                                 capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            self.mailto_btn.set_sensitive(False)
            self.mailto_note.set_text("xdg-mime isn't installed")
            return
        mine = cur == "dev.mgns.Hayabune.desktop"
        self.mailto_btn.set_visible(not mine)
        self.mailto_note.set_text("\uf00c  mailto: links open in Hayabune" if mine else
                                  f"now: {cur.removesuffix('.desktop') or 'nothing'}")

    def _make_default(self):
        try:
            subprocess.run(["xdg-mime", "default", "dev.mgns.Hayabune.desktop", "x-scheme-handler/mailto"],
                           check=True, timeout=5)
        except (OSError, subprocess.SubprocessError) as e:
            self._error(f"couldn't set default: {e}")
        self._check_default()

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
                self._finish()
        self.editor.get_html(got)

    def _finish(self):
        if self.closed:
            return
        self.closed = self._closing = True
        self.destroy()

    def _close_request(self, _w):
        if self._closing:
            return False
        s = self.win.settings
        toggles_changed = (self.new.get_active() != s.get("signature_new", True)
                           or self.reply.get_active() != s.get("signature_reply", True))
        answered = []

        def got(html):
            if answered or self.closed:
                return
            answered.append(1)
            if html == self._saved and not toggles_changed:
                self._finish()
            else:
                self.save(then_close=True)  # closing keeps your edits, like Gmail's settings
        self.editor.get_html(got)
        # never let a stuck editor keep the window open: close after 1.5 s regardless
        GLib.timeout_add(1500, lambda: (self._finish() if not answered else None, False)[1])
        return True
