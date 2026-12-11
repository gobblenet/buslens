"""A BUSMASTER-style ribbon: tabs of titled panels holding large buttons.

Layout follows busmaster/Sources/BUSMASTER/Application/Res/ribbon1.mfcribbon-ms,
minus LIN and Node Simulation. Actions for later stages are present but
disabled so the layout is complete from the start.
"""

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QStackedWidget,
    QStyle,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

LATER_STAGE_TIP = "Coming in a later stage"


@dataclass(frozen=True)
class ActionSpec:
    id: str
    text: str
    stage: int = 1
    checkable: bool = False
    group: str | None = None
    menu: tuple = ()  # a split button's drop-down: ActionSpec, SubMenu or SEPARATOR items


@dataclass(frozen=True)
class SubMenu:
    text: str
    items: tuple


SEPARATOR = None
A = ActionSpec

RIBBON_SPEC: list[tuple[str, list[tuple[str, list[ActionSpec]]]]] = [
    ("CAN", [
        ("Hardware Configuration", [
            A("can.connect", "Connect", checkable=True),
            A("can.driver_selection", "Driver Selection"),
            A("can.channel_config", "Channel Configuration"),
        ]),
        ("Database", [
            A("can.db.associate", "Associate"),
            A("can.db.dissociate", "Dissociate"),
        ]),
        # Same buttons and drop-downs as BUSMASTER's ribbon1.mfcribbon-ms.
        ("Measurement Windows", [
            A("can.network_stats", "Network Statistics", stage=2),
            A("can.signal_graph", "Signal Graph", stage=2),
            A("can.filters.configure", "Filters"),
            A("can.msgwnd.activate", "Message Window", menu=(
                A("can.msgwnd.enable_filters", "Enable Filters", checkable=True),
                SEPARATOR,
                A("can.msgwnd.configure", "Configure"),
                SEPARATOR,
                A("can.msgwnd.clear", "Clear"),
                SubMenu("Time Mode", (
                    A("can.msgwnd.time_system", "System Time", checkable=True, group="time"),
                    A("can.msgwnd.time_absolute", "Absolute Time", checkable=True, group="time"),
                    A("can.msgwnd.time_relative", "Relative Time", checkable=True, group="time"),
                )),
                A("can.msgwnd.overwrite", "Overwrite", checkable=True),
                A("can.msgwnd.interpret", "Interpret", checkable=True),
            )),
            A("can.signal_watch", "Signal Watch", stage=2),
            A("can.log.activate", "Logging", checkable=True, menu=(
                A("can.log.enable_filters", "Enable Filters", checkable=True),
                SEPARATOR,
                A("can.log.configure", "Configure"),
            )),
        ]),
        ("Simulation Windows", [
            A("can.tx_window", "Transmit Window", stage=4),
            A("can.replay", "Replay", stage=4),
            A("can.waveform", "Waveform Messages", stage=4),
            A("can.test_automation", "Test Automation Executor", stage=6),
        ]),
        ("Diagnostics", [
            A("can.diagnostics", "Diagnostics", stage=6),
        ]),
    ]),
    ("J1939", [
        ("Activate", [A("j1939.activate", "Activate", stage=3)]),
        ("Database", [A("j1939.db.associate", "Associate", stage=3)]),
        ("Measurement Windows", [
            A("j1939.msgwnd", "Message Window", stage=3),
            A("j1939.signal_watch", "Signal Watch", stage=3),
            A("j1939.logging", "Logging", stage=3),
        ]),
        ("Simulation Windows", [A("j1939.tx_window", "Transmit Window", stage=3)]),
    ]),
    ("View", [
        ("Hex\\Dec", [A("view.hex", "Hex", checkable=True)]),
        ("View", [
            A("view.trace", "Trace Window", checkable=True),
            A("view.status", "Status Bar", checkable=True),
        ]),
        ("Windows", [
            A("view.cascade", "Cascade"),
            A("view.tile_v", "Tile Vertically"),
            A("view.tile_h", "Tile Horizontally"),
            A("view.arrange", "Arrange Icons"),
        ]),
    ]),
    ("Tools", [
        ("Editors", [
            A("tools.dbc_editor", "DBC Editor", stage=5),
            A("tools.test_editor", "Test Automation Editor", stage=6),
        ]),
    ]),
    ("Help", [
        ("Help", [A("help.about", "About")]),
    ]),
]

_ICONS = {
    "can.connect": QStyle.StandardPixmap.SP_MediaPlay,
    "can.driver_selection": QStyle.StandardPixmap.SP_DriveNetIcon,
    "can.channel_config": QStyle.StandardPixmap.SP_FileDialogDetailedView,
    "can.db.associate": QStyle.StandardPixmap.SP_DialogOpenButton,
    "can.db.dissociate": QStyle.StandardPixmap.SP_DialogDiscardButton,
    "can.msgwnd.activate": QStyle.StandardPixmap.SP_FileDialogListView,
    "can.msgwnd.clear": QStyle.StandardPixmap.SP_DialogResetButton,
    "can.filters.configure": QStyle.StandardPixmap.SP_FileDialogContentsView,
    "can.log.activate": QStyle.StandardPixmap.SP_DialogSaveButton,
    "view.cascade": QStyle.StandardPixmap.SP_TitleBarNormalButton,
    "help.about": QStyle.StandardPixmap.SP_MessageBoxInformation,
}


def two_line_label(text: str, min_length: int = 10) -> str:
    """Break a long button label at the space nearest its middle, as BUSMASTER's large buttons do."""
    spaces = [i for i, ch in enumerate(text) if ch == " "]
    if len(text) < min_length or not spaces:
        return text
    cut = min(spaces, key=lambda i: abs(i - len(text) / 2))
    return text[:cut] + "\n" + text[cut + 1:]


class Ribbon(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.actions: dict[str, QAction] = {}
        self._groups: dict[str, QActionGroup] = {}
        self._menus: dict[str, QMenu] = {}
        self._tabs = QTabBar(self)
        self._tabs.setExpanding(False)  # compact, left-aligned tabs like BUSMASTER's ribbon
        self._pages = QStackedWidget(self)
        self._tabs.currentChanged.connect(self._pages.setCurrentIndex)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._tabs)
        layout.addWidget(self._pages)
        for tab_name, panels in RIBBON_SPEC:
            self._tabs.addTab(tab_name)
            self._pages.addWidget(self._build_page(panels))
        self._pages.setFixedHeight(self._pages.sizeHint().height())

    def tab_names(self) -> list[str]:
        return [self._tabs.tabText(i) for i in range(self._tabs.count())]

    def menu_for(self, action_id: str) -> QMenu | None:
        """The drop-down of a split button, if it has one."""
        return self._menus.get(action_id)

    def _build_page(self, panels) -> QWidget:
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(4, 4, 4, 4)
        for title, specs in panels:
            row.addWidget(self._build_panel(title, specs))
        row.addStretch(1)
        return page

    def _build_panel(self, title: str, specs: list[ActionSpec]) -> QFrame:
        panel = QFrame()
        panel.setFrameShape(QFrame.Shape.StyledPanel)
        box = QVBoxLayout(panel)
        box.setContentsMargins(4, 2, 4, 2)
        buttons = QHBoxLayout()
        for spec in specs:
            buttons.addWidget(self._build_button(spec))
        box.addLayout(buttons)
        label = QLabel(title)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet("color: palette(mid);")
        box.addWidget(label)
        return panel

    def _build_button(self, spec: ActionSpec) -> QToolButton:
        action = self._make_action(spec)
        action.setIconText(two_line_label(spec.text))  # buttons show iconText; menus keep text()
        button = QToolButton()
        button.setDefaultAction(action)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        button.setAutoRaise(True)
        if spec.menu:
            menu = QMenu(button)
            menu.addAction(action)
            self._fill_menu(menu, spec.menu)
            button.setMenu(menu)
            button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
            self._menus[spec.id] = menu
        return button

    def _fill_menu(self, menu: QMenu, items: tuple) -> None:
        for item in items:
            if item is SEPARATOR:
                menu.addSeparator()
            elif isinstance(item, SubMenu):
                self._fill_menu(menu.addMenu(item.text), item.items)
            else:
                menu.addAction(self._make_action(item))

    def _make_action(self, spec: ActionSpec) -> QAction:
        icon = self.style().standardIcon(_ICONS.get(spec.id, QStyle.StandardPixmap.SP_FileIcon))
        action = QAction(icon, spec.text, self)
        action.setCheckable(spec.checkable)
        if spec.group:
            group = self._groups.setdefault(spec.group, QActionGroup(self))
            group.setExclusive(True)
            group.addAction(action)
        if spec.stage > 1:
            action.setEnabled(False)
            action.setToolTip(LATER_STAGE_TIP)
        self.actions[spec.id] = action
        return action
