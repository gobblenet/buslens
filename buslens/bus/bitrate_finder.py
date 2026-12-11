"""Find a bus's bitrate by listening silently at each candidate rate.

Always opens in listen-only mode, so it is safe on a live vehicle: the
adapter never ACKs or sends error frames while probing.
"""

import threading
import time
from typing import Callable, Iterable

from buslens.bus.driver import Driver
from buslens.bus.frame import BusErrorEvent, CanFrame, DeviceInfo, ProtocolError

PREFERRED_ORDER = [500_000, 250_000, 125_000, 1_000_000, 100_000, 83_333, 50_000, 33_333, 20_000, 10_000]


def candidate_order(supported: Iterable[int]) -> list[int]:
    """Common vehicle rates first, then any other supported rates, fastest first."""
    supported = set(supported)
    first = [r for r in PREFERRED_ORDER if r in supported]
    rest = sorted(supported - set(first), reverse=True)
    return first + rest


def find_bitrate(driver: Driver, device: DeviceInfo, *,
                 listen_seconds: float = 1.0,
                 min_frames: int = 5,
                 enough_frames: int = 20,
                 cancel: threading.Event | None = None,
                 progress: Callable[[int, str], None] | None = None) -> int | None:
    report = progress or (lambda rate, outcome: None)
    for rate in candidate_order(device.bitrates):
        if cancel is not None and cancel.is_set():
            return None
        report(rate, "trying")
        frames = 0
        protocol_errors = False
        driver.open(device, rate, listen_only=True)
        try:
            deadline = time.monotonic() + listen_seconds
            while time.monotonic() < deadline and frames < enough_frames:
                if cancel is not None and cancel.is_set():
                    return None
                for item in driver.read(min(0.05, listen_seconds)):
                    if isinstance(item, CanFrame):
                        frames += 1
                    elif isinstance(item, BusErrorEvent) and item.last_error != ProtocolError.NONE:
                        protocol_errors = True
        finally:
            driver.close()
        if frames >= min_frames and not protocol_errors:
            report(rate, "found")
            return rate
        report(rate, "errors" if protocol_errors else "no traffic")
    return None
