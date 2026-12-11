from datetime import datetime

import pytest

from buslens.bus.frame import CanFrame
from buslens.filters.model import AppliedFilters, FilterEntry, NamedFilter
from buslens.logfile.format import (
    LogHeaderInfo,
    format_data,
    format_footer,
    format_header,
    format_id,
    format_log_line,
)
from buslens.logfile.writer import LogConfig, LogError, LogWriter
from buslens.timefmt import TimeMode

HEADER_ABS = LogHeaderInfo(True, TimeMode.ABSOLUTE, [(1, "Simulation", 500_000)], [])
START = datetime(2026, 12, 11, 9, 5, 3)


def f(t, i, data=b"\x00", ch=1):
    return CanFrame(t, i, i > 0x7FF, False, len(data), data, channel=ch)


def logged_ids(path):
    lines = path.read_text().splitlines()
    first = lines.index("***<Time><Tx/Rx><Channel><CAN ID><Type><DLC><DataBytes>***") + 1
    body = [l for l in lines[first:] if l and not l.startswith("***")]
    return [int(l.split()[3], 16) for l in body]


def run_writer(path, config, frames, library=()):
    w = LogWriter(config, HEADER_ABS, START, list(library), print)
    w.start()
    for fr in frames:
        w.submit(fr)
    w.stop()


def test_id_and_data_formats():
    assert format_id(0x099, True) == "0x099" and format_id(0x18FEF100, True) == "0x18FEF100"
    assert format_id(0x099, False) == "0153"
    assert format_data(b"\x01\xff", True) == "01 FF " and format_data(b"\x01\xff", False) == "001 255"
    assert format_data(b"", True) == ""


def test_log_lines():
    z = CanFrame(0.0, 0x099, False, False, 8, bytes(8))
    assert format_log_line(z, "14:19:11:4184", True) == "14:19:11:4184 Rx 1 0x099 s 8 00 00 00 00 00 00 00 00 "
    assert format_log_line(z, "t", False) == "t Rx 1 0153 s 8 000 000 000 000 000 000 000 000"
    assert format_log_line(CanFrame(0.0, 0x18FEF100, True, False, 2, b"\x01\xff"), "t", True) == "t Rx 1 0x18FEF100 x 2 01 FF "
    assert format_log_line(CanFrame(0.0, 0x321, False, True, 0, b""), "t", True) == "t Rx 1 0x321 sr 0 "


def test_header_and_footer():
    info = LogHeaderInfo(True, TimeMode.SYSTEM, [(1, "CANable 2.5 (Slcan 105) COM21", 500_000)], [r"C:\dbc\truck.dbc"])
    assert format_header(info, datetime(2026, 12, 11, 9, 5, 3, 42_000)) == [
        "***BUSMASTER Ver 3.2.2***", "***PROTOCOL CAN***",
        "***NOTE: PLEASE DO NOT EDIT THIS DOCUMENT***", "***[START LOGGING SESSION]***",
        "***START DATE AND TIME 11:12:2026 9:5:3:42***", "***HEX***", "***SYSTEM MODE***",
        "***START CHANNEL BAUD RATE***", "***CHANNEL 1 - CANable 2.5 (Slcan 105) COM21 - 500000 bps***",
        "***END CHANNEL BAUD RATE***", "***START DATABASE FILES***", r"***C:\dbc\truck.dbc***",
        "***END DATABASE FILES***", "***<Time><Tx/Rx><Channel><CAN ID><Type><DLC><DataBytes>***"]
    assert format_footer(datetime(2026, 12, 11, 9, 6, 0, 711_000)) == [
        "***END DATE AND TIME 11:12:2026 9:6:0:711***", "***[STOP LOGGING SESSION]***", ""]


def test_header_dec_and_modes():
    for mode, text in [(TimeMode.ABSOLUTE, "***ABSOLUTE MODE***"), (TimeMode.RELATIVE, "***RELATIVE MODE***")]:
        lines = format_header(LogHeaderInfo(False, mode, [], []), START)
        assert "***DEC***" in lines and text in lines


def test_writer_bytes_crlf(tmp_path):
    p = tmp_path / "a.log"
    errors = []
    times = iter([datetime(2026, 12, 11, 9, 5, 3, 42_000), datetime(2026, 12, 11, 9, 6, 0, 711_000)])
    w = LogWriter(LogConfig(str(p), TimeMode.ABSOLUTE), HEADER_ABS, START, [], errors.append,
                  now=lambda: next(times))
    w.start()
    w.submit(CanFrame(1.5, 0x123, False, False, 1, b"\x2a"))
    w.stop()
    text = p.read_bytes().decode("ascii")
    assert text.startswith("***BUSMASTER Ver 3.2.2***\r\n***PROTOCOL CAN***\r\n")
    assert "\r\n00:00:01:5000 Rx 1 0x123 s 1 2A \r\n" in text
    assert text.endswith("***END DATE AND TIME 11:12:2026 9:6:0:711***\r\n***[STOP LOGGING SESSION]***\r\n\r\n")
    assert "\n" not in text.replace("\r\n", "") and errors == []


def test_relative_mode_is_delta_from_previous_logged_frame(tmp_path):
    p = tmp_path / "r.log"
    run_writer(p, LogConfig(str(p), TimeMode.RELATIVE), [f(1.0, 0x100), f(1.25, 0x101)])
    times = [l.split()[0] for l in p.read_text().splitlines() if l.endswith("00 ")]
    assert times == ["00:00:00:0000", "00:00:00:2500"]


def test_overwrite_replaces_and_append_adds_second_session(tmp_path):
    p = tmp_path / "a.log"
    run_writer(p, LogConfig(str(p)), [f(0.1, 0x100)])
    run_writer(p, LogConfig(str(p)), [f(0.1, 0x101)])
    assert p.read_text().count("***[START LOGGING SESSION]***") == 1 and logged_ids(p) == [0x101]
    run_writer(p, LogConfig(str(p), append=True), [f(0.2, 0x102)])
    assert p.read_text().count("***[START LOGGING SESSION]***") == 2 and logged_ids(p) == [0x101, 0x102]


def test_start_trigger(tmp_path):
    p = tmp_path / "s.log"
    run_writer(p, LogConfig(str(p), start_trigger_id=0x200), [f(0.1, 0x100), f(0.2, 0x200), f(0.3, 0x100)])
    assert logged_ids(p) == [0x200, 0x100]


def test_stop_trigger(tmp_path):
    p = tmp_path / "t.log"
    run_writer(p, LogConfig(str(p), stop_trigger_id=0x300), [f(0.1, 0x100), f(0.2, 0x300), f(0.3, 0x100)])
    assert logged_ids(p) == [0x100, 0x300]


def test_filters_applied(tmp_path):
    p = tmp_path / "f.log"
    lib = [NamedFilter("nodiag", "stop", [FilterEntry(0x7DF, 0x7DF)])]
    cfg = LogConfig(str(p), filters=AppliedFilters(["nodiag"], True))
    run_writer(p, cfg, [f(0.1, 0x7DF), f(0.2, 0x123)], lib)
    assert logged_ids(p) == [0x123]


def test_channel_applied(tmp_path):
    p = tmp_path / "c.log"
    run_writer(p, LogConfig(str(p), channel=2), [f(0.1, 0x100, ch=1), f(0.2, 0x101, ch=2)])
    assert logged_ids(p) == [0x101]


def test_many_frames_all_logged_in_order(tmp_path):
    p = tmp_path / "m.log"
    frames = [f(i / 1000, 0x100 + i % 50) for i in range(5000)]
    run_writer(p, LogConfig(str(p)), frames)
    assert logged_ids(p) == [fr.arbitration_id for fr in frames]


def test_start_raises_log_error_for_unwritable_path(tmp_path):
    w = LogWriter(LogConfig(str(tmp_path / "missing_dir" / "x.log")), HEADER_ABS, datetime.now(), [], print)
    with pytest.raises(LogError, match="Can't open log file"):
        w.start()
