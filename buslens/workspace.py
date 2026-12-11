"""The saved workspace (a JSON file) and per-user app settings."""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from buslens.filters.model import AppliedFilters, NamedFilter, from_dict, to_dict
from buslens.logfile.writer import LogConfig
from buslens.timefmt import TimeMode

WORKSPACE_VERSION = 1
BUFFER_RANGE = (100, 100_000)
MAX_RECENT = 5
DEFAULT_COLUMNS = ["Time", "Tx/Rx", "Channel", "Msg Type", "ID", "Message", "DLC", "Data Byte(s)", "Count", "Period"]


@dataclass
class MessageWindowSettings:
    overwrite: bool = True
    interpret: bool = False
    time_mode: TimeMode = TimeMode.SYSTEM
    buffer_size: int = 5000
    columns: list[str] = field(default_factory=lambda: list(DEFAULT_COLUMNS))
    hidden_columns: list[str] = field(default_factory=lambda: ["Count", "Period"])
    colors: dict[str, str] = field(default_factory=dict)  # "0x123" or message name -> "#RRGGBB"


@dataclass
class Workspace:
    driver: str = "simulation"
    device_serial: str = ""
    bitrate: int = 500_000
    listen_only: bool = True
    databases: list[str] = field(default_factory=list)
    filters: list[NamedFilter] = field(default_factory=list)
    display_filters: AppliedFilters = field(default_factory=AppliedFilters)
    log: LogConfig = field(default_factory=LogConfig)
    logging_enabled: bool = False
    msgwnd: MessageWindowSettings = field(default_factory=MessageWindowSettings)
    hex_mode: bool = True
    show_trace: bool = True
    show_status: bool = True
    geometry: dict[str, str] = field(default_factory=dict)


# --- converters: JSON value -> field value (raise on bad input) -----------------

def _str(v: Any) -> str:
    if not isinstance(v, str):
        raise TypeError
    return v


def _int(v: Any) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise TypeError
    return v


def _opt_int(v: Any) -> int | None:
    return None if v is None else _int(v)


def _bool(v: Any) -> bool:
    if not isinstance(v, bool):
        raise TypeError
    return v


def _str_list(v: Any) -> list[str]:
    if not isinstance(v, list):
        raise TypeError
    return [_str(x) for x in v]


def _str_dict(v: Any) -> dict[str, str]:
    if not isinstance(v, dict):
        raise TypeError
    return {_str(k): _str(x) for k, x in v.items()}


def _filters(v: Any) -> list[NamedFilter]:
    if not isinstance(v, list):
        raise TypeError
    return [from_dict(NamedFilter, x) for x in v]


def _applied(v: Any) -> AppliedFilters:
    if not isinstance(v, dict):
        raise TypeError
    return from_dict(AppliedFilters, v)


def _log(v: Any) -> LogConfig:
    if not isinstance(v, dict):
        raise TypeError
    return LogConfig(
        path=_str(v.get("path", "")),
        time_mode=TimeMode(v.get("time_mode", TimeMode.SYSTEM.value)),
        hex_mode=_bool(v.get("hex_mode", True)),
        append=_bool(v.get("append", False)),
        channel=_opt_int(v.get("channel")),
        start_trigger_id=_opt_int(v.get("start_trigger_id")),
        stop_trigger_id=_opt_int(v.get("stop_trigger_id")),
        filters=_applied(v.get("filters", {})),
    )


def _positive_int(v: Any) -> int:
    v = _int(v)
    if v <= 0:
        raise ValueError(v)
    return v


def _msgwnd(v: Any) -> MessageWindowSettings:
    if not isinstance(v, dict):
        raise TypeError
    d = MessageWindowSettings()
    low, high = BUFFER_RANGE
    # Repair what a hand-edited or damaged file could get wrong, so the window always works.
    columns = list(dict.fromkeys(c for c in _str_list(v.get("columns", d.columns)) if c in DEFAULT_COLUMNS))
    columns = columns or list(d.columns)
    hidden = [c for c in _str_list(v.get("hidden_columns", d.hidden_columns)) if c in columns]
    if len(hidden) == len(columns):
        hidden = list(d.hidden_columns)
    return MessageWindowSettings(
        overwrite=_bool(v.get("overwrite", d.overwrite)),
        interpret=_bool(v.get("interpret", d.interpret)),
        time_mode=TimeMode(v.get("time_mode", d.time_mode.value)),
        buffer_size=min(max(_int(v.get("buffer_size", d.buffer_size)), low), high),
        columns=columns,
        hidden_columns=hidden,
        colors=_str_dict(v.get("colors", d.colors)),
    )


_FIELDS: dict[str, Callable[[Any], Any]] = {
    "driver": _str,
    "device_serial": _str,
    "bitrate": _positive_int,
    "listen_only": _bool,
    "databases": _str_list,
    "filters": _filters,
    "display_filters": _applied,
    "log": _log,
    "logging_enabled": _bool,
    "msgwnd": _msgwnd,
    "hex_mode": _bool,
    "show_trace": _bool,
    "show_status": _bool,
    "geometry": _str_dict,
}


def _to_json(ws: Workspace) -> dict:
    log = ws.log
    m = ws.msgwnd
    return {
        "version": WORKSPACE_VERSION,
        "driver": ws.driver,
        "device_serial": ws.device_serial,
        "bitrate": ws.bitrate,
        "listen_only": ws.listen_only,
        "databases": ws.databases,
        "filters": [to_dict(f) for f in ws.filters],
        "display_filters": to_dict(ws.display_filters),
        "log": {
            "path": log.path, "time_mode": log.time_mode.value, "hex_mode": log.hex_mode,
            "append": log.append, "channel": log.channel, "start_trigger_id": log.start_trigger_id,
            "stop_trigger_id": log.stop_trigger_id, "filters": to_dict(log.filters),
        },
        "logging_enabled": ws.logging_enabled,
        "msgwnd": {
            "overwrite": m.overwrite, "interpret": m.interpret, "time_mode": m.time_mode.value,
            "buffer_size": m.buffer_size, "columns": m.columns, "hidden_columns": m.hidden_columns,
            "colors": m.colors,
        },
        "hex_mode": ws.hex_mode,
        "show_trace": ws.show_trace,
        "show_status": ws.show_status,
        "geometry": ws.geometry,
    }


def workspace_snapshot(ws: Workspace) -> str:
    """The saved content minus window geometry: equal snapshots mean nothing to save."""
    data = _to_json(ws)
    del data["geometry"]
    return json.dumps(data, sort_keys=True)


def save_workspace(ws: Workspace, path: str) -> None:
    Path(path).write_text(json.dumps(_to_json(ws), indent=2), encoding="utf-8")


def load_workspace(path: str) -> tuple[Workspace, list[str]]:
    name = os.path.basename(path)
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not a workspace file")
    except (OSError, ValueError) as e:
        return Workspace(), [f"Couldn't read workspace {name}: {e}; starting with defaults"]
    ws = Workspace()
    warnings = []
    for key, convert in _FIELDS.items():
        if key not in data:
            continue
        try:
            setattr(ws, key, convert(data[key]))
        except (TypeError, ValueError, KeyError, AttributeError):
            warnings.append(f"Workspace field '{key}' was invalid; using the default")
    return ws, warnings


@dataclass
class AppSettings:
    last_workspace: str | None = None
    recent: list[str] = field(default_factory=list)


def settings_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "BusLens" / "settings.json"


def load_app_settings(path: Path | None = None) -> AppSettings:
    path = path or settings_path()
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        last = data.get("last_workspace")
        return AppSettings(last if isinstance(last, str) else None, _str_list(data.get("recent", []))[:MAX_RECENT])
    except (OSError, ValueError, TypeError, AttributeError):
        return AppSettings()


def save_app_settings(s: AppSettings, path: Path | None = None) -> None:
    path = Path(path or settings_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"last_workspace": s.last_workspace, "recent": s.recent[:MAX_RECENT]}
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
