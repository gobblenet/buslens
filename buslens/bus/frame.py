"""Data carried from the bus to the rest of the app."""

from dataclasses import dataclass
from enum import Enum, IntEnum


class Direction(Enum):
    RX = "Rx"
    TX = "Tx"


@dataclass(frozen=True, slots=True)
class CanFrame:
    timestamp: float  # seconds since connect
    arbitration_id: int
    is_extended: bool
    is_remote: bool
    dlc: int
    data: bytes
    channel: int = 1
    direction: Direction = Direction.RX

    @property
    def msg_type_code(self) -> str:
        """BUSMASTER's type code: s, x, sr or xr."""
        code = "x" if self.is_extended else "s"
        return code + "r" if self.is_remote else code


class BusState(IntEnum):
    ACTIVE = 0
    WARNING = 1
    PASSIVE = 2
    BUS_OFF = 3


class ProtocolError(IntEnum):
    NONE = 0
    STUFF = 1
    FORM = 2
    NO_ACK = 3
    BIT_RECESSIVE = 4
    BIT_DOMINANT = 5
    CRC = 6


STATE_NAMES = {
    BusState.ACTIVE: "Bus Active",
    BusState.WARNING: "Bus Warning",
    BusState.PASSIVE: "Bus Passive",
    BusState.BUS_OFF: "Bus Off",
}

ERROR_NAMES = {
    ProtocolError.NONE: "No error",
    ProtocolError.STUFF: "Stuff error",
    ProtocolError.FORM: "Form error",
    ProtocolError.NO_ACK: "No ACK",
    ProtocolError.BIT_RECESSIVE: "Bit recessive error",
    ProtocolError.BIT_DOMINANT: "Bit dominant error",
    ProtocolError.CRC: "CRC error",
}

FLAG_NAMES = (
    (0x01, "Rx failed"),
    (0x02, "Tx failed"),
    (0x04, "Tx buffer overflow"),
    (0x08, "USB overflow"),
    (0x10, "Tx timeout"),
)


@dataclass(frozen=True, slots=True)
class BusErrorEvent:
    timestamp: float
    state: BusState
    last_error: ProtocolError
    flags: int
    tx_errors: int
    rx_errors: int
    channel: int = 1

    def describe(self) -> str:
        parts = [STATE_NAMES[self.state], ERROR_NAMES[self.last_error]]
        parts += [name for bit, name in FLAG_NAMES if self.flags & bit]
        return f"{', '.join(parts)}; Tx errors {self.tx_errors}, Rx errors {self.rx_errors}"


@dataclass(frozen=True, slots=True)
class FdFrameIgnored:
    timestamp: float


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    driver: str  # "canable" or "simulation"
    port: str
    serial_number: str
    firmware: str
    bitrates: tuple[int, ...]
