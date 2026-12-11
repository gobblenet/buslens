import threading

import pytest

from buslens.bus.bitrate_finder import PREFERRED_ORDER, candidate_order, find_bitrate
from buslens.bus.canable import CanableDriver
from buslens.bus.driver import ListenOnlyUnavailable
from buslens.bus.simulation import SimulationDriver
from tests.fakes import FakeCanable


def test_preferred_order_constant():
    assert PREFERRED_ORDER == [500_000, 250_000, 125_000, 1_000_000, 100_000, 83_333, 50_000, 33_333, 20_000, 10_000]


def test_candidate_order_preferred_then_rest_descending():
    assert candidate_order([5_000, 1_000_000, 500_000, 800_000, 83_333, 62_500]) == [
        500_000, 1_000_000, 83_333, 800_000, 62_500, 5_000]


def test_finds_true_rate_and_reports_progress():
    drv = SimulationDriver(250_000)
    log = []
    rate = find_bitrate(drv, drv.list_devices()[0], listen_seconds=0.3,
                        progress=lambda r, o: log.append((r, o)))
    assert rate == 250_000
    assert log[0] == (500_000, "trying")
    assert (500_000, "errors") in log and log[-1] == (250_000, "found")
    assert not drv.is_open


def test_no_traffic_returns_none():
    drv = SimulationDriver(None)
    log = []
    assert find_bitrate(drv, drv.list_devices()[0], listen_seconds=0.02,
                        progress=lambda r, o: log.append((r, o))) is None
    assert (500_000, "no traffic") in log and not drv.is_open


def test_cancel_returns_none_and_closes():
    drv = SimulationDriver(None)
    ev = threading.Event()
    ev.set()
    assert find_bitrate(drv, drv.list_devices()[0], listen_seconds=0.05, cancel=ev) is None
    assert not drv.is_open


def test_always_listen_only_and_legacy_refuses():
    fake = FakeCanable("legacy")
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "X")])
    with pytest.raises(ListenOnlyUnavailable):
        find_bitrate(drv, drv.list_devices()[0], listen_seconds=0.05)
    assert "O" not in fake.commands


def test_v25_canable_opens_silent_for_every_rate():
    fake = FakeCanable("v25")
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "X")])
    assert find_bitrate(drv, drv.list_devices()[0], listen_seconds=0.01) is None
    opens = [c for c in fake.commands if c.startswith("O")]
    assert opens and set(opens) == {"OS"}
