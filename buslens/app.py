"""AppController: the state and behaviour behind the main window."""

import dataclasses
import os
import queue
from datetime import datetime
from typing import Callable

from PySide6.QtCore import QByteArray, QObject, QTimer, Signal
from PySide6.QtGui import QActionGroup, QCursor
from PySide6.QtWidgets import QDialog, QFileDialog, QMenu, QMessageBox

from buslens.bus.driver import Driver, DriverError, format_bitrate
from buslens.bus.frame import BusErrorEvent, BusState, CanFrame, DeviceInfo
from buslens.bus.reader import BusReader, ReaderStopped, TraceNote
from buslens.db.database import Database, DatabaseError
from buslens.filters.model import AppliedFilters, NamedFilter, is_blocked
from buslens.logfile.format import LogHeaderInfo
from buslens.logfile.writer import LogError, LogWriter
from buslens.timefmt import TimeMode
from buslens.ui.connect_dialogs import ChannelConfigDialog, DeviceDialog
from buslens.ui.database_dialog import DissociateDialog
from buslens.ui.filter_dialog import FilterConfigDialog
from buslens.ui.log_dialog import LogConfigDialog, default_log_path
from buslens.ui.main_window import MainWindow
from buslens.ui.message_window import MessageWindow, MsgWndConfigDialog
from buslens.workspace import (
    MAX_RECENT,
    Workspace,
    load_app_settings,
    load_workspace,
    save_app_settings,
    workspace_snapshot,
)
from buslens.workspace import save_workspace as write_workspace_file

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
TIME_ACTIONS = {
    TimeMode.SYSTEM: "can.msgwnd.time_system",
    TimeMode.ABSOLUTE: "can.msgwnd.time_absolute",
    TimeMode.RELATIVE: "can.msgwnd.time_relative",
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
        self._saved: str | None = None  # snapshot of the workspace as last opened or saved
        self._written_logs: set[str] = set()  # log files this app session has written
        self._app_settings = load_app_settings()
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
        self.database = Database()
        self.message_window = MessageWindow(self.database, workspace.msgwnd, lambda: self.workspace.hex_mode,
                                            lambda: self._start_wall)
        self.window.mdi.addSubWindow(self.message_window)
        self.message_window.show()
        self.driver_menu = self._build_driver_menu()
        self._wire_actions()
        self._apply_view_settings()
        self._load_databases(list(workspace.databases))
        self._wire_file_menu()
        self._refresh_recent()
        self._mark_saved()

    # --- public API ---------------------------------------------------------
    @property
    def is_connected(self) -> bool:
        return self._reader is not None

    @property
    def modified(self) -> bool:
        return self._saved is not None and workspace_snapshot(self.workspace) != self._saved

    def select_driver(self, name: str, device: DeviceInfo | None = None) -> None:
        self.workspace.driver = name
        self.current_device = device
        if device is not None:
            self.workspace.device_serial = device.serial_number
        self._update_title()

    # --- workspace files -----------------------------------------------------------
    def new_workspace(self) -> None:
        self.disconnect()
        self._use_workspace(Workspace(), None)
        self.window.trace.append("New workspace")
        self._mark_saved()

    def open_workspace(self, path: str) -> None:
        ws, warnings = load_workspace(path)
        self.disconnect()
        self._use_workspace(ws, path)
        self._restore_geometry(ws.geometry)
        for warning in warnings:
            self.window.trace.append(warning)
        self.window.trace.append(f"Opened workspace {os.path.basename(path)}")
        self._remember_workspace(path)
        self._mark_saved()

    def save_workspace(self, path: str | None = None) -> bool:
        path = path or self.workspace_path
        if not path:
            return self._save_as()
        ws = self.workspace
        ws.geometry = {"window": bytes(self.window.saveGeometry().toBase64()).decode("ascii"),
                       "state": bytes(self.window.saveState().toBase64()).decode("ascii")}
        try:
            write_workspace_file(ws, path)
        except OSError as e:
            message = f"Couldn't save workspace {os.path.basename(path)}: {e.strerror or e}"
            self.window.trace.append(message)
            QMessageBox.warning(self.window, "Save Workspace", message)
            return False
        self.workspace_path = path
        self.window.trace.append(f"Saved workspace {os.path.basename(path)}")
        self._remember_workspace(path)
        self._mark_saved()
        return True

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
        except Exception as e:  # noqa: BLE001 - any failure must leave the port closed and the UI offline
            try:
                driver.close()
            except Exception:  # noqa: BLE001
                pass
            self.window.trace.append(f"Connect failed: {e}")
            action.setChecked(False)
            QMessageBox.warning(self.window, "Connect", str(e))
            return False
        self._driver = driver
        self.current_device = device
        self._start_wall = self._now()
        self.message_window.clear()  # times restart at 0 on each connect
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
        if not device.bitrates:
            message = (f"{device.port} is {device.firmware}. Close any other program using it, "
                       "then choose it again under Driver Selection.")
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
        self._update_title()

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

    def show_message_window(self) -> None:
        self.message_window.show()
        self.message_window.showNormal()
        self.window.mdi.setActiveSubWindow(self.message_window)

    # --- databases -------------------------------------------------------------
    def associate_databases(self, paths: list[str]) -> None:
        for error in self._associate(paths):
            QMessageBox.warning(self.window, "Associate Database", error)

    def dissociate_databases(self, paths: list[str]) -> None:
        for path in paths:
            if path in self.database.paths:
                self.database.dissociate(path)
                self.window.trace.append(f"Dissociated {os.path.basename(path)}")
        self._databases_changed()

    # --- filters -------------------------------------------------------------------
    def apply_filters(self, library: list[NamedFilter], display: AppliedFilters, log: AppliedFilters) -> None:
        """Replace the filter definitions and which ones each window applies (takes effect at once)."""
        ws = self.workspace
        ws.filters = list(library)
        # Mutate the applied lists in place: a running LogWriter holds ws.log and reads its filters live.
        for target, source in ((ws.display_filters, display), (ws.log.filters, log)):
            target.filter_names = list(source.filter_names)
            target.enabled = source.enabled
        if self._log_writer is not None:
            self._log_writer.set_library(ws.filters)
        a = self.window.ribbon.actions
        a["can.msgwnd.enable_filters"].setChecked(ws.display_filters.enabled)
        a["can.log.enable_filters"].setChecked(ws.log.filters.enabled)
        self._update_title()

    # --- logging ---------------------------------------------------------------------
    def set_logging(self, enabled: bool) -> None:
        ws = self.workspace
        if enabled and not ws.log.path:
            ws.log.path = default_log_path()
        ws.logging_enabled = enabled
        self._sync_logging_ui()
        self._update_title()
        if not self.is_connected:
            return
        if enabled and self._log_writer is None:
            self._start_logging()
        elif not enabled:
            self._stop_logging()

    # --- measurement display ------------------------------------------------------
    def _display_items(self, items: list[CanFrame | BusErrorEvent]) -> None:
        ws = self.workspace
        if ws.display_filters.enabled:
            items = [i for i in items
                     if not (isinstance(i, CanFrame) and is_blocked(i, ws.display_filters, ws.filters))]
        if items:
            self.message_window.add_items(items)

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
        if self.workspace.driver == "canable":
            return self._ask_for_device(devices)
        return None

    def _ask_for_device(self, devices: list[DeviceInfo]) -> DeviceInfo | None:
        """The saved CANable isn't plugged in: let the user pick another."""
        if not devices:
            self.window.trace.append("No CANable found")
            return None
        dialog = DeviceDialog(devices, self.window)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted or dialog.selected() is None:
                return None
            device = dialog.selected()
        finally:
            dialog.deleteLater()
        self.select_driver("canable", device)
        return device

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
                               [(1, self._driver.description, ws.bitrate)], self.database.paths)
        config = ws.log
        key = os.path.normcase(os.path.abspath(config.path))
        if not config.append and key in self._written_logs:
            # Reconnecting (say after the cable was knocked out) must not wipe what this session logged.
            config = dataclasses.replace(config, append=True)  # same filters object: edits still apply live
            self.window.trace.append(f"Appending to {os.path.basename(config.path)} (already written this session)")
        writer = LogWriter(config, header, self._start_wall, ws.filters, self._log_failed.emit, now=self._now)
        try:
            writer.start()
        except LogError as e:
            self.window.trace.append(str(e))
            self._logging_turned_off()
            return
        self._written_logs.add(key)
        self._log_writer = writer
        if self._reader is not None:
            self._reader.set_log_sink(writer.submit)
        self.window.trace.append(f"Logging to {ws.log.path}")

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
        self._sync_logging_ui()
        self._update_title()

    def _sync_logging_ui(self) -> None:
        on = self.workspace.logging_enabled
        self.window.ribbon.actions["can.log.activate"].setChecked(on)
        self.window.log_label.setText("Log: on" if on else "Log: off")

    def _associate(self, paths: list[str]) -> list[str]:
        """Associate each file; conflicts and errors go to the trace. Returns the load errors."""
        errors = []
        for path in paths:
            try:
                warnings = self.database.associate(path)
            except DatabaseError as e:
                errors.append(str(e))
                self.window.trace.append(str(e))
                continue
            self.window.trace.append(f"Associated {os.path.basename(path)}")
            for warning in warnings:
                self.window.trace.append(warning)
        self._databases_changed()
        return errors

    def _load_databases(self, paths: list[str]) -> None:
        """Replace the associated databases without dialogs (workspace load): failures go to the trace."""
        for path in self.database.paths:
            self.database.dissociate(path)
        self._associate(paths)

    def _databases_changed(self) -> None:
        paths = self.database.paths
        self.workspace.databases = list(paths)
        names = ", ".join(os.path.basename(p) for p in paths)
        self.window.db_label.setText(f"DB: {names}" if names else "DB: none")
        self.message_window.model.refresh()
        self._update_title()

    # --- workspace internals -------------------------------------------------------
    def _use_workspace(self, ws: Workspace, path: str | None) -> None:
        self.workspace = ws
        self.workspace_path = path
        self.current_device = None
        self._apply_view_settings()
        self._load_databases(list(ws.databases))

    def _mark_saved(self) -> None:
        self._saved = workspace_snapshot(self.workspace)
        self._update_title()

    def _update_title(self) -> None:
        name = os.path.basename(self.workspace_path) if self.workspace_path else "Untitled"
        self.window.setWindowTitle(f"BusLens - {name}{'*' if self.modified else ''}")

    def _restore_geometry(self, geometry: dict[str, str]) -> None:
        try:
            if "window" in geometry:
                self.window.restoreGeometry(QByteArray.fromBase64(geometry["window"].encode("ascii")))
            if "state" in geometry:
                self.window.restoreState(QByteArray.fromBase64(geometry["state"].encode("ascii")))
        except UnicodeEncodeError:
            self.window.trace.append("The workspace's window layout was invalid; ignored")

    def _remember_workspace(self, path: str) -> None:
        s = self._app_settings
        path = os.path.abspath(path)
        s.last_workspace = path
        s.recent = ([path] + [p for p in s.recent if p != path])[:MAX_RECENT]
        try:
            save_app_settings(s)
        except OSError as e:
            self.window.trace.append(f"Couldn't save BusLens settings: {e.strerror or e}")
        self._refresh_recent()

    def _refresh_recent(self) -> None:
        self.window.set_recent_files(self._app_settings.recent, self._open_recent)

    def _confirm_discard(self) -> bool:
        """True when it's fine to drop the current workspace (saved, or the user said so)."""
        if not self.modified:
            return True
        buttons = (QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                   | QMessageBox.StandardButton.Cancel)
        answer = QMessageBox.question(self.window, "BusLens", "Save changes to the workspace?", buttons,
                                      QMessageBox.StandardButton.Yes)
        if answer == QMessageBox.StandardButton.Yes:
            return self.save_workspace()
        return answer == QMessageBox.StandardButton.No

    def _close_guard(self) -> bool:
        if not self._confirm_discard():
            return False
        self.disconnect()
        return True

    def _wire_file_menu(self) -> None:
        w = self.window
        w.new_action.triggered.connect(lambda checked=False: self._file_new())
        w.open_action.triggered.connect(lambda checked=False: self._file_open())
        w.save_action.triggered.connect(lambda checked=False: self.save_workspace())
        w.save_as_action.triggered.connect(lambda checked=False: self._save_as())
        w.close_guard = self._close_guard

    def _file_new(self) -> None:
        if self._confirm_discard():
            self.new_workspace()

    def _file_open(self) -> None:
        if not self._confirm_discard():
            return
        start = os.path.dirname(self.workspace_path) if self.workspace_path else ""
        path, _ = QFileDialog.getOpenFileName(self.window, "Open Workspace", start,
                                              "BusLens workspace (*.json);;All files (*)")
        if path:
            self.open_workspace(os.path.normpath(path))

    def _open_recent(self, path: str) -> None:
        if not self._confirm_discard():
            return
        if not os.path.exists(path):
            QMessageBox.warning(self.window, "Open Workspace", f"{path} no longer exists.")
            self._app_settings.recent = [p for p in self._app_settings.recent if p != path]
            try:
                save_app_settings(self._app_settings)
            except OSError:
                pass
            self._refresh_recent()
            return
        self.open_workspace(path)

    def _save_as(self) -> bool:
        start = self.workspace_path or "BusLens.json"
        path, _ = QFileDialog.getSaveFileName(self.window, "Save Workspace As", start,
                                              "BusLens workspace (*.json)")
        return self.save_workspace(os.path.normpath(path)) if path else False

    def _associate_clicked(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self.window, "Associate Database", "",
                                                "DBC files (*.dbc);;All files (*)")
        if paths:
            self.associate_databases([os.path.normpath(p) for p in paths])

    def _dissociate_clicked(self) -> None:
        if not self.database.paths:
            QMessageBox.information(self.window, "Dissociate Database", "No databases are associated.")
            return
        dialog = DissociateDialog(self.database.paths, self.window)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.dissociate_databases(dialog.selected_paths())
        finally:
            dialog.deleteLater()

    def _configure_msgwnd(self) -> None:
        dialog = MsgWndConfigDialog(self.workspace.msgwnd, self.window)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.workspace.msgwnd = dialog.result_settings()
                self.message_window.set_settings(self.workspace.msgwnd)
        finally:
            dialog.deleteLater()

    def _configure_filters(self) -> None:
        ws = self.workspace
        dialog = FilterConfigDialog(ws.filters, ws.display_filters, ws.log.filters, self.database, self.window)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.apply_filters(*dialog.result_filters())
        finally:
            dialog.deleteLater()

    def _configure_logging(self) -> None:
        dialog = LogConfigDialog(self.workspace.log, self.window)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.workspace.log = dialog.result_config()
                if self._log_writer is not None:
                    self.window.trace.append("New logging settings take effect the next time logging starts.")
        finally:
            dialog.deleteLater()

    def _set_time_mode(self, mode: TimeMode) -> None:
        self.workspace.msgwnd.time_mode = mode
        self.message_window.model.refresh_cells()

    def _set_overwrite(self, overwrite: bool) -> None:
        self.workspace.msgwnd.overwrite = overwrite
        self.message_window.set_overwrite(overwrite)

    def _set_interpret(self, interpret: bool) -> None:
        self.workspace.msgwnd.interpret = interpret
        self.message_window.model.refresh()

    def _enable_display_filters(self, enabled: bool) -> None:
        self.workspace.display_filters.enabled = enabled

    def _enable_log_filters(self, enabled: bool) -> None:
        self.workspace.log.filters.enabled = enabled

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
        a["can.db.associate"].triggered.connect(lambda checked=False: self._associate_clicked())
        a["can.db.dissociate"].triggered.connect(lambda checked=False: self._dissociate_clicked())
        a["can.msgwnd.activate"].triggered.connect(lambda checked=False: self.show_message_window())
        a["can.msgwnd.configure"].triggered.connect(lambda checked=False: self._configure_msgwnd())
        a["can.msgwnd.clear"].triggered.connect(lambda checked=False: self.message_window.clear())
        for mode, key in TIME_ACTIONS.items():
            a[key].triggered.connect(lambda checked=False, m=mode: self._set_time_mode(m))
        a["can.msgwnd.overwrite"].triggered.connect(self._set_overwrite)
        a["can.msgwnd.interpret"].triggered.connect(self._set_interpret)
        a["can.filters.configure"].triggered.connect(lambda checked=False: self._configure_filters())
        a["can.msgwnd.enable_filters"].triggered.connect(self._enable_display_filters)
        a["can.log.activate"].triggered.connect(self.set_logging)
        a["can.log.configure"].triggered.connect(lambda checked=False: self._configure_logging())
        a["can.log.enable_filters"].triggered.connect(self._enable_log_filters)
        for action in a.values():  # after the handlers above: refresh the title's '*'
            action.triggered.connect(lambda checked=False: self._update_title())

    def _apply_view_settings(self) -> None:
        a = self.window.ribbon.actions
        ws = self.workspace
        a["view.trace"].setChecked(ws.show_trace)
        self.window.trace.setVisible(ws.show_trace)
        a["view.status"].setChecked(ws.show_status)
        self.window.statusBar().setVisible(ws.show_status)
        a["view.hex"].setChecked(ws.hex_mode)
        self._sync_driver_menu()
        m = ws.msgwnd
        a[TIME_ACTIONS[m.time_mode]].setChecked(True)
        a["can.msgwnd.overwrite"].setChecked(m.overwrite)
        a["can.msgwnd.interpret"].setChecked(m.interpret)
        a["can.msgwnd.enable_filters"].setChecked(ws.display_filters.enabled)
        a["can.log.enable_filters"].setChecked(ws.log.filters.enabled)
        self._sync_logging_ui()
        self.message_window.set_settings(m)

    def _set_trace_visible(self, visible: bool) -> None:
        self.workspace.show_trace = visible
        self.window.trace.setVisible(visible)

    def _set_status_visible(self, visible: bool) -> None:
        self.workspace.show_status = visible
        self.window.statusBar().setVisible(visible)

    def _set_hex_mode(self, hex_mode: bool) -> None:
        self.workspace.hex_mode = hex_mode
        self.message_window.model.refresh_cells()

    def _about(self) -> None:
        QMessageBox.about(self.window, "About BusLens", "BusLens (stage 1) - a BUSMASTER-style CAN monitor.")
