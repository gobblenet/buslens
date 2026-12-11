import pytest

from buslens.app import AppController
from buslens.bus.canable import CanableDriver
from buslens.bus.simulation import SimulationDriver
from buslens.ui.main_window import MainWindow
from buslens.workspace import Workspace
from tests.fakes import FakeCanable


@pytest.fixture
def app(qtbot):
    w = MainWindow()
    qtbot.addWidget(w)
    c = AppController(w, {"simulation": SimulationDriver(500_000)}, Workspace())
    yield w, c
    c.disconnect()


def test_ribbon_tabs(app):
    assert app[0].ribbon.tab_names() == ["CAN", "J1939", "View", "Tools", "Help"]


def test_no_node_simulation_or_lin(app):
    texts = [a.text() for a in app[0].ribbon.actions.values()]
    assert not any("Node Simulation" in t or "LIN" in t for t in texts)


def test_stage1_actions_present_and_enabled(app):
    for aid in ["can.connect", "can.driver_selection", "can.channel_config", "can.db.associate",
                "can.msgwnd.activate", "can.filters.configure", "can.log.activate", "view.hex", "help.about"]:
        assert app[0].ribbon.actions[aid].isEnabled()


def test_later_stage_actions_disabled_with_tooltip(app):
    for aid in ["can.signal_watch", "can.tx_window", "j1939.activate", "tools.dbc_editor", "can.diagnostics"]:
        a = app[0].ribbon.actions[aid]
        assert not a.isEnabled() and a.toolTip() == "Coming in a later stage"


def test_time_mode_actions_are_exclusive(app):
    actions = app[0].ribbon.actions
    actions["can.msgwnd.time_relative"].trigger()
    assert actions["can.msgwnd.time_relative"].isChecked() and not actions["can.msgwnd.time_system"].isChecked()


def test_view_toggles(app, qtbot):
    w, c = app
    w.show()
    assert w.trace.isVisible()
    w.ribbon.actions["view.trace"].trigger()
    assert not w.trace.isVisible() and not c.workspace.show_trace
    w.ribbon.actions["view.status"].trigger()
    assert not w.statusBar().isVisible() and not c.workspace.show_status


def test_status_bar_defaults(app):
    w, _ = app
    assert (w.db_label.text(), w.log_label.text(), w.channels_label.text(), w.bus_label.text()) == (
        "DB: none", "Log: off", "Channels: 1", "Bus: Offline")


def test_connect_simulation(app, qtbot):
    w, c = app
    c.select_driver("simulation", c.drivers["simulation"].list_devices()[0])
    assert c.connect()
    qtbot.waitUntil(lambda: "Bus: Active" in w.bus_label.text(), timeout=2000)
    assert any("Connected to Simulation at 500 kbit/s, listen-only" in line for line in w.trace.lines())
    assert w.channels_label.text() == "Channels: 1" and w.ribbon.actions["can.connect"].isChecked()
    c.disconnect()
    assert w.bus_label.text() == "Bus: Offline" and not c.is_connected
    assert not w.ribbon.actions["can.connect"].isChecked()


def test_connect_button_toggles_connection(app, qtbot):
    w, c = app
    w.ribbon.actions["can.connect"].trigger()
    assert c.is_connected
    w.ribbon.actions["can.connect"].trigger()
    assert not c.is_connected


def test_wrong_bitrate_shows_error_state(qtbot):
    w = MainWindow()
    qtbot.addWidget(w)
    c = AppController(w, {"simulation": SimulationDriver(250_000)}, Workspace())
    assert c.connect()
    qtbot.waitUntil(lambda: "Bus: Warning" in w.bus_label.text(), timeout=2000)
    assert any(line.endswith("Bus state: Bus Warning, Stuff error, Rx failed; Tx errors 0, Rx errors 96")
               for line in w.trace.lines())
    c.disconnect()


def test_unplug_goes_offline_and_closes_log(qtbot, tmp_path):
    fake = FakeCanable("v25")
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "X")])
    w = MainWindow()
    qtbot.addWidget(w)
    ws = Workspace(driver="canable", logging_enabled=True)
    ws.log.path = str(tmp_path / "u.log")
    c = AppController(w, {"canable": drv}, ws)
    c.select_driver("canable", drv.list_devices()[0])
    assert c.connect()
    fake.unplug()
    qtbot.waitUntil(lambda: not c.is_connected, timeout=2000)
    assert any("Disconnected: CANable disconnected" in line for line in w.trace.lines())
    assert (tmp_path / "u.log").read_text().rstrip().endswith("***[STOP LOGGING SESSION]***")
    assert not w.ribbon.actions["can.connect"].isChecked() and w.bus_label.text() == "Bus: Offline"


def test_ribbon_fits_a_laptop_screen(app):
    # BUSMASTER fits its CAN tab by folding sub-commands into split-button menus.
    assert app[0].ribbon.minimumSizeHint().width() <= 1280


def menu_texts(menu):
    return [a.text() for a in menu.actions() if not a.isSeparator()]


def test_message_window_and_logging_menus_match_busmaster(app):
    r = app[0].ribbon
    assert menu_texts(r.menu_for("can.msgwnd.activate")) == [
        "Message Window", "Enable Filters", "Configure", "Clear", "Time Mode", "Overwrite", "Interpret"]
    time_menu = next(a.menu() for a in r.menu_for("can.msgwnd.activate").actions() if a.text() == "Time Mode")
    assert menu_texts(time_menu) == ["System Time", "Absolute Time", "Relative Time"]
    assert menu_texts(r.menu_for("can.log.activate")) == ["Logging", "Enable Filters", "Configure"]
    assert r.menu_for("can.connect") is None
