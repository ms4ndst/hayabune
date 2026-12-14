"""Compose / reply / forward window with a rich-text (HTML) editor."""
import mimetypes
import os
from email.utils import formataddr

from gi.repository import Gdk, GLib, Gtk

from . import mime
from .editor import FormatBar, RichEditor
from .recipients import RecipientEntry
from .textutil import human_size
from .widgets import button, clear, hbox, label, vbox


def signature_block(settings, kind):
    """The signature as HTML for a message of this kind ('new' / 'reply' / 'forward')."""
    sig = (settings.get("signature_html") or "").strip()
    if not sig:
        return ""
    on = settings.get("signature_new", True) if kind == "new" else settings.get("signature_reply", True)
    if not on:
        return ""
    return f'<div class="gmail_signature" data-smartmail="gmail_signature">-- <br>{sig}</div>'


class Compose(Gtk.Window):
    def __init__(self, win, to="", cc="", subject="", body_html="", quote_html="", in_reply_to="",
                 references="", attachments=None, title="new message", kind="new"):
        super().__init__(transient_for=win, title=f"Hayabune · {title}")
        self.win = win
        self.in_reply_to, self.references = in_reply_to, references
        self.attachments = list(attachments or [])  # (filename, ctype, bytes)
        self.sending = False
        self.done = False
        self.set_default_size(820, 700)

        bar = Gtk.HeaderBar()
        bar.set_title_widget(label(title.upper(), "view-title"))
        self.set_titlebar(bar)

        root = vbox(8, cls="compose")
        frm = formataddr((win.account_name, win.me)) if win.account_name else win.me
        root.append(self._row("from", label(frm, "muted", ellipsize=True)))
        self.to = RecipientEntry(win.book, to, "recipients, comma separated")
        root.append(self._row("to", self.to))
        self.cc = RecipientEntry(win.book, cc, "cc")
        self.cc_row = self._row("cc", self.cc)
        root.append(self.cc_row)
        self.bcc = RecipientEntry(win.book, "", "bcc")
        self.bcc_row = self._row("bcc", self.bcc)
        root.append(self.bcc_row)
        self.cc_row.set_visible(bool(cc))
        self.bcc_row.set_visible(False)
        self.subject = self._entry(subject, "subject")
        srow = self._row("subject", self.subject)
        if not cc:
            srow.append(button("cc/bcc", "Show Cc and Bcc", "outlined", self._show_cc))
        root.append(srow)

        sig = signature_block(win.settings, kind)
        start = body_html or "<div><br></div>"
        initial = start + "<div><br></div>" + sig + (("<br>" + quote_html) if quote_html else "")
        self.editor = RichEditor(win.palette, initial, placeholder="write your message…", remote_images=True)
        self.fmt = FormatBar(self.editor, self, on_error=lambda m: self._say(m, "error"))
        root.append(self.fmt)
        frame = vbox(0, self.editor, cls="compose-body")
        frame.set_vexpand(True)
        frame.set_overflow(Gtk.Overflow.HIDDEN)
        root.append(frame)

        self.att_box = Gtk.FlowBox()
        self.att_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self.att_box.set_max_children_per_line(4)
        root.append(self.att_box)
        self._draw_atts()

        foot = hbox(8)
        self.hint = label("ctrl+enter send  ·  ctrl+shift+enter later  ·  ctrl+s draft  ·  esc close",
                          "hints", hexpand=True)
        foot.append(self.hint)
        foot.append(button("  attach", "Attach files", "outlined", self._attach))
        foot.append(button("discard", None, "danger", self.close))
        self.later_btn = button("\uf017  later", "Send later  (ctrl+shift+enter)", "outlined", self.send_later)
        foot.append(self.later_btn)
        self.send_btn = button("  send", "Send  (ctrl+enter)", "primary", self.send)
        foot.append(self.send_btn)
        root.append(foot)

        # drag files in to attach them: a drop layer over everything (the
        # editor would otherwise take the drop), shown only while files are dragged
        self.drop_zone = vbox(0, label("\uf0c6  drop to attach"), cls="drop-zone")
        self.drop_zone.get_first_child().set_vexpand(True)
        self.drop_zone.set_visible(False)
        dt = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        dt.connect("drop", self._dropped)
        self.drop_zone.add_controller(dt)
        over = Gtk.Overlay()
        over.set_child(root)
        over.add_overlay(self.drop_zone)
        motion = Gtk.DropControllerMotion()
        motion.connect("enter", self._drag_enter)
        motion.connect("leave", lambda *_: self.drop_zone.set_visible(False))
        self.add_controller(motion)
        self.set_child(over)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        self.connect("close-request", self._close_request)
        self._baseline = None
        self.editor.get_html(lambda h: setattr(self, "_baseline", h))  # runs once loaded
        GLib.timeout_add(250, self._initial_focus, bool(to))

    def destroy(self):
        # free the editor's web process here: the "destroy" signal never
        # comes, as signal handlers keep this window in a reference cycle
        self.editor.release()
        super().destroy()

    def _initial_focus(self, has_to):
        if has_to:
            self.editor.focus(at_start=True)
        else:
            self.to.grab_focus()
        return False

    def _row(self, name, widget):
        r = hbox(8)
        r.append(label(name, "field-label"))
        widget.set_hexpand(True)
        r.append(widget)
        return r

    def _entry(self, text, placeholder):
        e = Gtk.Entry()
        e.set_text(text)
        e.set_placeholder_text(placeholder)
        return e

    def _show_cc(self):
        self.cc_row.set_visible(True)
        self.bcc_row.set_visible(True)
        self.cc.grab_focus()

    def _key(self, _c, keyval, _code, state):
        ctrl = state & Gdk.ModifierType.CONTROL_MASK
        if ctrl and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if state & Gdk.ModifierType.SHIFT_MASK:
                self.send_later()
            else:
                self.send()
            return True
        if ctrl and keyval == Gdk.KEY_s:
            self.save_draft()
            return True
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if isinstance(self.get_focus(), Gtk.Text):
            return False  # entries have their own ctrl+. emoji picker
        return self.fmt.handle_key(keyval, state)

    # attachments
    def _attach(self):
        d = Gtk.FileDialog()

        def picked(dialog, res):
            try:
                files = dialog.open_multiple_finish(res)
            except GLib.Error:
                return
            self._add_files([files.get_item(i).get_path() for i in range(files.get_n_items())])
        d.open_multiple(self, None, picked)

    def _add_files(self, paths):
        for path in paths:
            if not path or not os.path.isfile(path):
                if path:
                    self._say(f"{os.path.basename(path)}: only files can be attached", "error")
                continue
            try:
                with open(path, "rb") as fh:
                    data = fh.read()
            except OSError as e:
                self._say(str(e), "error")
                continue
            ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
            self.attachments.append((os.path.basename(path), ctype, data))
        self._draw_atts()

    def _drag_enter(self, motion, *_):
        drop = motion.get_drop()
        if drop and drop.get_formats().contain_gtype(Gdk.FileList):
            self.drop_zone.set_visible(True)

    def _dropped(self, _target, value, _x, _y):
        self.drop_zone.set_visible(False)
        self._add_files([f.get_path() for f in value.get_files()])
        return True

    def _draw_atts(self):
        clear(self.att_box)
        for i, (name, _ct, data) in enumerate(self.attachments):
            chip = hbox(4, label(f" {name}  {human_size(len(data))}"), cls="attach-chip")
            chip.append(button("", "Remove", "icon", self._remove_att, i))
            self.att_box.append(chip)
        self.att_box.set_visible(bool(self.attachments))

    def _remove_att(self, i):
        del self.attachments[i]
        self._draw_atts()

    # building + sending
    def _build(self, html):
        sender = formataddr((self.win.account_name, self.win.me)) if self.win.account_name else self.win.me
        domain = self.win.me.split("@")[-1] if "@" in self.win.me else None
        return mime.build(sender, self.to.get_text(), self.cc.get_text(), self.bcc.get_text(),
                          self.subject.get_text(), html, self.attachments,
                          self.in_reply_to, self.references, domain)

    def _say(self, text, cls=""):
        self.hint.set_text(text)
        for c in ("error", "status"):
            self.hint.remove_css_class(c)
        if cls:
            self.hint.add_css_class(cls)

    def send(self):
        if self.sending:
            return
        self.sending = True
        self.send_btn.set_sensitive(False)
        self.editor.get_html(self._send_html)

    def _send_html(self, html):
        msg, rcpts = self._build(html)
        if not rcpts:
            self.sending = False
            self.send_btn.set_sensitive(True)
            self._say("add at least one recipient", "error")
            self.to.grab_focus()
            return
        from email.utils import getaddresses
        self.win.book.learn([(n, a) for n, a in getaddresses(
            [self.to.get_text(), self.cc.get_text(), self.bcc.get_text()]) if a])
        self.set_visible(False)  # hidden, not gone: undo brings it back as it was
        self.win.send_with_undo(self, msg)

    # ── send later: saved as a Gmail draft, sent by Hayabune at the time ──
    def send_later(self):
        from .snooze import SnoozeMenu, send_choices
        if not self.sending:
            SnoozeMenu(self.later_btn, self._schedule, title="SEND LATER", times=send_choices(),
                       ok="schedule").popup()

    def _schedule(self, when):
        if self.sending:
            return
        self.sending = True
        self.send_btn.set_sensitive(False)
        self.later_btn.set_sensitive(False)
        self.editor.get_html(lambda html: self._schedule_html(html, when))

    def _schedule_html(self, html, when):
        msg, rcpts = self._build(html)

        def again(text):
            self.sending = False
            self.send_btn.set_sensitive(True)
            self.later_btn.set_sensitive(True)
            self._say(text, "error")
        if not rcpts:
            again("add at least one recipient")
            self.to.grab_focus()
            return
        from email.utils import getaddresses
        self.win.book.learn([(n, a) for n, a in getaddresses(
            [self.to.get_text(), self.cc.get_text(), self.bcc.get_text()]) if a])
        self._say("scheduling…")

        def saved(_r):
            self.win.scheduled_saved(msg, when)
            self.done = True
            self.destroy()
        self.win.imap.run(self.win.mail.save_draft, msg.as_bytes(), done=saved,
                          error=lambda e: again(f"could not schedule: {e}"))

    def unsend(self, error=None):
        """Undo (or a failed send): show the message again, ready to edit."""
        self.sending = False
        self.send_btn.set_sensitive(True)
        self.set_visible(True)
        self.present()
        self._say(f"send failed: {error}" if error else "not sent · edit and send again",
                  "error" if error else "status")

    def sent(self):
        self.done = True
        self.destroy()

    def save_draft(self, then_close=False):
        def got(html):
            msg, _r = self._build(html)
            self._say("saving draft…")

            def saved(_r):
                self._say("draft saved ", "status")
                if then_close:
                    self.done = True
                    self.win.flash("draft saved")
                    self.destroy()
            self.win.imap.run(self.win.mail.save_draft, msg.as_bytes(), done=saved,
                              error=lambda e: self._say(f"draft failed: {e}", "error"))
        self.editor.get_html(got)

    # closing: never lose a written message silently
    def _close_request(self, _w):
        if self.done:
            return False

        def got(html):
            untouched = html == self._baseline and not self.attachments
            if untouched or (mime.is_blank(html) and not self.attachments):
                self.done = True
                self.destroy()
                return
            d = Gtk.AlertDialog()
            d.set_message("Discard this message?")
            d.set_detail("You can keep it as a draft in Gmail instead.")
            d.set_buttons(["Keep editing", "Save draft", "Discard"])
            d.set_cancel_button(0)
            d.set_default_button(1)

            def chosen(dialog, res):
                try:
                    i = dialog.choose_finish(res)
                except GLib.Error:
                    return
                if i == 1:
                    self.save_draft(then_close=True)
                elif i == 2:
                    self.done = True
                    self.destroy()
            d.choose(self, None, chosen)
        self.editor.get_html(got)
        return True
