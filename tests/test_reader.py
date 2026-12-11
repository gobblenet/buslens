import queue
import time

from buslens.bus.canable import CanableDriver
from buslens.bus.driver import Driver
from buslens.bus.frame import CanFrame, DeviceInfo, FdFrameIgnored
from buslens.bus.reader import BusReader, ReaderStopped, TraceNote
from buslens.bus.simulation import SimulationDriver
from tests.fakes import FakeCanable


def drain(q):
    out = []
    while True:
        try:
            out.append(q.get_nowait())
        except queue.Empty:
            return out


class FdOnlyDriver(Driver):
    name = "FD"

    def __init__(self):
        self._open = True

    def list_devices(self):
        return [DeviceInfo("fd", "X", "0", "", (500_000,))]

    def open(self, device, bitrate, listen_only):
        self._open = True

    def read(self, timeout):
        time.sleep(0.005)
        return [FdFrameIgnored(0.0)]

    def close(self):
        self._open = False

    @property
    def is_open(self):
        return self._open

    @property
    def description(self):
        return "FD"


def test_frames_go_to_display_and_log():
    drv = SimulationDriver(500_000)
    drv.open(drv.list_devices()[0], 500_000, True)
    q = queue.SimpleQueue()
    logged = []
    r = BusReader(drv, q)
    r.set_log_sink(logged.append)
    r.start()
    assert r.running
    time.sleep(0.2)
    r.stop()
    items = drain(q)
    assert any(isinstance(i, CanFrame) for i in items) and logged
    assert all(isinstance(i, CanFrame) for i in logged)
    assert isinstance(items[-1], ReaderStopped) and items[-1].reason == ""
    assert not drv.is_open and not r.running


def test_log_sink_can_be_removed():
    drv = SimulationDriver(500_000)
    drv.open(drv.list_devices()[0], 500_000, True)
    q = queue.SimpleQueue()
    logged = []
    r = BusReader(drv, q)
    r.set_log_sink(logged.append)
    r.start()
    time.sleep(0.1)
    r.set_log_sink(None)
    count = len(logged)
    time.sleep(0.1)
    r.stop()
    assert len(logged) <= count + 20  # at most one in-flight batch after removal


def test_driver_error_stops_reader_with_reason():
    fake = FakeCanable("v25")
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "X")])
    drv.open(drv.list_devices()[0], 500_000, True)
    q = queue.SimpleQueue()
    r = BusReader(drv, q)
    r.start()
    fake.unplug()
    time.sleep(0.2)
    items = drain(q)
    assert isinstance(items[-1], ReaderStopped) and "disconnected" in items[-1].reason
    assert not r.running
    r.stop()  # stopping an already-stopped reader is harmless
    assert sum(isinstance(i, ReaderStopped) for i in drain(q)) == 0


def test_fd_note_once_per_session():
    q = queue.SimpleQueue()
    r = BusReader(FdOnlyDriver(), q)
    r.start()
    time.sleep(0.1)
    r.stop()
    items = drain(q)
    notes = [i for i in items if isinstance(i, TraceNote)]
    assert notes == [TraceNote("CAN FD frames seen on the bus; BusLens shows classic CAN only.")]


class BrokenDriver(FdOnlyDriver):
    def read(self, timeout):
        raise ValueError("parser bug")


def test_unexpected_error_stops_reader_with_reason():
    drv = BrokenDriver()
    q = queue.SimpleQueue()
    r = BusReader(drv, q)
    r.start()
    deadline = time.monotonic() + 2
    while r.running and time.monotonic() < deadline:
        time.sleep(0.01)
    stopped = [i for i in drain(q) if isinstance(i, ReaderStopped)]
    assert stopped and "parser bug" in stopped[0].reason and not drv.is_open
