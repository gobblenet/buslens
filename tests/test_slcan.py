import pytest

from buslens.bus.frame import BusErrorEvent, BusState, CanFrame, FdFrameIgnored, ProtocolError
from buslens.bus.slcan import (
    FEEDBACK_ERRORS,
    bitrate_command,
    parse_line,
    parse_version,
    supported_bitrates,
)

V25 = "+Board: Multiboard\tMCU: STM32G431\tDevID: 1128\tFirmware: 2494465\tSlcan: 105\tClock: 160\tChannels: 1\tQuartz: No\tLimits: 512,256,128,128,32,32,16,16"


def test_parse_version_v25():
    fw = parse_version(V25)
    assert fw.is_v25 and fw.slcan_version == 105 and fw.board == "Multiboard" and fw.mcu == "STM32G431"


def test_parse_version_legacy():
    fw = parse_version("V1013")
    assert not fw.is_v25 and fw.slcan_version is None


def test_bitrates_by_firmware():
    assert 83_333 in supported_bitrates(parse_version(V25))
    assert 83_333 not in supported_bitrates(parse_version("V1013"))
    assert bitrate_command(500_000, parse_version("V1013")) == "S6"
    assert bitrate_command(83_333, parse_version(V25)) == "S9"
    with pytest.raises(ValueError):
        bitrate_command(83_333, parse_version("V1013"))


def test_parse_standard_and_extended_frames():
    f = parse_line("t1238401F010000000000", 1.5)
    assert isinstance(f, CanFrame)
    assert (f.arbitration_id, f.is_extended, f.dlc, f.data, f.timestamp) == (
        0x123, False, 8, bytes.fromhex("401F010000000000"), 1.5)
    f = parse_line("T0CF004038000000803E000000", 0.0)
    assert (f.arbitration_id, f.is_extended) == (0x0CF00403, True)


def test_parse_rtr():
    f = parse_line("r3210", 0.0)
    assert f.is_remote and f.dlc == 0 and f.data == b""
    f = parse_line("R0000123A2", 0.0)
    assert f.is_remote and f.is_extended and f.dlc == 2 and f.data == b""


def test_parse_error_report():
    e = parse_line("E2310800C", 0.0)
    assert isinstance(e, BusErrorEvent)
    assert (e.state, e.last_error, e.flags, e.tx_errors, e.rx_errors) == (
        BusState.PASSIVE, ProtocolError.NO_ACK, 0x10, 128, 12)


def test_fd_lines_flagged():
    assert isinstance(parse_line("d1239" + "00" * 12, 0.0), FdFrameIgnored)
    assert isinstance(parse_line("B0CF00403F" + "00" * 64, 0.0), FdFrameIgnored)


@pytest.mark.parametrize("junk", [
    "", "zzz", "L27", "#", "t12", "t1238401F", "t123940000000000000000", "&t1230", "E23",
    "t8001", "TZZZZZZZZ0", "E9310800C", "E2910800C",
])
def test_junk_returns_none(junk):
    assert parse_line(junk, 0.0) is None


def test_feedback_errors_cover_manual_codes():
    assert FEEDBACK_ERRORS["5"] == "HAL error"
    assert set(FEEDBACK_ERRORS) == set("123456789:;<=")
