"""Run Python's cycle collector on the GTK thread only.

Left automatic, the collector runs on whichever thread happens to allocate
when it is due, often a network worker. A closed window caught in a cycle is
then freed on that thread, WebView and all, and WebKit aborts the process:
it must be torn down on the main thread. So automatic collection is off, and
the main loop collects instead: every few seconds, and soon after a window
closes so its memory comes back promptly.
"""
import gc

from gi.repository import GLib

INTERVAL = 10    # seconds between regular collections
AFTER_CLOSE = 1  # seconds after a window closes

_soon = 0


def install():
    gc.disable()
    GLib.timeout_add_seconds(INTERVAL, _collect, True)


def soon():
    """Collect shortly, e.g. once a closed window's cycles are broken."""
    global _soon
    if not _soon:
        _soon = GLib.timeout_add_seconds(AFTER_CLOSE, _collect, False)


def _collect(repeat):
    global _soon
    if not repeat:
        _soon = 0
    gc.collect()
    return repeat
