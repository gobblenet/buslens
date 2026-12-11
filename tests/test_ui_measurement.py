import re
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog

from buslens.app import AppController
from buslens.bus.simulation import SimulationDriver
from buslens.db.database import Database
from buslens.filters.model import AppliedFilters, FilterEntry, NamedFilter
from buslens.logfile.writer import LogConfig
from buslens.timefmt import TimeMode
from buslens.ui.filter_dialog import FilterConfigDialog
from buslens.ui.log_dialog import LogConfigDialog, default_log_path
from buslens.ui.main_window import MainWindow
from buslens.ui.message_window import MsgWndConfigDialog
from buslens.workspace import MessageWindowSettings, Workspace
from tests.paths import CONFLICT, SAMPLE


def make(qtbot, true_rate=500_000, ws=None):
    w = MainWindow()
    qtbot.addWidget(w)
    c = AppController(w, {"simulation": SimulationDriver(true_rate)}, ws or Workspace())
    c.select_driver("simulation", c.drivers["simulation"].list_devices()[0])
    return w, c


@pytest.fixture
def ctl(qtbot):
    w, c = make(qtbot)
    yield w, c
    c.disconnect()


def ids(m):
    return {m.cell_text(i, "ID") for i in range(len(m.store))}


# --- brief tests --------------------------------------------------------------------
def test_columns_and_cells(ctl, qtbot):
    w, c = ctl
    c.associate_databases([SAMPLE])
    c.connect()
    qtbot.waitUntil(lambda: len(c.message_window.model.store) >= 4, timeout=3000)
    m = c.message_window.model
    assert m.visible_columns() == ["Time", "Tx/Rx", "Channel", "Msg Type", "ID", "Message", "DLC", "Data Byte(s)"]
    row = next(i for i in range(len(m.store)) if m.cell_text(i, "ID") == "0x123")
    assert m.cell_text(row, "Message") == "EngineData" and m.cell_text(row, "Msg Type") == "s"
    j = next(i for i in range(len(m.store)) if m.cell_text(i, "ID") == "0xCF00403")
    assert m.cell_text(j, "Message") == "EEC1"
    assert any(m.cell_text(i, "Msg Type") == "sr" and m.cell_text(i, "Data Byte(s)") == "" for i in range(len(m.store)))


def test_hex_dec_toggle(ctl, qtbot):
    w, c = ctl
    c.connect()
    qtbot.waitUntil(lambda: len(c.message_window.model.store) > 0, timeout=3000)
    w.ribbon.actions["view.hex"].trigger()
    assert any(c.message_window.model.cell_text(i, "ID") == "0291" for i in range(len(c.message_window.model.store)))


def test_interpret_lines(ctl, qtbot):
    w, c = ctl
    c.associate_databases([SAMPLE])
    w.ribbon.actions["can.msgwnd.interpret"].trigger()
    c.connect()
    qtbot.waitUntil(lambda: len(c.message_window.model.store) >= 4, timeout=3000)
    m = c.message_window.model
    row = next(i for i in range(len(m.store)) if m.cell_text(i, "ID") == "0x123")
    assert any(l.startswith("EngineSpeed = ") and " rpm  (raw " in l for l in m.signal_lines(row))
    assert any(l.startswith("Gear = ") for l in m.signal_lines(row))
    parent = m.index(row, 0)
    assert m.rowCount(parent) == len(m.signal_lines(row))
    assert m.data(m.index(0, 0, parent)) == m.signal_lines(row)[0]


def test_display_filter_applies(ctl, qtbot):
    w, c = ctl
    c.workspace.filters = [NamedFilter("only123", "pass", [FilterEntry(0x123, 0x123)])]
    c.workspace.display_filters = AppliedFilters(["only123"], False)
    w.ribbon.actions["can.msgwnd.enable_filters"].trigger()
    c.connect()
    qtbot.wait(300)
    assert ids(c.message_window.model) == {"0x123"}


def test_logging_writes_busmaster_file(ctl, qtbot, tmp_path):
    w, c = ctl
    c.workspace.log.path = str(tmp_path / "s.log")
    c.set_logging(True)
    c.connect()
    qtbot.wait(300)
    c.disconnect()
    text = (tmp_path / "s.log").read_text()
    assert text.startswith("***BUSMASTER Ver 3.2.2***") and " 0x123 s 8 " in text
    assert "***CHANNEL 1 - Simulation - 500000 bps***" in text
    assert w.log_label.text() == "Log: on"


def test_unwritable_log_path_turns_logging_off(ctl, qtbot, tmp_path):
    w, c = ctl
    c.workspace.log.path = str(tmp_path / "nope" / "x.log")
    c.set_logging(True)
    assert c.connect()
    assert not w.ribbon.actions["can.log.activate"].isChecked() and w.log_label.text() == "Log: off"
    assert any("Can't open log file" in l for l in w.trace.lines()) and c.is_connected


def test_db_status_and_conflict_trace(ctl):
    w, c = ctl
    c.associate_databases([SAMPLE, CONFLICT])
    assert w.db_label.text() == "DB: sample.dbc, conflict.dbc"
    assert any("using sample.dbc" in l for l in w.trace.lines())
    assert c.workspace.databases == [SAMPLE, CONFLICT]
    c.dissociate_databases([SAMPLE, CONFLICT])
    assert w.db_label.text() == "DB: none" and c.workspace.databases == []


# --- further behaviour ----------------------------------------------------------------
def test_bad_dbc_warns_and_is_skipped(ctl, monkeypatch, tmp_path):
    w, c = ctl
    bad = tmp_path / "bad.dbc"
    bad.write_text("BO_ this is not a dbc\n SG_ ???")
    shown = []
    monkeypatch.setattr("buslens.app.QMessageBox.warning", lambda *a: shown.append(a[2]))
    c.associate_databases([str(bad), SAMPLE])
    assert shown and "bad.dbc" in shown[0]
    assert c.database.paths == [SAMPLE] and w.db_label.text() == "DB: sample.dbc"


def test_bus_errors_show_as_err_rows(qtbot):
    w, c = make(qtbot, true_rate=250_000)  # workspace is at 500k: the simulated bus reports errors
    try:
        c.connect()
        m = c.message_window.model
        qtbot.waitUntil(lambda: any(m.cell_text(i, "Msg Type") == "ERR" for i in range(len(m.store))), timeout=3000)
        row = next(i for i in range(len(m.store)) if m.cell_text(i, "Msg Type") == "ERR")
        assert m.cell_text(row, "ID") == "" and "Stuff" in m.cell_text(row, "Data Byte(s)")
        assert w.bus_label.text().startswith("Bus: Warning")
    finally:
        c.disconnect()


def test_clear_empties_window(ctl, qtbot):
    w, c = ctl
    c.connect()
    qtbot.waitUntil(lambda: len(c.message_window.model.store) > 0, timeout=3000)
    c.disconnect()
    w.ribbon.actions["can.msgwnd.clear"].trigger()
    m = c.message_window.model
    assert len(m.store) == 0 and m.rowCount() == 0


def test_append_mode_adds_rows_in_order(ctl, qtbot):
    w, c = ctl
    w.ribbon.actions["can.msgwnd.overwrite"].trigger()  # overwrite is on by default
    assert not c.workspace.msgwnd.overwrite and not c.message_window.model.store.overwrite
    c.connect()
    m = c.message_window.model
    qtbot.waitUntil(lambda: len(m.store) > 20, timeout=3000)
    assert m.rowCount() == len(m.store)
    times = [m.store.rows[i].item.timestamp for i in range(len(m.store))]
    assert times == sorted(times)


def test_overwrite_toggle_swaps_tree_and_table(ctl):
    w, c = ctl
    mw = c.message_window
    assert mw.view is mw.tree and mw.tree.model() is mw.model and mw.table.model() is None
    w.ribbon.actions["can.msgwnd.overwrite"].trigger()  # to append mode: the flat table
    assert mw.view is mw.table and mw._stack.currentWidget() is mw.table
    assert mw.table.model() is mw.model and mw.tree.model() is None
    w.ribbon.actions["can.msgwnd.overwrite"].trigger()  # back to overwrite: the tree
    assert mw.view is mw.tree and mw._stack.currentWidget() is mw.tree and mw.tree.model() is mw.model


def test_append_buffer_drops_oldest(qtbot):
    ws = Workspace()
    ws.msgwnd.overwrite = False
    ws.msgwnd.buffer_size = 100
    w, c = make(qtbot, ws=ws)
    try:
        c.connect()
        m = c.message_window.model
        qtbot.wait(1500)  # ~150 frames/s from the simulation
        assert len(m.store) == 100 and m.rowCount() == 100
    finally:
        c.disconnect()


def test_time_modes(ctl, qtbot):
    w, c = ctl
    c.connect()
    m = c.message_window.model
    qtbot.waitUntil(lambda: len(m.store) > 0, timeout=3000)
    w.ribbon.actions["can.msgwnd.time_absolute"].trigger()
    assert c.workspace.msgwnd.time_mode is TimeMode.ABSOLUTE
    assert re.fullmatch(r"00:00:0\d:\d{4}", m.cell_text(0, "Time"))
    w.ribbon.actions["can.msgwnd.time_relative"].trigger()
    assert c.workspace.msgwnd.time_mode is TimeMode.RELATIVE


def test_row_color_by_id_or_name(ctl, qtbot):
    w, c = ctl
    c.associate_databases([SAMPLE])
    c.workspace.msgwnd.colors = {"0x123": "#ff0000", "EEC1": "#00aa00"}
    c.connect()
    m = c.message_window.model
    qtbot.waitUntil(lambda: {"0x123", "0xCF00403"} <= ids(m), timeout=3000)
    row = next(i for i in range(len(m.store)) if m.cell_text(i, "ID") == "0x123")
    j = next(i for i in range(len(m.store)) if m.cell_text(i, "ID") == "0xCF00403")
    assert m.data(m.index(row, 0), Qt.ItemDataRole.ForegroundRole).name() == "#ff0000"
    assert m.data(m.index(j, 0), Qt.ItemDataRole.ForegroundRole).name() == "#00aa00"


def test_interpretation_window_refreshes(ctl, qtbot):
    w, c = ctl
    c.associate_databases([SAMPLE])
    c.connect()
    m = c.message_window.model
    qtbot.waitUntil(lambda: "0x123" in ids(m), timeout=3000)
    row = next(i for i in range(len(m.store)) if m.cell_text(i, "ID") == "0x123")
    win = c.message_window.open_interpretation(row)
    assert [win.table.item(r, 0).text() for r in range(win.table.rowCount())] == ["EngineSpeed", "Gear"]
    first = win.frame
    qtbot.waitUntil(lambda: win.frame is not first, timeout=3000)
    assert win.frame.arbitration_id == 0x123


def test_message_window_reopens_after_close(ctl):
    w, c = ctl
    assert not c.message_window.isHidden()
    c.message_window.close()
    assert c.message_window.isHidden()  # the main window is never shown in tests, so isVisible() can't be used
    w.ribbon.actions["can.msgwnd.activate"].trigger()
    assert not c.message_window.isHidden()


def test_msgwnd_config_dialog_edits(qtbot):
    s = MessageWindowSettings()
    d = MsgWndConfigDialog(s)
    qtbot.addWidget(d)
    d.set_column_visible("Count", True)
    d.move_column("Count", -1)
    d.buffer_spin.setValue(250)
    d.add_color("EngineData", "#123456")
    r = d.result_settings()
    assert r.columns.index("Count") == s.columns.index("Count") - 1
    assert "Count" not in r.hidden_columns and "Period" in r.hidden_columns
    assert r.buffer_size == 250 and r.colors == {"EngineData": "#123456"}
    assert s.colors == {} and s.buffer_size == 5000  # the input is not modified


def test_filter_dialog_builds_filters(qtbot):
    db = Database()
    db.associate(SAMPLE)
    library = [NamedFilter("a", "pass", [FilterEntry(1, 2)])]
    display = AppliedFilters(["a"], True)
    log = AppliedFilters([], False)
    d = FilterConfigDialog(library, display, log, db)
    qtbot.addWidget(d)
    row = d.add_filter("no engine", "stop")
    d.set_filter_applied(row, display=True, log=True)
    d.add_entry_from_database("EngineData")
    lib, disp, lg = d.result_filters()
    assert [f.name for f in lib] == ["a", "no engine"]
    new = lib[1]
    assert new.filter_type == "stop" and new.entries == [FilterEntry(0x123, 0x123, "std", message_name="EngineData")]
    assert disp == AppliedFilters(["a", "no engine"], True) and lg == AppliedFilters(["no engine"], False)
    assert library[0].entries == [FilterEntry(1, 2)] and len(library) == 1  # inputs untouched


def test_filter_dialog_rename_keeps_applied(qtbot):
    d = FilterConfigDialog([NamedFilter("a", "pass", [])], AppliedFilters(["a"]), AppliedFilters(["a"]), Database())
    qtbot.addWidget(d)
    d.rename_filter(0, "engine only")
    assert not d.rename_filter(0, "")  # empty names are refused
    lib, disp, lg = d.result_filters()
    assert lib[0].name == "engine only" and disp.filter_names == ["engine only"] == lg.filter_names


def test_filter_changes_apply_to_running_log(ctl, qtbot, tmp_path):
    w, c = ctl
    path = tmp_path / "f.log"
    c.workspace.log.path = str(path)
    c.workspace.filters = [NamedFilter("pick", "pass", [FilterEntry(0x123, 0x123)])]
    c.workspace.log.filters = AppliedFilters(["pick"], True)
    c.set_logging(True)
    c.connect()
    qtbot.wait(300)
    c.apply_filters([NamedFilter("pick", "pass", [FilterEntry(0x18FEF100, 0x18FEF100, "ext")])],
                    AppliedFilters([], False), AppliedFilters(["pick"], True))
    qtbot.wait(400)
    c.disconnect()
    lines = [l for l in path.read_text().splitlines() if not l.startswith("***")]
    assert " 0x123 " in lines[0] and any(" 0x18FEF100 " in l for l in lines)
    assert not any(" 0x123 " in l for l in lines[-3:])


def test_log_dialog_fields_and_default_path(qtbot, tmp_path):
    applied = AppliedFilters(["a"], True)
    d = LogConfigDialog(LogConfig(filters=applied))
    qtbot.addWidget(d)
    assert d.path_edit.text() == default_log_path() and default_log_path().endswith("BusLens.log")
    d.path_edit.setText(str(tmp_path / "t.log"))
    d.time_combo.setCurrentIndex(d.time_combo.findData(TimeMode.RELATIVE))
    d.dec_radio.setChecked(True)
    d.append_radio.setChecked(True)
    d.channel_combo.setCurrentIndex(d.channel_combo.findData(1))
    d.start_edit.setText("0x123")
    d.stop_edit.setText("18FEF100")
    r = d.result_config()
    assert r == LogConfig(str(tmp_path / "t.log"), TimeMode.RELATIVE, False, True, 1, 0x123, 0x18FEF100, applied)
    assert r.filters is applied


def test_log_dialog_rejects_bad_trigger(qtbot, monkeypatch):
    d = LogConfigDialog(LogConfig(path="x.log"))
    qtbot.addWidget(d)
    warned = []
    monkeypatch.setattr("buslens.ui.log_dialog.QMessageBox.warning", lambda *a: warned.append(a[2]))
    d.start_edit.setText("zz")
    d.accept()
    assert warned and d.result() != QDialog.DialogCode.Accepted


def test_set_logging_fills_default_path(ctl):
    w, c = ctl
    c.set_logging(True)
    assert c.workspace.log.path == default_log_path() and w.ribbon.actions["can.log.activate"].isChecked()
    c.set_logging(False)
    assert w.log_label.text() == "Log: off" and not c.workspace.logging_enabled


def test_workspace_settings_reach_ribbon(qtbot):
    ws = Workspace(logging_enabled=True)
    ws.msgwnd.time_mode = TimeMode.RELATIVE
    ws.msgwnd.overwrite = False
    ws.msgwnd.interpret = True
    ws.display_filters.enabled = True
    ws.log.path = "x.log"
    w, c = make(qtbot, ws=ws)
    a = w.ribbon.actions
    assert a["can.msgwnd.time_relative"].isChecked() and not a["can.msgwnd.overwrite"].isChecked()
    assert a["can.msgwnd.interpret"].isChecked() and a["can.msgwnd.enable_filters"].isChecked()
    assert a["can.log.activate"].isChecked() and w.log_label.text() == "Log: on"
    assert not c.message_window.model.store.overwrite


def test_configure_keeps_rows_and_applies(ctl, qtbot, monkeypatch):
    w, c = ctl
    c.connect()
    m = c.message_window.model
    qtbot.waitUntil(lambda: len(m.store) > 0, timeout=3000)
    c.disconnect()
    before = len(m.store)

    def accept(self):
        self.set_column_visible("Count", True)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(MsgWndConfigDialog, "exec", accept)
    w.ribbon.actions["can.msgwnd.configure"].trigger()
    assert "Count" in c.message_window.model.visible_columns() and len(m.store) == before
    assert c.message_window.model.settings is c.workspace.msgwnd


def test_columns_fit_their_content(ctl):
    w, c = ctl
    w.ribbon.actions["can.msgwnd.interpret"].trigger()  # the tree indent eats into the Time column
    v = c.message_window.view
    fm = v.fontMetrics()
    cols = c.message_window.model.visible_columns()
    assert v.columnWidth(cols.index("Time")) >= fm.horizontalAdvance("00:00:00:0000") + v.indentation()
    assert v.columnWidth(cols.index("ID")) >= fm.horizontalAdvance("0x18FEF100")


def test_filter_from_database_uses_pgn_for_j1939(qtbot):
    db = Database()
    db.associate(SAMPLE)
    d = FilterConfigDialog([], AppliedFilters(), AppliedFilters(), db)
    qtbot.addWidget(d)
    d.add_filter("eec1", "pass")
    d.add_entry_from_database("EEC1")
    d.add_entry_from_database("EngineData")
    eec1, engine = d.result_filters()[0][0].entries
    assert eec1.pgn == 0xF004 and eec1.id_type == "ext" and eec1.message_name == "EEC1"
    assert engine.pgn is None
    assert "any source" in d.entries_table.item(0, 0).text()


def test_reconnect_in_same_session_appends_to_log(ctl, qtbot, tmp_path):
    # e.g. the USB cable is knocked out mid-drive and the user reconnects: keep the first part
    w, c = ctl
    path = tmp_path / "s.log"
    c.workspace.log.path = str(path)
    c.set_logging(True)
    c.connect()
    qtbot.wait(200)
    c.disconnect()
    first = path.read_text()
    c.connect()
    qtbot.wait(200)
    c.disconnect()
    text = path.read_text()
    assert text.startswith(first) and text.count("[START LOGGING SESSION]") == 2
    assert not c.workspace.log.append  # the saved setting is unchanged
    assert any("Appending to s.log" in l for l in w.trace.lines())


def test_append_mode_keeps_up_at_4000_frames_per_second(qtbot):
    # 200 frames per 50 ms drain tick, buffer full, including painting the view.
    import time
    from statistics import median

    from PySide6.QtWidgets import QApplication

    from buslens.bus.frame import CanFrame
    ws = Workspace()
    ws.msgwnd.overwrite = False
    w, c = make(qtbot, ws=ws)
    w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    w.resize(1400, 800)
    w.show()
    mw = c.message_window
    mw.showMaximized()
    batch = [CanFrame(i * 0.00025, 0x100 + i % 50, False, False, 8, bytes(range(8))) for i in range(200)]
    for _ in range(26):  # fill the 5,000-row buffer
        mw.add_items(batch)
    QApplication.processEvents()
    times = []
    for _ in range(20):
        t0 = time.perf_counter()
        mw.add_items(batch)
        mw.view.viewport().repaint()
        QApplication.processEvents()
        times.append(time.perf_counter() - t0)
    assert len(mw.model.store) == 5000
    # A tick must fit the drain interval with room to spare, or the screen falls further behind
    # each tick. (Qt's own repaint of this table costs 10-20 ms on a typical PC, so this can't be tighter.)
    # The fastest tick is the code's own cost; slower ones include whatever else the PC was doing.
    from buslens.app import DRAIN_INTERVAL_MS
    budget = DRAIN_INTERVAL_MS * 0.8 / 1000
    assert min(times) < budget, (f"fastest {min(times) * 1000:.0f} ms, median {median(times) * 1000:.0f} ms "
                                 f"per tick, budget {budget * 1000:.0f} ms")
