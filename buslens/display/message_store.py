"""What the Message Window shows, independent of Qt.

Overwrite mode keeps one row per (channel, ID, frame format, direction) and
updates it in place; append mode keeps a bounded chronological buffer.
"""

from collections import deque
from dataclasses import dataclass, field
from typing import Sequence

from buslens.bus.frame import BusErrorEvent, CanFrame

Item = CanFrame | BusErrorEvent


@dataclass
class Row:
    item: Item
    count: int = 1
    period: float | None = None
    prev_timestamp: float | None = None


@dataclass(frozen=True)
class BatchResult:
    removed_from_top: int = 0
    inserted: int = 0
    changed: list[int] = field(default_factory=list)


def _key(item: Item) -> tuple:
    if isinstance(item, BusErrorEvent):
        return ("ERR", item.channel)
    return (item.channel, item.arbitration_id, item.is_extended, item.direction)


class MessageStore:
    def __init__(self, overwrite: bool = True, buffer_size: int = 5000):
        self._overwrite = overwrite
        self._buffer_size = buffer_size
        self._rows: list[Row] | deque[Row] = []
        self._index: dict[tuple, int] = {}
        self._last_t: float | None = None
        self.clear()

    @property
    def overwrite(self) -> bool:
        return self._overwrite

    @property
    def rows(self) -> Sequence[Row]:
        return self._rows

    def __len__(self) -> int:
        return len(self._rows)

    def clear(self) -> None:
        self._rows = [] if self._overwrite else deque(maxlen=self._buffer_size)
        self._index = {}
        self._last_t = None

    def set_overwrite(self, overwrite: bool) -> None:
        self._overwrite = overwrite
        self.clear()

    def set_buffer_size(self, n: int) -> None:
        self._buffer_size = n
        if not self._overwrite:
            self._rows = deque(self._rows, maxlen=n)

    def add_batch(self, items: Sequence[Item]) -> BatchResult:
        if self._overwrite:
            return self._add_overwrite(items)
        return self._add_append(items)

    def _add_overwrite(self, items: Sequence[Item]) -> BatchResult:
        rows, index = self._rows, self._index
        start_len = len(rows)
        changed: set[int] = set()
        for item in items:
            key = _key(item)
            i = index.get(key)
            if i is None:
                index[key] = len(rows)
                rows.append(Row(item))
                continue
            row = rows[i]
            prev = row.item.timestamp
            row.prev_timestamp = prev
            row.period = item.timestamp - prev
            row.item = item
            row.count += 1
            if i < start_len:
                changed.add(i)
        return BatchResult(0, len(rows) - start_len, sorted(changed))

    def _add_append(self, items: Sequence[Item]) -> BatchResult:
        if not items:
            return BatchResult()
        new_rows = []
        for item in items:
            prev = self._last_t
            new_rows.append(Row(item, 1, None if prev is None else item.timestamp - prev, prev))
            self._last_t = item.timestamp
        kept = new_rows[-self._buffer_size:]
        removed = max(0, len(self._rows) + len(kept) - self._buffer_size)
        self._rows.extend(kept)  # the deque's maxlen drops the oldest rows
        return BatchResult(removed, len(kept), [])
