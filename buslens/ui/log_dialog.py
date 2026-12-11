"""Logging > Configure: file, time mode, number base, append, channel and start/stop triggers."""

from pathlib import Path

from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from buslens.logfile.writer import LogConfig
from buslens.timefmt import TimeMode

TIME_MODES = [(TimeMode.SYSTEM, "System"), (TimeMode.ABSOLUTE, "Absolute"), (TimeMode.RELATIVE, "Relative")]
CHANNELS = [(None, "All"), (1, "1")]
MAX_ID = 0x1FFFFFFF


def default_log_path() -> str:
    return str(Path.home() / "Documents" / "BusLens.log")


def parse_trigger(text: str) -> int | None:
    """Hex CAN ID ('0x123' or '123'); empty means no trigger. Raises ValueError otherwise."""
    text = text.strip()
    if not text:
        return None
    value = int(text, 16)
    if not 0 <= value <= MAX_ID:
        raise ValueError(text)
    return value


class LogConfigDialog(QDialog):
    def __init__(self, config: LogConfig, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Configure Logging")
        self._config = config

        self.path_edit = QLineEdit(config.path or default_log_path(), self)
        browse = QPushButton("Browse...", self)
        browse.clicked.connect(self._browse)
        path_row = QHBoxLayout()
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(browse)

        self.time_combo = QComboBox(self)
        for mode, label in TIME_MODES:
            self.time_combo.addItem(label, mode)
        self.time_combo.setCurrentIndex(self.time_combo.findData(config.time_mode))

        self.hex_radio = QRadioButton("Hex", self)
        self.dec_radio = QRadioButton("Dec", self)
        (self.hex_radio if config.hex_mode else self.dec_radio).setChecked(True)
        self.overwrite_radio = QRadioButton("Overwrite", self)
        self.append_radio = QRadioButton("Append", self)
        (self.append_radio if config.append else self.overwrite_radio).setChecked(True)
        base_row = self._radio_row(self.hex_radio, self.dec_radio)
        mode_row = self._radio_row(self.overwrite_radio, self.append_radio)

        self.channel_combo = QComboBox(self)
        for value, label in CHANNELS:
            self.channel_combo.addItem(label, value)
        self.channel_combo.setCurrentIndex(max(0, self.channel_combo.findData(config.channel)))

        self.start_edit = QLineEdit(self._id_text(config.start_trigger_id), self)
        self.stop_edit = QLineEdit(self._id_text(config.stop_trigger_id), self)
        for edit in (self.start_edit, self.stop_edit):
            edit.setPlaceholderText("none (hex ID, e.g. 0x123)")

        form = QFormLayout()
        form.addRow("Log file:", path_row)
        form.addRow("Time mode:", self.time_combo)
        form.addRow("Numbers:", base_row)
        form.addRow("Existing file:", mode_row)
        form.addRow("Channel:", self.channel_combo)
        form.addRow("Start when ID seen:", self.start_edit)
        form.addRow("Stop when ID seen:", self.stop_edit)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)
        self.resize(520, 300)

    def result_config(self) -> LogConfig:
        """The edited settings; the applied log filters carry over unchanged. Raises ValueError on a bad field."""
        path = self.path_edit.text().strip()
        if not path:
            raise ValueError("Choose a log file.")
        try:
            start = parse_trigger(self.start_edit.text())
            stop = parse_trigger(self.stop_edit.text())
        except ValueError:
            raise ValueError("Trigger IDs must be hex CAN IDs, such as 0x123 or 18FEF100.") from None
        return LogConfig(path=path, time_mode=self.time_combo.currentData(), hex_mode=self.hex_radio.isChecked(),
                         append=self.append_radio.isChecked(), channel=self.channel_combo.currentData(),
                         start_trigger_id=start, stop_trigger_id=stop, filters=self._config.filters)

    def accept(self) -> None:
        try:
            self.result_config()
        except ValueError as e:
            QMessageBox.warning(self, "Configure Logging", str(e))
            return
        super().accept()

    def _browse(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Log file", self.path_edit.text(), "Log files (*.log)")
        if path:
            self.path_edit.setText(str(Path(path)))

    def _radio_row(self, *radios: QRadioButton) -> QHBoxLayout:
        group = QButtonGroup(self)
        row = QHBoxLayout()
        for radio in radios:
            group.addButton(radio)
            row.addWidget(radio)
        row.addStretch(1)
        return row

    @staticmethod
    def _id_text(value: int | None) -> str:
        return "" if value is None else f"0x{value:X}"
