"""The one worker thread that runs every Resolve call.

The window never calls the adapter directly: it submits a job by name and
gets a ``concurrent.futures.Future`` back. Once the worker starts, the
adapter refuses calls from any other thread.
"""

from __future__ import annotations

import queue
import threading
import time
from concurrent.futures import Future

from drs_companion.adapter.resolve_adapter import AdapterError

_STOP = object()
IDLE_SECONDS = 3.0  # with no job this long, the idle check runs


class ResolveWorker:
    """Runs adapter jobs one at a time on a single background thread."""

    def __init__(self, adapter, on_busy=None):
        """Serve ``adapter``; ``on_busy(bool)`` hears when work starts/ends."""
        self.adapter = adapter
        self.on_busy = on_busy
        self.thread_ident = None
        self._queue = queue.Queue()
        self._thread = None
        self._busy = False
        self._ready = threading.Event()
        # The job now running and when it began (time.monotonic), so the
        # screens can say when Resolve has not answered for a long time.
        self.current_job = None
        self.job_started = None
        # A quiet check run on this thread after IDLE_SECONDS with no job.
        # It is never counted as busy and never named as a job.
        self.idle_check = None
        # When the running idle check began (time.monotonic), else None, so
        # a check that DRS never answers can be noticed.
        self.check_started = None

    @property
    def busy(self):
        """Return True while a job is running or waiting."""
        return self._busy or not self._queue.empty()

    def start(self):
        """Start the worker thread and bind the adapter to it."""
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="resolve-worker")
        self._thread.start()
        self._ready.wait(10)

    def submit(self, job, *args, **kwargs):
        """Queue adapter job ``job`` and return its Future."""
        method = getattr(type(self.adapter), job, None) \
            if not job.startswith("_") else None
        if method is None or not getattr(method, "is_resolve_job", False):
            raise AdapterError("%s is not something the app can ask "
                               "Resolve to do." % job)
        future = Future()
        self._queue.put((future, job, args, kwargs))
        return future

    def stop(self, timeout=10):
        """Finish the queued jobs, then end the thread."""
        if self._thread is None:
            return
        self._queue.put(_STOP)
        self._thread.join(timeout)
        self._thread = None

    def _tell(self, busy):
        self._busy = busy
        if self.on_busy:
            self.on_busy(busy)

    def _run(self):
        self.thread_ident = threading.get_ident()
        self.adapter.bind_thread(self.thread_ident)
        self._ready.set()
        while True:
            try:
                item = self._queue.get(timeout=IDLE_SECONDS)
            except queue.Empty:
                check = self.idle_check
                if check is not None:
                    self.check_started = time.monotonic()
                    try:
                        check()
                    except Exception:  # noqa: BLE001 - a check never stops it
                        pass
                    finally:
                        self.check_started = None
                continue
            if item is _STOP:
                break
            future, job, args, kwargs = item
            if not future.set_running_or_notify_cancel():
                continue
            self._tell(True)
            self.current_job, self.job_started = job, time.monotonic()
            value = error = None
            try:
                value = getattr(self.adapter, job)(*args, **kwargs)
            except Exception as problem:  # handed back to the window
                error = problem
            self.current_job = self.job_started = None
            # Not busy before the result is handed over, so a caller that
            # waited for it never sees the finished job as still running.
            if self._queue.empty():
                self._tell(False)
            if error is None:
                future.set_result(value)
            else:
                future.set_exception(error)
        self.adapter.bind_thread(None)
