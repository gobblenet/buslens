"""A fake CANable serial port that mimics stock slcan and CANable 2.5 firmware."""

import time
from typing import Literal

V25_REPLY = ("+Board: Multiboard\tMCU: STM32G431\tDevID: 1128\tFirmware: 2494465\tSlcan: 105"
             "\tClock: 160\tChannels: 1\tQuartz: No\tLimits: 512,256,128,128,32,32,16,16")

_V25_KNOWN = {f"S{c}" for c in "0123456789ABCD"} | {"O", "ON", "OS", "OI", "OE", "ME", "Me", "MF", "Mf",
                                                    "M0", "M1", "A0", "A1"}
_LEGACY_KNOWN = {f"S{c}" for c in "012345678"} | {"O"}


class FakeCanable:
    def __init__(self, firmware: Literal["v25", "legacy"], reject: dict[str, str] | None = None,
                 bare: set[str] | None = None):
        self.firmware = firmware
        self.reject = reject or {}
        self.bare = bare or set()  # commands answered with a plain "\r" even after MF
        self.commands: list[str] = []
        self.closed = True
        self._timeout: float | None = None
        self.timeout_sets = 0  # pyserial reconfigures the USB port on every timeout assignment
        self._advanced = False
        self._pending = ""
        self._rx = bytearray()
        self._unplugged = False

    # --- what tests use -------------------------------------------------
    def open(self, port: str) -> "FakeCanable":
        if self._unplugged:
            raise OSError(f"could not open port {port}")
        self.closed = False
        return self

    def inject(self, text: str) -> None:
        self._rx += text.encode("ascii")

    def unplug(self) -> None:
        self._unplugged = True

    # --- SerialLike ------------------------------------------------------
    @property
    def timeout(self) -> float | None:
        return self._timeout

    @timeout.setter
    def timeout(self, value: float | None) -> None:
        self.timeout_sets += 1
        self._timeout = value

    @property
    def in_waiting(self) -> int:
        self._check()
        return len(self._rx)

    def write(self, data: bytes) -> int:
        self._check()
        self._pending += data.decode("ascii")
        *complete, self._pending = self._pending.split("\r")
        for cmd in complete:
            if cmd:
                self.commands.append(cmd)
                self._rx += self._reply(cmd).encode("ascii")
        return len(data)

    def read(self, size: int) -> bytes:
        self._check()
        if not self._rx:
            time.sleep(min(self.timeout or 0.0, 0.01))
            return b""
        out = bytes(self._rx[:size])
        del self._rx[:size]
        return out

    def reset_input_buffer(self) -> None:
        self._rx.clear()

    def close(self) -> None:
        self.closed = True

    # --- firmware behaviour ----------------------------------------------
    def _check(self) -> None:
        if self._unplugged:
            raise OSError("device disconnected")

    def _reply(self, cmd: str) -> str:
        if cmd in self.reject:
            return f"#{self.reject[cmd]}\r"
        if cmd in self.bare:
            return "\r"
        if cmd == "C":
            self._advanced = False
            return ""
        if self.firmware == "legacy":
            if cmd == "V":
                return "V1013\r"
            return "\r" if cmd in _LEGACY_KNOWN else "\a"
        if cmd == "V":
            return V25_REPLY + "\r"
        if cmd == "MF":
            self._advanced = True
        if cmd in _V25_KNOWN:
            return "#\r" if self._advanced else "\r"
        return "#1\r" if self._advanced else "\a"
