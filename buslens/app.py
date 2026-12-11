"""AppController: the state and behaviour behind the main window."""

import queue
from datetime import datetime
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QActionGroup, QCursor
from PySide6.QtWidgets import QDialog, QMenu, QMessageBox

from buslens.bus.driver import Driver, DriverError, format_bitrate
from buslens.bus.frame import BusErrorEvent, BusState, CanFrame, DeviceInfo
from buslens.bus.reader import BusReader, ReaderStopped, TraceNote
from buslens.logfile.format import LogHeaderInfo
from buslens.logfile.writer import LogError, LogWriter
from buslens.ui.connect_dialogs import ChannelConfigDialog, DeviceDialog
from buslens.ui.main_window import MainWindow
from buslens.workspace import Workspace

DRAIN_INTERVAL_MS = 50
DRIVER_CHOICES = [("simulation", "Simulation"), ("canable", "CANable")]
NO_CANABLE_FOUND = "No CANable found. Plug it in and try again."
NO_CANABLE_SELECTED = "No CANable selected. Choose one under Driver Selection first."
BUS_STATE_LABELS = {
    BusState.ACTIVE: "Active",
    BusState.WARNING: "Warning",
    BusState.PASSIVE: "Passive",
    BusState.BUS_OFF: "Bus Off",
}


class AppController(QObject):
    _log_failed = Signal(str)

    def __init__(self, window: MainWindow, drivers: dict[str, Driver], workspace: Workspace,
                 workspace_path: str | None = None, now: Callable[[], datetime] = datetime.now):
        super().__init__(window)
        self.window = window
        self.drivers = drivers
        self.workspace = workspace
        self.workspace_path = workspace_path
        self.current_device: DeviceInfo | None = None
        self._now = now
        self._queue: queue.SimpleQueue = queue.SimpleQueue()
        self._reader: BusReader | None = None
        self._driver: Driver | None = None
        self._log_writer: LogWriter | None = None
        self._start_wall = now()
        self._bus_state: BusState | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(DRAIN_INTERVAL_MS)
        self._timer.timeout.connect(self.drain)
        self._log_failed.connect(self._on_log_failed)
        self.driver_menu = self._build_driver_menu()
        self._wire_actions()
        self._apply_view_settings()

    # --- public API ---------------------------------------------------------
    @property
    def is_connected(self) -> bool:
        return self._reader is not None

    def select_driver(self, name: str, device: DeviceInfo | None = None) -> None:
        self.workspace.driver = name
        self.current_device = device
        if device is not None:
            self.workspace.device_serial = device.serial_number

    def connect(self) -> bool:
        if self.is_connected:
            return True
        action = self.window.ribbon.actions["can.connect"]
        driver = self.drivers.get(self.workspace.driver)
        device = self._resolve_device(driver) if driver is not None else None
        if driver is None or device is None:
            self.window.trace.append(NO_CANABLE_SELECTED if self.workspace.driver == "canable"
                                     else f"No device for driver '{self.workspace.driver}'")
            action.setChecked(False)
            return False
        ws = self.workspace
        try:
            driver.open(device, ws.bitrate, ws.listen_only)
        except DriverError as e:
            self.window.trace.append(f"Connect failed: {e}")
            action.setChecked(False)
            QMessageBox.warning(self.window, "Connect", str(e))
            return False
        self._driver = driver
        self.current_device = device
        self._start_wall = self._now()
        self._bus_state = None
        self._reader = BusReader(driver, self._queue)
        if ws.logging_enabled:
            self._start_logging()
        self._reader.start()
        self._timer.start()
        action.setChecked(True)
        self._set_hardware_actions_enabled(False)
        self.window.bus_label.setText("Bus: Online")
        mode = "listen-only" if ws.listen_only else "normal mode"
        self.window.trace.append(f"Connected to {driver.description} at {format_bitrate(ws.bitrate)}, {mode}")
        return True

    def disconnect(self) -> None:
        reader, self._reader = self._reader, None
        if reader is None:
            return
        reader.stop()
        self._stop_logging()
        self._timer.stop()
        self.drain()
        self._set_offline()
        self.window.trace.append("Disconnected")

    def open_driver_selection(self, name: str) -> None:
        driver = self.drivers.get(name)
        if driver is None or self.is_connected:
            return
        if name == "canable":
            devices = driver.list_devices()
            if not devices:
                self.window.trace.append("No CANable found")
                QMessageBox.information(self.window, "Driver Selection", NO_CANABLE_FOUND)
                return
            dialog = DeviceDialog(devices, self.window)
            try:
                if dialog.exec() != QDialog.DialogCode.Accepted or dialog.selected() is None:
                    return
                device = dialog.selected()
            finally:
                dialog.deleteLater()
            self.select_driver(name, device)
            self.window.trace.append(f"Driver selected: CANable on {device.port} ({device.firmware})")
        else:
            devices = driver.list_devices()
            self.select_driver(name, devices[0] if devices else None)
            self.window.trace.append(f"Driver selected: {dict(DRIVER_CHOICES).get(name, name)}")
        self._sync_driver_menu()

    def open_channel_config(self) -> None:
        driver = self.drivers.get(self.workspace.driver)
        device = self._resolve_device(driver) if driver is not None else None
        if driver is None or device is None:
            message = NO_CANABLE_SELECTED if self.workspace.driver == "canable" \
                else f"No device for driver '{self.workspace.driver}'"
            self.window.trace.append(message)
            QMessageBox.information(self.window, "Channel Configuration", message)
            return
        ws = self.workspace
        dialog = ChannelConfigDialog(driver, device, ws.bitrate, ws.listen_only,
                                     connected=self.is_connected, parent=self.window)
        dialog.detect_finished.connect(
            lambda rate: self.window.trace.append(f"Bitrate finder: {dialog.detect_summary()}"))
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            if accepted and not self.is_connected:
                ws.bitrate = dialog.bitrate()
                ws.listen_only = dialog.listen_only()
                self.current_device = device
                mode = "listen-only" if ws.listen_only else "normal mode"
                self.window.trace.append(f"Channel 1: {format_bitrate(ws.bitrate)}, {mode}")
        finally:
            dialog.deleteLater()

    def drain(self) -> None:
        batch: list[CanFrame | BusErrorEvent] = []
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if isinstance(item, CanFrame):
                if self._bus_state is None:
                    self._bus_state = BusState.ACTIVE
                    self.window.bus_label.setText("Bus: Active Tx 0 Rx 0")
                batch.append(item)
            elif isinstance(item, BusErrorEvent):
                self._on_bus_error(item)
                batch.append(item)
            elif isinstance(item, TraceNote):
                self.window.trace.append(item.text)
            elif isinstance(item, ReaderStopped) and item.reason:
                self._on_reader_failed(item.reason)
        if batch:
            self._display_items(batch)

    # --- hooks for the measurement windows (Task 14) ----------------------
    def _display_items(self, items: list[CanFrame | BusErrorEvent]) -> None:
        pass

    def _database_paths(self) -> list[str]:
        return list(self.workspace.databases)

    # --- internals -----------------------------------------------------------
    def _resolve_device(self, driver: Driver) -> DeviceInfo | None:
        if self.current_device is not None and self.current_device.driver == self.workspace.driver:
            return self.current_device
        devices = driver.list_devices()
        for device in devices:
            if self.workspace.device_serial and device.serial_number == self.workspace.device_serial:
                return device
        if self.workspace.driver == "simulation" and devices:
            return devices[0]
        return None

    def _on_bus_error(self, event: BusErrorEvent) -> None:
        self.window.bus_label.setText(
            f"Bus: {BUS_STATE_LABELS[event.state]} Tx {event.tx_errors} Rx {event.rx_errors}")
        if event.state != self._bus_state:
            self._bus_state = event.state
            self.window.trace.append(f"Bus state: {event.describe()}")

    def _on_reader_failed(self, reason: str) -> None:
        reader, self._reader = self._reader, None
        if reader is not None:
            reader.stop()
        self._stop_logging()
        self._timer.stop()
        self._set_offline()
        self.window.trace.append(f"Disconnected: {reason}")

    def _set_offline(self) -> None:
        self._bus_state = None
        self.window.bus_label.setText("Bus: Offline")
        self.window.ribbon.actions["can.connect"].setChecked(False)
        self._set_hardware_actions_enabled(True)

    def _set_hardware_actions_enabled(self, enabled: bool) -> None:
        # As in BUSMASTER: no driver or channel changes while connected.
        for key in ("can.driver_selection", "can.channel_config"):
            self.window.ribbon.actions[key].setEnabled(enabled)

    def _build_driver_menu(self) -> QMenu:
        menu = QMenu(self.window)
        group = QActionGroup(menu)
        group.setExclusive(True)
        for name, label in DRIVER_CHOICES:
            item = menu.addAction(label)
            item.setCheckable(True)
            item.setData(name)
            group.addAction(item)
            item.triggered.connect(lambda checked=False, n=name: self.open_driver_selection(n))
        self._driver_menu_group = group
        menu.aboutToShow.connect(self._sync_driver_menu)
        return menu

    def _sync_driver_menu(self) -> None:
        for item in self.driver_menu.actions():
            item.setChecked(item.data() == self.workspace.driver)

    def _show_driver_menu(self) -> None:
        self._sync_driver_menu()
        self.driver_menu.exec(QCursor.pos())

    def _start_logging(self) -> None:
        ws = self.workspace
        header = LogHeaderInfo(ws.log.hex_mode, ws.log.time_mode,
                               [(1, self._driver.description, ws.bitrate)], self._database_paths())
        writer = LogWriter(ws.log, header, self._start_wall, ws.filters, self._log_failed.emit, now=self._now)
        try:
            writer.start()
        except LogError as e:
            self.window.trace.append(str(e))
            self._logging_turned_off()
            return
        self._log_writer = writer
        if self._reader is not None:
            self._reader.set_log_sink(writer.submit)

    def _stop_logging(self) -> None:
        writer, self._log_writer = self._log_writer, None
        if self._reader is not None:
            self._reader.set_log_sink(None)
        if writer is not None:
            writer.stop()

    def _on_log_failed(self, message: str) -> None:
        self.window.trace.append(message)
        self._stop_logging()
        self._logging_turned_off()

    def _logging_turned_off(self) -> None:
        self.workspace.logging_enabled = False

    def _wire_actions(self) -> None:
        a = self.window.ribbon.actions
        a["can.connect"].triggered.connect(lambda checked: self.connect() if checked else self.disconnect())
        a["can.driver_selection"].triggered.connect(lambda checked=False: self._show_driver_menu())
        a["can.channel_config"].triggered.connect(lambda checked=False: self.open_channel_config())
        a["view.trace"].triggered.connect(self._set_trace_visible)
        a["view.status"].triggered.connect(self._set_status_visible)
        a["view.hex"].triggered.connect(self._set_hex_mode)
        a["view.cascade"].triggered.connect(self.window.mdi.cascadeSubWindows)
        a["view.tile_v"].triggered.connect(self.window.tile_vertically)
        a["view.tile_h"].triggered.connect(self.window.tile_horizontally)
        a["view.arrange"].triggered.connect(self.window.arrange_icons)
        a["help.about"].triggered.connect(self._about)

    def _apply_view_settings(self) -> None:
        a = self.window.ribbon.actions
        ws = self.workspace
        a["view.trace"].setChecked(ws.show_trace)
        self.window.trace.setVisible(ws.show_trace)
        a["view.status"].setChecked(ws.show_status)
        self.window.statusBar().setVisible(ws.show_status)
        a["view.hex"].setChecked(ws.hex_mode)
        self._sync_driver_menu()

    def _set_trace_visible(self, visible: bool) -> None:
        self.workspace.show_trace = visible
        self.window.trace.setVisible(visible)

    def _set_status_visible(self, visible: bool) -> None:
        self.workspace.show_status = visible
        self.window.statusBar().setVisible(visible)

    def _set_hex_mode(self, hex_mode: bool) -> None:
        self.workspace.hex_mode = hex_mode

    def _about(self) -> None:
        QMessageBox.about(self.window, "About BusLens", "BusLens (stage 1) - a BUSMASTER-style CAN monitor.")
