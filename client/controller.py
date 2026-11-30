"""One worker owns networking; all UI callbacks run through Tk's event loop."""
import queue
import threading
import time
from typing import Any, Callable

from .connection import FspConnection
from .errors import CancelledError, TransportError, UncertainUploadError
from .models import DownloadResult, FolderTransferResult, UploadResult, Progress, SessionData
from .protocol import CONSTANTS
from .transfer import TransferService

Job = Callable[[FspConnection, TransferService, Progress, threading.Event], Any]
_STOP = object()
_CLOSE = object()


class AppController:
    def __init__(self, root, host: str, port: int):
        self._root, self._host, self._port = root, host, port
        self._main = threading.get_ident()
        self._session = None
        self._conn = FspConnection()
        self._service = TransferService(self._conn)
        self._jobs, self._events = queue.Queue(), queue.Queue()
        self._current = None
        self._next_id = 1
        self._closing = False
        self._closed = False
        self._drain_after = None
        self._worker = threading.Thread(target=self._run, name='fsp-network', daemon=True)
        self._worker.start()
        self._drain_after = self._root.after(50, self._drain)

    def _assert_main(self):
        if threading.get_ident() != self._main:
            raise RuntimeError('Controller UI API must run on the Tk thread')

    @property
    def host(self) -> str: return self._host

    @property
    def port(self) -> int: return self._port

    @property
    def session(self) -> SessionData | None: return self._session

    def set_session(self, data: SessionData | None) -> None:
        self._assert_main()
        self._session = data

    def submit(self, job: Job, on_success: Callable[[Any], None],
               on_error: Callable[[Exception], None],
               on_progress: Progress | None = None) -> int:
        self._assert_main()
        if self._closing or self._current is not None:
            raise RuntimeError('Controller is closing or busy')
        job_id = self._next_id
        self._next_id += 1
        cancel = threading.Event()
        self._current = (job_id, cancel, on_success, on_error, on_progress)
        self._jobs.put((job_id, job, cancel))
        return job_id

    def cancel(self, job_id: int) -> None:
        self._assert_main()
        if self._current is not None and self._current[0] == job_id:
            self._current[1].set()
            self._conn.interrupt()

    def is_busy(self) -> bool:
        return self._current is not None

    def disconnect(self) -> None:
        self._assert_main()
        self._session = None
        if self._current is not None:
            self.cancel(self._current[0])
        else:
            self._conn.interrupt()
        self._jobs.put(_CLOSE)

    def close(self) -> None:
        self._assert_main()
        if self._closing: return
        self._closing = True
        self._session = None
        if self._drain_after is not None:
            self._root.after_cancel(self._drain_after)
            self._drain_after = None
        if self._current is not None: self._current[1].set()
        self._conn.interrupt()
        self._jobs.put(_STOP)
        self._finish_close()

    def _finish_close(self):
        if self._worker.is_alive():
            self._root.after(25, self._finish_close)
        else:
            self._worker.join()
            # Release UI callbacks, pending results and exception tracebacks on
            # the Tk thread before destroying widgets/interpreter commands.
            self._current = None
            for pending in (self._events, self._jobs):
                while True:
                    try: pending.get_nowait()
                    except queue.Empty: break
            self._root.destroy()
            self._closed = True

    def _run(self):
        heartbeat_at = time.monotonic() + CONSTANTS['ping_seconds']
        while True:
            try:
                item = self._jobs.get(timeout=max(0, heartbeat_at - time.monotonic()))
            except queue.Empty:
                if self._conn.connected:
                    try: self._conn.request('PING', {})
                    except Exception:
                        self._conn.close()
                        self._events.put(('disconnect',))
                heartbeat_at = time.monotonic() + CONSTANTS['ping_seconds']
                continue
            if item is _STOP:
                self._conn.close()
                return
            if item is _CLOSE:
                self._conn.close()
                self._events.put(('disconnect',))
                heartbeat_at = time.monotonic() + CONSTANTS['ping_seconds']
                continue
            job_id, job, cancel = item
            last_progress = 0.0

            def progress(done, total, path):
                nonlocal last_progress
                now = time.monotonic()
                if now - last_progress >= .1 and not cancel.is_set():
                    last_progress = now
                    self._events.put(('progress', job_id, (done, total, path)))

            success = False
            try:
                if cancel.is_set(): raise CancelledError('Cancelled before execution')
                result = job(self._conn, self._service, progress, cancel)
                if cancel.is_set():
                    self._conn.close()
                    if not isinstance(result, (DownloadResult, UploadResult, FolderTransferResult)):
                        raise CancelledError('Cancelled')
                success = True
            except Exception as exc:
                result = exc
                if cancel.is_set() and not isinstance(exc, UncertainUploadError):
                    result = CancelledError('Cancelled')
                if isinstance(result, TransportError): self._conn.close()
            self._events.put(('terminal', job_id, success, result, self._conn.connected))
            # Release job closures immediately (a login closure may contain a password).
            del item, job, result
            heartbeat_at = time.monotonic() + CONSTANTS['ping_seconds']

    def _drain(self):
        self._drain_after = None
        if self._closing: return
        try:
            while True:
                event = self._events.get_nowait()
                if event[0] == 'disconnect':
                    self._session = None
                    continue
                current = self._current
                if current is None or current[0] != event[1]: continue
                _, cancel, on_success, on_error, on_progress = current
                if event[0] == 'progress':
                    if on_progress is not None and not cancel.is_set(): on_progress(*event[2])
                    continue
                _, _, success, result, connected = event
                if cancel.is_set() and success:
                    connected = False
                    self._jobs.put(_CLOSE)
                    # A verified publication must not become a false failure if
                    # Cancel arrived after the worker completed the transfer.
                    if not isinstance(result, (DownloadResult, UploadResult, FolderTransferResult)):
                        success, result = False, CancelledError('Cancelled')
                self._current = None
                if not connected or isinstance(result, TransportError): self._session = None
                if success: on_success(result)
                else: on_error(result)
        except queue.Empty:
            pass
        finally:
            if not self._closing: self._drain_after = self._root.after(50, self._drain)
