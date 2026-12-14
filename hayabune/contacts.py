"""Address book for recipient autocomplete.

Two sources, merged and cached for a day (~/.cache/hayabune, owner-only):
  * people in your recent mail: who you write to weighs most, then who writes to you
  * Google Contacts over CardDAV (the People API is closed to GNOME's sign-in)
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

from gi.repository import GLib

CACHE_DIR = os.path.join(GLib.get_user_cache_dir(), "hayabune")
MAX_AGE = 24 * 3600


def _carddav(account):
    """(name, email) pairs from the account's Google Contacts."""
    base = f"https://www.googleapis.com/carddav/v1/principals/{account.email}/lists/default/"
    tok = account.token()

    def dav(method, body, depth="1"):
        req = urllib.request.Request(base, data=body.encode(), method=method, headers={
            "Authorization": "Bearer " + tok, "Depth": depth,
            "Content-Type": "application/xml; charset=utf-8"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8", "replace")
    listing = dav("PROPFIND", '<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop><d:getetag/>'
                              '</d:prop></d:propfind>')
    hrefs = [h for h in re.findall(r"<(?:\w+:)?href>([^<]+)</(?:\w+:)?href>", listing)
             if not h.endswith("/")]
    out = []
    for i in range(0, len(hrefs), 100):
        body = ('<?xml version="1.0"?><c:addressbook-multiget xmlns:d="DAV:" '
                'xmlns:c="urn:ietf:params:xml:ns:carddav"><d:prop><c:address-data/></d:prop>'
                + "".join(f"<d:href>{h}</d:href>" for h in hrefs[i:i + 100]) + "</c:addressbook-multiget>")
        data = dav("REPORT", body)
        for card in re.findall(r"BEGIN:VCARD(.*?)END:VCARD", data, re.S):
            card = re.sub(r"\r?\n[ \t]", "", card.replace("&#13;", ""))
            fn = re.search(r"^FN[^:\n]*:(.*)$", card, re.M)
            name = fn.group(1).strip().replace("\\,", ",") if fn else ""
            for em in re.findall(r"^(?:item\d+\.)?EMAIL[^:\n]*:(.*)$", card, re.M):
                out.append((name, em.strip().lower()))
    return out


class AddressBook:
    def __init__(self, me):
        self.me = (me or "").lower()
        self.entries = {}  # email -> {"name", "weight", "last"}
        safe = re.sub(r"[^a-z0-9]", "_", self.me)
        self.path = os.path.join(CACHE_DIR, f"{safe}-contacts.json")
        self._load()

    def _load(self):
        try:
            with open(self.path) as f:
                data = json.load(f)
            self.entries = data["entries"]
            self.updated = data.get("updated", 0)
        except (OSError, ValueError, KeyError):
            self.entries, self.updated = {}, 0

    @property
    def stale(self):
        return time.time() - self.updated > MAX_AGE

    def refresh(self, mail, account):
        """Rebuild from mail headers and CardDAV. Runs on a worker thread."""
        entries = {}
        for name, addr, weight, last in mail.harvest_addresses():
            entries[addr] = {"name": name, "weight": weight, "last": last}
        try:
            for name, addr in _carddav(account) if account else []:
                e = entries.setdefault(addr, {"name": "", "weight": 0, "last": ""})
                e["weight"] += 2  # saved contacts rank above one-off senders
                e["name"] = name or e["name"]
        except (urllib.error.URLError, OSError, ValueError) as e:
            print("contacts: CardDAV unavailable:", e)
        os.makedirs(CACHE_DIR, mode=0o700, exist_ok=True)
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"updated": time.time(), "entries": entries}, f)
        return entries

    def set(self, entries):
        self.entries = entries
        self.updated = time.time()

    def learn(self, addrs):
        """Count people you just wrote to, so they rank higher right away."""
        for name, addr in addrs:
            addr = addr.lower()
            if "@" in addr and addr != self.me:
                e = self.entries.setdefault(addr, {"name": name, "weight": 0, "last": ""})
                e["weight"] += 3

    def search(self, text, limit=8, exclude=()):
        t = text.strip().lower()
        if not t:
            return []
        hits = []
        for addr, e in self.entries.items():
            if addr in exclude:
                continue
            name = (e.get("name") or "").lower()
            words = re.split(r"[\s.@_-]+", name + " " + addr)
            if addr.startswith(t) or name.startswith(t) or any(w.startswith(t) for w in words if w):
                rank = 0 if (addr.startswith(t) or name.startswith(t)) else 1
                hits.append((rank, -e.get("weight", 0), e.get("last", ""), addr, e.get("name", "")))
            elif len(t) >= 3 and t in addr:
                hits.append((2, -e.get("weight", 0), e.get("last", ""), addr, e.get("name", "")))
        hits.sort(key=lambda h: h[2], reverse=True)   # recent first among equals
        hits.sort(key=lambda h: (h[0], h[1]))           # then match quality, weight
        return [(h[4], h[3]) for h in hits[:limit]]
