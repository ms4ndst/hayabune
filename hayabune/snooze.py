"""Snooze: put a conversation away until a time you pick, then back in the inbox.

Gmail's own snooze can't be reached over IMAP, so Hayabune does it itself. A
snoozed conversation leaves the inbox and gets the label Hayabune/Snoozed, so
Gmail on the web and on your phone show where it went. Wake times are kept in
~/.config/hayabune/snoozed.json. When a time comes Hayabune puts the
conversation back in the inbox, unread, with a notification; if it wasn't
running then, it does so at its next start. Take the label off anywhere and
the conversation stays where it is.
"""
import json
import os
from datetime import datetime, timedelta

from gi.repository import GLib, Gtk

from .widgets import hbox, label, vbox

LABEL = "Hayabune/Snoozed"
WOKE_DAYS = 3  # a conversation back from snooze sorts at the top of the inbox this long


def _at(day, hour):
    return day.replace(hour=hour, minute=0, second=0, microsecond=0)


def choices(now=None):
    """The quick times, like Gmail's: [(title, datetime)]."""
    now = now or datetime.now().astimezone()
    out = []
    if now.hour < 17:
        out.append(("later today", _at(now, 18)))
    out.append(("tomorrow", _at(now + timedelta(days=1), 8)))
    if now.weekday() < 4:  # Mon-Thu; on Friday "tomorrow" is already Saturday
        out.append(("this weekend", _at(now + timedelta(days=5 - now.weekday()), 8)))
    out.append(("next week", _at(now + timedelta(days=7 - now.weekday()), 8)))
    return out


def describe(when, now=None):
    """'18:00', 'tomorrow 08:00', 'Sat 08:00' or '24 Dec 08:00'."""
    now = now or datetime.now().astimezone()
    t = when.strftime("%H:%M")
    if when.date() == now.date():
        return t
    if when.date() == (now + timedelta(days=1)).date():
        return f"tomorrow {t}"
    if (when.date() - now.date()).days < 7:
        return when.strftime("%a ") + t
    return when.strftime("%d %b ").lstrip("0") + t


class Store:
    """Snoozed conversations {thrid: {until, subject}} and recent wake-ups {thrid: when}."""

    def __init__(self, folder):
        self.path = os.path.join(folder, "snoozed.json")
        try:
            with open(self.path) as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        self.snoozed = d.get("snoozed", {})
        self.woken = d.get("woke", {})
        cutoff = datetime.now().astimezone() - timedelta(days=WOKE_DAYS)
        self.woken = {k: v for k, v in self.woken.items() if datetime.fromisoformat(v) > cutoff}

    def _save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"snoozed": self.snoozed, "woke": self.woken}, f, indent=1)
        os.replace(tmp, self.path)

    def add(self, thrid, when, subject):
        self.snoozed[thrid] = {"until": when.isoformat(), "subject": subject}
        self.woken.pop(thrid, None)
        self._save()

    def remove(self, thrid):
        if self.snoozed.pop(thrid, None) is not None:
            self._save()

    def until(self, thrid):
        x = self.snoozed.get(thrid)
        return datetime.fromisoformat(x["until"]) if x else None

    def due(self, now=None):
        now = now or datetime.now().astimezone()
        return [(k, v) for k, v in self.snoozed.items() if datetime.fromisoformat(v["until"]) <= now]

    def woke(self, thrid):
        self.snoozed.pop(thrid, None)
        self.woken[thrid] = datetime.now().astimezone().isoformat()
        self._save()

    def order(self, threads):
        """Inbox order with conversations just back from snooze at their wake-up time."""
        if not self.woken:
            return threads

        def key(t):
            w = self.woken.get(t.thrid)
            d = t.latest.date
            return max(d, datetime.fromisoformat(w)) if w else d
        return sorted(threads, key=key, reverse=True)


def send_choices(now=None):
    """Send later's quick times, like Gmail's schedule send."""
    now = now or datetime.now().astimezone()
    tomorrow = now + timedelta(days=1)
    out = [("tomorrow morning", _at(tomorrow, 8)), ("tomorrow afternoon", _at(tomorrow, 13))]
    monday = _at(now + timedelta(days=7 - now.weekday()), 8)
    if monday.date() != tomorrow.date():
        out.append(("monday morning", monday))
    return out


class SnoozeMenu(Gtk.Popover):
    """Pick when: the quick times, or a date and time of your own. Snooze's
    menu, and send later's (title and times given)."""

    def __init__(self, anchor, on_pick, count=1, title=None, times=None, ok="snooze"):
        super().__init__()
        self.on_pick = on_pick
        self.set_parent(anchor)
        self.add_css_class("labelpicker")
        self.connect("closed", lambda p: GLib.idle_add(p.unparent))
        box = vbox(4)
        box.set_size_request(280, -1)
        what = "" if count == 1 else f" {count} CONVERSATIONS"
        box.append(label(title or ("SNOOZE" + what + " UNTIL"), "fieldset-title"))
        first = None
        for title, when in (times if times is not None else choices()):
            b = Gtk.Button()
            b.add_css_class("pick-row")
            days = (when.date() - datetime.now().date()).days
            at = when.strftime("%H:%M" if days == 0 else "%a %H:%M" if days < 6 else "%a %-d %b %H:%M")
            b.set_child(hbox(8, label(title, hexpand=True), label(at, "muted")))
            b.connect("clicked", lambda _b, w=when: self._pick(w))
            box.append(b)
            first = first or b
        self.custom = Gtk.Button()
        self.custom.add_css_class("pick-row")
        self.custom.set_child(hbox(8, label("pick date & time…", hexpand=True)))
        self.custom.connect("clicked", lambda _b: self._show_custom())
        box.append(self.custom)

        self.form = vbox(6)
        self.form.set_visible(False)
        self.cal = Gtk.Calendar()
        self.form.append(self.cal)
        self.time = Gtk.Entry()
        self.time.set_text("08:00")
        self.time.set_max_width_chars(6)
        self.time.connect("activate", lambda *_: self._custom_done())
        self.note = label("", "muted")
        ok = Gtk.Button(label=ok)
        ok.add_css_class("suggested-action")
        ok.connect("clicked", lambda *_: self._custom_done())
        self.form.append(hbox(8, label("time", "field-label"), self.time, self.note, ok))
        box.append(self.form)
        box.append(label("enter picks · esc closes", "hints"))
        self.set_child(box)
        if first:
            GLib.idle_add(lambda: (first.grab_focus(), False)[1])

    def _show_custom(self):
        self.custom.set_visible(False)
        self.form.set_visible(True)
        self.time.grab_focus()

    def _custom_done(self):
        try:
            hh, mm = (int(x) for x in self.time.get_text().strip().replace(".", ":").split(":"))
            d = self.cal.get_date()
            when = datetime(d.get_year(), d.get_month(), d.get_day_of_month(), hh, mm).astimezone()
        except (ValueError, TypeError):
            self.note.set_text("hh:mm")
            return
        if when <= datetime.now().astimezone():
            self.note.set_text("that's past")
            return
        self._pick(when)

    def _pick(self, when):
        # after the popover has let go of its anchor: snoozing may remove that row
        self.popdown()
        GLib.idle_add(lambda: (self.on_pick(when), False)[1])


class Scheduled:
    """Messages to send later, kept as Gmail drafts: {Message-ID: {until,
    subject, to}} in scheduled.json. The message itself stays in Gmail only."""

    def __init__(self, folder):
        self.path = os.path.join(folder, "scheduled.json")
        try:
            with open(self.path) as f:
                self.items = json.load(f)
        except (OSError, ValueError):
            self.items = {}

    def _save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.items, f, indent=1)
        os.replace(tmp, self.path)

    def add(self, msgid, when, subject, to):
        self.items[msgid] = {"until": when.isoformat(), "subject": subject, "to": to}
        self._save()

    def remove(self, msgid):
        if self.items.pop(msgid, None) is not None:
            self._save()

    def due(self, now=None):
        now = now or datetime.now().astimezone()
        return [(k, v) for k, v in self.items.items() if datetime.fromisoformat(v["until"]) <= now]

    def until(self, thread):
        """When a draft conversation goes out (None: not scheduled)."""
        ts = [datetime.fromisoformat(self.items[m.msgid]["until"]) for m in thread.messages if m.msgid in self.items]
        return min(ts) if ts else None
