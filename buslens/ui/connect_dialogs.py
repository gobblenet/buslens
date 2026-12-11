"""Device selection and channel configuration dialogs, including the bitrate finder."""

import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from buslens.bus.bitrate_finder import find_bitrate
from buslens.bus.driver import Driver, ListenOnlyUnavailable, format_bitrate
from buslens.bus.frame import DeviceInfo

# Extra keyword arguments for find_bitrate (empty: use its defaults).
DEFAULT_FINDER_KWARGS: dict = {}
TOP_BITRATES = (500_000, 250_000)
JOIN_TIMEOUT_S = 3.0

NO_TRAFFIC = "No traffic seen. Is the ignition on and the adapter on the right pins?"
NO_CLEAN_RATE = ("Traffic seen, but no bitrate decoded cleanly. "
                 "Check the wiring (CAN-H and CAN-L swapped?) and termination.")
LEGACY_DETECT_REFUSED = ("This CANable's firmware can't confirm listen-only mode, so Detect "
                         "can't run safely. Set the bitrate by hand, or update it to CANable 2.5 firmware.")
CANCELLED = "Cancelled."


class DeviceDialog(QDialog):
    """Pick one CANable from those found on USB."""

    def __init__(self, devices: list[DeviceInfo], parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Select CANable")
        self._devices = list(devices)
        self.table = QTableWidget(len(self._devices), 3, self)
        self.table.setHorizontalHeaderLabels(["Port", "Firmware", "Serial"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        for row, dev in enumerate(self._devices):
            for col, text in enumerate((dev.port, dev.firmware, dev.serial_number)):
                item = QTableWidgetItem(text)
                if not dev.bitrates:  # in use by another program, or not answering: can't be used
                    item.setFlags(Qt.ItemFlag.NoItemFlags)
                self.table.setItem(row, col, item)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self._ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.table.itemSelectionChanged.connect(self._update_ok)
        self.table.cellDoubleClicked.connect(lambda row, col: self.accept())
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("CANable adapters found:"))
        layout.addWidget(self.table)
        if any(not dev.bitrates for dev in self._devices):
            layout.addWidget(QLabel("Greyed-out adapters are in use by another program or not responding.\n"
                                    "Close the other program, then open Driver Selection again."))
        layout.addWidget(buttons)
        self.resize(520, 240)
        if len(self._devices) == 1 and self._devices[0].bitrates:
            self.table.selectRow(0)
        self._update_ok()

    def selected(self) -> DeviceInfo | None:
        rows = self.table.selectionModel().selectedRows()
        device = self._devices[rows[0].row()] if rows else None
        return device if device is not None and device.bitrates else None

    def _update_ok(self) -> None:
        self._ok.setEnabled(self.selected() is not None)


class ChannelConfigDialog(QDialog):
    """Bitrate, listen-only and the Detect (bitrate finder) button for one channel."""

    detect_finished = Signal(object)
    _progress = Signal(int, str)
    _worker_done = Signal()

    def __init__(self, driver: Driver, device: DeviceInfo, bitrate: int, listen_only: bool,
                 connected: bool, finder_kwargs: dict | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Channel Configuration")
        self._driver = driver
        self._device = device
        self._finder_kwargs = dict(DEFAULT_FINDER_KWARGS if finder_kwargs is None else finder_kwargs)
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._result: tuple[int | None, str | None] | None = None
        self._summary = ""
        self._initial_bitrate = bitrate

        self.bitrate_combo = QComboBox(self)
        for rate in self._ordered_rates(device.bitrates):
            self.bitrate_combo.addItem(format_bitrate(rate), rate)
        self.set_bitrate(bitrate)
        self.listen_only_box = QCheckBox("Listen-only (never transmits, not even ACKs)", self)
        self.listen_only_box.setChecked(listen_only)
        self.detect_button = QPushButton("Detect", self)
        self.detect_button.setToolTip("Find the bus bitrate by listening silently at each rate")
        self.detect_button.clicked.connect(self._on_detect_clicked)
        self.progress_list = QListWidget(self)

        form = QFormLayout()
        form.addRow("Device:", QLabel(f"{device.firmware} {device.port}".strip(), self))
        rate_row = QHBoxLayout()
        rate_row.addWidget(self.bitrate_combo, 1)
        rate_row.addWidget(self.detect_button)
        form.addRow("Bitrate:", rate_row)
        form.addRow("", self.listen_only_box)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        if not device.bitrates:
            self.detect_button.setEnabled(False)
        if connected:
            layout.addWidget(QLabel("Disconnect to change these settings.", self))
            for widget in (self.bitrate_combo, self.listen_only_box, self.detect_button):
                widget.setEnabled(False)
        layout.addWidget(self.progress_list)
        layout.addWidget(buttons)
        self.resize(420, 320)

        self._progress.connect(self._on_progress)
        self._worker_done.connect(self._on_worker_done)

    # --- values ----------------------------------------------------------------
    @staticmethod
    def _ordered_rates(supported) -> list[int]:
        supported = set(supported)
        top = [r for r in TOP_BITRATES if r in supported]
        return top + sorted(supported - set(top), reverse=True)

    def bitrate(self) -> int:
        rate = self.bitrate_combo.currentData()
        return rate if rate is not None else self._initial_bitrate

    def bitrate_values(self) -> list[int]:
        return [self.bitrate_combo.itemData(i) for i in range(self.bitrate_combo.count())]

    def set_bitrate(self, rate: int) -> None:
        index = self.bitrate_combo.findData(rate)
        self.bitrate_combo.setCurrentIndex(index if index >= 0 else 0)

    def listen_only(self) -> bool:
        return self.listen_only_box.isChecked()

    def detect_log(self) -> list[str]:
        return [self.progress_list.item(i).text() for i in range(self.progress_list.count())]

    def detect_summary(self) -> str:
        """The last Detect result as a short phrase for the trace window."""
        return self._summary

    # --- detect ----------------------------------------------------------------
    def start_detect(self) -> None:
        if self._thread is not None:
            return
        self.progress_list.clear()
        self._cancel.clear()
        self._result = None
        self._summary = ""
        self.detect_button.setText("Stop")
        self._thread = threading.Thread(target=self._run_finder, name="bitrate-finder", daemon=True)
        self._thread.start()

    def cancel_detect(self) -> None:
        self._cancel.set()

    def done(self, result: int) -> None:
        if self._thread is not None:
            self._cancel.set()
            self._thread.join(JOIN_TIMEOUT_S)
            self._on_worker_done()
        super().done(result)

    def _on_detect_clicked(self) -> None:
        if self._thread is None:
            self.start_detect()
        else:
            self.cancel_detect()

    def _run_finder(self) -> None:
        error: str | None = None
        rate: int | None = None
        try:
            rate = find_bitrate(self._driver, self._device, cancel=self._cancel,
                                progress=self._emit_progress, **self._finder_kwargs)
        except ListenOnlyUnavailable:
            error = LEGACY_DETECT_REFUSED
        except Exception as e:  # noqa: BLE001 - any failure must end the search, not hang the dialog
            error = f"Detect stopped: {e}"
        self._result = (rate, error)
        try:
            self._worker_done.emit()
        except RuntimeError:
            pass  # dialog already destroyed

    def _emit_progress(self, rate: int, outcome: str) -> None:
        try:
            self._progress.emit(rate, outcome)
        except RuntimeError:
            pass

    def _on_progress(self, rate: int, outcome: str) -> None:
        line = f"{format_bitrate(rate)}: {outcome}"
        last = self.progress_list.item(self.progress_list.count() - 1)
        if outcome != "trying" and last is not None and last.text() == f"{format_bitrate(rate)}: trying":
            last.setText(line)
        else:
            self.progress_list.addItem(line)

    def _on_worker_done(self) -> None:
        thread, self._thread = self._thread, None
        if thread is None:
            return
        thread.join(JOIN_TIMEOUT_S)
        rate, error = self._result if self._result is not None else (None, None)
        if error is not None:
            message, self._summary = error, error
        elif rate is not None:
            self.set_bitrate(rate)
            message, self._summary = None, f"found {format_bitrate(rate)}"
        elif self._cancel.is_set():
            message, self._summary = CANCELLED, "cancelled"
        elif any(line.endswith(": errors") for line in self.detect_log()):
            message, self._summary = NO_CLEAN_RATE, "no clean bitrate found"
        else:
            message, self._summary = NO_TRAFFIC, "no traffic seen"
        if message:
            self.progress_list.addItem(message)
        self.progress_list.scrollToBottom()
        self.detect_button.setText("Detect")
        self.detect_finished.emit(rate)
