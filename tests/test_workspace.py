import json

from buslens.filters.model import AppliedFilters, FilterEntry, NamedFilter
from buslens.timefmt import TimeMode
from buslens.workspace import (
    DEFAULT_COLUMNS,
    AppSettings,
    Workspace,
    load_app_settings,
    load_workspace,
    save_app_settings,
    save_workspace,
)


def test_defaults():
    ws = Workspace()
    assert ws.listen_only and ws.bitrate == 500_000 and ws.driver == "simulation"
    assert ws.msgwnd.overwrite and ws.msgwnd.buffer_size == 5000 and ws.msgwnd.time_mode is TimeMode.SYSTEM
    assert ws.msgwnd.columns == DEFAULT_COLUMNS and ws.msgwnd.hidden_columns == ["Count", "Period"]
    assert ws.hex_mode and ws.show_trace and ws.show_status and not ws.logging_enabled


def test_round_trip(tmp_path):
    ws = Workspace(driver="canable", device_serial="20A1338C36305011", bitrate=250_000, databases=[r"C:\a.dbc"],
                   filters=[NamedFilter("n", "stop", [FilterEntry(0x700, 0x7FF)])],
                   display_filters=AppliedFilters(["n"], True))
    ws.log.start_trigger_id = 0x200
    ws.log.time_mode = TimeMode.RELATIVE
    ws.log.filters = AppliedFilters(["n"], True)
    ws.msgwnd.colors["0x123"] = "#FF0000"
    ws.msgwnd.time_mode = TimeMode.ABSOLUTE
    ws.geometry["main"] = "AAAA"
    save_workspace(ws, str(tmp_path / "w.json"))
    loaded, warnings = load_workspace(str(tmp_path / "w.json"))
    assert loaded == ws and warnings == []
    assert json.loads((tmp_path / "w.json").read_text())["version"] == 1


def test_corrupt_json_gives_defaults_and_warning(tmp_path):
    p = tmp_path / "w.json"
    p.write_text("{not json")
    ws, warnings = load_workspace(str(p))
    assert ws == Workspace() and warnings and "w.json" in warnings[0]


def test_missing_file_gives_defaults_and_warning(tmp_path):
    ws, warnings = load_workspace(str(tmp_path / "nope.json"))
    assert ws == Workspace() and "nope.json" in warnings[0]


def test_bad_field_type_falls_back_per_field(tmp_path):
    p = tmp_path / "w.json"
    p.write_text('{"version": 1, "bitrate": "fast", "listen_only": false, "filters": [{"bogus": 1}]}')
    ws, warnings = load_workspace(str(p))
    assert ws.bitrate == 500_000 and ws.listen_only is False and ws.filters == []
    assert "Workspace field 'bitrate' was invalid; using the default" in warnings
    assert any("filters" in w for w in warnings)


def test_unknown_keys_ignored(tmp_path):
    p = tmp_path / "w.json"
    p.write_text('{"version": 1, "future_thing": 5}')
    ws, warnings = load_workspace(str(p))
    assert ws == Workspace() and warnings == []


def test_recent_list_capped(tmp_path):
    s = AppSettings(last_workspace="w0.json", recent=[f"w{i}.json" for i in range(7)])
    save_app_settings(s, tmp_path / "sub" / "s.json")
    loaded = load_app_settings(tmp_path / "sub" / "s.json")
    assert loaded.recent == [f"w{i}.json" for i in range(5)] and loaded.last_workspace == "w0.json"


def test_app_settings_missing_or_corrupt(tmp_path):
    assert load_app_settings(tmp_path / "none.json") == AppSettings()
    (tmp_path / "bad.json").write_text("[")
    assert load_app_settings(tmp_path / "bad.json") == AppSettings()


def test_out_of_range_message_window_settings_are_repaired(tmp_path):
    import json
    from buslens.workspace import DEFAULT_COLUMNS, load_workspace
    p = tmp_path / "w.json"
    p.write_text(json.dumps({"msgwnd": {"overwrite": False, "buffer_size": -1, "columns": [],
                                        "hidden_columns": list(DEFAULT_COLUMNS)}, "bitrate": -5}))
    ws, warnings = load_workspace(str(p))
    assert ws.msgwnd.buffer_size == 100 and not ws.msgwnd.overwrite
    assert ws.msgwnd.columns == DEFAULT_COLUMNS and ws.msgwnd.hidden_columns == ["Count", "Period"]
    assert ws.bitrate == 500_000 and any("bitrate" in w for w in warnings)


def test_unknown_columns_are_dropped(tmp_path):
    import json
    from buslens.workspace import load_workspace
    p = tmp_path / "w.json"
    p.write_text(json.dumps({"msgwnd": {"columns": ["ID", "Bogus", "ID", "Time"], "buffer_size": 10**9}}))
    ws, _ = load_workspace(str(p))
    assert ws.msgwnd.columns == ["ID", "Time"] and ws.msgwnd.buffer_size == 100_000
