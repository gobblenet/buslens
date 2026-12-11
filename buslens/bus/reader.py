"""The background thread that owns the driver while connected.

Frames go to the log sink synchronously on this thread (so logging never
waits on the UI) and onto the display queue the UI drains on a timer.
"""

import queue
import threading
from dataclasses import dataclass
from typing import Callable

from buslens.bus.driver import Driver, DriverError
from buslens.bus.frame import BusErrorEvent, CanFrame, FdFrameIgnored

FD_NOTE = "CAN FD frames seen on the bus; BusLens shows classic CAN only."
READ_TIMEOUT = 0.05


@dataclass(frozen=True)
class TraceNote:
    text: str


@dataclass(frozen=True)
class ReaderStopped:
    reason: str  # "" means stopped by the user


DisplayItem = CanFrame | BusErrorEvent | TraceNote | ReaderStopped


class BusReader:
    def __init__(self, driver: Driver, display_queue: queue.SimpleQueue):
        self._driver = driver
        self._queue = display_queue
        self._log_sink: Callable[[CanFrame], None] | None = None
        self._sink_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._failed = False

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def set_log_sink(self, sink: Callable[[CanFrame], None] | None) -> None:
        with self._sink_lock:
            self._log_sink = sink

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="BusReader", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        thread = self._thread
        if thread is None:
            return
        self._stop.set()
        thread.join(timeout)
        self._thread = None
        if self._driver.is_open:
            self._driver.close()
        if not self._failed:
            self._queue.put(ReaderStopped(""))

    def _run(self) -> None:
        fd_noted = False
        while not self._stop.is_set():
            try:
                items = self._driver.read(READ_TIMEOUT)
            except Exception as e:  # noqa: BLE001 - any failure must stop visibly, never kill the thread silently
                self._failed = True
                try:
                    self._driver.close()
                except Exception:  # noqa: BLE001
                    pass
                reason = str(e) if isinstance(e, DriverError) else f"reader error: {type(e).__name__}: {e}"
                self._queue.put(ReaderStopped(reason))
                return
            with self._sink_lock:
                sink = self._log_sink
            for item in items:
                if isinstance(item, FdFrameIgnored):
                    if not fd_noted:
                        fd_noted = True
                        self._queue.put(TraceNote(FD_NOTE))
                    continue
                self._queue.put(item)
                if sink is not None and isinstance(item, CanFrame):
                    sink(item)
