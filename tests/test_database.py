import pytest

from buslens.bus.frame import CanFrame
from buslens.db.database import Database, DatabaseError, SignalValue, pgn_of
from tests.paths import CONFLICT, SAMPLE, SAMPLE_BYTES


def frame(i, ext, data):
    return CanFrame(0.0, i, ext, False, len(data), data)


def test_pgn_of():
    assert pgn_of(0x0CF00403) == 0xF004
    assert pgn_of(0x18FEF100) == 0xFEF1
    assert pgn_of(0x18EAFF00) == 0xEA00


def test_decode_standard_with_value_table():
    db = Database()
    assert db.associate(SAMPLE) == []
    sig = {s.name: s for s in db.decode(frame(0x123, False, bytes([0x40, 0x1F, 0x01, 0, 0, 0, 0, 0])))}
    assert sig["EngineSpeed"].physical == 2000.0 and sig["EngineSpeed"].display == "2000 rpm"
    assert sig["Gear"].raw == 1 and sig["Gear"].text == "First" and sig["Gear"].display == "First"


def test_signal_value_display_without_unit():
    assert SignalValue("X", 3, 3, "", None).display == "3"


def test_j1939_pgn_fallback_any_source_address():
    db = Database()
    db.associate(SAMPLE)
    f = frame(0x0CF00403, True, bytes([0, 0, 0, 0x80, 0x3E, 0, 0, 0]))
    assert db.message_name(f) == "EEC1"
    assert db.decode(f)[0].physical == 2000.0
    assert db.message_name(frame(0x18F00400, True, bytes(8))) == "EEC1"   # other priority
    assert db.message_name(frame(0x0F004, False, bytes(8))) == ""           # std frames never use PGN fallback


def test_unknown_frame():
    db = Database()
    db.associate(SAMPLE)
    unknown = frame(0x456, False, bytes(8))
    assert db.message_name(unknown) == "" and db.decode(unknown) is None


def test_conflict_first_wins_with_warning():
    db = Database()
    db.associate(SAMPLE)
    assert db.associate(CONFLICT) == ["ID 0x123 is defined in sample.dbc and conflict.dbc; using sample.dbc"]
    assert db.message_name(frame(0x123, False, bytes(8))) == "EngineData"
    assert db.paths == [SAMPLE, CONFLICT]


def test_associating_same_file_twice_is_a_no_op():
    db = Database()
    db.associate(SAMPLE)
    assert db.associate(SAMPLE) == [] and db.paths == [SAMPLE]


def test_dissociate():
    db = Database()
    db.associate(SAMPLE)
    db.dissociate(SAMPLE)
    assert db.paths == [] and db.message_name(frame(0x123, False, bytes(8))) == ""


def test_messages_lists_all_loaded():
    db = Database()
    db.associate(SAMPLE)
    assert sorted(m.name for m in db.messages()) == ["EEC1", "EngineData"]


def test_short_frame_decodes_available_signals_or_none():
    db = Database()
    db.associate(SAMPLE)
    result = db.decode(frame(0x123, False, bytes([0x40, 0x1F])))
    assert result is None or [s.name for s in result] == ["EngineSpeed"]


def test_invalid_dbc_raises_database_error(tmp_path):
    p = tmp_path / "bad.dbc"
    p.write_text("BO_ nonsense")
    with pytest.raises(DatabaseError, match="bad.dbc"):
        Database().associate(str(p))


def test_missing_file_raises_database_error(tmp_path):
    with pytest.raises(DatabaseError):
        Database().associate(str(tmp_path / "gone.dbc"))


def test_latin1_dbc_loads(tmp_path):
    p = tmp_path / "l1.dbc"
    p.write_bytes(SAMPLE_BYTES + b'\nCM_ BO_ 291 "Drehzahl \xe9";\n')
    assert Database().associate(str(p)) == []


def test_large_and_scaled_values_display_exactly():
    from buslens.db.database import SignalValue, format_physical
    assert SignalValue("Odometer", 0, 845123.625, "km", None).display == "845123.625 km"
    assert SignalValue("EngineHours", 0, 1234567.0, "h", None).display == "1234567 h"
    assert format_physical(0.1 * 3) == "0.3" and format_physical(-40) == "-40"
