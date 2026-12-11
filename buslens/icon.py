"""The BusLens icon (drawn by tools/make_icon.py) and the Windows taskbar identity that shows it."""

import sys
from pathlib import Path

from PySide6.QtGui import QIcon

ICON_PATH = Path(__file__).resolve().parent / "resources" / "buslens.ico"
APP_ID = "BusLens.BusLens"


def app_icon() -> QIcon:
    """Every size in buslens.ico, so Windows picks a sharp one for the title bar, taskbar and Alt+Tab."""
    return QIcon(str(ICON_PATH))


def set_windows_app_id() -> None:
    """Give the process its own taskbar identity; without it Windows shows python's icon, not ours."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (OSError, AttributeError):
        pass  # cosmetic only: the window icon still shows in the title bar
