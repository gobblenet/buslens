"""BUSMASTER .log text format.

References (busmaster/Sources/BUSMASTER): FrameProcessor/BaseLogObject.cpp,
FrameProcessor/LogObjectCAN.cpp, Include/Utils_macro.h.
"""

from dataclasses import dataclass
from datetime import datetime

from buslens.bus.frame import CanFrame
from buslens.timefmt import TimeMode

BUSMASTER_VERSION = "3.2.2"
COLUMNS_LINE = "***<Time><Tx/Rx><Channel><CAN ID><Type><DLC><DataBytes>***"
_MODE_LINES = {
    TimeMode.SYSTEM: "***SYSTEM MODE***",
    TimeMode.ABSOLUTE: "***ABSOLUTE MODE***",
    TimeMode.RELATIVE: "***RELATIVE MODE***",
}


@dataclass(frozen=True)
class LogHeaderInfo:
    hex_mode: bool
    time_mode: TimeMode
    channels: list[tuple[int, str, int]]  # (channel, description, bps)
    database_paths: list[str]


def format_id(frame_id: int, hex_mode: bool) -> str:
    return f"0x{frame_id:03X}" if hex_mode else f"{frame_id:04d}"


def format_data(data: bytes, hex_mode: bool) -> str:
    if hex_mode:
        return "".join(f"{b:02X} " for b in data)
    return " ".join(f"{b:03d}" for b in data)


def format_log_line(frame: CanFrame, time_text: str, hex_mode: bool) -> str:
    data = "" if frame.is_remote else format_data(frame.data, hex_mode)
    return (f"{time_text} {frame.direction.value} {frame.channel} {format_id(frame.arbitration_id, hex_mode)} "
            f"{frame.msg_type_code} {frame.dlc} {data}")


def _stamp(moment: datetime) -> str:
    return (f"{moment.day}:{moment.month}:{moment.year} "
            f"{moment.hour}:{moment.minute}:{moment.second}:{moment.microsecond // 1000}")


def format_header(info: LogHeaderInfo, started: datetime) -> list[str]:
    lines = [
        f"***BUSMASTER Ver {BUSMASTER_VERSION}***",
        "***PROTOCOL CAN***",
        "***NOTE: PLEASE DO NOT EDIT THIS DOCUMENT***",
        "***[START LOGGING SESSION]***",
        f"***START DATE AND TIME {_stamp(started)}***",
        "***HEX***" if info.hex_mode else "***DEC***",
        _MODE_LINES[info.time_mode],
        "***START CHANNEL BAUD RATE***",
    ]
    lines += [f"***CHANNEL {ch} - {desc} - {bps} bps***" for ch, desc, bps in info.channels]
    lines += ["***END CHANNEL BAUD RATE***", "***START DATABASE FILES***"]
    lines += [f"***{path}***" for path in info.database_paths]
    lines += ["***END DATABASE FILES***", COLUMNS_LINE]
    return lines


def format_footer(ended: datetime) -> list[str]:
    return [f"***END DATE AND TIME {_stamp(ended)}***", "***[STOP LOGGING SESSION]***", ""]
