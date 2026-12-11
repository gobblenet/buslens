import pytest

from buslens.bus.canable import CanableDriver
from buslens.bus.driver import DriverError, ListenOnlyUnavailable
from buslens.bus.frame import BusErrorEvent, CanFrame
from tests.fakes import FakeCanable


def make(firmware, **kw):
    fake = FakeCanable(firmware, **kw)
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "20A1338C36305011")])
    return fake, drv, drv.list_devices()[0]


def test_list_devices_probes_firmware():
    fake, drv, dev = make("v25")
    assert (dev.port, dev.serial_number, dev.firmware) == ("COM21", "20A1338C36305011", "CANable 2.5 (Slcan 105)")
    assert 83_333 in dev.bitrates and fake.closed


def test_list_devices_legacy_and_busy_port():
    fake, drv, dev = make("legacy")
    assert dev.firmware == "slcan (legacy)" and 83_333 not in dev.bitrates and 500_000 in dev.bitrates

    def busy(port):
        raise OSError("access denied")
    drv = CanableDriver(port_factory=busy, port_lister=lambda: [("COM21", "X")])
    dev = drv.list_devices()[0]
    assert dev.firmware == "unavailable (port in use)" and dev.bitrates == ()


def test_v25_listen_only_sequence():
    fake, drv, dev = make("v25")
    drv.open(dev, 500_000, listen_only=True)
    assert fake.commands[-6:] == ["C", "V", "S6", "MF", "ME", "OS"]
    assert drv.description == "CANable 2.5 (Slcan 105) COM21" and drv.is_open


def test_v25_normal_sequence():
    fake, drv, dev = make("v25")
    drv.open(dev, 250_000, listen_only=False)
    assert fake.commands[-6:] == ["C", "V", "S5", "MF", "ME", "ON"]


def test_legacy_normal_sequence():
    fake, drv, dev = make("legacy")
    drv.open(dev, 500_000, listen_only=False)
    assert fake.commands[-4:] == ["C", "V", "S6", "O"]
    assert drv.description == "CANable slcan COM21"


def test_legacy_listen_only_refused_and_nothing_opened():
    fake, drv, dev = make("legacy")
    with pytest.raises(ListenOnlyUnavailable, match="can't confirm listen-only"):
        drv.open(dev, 500_000, listen_only=True)
    assert "O" not in fake.commands and "OS" not in fake.commands and fake.closed and not drv.is_open


def test_unsupported_bitrate_on_legacy():
    fake, drv, dev = make("legacy")
    with pytest.raises(DriverError, match="83.333 kbit/s"):
        drv.open(dev, 83_333, listen_only=False)
    assert fake.closed and not drv.is_open


def test_feedback_error_reported():
    fake, drv, dev = make("v25", reject={"S6": "5"})
    with pytest.raises(DriverError, match="HAL error"):
        drv.open(dev, 500_000, listen_only=True)
    assert fake.closed and not drv.is_open


def test_read_handles_split_lines_and_noise():
    fake, drv, dev = make("v25")
    drv.open(dev, 500_000, listen_only=True)
    fake.inject("t1238401F01")
    first = drv.read(0.01)
    fake.inject("0000000000\r\a#\rL27\rzzz\rT0CF004038000000803E000000\rE2310800C\r")
    items = first + drv.read(0.01)
    frames = [i for i in items if isinstance(i, CanFrame)]
    assert [f.arbitration_id for f in frames] == [0x123, 0x0CF00403]
    assert any(isinstance(i, BusErrorEvent) for i in items)


def test_timestamps_are_seconds_since_open():
    fake = FakeCanable("v25")
    now = [100.0]
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "X")], clock=lambda: now[0])
    drv.open(drv.list_devices()[0], 500_000, listen_only=True)
    now[0] = 101.25
    fake.inject("t1230\r")
    assert drv.read(0.01)[0].timestamp == pytest.approx(1.25)


def test_unplug_raises_driver_error_and_closes():
    fake, drv, dev = make("v25")
    drv.open(dev, 500_000, listen_only=True)
    fake.unplug()
    with pytest.raises(DriverError, match="disconnected"):
        drv.read(0.01)
    assert not drv.is_open


def test_close_sends_C():
    fake, drv, dev = make("v25")
    drv.open(dev, 500_000, listen_only=True)
    drv.close()
    assert fake.commands[-1] == "C" and fake.closed and not drv.is_open


# --- review fixes ----------------------------------------------------------------
def test_unconfirmed_listen_only_is_refused_and_channel_closed():
    # After MF every command must answer '#'. A bare CR to OS is not proof of silent mode.
    fake, drv, dev = make("v25", bare={"OS"})
    with pytest.raises(DriverError, match="confirm"):
        drv.open(dev, 500_000, listen_only=True)
    assert not drv.is_open and fake.closed and fake.commands[-1] == "C"


def test_rejected_listen_only_stays_offline():
    fake, drv, dev = make("v25", reject={"OS": "6"})
    with pytest.raises(DriverError):
        drv.open(dev, 500_000, listen_only=True)
    assert not drv.is_open and fake.closed and "O" not in fake.commands and "ON" not in fake.commands


@pytest.mark.parametrize("rate", [None, 123_456])
def test_bad_bitrate_is_a_driver_error_and_closes_port(rate):
    fake, drv, dev = make("v25")
    with pytest.raises(DriverError, match="isn't supported"):
        drv.open(dev, rate, listen_only=True)
    assert fake.closed and not drv.is_open


def test_unexpected_error_during_open_closes_port(monkeypatch):
    fake, drv, dev = make("v25")
    monkeypatch.setattr("buslens.bus.slcan.bitrate_command", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        drv.open(dev, 500_000, listen_only=True)
    assert fake.closed and not drv.is_open


def test_read_does_not_reconfigure_port_each_time():
    fake, drv, dev = make("v25")
    drv.open(dev, 500_000, listen_only=True)
    before = fake.timeout_sets
    for _ in range(20):
        drv.read(0.05)
    assert fake.timeout_sets - before <= 1
