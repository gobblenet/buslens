"""Writes a BUSMASTER .log file on its own thread.

Frames arrive from the bus reader thread via `submit` and never wait on the
UI. Line endings are CRLF, as BUSMASTER writes them on Windows.
"""

import queue
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from buslens.bus.frame import CanFrame
from buslens.filters.model import AppliedFilters, NamedFilter, is_blocked
from buslens.logfile.format import LogHeaderInfo, format_footer, format_header, format_log_line
from buslens.timefmt import TimeMode, format_time

FLUSH_INTERVAL = 1.0
_STOP = object()


@dataclass
class LogConfig:
    path: str = ""
    time_mode: TimeMode = TimeMode.SYSTEM
    hex_mode: bool = True
    append: bool = False
    channel: int | None = None  # None = all channels
    start_trigger_id: int | None = None
    stop_trigger_id: int | None = None
    filters: AppliedFilters = field(default_factory=AppliedFilters)


class LogError(Exception):
    pass


class LogWriter:
    def __init__(self, config: LogConfig, header: LogHeaderInfo, start_wall: datetime,
                 library: list[NamedFilter], on_error: Callable[[str], None],
                 now: Callable[[], datetime] = datetime.now):
        self._config = config
        self._header = header
        self._start_wall = start_wall
        self._library = list(library)
        self._on_error = on_error
        self._now = now
        self._queue: queue.SimpleQueue = queue.SimpleQueue()
        self._thread: threading.Thread | None = None
        self._file = None
        self._failed = False
        self._prev_t: float | None = None
        self._started = config.start_trigger_id is None
        self._stopped = False

    def start(self) -> None:
        mode = "a" if self._config.append else "w"
        try:
            self._file = open(self._config.path, mode, encoding="ascii", errors="replace", newline="\r\n")
            self._write_lines(format_header(self._header, self._now()))
        except OSError as e:
            self._close_file()
            raise LogError(f"Can't open log file {self._config.path}: {e.strerror or e}") from e
        self._thread = threading.Thread(target=self._run, name="LogWriter", daemon=True)
        self._thread.start()

    def submit(self, frame: CanFrame) -> None:
        self._queue.put(frame)

    def set_library(self, library: list[NamedFilter]) -> None:
        """Use new filter definitions for frames from now on (one attribute swap: thread-safe)."""
        self._library = list(library)

    def stop(self) -> None:
        if self._thread is None:
            return
        self._queue.put(_STOP)
        self._thread.join()
        self._thread = None
        if not self._failed and self._file is not None:
            try:
                self._write_lines(format_footer(self._now()))
            except OSError as e:
                self._fail(e)
        self._close_file()

    # --- worker thread ----------------------------------------------------
    def _run(self) -> None:
        last_flush = time.monotonic()
        while True:
            try:
                item = self._queue.get(timeout=FLUSH_INTERVAL)
            except queue.Empty:
                item = None
            if item is _STOP:
                return
            if item is not None and not self._failed:
                line = self._format(item)
                if line is not None:
                    try:
                        self._file.write(line + "\n")
                    except OSError as e:
                        self._fail(e)
            if not self._failed and time.monotonic() - last_flush >= FLUSH_INTERVAL:
                last_flush = time.monotonic()
                try:
                    self._file.flush()
                except OSError as e:
                    self._fail(e)

    def _format(self, frame: CanFrame) -> str | None:
        cfg = self._config
        if cfg.channel is not None and frame.channel != cfg.channel:
            return None
        if is_blocked(frame, cfg.filters, self._library):
            return None
        if self._stopped:
            return None
        if not self._started:
            if frame.arbitration_id != cfg.start_trigger_id:
                return None
            self._started = True
        if cfg.stop_trigger_id is not None and frame.arbitration_id == cfg.stop_trigger_id:
            self._stopped = True
        time_text = format_time(cfg.time_mode, self._start_wall, frame.timestamp, self._prev_t)
        self._prev_t = frame.timestamp
        return format_log_line(frame, time_text, cfg.hex_mode)

    def _write_lines(self, lines: list[str]) -> None:
        self._file.write("".join(line + "\n" for line in lines))

    def _fail(self, error: OSError) -> None:
        self._failed = True
        self._close_file()
        self._on_error(f"Logging stopped: couldn't write {self._config.path}: {error.strerror or error}")

    def _close_file(self) -> None:
        f, self._file = self._file, None
        if f is not None:
            try:
                f.close()
            except OSError:
                pass
