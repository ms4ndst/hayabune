"""Conversation list + reader."""
import os
from datetime import datetime, timedelta

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit  # noqa: E402

from . import render  # noqa: E402
from .widgets import Fieldset, button, clear, hbox, label, vbox  # noqa: E402


def short_date(d):
    now = datetime.now().astimezone()
    if d.date() == now.date():
        return d.strftime("%H:%M")
    if d.date() == (now - timedelta(days=1)).date():
        return "yesterday"
    if (now - d).days < 6:
        return d.strftime("%a")
    if d.year == now.year:
        return d.strftime("%d %b")
    return d.strftime("%Y-%m-%d")


class ThreadRow(Gtk.ListBoxRow):
    def __init__(self, thread, me):
        super().__init__()
        self.thread = thread
        self.me = me
        self.build()

    def build(self):
        t = self.thread
        (self.add_css_class if t.unread else self.remove_css_class)("unread")
        names = t.participants(self.me)
        who = ", ".join(names[:3]) + (" …" if len(names) > 3 else "")
        top = hbox(6)
        dot = label("" if t.unread else " ", "t-dot")
        dot.set_size_request(10, -1)
        top.append(dot)
        top.append(label(who, "t-from", ellipsize=True, hexpand=True))
        if len(t.messages) > 1:
            top.append(label(str(len(t.messages)), "t-count"))
        if t.has_att:
            top.append(label("", "t-att"))
        if t.starred:
            top.append(label("", "t-star"))
        top.append(label(short_date(t.latest.date), "t-date"))
        mid = hbox(6)
        mid.set_margin_start(16)
        mid.append(label(t.subject, "t-subject", ellipsize=True, hexpand=True))
        for l in t.labels[:2]:
            mid.append(label(l.split("/")[-1], "chip"))
        snip = label(t.latest.snippet or " ", "t-snippet", ellipsize=True)
        snip.set_margin_start(16)
        self.set_child(vbox(2, top, mid, snip))


class MailPage(Gtk.Paned):
    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL)
        self.win = win
        self.view = "inbox"
        self.query = None
        self.folder = None
        self.threads = []
        self.current = None      # Thread
        self.messages = []       # full Messages of the open thread
        self.show_images = False
        self._load_seq = 0
        self._open_seq = 0
        self.oldest = None       # smallest uid loaded, for "load more"
        self.remaining = 0       # messages older than what's loaded
        self._loading_more = False
        self.rsvp = {}           # message index -> my response to its invite
        self._build()

    # ── layout ──────────────────────────────────────────────────────────
    def _build(self):
        left = vbox(0, cls="list-pane")
        head = hbox(8, cls="list-header")
        self.title = label("INBOX", "view-title")
        self.meta = label("", "view-meta", hexpand=True)
        self.meta.set_xalign(1)
        head.append(self.title)
        head.append(self.meta)
        left.append(head)
        self.list = Gtk.ListBox()
        self.list.add_css_class("threads")
        self.list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.list.connect("row-selected", self._on_row_selected)
        self.list.set_placeholder(self._placeholder())
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.more = Gtk.Button(label="")
        self.more.add_css_class("more-btn")
        self.more.connect("clicked", lambda _b: self.load_more())
        self.more.set_visible(False)
        sc.set_child(vbox(0, self.list, self.more))
        sc.set_vexpand(True)
        sc.connect("edge-reached", lambda _s, pos: pos == Gtk.PositionType.BOTTOM and self.load_more())
        left.append(sc)
        left.set_size_request(340, -1)
        self.set_start_child(left)
        self.set_resize_start_child(False)
        self.set_shrink_start_child(False)
        self.set_position(420)

        right = vbox(0)
        self.reader_stack = Gtk.Stack()
        self.reader_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.reader_stack.set_transition_duration(120)
        self.reader_stack.add_named(self._empty(), "empty")

        reader = vbox(0)
        rh = vbox(6, cls="reader-head")
        top = hbox(8)
        self.subject = label("", "subject", wrap=True, hexpand=True)
        self.subject.set_selectable(True)
        top.append(self.subject)
        rh.append(top)
        acts = hbox(2)
        self.chips = hbox(6)
        self.chips.set_hexpand(True)
        acts.append(self.chips)
        self.btn_images = button("  show images", "Load remote images in this conversation",
                                 "pill", self.toggle_images)
        self.btn_images.set_visible(False)
        acts.append(self.btn_images)
        self.btn_trust = button("\uf00c  always for this sender", "Show remote images from this sender from now on",
                                "pill", self.trust_sender)
        self.btn_trust.set_visible(False)
        acts.append(self.btn_trust)
        self.btn_star = button("", "Star  (s)", "icon", lambda: self.win.act("star"))
        for glyph, tip, cmd in (("", "Archive  (e)", "archive"),
                                ("", "Trash  (#)", "trash"),
                                ("", "Mark unread  (U)", "unread"),
                                ("", "Report spam  (!)", "spam")):
            acts.append(button(glyph, tip, "icon", self.win.act, cmd))
        acts.append(self.btn_star)
        self.btn_label = button("\uf02b", "Labels  (l)", "icon", lambda: self.win.act("label"))
        self.btn_move = button("\uf07c", "Move to  (v)", "icon", lambda: self.win.act("move"))
        acts.append(self.btn_label)
        acts.append(self.btn_move)
        acts.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        for glyph, tip, cmd in (("", "Reply  (r)", "reply"),
                                ("", "Reply all  (a)", "replyall"),
                                ("", "Forward  (f)", "forward")):
            acts.append(button(glyph, tip, "icon", self.win.act, cmd))
        rh.append(acts)
        reader.append(rh)

        self.web = self._webview()
        self.web.set_vexpand(True)
        reader.append(self.web)
        self.reader_stack.add_named(reader, "reader")
        self.loading = vbox(10)
        self.loading.set_valign(Gtk.Align.CENTER)
        sp = Gtk.Spinner()
        sp.start()
        self.loading.append(sp)
        self.loading.append(label("loading conversation…", "empty-hint", xalign=0.5))
        self.reader_stack.add_named(self.loading, "loading")
        right.append(self.reader_stack)
        right.set_vexpand(True)
        self.set_end_child(right)
        self.set_resize_end_child(True)
        self.set_shrink_end_child(False)

    def _placeholder(self):
        self.ph_label = label("loading…", "empty-hint", xalign=0.5)
        b = vbox(8, self.ph_label)
        b.set_valign(Gtk.Align.CENTER)
        b.set_margin_top(60)
        return b

    def _empty(self):
        b = vbox(12)
        b.set_valign(Gtk.Align.CENTER)
        b.set_halign(Gtk.Align.CENTER)
        b.append(label("", "empty-glyph", xalign=0.5))
        b.append(label("NO CONVERSATION SELECTED", "empty-title", xalign=0.5))
        b.append(label("j / k  move  ·  enter  open  ·  c  compose  ·  ?  all keys", "empty-hint", xalign=0.5))
        return b

    def _webview(self):
        session = WebKit.NetworkSession.new_ephemeral()
        web = WebKit.WebView(network_session=session)
        s = web.get_settings()
        s.set_enable_javascript(True)       # our nonce'd resizer only (CSP + sandbox)
        s.set_javascript_can_open_windows_automatically(False)
        s.set_enable_developer_extras(False)
        s.set_auto_load_images(True)        # remote images are gated by CSP instead
        s.set_enable_page_cache(False)
        s.set_default_font_family("JetBrainsMono Nerd Font")
        web.connect("decide-policy", self._decide)
        web.connect("context-menu", lambda *a: True)
        return web

    def retheme(self, p):
        self.web.set_background_color(_rgba(p["base"]))
        if self.messages:
            self._render()

    # ── loading ─────────────────────────────────────────────────────────
    def show_view(self, view, query=None, title=None):
        self.view, self.query = view, query
        self.title.set_text((title or view).upper())
        self.meta.set_text("")
        self.load(keep_selection=False)

    def load(self, keep_selection=True, quiet=False):
        self._load_seq += 1
        seq = self._load_seq
        keep = self.current.thrid if (keep_selection and self.current) else None
        if not quiet:
            self.win.busy("syncing")
        if not keep_selection:
            self.set_threads([], None)
            self.ph_label.set_text("loading…")
            self.close_reader()
            cached = self.win.cache_get(self.view) if not self.query else None
            if cached:
                self.set_threads(cached, None)

        def done(res):
            if seq != self._load_seq:
                return
            self.folder = res["folder"]
            self.set_threads(res["threads"], keep)
            self.oldest, self.remaining = res.get("oldest"), res.get("remaining", 0)
            self._update_more()
            self.ph_label.set_text("nothing here  ·  inbox zero " if self.view == "inbox" and not self.query
                                   else "no conversations")
            if not self.query:
                self.win.cache_put(self.view, res["threads"])
            self.win.synced()
        self.win.imap.run(self.win.mail.list_view, self.view, 150, self.query, done=done)

    def _update_more(self):
        n = len(self.threads)
        self.meta.set_text(f"{n} conversations" + (f" · {self.remaining} older msgs" if self.remaining else ""))
        self.more.set_visible(bool(self.remaining))
        self.more.set_label("loading older…" if self._loading_more else f"\uf107  load older  ·  {self.remaining} left")

    def load_more(self):
        if self._loading_more or not self.remaining or not self.oldest:
            return
        self._loading_more = True
        self._update_more()
        seq = self._load_seq

        def done(res):
            self._loading_more = False
            if seq != self._load_seq:
                return
            self.merge(res["summaries"])
            self.oldest, self.remaining = res.get("oldest"), res.get("remaining", 0)
            self._update_more()

        def fail(e):
            self._loading_more = False
            self._update_more()
            self.win.error(e)
        self.win.imap.run(self.win.mail.list_view, self.view, 100, self.query, self.oldest,
                          done=done, error=fail)

    def merge(self, summaries):
        """Add an older page: messages of threads already listed join them."""
        from .gmail import group_threads
        by_id = {t.thrid: t for t in self.threads}
        fresh = []
        for t in group_threads(summaries):
            if t.thrid in by_id:
                old = by_id[t.thrid]
                known = {m.uid for m in old.messages}
                old.messages = sorted(old.messages + [m for m in t.messages if m.uid not in known],
                                      key=lambda m: m.date)
                row = self.row_for(t.thrid)
                if row:
                    row.build()
            else:
                fresh.append(t)
        fresh.sort(key=lambda t: t.latest.date, reverse=True)
        self._suppress = True
        for t in fresh:
            self.threads.append(t)
            self.list.append(ThreadRow(t, self.win.me))
        self._suppress = False

    def set_threads(self, threads, keep):
        self.threads = threads
        self._suppress = True
        clear(self.list)
        sel = None
        for t in threads:
            row = ThreadRow(t, self.win.me)
            self.list.append(row)
            if keep and t.thrid == keep:
                sel = row
        if sel:
            self.list.select_row(sel)
        self._suppress = False

    def row_for(self, thrid):
        i = 0
        while (row := self.list.get_row_at_index(i)) is not None:
            if row.thread.thrid == thrid:
                return row
            i += 1
        return None

    # ── selection / reader ──────────────────────────────────────────────
    def _on_row_selected(self, _lb, row):
        if getattr(self, "_suppress", False) or row is None:
            return
        self.open_thread(row.thread)

    def open_thread(self, thread):
        self.current = thread
        self.show_images = False
        self._open_seq += 1
        seq = self._open_seq
        self.subject.set_text(thread.subject)
        self._update_head()
        self.reader_stack.set_visible_child_name("loading")

        def done(msgs):
            if seq != self._open_seq:
                return
            self.messages = msgs
            if mark:
                for m in thread.messages:
                    m.flags.add("\\Seen")
                row = self.row_for(thread.thrid)
                if row and was_unread:
                    row.build()
                    self.win.bump_unread(-1 if self.view == "inbox" else 0)
            if not msgs:
                self.reader_stack.set_visible_child_name("empty")
                return
            remote = render.has_remote_images(msgs)
            self.show_images = remote and self._images_allowed(msgs)
            self.btn_images.set_visible(remote)
            self._update_image_buttons()
            self.rsvp = {}
            invites = [(i, m.invite) for i, m in enumerate(msgs) if m.invite]
            if invites and getattr(self.win, "calendar", None):
                self._lookup_invites(invites, seq)
            self._render()
            self.reader_stack.set_visible_child_name("reader")
        mark = self.win.settings.get("mark_read", "open") == "open"
        was_unread = thread.unread  # before the fetch: it may flip the flags
        self.win.imap.run(self.win.mail.get_thread, thread.thrid, self.folder, mark, done=done,
                          error=lambda e: (self.win.error(e), self.reader_stack.set_visible_child_name("empty")))

    def _lookup_invites(self, invites, seq):
        """Find each invitation in Google Calendar (Gmail adds them there) for its status."""
        def run():
            out = {}
            for i, inv in invites:
                ev = self.win.calendar.find_ical(inv["UID"])
                out[i] = ev
            return out

        def done(found):
            if seq != self._open_seq:
                return
            self.invite_events = found
            self.rsvp = {i: (ev.my_status if ev else None) for i, ev in found.items()}
            self._render()
        self.invite_events = {}
        self.win.cal.run(run, done=done, error=lambda e: None)

    def answer_invite(self, i, status):
        ev = getattr(self, "invite_events", {}).get(i)
        if not ev:
            self.win.flash("this invitation isn't in your Google Calendar yet")
            return
        self.rsvp[i] = status
        self._render()
        self.win.cal.run(self.win.calendar.rsvp, ev, status,
                         done=lambda _r: self.win.flash({"accepted": "going \uf00c", "tentative": "maybe",
                                                         "declined": "declined"}[status]),
                         error=self.win.error)

    def _update_head(self):
        t = self.current
        clear(self.chips)
        if not t:
            return
        for l in t.labels:
            self.chips.append(label(l, "chip"))
        self.btn_star.set_label("" if t.starred else "")
        (self.btn_star.add_css_class if t.starred else self.btn_star.remove_css_class)("yellow")

    def _render(self):
        html = render.thread_html(self.messages, self.win.palette, self.show_images, self.win.me,
                                  rsvp=self.rsvp)
        self.web.load_html(html, None)

    def _senders(self, msgs):
        me = self.win.me.lower()
        return {m.from_email.lower() for m in msgs if m.from_email and m.from_email.lower() != me}

    def _images_allowed(self, msgs):
        """Remote images load by default (like Gmail), never in spam; with the
        "ask" setting only for senders you've trusted."""
        if self.view == "spam":
            return False
        st = self.win.settings
        if st.get("remote_images", "always") == "always":
            return True
        senders = self._senders(msgs)
        return bool(senders) and senders <= set(st.get("image_senders", []))

    def _update_image_buttons(self):
        self.btn_images.set_label("\uf070  hide images" if self.show_images else "\uf03e  show images")
        ask = self.win.settings.get("remote_images", "always") != "always"
        self.btn_trust.set_visible(ask and self.btn_images.get_visible() and not self.show_images
                                   and self.view != "spam" and bool(self._senders(self.messages)))

    def toggle_images(self):
        self.show_images = not self.show_images
        self._update_image_buttons()
        self._render()

    def trust_sender(self):
        st = self.win.settings
        st["image_senders"] = sorted(set(st.get("image_senders", [])) | self._senders(self.messages))
        self.win.save_settings()
        self.show_images = True
        self._update_image_buttons()
        self._render()

    def close_reader(self):
        self.current = None
        self.messages = []
        self.reader_stack.set_visible_child_name("empty")

    # ── links, attachments and inline actions from the WebView ─────────
    def _decide(self, web, decision, kind):
        if kind not in (WebKit.PolicyDecisionType.NAVIGATION_ACTION, WebKit.PolicyDecisionType.NEW_WINDOW_ACTION):
            return False
        uri = decision.get_navigation_action().get_request().get_uri() or ""
        if uri.startswith(("about:", "data:")) and kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION:
            return False
        decision.ignore()
        if uri.startswith("hayabune-att:"):
            i, j = (int(x) for x in uri.split(":", 1)[1].split("/"))
            self.save_attachment(self.messages[i].attachments[j])
        elif uri.startswith("hayabune-rsvp:"):
            status, i = uri.split(":", 1)[1].split("/")
            self.answer_invite(int(i), status)
        elif uri.startswith("hayabune-act:"):
            cmd, i = uri.split(":", 1)[1].split("/")
            self.win.compose_from(cmd, self.messages[int(i)])
        elif uri.startswith("mailto:"):
            self.win.compose_mailto(uri)
        elif uri.startswith(("http:", "https:")):
            Gtk.UriLauncher.new(uri).launch(self.win, None, None, None)
        return True

    def save_attachment(self, att):
        d = Gtk.FileDialog()
        d.set_initial_name(att.filename)
        dl = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
        if dl:
            d.set_initial_folder(Gio.File.new_for_path(dl))

        def saved(dialog, res):
            try:
                f = dialog.save_finish(res)
            except GLib.Error:
                return
            path = f.get_path()
            with open(path, "wb") as fh:
                fh.write(att.data)
            self.win.flash(f"saved {os.path.basename(path)}")
        d.save(self.win, None, saved)

    # ── keyboard navigation ─────────────────────────────────────────────
    def move(self, delta):
        row = self.list.get_selected_row()
        idx = (row.get_index() + delta) if row else 0
        nxt = self.list.get_row_at_index(max(0, idx))
        if nxt:
            self.list.select_row(nxt)
            nxt.grab_focus()

    def restore(self, thread, idx):
        """Undo: put a removed conversation back where it was and select it."""
        if self.row_for(thread.thrid):
            return
        self.threads.insert(min(idx, len(self.threads)), thread)
        row = ThreadRow(thread, self.win.me)
        self.list.insert(row, idx)
        self.list.select_row(row)
        self._update_more()

    def remove_current(self):
        """Drop the open thread from the list (archive/trash) and open the next one.
        Returns its position, for undo."""
        row = self.list.get_selected_row()
        if not row:
            return None
        idx = row.get_index()
        self._suppress = True
        self.list.remove(row)
        self.threads = [t for t in self.threads if t is not row.thread]
        self._suppress = False
        nxt = self.list.get_row_at_index(idx) or self.list.get_row_at_index(idx - 1)
        if nxt:
            self.list.select_row(nxt)
        else:
            self.close_reader()
        self._update_more()
        return idx


def _rgba(h):
    c = Gdk.RGBA()
    c.parse(h)
    return c
