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
from . import collect  # noqa: E402
from . import theme  # noqa: E402
from .calview import CalPage  # noqa: E402
from .compose import Compose  # noqa: E402
from .gmail import VIEWS, Summary, Thread  # noqa: E402
from .mailview import MailPage  # noqa: E402
from .sidebar import Sidebar  # noqa: E402
from .widgets import button, hbox, label, vbox  # noqa: E402
from .snooze import LABEL as SNOOZE_LABEL, Scheduled, Store as SnoozeStore  # noqa: E402
from .worker import Worker  # noqa: E402

APP_ID = "dev.mgns.Hayabune"
CONFIG = os.path.join(GLib.get_user_config_dir(), "hayabune")
CACHE = os.path.join(GLib.get_user_cache_dir(), "hayabune")

HINTS = "c compose  ·  / search  ·  e archive  ·  # trash  ·  l label  ·  z undo  ·  r reply  ·  g c calendar  ·  ? keys"
UNDO_SECONDS = 6          # archive / trash / spam / move wait this long before they happen
UNDO_SEND_SECONDS = 10    # and sending this long

HELP = [
    ("j / k", "next / previous conversation"),
    ("enter", "open conversation"),
    ("e", "archive"),
    ("# / delete", "move to trash"),
    ("!", "report spam"),
    ("s", "star / unstar"),
    ("l / v", "labels / move to label"),
    ("x / ctrl+click", "pick conversations (shift+click a range, ctrl+a all, esc clears)"),
    ("[ / ]", "inbox tabs: previous / next"),
    ("b", "snooze until later (in Snoozed: back now; in Scheduled: don't send)"),
    ("z", "undo archive, trash, move, snooze or send (for a few seconds)"),
    ("shift+u / shift+i, ctrl+i", "mark unread / read"),
    ("r / a / f", "reply / reply all / forward"),
    ("c", "compose"),
    ("/", "search (gmail syntax: from: has:attachment older_than:1y)"),
    ("esc", "clear search · leave a field"),
    ("ctrl+r / f5", "sync now"),
    ("ctrl+q", "quit (closing the window keeps Hayabune running for notifications)"),
    ("g i / s / t / d / a", "go to inbox / starred / sent / drafts / all mail"),
    ("g c", "go to calendar"),
    ("h / l / t", "calendar: previous week / next week / today"),
    ("n / shift+n", "calendar: quick add / new event form"),
    ("w / m / d", "calendar: week / month / agenda"),
    ("ctrl+enter", "compose: send"),
    ("ctrl+shift+enter", "compose: send later"),
    ("ctrl+s", "compose: save draft"),
    (",", "settings (signature, theme, reminders)"),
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
        from . import spell
        spell.apply(self.settings)
        self._quitting = False
        self.categories = {}      # inbox category -> (total, unread), when Gmail sorts mail into tabs
        self.snoozes = SnoozeStore(CONFIG)
        self.scheduled = Scheduled(CONFIG)
        self.imap = Worker("imap", self.error)
        self.poll = Worker("poll")
        self.smtp = Worker("smtp", self.error)
        self.cal = Worker("cal", self.error)
        self.uidnext = None
        self.inbox_unread = 0
        self._g = False
        self._flash_id = 0
        self._prev_view = ("inbox", "Inbox")
        self._pending = None      # (label, run, undo, timer id) of the action waiting out its undo window
        self._reminded = set()
        self.upcoming = []
        self.idle = None
        self.account = None
        from .contacts import AddressBook
        self.book = AddressBook("")

        if opts.demo:
            from .demo import DemoCal, DemoMail, ME
            self.me, self.account_name = ME, "You"
            self.mail, self.mail_poll, self.calendar = DemoMail(), DemoMail(), DemoCal()
            self.book.entries = {a: {"name": n, "weight": w, "last": l}
                                 for n, a, w, l in DemoMail().harvest_addresses()}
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
        from .contacts import AddressBook
        self.book = AddressBook(acc.email)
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
        self.undo_btn = button("\uf0e2  undo  (z)", "Undo", "undo", self.undo)
        self.undo_btn.set_visible(False)
        footer.append(self.undo_btn)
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
        self.connect("notify::visible", lambda w, _p: w.get_visible() and self.mail_page.wake())

        self.imap.run(self.mail.connect, done=self._connected)
        self.sidebar.select("inbox", notify=False)
        self.mail_page.show_view("inbox", title="Inbox")
        GLib.timeout_add_seconds(60, self._poll)
        GLib.timeout_add_seconds(300, lambda: (self.refresh_next_up(), True)[1])
        self._poll()
        self.refresh_next_up()
        GLib.timeout_add_seconds(30, self._remind)
        self._waking = False
        GLib.timeout_add_seconds(30, self._wake_snoozed)
        GLib.timeout_add_seconds(4, lambda: (self._wake_snoozed(), False)[1])  # catch up after a restart
        self._snooze_count()
        self._sending_later = False
        GLib.timeout_add_seconds(30, self._send_scheduled)
        GLib.timeout_add_seconds(6, lambda: (self._send_scheduled(), False)[1])
        if not self.opts.demo:
            from .gmail import IdleWatcher
            # Gmail pushes inbox changes over IMAP IDLE; the 60 s poll stays as a fallback
            self.idle = IdleWatcher(self.account, lambda: GLib.idle_add(self._idle_change))
            self.idle.start()
            if self.book.stale:
                self.contacts = Worker("contacts")
                from .gmail import Gmail

                def harvest():
                    g = Gmail(self.account)
                    try:
                        return self.book.refresh(g, self.account)
                    finally:
                        g.close()
                self.contacts.run(harvest, done=self.book.set, error=lambda e: None)
        if self.opts.compose:
            GLib.idle_add(lambda: (self.compose_mailto(self.opts.compose), False)[1])
        if self.opts.view == "calendar":
            GLib.idle_add(lambda: (self._nav("calendar", "Calendar"), False)[1])

    def _idle_change(self):
        self._poll()
        return False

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
        if self.tabs_on() and "primary" in self.categories:  # the Primary tab badge agrees at once
            total, unread = self.categories["primary"]
            self.categories["primary"] = (total, max(0, unread + delta))
            self.mail_page.update_tabs(reload=False)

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
        self.mail_page.show_view(SNOOZE_LABEL if key == "snoozed" else key, title=title)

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
                self.upcoming = nxt
                self.sidebar.set_next(nxt[0] if nxt else None)
                self.write_status()
            self.cal.run(self.calendar.events, ids, now, now + timedelta(days=7), done=got,
                         error=lambda e: None)
        self.cal.run(self.calendar.calendars, done=got_cals, error=lambda e: None)

    # ── background sync + notifications ─────────────────────────────────
    def _poll(self):
        def done(c):
            self._inbox_all_unread = c.get("inbox", 0)
            if not self.tabs_on():
                self.inbox_unread = self._inbox_all_unread
                self.sidebar.set_count("inbox", self.inbox_unread)
            self.sidebar.set_count("drafts", c.get("drafts", 0))
            self.sidebar.set_count("spam", c.get("spam", 0))
            nxt = c.get("uidnext")
            if self.uidnext and nxt and nxt > self.uidnext:
                # with tabs, only Primary mail notifies (like Gmail)
                self.poll.run(self.mail_poll.new_since, self.uidnext, self.tabs_on(), done=self._notify)
                if self.mail_page.view == "inbox" and self.stack.get_visible_child_name() == "mail":
                    self.mail_page.load(quiet=True)
            self.uidnext = nxt or self.uidnext
            if self.settings.get("inbox_tabs", "auto") != "off":
                self.poll.run(self.mail_poll.category_counts, done=self._got_categories, error=lambda e: None)
            self.write_status()
        self.poll.run(self.mail_poll.unread_counts, done=done, error=lambda e: None)
        return True

    # ── inbox tabs ──────────────────────────────────────────────────────
    def tabs_on(self):
        """Show Gmail's inbox tabs? "auto" = when Gmail sorts any of your inbox
        mail into promotions, social, updates or forums."""
        mode = self.settings.get("inbox_tabs", "auto")
        if mode != "auto":
            return mode == "on"
        if not self.categories:
            return self.settings.get("tabs_seen", False)  # last run's answer, so the inbox doesn't flip
        return any(self.categories.get(c, (0, 0))[0] for c in ("social", "promotions", "updates", "forums"))

    def _got_categories(self, c):
        self.categories = c
        on = self.tabs_on()
        if self.settings.get("inbox_tabs", "auto") == "auto" and self.settings.get("tabs_seen", False) != on:
            self.settings["tabs_seen"] = on
            self.save_settings()
        self.inbox_unread = c.get("primary", (0, 0))[1] if on else getattr(self, "_inbox_all_unread", 0)
        self.sidebar.set_count("inbox", self.inbox_unread)
        self.mail_page.update_tabs()
        self.write_status()

    def tabs_changed(self):
        """The inbox tabs setting changed."""
        if self.settings.get("inbox_tabs", "auto") == "off":
            self.categories = {}
            self.mail_page.update_tabs()
        else:
            self._poll()

    def write_status(self):
        """~/.cache/hayabune/status.json for the waybar module (bin/hayabune-waybar)."""
        if self.opts.demo or self.opts.screenshot:
            return
        from . import status
        nxt = self.upcoming[0] if self.upcoming else None
        status.write(self.inbox_unread, nxt)

    def desktop_reminds(self):
        """Is the linux-postinstall rice's calendar-reminder-daemon running? It
        already reminds of every calendar, Google's too (from each event's own
        alarm), so Hayabune stays quiet unless reminders were set here."""
        now = GLib.get_monotonic_time()
        if now - getattr(self, "_daemon_checked", -10**12) > 300 * 10**6:
            import subprocess
            try:
                r = subprocess.run(["pgrep", "-f", "calendar-reminder-daemon.py"], capture_output=True, timeout=3)
                self._daemon = r.returncode == 0
            except (OSError, subprocess.SubprocessError):
                self._daemon = False
            self._daemon_checked = now
        return self._daemon and not self.settings.get("reminders_own", False)

    def _remind(self):
        """Desktop notification a few minutes before each meeting."""
        from datetime import datetime, timedelta
        mins = int(self.settings.get("reminder_minutes", 5))
        if mins <= 0 or self.desktop_reminds():
            if self.upcoming and self.upcoming[0].end < datetime.now().astimezone():
                self.refresh_next_up()
            return True
        now = datetime.now().astimezone()
        for e in self.upcoming:
            key = (e.id, e.start.isoformat())
            if key in self._reminded or e.start <= now - timedelta(minutes=1):
                continue
            if e.start - now <= timedelta(minutes=mins):
                self._reminded.add(key)
                left = max(0, round((e.start - now).total_seconds() / 60))
                n = Gio.Notification.new(e.summary or "(no title)")
                body = f"{'now' if left == 0 else f'in {left} min'} · {e.start:%H:%M}–{e.end:%H:%M}"
                if e.location:
                    body += f"\n{e.location}"
                n.set_body(body)
                n.set_icon(Gio.ThemedIcon.new("x-office-calendar-symbolic"))
                n.set_priority(Gio.NotificationPriority.HIGH)
                if e.meet:
                    n.add_button_with_target("Join Meet", "app.open-uri", GLib.Variant("s", e.meet))
                    n.set_default_action_and_target("app.open-uri", GLib.Variant("s", e.meet))
                self.app.send_notification(f"remind-{e.id}", n)
        if self.upcoming and self.upcoming[0].end < now:
            self.refresh_next_up()
        return True

    # ── undo: actions wait a few seconds before they reach Gmail ────────
    def defer(self, text, run, undo, seconds=UNDO_SECONDS):
        self.flush()
        tid = GLib.timeout_add_seconds(seconds, self._fire)
        self._pending = (text, run, undo, tid)
        self._status(f" {text}")
        self.undo_btn.set_visible(True)

    def _fire(self):
        if self._pending:
            _t, run, _u, _tid = self._pending
            self._pending = None
            self.undo_btn.set_visible(False)
            run()
        return False

    def flush(self):
        """Do the waiting action now (another action came, or the window closes)."""
        if self._pending:
            GLib.source_remove(self._pending[3])
            self._fire()

    def undo(self):
        if not self._pending:
            return
        text, _run, undo, tid = self._pending
        self._pending = None
        GLib.source_remove(tid)
        self.undo_btn.set_visible(False)
        undo()
        self.flash(f"undone · {text.split(' ·')[0]}")

    def send_with_undo(self, comp, msg):
        def run():
            self.flash("sending…")
            self.smtp.run(self.mail.send, msg,
                          done=lambda _r: (self.flash("message sent \uf00c"), comp.sent()),
                          error=lambda e: comp.unsend(e))
        self.defer("sending in 10 s", run, comp.unsend, UNDO_SEND_SECONDS)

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
        self._mail_actions(n, [s.thrid for s in sums], "new-mail")
        self.app.send_notification("new-mail", n)

    def _mail_actions(self, n, thrids, nid):
        """Click opens the conversation; archive / mark read without opening Hayabune."""
        thrids = list(dict.fromkeys(thrids))
        ids = ",".join(thrids)
        if len(thrids) == 1:
            n.set_default_action_and_target("app.open-thread", GLib.Variant("s", thrids[0]))
            n.add_button_with_target("archive", "app.mail-op", GLib.Variant("s", f"archive|{nid}|{ids}"))
            n.add_button_with_target("mark read", "app.mail-op", GLib.Variant("s", f"read|{nid}|{ids}"))
        else:
            n.set_default_action("app.show")
            n.add_button_with_target("archive all", "app.mail-op", GLib.Variant("s", f"archive|{nid}|{ids}"))
            n.add_button_with_target("mark all read", "app.mail-op", GLib.Variant("s", f"read|{nid}|{ids}"))

    def open_thread_from_notification(self, thrid):
        self.present()
        mp = self.mail_page
        if self.stack.get_visible_child_name() != "mail" or mp.view != "inbox" or mp.query:
            self.go("inbox")
        mp.reveal(thrid)

    def mail_op_from_notification(self, op, nid, thrids):
        """A notification button: archive or mark read, while the window may be hidden."""
        self.app.withdraw_notification(nid)
        m, mp = self.mail, self.mail_page
        what = "conversation" if len(thrids) == 1 else f"{len(thrids)} conversations"

        def run():
            for t in thrids:
                m.archive(t) if op == "archive" else m.set_seen(t, True)
            return True

        def done(_r):
            self.flash(f"archived {what}" if op == "archive" else f"marked {what} read")
            if op == "archive" and mp.current and mp.current.thrid in thrids:
                mp.close_reader()
            if mp.view == "inbox" and not mp.query:
                mp.load(quiet=True)
            self._poll()
        self.imap.run(run, done=done, error=self.error)

    # ── snooze ──────────────────────────────────────────────────────────
    def _snooze_count(self):
        self.sidebar.set_count("snoozed", len(self.snoozes.snoozed))
        self.sidebar.set_count("scheduled", len(self.scheduled.items))

    # ── send later ──────────────────────────────────────────────────────
    def scheduled_saved(self, msg, when):
        from .snooze import describe
        self.scheduled.add(msg["Message-ID"].strip(), when, str(msg["Subject"] or ""), str(msg["To"] or ""))
        self._snooze_count()
        self.flash(f"will send {describe(when)} · it waits in Scheduled")
        if self.mail_page.view in ("scheduled", "drafts"):
            self.mail_page.load(quiet=True)

    def cancel_scheduled(self, ts):
        """In Scheduled: b keeps the message as a plain draft, unsent."""
        for t in ts:
            for m in t.messages:
                self.scheduled.remove(m.msgid)
        self.mail_page.remove_threads(ts)
        self._snooze_count()
        self.flash("won't be sent · it stays in Drafts")

    def _send_scheduled(self):
        """Send each message whose time has come (also those due while Hayabune was off)."""
        due = self.scheduled.due()
        if not due or self._sending_later or not hasattr(self, "mail_page"):
            return True
        self._sending_later = True
        m = self.mail if self.opts.demo else self.mail_poll
        from datetime import datetime

        def run():
            out = []
            for msgid, info in due:
                try:
                    out.append((msgid, info, m.send_draft(msgid)))
                except Exception:  # offline: the rest wait for the next try
                    break
            return out

        def done(out):
            from .snooze import describe
            self._sending_later = False
            now = datetime.now().astimezone()
            for msgid, info, ok in out:
                self.scheduled.remove(msgid)
                subject = info.get("subject") or "(no subject)"
                late = (now - datetime.fromisoformat(info["until"])).total_seconds() > 600
                if ok:
                    self.flash(f"sent: {subject}")
                    if late:
                        n = Gio.Notification.new("Sent late")
                        n.set_body(f"{subject}\nwas due {describe(datetime.fromisoformat(info['until']))}, "
                                   "while Hayabune wasn't running")
                        n.set_icon(Gio.ThemedIcon.new("mail-send-symbolic"))
                        self.app.send_notification(f"sent-{msgid}", n)
                else:
                    n = Gio.Notification.new("Not sent")
                    n.set_body(f"{subject}\nits draft was edited or deleted in Gmail, so it stayed unsent")
                    n.set_icon(Gio.ThemedIcon.new("dialog-warning-symbolic"))
                    n.set_default_action("app.show")
                    self.app.send_notification(f"unsent-{msgid}", n)
            self._snooze_count()
            if out and self.mail_page.view in ("scheduled", "drafts", "sent"):
                self.mail_page.load(quiet=True)
            if out:
                self._poll()
        self.poll.run(run, done=done, error=lambda e: setattr(self, "_sending_later", False))
        return True

    def snooze_menu(self, ts):
        from .snooze import SnoozeMenu
        mp = self.mail_page
        if mp.view == SNOOZE_LABEL:
            self.unsnooze_now(ts)
            return
        if mp.view == "scheduled":
            self.cancel_scheduled(ts)
            return
        anchor = mp.btn_snooze
        if not anchor.get_mapped():
            anchor = mp.list.get_selected_row() or mp
        SnoozeMenu(anchor, lambda when: self.snooze_threads(ts, when), len(ts)).popup()

    def snooze_threads(self, ts, when):
        from .snooze import describe
        mp = self.mail_page
        folder = mp.folder
        inbox = mp.view == "inbox" and not mp.query
        delta = -sum(1 for t in ts if t.unread) if mp.counts_unread() else 0
        removed = mp.remove_threads(ts) if inbox else []
        if not inbox:
            mp.clear_checks()
        if delta:
            self.bump_unread(delta)

        def fail(e):
            for t in ts:
                self.snoozes.remove(t.thrid)
            self._snooze_count()
            self.error(e)
            mp.load()

        def run():
            for t in ts:
                self.snoozes.add(t.thrid, when, t.subject)
            self._snooze_count()

            def go():
                for t in ts:
                    self.mail.snooze(t.thrid, SNOOZE_LABEL, folder)
                return True
            self.imap.run(go, done=lambda _r: None, error=fail)

        def undo():
            mp.restore_many(removed)
            if delta:
                self.bump_unread(-delta)
        what = "" if len(ts) == 1 else f" {len(ts)} conversations"
        self.defer(f"snoozed{what} until {describe(when)} · z to undo", run, undo)

    def unsnooze_now(self, ts):
        """In Snoozed: b puts the conversations back in the inbox now."""
        mp = self.mail_page
        mp.remove_threads(ts)
        for t in ts:
            self.snoozes.remove(t.thrid)
        self._snooze_count()

        def go():
            for t in ts:
                self.mail.unsnooze(t.thrid, SNOOZE_LABEL, mark_unread=False)
            return True
        what = "" if len(ts) == 1 else f" {len(ts)} conversations"
        self.imap.run(go, done=lambda _r: (self.flash(f"moved{what} back to the inbox"), self._poll()),
                      error=lambda e: (self.error(e), mp.load()))

    def _wake_snoozed(self):
        """Bring back each conversation whose snooze is over (also those missed while Hayabune was off)."""
        due = self.snoozes.due()
        if not due or self._waking or not hasattr(self, "mail_page"):
            return True
        self._waking = True
        m = self.mail if self.opts.demo else self.mail_poll

        def run():
            out = []
            for thrid, info in due:
                try:
                    out.append((thrid, info, m.unsnooze(thrid, SNOOZE_LABEL)))
                except Exception:  # offline: the rest wait for the next try
                    break
            return out

        def done(out):
            self._waking = False
            back = []
            for thrid, info, ok in out:
                if ok:
                    self.snoozes.woke(thrid)
                    back.append((thrid, info))
                else:   # the label was taken off elsewhere, or it was deleted: leave it be
                    self.snoozes.remove(thrid)
            self._snooze_count()
            if not back:
                return
            mp = self.mail_page
            if mp.view == "inbox" and not mp.query:
                mp.load(quiet=True)
            elif mp.view == SNOOZE_LABEL:
                mp.load(quiet=True)
            self._poll()
            if len(back) == 1:
                n = Gio.Notification.new("Back from snooze")
                n.set_body(back[0][1].get("subject") or "(no subject)")
            else:
                n = Gio.Notification.new(f"{len(back)} conversations back from snooze")
                n.set_body("\n".join(i.get("subject") or "(no subject)" for _t, i in back[:4]))
            n.set_icon(Gio.ThemedIcon.new("alarm-symbolic"))
            self._mail_actions(n, [t for t, _i in back], "snooze")
            self.app.send_notification("snooze", n)
        self.poll.run(run, done=done, error=lambda e: setattr(self, "_waking", False))
        return True

    # ── actions ─────────────────────────────────────────────────────────
    def act(self, cmd):
        mp = self.mail_page
        if self.stack.get_visible_child_name() != "mail":
            return
        if cmd in ("reply", "replyall", "forward"):
            if mp.messages:
                self.compose_from(cmd, mp.messages[-1])
            return
        picked = mp.checked_threads()
        if picked and cmd != "snooze":
            self._bulk(cmd, picked)
            return
        t = mp.current
        if not t:
            row = mp.list.get_selected_row()
            t = row.thread if row else None
        if cmd == "snooze":
            if picked or t:
                self.snooze_menu(picked or [t])
            return
        if not t:
            return
        folder, view, m = mp.folder, mp.view, self.mail
        counts = mp.counts_unread()
        done = lambda _r: None  # noqa: E731
        fail = lambda e: (self.error(e), mp.load())  # noqa: E731

        def removing(text, op, *args, unread_delta=0):
            """Take the conversation out of the list now; tell Gmail after the undo window."""
            idx = mp.remove_current()
            if unread_delta:
                self.bump_unread(unread_delta)

            def run():
                self.imap.run(op, t.thrid, *args, done=lambda _r: None, error=fail)

            def undo():
                if idx is not None:
                    mp.restore(t, idx)
                if unread_delta:
                    self.bump_unread(-unread_delta)
            self.defer(f"{text} · z to undo", run, undo)
        if cmd == "archive":
            if view != "inbox":
                self.imap.run(m.archive, t.thrid, folder, done=lambda _r: self.flash("archived"), error=fail)
                return
            removing("archived", m.archive, folder, unread_delta=-1 if t.unread and counts else 0)
        elif cmd == "trash":
            if view == "trash":
                return
            removing("moved to trash", m.trash, folder, unread_delta=-1 if t.unread and counts else 0)
        elif cmd == "spam":
            if view == "spam":
                return
            removing("reported as spam", m.spam, folder, unread_delta=-1 if t.unread and counts else 0)
        elif cmd == "inbox":
            if view in ("trash", "spam"):
                mp.remove_current()
            self.imap.run(m.move_to_inbox, t.thrid, folder, done=lambda _r: self.flash("moved to inbox"), error=fail)
        elif cmd in ("label", "move"):
            self.pick_label([t], cmd)
        elif cmd == "star":
            on = not t.starred
            for msg in (t.messages if not on else t.messages[-1:]):
                (msg.flags.add if on else msg.flags.discard)("\\Flagged")
            self._redraw(t)
            self.imap.run(m.set_starred, t.thrid, on, folder, done=done, error=fail)
        elif cmd in ("unread", "read"):
            seen = cmd == "read"
            was_unread = t.unread
            for msg in t.messages:
                (msg.flags.add if seen else msg.flags.discard)("\\Seen")
            self._redraw(t)
            if counts and was_unread == seen:  # only when the state really changes
                self.bump_unread(-1 if seen else 1)
            self.flash("marked read" if seen else "marked unread")
            self.imap.run(m.set_seen, t.thrid, seen, folder, done=done, error=fail)

    def _bulk(self, cmd, ts):
        """An action on several picked conversations (x, ctrl+click); undo as usual."""
        mp, m = self.mail_page, self.mail
        folder, view = mp.folder, mp.view
        counts = mp.counts_unread()
        what = f"{len(ts)} conversation" + ("s" if len(ts) != 1 else "")
        unread = sum(1 for t in ts if t.unread)
        fail = lambda e: (self.error(e), mp.load())  # noqa: E731

        def each(op, *args):
            def go():
                for t in ts:
                    op(t.thrid, *args)
                return True
            return go

        def removing(text, op, *args, delta=0):
            removed = mp.remove_threads(ts)
            if delta:
                self.bump_unread(delta)

            def run():
                self.imap.run(each(op, *args), done=lambda _r: None, error=fail)

            def undo():
                mp.restore_many(removed)
                if delta:
                    self.bump_unread(-delta)
            self.defer(f"{text} {what} · z to undo", run, undo)
        if cmd == "archive":
            if view != "inbox":
                self.imap.run(each(m.archive, folder), done=lambda _r: self.flash(f"archived {what}"), error=fail)
                mp.clear_checks()
                return
            removing("archived", m.archive, folder, delta=-unread if counts else 0)
        elif cmd == "trash":
            if view != "trash":
                removing("moved to trash", m.trash, folder, delta=-unread if counts else 0)
        elif cmd == "spam":
            if view != "spam":
                removing("reported as spam", m.spam, folder, delta=-unread if counts else 0)
        elif cmd == "inbox":
            if view in ("trash", "spam"):
                mp.remove_threads(ts)
            self.imap.run(each(m.move_to_inbox, folder), done=lambda _r: self.flash(f"moved {what} to inbox"),
                          error=fail)
        elif cmd in ("label", "move"):
            self.pick_label(ts, cmd)
        elif cmd == "star":
            on = not all(t.starred for t in ts)
            for t in ts:
                for msg in (t.messages if not on else t.messages[-1:]):
                    (msg.flags.add if on else msg.flags.discard)("\\Flagged")
                self._redraw(t)
            self.imap.run(each(m.set_starred, on, folder),
                          done=lambda _r: self.flash(f"{'starred' if on else 'unstarred'} {what}"), error=fail)
        elif cmd in ("unread", "read"):
            seen = cmd == "read"
            flips = sum(1 for t in ts if t.unread == seen)
            for t in ts:
                for msg in t.messages:
                    (msg.flags.add if seen else msg.flags.discard)("\\Seen")
                self._redraw(t)
            if counts and flips:
                self.bump_unread(-flips if seen else flips)
            self.flash(f"marked {what} {'read' if seen else 'unread'}")
            self.imap.run(each(m.set_seen, seen, folder), done=lambda _r: None, error=fail)

    def pick_label(self, ts, mode):
        """Label or move one conversation, or several picked ones."""
        from .labels import LabelPicker
        mp, m = self.mail_page, self.mail
        anchor = mp.btn_label if mode == "label" else mp.btn_move
        if not anchor.get_mapped():
            anchor = mp.list.get_selected_row() or mp
        fail = lambda e: (self.error(e), mp.load())  # noqa: E731
        labels = self.sidebar.labels if getattr(self.sidebar, "labels", None) else []
        what = "" if len(ts) == 1 else f" {len(ts)} conversations"
        current = [l for l in ts[0].labels if all(l in t.labels for t in ts[1:])]  # on all of them

        def toggle(name, on):
            for t in ts:
                for msg in t.messages:
                    if on and name not in msg.labels:
                        msg.labels.append(name)
                    elif not on and name in msg.labels:
                        msg.labels.remove(name)
                self._redraw(t)

            def go():
                for t in ts:
                    m.set_label(t.thrid, name, on, mp.folder)
                return True
            self.imap.run(go, done=lambda _r: self.flash(f"{'labelled' if on else 'removed'} {name}{what}"),
                          error=fail)

        def move(name):
            view, folder = mp.view, mp.folder
            if view == name:
                return
            removed = mp.remove_threads(ts)

            def run():
                def go():
                    for t in ts:
                        m.set_label(t.thrid, name, True, folder)
                        if view == "inbox":
                            m.archive(t.thrid, folder)
                        elif view not in ("starred", "all", "sent", "drafts", "important", "search"):
                            m.set_label(t.thrid, view, False, folder)
                    return True
                self.imap.run(go, done=lambda _r: None, error=fail)
            self.defer(f"moved{what} to {name} · z to undo", run, lambda: mp.restore_many(removed))

        def create(name, then):
            def made(labels):
                self.sidebar.set_labels(labels)
                (toggle(name, True) if then == "label" else move(name))
            self.imap.run(m.create_label, name, done=made, error=self.error)
        LabelPicker(anchor, labels, current, mode, toggle, move, create).open()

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
        w = getattr(self, "_settings_win", None)
        # only reuse a settings window that is really still open: presenting a
        # destroyed one gives a window that can't be closed
        if w is not None and w in Gtk.Window.list_toplevels() and not w.closed:
            w.present()
            return
        self._settings_win = SettingsWindow(self)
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
            if not typing and self.mail_page.checked:
                self.mail_page.clear_checks()
                return True
            if typing:
                if focus.get_ancestor(Gtk.Entry) is self.search or focus is self.search:
                    if self.search.get_text():
                        self.search.set_text("")
                        self.go(self._prev_view[0])
                self.mail_page.list.grab_focus()
                return True
            return False
        if ctrl and kv in (Gdk.KEY_q, Gdk.KEY_Q):
            self.quit_app()
            return True
        if (ctrl and kv == Gdk.KEY_r) or kv == Gdk.KEY_F5:
            self.refresh()
            return True
        if ctrl and kv in (Gdk.KEY_i, Gdk.KEY_I) and not typing \
                and self.stack.get_visible_child_name() == "mail":
            self.act("read")
            return True
        if ctrl and kv in (Gdk.KEY_a, Gdk.KEY_A) and not typing \
                and self.stack.get_visible_child_name() == "mail":
            self.mail_page.check_all()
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
        if ch == "z" and self._pending:
            self.undo()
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
            elif ch == "N":
                self.cal_page.new_event()
            elif ch in ("w", "m", "d"):
                self.cal_page.set_mode({"w": "week", "m": "month", "d": "agenda"}[ch])
            else:
                return False
            return True
        mp = self.mail_page
        if ch == "x":
            mp.toggle_check()
        elif ch in ("[", "]"):
            mp.cycle_tab(-1 if ch == "[" else 1)
        elif ch == "j":
            mp.move(1)
        elif ch == "k":
            mp.move(-1)
        elif kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and isinstance(focus, Gtk.ListBoxRow):
            row = mp.list.get_selected_row()
            if row:
                mp.open_thread(row.thread)
        elif ch == "e":
            self.act("archive")
        elif ch == "b":
            self.act("snooze")
        elif ch == "#" or kv == Gdk.KEY_Delete:
            self.act("trash")
        elif ch == "!":
            self.act("spam")
        elif ch == "s":
            self.act("star")
        elif ch == "l":
            self.act("label")
        elif ch == "v":
            self.act("move")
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
                self.cal_page.draw()

    # ── closing: keep running in the background, or quit ───────────────
    def background_ok(self):
        return (self.settings.get("background", True) and not self.opts.demo
                and not self.opts.screenshot and hasattr(self, "mail_page"))

    def do_close_request(self):
        if not self._quitting and self.background_ok():
            self.to_background()
            return True
        if self._open_composes():
            return True
        self._shutdown()
        return False

    def to_background(self):
        """Hide the window; mail sync, notifications, reminders and the bar go on."""
        self.flush()  # an action in its undo window happens now
        self.set_visible(False)
        self.mail_page.sleep()

    def _open_composes(self):
        """Refuse to quit while a message is being written: present it instead."""
        open_ = [w for w in Gtk.Window.list_toplevels() if isinstance(w, Compose) and w.get_visible()]
        if open_:
            open_[0].present()
            if self.get_visible():
                self.flash("finish or close the message you're writing first")
        return bool(open_)

    def quit_app(self):
        if self._open_composes():
            return
        self._quitting = True
        self._shutdown()
        self.app.quit()

    def _shutdown(self):
        waiting = bool(self._pending)
        self.flush()  # an action in its undo window still happens
        if self.idle:
            self.idle.stop()
        for w in (self.imap, self.poll, self.smtp, self.cal):
            w.shutdown(wait=waiting)


class App(Gtk.Application):
    def __init__(self, opts):
        super().__init__(application_id=APP_ID if not opts.demo else APP_ID + ".Demo",
                         flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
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
        act = Gio.SimpleAction.new("open-uri", GLib.VariantType.new("s"))
        act.connect("activate", lambda _a, v: Gio.AppInfo.launch_default_for_uri(v.get_string(), None))
        self.add_action(act)
        show = Gio.SimpleAction.new("show", None)
        show.connect("activate", lambda *_: self.activate())
        self.add_action(show)
        # notification click and buttons (new mail, back from snooze)
        open_t = Gio.SimpleAction.new("open-thread", GLib.VariantType.new("s"))
        open_t.connect("activate", lambda _a, v: self._ready() and self.win.open_thread_from_notification(v.get_string()))
        self.add_action(open_t)
        op = Gio.SimpleAction.new("mail-op", GLib.VariantType.new("s"))
        op.connect("activate", lambda _a, v: self._ready() and self.win.mail_op_from_notification(
            v.get_string().split("|")[0], v.get_string().split("|")[1], v.get_string().split("|")[2].split(",")))
        self.add_action(op)

    def _ready(self):
        if self.win and hasattr(self.win, "mail_page"):
            return True
        self.activate()
        return False

    def _retheme(self, p):
        self.palette = p
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", p["dark"])
        self.css.load_from_string(theme.css_full(p))
        if self.win:
            self.win.retheme(p)

    def do_command_line(self, cmdline):
        """Runs in the first instance, also when a later `hayabune ...` starts:
        that one hands over its arguments and exits."""
        args = cmdline.get_arguments()[1:]
        if "--quit" in args:
            if self.win:
                self.win.quit_app()
            return 0
        uri = next((a for a in args if a.lower().startswith("mailto:")), None)
        if self.win and uri and hasattr(self.win, "mail"):
            self.win.present()
            self.win.compose_mailto(uri)
            return 0
        if uri:
            self.opts.compose = uri
        if "--background" in args:
            if not self.win:   # start hidden; a later `hayabune` shows the window
                self.win = Window(self, self.opts)
                if not hasattr(self.win, "mail_page") or not self.win.settings.get("background", True):
                    # at login: not signed in yet, or "when closed: quit" -> stay out of the way
                    if hasattr(self.win, "mail_page"):
                        self.win._shutdown()
                    self.win.destroy()
                    self.win = None
                    return 0
                self.win.mail_page.sleep()
            return 0
        self.activate()
        return 0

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
    ap.add_argument("--background", action="store_true",
                    help="start without a window (notifications, reminders and the bar keep working)")
    ap.add_argument("--quit", action="store_true", help="quit a Hayabune running in the background")
    ap.add_argument("--screenshot", metavar="PNG", help=argparse.SUPPRESS)
    ap.add_argument("--open", type=int, nargs="?", const=0, default=None, help=argparse.SUPPRESS)
    ap.add_argument("--delay", type=int, default=2500, help=argparse.SUPPRESS)
    ap.add_argument("uri", nargs="?", help="a mailto: link to compose")
    opts = ap.parse_args(argv)
    opts.compose = opts.uri if opts.uri and opts.uri.lower().startswith("mailto:") else None
    collect.install()  # before any window exists: WebKit views must be freed on this thread
    app = App(opts)
    extra = ["--background"] if opts.background else []
    extra += ["--quit"] if opts.quit else []
    return app.run([sys.argv[0]] + ([opts.compose] if opts.compose else []) + extra)
