import pytest
from PySide6.QtWidgets import QDialog

from buslens.app import AppController
from buslens.bus.canable import CanableDriver
from buslens.bus.frame import DeviceInfo
from buslens.bus.simulation import SimulationDriver
from buslens.ui import connect_dialogs
from buslens.ui.connect_dialogs import ChannelConfigDialog, DeviceDialog
from buslens.ui.main_window import MainWindow
from buslens.workspace import Workspace
from tests.fakes import FakeCanable


def canable_dev(port="COM21", serial="SER"):
    return DeviceInfo("canable", port, serial, "CANable 2.5 (Slcan 105)", (500_000, 250_000))


def test_device_dialog_preselects_single(qtbot):
    d = DeviceDialog([canable_dev()])
    qtbot.addWidget(d)
    assert d.selected().port == "COM21"


def test_device_dialog_lists_all_and_selects_row(qtbot):
    d = DeviceDialog([canable_dev("COM21", "A"), canable_dev("COM22", "B")])
    qtbot.addWidget(d)
    assert d.table.rowCount() == 2 and d.selected() is None
    d.table.selectRow(1)
    assert d.selected().serial_number == "B"


def test_bitrate_list_order_and_defaults(qtbot):
    drv = SimulationDriver()
    dev = drv.list_devices()[0]
    d = ChannelConfigDialog(drv, dev, 500_000, True, connected=False)
    qtbot.addWidget(d)
    assert d.bitrate() == 500_000 and d.listen_only()
    values = d.bitrate_values()
    assert values[:2] == [500_000, 250_000] and values[2:] == sorted(values[2:], reverse=True)
    assert set(values) == set(dev.bitrates)


def test_detect_finds_simulated_rate(qtbot):
    drv = SimulationDriver(250_000)
    dev = drv.list_devices()[0]
    d = ChannelConfigDialog(drv, dev, 500_000, True, connected=False, finder_kwargs={"listen_seconds": 0.2})
    qtbot.addWidget(d)
    with qtbot.waitSignal(d.detect_finished, timeout=10_000) as sig:
        d.start_detect()
    assert sig.args == [250_000] and d.bitrate() == 250_000
    assert "500 kbit/s: errors" in d.detect_log() and "250 kbit/s: found" in d.detect_log()
    assert d.detect_button.isEnabled()


def test_detect_no_traffic_message(qtbot):
    drv = SimulationDriver(None)
    dev = drv.list_devices()[0]
    d = ChannelConfigDialog(drv, dev, 500_000, True, connected=False, finder_kwargs={"listen_seconds": 0.02})
    qtbot.addWidget(d)
    with qtbot.waitSignal(d.detect_finished, timeout=10_000) as sig:
        d.start_detect()
    assert sig.args == [None]
    assert d.detect_log()[-1] == "No traffic seen. Is the ignition on and the adapter on the right pins?"


def test_detect_disabled_while_connected(qtbot):
    drv = SimulationDriver()
    d = ChannelConfigDialog(drv, drv.list_devices()[0], 500_000, True, connected=True)
    qtbot.addWidget(d)
    assert not d.detect_button.isEnabled()


def test_detect_on_legacy_firmware_explains(qtbot):
    fake = FakeCanable("legacy")
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "X")])
    d = ChannelConfigDialog(drv, drv.list_devices()[0], 500_000, True, connected=False)
    qtbot.addWidget(d)
    with qtbot.waitSignal(d.detect_finished, timeout=5000):
        d.start_detect()
    assert "can't confirm listen-only" in d.detect_log()[-1]


def test_cancel_detect(qtbot):
    drv = SimulationDriver(None)
    d = ChannelConfigDialog(drv, drv.list_devices()[0], 500_000, True, connected=False,
                            finder_kwargs={"listen_seconds": 0.5})
    qtbot.addWidget(d)
    with qtbot.waitSignal(d.detect_finished, timeout=5000) as sig:
        d.start_detect()
        d.cancel_detect()
    assert sig.args == [None] and not drv.is_open


def make_controller(qtbot, drivers, ws=None):
    w = MainWindow()
    qtbot.addWidget(w)
    return w, AppController(w, drivers, ws or Workspace())


def test_choosing_canable_stores_device(qtbot, monkeypatch):
    fake = FakeCanable("v25")
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "20A1338C36305011")])
    w, c = make_controller(qtbot, {"simulation": SimulationDriver(), "canable": drv})
    monkeypatch.setattr(DeviceDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    c.open_driver_selection("canable")
    assert c.workspace.driver == "canable" and c.workspace.device_serial == "20A1338C36305011"
    assert c.current_device.port == "COM21"
    assert any("CANable" in line and "COM21" in line for line in w.trace.lines())


def test_channel_config_result_stored(qtbot, monkeypatch):
    w, c = make_controller(qtbot, {"simulation": SimulationDriver()})

    def accept(self):
        self.set_bitrate(250_000)
        self.listen_only_box.setChecked(False)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(ChannelConfigDialog, "exec", accept)
    c.open_channel_config()
    assert c.workspace.bitrate == 250_000 and c.workspace.listen_only is False


def test_listen_only_unavailable_shows_message_and_stays_offline(qtbot, monkeypatch):
    fake = FakeCanable("legacy")
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "X")])
    w, c = make_controller(qtbot, {"canable": drv}, Workspace(driver="canable", device_serial="X"))
    shown = []
    monkeypatch.setattr("buslens.app.QMessageBox.warning", lambda *a: shown.append(a[2]))
    assert not c.connect()
    assert shown and "can't confirm listen-only" in shown[0]
    assert not c.is_connected and not w.ribbon.actions["can.connect"].isChecked()
    assert "O" not in fake.commands and "OS" not in fake.commands


def test_finder_result_goes_to_trace(qtbot, monkeypatch):
    w, c = make_controller(qtbot, {"simulation": SimulationDriver(250_000)})
    monkeypatch.setattr(connect_dialogs, "DEFAULT_FINDER_KWARGS", {"listen_seconds": 0.2})

    def run_detect(self):
        with qtbot.waitSignal(self.detect_finished, timeout=10_000):
            self.start_detect()
        return QDialog.DialogCode.Rejected
    monkeypatch.setattr(ChannelConfigDialog, "exec", run_detect)
    c.open_channel_config()
    assert any(line.endswith("Bitrate finder: found 250 kbit/s") for line in w.trace.lines())


def test_detect_all_rates_with_errors_explains(qtbot):
    drv = SimulationDriver(999_999)  # a rate no candidate matches: every rate sees errors
    d = ChannelConfigDialog(drv, drv.list_devices()[0], 500_000, True, connected=False,
                            finder_kwargs={"listen_seconds": 0.05})
    qtbot.addWidget(d)
    with qtbot.waitSignal(d.detect_finished, timeout=10_000):
        d.start_detect()
    assert d.detect_log()[-1].startswith("Traffic seen, but no bitrate decoded cleanly.")
    assert d.detect_summary() == "no clean bitrate found"


def test_detect_button_becomes_stop_while_running(qtbot):
    drv = SimulationDriver(None)
    d = ChannelConfigDialog(drv, drv.list_devices()[0], 500_000, True, connected=False,
                            finder_kwargs={"listen_seconds": 0.5})
    qtbot.addWidget(d)
    with qtbot.waitSignal(d.detect_finished, timeout=5000):
        d.start_detect()
        assert d.detect_button.text() == "Stop"
        d.detect_button.click()
    assert d.detect_button.text() == "Detect" and d.detect_summary() == "cancelled"


def test_closing_dialog_stops_detect(qtbot):
    drv = SimulationDriver(None)
    d = ChannelConfigDialog(drv, drv.list_devices()[0], 500_000, True, connected=False,
                            finder_kwargs={"listen_seconds": 0.5})
    qtbot.addWidget(d)
    d.start_detect()
    d.reject()
    assert not drv.is_open and d.detect_summary() == "cancelled"


def test_connected_dialog_is_read_only(qtbot):
    drv = SimulationDriver()
    d = ChannelConfigDialog(drv, drv.list_devices()[0], 250_000, False, connected=True)
    qtbot.addWidget(d)
    assert not d.bitrate_combo.isEnabled() and not d.listen_only_box.isEnabled()
    assert d.bitrate() == 250_000 and not d.listen_only()


def test_driver_menu_lists_simulation_first(qtbot):
    w, c = make_controller(qtbot, {"simulation": SimulationDriver()})
    assert [a.text() for a in c.driver_menu.actions()] == ["Simulation", "CANable"]
    assert c.driver_menu.actions()[0].isChecked()


def test_choosing_simulation(qtbot):
    w, c = make_controller(qtbot, {"simulation": SimulationDriver()}, Workspace(driver="canable"))
    c.open_driver_selection("simulation")
    assert c.workspace.driver == "simulation" and c.current_device.port == "SIM"
    assert c.driver_menu.actions()[0].isChecked()
    assert w.trace.lines()[-1].endswith("Driver selected: Simulation")


def test_no_canable_found(qtbot, monkeypatch):
    drv = CanableDriver(port_factory=FakeCanable("v25").open, port_lister=lambda: [])
    w, c = make_controller(qtbot, {"simulation": SimulationDriver(), "canable": drv})
    shown = []
    monkeypatch.setattr("buslens.app.QMessageBox.information", lambda *a: shown.append(a[2]))
    c.open_driver_selection("canable")
    assert c.workspace.driver == "simulation"
    assert shown and "No CANable found" in shown[0]
    assert w.trace.lines()[-1].endswith("No CANable found")


def test_device_dialog_cancel_keeps_driver(qtbot, monkeypatch):
    fake = FakeCanable("v25")
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "S")])
    w, c = make_controller(qtbot, {"simulation": SimulationDriver(), "canable": drv})
    monkeypatch.setattr(DeviceDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
    c.open_driver_selection("canable")
    assert c.workspace.driver == "simulation"


def test_hardware_actions_disabled_while_connected(qtbot):
    w, c = make_controller(qtbot, {"simulation": SimulationDriver()})
    a = w.ribbon.actions
    assert c.connect()
    assert not a["can.driver_selection"].isEnabled() and not a["can.channel_config"].isEnabled()
    c.disconnect()
    assert a["can.driver_selection"].isEnabled() and a["can.channel_config"].isEnabled()


# --- review fixes: adapters that are in use or not responding ------------------------
def busy_dev(port="COM21"):
    return DeviceInfo("canable", port, "SER", "unavailable (port in use)", ())


def test_device_dialog_does_not_offer_unusable_adapters(qtbot):
    d = DeviceDialog([busy_dev()])
    qtbot.addWidget(d)
    assert d.selected() is None and not d._ok.isEnabled()
    d2 = DeviceDialog([busy_dev("COM21"), canable_dev("COM22", "B")])
    qtbot.addWidget(d2)
    d2.table.selectRow(0)
    assert d2.selected() is None
    d2.table.selectRow(1)
    assert d2.selected().port == "COM22"


def test_channel_config_dialog_bitrate_is_never_none(qtbot):
    drv = SimulationDriver()
    d = ChannelConfigDialog(drv, busy_dev(), 250_000, True, connected=False)
    qtbot.addWidget(d)
    assert d.bitrate() == 250_000 and not d.detect_button.isEnabled()


def test_channel_config_refuses_unusable_adapter(qtbot, monkeypatch):
    fake = FakeCanable("v25")
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "SER")])
    w, c = make_controller(qtbot, {"canable": drv}, Workspace(driver="canable", device_serial="SER"))
    c.current_device = busy_dev()
    shown = []
    monkeypatch.setattr("buslens.app.QMessageBox.information", lambda *a: shown.append(a[2]))
    monkeypatch.setattr(ChannelConfigDialog, "exec", lambda self: pytest.fail("dialog opened"))
    c.open_channel_config()
    assert shown and "in use" in shown[0] and c.workspace.bitrate == 500_000


class ExplodingDriver(SimulationDriver):
    def __init__(self):
        super().__init__()
        self.closed_calls = 0

    def open(self, device, bitrate, listen_only):
        super().open(device, bitrate, listen_only)
        raise TypeError("unexpected")

    def close(self):
        self.closed_calls += 1
        super().close()


def test_connect_survives_unexpected_driver_failure(qtbot, monkeypatch):
    drv = ExplodingDriver()
    w, c = make_controller(qtbot, {"simulation": drv})
    monkeypatch.setattr("buslens.app.QMessageBox.warning", lambda *a: None)
    assert not c.connect()
    assert drv.closed_calls >= 1 and not drv.is_open and not c.is_connected
    assert not w.ribbon.actions["can.connect"].isChecked()
    assert any("Connect failed" in l and "unexpected" in l for l in w.trace.lines())
    assert w.ribbon.actions["can.driver_selection"].isEnabled()
