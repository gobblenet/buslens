import time

import pytest

from buslens.bus.frame import BusErrorEvent, BusState, CanFrame, Direction, ProtocolError
from buslens.display.message_store import MessageStore


def f(t, i=0x123, ext=False):
    return CanFrame(t, i, ext, False, 8, bytes(8))


def test_overwrite_counts_and_period():
    s = MessageStore(overwrite=True)
    r = s.add_batch([f(0.0), f(0.01), f(0.02), f(0.02, 0x200)])
    assert (r.removed_from_top, r.inserted) == (0, 2) and len(s) == 2
    assert s.rows[0].count == 3 and s.rows[0].period == pytest.approx(0.01)
    assert s.rows[0].prev_timestamp == pytest.approx(0.01)
    assert s.rows[1].period is None and s.rows[1].prev_timestamp is None
    r = s.add_batch([f(0.05)])
    assert r.inserted == 0 and r.changed == [0] and s.rows[0].count == 4


def test_overwrite_keys_on_extended_flag_and_direction():
    s = MessageStore(overwrite=True)
    tx = CanFrame(0.0, 0x123, False, False, 8, bytes(8), direction=Direction.TX)
    s.add_batch([f(0.0), f(0.0, ext=True), tx])
    assert len(s) == 3


def test_append_bounded_buffer():
    s = MessageStore(overwrite=False, buffer_size=3)
    r = s.add_batch([f(i / 100) for i in range(5)])
    assert (r.removed_from_top, r.inserted, len(s)) == (0, 3, 3)
    assert s.rows[0].item.timestamp == 0.02
    r = s.add_batch([f(0.1), f(0.2)])
    assert (r.removed_from_top, r.inserted, len(s)) == (2, 2, 3)
    assert [row.item.timestamp for row in s.rows] == [0.04, 0.1, 0.2]


def test_append_prev_timestamp_is_previous_row():
    s = MessageStore(overwrite=False)
    s.add_batch([f(0.0, 0x100), f(0.5, 0x200)])
    s.add_batch([f(0.75, 0x300)])
    assert [r.prev_timestamp for r in s.rows] == [None, 0.0, 0.5]


def test_error_events_single_row_in_overwrite():
    s = MessageStore(overwrite=True)

    def e(t):
        return BusErrorEvent(t, BusState.WARNING, ProtocolError.STUFF, 1, 0, 96)
    s.add_batch([e(0.0), e(0.1)])
    assert len(s) == 1 and s.rows[0].count == 2


def test_clear_and_mode_switch_and_buffer_resize():
    s = MessageStore(overwrite=True)
    s.add_batch([f(0.0)])
    s.clear()
    assert len(s) == 0
    s.add_batch([f(0.0)])
    s.set_overwrite(False)
    assert len(s) == 0
    s.add_batch([f(i / 10) for i in range(10)])
    s.set_buffer_size(4)
    assert len(s) == 4 and s.rows[0].item.timestamp == 0.6


def test_throughput_4000_frames_under_100ms():
    s = MessageStore(overwrite=True)
    batch = [f(i / 4000, 0x100 + i % 50) for i in range(4000)]
    t = time.perf_counter()
    s.add_batch(batch)
    assert time.perf_counter() - t < 0.1 and len(s) == 50
