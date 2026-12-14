"""Gmail over IMAP/SMTP with XOAUTH2.

Uses Gmail's IMAP extensions so the app behaves like Gmail, not like a
generic IMAP client: X-GM-THRID (conversations), X-GM-LABELS (labels),
X-GM-RAW (Gmail search syntax), and special-use folders (localized names
such as "[Gmail]/Skickat" are found by role, never by name).
"""
import base64
import email
import imaplib
import re
import smtplib
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email import policy
from email.header import decode_header, make_header
from email.utils import getaddresses, parseaddr, parsedate_to_datetime

from .textutil import html_to_text, squash

imaplib._MAXLINE = 50_000_000

IMAP_HOST = "imap.gmail.com"
SMTP_HOST = "smtp.gmail.com"
LIST_LIMIT = 150
# Gmail's inbox tabs; IMAP shows them all in INBOX, X-GM-RAW "category:x" picks one
CATEGORIES = ("primary", "social", "promotions", "updates", "forums")
# "category:primary" misses mail Gmail never sorted; Primary is what no other tab has
PRIMARY_RAW = "-category:social -category:promotions -category:updates -category:forums"


def category_raw(c):
    return PRIMARY_RAW if c == "primary" else f"category:{c}"
PAGE = 100

HEADER_FIELDS = "FROM TO CC SUBJECT DATE MESSAGE-ID REFERENCES IN-REPLY-TO CONTENT-TYPE CONTENT-TRANSFER-ENCODING"


# ── modified UTF-7 (RFC 3501 mailbox names) ───────────────────────────────
def utf7_decode(s):
    out, i = [], 0
    while i < len(s):
        if s[i] == "&":
            j = s.index("-", i)
            if j == i + 1:
                out.append("&")
            else:
                b = s[i + 1:j].replace(",", "/")
                b += "=" * (-len(b) % 4)
                out.append(base64.b64decode(b).decode("utf-16-be"))
            i = j + 1
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def utf7_encode(s):
    out, buf = [], []

    def flush():
        if buf:
            b = base64.b64encode("".join(buf).encode("utf-16-be")).decode().rstrip("=")
            out.append("&" + b.replace("/", ",") + "-")
            buf.clear()
    for ch in s:
        if 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            buf.append(ch)
    flush()
    return "".join(out)


def q(name):
    return '"' + utf7_encode(name).replace("\\", "\\\\").replace('"', '\\"') + '"'


def dh(v):
    if not v:
        return ""
    try:
        return str(make_header(decode_header(v)))
    except Exception:
        return str(v)


# ── models ─────────────────────────────────────────────────────────────────
@dataclass
class Summary:
    uid: int
    thrid: str
    msgid: str
    subject: str
    from_name: str
    from_email: str
    to: str
    date: datetime
    flags: set
    labels: list
    snippet: str = ""
    has_att: bool = False

    @property
    def unread(self):
        return "\\Seen" not in self.flags

    @property
    def starred(self):
        return "\\Flagged" in self.flags

    def to_json(self):
        d = dict(self.__dict__)
        d["date"] = self.date.isoformat()
        d["flags"] = sorted(self.flags)
        return d

    @classmethod
    def from_json(cls, d):
        d = dict(d)
        d["date"] = datetime.fromisoformat(d["date"])
        d["flags"] = set(d["flags"])
        return cls(**d)


@dataclass
class Thread:
    thrid: str
    messages: list  # Summary, oldest first

    @property
    def latest(self):
        return self.messages[-1]

    @property
    def subject(self):
        return self.messages[0].subject or "(no subject)"

    @property
    def unread(self):
        return any(m.unread for m in self.messages)

    @property
    def starred(self):
        return any(m.starred for m in self.messages)

    @property
    def has_att(self):
        return any(m.has_att for m in self.messages)

    @property
    def labels(self):
        seen = []
        for m in self.messages:
            for l in m.labels:
                if l not in seen:
                    seen.append(l)
        return seen

    def participants(self, me):
        names = []
        for m in self.messages:
            n = "me" if m.from_email.lower() == (me or "").lower() else (m.from_name.split(" ")[0] if m.from_name else m.from_email.split("@")[0])
            if n not in names:
                names.append(n)
        return names


@dataclass
class Attachment:
    filename: str
    ctype: str
    data: bytes

    @property
    def size(self):
        return len(self.data)


@dataclass
class Message:
    uid: int
    msgid: str
    subject: str
    from_name: str
    from_email: str
    to: list
    cc: list
    reply_to: str
    date: datetime
    references: str
    html: str
    text: str
    attachments: list = field(default_factory=list)
    inline: dict = field(default_factory=dict)  # cid -> (ctype, bytes)
    unread: bool = False
    starred: bool = False
    invite: dict = None  # parsed text/calendar REQUEST, if the mail is an invitation
    unsubscribe: dict = None  # {"http", "mailto", "one_click"} from List-Unsubscribe

    @property
    def body_text(self):
        return self.text or html_to_text(self.html)


# ── parsing ────────────────────────────────────────────────────────────────
def _paren_tokens(s, start):
    """Tokens inside the parenthesised list that begins at s[start] == '('."""
    toks, i, depth = [], start + 1, 1
    while i < len(s) and depth:
        c = s[i]
        if c == "(":
            depth += 1
            i += 1
        elif c == ")":
            depth -= 1
            i += 1
        elif c == '"':
            j, buf = i + 1, []
            while j < len(s) and s[j] != '"':
                if s[j] == "\\" and j + 1 < len(s):
                    j += 1
                buf.append(s[j])
                j += 1
            toks.append("".join(buf))
            i = j + 1
        elif c.isspace():
            i += 1
        else:
            j = i
            while j < len(s) and not s[j].isspace() and s[j] not in "()":
                j += 1
            toks.append(s[i:j])
            i = j
    return toks


def _parse_fetch(data):
    """imaplib FETCH response -> list of {meta: str, literals: {section: bytes}}."""
    out, cur = [], None
    for item in data:
        if isinstance(item, tuple):
            meta = item[0].decode("utf-8", "replace")
            if re.match(r"^\d+ \(", meta):
                cur = {"meta": "", "lit": {}}
                out.append(cur)
            if cur is None:
                continue
            cur["meta"] += meta
            m = re.search(r"(BODY\[[^\]]*\](?:<\d+>)?) \{\d+\}$", meta)
            key = m.group(1) if m else "?"
            cur["lit"][key] = item[1]
        elif isinstance(item, bytes) and cur is not None:
            cur["meta"] += item.decode("utf-8", "replace")
    return out


def _meta_fields(meta):
    uid = int(re.search(r"\bUID (\d+)", meta).group(1))
    thr = re.search(r"X-GM-THRID (\d+)", meta)
    fl = re.search(r"FLAGS \(([^)]*)\)", meta)
    labels = []
    lm = re.search(r"X-GM-LABELS \(", meta)
    if lm:
        labels = [utf7_decode(t) for t in _paren_tokens(meta, lm.end() - 1)]
    return uid, (thr.group(1) if thr else str(uid)), set(fl.group(1).split()) if fl else set(), labels


def _addr(v):
    name, addr = parseaddr(dh(v))
    return name.strip().strip('"'), addr


def _date(msg, fallback=None):
    try:
        d = parsedate_to_datetime(msg["Date"])
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone()
    except Exception:
        return fallback or datetime.now().astimezone()


def _snippet(header_bytes, text_bytes):
    """Best effort preview from the header + the first 3 KB of the body."""
    try:
        raw = header_bytes.rstrip(b"\r\n") + b"\r\n\r\n" + (text_bytes or b"")
        msg = email.message_from_bytes(raw, policy=policy.compat32)
        part = None
        for p in msg.walk():
            if p.get_content_maintype() == "multipart":
                continue
            if p.get_content_type() == "text/plain":
                part = p
                break
            if p.get_content_type() == "text/html" and part is None:
                part = p
        if part is None:
            return ""
        payload = part.get_payload()
        if isinstance(payload, list):
            return ""
        cte = (part.get("Content-Transfer-Encoding") or "").lower()
        if cte == "base64":
            b = re.sub(r"[^A-Za-z0-9+/]", "", payload)
            b = b[: len(b) - len(b) % 4]
            data = base64.b64decode(b)
        elif cte == "quoted-printable":
            import quopri
            data = quopri.decodestring(payload.encode("latin-1", "replace"))
        else:
            data = payload.encode("latin-1", "replace") if isinstance(payload, str) else payload
        cs = part.get_content_charset() or "utf-8"
        try:
            s = data.decode(cs, "replace")
        except LookupError:
            s = data.decode("utf-8", "replace")
        if part.get_content_type() == "text/html":
            s = html_to_text(s)
        lines = [l for l in s.splitlines() if l.strip() and not l.lstrip().startswith(">")]
        return squash(" ".join(lines))[:220]
    except Exception:
        return ""


def _unsubscribe(msg):
    """How a mailing list says to leave it (RFC 2369 List-Unsubscribe, RFC 8058
    one-click POST), or None."""
    raw = str(msg.get("List-Unsubscribe", "") or "")
    links = [re.sub(r"\s+", "", l) for l in re.findall(r"<([^>]+)>", raw)]
    https = next((l for l in links if l.lower().startswith("https://")), None)
    http = https or next((l for l in links if l.lower().startswith("http://")), None)
    mailto = next((l for l in links if l.lower().startswith("mailto:")), None)
    if not (http or mailto):
        return None
    post = str(msg.get("List-Unsubscribe-Post", "") or "").lower().replace(" ", "")
    return {"http": http, "mailto": mailto,
            "one_click": bool(https) and "list-unsubscribe=one-click" in post}


def unsubscribe_one_click(url):
    """RFC 8058: one POST to the list's https link, no cookies, no browser."""
    import urllib.request
    req = urllib.request.Request(url, data=b"List-Unsubscribe=One-Click", method="POST", headers={
        "Content-Type": "application/x-www-form-urlencoded", "User-Agent": "Hayabune mail client"})
    with urllib.request.urlopen(req, timeout=20) as r:
        if not 200 <= r.status < 300:
            raise RuntimeError(f"the list answered {r.status}")
    return True


def parse_full(uid, raw, flags=()):
    msg = email.message_from_bytes(raw, policy=policy.default)
    html, text, atts, inline = "", "", [], {}
    invite = None
    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        if ctype == "text/calendar" and invite is None:
            try:
                from .ics import parse_invite
                raw_ics = part.get_payload(decode=True) or b""
                cal = parse_invite(raw_ics.decode(part.get_content_charset() or "utf-8", "replace"))
                if cal and cal["METHOD"] in ("REQUEST", "PUBLISH"):
                    invite = cal
            except Exception:
                pass
            if not part.get_filename():
                continue
        disp = part.get_content_disposition()
        fname = part.get_filename()
        cid = (part.get("Content-ID") or "").strip("<> ")
        try:
            if ctype == "text/html" and disp != "attachment" and not fname and not html:
                html = part.get_content()
                continue
            if ctype == "text/plain" and disp != "attachment" and not fname and not text:
                text = part.get_content()
                continue
            data = part.get_payload(decode=True) or b""
        except Exception:
            data = part.get_payload(decode=True) or b""
        if cid and part.get_content_maintype() == "image":
            inline[cid] = (ctype, data)
            if disp == "inline" or not fname:
                continue
        if fname or disp == "attachment":
            atts.append(Attachment(dh(fname) or "attachment", ctype, data))
    fn, fe = _addr(msg["From"])
    return Message(
        uid=uid, msgid=(msg["Message-ID"] or "").strip(), subject=dh(msg["Subject"]),
        from_name=fn, from_email=fe,
        to=[a for a in getaddresses([dh(v) for v in msg.get_all("To", [])]) if a[1]],
        cc=[a for a in getaddresses([dh(v) for v in msg.get_all("Cc", [])]) if a[1]],
        reply_to=_addr(msg["Reply-To"])[1] if msg["Reply-To"] else "",
        date=_date(msg), references=(msg["References"] or "").strip(),
        html=html or "", text=text or "", attachments=atts, inline=inline,
        unread="\\Seen" not in flags, starred="\\Flagged" in flags, invite=invite,
        unsubscribe=_unsubscribe(msg),
    )


def group_threads(summaries):
    by = {}
    for s in summaries:
        by.setdefault(s.thrid, []).append(s)
    threads = [Thread(t, sorted(ms, key=lambda m: m.date)) for t, ms in by.items()]
    threads.sort(key=lambda t: t.latest.date, reverse=True)
    return threads


# ── backend ────────────────────────────────────────────────────────────────
VIEWS = [
    # key, title, glyph, special-use role (None = INBOX)
    ("inbox", "Inbox", "", None),
    ("starred", "Starred", "", "\\Flagged"),
    ("important", "Important", "", "\\Important"),
    ("sent", "Sent", "", "\\Sent"),
    ("drafts", "Drafts", "", "\\Drafts"),
    ("all", "All mail", "", "\\All"),
    ("spam", "Spam", "", "\\Junk"),
    ("trash", "Trash", "", "\\Trash"),
]


class Gmail:
    """One IMAP connection. Not thread-safe by itself: drive it from one worker."""

    def __init__(self, account):
        self.account = account
        self.M = None
        self.selected = None
        self.folders = {}   # role -> name
        self.labels = []    # user label names
        self.caps = set()
        self._lock = threading.RLock()

    # connection
    def _connect(self):
        M = imaplib.IMAP4_SSL(IMAP_HOST, timeout=60)
        s = self.account.xoauth2()
        M.authenticate("XOAUTH2", lambda _x: s.encode())
        self.M = M
        self.selected = None
        typ, data = M.capability()
        self.caps = set(data[0].decode().upper().split()) if data and data[0] else set()
        self._load_folders()

    def _load_folders(self):
        typ, data = self.M.list()
        self.folders, self.labels = {"INBOX": "INBOX"}, []
        for line in data or []:
            if not line:
                continue
            line = line.decode("utf-8", "replace") if isinstance(line, bytes) else str(line)
            m = re.match(r'\((?P<flags>[^)]*)\) (?:"[^"]*"|NIL) (?P<name>.+)$', line)
            if not m:
                continue
            raw = m.group("name").strip()
            if raw.startswith('"'):
                raw = raw[1:-1].replace('\\"', '"').replace("\\\\", "\\")
            name = utf7_decode(raw)
            flags = m.group("flags").split()
            role = next((f for f in flags if f in ("\\All", "\\Sent", "\\Drafts", "\\Trash",
                                                   "\\Junk", "\\Flagged", "\\Important")), None)
            if role:
                self.folders[role] = name
            elif "\\Noselect" not in flags and name.upper() != "INBOX" and not name.startswith("[Gmail]"):
                self.labels.append(name)
        self.labels.sort(key=str.lower)

    def _call(self, fn):
        with self._lock:
            for attempt in (0, 1):
                try:
                    if self.M is None:
                        self._connect()
                    return fn(self.M)
                except (imaplib.IMAP4.abort, OSError, ConnectionError) as e:
                    self.M = None
                    if attempt:
                        raise e

    def _select(self, M, name, readonly=False):
        key = (name, readonly)
        if self.selected == key:
            return
        typ, data = M.select(q(name), readonly=readonly)
        if typ != "OK":
            raise imaplib.IMAP4.error(f"cannot open {name}: {data}")
        self.selected = key

    def folder_for(self, view):
        role = dict((k, r) for k, _t, _g, r in VIEWS).get(view)
        if role is None:
            return "INBOX" if view == "inbox" else view  # label name
        return self.folders.get(role)

    # reads
    def connect(self):
        return self._call(lambda M: {"labels": list(self.labels), "folders": dict(self.folders)})

    def _fetch_summaries(self, M, uids):
        if not uids:
            return []
        out = []
        for i in range(0, len(uids), 60):
            chunk = ",".join(str(u) for u in uids[i:i + 60])
            typ, data = M.uid(
                "FETCH", chunk,
                f"(UID FLAGS X-GM-THRID X-GM-LABELS BODYSTRUCTURE BODY.PEEK[HEADER.FIELDS ({HEADER_FIELDS})] BODY.PEEK[TEXT]<0.3072>)")
            for rec in _parse_fetch(data):
                try:
                    uid, thr, flags, labels = _meta_fields(rec["meta"])
                except AttributeError:
                    continue
                hb = next((v for k, v in rec["lit"].items() if "HEADER" in k), b"")
                tb = next((v for k, v in rec["lit"].items() if "TEXT" in k), b"")
                h = email.message_from_bytes(hb, policy=policy.compat32)
                fn, fe = _addr(h["From"])
                bs = rec["meta"].upper()
                has_att = '"ATTACHMENT"' in bs or '("NAME"' in bs and '"APPLICATION"' in bs
                out.append(Summary(
                    uid=uid, thrid=thr, msgid=(h["Message-ID"] or "").strip(),
                    subject=squash(dh(h["Subject"])), from_name=fn, from_email=fe,
                    to=dh(h["To"]), date=_date(h), flags=flags,
                    labels=[l for l in labels if not l.startswith("\\")],
                    snippet=_snippet(hb, tb), has_att=has_att))
        return out

    def _raw_search(self, M, raw, *criteria):
        """UID SEARCH with Gmail search syntax in the selected mailbox."""
        M.literal = raw.encode("utf-8")
        typ, data = M.uid("SEARCH", "CHARSET", "UTF-8", *criteria, "X-GM-RAW")
        return [int(x) for x in (data[0] or b"").split()] if typ == "OK" else []

    def _unselect(self, M):
        if self.selected and "UNSELECT" in self.caps:  # (never CLOSE: it can expunge)
            try:
                M.unselect()
            except imaplib.IMAP4.error:
                pass
            self.selected = None

    def list_view(self, view, limit=LIST_LIMIT, query=None, before=None, category=None):
        """Threads for a mailbox view or a Gmail search ("from:x has:attachment").
        With before=<uid>, the next page of older messages; with category, one
        inbox tab (primary, promotions, ...)."""
        def run(M):
            if view == "inbox" and category and not query:
                self._select(M, "INBOX", readonly=True)
                data = [" ".join(map(str, self._raw_search(M, category_raw(category)))).encode()]
            elif query:
                self._select(M, self.folders.get("\\All", "INBOX"), readonly=True)
                M.literal = query.encode("utf-8")
                typ, data = M.uid("SEARCH", "CHARSET", "UTF-8", "X-GM-RAW")
            else:
                name = self.folder_for(view)
                if not name:
                    return {"threads": [], "total": 0, "folder": None}
                self._select(M, name, readonly=True)
                typ, data = M.uid("SEARCH", "ALL")
            uids = [int(x) for x in (data[0] or b"").split()]
            total = len(uids)
            if before:
                uids = [u for u in uids if u < before]
            page, rest = uids[-limit:], uids[:-limit] if len(uids) > limit else []
            sums = self._fetch_summaries(M, page)
            return {"threads": group_threads(sums), "summaries": sums, "total": total,
                    "folder": self.selected[0], "oldest": min(page) if page else None,
                    "remaining": len(rest)}
        return self._call(run)

    def unread_counts(self):
        def run(M):
            res = {}
            # STATUS on the mailbox this session has open can return stale
            # numbers (RFC 3501 6.3.10): leave it first, so the counts are Gmail's
            self._unselect(M)
            for view in ("inbox", "spam", "drafts"):
                name = self.folder_for(view)
                if not name:
                    continue
                key = "MESSAGES" if view == "drafts" else "UNSEEN"
                typ, data = M.status(q(name), f"({key} UIDNEXT)")
                if typ == "OK" and data and data[0]:
                    s = data[0].decode("utf-8", "replace")
                    m = re.search(key + r" (\d+)", s)
                    n = re.search(r"UIDNEXT (\d+)", s)
                    res[view] = int(m.group(1)) if m else 0
                    if view == "inbox" and n:
                        res["uidnext"] = int(n.group(1))
            return res
        return self._call(run)

    def category_counts(self):
        """{category: (conversations' messages, unread)} for the inbox tabs."""
        def run(M):
            self._select(M, "INBOX", readonly=True)
            out = {}
            for c in CATEGORIES:
                total = len(self._raw_search(M, category_raw(c)))
                unread = len(self._raw_search(M, category_raw(c), "UNSEEN")) if total else 0
                out[c] = (total, unread)
            self._unselect(M)
            return out
        return self._call(run)

    def new_since(self, uidnext, primary_only=False):
        """Summaries of INBOX messages with uid >= uidnext (for notifications);
        primary_only leaves out promotions, social, updates and forums."""
        def run(M):
            self._select(M, "INBOX", readonly=True)
            if primary_only:
                uids = self._raw_search(M, PRIMARY_RAW, f"UID {uidnext}:*")
            else:
                typ, data = M.uid("SEARCH", f"UID {uidnext}:*")
                uids = [int(x) for x in (data[0] or b"").split()]
            uids = [u for u in uids if u >= uidnext]
            return self._fetch_summaries(M, uids[-10:])
        return self._call(run)

    def _thread_uids(self, M, thrid, folder):
        self._select(M, folder, readonly=False)
        typ, data = M.uid("SEARCH", "X-GM-THRID", thrid)
        return [int(x) for x in (data[0] or b"").split()]

    def get_thread(self, thrid, folder_hint=None, mark_seen=True):
        """All messages of a conversation, oldest first; marks it read unless
        mark_seen is False (the "only when I say so" setting)."""
        def run(M):
            folder = self.folders.get("\\All", "INBOX")
            uids = self._thread_uids(M, thrid, folder)
            if not uids and folder_hint:  # trash/spam live outside All Mail
                folder = folder_hint
                uids = self._thread_uids(M, thrid, folder)
            msgs = []
            if uids:
                typ, data = M.uid("FETCH", ",".join(map(str, uids)), "(UID FLAGS BODY.PEEK[])")
                for rec in _parse_fetch(data):
                    uid, _t, flags, _l = _meta_fields(rec["meta"])
                    raw = next(iter(rec["lit"].values()), b"")
                    msgs.append(parse_full(uid, raw, flags))
                unseen = [m.uid for m in msgs if m.unread]
                if unseen and mark_seen:
                    M.uid("STORE", ",".join(map(str, unseen)), "+FLAGS.SILENT", "(\\Seen)")
            msgs.sort(key=lambda m: m.date)
            return msgs
        return self._call(run)

    # writes (thread-wide, through All Mail so labels apply to the conversation)
    def _thread_op(self, thrid, folder_hint, op):
        def run(M):
            folder = self.folders.get("\\All", "INBOX")
            uids = self._thread_uids(M, thrid, folder)
            if not uids and folder_hint:
                folder = folder_hint
                uids = self._thread_uids(M, thrid, folder)
            if uids:
                op(M, ",".join(map(str, uids)), uids)
            return True
        return self._call(run)

    def _move(self, M, uidset, dest):
        if "MOVE" in self.caps:
            M.uid("MOVE", uidset, q(dest))
        else:
            M.uid("COPY", uidset, q(dest))
            M.uid("STORE", uidset, "+FLAGS.SILENT", "(\\Deleted)")
            M.expunge()

    def archive(self, thrid, folder_hint=None):
        return self._thread_op(thrid, folder_hint,
                               lambda M, s, _u: M.uid("STORE", s, "-X-GM-LABELS", "(\\Inbox)"))

    def move_to_inbox(self, thrid, folder_hint=None):
        def op(M, s, _u):
            if self.selected and self.selected[0] in (self.folders.get("\\Trash"), self.folders.get("\\Junk")):
                self._move(M, s, "INBOX")
            else:
                M.uid("STORE", s, "+X-GM-LABELS", "(\\Inbox)")
        return self._thread_op(thrid, folder_hint, op)

    def trash(self, thrid, folder_hint=None):
        return self._thread_op(thrid, folder_hint,
                               lambda M, s, _u: self._move(M, s, self.folders["\\Trash"]))

    def spam(self, thrid, folder_hint=None):
        return self._thread_op(thrid, folder_hint,
                               lambda M, s, _u: self._move(M, s, self.folders["\\Junk"]))

    def set_seen(self, thrid, seen, folder_hint=None):
        return self._thread_op(thrid, folder_hint,
                               lambda M, s, _u: M.uid("STORE", s, ("+" if seen else "-") + "FLAGS.SILENT", "(\\Seen)"))

    def set_starred(self, thrid, starred, folder_hint=None):
        def op(M, s, uids):
            if starred:
                M.uid("STORE", str(max(uids)), "+FLAGS.SILENT", "(\\Flagged)")
            else:
                M.uid("STORE", s, "-FLAGS.SILENT", "(\\Flagged)")
        return self._thread_op(thrid, folder_hint, op)

    def set_label(self, thrid, label, on, folder_hint=None):
        return self._thread_op(thrid, folder_hint,
                               lambda M, s, _u: M.uid("STORE", s, ("+" if on else "-") + "X-GM-LABELS", "(" + q(label) + ")"))

    def snooze(self, thrid, label, folder_hint=None):
        """Put a conversation away: give it the snooze label, take it out of the inbox."""
        def run(M):
            if label not in self.labels:
                typ, data = M.create(q(label))
                if typ != "OK" and b"ALREADYEXISTS" not in b" ".join(d for d in data if isinstance(d, bytes)).upper():
                    raise imaplib.IMAP4.error(f"could not create label {label}: {data}")
                self._load_folders()
            folder = self.folders.get("\\All", "INBOX")
            uids = self._thread_uids(M, thrid, folder)
            if not uids and folder_hint:
                folder = folder_hint
                uids = self._thread_uids(M, thrid, folder)
            if uids:
                s = ",".join(map(str, uids))
                M.uid("STORE", s, "+X-GM-LABELS", "(" + q(label) + ")")
                M.uid("STORE", s, "-X-GM-LABELS", "(\\Inbox)")
            return bool(uids)
        return self._call(run)

    def unsnooze(self, thrid, label, mark_unread=True):
        """Back to the inbox, if it's still snoozed (the label wasn't taken off
        elsewhere, the conversation not deleted). True when it came back."""
        def run(M):
            folder = self.folders.get("\\All", "INBOX")
            self._select(M, folder, readonly=False)
            typ, data = M.uid("SEARCH", "X-GM-THRID", thrid, "X-GM-LABELS", q(label))
            if not (data[0] or b"").split():
                return False
            uids = self._thread_uids(M, thrid, folder)
            s = ",".join(map(str, uids))
            M.uid("STORE", s, "+X-GM-LABELS", "(\\Inbox)")
            M.uid("STORE", s, "-X-GM-LABELS", "(" + q(label) + ")")
            if mark_unread:
                M.uid("STORE", str(max(uids)), "-FLAGS.SILENT", "(\\Seen)")
            return True
        return self._call(run)

    def _draft_uids(self, M, msgid, readonly=True):
        name = self.folders.get("\\Drafts")
        if not name:
            return []
        self._select(M, name, readonly=readonly)
        quoted = '"' + msgid.replace("\\", "\\\\").replace('"', '\\"') + '"'  # not a mailbox name: no UTF-7
        typ, data = M.uid("SEARCH", "HEADER", "Message-ID", quoted)
        return [int(x) for x in (data[0] or b"").split()]

    def get_draft(self, msgid):
        """The raw draft with this Message-ID, or None when it's gone (deleted,
        sent, or edited elsewhere: an edit gives it a new Message-ID)."""
        def run(M):
            uids = self._draft_uids(M, msgid)
            if not uids:
                return None
            typ, data = M.uid("FETCH", str(uids[-1]), "(BODY.PEEK[])")
            return next((x[1] for x in data if isinstance(x, tuple)), None)
        return self._call(run)

    def delete_draft(self, msgid):
        def run(M):
            uids = self._draft_uids(M, msgid, readonly=False)
            if uids:
                M.uid("STORE", ",".join(map(str, uids)), "+FLAGS.SILENT", "(\\Deleted)")
                M.expunge()
            return bool(uids)
        return self._call(run)

    def send_draft(self, msgid):
        """Send later: send the draft as it is in Gmail now, then remove it.
        False when the draft is gone, so nothing is sent."""
        from email.utils import make_msgid
        raw = self.get_draft(msgid)
        if raw is None:
            return False
        msg = email.message_from_bytes(raw, policy=policy.default)
        # a Message-ID of its own: Gmail mustn't merge the sent copy with the draft
        del msg["Message-ID"]
        msg["Message-ID"] = make_msgid(domain=self.account.email.split("@")[-1])
        self.send(msg)
        try:
            self.delete_draft(msgid)
        except Exception:
            pass  # sent; a leftover draft does no harm
        return True

    def save_draft(self, msg_bytes):
        def run(M):
            name = self.folders.get("\\Drafts")
            if name:
                M.append(q(name), "(\\Draft \\Seen)", imaplib.Time2Internaldate(datetime.now().astimezone()), msg_bytes)
            return True
        return self._call(run)

    def create_label(self, name):
        def run(M):
            typ, data = M.create(q(name))
            if typ != "OK" and b"ALREADYEXISTS" not in b" ".join(d for d in data if isinstance(d, bytes)).upper():
                raise imaplib.IMAP4.error(f"could not create label {name}: {data}")
            self._load_folders()
            return list(self.labels)
        return self._call(run)

    def harvest_addresses(self, sent=1500, received=1500):
        """(name, email, weight, last_seen) from recent mail, for autocomplete.
        People you write to weigh most; senders of mail you got count too."""
        def run(M):
            book = {}

            def add(name, addr, w, when):
                addr = (addr or "").strip().lower()
                if "@" not in addr or addr == self.account.email.lower():
                    return
                if re.search(r"(no-?reply|do-?not-?reply|notifications?|mailer-daemon|bounce)", addr):
                    return
                e = book.setdefault(addr, {"name": "", "weight": 0, "last": ""})
                e["weight"] += w
                if name and not e["name"]:
                    e["name"] = name
                if when > e["last"]:
                    e["last"] = when
            for role, fields, n, w in (("\\Sent", "TO CC", sent, 3), ("INBOX", "FROM", received, 1)):
                name = self.folders.get(role) if role != "INBOX" else "INBOX"
                if not name:
                    continue
                self._select(M, name, readonly=True)
                typ, data = M.uid("SEARCH", "ALL")
                uids = [int(x) for x in (data[0] or b"").split()][-n:]
                for i in range(0, len(uids), 500):
                    chunk = ",".join(map(str, uids[i:i + 500]))
                    typ, data = M.uid("FETCH", chunk, f"(BODY.PEEK[HEADER.FIELDS ({fields} DATE)])")
                    for rec in _parse_fetch(data):
                        hb = next(iter(rec["lit"].values()), b"")
                        h = email.message_from_bytes(hb, policy=policy.compat32)
                        when = _date(h).isoformat()
                        for f in fields.split():
                            for nm, ad in getaddresses([dh(v) for v in h.get_all(f, [])]):
                                add(nm.strip().strip('"'), ad, w, when)
            return [(v["name"], k, v["weight"], v["last"]) for k, v in book.items()]
        return self._call(run)

    def close(self):
        try:
            if self.M:
                self.M.logout()
        except Exception:
            pass
        self.M = None

    # sending
    def send(self, msg):
        s = smtplib.SMTP_SSL(SMTP_HOST, 465, timeout=60)
        try:
            s.ehlo()
            auth = base64.b64encode(self.account.xoauth2().encode()).decode()
            code, resp = s.docmd("AUTH", "XOAUTH2 " + auth)
            if code != 235:
                raise smtplib.SMTPAuthenticationError(code, resp)
            s.send_message(msg)  # Gmail files it under Sent by itself
        finally:
            try:
                s.quit()
            except Exception:
                pass
        return True


class IdleWatcher(threading.Thread):
    """Keeps an IMAP IDLE session on INBOX so Gmail pushes changes instantly.
    Calls on_change() (from this thread) whenever the mailbox changes."""

    RENEW = 9 * 60  # re-issue IDLE well before servers drop it

    def __init__(self, account, on_change):
        super().__init__(daemon=True, name="imap-idle")
        self.account, self.on_change = account, on_change
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def run(self):
        import time
        backoff = 5
        while not self._stop.is_set():
            g = Gmail(self.account)
            try:
                g._connect()
                g.M.select("INBOX", readonly=True)
                backoff = 5
                while not self._stop.is_set():
                    with g.M.idle(duration=self.RENEW) as idler:
                        for typ, _data in idler:
                            if typ in ("EXISTS", "EXPUNGE", "FETCH", "RECENT"):
                                self.on_change()
                            if self._stop.is_set():
                                break
            except Exception as e:  # network drop, token refresh, sleep/resume
                print("idle:", e.__class__.__name__, e)
            finally:
                g.close()
            self._stop.wait(backoff)
            backoff = min(backoff * 2, 300)
