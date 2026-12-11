from buslens.bus.driver import format_bitrate
from buslens.bus.frame import BusErrorEvent, BusState, CanFrame, ProtocolError


def test_msg_type_codes():
    assert CanFrame(0.0, 0x123, False, False, 8, bytes(8)).msg_type_code == "s"
    assert CanFrame(0.0, 0x18FEF100, True, False, 8, bytes(8)).msg_type_code == "x"
    assert CanFrame(0.0, 0x321, False, True, 0, b"").msg_type_code == "sr"
    assert CanFrame(0.0, 0x1234, True, True, 2, b"").msg_type_code == "xr"


def test_bus_error_describe_matches_manual_example():
    e = BusErrorEvent(0.0, BusState.PASSIVE, ProtocolError.NO_ACK, 0x10, 128, 12)
    assert e.describe() == "Bus Passive, No ACK, Tx timeout; Tx errors 128, Rx errors 12"


def test_bus_error_describe_no_error_no_flags():
    e = BusErrorEvent(0.0, BusState.WARNING, ProtocolError.NONE, 0, 96, 0)
    assert e.describe() == "Bus Warning, No error; Tx errors 96, Rx errors 0"


def test_bus_error_describe_multiple_flags_in_bit_order():
    e = BusErrorEvent(0.0, BusState.BUS_OFF, ProtocolError.CRC, 0x01 | 0x04, 255, 3)
    assert e.describe() == "Bus Off, CRC error, Rx failed, Tx buffer overflow; Tx errors 255, Rx errors 3"


def test_format_bitrate():
    assert format_bitrate(500_000) == "500 kbit/s"
    assert format_bitrate(83_333) == "83.333 kbit/s"
    assert format_bitrate(1_000_000) == "1 Mbit/s"
