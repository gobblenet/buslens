"""The main window: ribbon, MDI area, trace window and status bar."""

from datetime import datetime
from typing import Callable

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QDockWidget,
    QLabel,
    QMainWindow,
    QMdiArea,
    QMenu,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from buslens.ui.ribbon import Ribbon


class TraceDock(QDockWidget):
    """BUSMASTER's Trace Window: a running log of app events."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Trace Window", parent)
        self.setObjectName("TraceDock")
        self._text = QPlainTextEdit()
        self._text.setReadOnly(True)
        self._text.setMaximumBlockCount(5000)
        self.setWidget(self._text)
        self._lines: list[str] = []

    def append(self, text: str) -> None:
        line = f"{datetime.now():%H:%M:%S} {text}"
        self._lines.append(line)
        self._text.appendPlainText(line)

    def lines(self) -> list[str]:
        return list(self._lines)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("BusLens - Untitled")
        self.resize(1200, 800)
        self.file_menu: QMenu = self.menuBar().addMenu("&File")
        self.new_action = self.file_menu.addAction("&New Workspace")
        self.new_action.setShortcut(QKeySequence.StandardKey.New)
        self.open_action = self.file_menu.addAction("&Open Workspace...")
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.save_action = self.file_menu.addAction("&Save Workspace")
        self.save_action.setShortcut(QKeySequence.StandardKey.Save)
        self.save_as_action = self.file_menu.addAction("Save Workspace &As...")
        self.file_menu.addSeparator()
        self._recent_end = self.file_menu.addSeparator()
        self.recent_actions: list[QAction] = []
        self.exit_action = self.file_menu.addAction("E&xit")
        self.exit_action.triggered.connect(self.close)
        # Asked before the window closes; returning False keeps it open.
        self.close_guard: Callable[[], bool] | None = None

        self.ribbon = Ribbon()
        self.mdi = QMdiArea()
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.ribbon)
        layout.addWidget(self.mdi, 1)
        self.setCentralWidget(central)

        self.trace = TraceDock(self)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.trace)

        self.db_label = QLabel("DB: none")
        self.log_label = QLabel("Log: off")
        self.channels_label = QLabel("Channels: 1")
        self.bus_label = QLabel("Bus: Offline")
        bar = self.statusBar()
        for label in (self.db_label, self.log_label, self.channels_label, self.bus_label):
            bar.addPermanentWidget(label)
        bar.showMessage("Ready")

    def set_recent_files(self, paths: list[str], on_open: Callable[[str], None]) -> None:
        for action in self.recent_actions:
            self.file_menu.removeAction(action)
        self.recent_actions = []
        for i, path in enumerate(paths, 1):
            action = QAction(f"&{i} {path}", self)
            action.triggered.connect(lambda checked=False, p=path: on_open(p))
            self.file_menu.insertAction(self._recent_end, action)
            self.recent_actions.append(action)

    def closeEvent(self, event) -> None:
        if self.close_guard is not None and not self.close_guard():
            event.ignore()
            return
        super().closeEvent(event)

    # --- View > Windows ----------------------------------------------------
    def tile_vertically(self) -> None:
        """Side by side, equal-width columns."""
        windows = [w for w in self.mdi.subWindowList() if not w.isMinimized()]
        if not windows:
            return
        area = self.mdi.viewport().rect()
        width = area.width() // len(windows)
        for i, w in enumerate(windows):
            w.setGeometry(QRect(i * width, 0, width, area.height()))

    def tile_horizontally(self) -> None:
        """Stacked, equal-height rows."""
        windows = [w for w in self.mdi.subWindowList() if not w.isMinimized()]
        if not windows:
            return
        area = self.mdi.viewport().rect()
        height = area.height() // len(windows)
        for i, w in enumerate(windows):
            w.setGeometry(QRect(0, i * height, area.width(), height))

    def arrange_icons(self) -> None:
        """Line minimized windows up along the bottom."""
        area = self.mdi.viewport().rect()
        x = 0
        for w in self.mdi.subWindowList():
            if w.isMinimized():
                h = w.height()
                w.move(x, area.height() - h)
                x += w.width()
