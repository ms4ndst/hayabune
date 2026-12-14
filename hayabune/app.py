"""Main window, keyboard model, sync loop and onboarding."""
import argparse
import json
import os
import re
import sys
import urllib.parse

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from . import account as goa  # noqa: E402
from . import theme  # noqa: E402
from .calview import CalPage  # noqa: E402
from .compose import Compose  # noqa: E402
from .gmail import VIEWS, Summary, Thread  # noqa: E402
from .mailview import MailPage  # noqa: E402
from .sidebar import Sidebar  # noqa: E402
from .widgets import button, hbox, label, vbox  # noqa: E402
from .worker import Worker  # noqa: E402

APP_ID = "dev.mgns.Hayabune"
CONFIG = os.path.join(GLib.get_user_config_dir(), "hayabune")
CACHE = os.path.join(GLib.get_user_cache_dir(), "hayabune")

HINTS = "c compose  ·  / search  ·  e archive  ·  # trash  ·  s star  ·  r reply  ·  g c calendar  ·  ? keys"

HELP = [
    ("j / k", "next / previous conversation"),
    ("enter", "open conversation"),
    ("e", "archive"),
    ("# / delete", "move to trash"),
    ("!", "report spam"),
    ("s", "star / unstar"),
    ("shift+u / shift+i", "mark unread / read"),
    ("r / a / f", "reply / reply all / forward"),
    ("c", "compose"),
    ("/", "search (gmail syntax: from: has:attachment older_than:1y)"),
    ("esc", "clear search · leave a field"),
    ("ctrl+r / f5", "sync now"),
    ("g i / s / t / d / a", "go to inbox / starred / sent / drafts / all mail"),
    ("g c", "go to calendar"),
    ("h / l / t", "calendar: previous week / next week / today"),
    ("n", "calendar: new event (quick add)"),
    ("ctrl+enter", "compose: send"),
    ("ctrl+s", "compose: save draft"),
    (",", "settings (signature)"),
    ("ctrl+. / ctrl+k", "compose: emoji / link"),
    ("?", "show this help"),
]


class Window(Gtk.ApplicationWindow):
    def __init__(self, app, opts):
        super().__init__(application=app, title="Hayabune")
        self.app = app
        self.opts = opts
        self.palette = app.palette
        self.set_default_size(1440, 900)
        self.settings = self._load_settings()
        self.imap = Worker("imap", self.error)
        self.poll = Worker("poll")
        self.smtp = Worker("smtp", self.error)
        self.cal = Worker("cal", self.error)
        self.uidnext = None
        self.inbox_unread = 0
        self._g = False
        self._flash_id = 0
        self._prev_view = ("inbox", "Inbox")

        if opts.demo:
            from .demo import DemoCal, DemoMail, ME
            self.me, self.account_name = ME, "You"
            self.mail, self.mail_poll, self.calendar = DemoMail(), DemoMail(), DemoCal()
            self.start()
            return
        try:
            acc = goa.first(prefer=self.settings.get("account"))
        except Exception:
            self.onboarding()
            return
        self.use_account(acc)

    # ── setup ───────────────────────────────────────────────────────────
    def use_account(self, acc):
        from .gcal import GCal
        from .gmail import Gmail
        self.account = acc
        self.me, self.account_name = acc.email, acc.name
        self.mail, self.mail_poll, self.calendar = Gmail(acc), Gmail(acc), GCal(acc)
        self.start()

    def start(self):
        header = Gtk.HeaderBar()
        self.search = Gtk.Entry()
        self.search.set_placeholder_text("   search mail  —  from:ada has:attachment newer_than:7d")
        self.search.set_size_request(560, -1)
        self.search.connect("activate", self._search)
        header.set_title_widget(self.search)
        compose = button("  compose", "New message  (c)", "primary", self.compose)
        compose.set_valign(Gtk.Align.CENTER)
        compose.set_margin_start(8)
        compose.set_margin_top(6)
        compose.set_margin_bottom(6)
        header.pack_start(compose)
        header.pack_end(button("\uf013", "Settings  (,)", "icon", self.open_settings))
        header.pack_end(button("", "Sync now  (ctrl+r)", "icon", self.refresh))
        self.set_titlebar(header)

        self.sidebar = Sidebar(self._nav, self.me)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(140)
        self.stack.set_hexpand(True)
        self.mail_page = MailPage(self)
        self.cal_page = CalPage(self)
        self.stack.add_named(self.mail_page, "mail")
        self.stack.add_named(self.cal_page, "calendar")

        body = hbox(0, self.sidebar, self.stack)
        body.set_vexpand(True)
        footer = hbox(14, cls="footer")
        self.status = label("", "status")
        footer.append(self.status)
        self.hints = label(HINTS, "hints", hexpand=True, xalign=1, ellipsize=True)
        footer.append(self.hints)

        self.overlay = Gtk.Overlay()
        self.overlay.set_child(vbox(0, body, footer))
        self.help = self._help()
        self.help.set_visible(False)
        self.overlay.add_overlay(self.help)
        self.set_child(self.overlay)
        self.mail_page.retheme(self.palette)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)

        self.imap.run(self.mail.connect, done=self._connected)
        self.sidebar.select("inbox", notify=False)
        self.mail_page.show_view("inbox", title="Inbox")
        GLib.timeout_add_seconds(60, self._poll)
        GLib.timeout_add_seconds(300, lambda: (self.refresh_next_up(), True)[1])
        self._poll()
        self.refresh_next_up()
        if self.opts.view == "calendar":
            GLib.idle_add(lambda: (self._nav("calendar", "Calendar"), False)[1])

    def _connected(self, info):
        self.sidebar.set_labels(info.get("labels", []))

    def onboarding(self):
        box = vbox(16)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)
        box.append(label("\uf21a  HAYABUNE", "onboard-title", xalign=0.5))
        box.append(label("Sign in with Google the same way Outlook or Thunderbird do it:\n"
                         "in your browser, through GNOME Online Accounts. No API keys.\n\n"
                         "Choose Google, sign in, keep Mail and Calendar switched on.",
                         "onboard-text", xalign=0.5, wrap=True))
        row = hbox(10)
        row.set_halign(Gtk.Align.CENTER)
        row.append(button("  connect google account", None, "primary", self._connect_google))
        row.append(button("try the demo", None, "outlined", self._demo))
        box.append(row)
        self.onboard_note = label("", "hints", xalign=0.5)
        box.append(self.onboard_note)
        self.set_child(box)
        self._goa_client = goa.client()
        self._goa_client.connect("account-added", lambda *_: GLib.timeout_add(800, self._retry_account))
        self._goa_client.connect("account-changed", lambda *_: GLib.timeout_add(800, self._retry_account))

    def _connect_google(self):
        if not goa.open_online_accounts():
            self.onboard_note.set_text("gnome-control-center is not installed: sudo dnf install gnome-control-center")
        else:
            self.onboard_note.set_text("waiting for the account…")

    def _retry_account(self):
        try:
            acc = goa.first(self._goa_client)
        except goa.NoAccount:
            return False
        self.use_account(acc)
        return False

    def _demo(self):
        self.opts.demo = True
        from .demo import DemoCal, DemoMail, ME
        self.me, self.account_name = ME, "You"
        self.mail, self.mail_poll, self.calendar = DemoMail(), DemoMail(), DemoCal()
        self.start()

    # ── settings + cache ───────────────────────────────────────────────
    def _load_settings(self):
        try:
            with open(os.path.join(CONFIG, "settings.json")) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def save_settings(self):
        os.makedirs(CONFIG, exist_ok=True)
        with open(os.path.join(CONFIG, "settings.json"), "w") as f:
            json.dump(self.settings, f, indent=2)

    def _cache_path(self, view):
        if self.opts.demo or view != "inbox":
            return None
        return os.path.join(CACHE, re.sub(r"[^a-z0-9]", "_", self.me.lower()) + "-inbox.json")

    def cache_get(self, view):
        path = self._cache_path(view)
        if not path:
            return None
        try:
            with open(path) as f:
                data = json.load(f)
            return [Thread(t["thrid"], [Summary.from_json(m) for m in t["messages"]]) for t in data]
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def cache_put(self, view, threads):
        path = self._cache_path(view)
        if not path:
            return
        os.makedirs(CACHE, mode=0o700, exist_ok=True)
        data = [{"thrid": t.thrid, "messages": [m.to_json() for m in t.messages]} for t in threads[:60]]
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)

    # ── status line ─────────────────────────────────────────────────────
    def _status(self, text, kind=""):
        self.status.set_text(text)
        for c in ("busy", "error"):
            self.status.remove_css_class(c)
        if kind:
            self.status.add_css_class(kind)

    def busy(self, what):
        self._status(f" {what}…", "busy")

    def synced(self):
        self._status(f" synced {GLib.DateTime.new_now_local().format('%H:%M')}")

    def error(self, e):
        msg = str(e) or e.__class__.__name__
        if "AUTHENTICATE" in msg or "Invalid credentials" in msg:
            msg = "Google sign-in expired: open Settings → Online Accounts and sign in again"
        self._status(f" {msg[:160]}", "error")

    def flash(self, text):
        self._status(f" {text}")
        if self._flash_id:
            GLib.source_remove(self._flash_id)
        self._flash_id = GLib.timeout_add_seconds(6, self._unflash)

    def _unflash(self):
        self._flash_id = 0
        self.synced()
        return False

    def bump_unread(self, delta):
        self.inbox_unread = max(0, self.inbox_unread + delta)
        self.sidebar.set_count("inbox", self.inbox_unread)

    # ── navigation ──────────────────────────────────────────────────────
    def _nav(self, key, title):
        if key == "calendar":
            self.stack.set_visible_child_name("calendar")
            self.sidebar.select("calendar", notify=False)
            self.cal_page.load()
            return
        self.stack.set_visible_child_name("mail")
        self.search.set_text("")
        self._prev_view = (key, title)
        self.mail_page.show_view(key, title=title)

    def go(self, key):
        title = dict((k, t) for k, t, _g, _r in VIEWS).get(key, key)
        self.sidebar.select(key, notify=False)
        self._nav(key, title)

    def _search(self, entry):
        q = entry.get_text().strip()
        if not q:
            self.go(self._prev_view[0])
            return
        self.sidebar.clear_selection()
        self.stack.set_visible_child_name("mail")
        self.mail_page.show_view("search", query=q, title=f"search · {q}")
        self.mail_page.list.grab_focus()

    def refresh(self):
        if self.stack.get_visible_child_name() == "calendar":
            self.cal_page.load()
        else:
            self.mail_page.load()
        self._poll()

    def refresh_next_up(self):
        from datetime import datetime, timedelta

        def got_cals(cals):
            off = set(self.settings.get("calendars_off", [c.id for c in cals if not c.selected]))
            ids = [c.id for c in cals if c.id not in off]
            now = datetime.now().astimezone()

            def got(evs):
                nxt = [e for e in evs if e.end > now and not e.all_day and e.my_status != "declined"]
                self.sidebar.set_next(nxt[0] if nxt else None)
            self.cal.run(self.calendar.events, ids, now, now + timedelta(days=7), done=got,
                         error=lambda e: None)
        self.cal.run(self.calendar.calendars, done=got_cals, error=lambda e: None)

    # ── background sync + notifications ─────────────────────────────────
    def _poll(self):
        def done(c):
            self.inbox_unread = c.get("inbox", 0)
            self.sidebar.set_count("inbox", self.inbox_unread)
            self.sidebar.set_count("drafts", c.get("drafts", 0))
            self.sidebar.set_count("spam", c.get("spam", 0))
            nxt = c.get("uidnext")
            if self.uidnext and nxt and nxt > self.uidnext:
                self.poll.run(self.mail_poll.new_since, self.uidnext, done=self._notify)
                if self.mail_page.view == "inbox" and self.stack.get_visible_child_name() == "mail":
                    self.mail_page.load(quiet=True)
            self.uidnext = nxt or self.uidnext
        self.poll.run(self.mail_poll.unread_counts, done=done, error=lambda e: None)
        return True

    def _notify(self, sums):
        sums = [s for s in sums if s.unread]
        if not sums:
            return
        if len(sums) == 1:
            n = Gio.Notification.new(sums[0].from_name or sums[0].from_email)
            n.set_body(sums[0].subject)
        else:
            n = Gio.Notification.new(f"{len(sums)} new messages")
            n.set_body("\n".join(f"{s.from_name or s.from_email}: {s.subject}" for s in sums[:4]))
        n.set_icon(Gio.ThemedIcon.new("mail-unread-symbolic"))
        self.app.send_notification("new-mail", n)

    # ── actions ─────────────────────────────────────────────────────────
    def act(self, cmd):
        mp = self.mail_page
        if self.stack.get_visible_child_name() != "mail":
            return
        if cmd in ("reply", "replyall", "forward"):
            if mp.messages:
                self.compose_from(cmd, mp.messages[-1])
            return
        t = mp.current
        if not t:
            row = mp.list.get_selected_row()
            t = row.thread if row else None
        if not t:
            return
        folder, view, m = mp.folder, mp.view, self.mail
        done = lambda _r: None  # noqa: E731
        fail = lambda e: (self.error(e), mp.load())  # noqa: E731
        if cmd == "archive":
            if view == "inbox":
                mp.remove_current()
            if t.unread and view == "inbox":
                self.bump_unread(-1)
            self.imap.run(m.archive, t.thrid, folder, done=lambda _r: self.flash("archived"), error=fail)
        elif cmd == "trash":
            if view == "trash":
                return
            mp.remove_current()
            self.imap.run(m.trash, t.thrid, folder, done=lambda _r: self.flash("moved to trash"), error=fail)
        elif cmd == "spam":
            if view == "spam":
                return
            mp.remove_current()
            self.imap.run(m.spam, t.thrid, folder, done=lambda _r: self.flash("reported as spam"), error=fail)
        elif cmd == "inbox":
            if view in ("trash", "spam"):
                mp.remove_current()
            self.imap.run(m.move_to_inbox, t.thrid, folder, done=lambda _r: self.flash("moved to inbox"), error=fail)
        elif cmd == "star":
            on = not t.starred
            for msg in (t.messages if not on else t.messages[-1:]):
                (msg.flags.add if on else msg.flags.discard)("\\Flagged")
            self._redraw(t)
            self.imap.run(m.set_starred, t.thrid, on, folder, done=done, error=fail)
        elif cmd in ("unread", "read"):
            seen = cmd == "read"
            for msg in t.messages:
                (msg.flags.add if seen else msg.flags.discard)("\\Seen")
            self._redraw(t)
            if view == "inbox":
                self.bump_unread(-1 if seen else 1)
            self.imap.run(m.set_seen, t.thrid, seen, folder, done=done, error=fail)

    def _redraw(self, t):
        row = self.mail_page.row_for(t.thrid)
        if row:
            row.build()
        if self.mail_page.current is t:
            self.mail_page._update_head()

    # ── composing ───────────────────────────────────────────────────────
    def compose(self, **kw):
        Compose(self, **kw).present()

    def _original_html(self, m):
        """The message body as safe HTML for quoting or forwarding."""
        from .render import _inline_cids
        from .textutil import sanitize_html, text_to_html
        if m.html:
            return sanitize_html(_inline_cids(m))  # cid: images become data: and are re-sent inline
        return text_to_html(m.text)

    def compose_from(self, cmd, m):
        import html as _h
        me = self.me.lower()
        subj = m.subject or ""
        when = m.date.strftime("%a %d %b %Y at %H:%M")
        sender = _h.escape(f"{m.from_name} <{m.from_email}>" if m.from_name else m.from_email)
        original = self._original_html(m)
        if cmd == "forward":
            subj = subj if re.match(r"(?i)fwd?:", subj) else "Fwd: " + subj
            to = _h.escape(", ".join(a for _n, a in m.to))
            quote = ('<div class="gmail_quote">---------- Forwarded message ---------<br>'
                     f"From: <b>{sender}</b><br>Date: {when}<br>Subject: {_h.escape(m.subject)}<br>"
                     f"To: {to}<br><br>{original}</div>")
            self.compose(subject=subj, quote_html=quote, kind="forward",
                         attachments=[(a.filename, a.ctype, a.data) for a in m.attachments],
                         title="forward")
            return
        subj = subj if re.match(r"(?i)re:", subj) else "Re: " + subj
        quote = (f'<div class="gmail_quote">On {when}, {sender} wrote:<br>'
                 '<blockquote class="gmail_quote" style="margin:0 0 0 .8ex;border-left:1px #ccc solid;'
                 f'padding-left:1ex">{original}</blockquote></div>')
        if m.from_email.lower() == me:
            to = [a for _n, a in m.to]
        else:
            to = [m.reply_to or m.from_email]
        cc = []
        if cmd == "replyall":
            to += [a for _n, a in m.to if a.lower() != me and a not in to]
            cc = [a for _n, a in m.cc if a.lower() != me]
        self.compose(to=", ".join(to), cc=", ".join(cc), subject=subj, quote_html=quote,
                     in_reply_to=m.msgid, references=m.references, kind="reply",
                     title="reply all" if cmd == "replyall" else "reply")

    def compose_mailto(self, uri):
        from .textutil import text_to_html
        u = urllib.parse.urlparse(uri)
        qs = urllib.parse.parse_qs(u.query)
        body = qs.get("body", [""])[0]
        self.compose(to=urllib.parse.unquote(u.path), subject=qs.get("subject", [""])[0],
                     body_html=text_to_html(body) if body else "", cc=qs.get("cc", [""])[0])

    def open_settings(self):
        from .settings import SettingsWindow
        if getattr(self, "_settings_win", None):
            self._settings_win.present()
            return
        self._settings_win = SettingsWindow(self)
        self._settings_win.connect("destroy", lambda *_: setattr(self, "_settings_win", None))
        self._settings_win.present()

    # ── help overlay ────────────────────────────────────────────────────
    def _help(self):
        outer = vbox(0, cls="help")
        inner = vbox(4)
        inner.set_halign(Gtk.Align.CENTER)
        inner.set_valign(Gtk.Align.CENTER)
        inner.append(label("Keybinding Cheat Sheet", "help-title"))
        inner.append(Gtk.Separator())
        grid = Gtk.Grid()
        grid.set_column_spacing(40)
        grid.set_row_spacing(4)
        grid.set_margin_top(12)
        for i, (k, d) in enumerate(HELP):
            grid.attach(label(k, "help-key"), 0, i, 1, 1)
            grid.attach(label(d, "help-desc"), 1, i, 1, 1)
        inner.append(grid)
        inner.append(label("press any key to close…", "hints"))
        outer.append(inner)
        outer.set_vexpand(True)
        inner.set_vexpand(True)
        return outer

    # ── keyboard ────────────────────────────────────────────────────────
    def _key(self, _c, kv, _code, state):
        if not hasattr(self, "stack"):
            return False
        if self.help.get_visible():
            self.help.set_visible(False)
            return True
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        focus = self.get_focus()
        typing = isinstance(focus, (Gtk.Text, Gtk.TextView, Gtk.Entry))
        if kv == Gdk.KEY_Escape:
            if typing:
                if focus.get_ancestor(Gtk.Entry) is self.search or focus is self.search:
                    if self.search.get_text():
                        self.search.set_text("")
                        self.go(self._prev_view[0])
                self.mail_page.list.grab_focus()
                return True
            return False
        if (ctrl and kv == Gdk.KEY_r) or kv == Gdk.KEY_F5:
            self.refresh()
            return True
        if typing or ctrl or state & Gdk.ModifierType.ALT_MASK:
            return False
        cal = self.stack.get_visible_child_name() == "calendar"
        if self._g:
            self._g = False
            target = {Gdk.KEY_i: "inbox", Gdk.KEY_s: "starred", Gdk.KEY_t: "sent",
                      Gdk.KEY_d: "drafts", Gdk.KEY_a: "all", Gdk.KEY_c: "calendar"}.get(kv)
            if target == "calendar":
                self._nav("calendar", "Calendar")
            elif target:
                self.go(target)
            return True
        ch = chr(Gdk.keyval_to_unicode(kv)) if Gdk.keyval_to_unicode(kv) else ""
        if ch == "g":
            self._g = True
            GLib.timeout_add(1500, lambda: setattr(self, "_g", False) or False)
            return True
        if ch == "?":
            self.help.set_visible(True)
            return True
        if ch == ",":
            self.open_settings()
            return True
        if ch == "c":
            self.compose()
            return True
        if ch == "/":
            self.search.grab_focus()
            return True
        if cal:
            if ch == "h":
                self.cal_page.shift(-7)
            elif ch == "l":
                self.cal_page.shift(7)
            elif ch == "t":
                self.cal_page.go_today()
            elif ch == "n":
                self.cal_page.focus_quick()
            else:
                return False
            return True
        mp = self.mail_page
        if ch == "j":
            mp.move(1)
        elif ch == "k":
            mp.move(-1)
        elif kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and isinstance(focus, Gtk.ListBoxRow):
            row = mp.list.get_selected_row()
            if row:
                mp.open_thread(row.thread)
        elif ch == "e":
            self.act("archive")
        elif ch == "#" or kv == Gdk.KEY_Delete:
            self.act("trash")
        elif ch == "!":
            self.act("spam")
        elif ch == "s":
            self.act("star")
        elif ch == "U":
            self.act("unread")
        elif ch == "I":
            self.act("read")
        elif ch == "r":
            self.act("reply")
        elif ch == "a":
            self.act("replyall")
        elif ch == "f":
            self.act("forward")
        else:
            return False
        return True

    # ── theme ───────────────────────────────────────────────────────────
    def retheme(self, p):
        self.palette = p
        if hasattr(self, "mail_page"):
            self.mail_page.retheme(p)
            if self.stack.get_visible_child_name() == "calendar":
                self.cal_page._draw_week()

    def do_close_request(self):
        for w in (self.imap, self.poll, self.smtp, self.cal):
            w.shutdown()
        return False


class App(Gtk.Application):
    def __init__(self, opts):
        super().__init__(application_id=APP_ID if not opts.demo else APP_ID + ".Demo",
                         flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.opts = opts
        self.win = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.palette = theme.load()
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", self.palette["dark"])
        self.css = Gtk.CssProvider()
        self.css.load_from_string(theme.css_full(self.palette))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER)
        self.watcher = theme.Watcher(self._retheme)

    def _retheme(self, p):
        self.palette = p
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", p["dark"])
        self.css.load_from_string(theme.css_full(p))
        if self.win:
            self.win.retheme(p)

    def do_activate(self):
        if not self.win:
            self.win = Window(self, self.opts)
            if self.opts.screenshot:
                GLib.timeout_add(self.opts.delay, self._shot)
        self.win.present()

    def _shot(self):
        w = self.win
        if self.opts.open is not None and hasattr(w, "mail_page"):
            row = w.mail_page.list.get_row_at_index(self.opts.open)
            if row and not getattr(self, "_opened", False):
                self._opened = True
                w.mail_page.list.select_row(row)
                GLib.timeout_add(1500, self._shot)
                return False
        paintable = Gtk.WidgetPaintable.new(w)
        snap = Gtk.Snapshot()
        paintable.snapshot(snap, w.get_width(), w.get_height())
        node = snap.to_node()
        tex = w.get_renderer().render_texture(node, None)
        tex.save_to_png(self.opts.screenshot)
        print("saved", self.opts.screenshot)
        self.quit()
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hayabune", description="Hayabune: a fast Gmail + Google Calendar client")
    ap.add_argument("--demo", action="store_true", help="offline demo data")
    ap.add_argument("--view", choices=["mail", "calendar"], default="mail")
    ap.add_argument("--screenshot", metavar="PNG", help=argparse.SUPPRESS)
    ap.add_argument("--open", type=int, nargs="?", const=0, default=None, help=argparse.SUPPRESS)
    ap.add_argument("--delay", type=int, default=2500, help=argparse.SUPPRESS)
    opts = ap.parse_args(argv)
    app = App(opts)
    return app.run([sys.argv[0]])
