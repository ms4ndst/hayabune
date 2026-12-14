"""Run blocking network calls off the GTK thread, deliver results on it."""
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor

from gi.repository import GLib


class Worker:
    """A single serial thread: IMAP connections must not be shared concurrently."""

    def __init__(self, name, on_error=None):
        self._ex = ThreadPoolExecutor(1, thread_name_prefix=name)
        self._on_error = on_error

    def run(self, fn, *args, done=None, error=None):
        fut = self._ex.submit(fn, *args)

        def finished(f):
            try:
                res = f.result()
            except Exception as e:  # noqa: BLE001 - surfaced in the UI
                traceback.print_exc(file=sys.stderr)
                handler = error or self._on_error
                if handler:
                    GLib.idle_add(lambda: (handler(e), False)[1])
                return
            if done:
                GLib.idle_add(lambda: (done(res), False)[1])
        fut.add_done_callback(finished)
        return fut

    def shutdown(self, wait=False):
        """wait=True lets queued work (an action out of its undo window) finish."""
        self._ex.shutdown(wait=wait, cancel_futures=not wait)
