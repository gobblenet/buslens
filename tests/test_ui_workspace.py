import os

from PySide6.QtWidgets import QDialog, QMessageBox

from buslens.__main__ import create_main_window
from buslens.app import AppController
from buslens.bus.canable import CanableDriver
from buslens.bus.simulation import SimulationDriver
from buslens.ui.connect_dialogs import DeviceDialog
from buslens.ui.main_window import MainWindow
from buslens.workspace import AppSettings, Workspace, load_app_settings, load_workspace, save_workspace
from tests.fakes import FakeCanable
from tests.paths import SAMPLE


def make(qtbot, drivers=None, ws=None):
    w = MainWindow()
    qtbot.addWidget(w)
    return w, AppController(w, drivers or {"simulation": SimulationDriver()}, ws or Workspace())


def test_save_and_reopen_restores_state(qtbot, tmp_path):
    w, c = make(qtbot)
    c.associate_databases([SAMPLE])
    w.ribbon.actions["view.hex"].trigger()
    w.ribbon.actions["can.msgwnd.time_relative"].trigger()
    c.save_workspace(str(tmp_path / "w.json"))
    w2, c2 = make(qtbot)
    c2.open_workspace(str(tmp_path / "w.json"))
    assert c2.database.paths == [SAMPLE] and not c2.workspace.hex_mode
    assert w2.ribbon.actions["can.msgwnd.time_relative"].isChecked()
    assert not w2.ribbon.actions["view.hex"].isChecked()
    assert c2.message_window.model.settings is c2.workspace.msgwnd
    assert not c2.modified and w2.windowTitle() == "BusLens - w.json"


def test_missing_dbc_on_load_warns_and_continues(qtbot, tmp_path):
    p = tmp_path / "w.json"
    save_workspace(Workspace(databases=[str(tmp_path / "gone.dbc")]), str(p))
    w, c = make(qtbot)
    c.open_workspace(str(p))
    assert c.database.paths == [] and any("gone.dbc" in l for l in w.trace.lines())


def test_corrupt_workspace_opens_with_defaults_and_warning(qtbot, tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("{not json")
    w, c = make(qtbot)
    c.open_workspace(str(p))
    assert c.workspace.bitrate == 500_000 and c.workspace.listen_only
    assert any("Couldn't read workspace bad.json" in l for l in w.trace.lines())


def test_missing_device_on_connect_asks_for_device(qtbot, monkeypatch):
    fake = FakeCanable("v25")
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "OTHER")])
    w, c = make(qtbot, {"canable": drv}, Workspace(driver="canable", device_serial="GONE"))
    asked = []

    def reject(self):
        asked.append(self.selected())
        return QDialog.DialogCode.Rejected
    monkeypatch.setattr(DeviceDialog, "exec", reject)
    assert not c.connect()
    assert asked and asked[0].serial_number == "OTHER"
    assert any("No CANable selected" in l for l in w.trace.lines()) and not c.is_connected


def test_missing_device_chosen_in_dialog_connects(qtbot, monkeypatch):
    fake = FakeCanable("v25")
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "OTHER")])
    w, c = make(qtbot, {"canable": drv}, Workspace(driver="canable", device_serial="GONE"))
    monkeypatch.setattr(DeviceDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    try:
        assert c.connect()
        assert c.workspace.device_serial == "OTHER" and "OS" in fake.commands
    finally:
        c.disconnect()


def test_modified_flag(qtbot, tmp_path):
    w, c = make(qtbot)
    assert not c.modified
    w.ribbon.actions["view.hex"].trigger()
    assert c.modified and w.windowTitle() == "BusLens - Untitled*"
    c.save_workspace(str(tmp_path / "w.json"))
    assert not c.modified and w.windowTitle() == "BusLens - w.json"


def test_dbc_and_filter_changes_mark_modified(qtbot):
    w, c = make(qtbot)
    c.associate_databases([SAMPLE])
    assert c.modified and w.windowTitle().endswith("*")


def test_new_workspace_resets(qtbot, tmp_path):
    w, c = make(qtbot)
    c.associate_databases([SAMPLE])
    c.save_workspace(str(tmp_path / "w.json"))
    c.new_workspace()
    assert c.database.paths == [] and c.workspace_path is None
    assert w.windowTitle() == "BusLens - Untitled" and w.db_label.text() == "DB: none"


def test_close_asks_to_save_and_cancel_keeps_running(qtbot, monkeypatch, isolated_app_settings):
    w, c = make(qtbot)
    c.connect()
    w.ribbon.actions["view.hex"].trigger()
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a: QMessageBox.StandardButton.Cancel))
    assert not w.close_guard() and c.is_connected
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a: QMessageBox.StandardButton.No))
    assert w.close_guard() and not c.is_connected


def test_unmodified_close_does_not_ask(qtbot, isolated_app_settings):
    w, c = make(qtbot)
    assert w.close_guard() and isolated_app_settings == []


def test_save_updates_recent_files(qtbot, tmp_path):
    w, c = make(qtbot)
    path = str(tmp_path / "w.json")
    c.save_workspace(path)
    settings = load_app_settings()
    assert settings.last_workspace == path and settings.recent == [path]
    assert any(path in a.text() for a in w.recent_actions)


def test_geometry_saved_and_restored(qtbot, tmp_path):
    w, c = make(qtbot)
    path = str(tmp_path / "w.json")
    c.save_workspace(path)
    ws, warnings = load_workspace(path)
    assert set(ws.geometry) == {"window", "state"} and warnings == []
    w2, c2 = make(qtbot)
    c2.open_workspace(path)
    assert not any("geometry" in l.lower() for l in w2.trace.lines())


def test_create_main_window_opens_last_workspace(qtbot, tmp_path):
    path = str(tmp_path / "w.json")
    save_workspace(Workspace(bitrate=250_000), path)
    w, c = create_main_window(AppSettings(last_workspace=path), {"simulation": SimulationDriver()})
    qtbot.addWidget(w)
    assert c.workspace_path == path and c.workspace.bitrate == 250_000


def test_create_main_window_without_last_workspace(qtbot, tmp_path):
    gone = str(tmp_path / "gone.json")
    w, c = create_main_window(AppSettings(last_workspace=gone), {"simulation": SimulationDriver()})
    qtbot.addWidget(w)
    assert c.workspace_path is None and w.windowTitle() == "BusLens - Untitled"
    assert not os.path.exists(gone)


def test_startup_survives_a_damaged_last_workspace(qtbot, tmp_path):
    import json
    path = tmp_path / "w.json"
    path.write_text(json.dumps({"msgwnd": {"overwrite": False, "buffer_size": -1}}))
    w, c = create_main_window(AppSettings(last_workspace=str(path)), {"simulation": SimulationDriver()})
    qtbot.addWidget(w)
    assert c.workspace.msgwnd.buffer_size == 100


def test_startup_falls_back_to_defaults_if_opening_fails(qtbot, tmp_path, monkeypatch):
    path = str(tmp_path / "w.json")
    save_workspace(Workspace(), path)

    def boom(self, p):
        raise RuntimeError("unexpected")
    monkeypatch.setattr(AppController, "open_workspace", boom)
    w, c = create_main_window(AppSettings(last_workspace=path), {"simulation": SimulationDriver()})
    qtbot.addWidget(w)
    assert c.workspace_path is None and any("Couldn't open workspace w.json" in l for l in w.trace.lines())
