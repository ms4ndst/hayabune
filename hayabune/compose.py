"""Compose / reply / forward window."""
import mimetypes
import os
from email.message import EmailMessage
from email.utils import formataddr, formatdate, getaddresses, make_msgid

from gi.repository import Gdk, GLib, Gtk

from .textutil import human_size
from .widgets import button, clear, hbox, label, vbox


def _addrs(lst):
    return ", ".join(formataddr((n, a)) if n else a for n, a in lst)


class Compose(Gtk.Window):
    def __init__(self, win, to="", cc="", subject="", body="", in_reply_to="", references="",
                 attachments=None, title="new message"):
        super().__init__(transient_for=win, title=f"Hayabune · {title}")
        self.win = win
        self.in_reply_to, self.references = in_reply_to, references
        self.attachments = list(attachments or [])  # (filename, ctype, bytes)
        self.sending = False
        self.set_default_size(760, 640)

        bar = Gtk.HeaderBar()
        bar.set_title_widget(label(title.upper(), "view-title"))
        self.set_titlebar(bar)

        root = vbox(8, cls="compose")
        frm = win.account_name and formataddr((win.account_name, win.me)) or win.me
        root.append(self._row("from", label(frm, "muted", ellipsize=True)))
        self.to = self._entry(to, "recipients, comma separated")
        root.append(self._row("to", self.to))
        self.cc = self._entry(cc, "cc")
        self.cc_row = self._row("cc", self.cc)
        root.append(self.cc_row)
        self.bcc = self._entry("", "bcc")
        self.bcc_row = self._row("bcc", self.bcc)
        root.append(self.bcc_row)
        self.cc_row.set_visible(bool(cc))
        self.bcc_row.set_visible(False)
        self.subject = self._entry(subject, "subject")
        srow = self._row("subject", self.subject)
        if not cc:
            srow.append(button("cc/bcc", "Show Cc and Bcc", "outlined", self._show_cc))
        root.append(srow)

        self.body = Gtk.TextView()
        self.body.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.body.set_top_margin(10)
        self.body.set_left_margin(12)
        self.body.set_right_margin(12)
        self.body.set_bottom_margin(10)
        self.body.get_buffer().set_text(body)
        sc = Gtk.ScrolledWindow()
        sc.set_child(self.body)
        sc.set_vexpand(True)
        sc.add_css_class("compose-body")
        root.append(sc)

        self.att_box = Gtk.FlowBox()
        self.att_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self.att_box.set_max_children_per_line(4)
        root.append(self.att_box)
        self._draw_atts()

        foot = hbox(8)
        self.hint = label("ctrl+enter send  ·  ctrl+s save draft  ·  esc close", "hints", hexpand=True)
        foot.append(self.hint)
        foot.append(button("  attach", "Attach files", "outlined", self._attach))
        foot.append(button("discard", None, "danger", self.close))
        self.send_btn = button("  send", "Send  (ctrl+enter)", "primary", self.send)
        foot.append(self.send_btn)
        root.append(foot)
        self.set_child(root)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        GLib.idle_add(lambda: ((self.body if to else self.to).grab_focus(), False)[1])
        if to:
            buf = self.body.get_buffer()
            buf.place_cursor(buf.get_start_iter())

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
            self.send()
            return True
        if ctrl and keyval == Gdk.KEY_s:
            self.save_draft()
            return True
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        return False

    # attachments
    def _attach(self):
        d = Gtk.FileDialog()

        def picked(dialog, res):
            try:
                files = dialog.open_multiple_finish(res)
            except GLib.Error:
                return
            for i in range(files.get_n_items()):
                path = files.get_item(i).get_path()
                try:
                    with open(path, "rb") as fh:
                        data = fh.read()
                except OSError as e:
                    self._say(str(e), "error")
                    continue
                ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
                self.attachments.append((os.path.basename(path), ctype, data))
            self._draw_atts()
        d.open_multiple(self, None, picked)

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
    def build(self):
        buf = self.body.get_buffer()
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        msg = EmailMessage()
        msg["From"] = formataddr((self.win.account_name, self.win.me)) if self.win.account_name else self.win.me
        to = getaddresses([self.to.get_text()])
        cc = getaddresses([self.cc.get_text()])
        bcc = getaddresses([self.bcc.get_text()])
        if to:
            msg["To"] = _addrs(to)
        if cc and any(a for _n, a in cc):
            msg["Cc"] = _addrs(cc)
        if bcc and any(a for _n, a in bcc):
            msg["Bcc"] = _addrs(bcc)
        msg["Subject"] = self.subject.get_text()
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid(domain=self.win.me.split("@")[-1] if "@" in self.win.me else None)
        if self.in_reply_to:
            msg["In-Reply-To"] = self.in_reply_to
            msg["References"] = (self.references + " " + self.in_reply_to).strip()
        msg.set_content(text)
        for name, ctype, data in self.attachments:
            maintype, _, subtype = ctype.partition("/")
            msg.add_attachment(data, maintype=maintype, subtype=subtype or "octet-stream", filename=name)
        return msg, [a for _n, a in to + cc + bcc if a]

    def _say(self, text, cls=""):
        self.hint.set_text(text)
        for c in ("error", "status"):
            self.hint.remove_css_class(c)
        if cls:
            self.hint.add_css_class(cls)

    def send(self):
        if self.sending:
            return
        msg, rcpts = self.build()
        if not rcpts:
            self._say("add at least one recipient", "error")
            self.to.grab_focus()
            return
        self.sending = True
        self.send_btn.set_sensitive(False)
        self._say("sending…")

        def done(_r):
            self.win.flash("message sent ")
            self.destroy()

        def fail(e):
            self.sending = False
            self.send_btn.set_sensitive(True)
            self._say(f"send failed: {e}", "error")
        self.win.smtp.run(self.win.mail.send, msg, done=done, error=fail)

    def save_draft(self):
        msg, _r = self.build()
        self._say("saving draft…")
        self.win.imap.run(self.win.mail.save_draft, msg.as_bytes(),
                          done=lambda _r: self._say("draft saved ", "status"),
                          error=lambda e: self._say(f"draft failed: {e}", "error"))
