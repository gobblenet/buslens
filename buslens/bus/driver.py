"""The interface every bus driver implements."""

from abc import ABC, abstractmethod
from typing import ClassVar

from buslens.bus.frame import BusErrorEvent, CanFrame, DeviceInfo, FdFrameIgnored


class DriverError(Exception):
    """The driver couldn't do what was asked; the message is shown to the user."""


class ListenOnlyUnavailable(DriverError):
    """Listen-only mode was requested but can't be confirmed on this hardware."""


ReadItem = CanFrame | BusErrorEvent | FdFrameIgnored


class Driver(ABC):
    name: ClassVar[str]

    @abstractmethod
    def list_devices(self) -> list[DeviceInfo]: ...

    @abstractmethod
    def open(self, device: DeviceInfo, bitrate: int, listen_only: bool) -> None: ...

    @abstractmethod
    def read(self, timeout: float) -> list[ReadItem]: ...

    @abstractmethod
    def close(self) -> None: ...

    @property
    @abstractmethod
    def is_open(self) -> bool: ...

    @property
    @abstractmethod
    def description(self) -> str: ...


def format_bitrate(bps: int) -> str:
    """500000 -> '500 kbit/s', 83333 -> '83.333 kbit/s', 1000000 -> '1 Mbit/s'."""
    if bps >= 1_000_000:
        return f"{bps / 1_000_000:g} Mbit/s"
    return f"{bps / 1000:g} kbit/s"
