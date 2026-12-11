"""Named pass/stop filters, evaluated the way BUSMASTER does.

Reference: SFILTERAPPLIED::bToBeBlocked in
busmaster/Sources/BUSMASTER/DataTypes/Filter_Datatypes.h.
"""

from dataclasses import asdict, dataclass, field
from typing import Literal, TypeVar

from buslens.bus.frame import CanFrame, Direction
from buslens.j1939 import pgn_of

IdType = Literal["std", "ext", "all"]
MsgType = Literal["data", "rtr", "all"]
DirectionName = Literal["rx", "tx", "all"]


@dataclass
class FilterEntry:
    id_from: int
    id_to: int
    id_type: IdType = "all"
    msg_type: MsgType = "all"
    direction: DirectionName = "all"
    channel: int | None = None  # None = all channels
    message_name: str | None = None  # set when picked from a DBC
    pgn: int | None = None  # J1939 DBC message: match its PGN from any source address

    def matches(self, frame: CanFrame) -> bool:
        if self.pgn is not None:
            if not frame.is_extended or pgn_of(frame.arbitration_id) != self.pgn:
                return False
        elif not self.id_from <= frame.arbitration_id <= self.id_to:
            return False
        if self.id_type != "all" and (self.id_type == "ext") != frame.is_extended:
            return False
        if self.msg_type != "all" and (self.msg_type == "rtr") != frame.is_remote:
            return False
        if self.direction != "all" and (self.direction == "tx") != (frame.direction is Direction.TX):
            return False
        return self.channel is None or self.channel == frame.channel


@dataclass
class NamedFilter:
    name: str
    filter_type: Literal["pass", "stop"]
    entries: list[FilterEntry] = field(default_factory=list)
    enabled: bool = True


@dataclass
class AppliedFilters:
    filter_names: list[str] = field(default_factory=list)
    enabled: bool = False


def is_blocked(frame: CanFrame, applied: AppliedFilters, library: list[NamedFilter]) -> bool:
    """The first applied filter with a matching entry decides; if none match,
    the last enabled filter's type decides (a pass filter blocks the rest)."""
    if not applied.enabled:
        return False
    by_name = {f.name: f for f in library}
    blocked = False
    for name in applied.filter_names:
        f = by_name.get(name)
        if f is None or not f.enabled:
            continue
        blocked = f.filter_type == "pass"
        if any(e.matches(frame) for e in f.entries):
            return not blocked
    return blocked


T = TypeVar("T", FilterEntry, NamedFilter, AppliedFilters)


def to_dict(obj: FilterEntry | NamedFilter | AppliedFilters) -> dict:
    return asdict(obj)


def from_dict(cls: type[T], data: dict) -> T:
    if cls is NamedFilter:
        entries = [from_dict(FilterEntry, e) for e in data.get("entries", [])]
        return NamedFilter(str(data["name"]), data["filter_type"], entries, bool(data.get("enabled", True)))
    if cls is AppliedFilters:
        return AppliedFilters([str(n) for n in data.get("filter_names", [])], bool(data.get("enabled", False)))
    pgn = data.get("pgn")
    return FilterEntry(int(data["id_from"]), int(data["id_to"]), data.get("id_type", "all"),
                       data.get("msg_type", "all"), data.get("direction", "all"),
                       data.get("channel"), data.get("message_name"), None if pgn is None else int(pgn))
