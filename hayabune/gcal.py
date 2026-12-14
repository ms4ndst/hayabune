"""Google Calendar API v3, authorized by the same GNOME Online Accounts token."""
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

API = "https://www.googleapis.com/calendar/v3"


@dataclass
class Calendar:
    id: str
    name: str
    color: str
    primary: bool
    selected: bool
    writable: bool


@dataclass
class Event:
    id: str
    cal_id: str
    summary: str
    start: datetime
    end: datetime
    all_day: bool
    location: str = ""
    description: str = ""
    meet: str = ""
    link: str = ""
    organizer: str = ""
    attendees: list = field(default_factory=list)  # raw dicts
    my_status: str = ""  # accepted / tentative / declined / needsAction / ""
    raw: dict = field(default_factory=dict)

    @property
    def guests(self):
        return [a for a in self.attendees if not a.get("resource")]


def _parse_when(d):
    if "dateTime" in d:
        return datetime.fromisoformat(d["dateTime"]).astimezone(), False
    day = date.fromisoformat(d["date"])
    return datetime.combine(day, time()).astimezone(), True


def _event(cal_id, it):
    start, all_day = _parse_when(it["start"])
    end, _ = _parse_when(it.get("end", it["start"]))
    meet = it.get("hangoutLink", "")
    for ep in (it.get("conferenceData") or {}).get("entryPoints", []):
        if ep.get("entryPointType") == "video":
            meet = ep.get("uri", meet)
            break
    me = next((a for a in it.get("attendees", []) if a.get("self")), None)
    return Event(
        id=it["id"], cal_id=cal_id, summary=it.get("summary") or "(no title)",
        start=start, end=end, all_day=all_day, location=it.get("location", ""),
        description=it.get("description", ""), meet=meet, link=it.get("htmlLink", ""),
        organizer=(it.get("organizer") or {}).get("email", ""),
        attendees=it.get("attendees", []),
        my_status=me.get("responseStatus", "") if me else "", raw=it)


class GCal:
    def __init__(self, account):
        self.account = account
        self.last_errors = []

    def _req(self, method, path, params=None, body=None):
        url = API + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        for attempt in (0, 1):
            req = urllib.request.Request(url, data=data, method=method, headers={
                "Authorization": "Bearer " + self.account.token(),
                "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    raw = r.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                if e.code == 401 and not attempt:
                    continue
                detail = e.read()[:300].decode("utf-8", "replace")
                raise RuntimeError(f"Calendar {e.code}: {detail}") from None

    def calendars(self):
        items = self._req("GET", "/users/me/calendarList", {"maxResults": 250}).get("items", [])
        cals = [Calendar(id=c["id"], name=c.get("summaryOverride") or c.get("summary", c["id"]),
                         color=c.get("backgroundColor", ""), primary=bool(c.get("primary")),
                         selected=bool(c.get("selected", True)),
                         writable=c.get("accessRole") in ("owner", "writer"))
                for c in items if not c.get("hidden")]
        cals.sort(key=lambda c: (not c.primary, c.name.lower()))
        return cals

    def _cal_events(self, cid, start, end):
        out, page = [], None
        while True:
            params = {"timeMin": start.isoformat(), "timeMax": end.isoformat(),
                      "singleEvents": "true", "orderBy": "startTime", "maxResults": 250}
            if page:
                params["pageToken"] = page
            res = self._req("GET", f"/calendars/{urllib.parse.quote(cid, safe='')}/events", params)
            out += [_event(cid, it) for it in res.get("items", []) if it.get("status") != "cancelled"]
            page = res.get("nextPageToken")
            if not page:
                return out

    def events(self, cal_ids, start, end):
        """Events of all calendars, fetched in parallel. One calendar failing
        (no access, rate limit) no longer blanks the whole view: its error is
        kept in self.last_errors and the rest still shows."""
        out, self.last_errors = [], []
        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = {ex.submit(self._cal_events, cid, start, end): cid for cid in cal_ids}
            for f in as_completed(futs):
                try:
                    out += f.result()
                except Exception as e:  # noqa: BLE001
                    self.last_errors.append((futs[f], str(e)))
        if cal_ids and len(self.last_errors) == len(cal_ids):
            raise RuntimeError(self.last_errors[0][1])
        out.sort(key=lambda e: (e.start, not e.all_day))
        return out

    def quick_add(self, text, cal_id="primary"):
        return _event(cal_id, self._req(
            "POST", f"/calendars/{urllib.parse.quote(cal_id, safe='')}/events/quickAdd", {"text": text}))

    def find_ical(self, ical_uid):
        """The event an emailed invitation refers to (Gmail adds invites to the
        primary calendar), or None."""
        res = self._req("GET", "/calendars/primary/events", {"iCalUID": ical_uid, "maxResults": 5})
        items = [it for it in res.get("items", []) if it.get("status") != "cancelled"]
        return _event("primary", items[0]) if items else None

    def create(self, cal_id, summary, start, end, all_day=False, location="", description="",
               guests=(), meet=False):
        body = {"summary": summary, "location": location, "description": description}
        if all_day:
            body["start"] = {"date": start.date().isoformat()}
            body["end"] = {"date": end.date().isoformat()}
        else:
            body["start"] = {"dateTime": start.isoformat()}
            body["end"] = {"dateTime": end.isoformat()}
        if guests:
            body["attendees"] = [{"email": g} for g in guests]
        params = {"sendUpdates": "all" if guests else "none"}
        if meet:
            import uuid
            body["conferenceData"] = {"createRequest": {
                "requestId": uuid.uuid4().hex, "conferenceSolutionKey": {"type": "hangoutsMeet"}}}
            params["conferenceDataVersion"] = 1
        return _event(cal_id, self._req("POST", f"/calendars/{urllib.parse.quote(cal_id, safe='')}/events",
                                         params, body))

    def freebusy(self, emails, start, end):
        """{email: [(start, end), ...]} busy blocks; people whose calendar you
        can't see are left out (reported in the second value)."""
        res = self._req("POST", "/freeBusy", body={
            "timeMin": start.isoformat(), "timeMax": end.isoformat(),
            "items": [{"id": e} for e in emails]})
        busy, hidden = {}, []
        for email, cal in res.get("calendars", {}).items():
            if cal.get("errors"):
                hidden.append(email)
                continue
            busy[email] = [(datetime.fromisoformat(b["start"]).astimezone(),
                            datetime.fromisoformat(b["end"]).astimezone()) for b in cal.get("busy", [])]
        return busy, hidden

    def rsvp(self, ev, status):
        attendees = [dict(a) for a in ev.attendees]
        for a in attendees:
            if a.get("self"):
                a["responseStatus"] = status
        self._req("PATCH", f"/calendars/{urllib.parse.quote(ev.cal_id, safe='')}/events/{ev.id}",
                  {"sendUpdates": "all"}, {"attendees": attendees})
        return True

    def update(self, ev, summary=None, start=None, end=None, all_day=None, location=None,
               description=None, guests=None, add_meet=False):
        """Change an event; only the fields given are sent (PATCH). Guests are
        notified when the event has any. A recurring event's instance changes
        only that occurrence."""
        body = {}
        for k, v in (("summary", summary), ("location", location), ("description", description)):
            if v is not None:
                body[k] = v
        if start is not None:
            # PATCH merges into start/end: clear the other form, or Google sees both
            if all_day:
                body["start"] = {"date": start.date().isoformat(), "dateTime": None}
                body["end"] = {"date": end.date().isoformat(), "dateTime": None}
            else:
                body["start"] = {"dateTime": start.isoformat(), "date": None}
                body["end"] = {"dateTime": end.isoformat(), "date": None}
        if guests is not None:
            old = {(a.get("email") or "").lower(): a for a in ev.attendees}
            att = [dict(a) for a in ev.attendees if a.get("self") or a.get("organizer") or a.get("resource")]
            have = {(a.get("email") or "").lower() for a in att}
            for g in guests:
                g = g.lower()
                if g not in have:
                    att.append(dict(old[g]) if g in old else {"email": g})  # keeps their reply
                    have.add(g)
            body["attendees"] = att
        params = {"sendUpdates": "all" if (ev.guests or guests) else "none"}
        if add_meet:
            import uuid
            body["conferenceData"] = {"createRequest": {
                "requestId": uuid.uuid4().hex, "conferenceSolutionKey": {"type": "hangoutsMeet"}}}
            params["conferenceDataVersion"] = 1
        return _event(ev.cal_id, self._req(
            "PATCH", f"/calendars/{urllib.parse.quote(ev.cal_id, safe='')}/events/{ev.id}", params, body))

    def delete(self, ev):
        self._req("DELETE", f"/calendars/{urllib.parse.quote(ev.cal_id, safe='')}/events/{ev.id}",
                  {"sendUpdates": "all"})
        return True


def week_start(d):
    return d - timedelta(days=d.weekday())
