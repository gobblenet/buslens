"""Make unexpected errors visible: from the desktop shortcut (pythonw) there is no console to print them to."""

import sys
import traceback
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from types import TracebackType

from buslens.workspace import settings_path

ExceptHook = Callable[[type[BaseException], BaseException, TracebackType | None], None]


def error_log_path() -> Path:
    """%APPDATA%\\BusLens\\error.log, next to settings.json."""
    return settings_path().parent / "error.log"


def install_excepthook(trace: Callable[[str], None], log_path: Path | None = None) -> ExceptHook:
    """Send uncaught errors (including ones raised in Qt slots) to the trace window and an error log.

    PySide reports an exception in a slot through sys.excepthook and carries on, so the app keeps
    running; this makes sure the person sees that something went wrong and where the details are.
    """
    path = Path(log_path) if log_path is not None else error_log_path()
    previous = sys.excepthook

    def hook(exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            previous(exc_type, exc, tb)
            return
        details = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(f"--- {datetime.now():%Y-%m-%d %H:%M:%S}\n{details}\n")
            where = f" (details in {path})"
        except OSError:
            where = ""
        try:
            trace(f"Error: {exc_type.__name__}: {exc}{where}")
        except Exception:  # noqa: BLE001 - reporting an error must never raise another
            pass
        if sys.stderr is not None:  # run from a terminal: print it there as well
            previous(exc_type, exc, tb)

    sys.excepthook = hook
    return hook
