"""Just enough iCalendar (RFC 5545) to show and answer a meeting invitation."""
import re
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo


def _unfold(text):
    return re.sub(r"\r?\n[ \t]", "", text)


def _unescape(v):
    return (v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",")
            .replace("\\;", ";").replace("\\\\", "\\"))


def _when(value, params):
    v = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", v):
        return datetime.combine(date(int(v[:4]), int(v[4:6]), int(v[6:8])), time()).astimezone(), True
    dt = datetime.strptime(v.rstrip("Z")[:15], "%Y%m%dT%H%M%S")
    if v.endswith("Z"):
        dt = dt.replace(tzinfo=timezone.utc)
    elif params.get("TZID"):
        try:
            dt = dt.replace(tzinfo=ZoneInfo(params["TZID"].strip('"')))
        except Exception:  # Windows zone names etc.: assume local time
            dt = dt.astimezone()
    else:
        dt = dt.astimezone()
    return dt.astimezone(), False


def parse_invite(text):
    """First VEVENT of a calendar part -> dict, or None."""
    text = _unfold(text)
    method = ""
    ev, inside = {}, False
    for line in text.splitlines():
        if ":" not in line:
            continue
        head, value = line.split(":", 1)
        name, *ps = head.split(";")
        name = name.upper()
        params = {}
        for p in ps:
            if "=" in p:
                k, v = p.split("=", 1)
                params[k.upper()] = v
        if name == "METHOD":
            method = value.strip().upper()
        elif name == "BEGIN" and value.strip().upper() == "VEVENT":
            inside = True
        elif name == "END" and value.strip().upper() == "VEVENT":
            break
        elif inside:
            if name in ("DTSTART", "DTEND"):
                try:
                    ev[name], ev[name + "_ALLDAY"] = _when(value, params)
                except ValueError:
                    pass
            elif name == "ORGANIZER":
                ev["ORGANIZER"] = params.get("CN", "").strip('"') or value.replace("mailto:", "").replace("MAILTO:", "")
                ev["ORGANIZER_EMAIL"] = re.sub(r"(?i)^mailto:", "", value.strip())
            elif name == "ATTENDEE":
                ev.setdefault("ATTENDEES", []).append(re.sub(r"(?i)^mailto:", "", value.strip()))
            elif name in ("UID", "SUMMARY", "LOCATION", "DESCRIPTION", "STATUS"):
                ev[name] = _unescape(value.strip())
    if not ev.get("UID") or "DTSTART" not in ev:
        return None
    ev["METHOD"] = method or "REQUEST"
    ev.setdefault("DTEND", ev["DTSTART"])
    return ev
