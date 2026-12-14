"""Offline demo data (`hayabune --demo`), used for previews and screenshots."""
from dataclasses import replace
from datetime import datetime, timedelta

from .gcal import Calendar, Event, week_start
from .gmail import Attachment, Message, Summary, group_threads

ME = "you@example.com"

_MAIL = [
    # thrid, from name, from email, subject, snippet/body, hours ago, flags, labels, att
    ("t1", "Ada Lindqvist", "ada@example.org", "Design review: theme engine v2",
     "Loved the fieldset panels. One thing: the accent on the today column clashes with the Yanaka palette, can we derive it?",
     2.6, {"\\Seen"}, ["Work"], False),
    ("t2", "GitHub", "noreply@github.example", "[linux-postinstall] PR #212 merged",
     "Tokyo: Akihabara, a Claude Code pill, network name fix was merged into main.", 1.5, {"\\Seen"}, ["Dev"], False),
    ("t3", "Kenji Sato", "kenji@example.jp", "Akihabara photos for the wallpaper set",
     "Here are the night shots from Chuo-dori. The neon ones should work with the Ginza palette too.", 3, set(), [], True),
    ("t4", "Mira Okafor", "mira@example.net", "Lunch Friday?",
     "There is a new ramen place next to the station. 12:00 works for me, does it work for you?", 5, {"\\Seen", "\\Flagged"}, [], False),
    ("t5", "Fedora Project", "announce@fedora.example", "Fedora 45 Beta is available",
     "The Fedora Project is pleased to announce the availability of Fedora Linux 45 Beta.", 20, {"\\Seen"}, ["Linux"], False),
    ("t6", "Calendar", "calendar@example.com", "Invitation: Sprint planning @ Mon 10:00",
     "You have been invited to Sprint planning. Join with Google Meet.", 26, {"\\Seen"}, ["Work"], False),
    ("t7", "Lena Berg", "lena@example.se", "Re: niri scrolling config",
     "The column-width presets fixed it. Sharing my config.kdl in case you want the gaps tweak.", 40, {"\\Seen"}, [], True),
    ("t8", "Bank", "no-reply@bank.example", "Your monthly statement is ready",
     "Your December statement is now available in the app.", 70, {"\\Seen"}, [], False),
    ("t9", "Spotify", "news@spotify.example", "Your 2026 Wrapped is here",
     "You listened to 41,203 minutes this year. Your top genre: city pop.", 96, {"\\Seen"}, [], False),
]


# Gmail's inbox tabs for the sample mail (the rest is Primary)
_CATEGORY = {"t2": "updates", "t8": "updates", "t9": "promotions", "t5": "forums"}


def _category(s):
    return _CATEGORY.get(s.thrid, "primary")


_ATTS = []


def _demo_attachments():
    """A night-street picture, a two-page PDF and a text file, made on the fly."""
    if not _ATTS:
        import io
        import math

        import cairo
        w, h = 1600, 1000
        img = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
        cr = cairo.Context(img)
        g = cairo.LinearGradient(0, 0, 0, h)
        g.add_color_stop_rgb(0, 0.05, 0.04, 0.12)
        g.add_color_stop_rgb(1, 0.18, 0.06, 0.20)
        cr.set_source(g)
        cr.paint()
        for k in range(40):  # neon signs
            x, y = (k * 397) % w, 120 + (k * 211) % 700
            cr.set_source_rgb(*((0.95, 0.35, 0.55), (0.3, 0.8, 0.95), (0.98, 0.75, 0.3))[k % 3])
            cr.rectangle(x, y, 30 + (k * 13) % 60, 90 + (k * 29) % 160)
            cr.fill()
        cr.set_source_rgba(1, 1, 1, 0.15)
        for k in range(12):
            cr.arc(w / 2, h + 200, 300 + k * 60, math.pi, 2 * math.pi)
            cr.stroke()
        buf = io.BytesIO()
        img.write_to_png(buf)
        _ATTS.append(Attachment("chuo-dori-night.png", "image/png", buf.getvalue()))
        pdf = io.BytesIO()
        surf = cairo.PDFSurface(pdf, 595, 842)
        cr = cairo.Context(surf)
        for page, lines in enumerate((["Wallpaper set: notes", "", "1  Chuo-dori at night", "2  Ginza crossing",
                                       "3  Akihabara rain"], ["Palette", "", "#1e1e2e  base", "#f38ba8  neon pink",
                                                              "#89dceb  sky"])):
            cr.select_font_face("sans-serif")
            for n, t in enumerate(lines):
                cr.set_font_size(26 if n == 0 else 15)
                cr.move_to(60, 100 + n * 34)
                cr.show_text(t)
            cr.show_page()
        surf.finish()
        _ATTS.append(Attachment("wallpaper-notes.pdf", "application/pdf", pdf.getvalue()))
        _ATTS.append(Attachment("palette.txt", "text/plain",
                                b"base     #1e1e2e\nneon     #f38ba8\nsky      #89dceb\nlantern  #f9e2af\n"))
    return list(_ATTS)


class DemoMail:
    labels = ["Dev", "Linux", "Work", "Receipts", "Travel/Japan"]

    def __init__(self, account=None):
        now = datetime.now().astimezone()
        self.sums = []
        for i, (t, n, e, s, body, h, fl, lb, att) in enumerate(_MAIL):
            self.sums.append(Summary(uid=100 - i, thrid=t, msgid=f"<{t}@demo>", subject=s,
                                     from_name=n, from_email=e, to=ME,
                                     date=now - timedelta(hours=h), flags=set(fl) | {"\\Inbox"},
                                     labels=lb, snippet=body, has_att=att))
        # a two-message conversation
        self.sums.append(Summary(uid=120, thrid="t1", msgid="<t1b@demo>", subject="Re: Design review: theme engine v2",
                                 from_name="You", from_email=ME, to="ada@example.org",
                                 date=now - timedelta(hours=0.3), flags=set(), labels=["Work"],
                                 snippet="Agreed, I'll pull it from rofi's accent role."))
        self.bodies = {s.thrid: s.snippet for s in self.sums}

    def connect(self):
        return {"labels": self.labels, "folders": {}}

    def list_view(self, view, limit=150, query=None, before=None, category=None):
        sums = self.sums
        if view == "inbox" and category and not query:
            sums = [s for s in sums if _category(s) == category]
        if view == "starred":
            sums = [s for s in sums if s.starred]
        elif view == "drafts":
            sums = list(getattr(self, "drafts", []))
        elif view in ("sent", "drafts", "spam", "trash", "important"):
            sums = [s for s in sums if s.from_email == ME] if view == "sent" else []
        elif view == "Hayabune/Snoozed":
            sums = [x for ms in getattr(self, "snoozed", {}).values() for x in ms]
        elif view not in ("inbox", "all"):
            sums = [s for s in sums if view in s.labels]
        if query:
            ql = query.lower()
            sums = [s for s in self.sums if ql in (s.subject + s.snippet + s.from_name).lower()]
        if before:
            sums = [x for x in sums if x.uid < before]
        # copies, like a real server's answer: the UI's flag changes and this
        # "server" (on the worker thread) must not share objects
        sums = [replace(x, flags=set(x.flags), labels=list(x.labels)) for x in sums]
        return {"threads": group_threads(sums), "summaries": sums, "total": len(sums), "folder": view,
                "oldest": min((x.uid for x in sums), default=None), "remaining": 0}

    def create_label(self, name):
        if name not in self.labels:
            self.labels.append(name)
            self.labels.sort(key=str.lower)
        return list(self.labels)

    def harvest_addresses(self):
        out = {}
        for x in self.sums:
            if x.from_email != ME:
                out.setdefault(x.from_email, [x.from_name, 0, x.date.isoformat()])[1] += 1
        out["mira.okafor@example.net"] = ["Mira Okafor", 6, ""]
        return [(n, a, w, l) for a, (n, w, l) in out.items()]

    def unread_counts(self):
        return {"inbox": sum(1 for s in self.sums if s.unread), "drafts": 0, "uidnext": 200}

    def new_since(self, uidnext, primary_only=False):
        return []

    def category_counts(self):
        out = {}
        for c in ("primary", "social", "promotions", "updates", "forums"):
            ms = [s for s in self.sums if _category(s) == c]
            out[c] = (len(ms), sum(1 for s in ms if s.unread))
        return out

    def get_thread(self, thrid, folder_hint=None, mark_seen=True):
        out = []
        for s in sorted((s for s in self.sums if s.thrid == thrid), key=lambda s: s.date):
            atts = _demo_attachments() if s.has_att else []
            html = ""
            if s.thrid == "t5":
                html = ("<div style='font-family:sans-serif'><h2 style='color:#294172'>Fedora 45 Beta</h2>"
                        "<p>The Fedora Project is pleased to announce the availability of "
                        "<b>Fedora Linux 45 Beta</b>.</p><p><a href='https://example.org'>Release notes</a></p></div>")
            invite = None
            if s.thrid == "t6":
                start = datetime.now().astimezone().replace(hour=10, minute=0, second=0, microsecond=0)
                start += timedelta(days=(7 - start.weekday()) % 7 or 7)
                invite = {"UID": "e1", "SUMMARY": "Sprint planning", "DTSTART": start,
                          "DTEND": start + timedelta(hours=1), "LOCATION": "Room Akasaka",
                          "ORGANIZER": "Ada Lindqvist", "ATTENDEES": ["ada@example.org", ME, "kenji@example.jp"],
                          "METHOD": "REQUEST"}
            unsub = None
            if s.thrid == "t9":
                unsub = {"http": "https://news.spotify.example/unsubscribe/demo",
                         "mailto": "mailto:leave@spotify.example?subject=unsubscribe", "one_click": True}
            out.append(Message(uid=s.uid, msgid=s.msgid, invite=invite, unsubscribe=unsub, subject=s.subject, from_name=s.from_name,
                               from_email=s.from_email, to=[("", s.to)], cc=[], reply_to="",
                               date=s.date, references="", html=html,
                               text=s.snippet + "\n\nCheers,\n" + s.from_name.split()[0] +
                               ("\n\n> On Mon, Ada wrote:\n> earlier message quoted here" if s.from_email == ME else ""),
                               attachments=atts, unread=s.unread, starred=s.starred))
            if mark_seen:
                s.flags.add("\\Seen")
        return out

    def _drop(self, thrid):
        self.sums = [s for s in self.sums if s.thrid != thrid]
        return True

    def archive(self, thrid, folder_hint=None):
        return self._drop(thrid)

    trash = spam = archive

    def move_to_inbox(self, thrid, folder_hint=None):
        return True

    def set_seen(self, thrid, seen, folder_hint=None):
        for s in self.sums:
            if s.thrid == thrid:
                (s.flags.add if seen else s.flags.discard)("\\Seen")
        return True

    def set_starred(self, thrid, starred, folder_hint=None):
        for s in self.sums:
            if s.thrid == thrid:
                (s.flags.add if starred else s.flags.discard)("\\Flagged")
        return True

    def set_label(self, thrid, label, on, folder_hint=None):
        return True

    def snooze(self, thrid, label, folder_hint=None):
        self.snoozed = getattr(self, "snoozed", {})
        self.snoozed[thrid] = [x for x in self.sums if x.thrid == thrid]
        self.sums = [x for x in self.sums if x.thrid != thrid]
        return True

    def unsnooze(self, thrid, label, mark_unread=True):
        back = getattr(self, "snoozed", {}).pop(thrid, None)
        if back is None:
            return False
        if mark_unread:
            max(back, key=lambda x: x.date).flags.discard("\\Seen")
        self.sums = sorted(self.sums + back, key=lambda x: x.date, reverse=True)
        return True

    def save_draft(self, msg_bytes):
        import email
        from email import policy
        m = email.message_from_bytes(msg_bytes, policy=policy.default)
        self.drafts = getattr(self, "drafts", [])
        self.raw = getattr(self, "raw", {})
        uid = 500 + len(self.raw)
        mid = (m["Message-ID"] or "").strip()
        self.drafts.insert(0, Summary(uid=uid, thrid=f"d{uid}", msgid=mid, subject=str(m["Subject"] or ""),
                                      from_name="You", from_email=ME, to=str(m["To"] or ""),
                                      date=datetime.now().astimezone(), flags={"\\Seen", "\\Draft"}, labels=[],
                                      snippet=m.get_body(("plain",)).get_content()[:80] if m.get_body(("plain",)) else ""))
        self.raw[mid] = msg_bytes
        return True

    def get_draft(self, msgid):
        return self.raw.get(msgid) if any(d.msgid == msgid for d in getattr(self, "drafts", [])) else None

    def delete_draft(self, msgid):
        n = len(getattr(self, "drafts", []))
        self.drafts = [d for d in getattr(self, "drafts", []) if d.msgid != msgid]
        return len(self.drafts) != n

    def send_draft(self, msgid):
        if self.get_draft(msgid) is None:
            return False
        self.sent_drafts = getattr(self, "sent_drafts", []) + [msgid]
        self.delete_draft(msgid)
        return True

    def send(self, msg):
        return True

    def close(self):
        pass


class DemoCal:
    last_errors = []

    def __init__(self, account=None):
        self.cals = [Calendar("primary", ME, "", True, True, True),
                     Calendar("work", "Work", "", False, True, True),
                     Calendar("jp", "Holidays in Japan", "", False, True, False)]
        today = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        ws = week_start(today)

        def ev(i, cal, day, h, m, dur, title, **kw):
            s = ws + timedelta(days=day, hours=h, minutes=m)
            return Event(id=f"e{i}", cal_id=cal, summary=title, start=s,
                         end=s + timedelta(minutes=dur), all_day=False, **kw)
        guests = [{"email": ME, "self": True, "responseStatus": "needsAction"},
                  {"email": "ada@example.org", "responseStatus": "accepted"},
                  {"email": "kenji@example.jp", "responseStatus": "tentative"}]
        self.evs = [
            ev(1, "work", 0, 10, 0, 60, "Sprint planning", meet="https://meet.google.com/abc-defg-hij",
               attendees=guests, my_status="needsAction", location="Room Akasaka"),
            ev(2, "work", 0, 14, 30, 30, "1:1 with Ada", my_status="accepted"),
            ev(3, "work", 1, 9, 15, 15, "Standup", meet="https://meet.google.com/xyz"),
            ev(4, "primary", 1, 18, 0, 90, "Climbing"),
            ev(5, "work", 2, 9, 15, 15, "Standup"),
            ev(6, "work", 2, 13, 0, 60, "Theme engine demo", my_status="tentative"),
            ev(7, "work", 3, 9, 15, 15, "Standup"),
            ev(8, "primary", 4, 12, 0, 60, "Ramen with Mira", location="Station ramen bar"),
            ev(9, "work", 4, 15, 0, 45, "Retro", my_status="declined"),
            ev(10, "primary", 5, 10, 0, 120, "Akihabara walk"),
        ]
        self.evs.append(Event(id="e11", cal_id="jp", summary="Emperor's Birthday", start=ws + timedelta(days=6),
                              end=ws + timedelta(days=7), all_day=True))
        self.evs.append(Event(id="e12", cal_id="primary", summary="Kenji in town", start=ws + timedelta(days=2),
                              end=ws + timedelta(days=4), all_day=True))

    def calendars(self):
        return self.cals

    def events(self, cal_ids, start, end):
        return sorted((e for e in self.evs if e.cal_id in cal_ids and e.end > start and e.start < end),
                      key=lambda e: (e.start, not e.all_day))

    def quick_add(self, text, cal_id="primary"):
        s = datetime.now().astimezone().replace(minute=0, second=0, microsecond=0) + timedelta(hours=2)
        e = Event(id=f"q{len(self.evs)}", cal_id="primary", summary=text, start=s,
                  end=s + timedelta(hours=1), all_day=False)
        self.evs.append(e)
        return e

    def rsvp(self, ev, status):
        ev.my_status = status
        return True

    def find_ical(self, uid):
        return next((e for e in self.evs if e.id == uid), None)

    def create(self, cal_id, summary, start, end, all_day=False, location="", description="",
               guests=(), meet=False):
        e = Event(id=f"n{len(self.evs)}", cal_id=cal_id, summary=summary, start=start, end=end,
                  all_day=all_day, location=location, description=description,
                  meet="https://meet.google.com/new-demo" if meet else "",
                  attendees=[{"email": g, "responseStatus": "needsAction"} for g in guests])
        self.evs.append(e)
        return e

    def freebusy(self, emails, start, end):
        busy = {e: [] for e in emails}
        for e in self.evs:
            if not e.all_day and e.end > start and e.start < end:
                for k in busy:
                    busy[k].append((e.start, e.end))
        return busy, []

    def delete(self, ev):
        self.evs = [e for e in self.evs if e.id != ev.id]
        return True

    def update(self, ev, summary=None, start=None, end=None, all_day=None, location=None,
               description=None, guests=None, add_meet=False):
        e = next((x for x in self.evs if x.id == ev.id), ev)
        for k, v in (("summary", summary), ("start", start), ("end", end), ("all_day", all_day),
                     ("location", location), ("description", description)):
            if v is not None:
                setattr(e, k, v)
        if guests is not None:
            keep = [a for a in e.attendees if a.get("self")]
            e.attendees = keep + [{"email": g, "responseStatus": "needsAction"} for g in guests]
        if add_meet:
            e.meet = "https://meet.google.com/new-demo"
        return e
