"""BUSMASTER-style time stamps: ticks of 100 us, shown as HH:MM:SS:tttt."""

from datetime import datetime, timedelta
from enum import Enum

TICKS_PER_SECOND = 10_000


class TimeMode(Enum):
    SYSTEM = "system"      # wall-clock time of day
    ABSOLUTE = "absolute"  # since connect
    RELATIVE = "relative"  # since the previous frame


def format_ticks(ticks: int) -> str:
    fraction = ticks % TICKS_PER_SECOND
    seconds = ticks // TICKS_PER_SECOND
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}:{fraction:04d}"


def system_ticks(start_wall: datetime, t: float) -> int:
    """Time of day of `start_wall + t`, in ticks."""
    moment = start_wall + timedelta(seconds=t)
    seconds = moment.hour * 3600 + moment.minute * 60 + moment.second
    return seconds * TICKS_PER_SECOND + moment.microsecond // 100


def format_time(mode: TimeMode, start_wall: datetime, t: float, prev_t: float | None) -> str:
    if mode is TimeMode.SYSTEM:
        ticks = system_ticks(start_wall, t)
    elif mode is TimeMode.ABSOLUTE:
        ticks = round(t * TICKS_PER_SECOND)
    else:
        ticks = 0 if prev_t is None else round((t - prev_t) * TICKS_PER_SECOND)
    return format_ticks(max(0, ticks))
