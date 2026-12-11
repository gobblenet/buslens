"""The Message Window: BUSMASTER's main CAN view, plus its interpretation and configure windows."""

import copy
import re
from datetime import datetime
from typing import Callable, Sequence

from PySide6.QtCore import QAbstractItemModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtWidgets import (
    QAbstractItemView,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMdiSubWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from buslens.bus.frame import BusErrorEvent, CanFrame
from buslens.db.database import Database, format_physical
from buslens.display.message_store import BatchResult, Item, MessageStore
from buslens.logfile.format import format_data, format_id
from buslens.timefmt import format_time
from buslens.workspace import MessageWindowSettings

TOP = 0  # internalId of a top-level row; a signal row carries its parent's row + 1
# Widest typical content per column, used to size columns (Data Byte(s) stretches instead).
COLUMN_SAMPLES = {
    "Time": "00:00:00:0000", "Tx/Rx": "Tx/Rx", "Channel": "Channel", "Msg Type": "Msg Type",
    "ID": "0x18FEF100", "Message": "EngineTemperature", "DLC": "DLC", "Count": "0000000", "Period": "00000.0 ms",
}
COLUMN_PADDING = 16
ERROR_COLOR = QColor("#c00000")
_DISPLAY = Qt.ItemDataRole.DisplayRole
_FOREGROUND = Qt.ItemDataRole.ForegroundRole
_ID_KEY = re.compile(r"0[xX][0-9A-Fa-f]{1,8}")


def color_key(text: str) -> str:
    """Normalise a color key: '0x' IDs to the window's hex form, names unchanged."""
    text = text.strip()
    if _ID_KEY.fullmatch(text):
        return format_id(int(text, 16), True)
    return text


class MessageTableModel(QAbstractItemModel):
    """Rows come from a MessageStore; in interpret + overwrite mode each row has one child per signal."""

    def __init__(self, store: MessageStore, db: Database, settings: MessageWindowSettings,
                 hex_mode: Callable[[], bool], start_wall: Callable[[], datetime]):
        super().__init__()
        self.store = store
        self.db = db
        self.settings = settings
        self._hex_mode = hex_mode
        self._start_wall = start_wall
        self._columns = self.visible_columns()
        self._count = len(store)
        self._signals: dict[int, list[str]] = {}  # rows the view has asked about

    # --- public ---------------------------------------------------------------
    def visible_columns(self) -> list[str]:
        return [c for c in self.settings.columns if c not in self.settings.hidden_columns]

    def children_shown(self) -> bool:
        return self.settings.interpret and self.store.overwrite

    def cell_text(self, row: int, column: str) -> str:
        r = self.store.rows[row]
        item = r.item
        if column == "Time":
            return format_time(self.settings.time_mode, self._start_wall(), item.timestamp, r.prev_timestamp)
        if column == "Channel":
            return str(item.channel)
        if column == "Count":
            return str(r.count)
        if column == "Period":
            return "" if r.period is None else f"{r.period * 1000:.1f} ms"
        if isinstance(item, BusErrorEvent):
            return {"Tx/Rx": "Rx", "Msg Type": "ERR", "Data Byte(s)": item.describe()}.get(column, "")
        hex_mode = self._hex_mode()
        if column == "Tx/Rx":
            return item.direction.value
        if column == "Msg Type":
            return item.msg_type_code
        if column == "ID":
            return format_id(item.arbitration_id, hex_mode)
        if column == "Message":
            return self.db.message_name(item)
        if column == "DLC":
            return str(item.dlc)
        if column == "Data Byte(s)":
            return "" if item.is_remote else format_data(item.data, hex_mode).rstrip()
        return ""

    def signal_lines(self, row: int) -> list[str]:
        item = self.store.rows[row].item
        if not isinstance(item, CanFrame):
            return []
        return [f"{s.name} = {s.display}  (raw {s.raw})" for s in self.db.decode(item) or []]

    def apply(self, result: BatchResult) -> None:
        """Tell the view what MessageStore.add_batch just changed."""
        removed = min(result.removed_from_top, self._count)
        if removed:
            self.beginRemoveRows(QModelIndex(), 0, removed - 1)
            self._count -= removed
            self._signals.clear()  # only append mode drops rows, and it has no signal rows
            self.endRemoveRows()
        if result.inserted:
            first = self._count
            self.beginInsertRows(QModelIndex(), first, first + result.inserted - 1)
            self._count += result.inserted
            self.endInsertRows()
        if self._count != len(self.store):  # out of step: start over rather than show wrong rows
            self.refresh()
            return
        if result.changed and self._columns:
            last_column = len(self._columns) - 1
            self.dataChanged.emit(self.index(result.changed[0], 0), self.index(result.changed[-1], last_column))
            if self.children_shown():
                for row in result.changed:
                    if row in self._signals:
                        self._update_signal_rows(row)

    def refresh(self) -> None:
        """Rebuild everything (columns, modes, databases or the store changed)."""
        self.beginResetModel()
        self._columns = self.visible_columns()
        self._signals.clear()
        self._count = len(self.store)
        self.endResetModel()

    def refresh_cells(self) -> None:
        """Re-render cell text (hex/dec or time mode changed)."""
        if self._count and self._columns:
            self.dataChanged.emit(self.index(0, 0), self.index(self._count - 1, len(self._columns) - 1))

    # --- Qt model API -----------------------------------------------------------
    def index(self, row: int, column: int, parent: QModelIndex = QModelIndex()) -> QModelIndex:
        if not parent.isValid():  # hot path: avoid hasIndex(), which calls back into rowCount()
            if 0 <= row < self._count and 0 <= column < len(self._columns):
                return self.createIndex(row, column, TOP)
            return QModelIndex()
        if not self.hasIndex(row, column, parent):
            return QModelIndex()
        return self.createIndex(row, column, parent.row() + 1)

    def hasChildren(self, parent: QModelIndex = QModelIndex()) -> bool:
        if not parent.isValid():
            return self._count > 0
        if parent.internalId() != TOP or parent.column() != 0 or not self.children_shown():
            return False
        return bool(self._lines(parent.row()))

    def parent(self, index: QModelIndex) -> QModelIndex:  # noqa: D401 - Qt signature
        if not index.isValid() or index.internalId() == TOP:
            return QModelIndex()
        return self.createIndex(index.internalId() - 1, 0, TOP)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if not parent.isValid():
            return self._count
        if parent.internalId() != TOP or parent.column() != 0 or not self.children_shown():
            return 0
        return len(self._lines(parent.row()))

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self._columns)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = _DISPLAY):
        if orientation == Qt.Orientation.Horizontal and role == _DISPLAY and 0 <= section < len(self._columns):
            return self._columns[section]
        return None

    def data(self, index: QModelIndex, role: int = _DISPLAY):
        if role != _DISPLAY and role != _FOREGROUND:  # hot path: the delegate asks for ~9 roles per cell
            return None
        if not index.isValid():
            return None
        if index.internalId() != TOP:
            if role == _DISPLAY and index.column() == 0:
                lines = self._lines(index.internalId() - 1)
                return lines[index.row()] if index.row() < len(lines) else None
            return None
        row = index.row()
        if row >= self._count or index.column() >= len(self._columns):
            return None
        if role == _DISPLAY:
            return self.cell_text(row, self._columns[index.column()])
        if role == _FOREGROUND:
            return self._row_color(row)
        return None

    # --- internals ----------------------------------------------------------------
    def _lines(self, row: int) -> list[str]:
        lines = self._signals.get(row)
        if lines is None:
            lines = self.signal_lines(row) if row < len(self.store) else []
            self._signals[row] = lines
        return lines

    def _update_signal_rows(self, row: int) -> None:
        parent = self.index(row, 0)
        old = self._signals[row]
        new = self.signal_lines(row)
        if len(new) < len(old):
            self.beginRemoveRows(parent, len(new), len(old) - 1)
            self._signals[row] = new
            self.endRemoveRows()
        elif len(new) > len(old):
            self.beginInsertRows(parent, len(old), len(new) - 1)
            self._signals[row] = new
            self.endInsertRows()
        else:
            self._signals[row] = new
        if new:
            self.dataChanged.emit(self.index(0, 0, parent), self.index(len(new) - 1, 0, parent))

    def _row_color(self, row: int) -> QColor | None:
        item = self.store.rows[row].item
        if isinstance(item, BusErrorEvent):
            return ERROR_COLOR
        colors = self.settings.colors
        if not colors:
            return None
        color = colors.get(format_id(item.arbitration_id, True))
        if color is None:
            name = self.db.message_name(item)
            color = colors.get(name) if name else None
        return QColor(color) if color else None


class InterpretationWindow(QMdiSubWindow):
    """Signals of one message, refreshed as new frames of it arrive."""

    closed = Signal()

    def __init__(self, db: Database, frame: CanFrame, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.db = db
        self.key = (frame.channel, frame.arbitration_id, frame.is_extended)
        self.frame: CanFrame | None = None
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Signal", "Raw", "Physical", "Unit"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.setWidget(self.table)
        name = db.message_name(frame) or "no database entry"
        self.setWindowTitle(f"Interpretation - {name} [{format_id(frame.arbitration_id, True)}]")
        self.resize(460, 240)
        self.update_frame(frame)

    def update_frame(self, frame: CanFrame) -> None:
        self.frame = frame
        values = self.db.decode(frame) or []
        self.table.setRowCount(len(values))
        for r, s in enumerate(values):
            physical = s.text if s.text is not None else format_physical(s.physical)
            for c, text in enumerate((s.name, str(s.raw), physical, s.unit)):
                cell = self.table.item(r, c)
                if cell is None:
                    self.table.setItem(r, c, QTableWidgetItem(text))
                elif cell.text() != text:
                    cell.setText(text)

    def closeEvent(self, event) -> None:
        self.closed.emit()
        super().closeEvent(event)


class MessageWindow(QMdiSubWindow):
    def __init__(self, db: Database, settings: MessageWindowSettings, hex_mode: Callable[[], bool],
                 start_wall: Callable[[], datetime], parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Message Window - CAN")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)  # closing hides; the ribbon reopens it
        store = MessageStore(settings.overwrite, settings.buffer_size)
        self.model = MessageTableModel(store, db, settings, hex_mode, start_wall)
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        # Overwrite mode: a tree, so Interpret can show signal rows under each message.
        self.tree = QTreeView()
        self.tree.setUniformRowHeights(True)
        # Append mode: a flat table. A tree re-lays out every row on each insert, too slow at 4,000 frames/s.
        self.table = QTableView()
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(self.table.fontMetrics().height() + 4)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        for view in (self.tree, self.table):
            view.setFont(font)
            view.setAlternatingRowColors(True)
            view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            view.doubleClicked.connect(self._on_double_click)
        self.tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self._stack = QStackedWidget()
        self._stack.addWidget(self.tree)
        self._stack.addWidget(self.table)
        self.setWidget(self._stack)
        self.resize(900, 420)
        self._use_view_for_mode()
        self._interpretations: list[InterpretationWindow] = []
        self._stick_to_bottom = True
        self.model.rowsAboutToBeInserted.connect(self._remember_scroll)
        self.model.rowsInserted.connect(self._on_rows_inserted)
        self.model.modelReset.connect(self._on_reset)

    @property
    def view(self) -> QTreeView | QTableView:
        """The view showing the model: the tree in overwrite mode, the table in append mode."""
        return self.tree if self.model.store.overwrite else self.table

    # --- data -----------------------------------------------------------------------
    def add_items(self, items: Sequence[Item]) -> None:
        self.model.apply(self.model.store.add_batch(items))
        if self._interpretations:
            latest = {(f.channel, f.arbitration_id, f.is_extended): f for f in items if isinstance(f, CanFrame)}
            for win in self._interpretations:
                frame = latest.get(win.key)
                if frame is not None:
                    win.update_frame(frame)

    def clear(self) -> None:
        self.model.store.clear()
        self.model.refresh()

    def set_overwrite(self, overwrite: bool) -> None:
        self.model.store.set_overwrite(overwrite)
        self._use_view_for_mode()
        self.model.refresh()

    def set_buffer_size(self, n: int) -> None:
        self.model.store.set_buffer_size(n)
        self.model.refresh()

    def set_settings(self, settings: MessageWindowSettings) -> None:
        self.model.settings = settings
        if settings.overwrite != self.model.store.overwrite:
            self.model.store.set_overwrite(settings.overwrite)  # switching mode clears the window
            self._use_view_for_mode()
        self.model.store.set_buffer_size(settings.buffer_size)
        self.model.refresh()

    def open_interpretation(self, row: int) -> InterpretationWindow | None:
        item = self.model.store.rows[row].item
        if not isinstance(item, CanFrame):
            return None
        win = InterpretationWindow(self.model.db, item)
        area = self.mdiArea()
        if area is not None:
            area.addSubWindow(win)
        win.closed.connect(lambda: self._interpretations.remove(win) if win in self._interpretations else None)
        self._interpretations.append(win)
        win.show()
        return win

    # --- view upkeep -----------------------------------------------------------------
    def _use_view_for_mode(self) -> None:
        """Attach the model only to the visible view, so the hidden one does no layout work."""
        active, idle = (self.tree, self.table) if self.model.store.overwrite else (self.table, self.tree)
        if idle.model() is not None:
            idle.setModel(None)
        if active.model() is not self.model:
            active.setModel(self.model)
        self._stack.setCurrentWidget(active)
        self._on_reset()

    def _on_double_click(self, index: QModelIndex) -> None:
        row = index.row() if index.internalId() == TOP else index.internalId() - 1
        self.open_interpretation(row)

    def _remember_scroll(self, parent: QModelIndex, first: int, last: int) -> None:
        if not parent.isValid():
            bar = self.view.verticalScrollBar()
            self._stick_to_bottom = bar.value() >= bar.maximum() - 2

    def _on_rows_inserted(self, parent: QModelIndex, first: int, last: int) -> None:
        if parent.isValid():
            for r in range(first, last + 1):
                self.tree.setFirstColumnSpanned(r, parent, True)
            return
        if self.model.children_shown():
            for r in range(first, last + 1):
                self._expand(self.model.index(r, 0))
        elif not self.model.store.overwrite and self._stick_to_bottom:
            self.view.scrollToBottom()

    def _on_reset(self) -> None:
        shown = self.model.children_shown()
        self.tree.setRootIsDecorated(shown)
        self._size_columns(shown)
        if shown:
            for r in range(self.model.rowCount()):
                self._expand(self.model.index(r, 0))

    def _size_columns(self, indented: bool) -> None:
        fm = self.view.fontMetrics()
        for i, name in enumerate(self.model.visible_columns()):
            sample = COLUMN_SAMPLES.get(name)
            if sample is None:
                continue
            width = max(fm.horizontalAdvance(sample), fm.horizontalAdvance(name)) + COLUMN_PADDING
            if i == 0 and indented:
                width += self.tree.indentation()
            self.view.setColumnWidth(i, width)

    def _expand(self, index: QModelIndex) -> None:
        for r in range(self.model.rowCount(index)):
            self.tree.setFirstColumnSpanned(r, index, True)
        self.tree.expand(index)


class MsgWndConfigDialog(QDialog):
    """Columns (visibility and order), append buffer size and per-message colors."""

    def __init__(self, settings: MessageWindowSettings, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Configure Message Window")
        self._settings = settings

        self.columns_list = QListWidget(self)
        for name in settings.columns:
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked if name in settings.hidden_columns else Qt.CheckState.Checked)
            self.columns_list.addItem(item)
        up = QPushButton("Up", self)
        down = QPushButton("Down", self)
        up.clicked.connect(lambda: self._move_selected(-1))
        down.clicked.connect(lambda: self._move_selected(1))
        column_buttons = QVBoxLayout()
        column_buttons.addWidget(up)
        column_buttons.addWidget(down)
        column_buttons.addStretch(1)
        columns_box = QGroupBox("Columns", self)
        columns_row = QHBoxLayout(columns_box)
        columns_row.addWidget(self.columns_list, 1)
        columns_row.addLayout(column_buttons)

        self.buffer_spin = QSpinBox(self)
        self.buffer_spin.setRange(100, 100_000)
        self.buffer_spin.setSingleStep(500)
        self.buffer_spin.setValue(settings.buffer_size)
        buffer_box = QGroupBox("Append mode buffer (rows)", self)
        QHBoxLayout(buffer_box).addWidget(self.buffer_spin)

        self.colors_table = QTableWidget(0, 2, self)
        self.colors_table.setHorizontalHeaderLabels(["ID (0x...) or message name", "Color"])
        self.colors_table.horizontalHeader().setStretchLastSection(True)
        self.colors_table.verticalHeader().setVisible(False)
        self.colors_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.colors_table.cellDoubleClicked.connect(self._pick_color_for_row)
        for key, color in settings.colors.items():
            self.add_color(key, color)
        add = QPushButton("Add...", self)
        remove = QPushButton("Remove", self)
        add.clicked.connect(self._add_color_clicked)
        remove.clicked.connect(lambda: self.colors_table.removeRow(self.colors_table.currentRow()))
        color_buttons = QVBoxLayout()
        color_buttons.addWidget(add)
        color_buttons.addWidget(remove)
        color_buttons.addStretch(1)
        colors_box = QGroupBox("Message colors", self)
        colors_row = QHBoxLayout(colors_box)
        colors_row.addWidget(self.colors_table, 1)
        colors_row.addLayout(color_buttons)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(columns_box)
        layout.addWidget(buffer_box)
        layout.addWidget(colors_box)
        layout.addWidget(buttons)
        self.resize(460, 560)

    # --- edits (the widgets call these) ---------------------------------------------
    def set_column_visible(self, name: str, visible: bool) -> None:
        item = self._column_item(name)
        if item is not None:
            item.setCheckState(Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked)

    def move_column(self, name: str, delta: int) -> None:
        item = self._column_item(name)
        if item is None:
            return
        row = self.columns_list.row(item)
        target = row + delta
        if 0 <= target < self.columns_list.count():
            self.columns_list.insertItem(target, self.columns_list.takeItem(row))
            self.columns_list.setCurrentRow(target)

    def add_color(self, key: str, color: str) -> None:
        key = color_key(key)
        if not key:
            return
        for r in range(self.colors_table.rowCount()):
            if self.colors_table.item(r, 0).text() == key:
                self._set_color_cell(r, color)
                return
        r = self.colors_table.rowCount()
        self.colors_table.insertRow(r)
        self.colors_table.setItem(r, 0, QTableWidgetItem(key))
        self._set_color_cell(r, color)

    def result_settings(self) -> MessageWindowSettings:
        result = copy.deepcopy(self._settings)
        items = [self.columns_list.item(i) for i in range(self.columns_list.count())]
        result.columns = [item.text() for item in items]
        result.hidden_columns = [item.text() for item in items if item.checkState() != Qt.CheckState.Checked]
        result.buffer_size = self.buffer_spin.value()
        result.colors = {self.colors_table.item(r, 0).text(): self.colors_table.item(r, 1).text()
                         for r in range(self.colors_table.rowCount())}
        return result

    def accept(self) -> None:
        if len(self.result_settings().hidden_columns) == self.columns_list.count():
            QMessageBox.warning(self, "Configure Message Window", "Show at least one column.")
            return
        super().accept()

    # --- internals ------------------------------------------------------------------
    def _column_item(self, name: str) -> QListWidgetItem | None:
        matches = self.columns_list.findItems(name, Qt.MatchFlag.MatchExactly)
        return matches[0] if matches else None

    def _move_selected(self, delta: int) -> None:
        item = self.columns_list.currentItem()
        if item is not None:
            self.move_column(item.text(), delta)

    def _set_color_cell(self, row: int, color: str) -> None:
        cell = QTableWidgetItem(QColor(color).name())
        cell.setBackground(QColor(color))
        self.colors_table.setItem(row, 1, cell)

    def _add_color_clicked(self) -> None:
        key, ok = QInputDialog.getText(self, "Message color", "ID (0x...) or DBC message name:")
        if not ok or not key.strip():
            return
        color = QColorDialog.getColor(parent=self)
        if color.isValid():
            self.add_color(key, color.name())

    def _pick_color_for_row(self, row: int, column: int) -> None:
        current = QColor(self.colors_table.item(row, 1).text())
        color = QColorDialog.getColor(current, self)
        if color.isValid():
            self._set_color_cell(row, color.name())
