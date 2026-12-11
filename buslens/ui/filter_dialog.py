"""Filters > Configure: named Pass/Stop filters, applied separately to the Message Window and Logging."""

import copy
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from buslens.db.database import Database
from buslens.filters.model import AppliedFilters, FilterEntry, NamedFilter

FILTER_TYPES = [("pass", "Pass"), ("stop", "Stop")]
ID_TYPES = [("std", "Std"), ("ext", "Ext"), ("all", "All")]
MSG_TYPES = [("data", "Data"), ("rtr", "RTR"), ("all", "All")]
DIRECTIONS = [("rx", "Rx"), ("tx", "Tx"), ("all", "All")]
CHANNELS = [(None, "All"), (1, "1")]
MAX_ID = 0x1FFFFFFF

F_NAME, F_TYPE, F_ENABLED, F_MSGWND, F_LOG = range(5)
E_MESSAGE, E_FROM, E_TO, E_ID_TYPE, E_MSG_TYPE, E_DIRECTION, E_CHANNEL = range(7)


@dataclass
class _FilterRow:
    filter: NamedFilter
    in_display: bool
    in_log: bool


def _checked(on: bool) -> Qt.CheckState:
    return Qt.CheckState.Checked if on else Qt.CheckState.Unchecked


def _combo(choices, current, on_change) -> QComboBox:
    combo = QComboBox()
    for value, label in choices:
        combo.addItem(label, value)
    combo.setCurrentIndex(max(0, combo.findData(current)))
    combo.currentIndexChanged.connect(lambda _i: on_change(combo.currentData()))
    return combo


def _parse_id(text: str) -> int | None:
    try:
        value = int(text.strip(), 16)
    except ValueError:
        return None
    return value if 0 <= value <= MAX_ID else None


class FilterConfigDialog(QDialog):
    def __init__(self, library: list[NamedFilter], display: AppliedFilters, log: AppliedFilters,
                 db: Database, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Configure Filters")
        self._db = db
        self._display_enabled = display.enabled
        self._log_enabled = log.enabled
        self._rows = [_FilterRow(f, f.name in display.filter_names, f.name in log.filter_names)
                      for f in copy.deepcopy(library)]
        self._loading = False

        self.filters_table = QTableWidget(0, 5, self)
        self.filters_table.setHorizontalHeaderLabels(["Name", "Type", "Enabled", "Message Window", "Logging"])
        self.filters_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.filters_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.filters_table.verticalHeader().setVisible(False)
        self.filters_table.itemChanged.connect(self._on_filter_item_changed)
        self.filters_table.currentCellChanged.connect(lambda row, *_: self._show_entries(row))

        self.entries_table = QTableWidget(0, 7, self)
        self.entries_table.setHorizontalHeaderLabels(
            ["Message", "From", "To", "ID Type", "Msg Type", "Direction", "Channel"])
        self.entries_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.entries_table.verticalHeader().setVisible(False)
        self.entries_table.itemChanged.connect(self._on_entry_item_changed)

        add_filter = QPushButton("Add", self)
        remove_filter = QPushButton("Remove", self)
        add_filter.clicked.connect(lambda: self.add_filter())
        remove_filter.clicked.connect(lambda: self.remove_filter(self.filters_table.currentRow()))
        add_entry = QPushButton("Add ID range", self)
        add_from_db = QPushButton("Add from database...", self)
        remove_entry = QPushButton("Remove", self)
        add_entry.clicked.connect(lambda: self.add_entry())
        add_from_db.clicked.connect(self._add_from_database_clicked)
        remove_entry.clicked.connect(lambda: self.remove_entry(self.entries_table.currentRow()))
        add_from_db.setEnabled(bool(db.messages()))

        left = QGroupBox("Filters", self)
        left_box = QVBoxLayout(left)
        left_box.addWidget(self.filters_table)
        left_buttons = QHBoxLayout()
        left_buttons.addWidget(add_filter)
        left_buttons.addWidget(remove_filter)
        left_buttons.addStretch(1)
        left_box.addLayout(left_buttons)
        right = QGroupBox("Entries of the selected filter", self)
        right_box = QVBoxLayout(right)
        right_box.addWidget(self.entries_table)
        right_buttons = QHBoxLayout()
        right_buttons.addWidget(add_entry)
        right_buttons.addWidget(add_from_db)
        right_buttons.addWidget(remove_entry)
        right_buttons.addStretch(1)
        right_box.addLayout(right_buttons)
        panes = QHBoxLayout()
        panes.addWidget(left, 2)
        panes.addWidget(right, 3)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(panes)
        layout.addWidget(buttons)
        self.resize(1050, 420)

        for r in self._rows:
            self._append_filter_row(r)
        if self._rows:
            self.select_filter(0)

    # --- filters ----------------------------------------------------------------------
    def add_filter(self, name: str | None = None, filter_type: str = "pass") -> int:
        name = self._unique_name(name or "Filter")
        row = _FilterRow(NamedFilter(name, filter_type, []), False, False)
        self._rows.append(row)
        self._append_filter_row(row)
        index = len(self._rows) - 1
        self.select_filter(index)
        return index

    def remove_filter(self, row: int) -> None:
        if 0 <= row < len(self._rows):
            del self._rows[row]
            self.filters_table.removeRow(row)
            self._show_entries(self.filters_table.currentRow())

    def rename_filter(self, row: int, name: str) -> bool:
        name = name.strip()
        taken = {r.filter.name for i, r in enumerate(self._rows) if i != row}
        ok = bool(name) and name not in taken
        if ok:
            self._rows[row].filter.name = name
        self._loading = True
        self.filters_table.item(row, F_NAME).setText(self._rows[row].filter.name)
        self._loading = False
        return ok

    def set_filter_applied(self, row: int, display: bool | None = None, log: bool | None = None) -> None:
        r = self._rows[row]
        self._loading = True
        if display is not None:
            r.in_display = display
            self.filters_table.item(row, F_MSGWND).setCheckState(_checked(display))
        if log is not None:
            r.in_log = log
            self.filters_table.item(row, F_LOG).setCheckState(_checked(log))
        self._loading = False

    def select_filter(self, row: int) -> None:
        self.filters_table.setCurrentCell(row, F_NAME)
        self._show_entries(row)

    # --- entries ------------------------------------------------------------------------
    def add_entry(self, entry: FilterEntry | None = None) -> bool:
        f = self._current_filter()
        if f is None:
            return False
        f.entries.append(entry or FilterEntry(0, 0))
        self._show_entries(self.filters_table.currentRow())
        self.entries_table.setCurrentCell(len(f.entries) - 1, E_FROM)
        return True

    def add_entry_from_database(self, message_name: str) -> bool:
        message = next((m for m in self._db.messages() if m.name == message_name), None)
        if message is None:
            return False
        id_type = "ext" if message.is_extended_frame else "std"
        return self.add_entry(FilterEntry(message.frame_id, message.frame_id, id_type, message_name=message.name,
                                          pgn=self._db.pgn_for(message)))

    def remove_entry(self, row: int) -> None:
        f = self._current_filter()
        if f is not None and 0 <= row < len(f.entries):
            del f.entries[row]
            self._show_entries(self.filters_table.currentRow())

    # --- result -----------------------------------------------------------------------
    def result_filters(self) -> tuple[list[NamedFilter], AppliedFilters, AppliedFilters]:
        library = copy.deepcopy([r.filter for r in self._rows])
        display = AppliedFilters([r.filter.name for r in self._rows if r.in_display], self._display_enabled)
        log = AppliedFilters([r.filter.name for r in self._rows if r.in_log], self._log_enabled)
        return library, display, log

    # --- internals ----------------------------------------------------------------------
    def _unique_name(self, base: str) -> str:
        taken = {r.filter.name for r in self._rows}
        if base not in taken and base != "Filter":
            return base
        n = 1
        while f"{base} {n}" in taken:
            n += 1
        return f"{base} {n}"

    def _current_filter(self) -> NamedFilter | None:
        row = self.filters_table.currentRow()
        return self._rows[row].filter if 0 <= row < len(self._rows) else None

    def _append_filter_row(self, r: _FilterRow) -> None:
        self._loading = True
        row = self.filters_table.rowCount()
        self.filters_table.insertRow(row)
        self.filters_table.setItem(row, F_NAME, QTableWidgetItem(r.filter.name))
        self.filters_table.setCellWidget(
            row, F_TYPE, _combo(FILTER_TYPES, r.filter.filter_type, lambda v: setattr(r.filter, "filter_type", v)))
        for column, on in ((F_ENABLED, r.filter.enabled), (F_MSGWND, r.in_display), (F_LOG, r.in_log)):
            item = QTableWidgetItem()
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(_checked(on))
            self.filters_table.setItem(row, column, item)
        self._loading = False

    def _on_filter_item_changed(self, item: QTableWidgetItem) -> None:
        if self._loading:
            return
        row = item.row()
        r = self._rows[row]
        on = item.checkState() == Qt.CheckState.Checked
        if item.column() == F_NAME:
            self.rename_filter(row, item.text())
        elif item.column() == F_ENABLED:
            r.filter.enabled = on
        elif item.column() == F_MSGWND:
            r.in_display = on
        elif item.column() == F_LOG:
            r.in_log = on

    def _show_entries(self, row: int) -> None:
        self._loading = True
        self.entries_table.setRowCount(0)
        entries = self._rows[row].filter.entries if 0 <= row < len(self._rows) else []
        for i, entry in enumerate(entries):
            self.entries_table.insertRow(i)
            message = QTableWidgetItem(self._message_text(entry))
            message.setFlags(message.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.entries_table.setItem(i, E_MESSAGE, message)
            self.entries_table.setItem(i, E_FROM, QTableWidgetItem(f"0x{entry.id_from:X}"))
            self.entries_table.setItem(i, E_TO, QTableWidgetItem(f"0x{entry.id_to:X}"))
            for column, choices, attr in ((E_ID_TYPE, ID_TYPES, "id_type"), (E_MSG_TYPE, MSG_TYPES, "msg_type"),
                                          (E_DIRECTION, DIRECTIONS, "direction"), (E_CHANNEL, CHANNELS, "channel")):
                self.entries_table.setCellWidget(
                    i, column, _combo(choices, getattr(entry, attr), lambda v, e=entry, a=attr: setattr(e, a, v)))
        self._loading = False

    def _on_entry_item_changed(self, item: QTableWidgetItem) -> None:
        f = self._current_filter()
        if self._loading or f is None or item.column() not in (E_FROM, E_TO) or item.row() >= len(f.entries):
            return
        entry = f.entries[item.row()]
        value = _parse_id(item.text())
        if value is not None:
            if item.column() == E_FROM:
                entry.id_from = value
                entry.id_to = max(entry.id_to, value)
            else:
                entry.id_to = value
                entry.id_from = min(entry.id_from, value)
            entry.message_name = None  # an edited range is no longer the DBC message
            entry.pgn = None
        row = item.row()
        self._loading = True  # update this row in place: rebuilding would delete the sender
        self.entries_table.item(row, E_MESSAGE).setText(self._message_text(entry))
        self.entries_table.item(row, E_FROM).setText(f"0x{entry.id_from:X}")
        self.entries_table.item(row, E_TO).setText(f"0x{entry.id_to:X}")
        self._loading = False

    @staticmethod
    def _message_text(entry: FilterEntry) -> str:
        if entry.pgn is not None:
            return f"{entry.message_name or ''} (PGN 0x{entry.pgn:04X}, any source)".strip()
        return entry.message_name or ""

    def _add_from_database_clicked(self) -> None:
        if self._current_filter() is None:
            QMessageBox.information(self, "Configure Filters", "Add or select a filter first.")
            return
        names = sorted(m.name for m in self._db.messages())
        name, ok = QInputDialog.getItem(self, "Add from database", "Message:", names, 0, False)
        if ok and name:
            self.add_entry_from_database(name)
