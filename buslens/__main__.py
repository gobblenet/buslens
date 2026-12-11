"""Start BusLens: python -m buslens"""

import os
import sys

from PySide6.QtWidgets import QApplication

from buslens.app import AppController
from buslens.bus.canable import CanableDriver
from buslens.bus.driver import Driver
from buslens.bus.simulation import SimulationDriver
from buslens.errors import install_excepthook
from buslens.ui.main_window import MainWindow
from buslens.workspace import AppSettings, Workspace, load_app_settings


def create_main_window(settings: AppSettings, drivers: dict[str, Driver]) -> tuple[MainWindow, AppController]:
    """Build the window and controller, reopening the last workspace if it still exists."""
    window = MainWindow()
    controller = AppController(window, drivers, Workspace())
    last = settings.last_workspace
    if last and os.path.exists(last):
        try:
            controller.open_workspace(last)
        except Exception as e:  # noqa: BLE001 - a bad last workspace must never stop the app starting
            controller.new_workspace()
            window.trace.append(f"Couldn't open workspace {os.path.basename(last)} ({e}); started a new one")
    return window, controller


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("BusLens")
    drivers: dict[str, Driver] = {"simulation": SimulationDriver(), "canable": CanableDriver()}
    window, controller = create_main_window(load_app_settings(), drivers)
    install_excepthook(window.trace.append)  # the desktop shortcut has no console to print errors to
    # Closing the window asks about unsaved changes, then disconnects and closes any log.
    app.aboutToQuit.connect(controller.disconnect)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
