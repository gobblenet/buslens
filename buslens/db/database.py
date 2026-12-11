"""Associated DBC files: message lookup and signal decoding."""

import os
from dataclasses import dataclass

import cantools
from cantools.database.can import Database as CanDatabase
from cantools.database.can import Message

from buslens.bus.frame import CanFrame
from buslens.j1939 import pgn_of  # noqa: F401 - re-exported for callers of buslens.db.database


def format_physical(value: int | float) -> str:
    """Up to 10 significant digits, no exponent for ordinary vehicle values (odometers, hours, totals)."""
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    text = f"{value:.10g}"
    return text if "e" not in text else f"{value:.10f}".rstrip("0").rstrip(".")


@dataclass(frozen=True)
class SignalValue:
    name: str
    raw: int | float
    physical: int | float
    unit: str
    text: str | None  # value-table entry, if any

    @property
    def display(self) -> str:
        value = self.text if self.text is not None else format_physical(self.physical)
        return f"{value} {self.unit}" if self.unit else value


class DatabaseError(Exception):
    pass


def _id_text(frame_id: int, extended: bool) -> str:
    return f"0x{frame_id:08X}" if extended else f"0x{frame_id:03X}"


def _attribute(attrs, name: str):
    attr = attrs.get(name) if attrs else None
    return None if attr is None else attr.value, attr


def _is_j1939(db: CanDatabase, message: Message) -> bool:
    if not message.is_extended_frame:
        return False
    if message.protocol == "j1939":
        return True
    attrs = message.dbc.attributes if message.dbc else {}
    value, attr = _attribute(attrs, "VFrameFormat")
    if attr is not None:
        choices = getattr(attr.definition, "choices", None) or []
        if isinstance(value, int) and 0 <= value < len(choices):
            value = choices[value]
        if value == "J1939PG":
            return True
    db_attrs = db.dbc.attributes if db.dbc else {}
    value, attr = _attribute(db_attrs, "ProtocolType")
    if attr is not None:
        choices = getattr(attr.definition, "choices", None) or []
        if isinstance(value, int) and 0 <= value < len(choices):
            value = choices[value]
        return value == "J1939"
    return False


class Database:
    def __init__(self):
        self._loaded: list[tuple[str, CanDatabase]] = []
        self._exact: dict[tuple[int, bool], Message] = {}
        self._by_pgn: dict[int, Message] = {}
        self._j1939: set[int] = set()  # id() of every message marked J1939

    @property
    def paths(self) -> list[str]:
        return [path for path, _ in self._loaded]

    def associate(self, path: str) -> list[str]:
        if path in self.paths:
            return []
        name = os.path.basename(path)
        try:
            db = cantools.database.load_file(path, database_format="dbc", strict=False, encoding="cp1252")
        except Exception as e:  # cantools raises many types for malformed files
            raise DatabaseError(f"Couldn't load {name}: {e}") from e
        warnings = []
        owners = {key: owner for owner, loaded in self._loaded for key in
                  ((m.frame_id, m.is_extended_frame) for m in loaded.messages)}
        for message in db.messages:
            key = (message.frame_id, message.is_extended_frame)
            if key in owners:
                first = os.path.basename(owners[key])
                warnings.append(f"ID {_id_text(*key)} is defined in {first} and {name}; using {first}")
        self._loaded.append((path, db))
        self._rebuild()
        return warnings

    def dissociate(self, path: str) -> None:
        self._loaded = [(p, db) for p, db in self._loaded if p != path]
        self._rebuild()

    def messages(self) -> list[Message]:
        return [m for _, db in self._loaded for m in db.messages]

    def lookup(self, frame_id: int, is_extended: bool) -> Message | None:
        message = self._exact.get((frame_id, is_extended))
        if message is None and is_extended:
            message = self._by_pgn.get(pgn_of(frame_id))
        return message

    def pgn_for(self, message: Message) -> int | None:
        """The PGN of a DBC message marked J1939, else None."""
        return pgn_of(message.frame_id) if id(message) in self._j1939 else None

    def message_name(self, frame: CanFrame) -> str:
        message = self.lookup(frame.arbitration_id, frame.is_extended)
        return message.name if message is not None else ""

    def decode(self, frame: CanFrame) -> list[SignalValue] | None:
        message = self.lookup(frame.arbitration_id, frame.is_extended)
        if message is None or frame.is_remote:
            return None
        try:
            raw = message.decode(frame.data, decode_choices=False, scaling=False, allow_truncated=True)
            physical = message.decode(frame.data, decode_choices=False, scaling=True, allow_truncated=True)
        except Exception:
            return None
        values = []
        for signal in message.signals:
            if signal.name not in raw:
                continue
            raw_value = raw[signal.name]
            text = None
            if signal.choices and raw_value in signal.choices:
                text = str(signal.choices[raw_value])
            values.append(SignalValue(signal.name, raw_value, physical[signal.name], signal.unit or "", text))
        return values or None

    def _rebuild(self) -> None:
        self._exact.clear()
        self._by_pgn.clear()
        self._j1939.clear()
        for _, db in self._loaded:
            for message in db.messages:
                self._exact.setdefault((message.frame_id, message.is_extended_frame), message)
                if _is_j1939(db, message):
                    self._j1939.add(id(message))
                    self._by_pgn.setdefault(pgn_of(message.frame_id), message)
