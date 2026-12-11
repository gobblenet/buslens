"""The slcan text protocol spoken by CANable adapters.

Covers stock (legacy) slcan firmware and ElmueSoft's CANable 2.5 firmware.
Reference: "User & Developer Manual.htm", Slcan section, at
https://github.com/Elmue/CANable-2.5-firmware-Slcan-and-Candlelight
"""

from dataclasses import dataclass

from buslens.bus.frame import BusErrorEvent, BusState, CanFrame, FdFrameIgnored, ProtocolError

LEGACY_BITRATES: dict[int, str] = {
    10_000: "S0",
    20_000: "S1",
    50_000: "S2",
    100_000: "S3",
    125_000: "S4",
    250_000: "S5",
    500_000: "S6",
    800_000: "S7",
    1_000_000: "S8",
}

V25_EXTRA_BITRATES: dict[int, str] = {
    83_333: "S9",
    75_000: "SA",
    62_500: "SB",
    33_333: "SC",
    5_000: "SD",
}

FEEDBACK_ERRORS: dict[str, str] = {
    "1": "invalid command",
    "2": "invalid parameter",
    "3": "must be open",
    "4": "must be closed",
    "5": "HAL error",
    "6": "not supported",
    "7": "Tx buffer full",
    "8": "bus off",
    "9": "cannot send in silent mode",
    ":": "bitrate not set",
    ";": "option bytes failed",
    "<": "reconnect USB",
    "=": "parameter out of range",
}

_HEX = set("0123456789abcdefABCDEF")


@dataclass(frozen=True)
class FirmwareInfo:
    is_v25: bool
    slcan_version: int | None
    board: str
    mcu: str
    serial: str
    raw: str


def parse_version(reply: str) -> FirmwareInfo:
    """Parse the reply to `V`. Seven or more tab-separated parts means CANable 2.5."""
    parts = reply.split("\t")
    if len(parts) < 7:
        return FirmwareInfo(False, None, "", "", "", reply)
    fields: dict[str, str] = {}
    for i, part in enumerate(parts):
        if i == 0:
            part = part.lstrip("+")
        key, sep, value = part.partition(":")
        if sep:
            fields[key.strip()] = value.strip()
    try:
        version = int(fields.get("Slcan", ""))
    except ValueError:
        version = None
    return FirmwareInfo(True, version, fields.get("Board", ""), fields.get("MCU", ""),
                        fields.get("Serial", ""), reply)


def supported_bitrates(fw: FirmwareInfo) -> list[int]:
    rates = dict(LEGACY_BITRATES)
    if fw.is_v25:
        rates.update(V25_EXTRA_BITRATES)
    return sorted(rates, reverse=True)


def bitrate_command(bitrate: int, fw: FirmwareInfo) -> str:
    if bitrate in LEGACY_BITRATES:
        return LEGACY_BITRATES[bitrate]
    if fw.is_v25 and bitrate in V25_EXTRA_BITRATES:
        return V25_EXTRA_BITRATES[bitrate]
    raise ValueError(f"unsupported bitrate {bitrate}")


def _is_hex(text: str) -> bool:
    return bool(text) and all(c in _HEX for c in text)


def parse_line(line: str, timestamp: float) -> CanFrame | BusErrorEvent | FdFrameIgnored | None:
    """Parse one received line (without its CR). Anything not understood returns None."""
    if not line:
        return None
    kind = line[0]
    if kind in "tTrR":
        return _parse_frame(line, timestamp)
    if kind in "dDbB":
        id_len = 8 if kind.isupper() else 3
        head = line[1:2 + id_len]
        return FdFrameIgnored(timestamp) if len(head) == id_len + 1 and _is_hex(head) else None
    if kind == "E":
        return _parse_error(line, timestamp)
    return None


def _parse_frame(line: str, timestamp: float) -> CanFrame | None:
    kind = line[0]
    extended = kind.isupper()
    remote = kind in "rR"
    id_len = 8 if extended else 3
    id_text = line[1:1 + id_len]
    dlc_text = line[1 + id_len:2 + id_len]
    if len(id_text) != id_len or not _is_hex(id_text) or not dlc_text.isdigit():
        return None
    arbitration_id = int(id_text, 16)
    dlc = int(dlc_text)
    if dlc > 8 or arbitration_id > (0x1FFFFFFF if extended else 0x7FF):
        return None
    payload = line[2 + id_len:]
    if remote:
        if payload:
            return None
        data = b""
    else:
        if len(payload) != dlc * 2 or (payload and not _is_hex(payload)):
            return None
        data = bytes.fromhex(payload)
    return CanFrame(timestamp, arbitration_id, extended, remote, dlc, data)


def _parse_error(line: str, timestamp: float) -> BusErrorEvent | None:
    body = line[1:]
    if len(body) != 8 or not _is_hex(body):
        return None
    state, error = int(body[0], 16), int(body[1], 16)
    if state > BusState.BUS_OFF or error > ProtocolError.CRC:
        return None
    return BusErrorEvent(timestamp, BusState(state), ProtocolError(error),
                         int(body[2:4], 16), int(body[4:6], 16), int(body[6:8], 16))
