"""Unread count and next meeting for the desktop bar.

Hayabune writes ~/.cache/hayabune/status.json while it runs; bin/hayabune-waybar
turns it into waybar's custom-module JSON. After each write waybar is poked with
SIGRTMIN+12 so the module ("signal": 12) updates at once.
"""
import json
import os
import subprocess
import time

from gi.repository import GLib

PATH = os.path.join(GLib.get_user_cache_dir(), "hayabune", "status.json")
SIGNAL = 12
_last = None


def write(unread, nxt):
    global _last
    data = {"unread": int(unread or 0)}
    if nxt:
        data["next"] = {"summary": nxt.summary or "(no title)", "start": nxt.start.isoformat(),
                        "end": nxt.end.isoformat(), "meet": nxt.meet or ""}
    if data == _last:
        return
    _last = dict(data)  # a copy: "written" below must not count as a change
    data["written"] = time.time()
    os.makedirs(os.path.dirname(PATH), mode=0o700, exist_ok=True)
    tmp = PATH + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, PATH)
    try:
        subprocess.run(["pkill", f"-RTMIN+{SIGNAL}", "-x", "waybar"], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
    except (OSError, subprocess.SubprocessError):
        pass
