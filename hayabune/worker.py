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
        # The job and its callbacks often hold a window (a compose saving its
        # draft). Were the worker thread to drop the last reference to one
        # already closed, the window, WebView and all, would be freed there,
        # and WebKit aborts off the main thread. So the thread only reads them
        # from this box, which the main thread empties after delivering.
        box = [fn, args, done, error]

        def task():
            return box[0](*box[1])

        def deliver(ok, value):
            _fn, _args, done, error = box
            box.clear()
            if ok:
                if done:
                    done(value)
            else:
                handler = error or self._on_error
                if handler:
                    handler(value)
                traceback.clear_frames(value.__traceback__)  # its frames hold the job's locals
            return False

        def finished(f):
            try:
                res = f.result()
            except Exception as e:  # noqa: BLE001 - surfaced in the UI
                traceback.print_exc(file=sys.stderr)
                GLib.idle_add(deliver, False, e)
                return
            GLib.idle_add(deliver, True, res)

        fut = self._ex.submit(task)
        fut.add_done_callback(finished)
        return fut

    def shutdown(self, wait=False):
        """wait=True lets queued work (an action out of its undo window) finish."""
        self._ex.shutdown(wait=wait, cancel_futures=not wait)
