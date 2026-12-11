"""Simulation driver: generates realistic traffic in-process, no hardware needed.

Traffic only appears when opened at `true_bitrate`; any other rate produces
stuff-error reports, like a real controller listening at the wrong speed.
That lets the bitrate finder be exercised without a vehicle.
"""

import math
import time
from typing import Callable, ClassVar

from buslens.bus.driver import Driver, ReadItem
from buslens.bus.frame import BusErrorEvent, BusState, CanFrame, DeviceInfo, ProtocolError
from buslens.bus.slcan import LEGACY_BITRATES, V25_EXTRA_BITRATES

ERROR_PERIOD = 0.1


def _engine_data(t: float) -> bytes:
    rpm = 1900 + 1100 * math.sin(t)  # sweeps 800..3000 rpm
    gear = int(t / 2) % 3
    return int(rpm * 4).to_bytes(2, "little") + bytes([gear, 0, 0, 0, 0, 0])


def _eec1_data(t: float) -> bytes:
    rpm = 1900 + 1100 * math.sin(t)
    return bytes([0xF0, 0x7D, 0x7D]) + int(rpm * 8).to_bytes(2, "little") + bytes([0, 0xF0, 0x7D])


def _ccvs_data(t: float) -> bytes:
    speed = int((40 + 20 * math.sin(t / 3)) * 256)  # km/h, 1/256 resolution
    return bytes([0xF3]) + speed.to_bytes(2, "little") + bytes([0, 0, 0, 0, 0])


# (arbitration_id, extended, remote, dlc, period_s, data_fn)
SCHEDULE = (
    (0x123, False, False, 8, 0.010, _engine_data),
    (0x0CF00403, True, False, 8, 0.020, _eec1_data),
    (0x18FEF100, True, False, 8, 0.100, _ccvs_data),
    (0x321, False, True, 0, 1.000, None),
)


class SimulationDriver(Driver):
    name: ClassVar[str] = "Simulation"

    def __init__(self, true_bitrate: int | None = 500_000,
                 clock: Callable[[], float] = time.perf_counter):
        self._true_bitrate = true_bitrate
        self._clock = clock
        self._open = False
        self._traffic = False
        self._t0 = 0.0
        self._next_due: list[float] = []
        self._next_error = 0.0

    def list_devices(self) -> list[DeviceInfo]:
        rates = sorted({*LEGACY_BITRATES, *V25_EXTRA_BITRATES}, reverse=True)
        return [DeviceInfo("simulation", "SIM", "0", "Simulation", tuple(rates))]

    def open(self, device: DeviceInfo, bitrate: int, listen_only: bool) -> None:
        self._t0 = self._clock()
        self._traffic = self._true_bitrate is not None and bitrate == self._true_bitrate
        self._next_due = [0.0] * len(SCHEDULE)
        self._next_error = 0.0
        self._open = True

    def read(self, timeout: float) -> list[ReadItem]:
        if not self._open:
            return []
        now = self._clock() - self._t0
        wait = max(0.0, min(timeout, self._next_event() - now))
        if wait:
            time.sleep(wait)
            now = self._clock() - self._t0
        return self._due_items(now)

    def close(self) -> None:
        self._open = False

    @property
    def is_open(self) -> bool:
        return self._open

    @property
    def description(self) -> str:
        return "Simulation"

    def _next_event(self) -> float:
        if self._traffic:
            return min(self._next_due)
        if self._true_bitrate is not None:
            return self._next_error
        return math.inf

    def _due_items(self, now: float) -> list[ReadItem]:
        items: list[ReadItem] = []
        if self._traffic:
            for i, (can_id, ext, rtr, dlc, period, data_fn) in enumerate(SCHEDULE):
                while self._next_due[i] <= now:
                    t = self._next_due[i]
                    data = b"" if rtr else data_fn(t)
                    items.append(CanFrame(t, can_id, ext, rtr, dlc, data))
                    self._next_due[i] += period
            items.sort(key=lambda f: f.timestamp)
        elif self._true_bitrate is not None:
            while self._next_error <= now:
                items.append(BusErrorEvent(self._next_error, BusState.WARNING, ProtocolError.STUFF,
                                           0x01, 0, 96))
                self._next_error += ERROR_PERIOD
        return items
