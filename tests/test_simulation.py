import time

from buslens.bus.frame import BusErrorEvent, CanFrame, ProtocolError
from buslens.bus.simulation import SimulationDriver


def collect(drv, seconds):
    end = time.perf_counter() + seconds
    out = []
    while time.perf_counter() < end:
        out += drv.read(0.02)
    return out


def test_device_lists_all_bitrates():
    dev = SimulationDriver().list_devices()[0]
    assert (dev.driver, dev.port, dev.firmware) == ("simulation", "SIM", "Simulation")
    assert {500_000, 250_000, 83_333, 5_000} <= set(dev.bitrates)


def test_traffic_at_true_bitrate():
    drv = SimulationDriver(500_000)
    dev = drv.list_devices()[0]
    drv.open(dev, 500_000, listen_only=True)
    items = collect(drv, 0.3)
    drv.close()
    ids = {i.arbitration_id for i in items if isinstance(i, CanFrame)}
    assert {0x123, 0x0CF00403, 0x18FEF100, 0x321} <= ids
    assert all(isinstance(i, CanFrame) for i in items)
    assert not drv.is_open and drv.description == "Simulation"


def test_frames_are_timestamped_in_order_and_rtr_has_no_data():
    drv = SimulationDriver(500_000)
    drv.open(drv.list_devices()[0], 500_000, listen_only=True)
    frames = [i for i in collect(drv, 0.15) if isinstance(i, CanFrame)]
    drv.close()
    stamps = [f.timestamp for f in frames]
    assert stamps == sorted(stamps) and stamps[0] >= 0.0
    rtr = [f for f in frames if f.arbitration_id == 0x321]
    assert rtr and rtr[0].is_remote and rtr[0].data == b"" and rtr[0].dlc == 0
    eng = next(f for f in frames if f.arbitration_id == 0x123)
    rpm = int.from_bytes(eng.data[0:2], "little") / 4
    assert 800 <= rpm <= 3000 and eng.data[2] in (0, 1, 2)


def test_wrong_bitrate_gives_errors_not_frames():
    drv = SimulationDriver(250_000)
    drv.open(drv.list_devices()[0], 500_000, listen_only=True)
    items = collect(drv, 0.3)
    drv.close()
    assert not any(isinstance(i, CanFrame) for i in items)
    assert any(isinstance(i, BusErrorEvent) and i.last_error == ProtocolError.STUFF for i in items)


def test_silent_bus():
    drv = SimulationDriver(None)
    drv.open(drv.list_devices()[0], 500_000, listen_only=True)
    assert collect(drv, 0.2) == []
    drv.close()
