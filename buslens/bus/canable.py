"""CANable driver: slcan over the adapter's USB serial port.

Listen-only safety: on CANable 2.5 firmware, advanced feedback (`MF`) makes
the adapter confirm every command, including `OS` (open silent). Stock slcan
firmware can't confirm silent mode, so listen-only is refused there rather
than risk transmitting onto a vehicle bus.
"""

import time
from typing import Callable, ClassVar, Protocol

from buslens.bus import slcan
from buslens.bus.driver import Driver, DriverError, ListenOnlyUnavailable, ReadItem, format_bitrate
from buslens.bus.frame import DeviceInfo

CANABLE_VID = 0x16D0
CANABLE_PID = 0x117E
COMMAND_TIMEOUT = 0.5
CLOSE_SETTLE = 0.05

LISTEN_ONLY_REFUSED = ("This CANable's firmware can't confirm listen-only mode. "
                       "Switch listen-only off, or update it to CANable 2.5 firmware.")


class SerialLike(Protocol):
    timeout: float | None

    def write(self, data: bytes) -> int: ...
    def read(self, size: int) -> bytes: ...
    @property
    def in_waiting(self) -> int: ...
    def reset_input_buffer(self) -> None: ...
    def close(self) -> None: ...


def open_serial(port: str):
    import serial
    return serial.Serial(port, 115200, timeout=0.05, write_timeout=0.5)


def list_canable_ports() -> list[tuple[str, str]]:
    from serial.tools import list_ports
    return [(p.device, p.serial_number or "") for p in list_ports.comports()
            if p.vid == CANABLE_VID and p.pid == CANABLE_PID]


class CanableDriver(Driver):
    name: ClassVar[str] = "CANable"

    def __init__(self,
                 port_factory: Callable[[str], SerialLike] = open_serial,
                 port_lister: Callable[[], list[tuple[str, str]]] = list_canable_ports,
                 clock: Callable[[], float] = time.perf_counter):
        self._port_factory = port_factory
        self._port_lister = port_lister
        self._clock = clock
        self._port: SerialLike | None = None
        self._port_name = ""
        self._t0 = 0.0
        self._buffer = ""
        self._open = False
        self.firmware_info: slcan.FirmwareInfo | None = None

    # --- discovery --------------------------------------------------------
    def list_devices(self) -> list[DeviceInfo]:
        devices = []
        for port_name, serial_number in self._port_lister():
            try:
                port = self._port_factory(port_name)
            except OSError:
                devices.append(DeviceInfo("canable", port_name, serial_number,
                                          "unavailable (port in use)", ()))
                continue
            try:
                fw = self._probe(port)
                firmware = f"CANable 2.5 (Slcan {fw.slcan_version})" if fw.is_v25 else "slcan (legacy)"
                bitrates = tuple(slcan.supported_bitrates(fw))
            except (OSError, DriverError):
                firmware, bitrates = "not responding", ()
            finally:
                _close_quietly(port)
            devices.append(DeviceInfo("canable", port_name, serial_number, firmware, bitrates))
        return devices

    # --- session ----------------------------------------------------------
    def open(self, device: DeviceInfo, bitrate: int, listen_only: bool) -> None:
        if self._open:
            self.close()
        try:
            port = self._port_factory(device.port)
        except OSError as e:
            raise DriverError(f"Can't open {device.port}: {e}") from e
        try:
            fw = self._probe(port)
            if listen_only and not fw.is_v25:
                raise ListenOnlyUnavailable(LISTEN_ONLY_REFUSED)
            try:
                rate_cmd = slcan.bitrate_command(bitrate, fw)
            except (ValueError, TypeError, KeyError):
                rate = format_bitrate(bitrate) if isinstance(bitrate, int) else repr(bitrate)
                raise DriverError(f"{rate} isn't supported by this CANable's firmware") from None
            _command(port, rate_cmd)
            if fw.is_v25:
                _command(port, "MF")
                # From here the firmware answers '#'; anything else means the mode wasn't confirmed.
                _command(port, "ME", confirm=True)
                _command(port, "OS" if listen_only else "ON", confirm=True)
            else:
                _command(port, "O")
        except OSError as e:
            _abandon(port)
            raise DriverError(f"CANable disconnected: {e}") from e
        except BaseException:
            _abandon(port)  # never leave the port (or the CAN channel) open behind a failed connect
            raise
        self._port = port
        self._port_name = device.port
        self.firmware_info = fw
        self._buffer = ""
        self._t0 = self._clock()
        self._open = True

    def read(self, timeout: float) -> list[ReadItem]:
        if not self._open or self._port is None:
            return []
        try:
            if self._port.timeout != timeout:  # pyserial reconfigures the USB port on every assignment
                self._port.timeout = timeout
            data = self._port.read(max(1, self._port.in_waiting))
        except OSError as e:
            self._open = False
            _close_quietly(self._port)
            self._port = None
            raise DriverError("CANable disconnected") from e
        if not data:
            return []
        self._buffer += data.decode("ascii", errors="replace")
        *lines, self._buffer = self._buffer.split("\r")
        items: list[ReadItem] = []
        for line in lines:
            line = line.replace("\a", "").strip()
            if not line or line.startswith("#"):
                continue
            item = slcan.parse_line(line, self._clock() - self._t0)
            if item is not None:
                items.append(item)
        return items

    def close(self) -> None:
        port, self._port = self._port, None
        self._open = False
        if port is not None:
            try:
                port.write(b"C\r")
            except OSError:
                pass
            _close_quietly(port)

    @property
    def is_open(self) -> bool:
        return self._open

    @property
    def description(self) -> str:
        fw = self.firmware_info
        if fw is None:
            return "CANable"
        if fw.is_v25:
            return f"CANable 2.5 (Slcan {fw.slcan_version}) {self._port_name}"
        return f"CANable slcan {self._port_name}"

    # --- helpers ----------------------------------------------------------
    def _probe(self, port: SerialLike) -> slcan.FirmwareInfo:
        """Reset the adapter (close + defaults) and read its version."""
        port.write(b"\rC\r")
        time.sleep(CLOSE_SETTLE)
        port.reset_input_buffer()
        return slcan.parse_version(_command(port, "V"))


def _command(port: SerialLike, cmd: str, confirm: bool = False) -> str:
    """Send one command and wait for its feedback. Returns the reply text.

    With confirm, only the advanced-feedback acknowledgement '#' counts as success.
    """
    port.write(cmd.encode("ascii") + b"\r")
    reply = ""
    deadline = time.monotonic() + COMMAND_TIMEOUT
    port.timeout = 0.05
    while time.monotonic() < deadline:
        chunk = port.read(max(1, port.in_waiting))
        if not chunk:
            continue
        reply += chunk.decode("ascii", errors="replace")
        if "\a" in reply:
            raise DriverError(f"CANable rejected '{cmd}'")
        if "\r" in reply:
            text = reply.split("\r", 1)[0]
            if text.startswith("#") and len(text) > 1:
                code = text[1]
                meaning = slcan.FEEDBACK_ERRORS.get(code, f"error {code}")
                raise DriverError(f"CANable rejected '{cmd}': {meaning}")
            if confirm and text != "#":
                raise DriverError(f"CANable didn't confirm '{cmd}'")
            return text
    raise DriverError(f"CANable didn't answer '{cmd}'")


def _abandon(port: SerialLike) -> None:
    """Best effort: take the CAN channel off the bus, then release the port."""
    try:
        port.write(b"C\r")
    except OSError:
        pass
    _close_quietly(port)


def _close_quietly(port: SerialLike) -> None:
    try:
        port.close()
    except OSError:
        pass
