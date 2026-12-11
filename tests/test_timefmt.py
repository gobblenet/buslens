from datetime import datetime

from buslens.timefmt import TICKS_PER_SECOND, TimeMode, format_ticks, format_time, system_ticks


def test_ticks_per_second():
    assert TICKS_PER_SECOND == 10_000


def test_format_ticks():
    assert format_ticks(14 * 36_000_000 + 19 * 600_000 + 11 * 10_000 + 4184) == "14:19:11:4184"
    assert format_ticks(0) == "00:00:00:0000"


def test_system_ticks_is_time_of_day():
    start = datetime(2026, 12, 11, 23, 59, 59, 900_000)
    assert format_ticks(system_ticks(start, 0.2)) == "00:00:00:1000"  # rolls past midnight


def test_format_time_modes():
    start = datetime(2026, 12, 11, 14, 19, 11, 400_000)
    assert format_time(TimeMode.SYSTEM, start, 0.0184, None) == "14:19:11:4184"
    assert format_time(TimeMode.ABSOLUTE, start, 61.5, None) == "00:01:01:5000"
    assert format_time(TimeMode.RELATIVE, start, 2.0, 1.25) == "00:00:00:7500"
    assert format_time(TimeMode.RELATIVE, start, 2.0, None) == "00:00:00:0000"
