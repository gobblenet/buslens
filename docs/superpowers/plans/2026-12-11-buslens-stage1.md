# BusLens Stage 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Python desktop app with BUSMASTER's CAN layout that watches a car or truck CAN bus through a CANable (listen-only by default), decodes it with DBC files, filters it, and logs it in BUSMASTER's `.log` format.

**Architecture:** One process. A reader thread owns the driver (CANable over pyserial, or an in-process Simulation driver), timestamps frames, hands each frame straight to a log-writer thread, and queues it for the UI, which drains the queue every 50 ms and updates a Qt model in batches. Pure-Python core modules (protocol, filters, log format, message store, workspace) sit under a thin PySide6 UI.

**Tech Stack:** Python 3.13, PySide6 (Qt 6), cantools, pyserial, pytest, pytest-qt.

**Spec:** `docs/superpowers/specs/2026-12-11-buslens-stage1-design.md` (read it first; this plan argues from it).

**Deliberate deviations from the spec (decided while planning):**

- The Simulation driver generates frames in-process instead of through a python-can virtual bus. python-can is not a stage 1 dependency. This gives fewer moving parts and deterministic tests.
- Pass/Stop is a property of a **named filter**, not of each entry. This matches BUSMASTER's code (`Sources/BUSMASTER/DataTypes/Filter_Datatypes.h:408`), which the spec says to follow.
- Which named filters apply to the Message Window and which to Logging is chosen with two checkbox columns in the Filters dialog. BUSMASTER uses separate selection dialogs for this.
- Bus error events are not written to the `.log` file in stage 1. They go to the Message Window (as `ERR` rows), the trace window and the status bar.

## Global Constraints

- Project root `c:\Users\gobbl\Programs\busmaster\buslens`, package `buslens`, its own git repo (local only, never pushed).
- Python **3.13** via `py -3.13`; venv at `.venv`. All commands below run from the project root in PowerShell.
- Runtime deps: `PySide6>=6.8`, `cantools>=39`, `pyserial>=3.5`. Dev deps: `pytest>=8`, `pytest-qt>=4.4`.
- Classic CAN only. FD lines (`d`/`D`/`b`/`B`) are ignored, with one trace note per session: `CAN FD frames seen on the bus; BusLens shows classic CAN only.`
- **Never transmit in listen-only.** If silent mode can't be confirmed, refuse to go online.
- Listen-only is the default. 500 kbit/s is the default bitrate.
- CANable USB IDs: VID `0x16D0`, PID `0x117E`. The owner's adapter is on `COM21`.
- Log files must match BUSMASTER byte-for-byte in layout:
  - CRLF line endings
  - first line `***BUSMASTER Ver 3.2.2***`
- No Node Simulation and no LIN anywhere in the UI.
- Disabled later-stage buttons use the tooltip text `Coming in a later stage`.
- Timestamps are in BUSMASTER ticks of 100 µs (10,000 per second), formatted `%02d:%02d:%02d:%04d`.

## Review Focus

1. **Serial bytes split mid-line, or mixed with `\a`, `#`, `L27` or junk lines after connect.** Frames must still parse and nothing may crash. *(Task 3: `test_read_handles_split_lines_and_noise`)*
2. **CANable unplugged while connected and logging.** The reader stops with a reason, the log gets its footer, and the app goes offline. *(Task 5: `test_driver_error_stops_reader_with_reason`; Task 12: `test_unplug_goes_offline_and_closes_log`)*
3. **Real-world DBCs:**
   - cp1252 text
   - a frame shorter than the DBC length
   - a file that doesn't parse

   Loading reports an error, decoding returns partial data or `None`, and nothing crashes. *(Task 7: `test_latin1_dbc_loads`, `test_short_frame_decodes_available_signals_or_none`, `test_invalid_dbc_raises_database_error`)*
4. **Log path that can't be opened** (locked by Excel, read-only folder). The app reports it in the trace window, turns logging off, and the bus keeps running. *(Task 9: `test_start_raises_log_error_for_unwritable_path`; Task 14: `test_unwritable_log_path_turns_logging_off`)*
5. **Corrupt workspace, or one pointing at a missing DBC or device.** The app starts with defaults or skips the item, with a warning in the trace window. *(Task 11: `test_corrupt_json_gives_defaults_and_warning`; Task 15: `test_missing_dbc_on_load_warns_and_continues`)*

---

## File Structure

```text
buslens/
  pyproject.toml, .gitignore
  buslens/__init__.py
  buslens/__main__.py            app entry (Task 15)
  buslens/app.py                 AppController: state + behaviour behind the UI (Tasks 12-15)
  buslens/timefmt.py             TimeMode, ticks, time formatting (Task 9)
  buslens/workspace.py           Workspace JSON + app settings (Task 11)
  buslens/bus/frame.py           CanFrame, BusErrorEvent, DeviceInfo, enums (Task 1)
  buslens/bus/driver.py          Driver ABC, errors, format_bitrate (Task 1)
  buslens/bus/slcan.py           slcan protocol: parse lines, version, bitrate commands (Task 2)
  buslens/bus/canable.py         CanableDriver over pyserial (Task 3)
  buslens/bus/simulation.py      SimulationDriver (Task 4)
  buslens/bus/reader.py          BusReader thread, TraceNote, ReaderStopped (Task 5)
  buslens/bus/bitrate_finder.py  candidate_order, find_bitrate (Task 6)
  buslens/db/database.py         Database, SignalValue, pgn_of (Task 7)
  buslens/filters/model.py       FilterEntry, NamedFilter, AppliedFilters, is_blocked (Task 8)
  buslens/logfile/format.py      BUSMASTER .log line/header/footer formatting (Task 9)
  buslens/logfile/writer.py      LogConfig, LogWriter thread (Task 9)
  buslens/display/message_store.py  MessageStore, Row, BatchResult (Task 10)
  buslens/ui/ribbon.py           Ribbon widget + RIBBON_SPEC (Task 12)
  buslens/ui/main_window.py      MainWindow, TraceDock, status panes (Task 12)
  buslens/ui/connect_dialogs.py  DeviceDialog, ChannelConfigDialog (Task 13)
  buslens/ui/message_window.py   MessageTableModel, MessageWindow, InterpretationWindow, MsgWndConfigDialog (Task 14)
  buslens/ui/filter_dialog.py    FilterConfigDialog (Task 14)
  buslens/ui/log_dialog.py       LogConfigDialog (Task 14)
tests/
  fakes.py                       FakeCanable serial port (Task 3)
  fixtures/sample.dbc, fixtures/conflict.dbc (Task 7)
  test_*.py                      one per module
```

---

### Task 1: Project scaffold, frame model, driver interface

**Files:**

- Create: `pyproject.toml`, `.gitignore`, `buslens/__init__.py`, `buslens/bus/__init__.py`, `buslens/bus/frame.py`, `buslens/bus/driver.py`
- Test: `tests/test_frame.py`

**Interfaces:**

- Produces (`buslens/bus/frame.py`):
  - `class Direction(Enum): RX = "Rx"; TX = "Tx"`
  - `@dataclass(frozen=True, slots=True) class CanFrame`, with fields:
    - `timestamp: float` (seconds since connect)
    - `arbitration_id: int`
    - `is_extended: bool`
    - `is_remote: bool`
    - `dlc: int`
    - `data: bytes`
    - `channel: int = 1`
    - `direction: Direction = Direction.RX`

    Property `msg_type_code -> str` returns `"s"`, `"x"`, `"sr"` or `"xr"`.
  - `class BusState(IntEnum): ACTIVE=0, WARNING=1, PASSIVE=2, BUS_OFF=3`
  - `class ProtocolError(IntEnum): NONE=0, STUFF=1, FORM=2, NO_ACK=3, BIT_RECESSIVE=4, BIT_DOMINANT=5, CRC=6`
  - `@dataclass(frozen=True, slots=True) class BusErrorEvent`, with fields:
    - `timestamp: float`
    - `state: BusState`
    - `last_error: ProtocolError`
    - `flags: int`
    - `tx_errors: int`
    - `rx_errors: int`
    - `channel: int = 1`

    Method `describe() -> str`.
  - `@dataclass(frozen=True, slots=True) class FdFrameIgnored: timestamp: float`
  - `@dataclass(frozen=True, slots=True) class DeviceInfo`, with fields:
    - `driver: str` (`"canable"` or `"simulation"`)
    - `port: str`
    - `serial_number: str`
    - `firmware: str`
    - `bitrates: tuple[int, ...]`
- Produces (`buslens/bus/driver.py`):
  - `class DriverError(Exception)`
  - `class ListenOnlyUnavailable(DriverError)`
  - `ReadItem = CanFrame | BusErrorEvent | FdFrameIgnored`
  - `class Driver(ABC)`:
    - `name: ClassVar[str]`
    - `list_devices() -> list[DeviceInfo]`
    - `open(device: DeviceInfo, bitrate: int, listen_only: bool) -> None`
    - `read(timeout: float) -> list[ReadItem]`
    - `close() -> None`
    - properties `is_open: bool` and `description: str`
  - `format_bitrate(bps: int) -> str`

- [ ] **Step 1: Create the project.** `git init` in the project root. Add a `.gitignore` with `.venv/`, `__pycache__/`, `*.egg-info/`, `.pytest_cache/`. Write `pyproject.toml` with:
  - project `buslens` 0.1.0, `requires-python = ">=3.13"`
  - the runtime deps from Global Constraints, and dev deps as the extra `dev`
  - `[tool.pytest.ini_options]` with `qt_api = "pyside6"`, `markers = ["hardware: needs the real CANable on COM21"]` and `addopts = "-m 'not hardware'"`

  Then run `py -3.13 -m venv .venv` and `.venv\Scripts\python -m pip install -e .[dev]`. Expected: the install succeeds.

- [ ] **Step 2: Write the failing tests** in `tests/test_frame.py`:

```python
def test_msg_type_codes():
    assert CanFrame(0.0, 0x123, False, False, 8, bytes(8)).msg_type_code == "s"
    assert CanFrame(0.0, 0x18FEF100, True, False, 8, bytes(8)).msg_type_code == "x"
    assert CanFrame(0.0, 0x321, False, True, 0, b"").msg_type_code == "sr"
    assert CanFrame(0.0, 0x1234, True, True, 2, b"").msg_type_code == "xr"

def test_bus_error_describe_matches_manual_example():
    e = BusErrorEvent(0.0, BusState.PASSIVE, ProtocolError.NO_ACK, 0x10, 128, 12)
    assert e.describe() == "Bus Passive, No ACK, Tx timeout; Tx errors 128, Rx errors 12"

def test_bus_error_describe_no_error_no_flags():
    e = BusErrorEvent(0.0, BusState.WARNING, ProtocolError.NONE, 0, 96, 0)
    assert e.describe() == "Bus Warning, No error; Tx errors 96, Rx errors 0"

def test_format_bitrate():
    assert format_bitrate(500_000) == "500 kbit/s"
    assert format_bitrate(83_333) == "83.333 kbit/s"
    assert format_bitrate(1_000_000) == "1 Mbit/s"
```

- [ ] **Step 3: Run** `.venv\Scripts\python -m pytest tests/test_frame.py -v`. Expected: FAIL (ImportError).

- [ ] **Step 4: Implement** `frame.py` and `driver.py` with the interfaces above. `describe()` text rules:
  - State names: `Bus Active`, `Bus Warning`, `Bus Passive`, `Bus Off`.
  - Error names: `No error`, `Stuff error`, `Form error`, `No ACK`, `Bit recessive error`, `Bit dominant error`, `CRC error`.
  - Each set flag bit appends `, <name>` in bit order: `0x01 Rx failed`, `0x02 Tx failed`, `0x04 Tx buffer overflow`, `0x08 USB overflow`, `0x10 Tx timeout`.
  - The text ends with `; Tx errors N, Rx errors M`.

- [ ] **Step 5: Run the tests.** Expected: PASS.

- [ ] **Step 6: Commit** everything, including the existing `docs/`, with the message `feat: project scaffold, frame model, driver interface`.

---

### Task 2: slcan protocol module

**Files:**

- Create: `buslens/bus/slcan.py`
- Test: `tests/test_slcan.py`

**Interfaces:**

- Consumes: `CanFrame`, `BusErrorEvent`, `FdFrameIgnored`, `BusState`, `ProtocolError` (Task 1).
- Produces:
  - `LEGACY_BITRATES: dict[int, str]`, which is:
    - `10_000:"S0"`, `20_000:"S1"`, `50_000:"S2"`, `100_000:"S3"`
    - `125_000:"S4"`, `250_000:"S5"`, `500_000:"S6"`
    - `800_000:"S7"`, `1_000_000:"S8"`
  - `V25_EXTRA_BITRATES: dict[int, str]`, which is `83_333:"S9"`, `75_000:"SA"`, `62_500:"SB"`, `33_333:"SC"`, `5_000:"SD"`
  - `@dataclass(frozen=True) class FirmwareInfo`, with fields:
    - `is_v25: bool`
    - `slcan_version: int | None`
    - `board: str`
    - `mcu: str`
    - `serial: str`
    - `raw: str`
  - `parse_version(reply: str) -> FirmwareInfo`
  - `supported_bitrates(fw: FirmwareInfo) -> list[int]`
  - `bitrate_command(bitrate: int, fw: FirmwareInfo) -> str` (raises `ValueError` if unsupported)
  - `parse_line(line: str, timestamp: float) -> CanFrame | BusErrorEvent | FdFrameIgnored | None`
  - `FEEDBACK_ERRORS: dict[str, str]`

- [ ] **Step 1: Write the failing tests:**

```python
V25 = "+Board: Multiboard\tMCU: STM32G431\tDevID: 1128\tFirmware: 2494465\tSlcan: 105\tClock: 160\tChannels: 1\tQuartz: No\tLimits: 512,256,128,128,32,32,16,16"

def test_parse_version_v25():
    fw = parse_version(V25)
    assert fw.is_v25 and fw.slcan_version == 105 and fw.board == "Multiboard" and fw.mcu == "STM32G431"

def test_parse_version_legacy():
    fw = parse_version("V1013")
    assert not fw.is_v25 and fw.slcan_version is None

def test_bitrates_by_firmware():
    assert 83_333 in supported_bitrates(parse_version(V25))
    assert 83_333 not in supported_bitrates(parse_version("V1013"))
    assert bitrate_command(500_000, parse_version("V1013")) == "S6"
    assert bitrate_command(83_333, parse_version(V25)) == "S9"
    with pytest.raises(ValueError):
        bitrate_command(83_333, parse_version("V1013"))

def test_parse_standard_and_extended_frames():
    f = parse_line("t1238401F010000000000", 1.5)
    assert (f.arbitration_id, f.is_extended, f.dlc, f.data, f.timestamp) == (0x123, False, 8, bytes.fromhex("401F010000000000"), 1.5)
    f = parse_line("T0CF004038000000803E000000", 0.0)
    assert (f.arbitration_id, f.is_extended) == (0x0CF00403, True)

def test_parse_rtr():
    f = parse_line("r3210", 0.0)
    assert f.is_remote and f.dlc == 0 and f.data == b""
    f = parse_line("R0000123A2", 0.0)
    assert f.is_remote and f.is_extended and f.dlc == 2 and f.data == b""

def test_parse_error_report():
    e = parse_line("E2310800C", 0.0)
    assert (e.state, e.last_error, e.flags, e.tx_errors, e.rx_errors) == (BusState.PASSIVE, ProtocolError.NO_ACK, 0x10, 128, 12)

def test_fd_lines_flagged():
    assert isinstance(parse_line("d1239" + "00" * 12, 0.0), FdFrameIgnored)

@pytest.mark.parametrize("junk", ["", "zzz", "L27", "#", "t12", "t1238401F", "t123940000000000000000", "&t1230", "E23"])
def test_junk_returns_none(junk):
    assert parse_line(junk, 0.0) is None
```

- [ ] **Step 2: Run** `.venv\Scripts\python -m pytest tests/test_slcan.py -v`. Expected: FAIL.

- [ ] **Step 3: Implement `slcan.py`.**
  - `parse_version`: split on `\t`. If there are 7 or more parts, it's v25. Strip a leading `+` from the first part, then split each `Key: value` pair. Read `Board`, `MCU`, `Serial`, and `Slcan` (as an int).
  - `parse_line` length checks:
    - 3 hex digits of ID for `t`/`r`, 8 for `T`/`R`
    - DLC is one digit from 0 to 8
    - a data frame has exactly 2×DLC hex digits after the DLC; any other length returns `None`
  - Lines with an `&` or `$` channel prefix return `None` (single channel only).
  - Error reports are `E` followed by exactly 8 hex digits.
  - `FEEDBACK_ERRORS` maps:
    - `"1"` invalid command
    - `"2"` invalid parameter
    - `"3"` must be open
    - `"4"` must be closed
    - `"5"` HAL error
    - `"6"` not supported
    - `"7"` Tx buffer full
    - `"8"` bus off
    - `"9"` cannot send in silent mode
    - `":"` bitrate not set
    - `";"` option bytes failed
    - `"<"` reconnect USB
    - `"="` parameter out of range

- [ ] **Step 4: Run the tests.** Expected: PASS.

- [ ] **Step 5: Commit** with `feat: slcan protocol parsing`.

---

### Task 3: CANable driver and fake serial port

**Files:**

- Create: `buslens/bus/canable.py`, `tests/fakes.py`
- Test: `tests/test_canable.py`

**Interfaces:**

- Consumes: Tasks 1 and 2.
- Produces:
  - `class SerialLike(Protocol)`:
    - `write(data: bytes) -> int`
    - `read(size: int) -> bytes`
    - `in_waiting: int`
    - `timeout: float | None`
    - `reset_input_buffer() -> None`
    - `close() -> None`
  - `class CanableDriver(Driver)`:
    - `name = "CANable"`
    - `__init__(self, port_factory: Callable[[str], SerialLike] = open_serial, port_lister: Callable[[], list[tuple[str, str]]] = list_canable_ports, clock: Callable[[], float] = time.perf_counter)`
  - `open_serial(port: str) -> serial.Serial`
  - `list_canable_ports() -> list[tuple[str, str]]`, returning `(device, serial_number)` for every port with VID 0x16D0 and PID 0x117E
  - `firmware_info: FirmwareInfo | None` (set after open)
- Produces (`tests/fakes.py`):
  - `class FakeCanable` (implements `SerialLike`), with constructor `FakeCanable(firmware: Literal["v25", "legacy"], reject: dict[str, str] | None = None)`
  - `commands: list[str]`
  - `open(port: str) -> FakeCanable` (sets `closed = False` and returns itself; tests pass `fake.open` as the port factory so a probe can be followed by a real open)
  - `inject(text: str) -> None` (queues raw text for `read`)
  - `unplug() -> None` (later `read`/`write` raise `OSError`)
  - `closed: bool`

- [ ] **Step 1: Write the fake.** It splits written bytes on `\r` and appends each non-empty command to `commands`. It replies as follows:
  - **v25:**
    - `C` gets no reply and resets to legacy feedback.
    - `V` replies with the `V25` string from Task 2 followed by `\r`.
    - `MF` switches to advanced feedback.
    - A known command replies `\r`, or `#\r` once advanced feedback is on.
    - Unknown or unsupported commands reply `\a`, or `#1\r` in advanced mode.
    - `reject={"S6": "5"}` makes `S6` reply `#5\r`.
  - **legacy:**
    - `V` replies `V1013\r`.
    - Accepts `C` (no reply), `S0`–`S8` and `O`.
    - Anything else gets `\a`.

  `read(size)` returns up to `size` queued bytes, or `b""` if there are none.

- [ ] **Step 2: Write the failing tests:**

```python
def make(firmware, **kw):
    fake = FakeCanable(firmware, **kw)
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "20A1338C36305011")])
    return fake, drv, drv.list_devices()[0]

def test_list_devices_probes_firmware():
    fake, drv, dev = make("v25")
    assert (dev.port, dev.serial_number, dev.firmware) == ("COM21", "20A1338C36305011", "CANable 2.5 (Slcan 105)")
    assert 83_333 in dev.bitrates and fake.closed

def test_v25_listen_only_sequence():
    fake, drv, dev = make("v25")
    drv.open(dev, 500_000, listen_only=True)
    assert fake.commands[-6:] == ["C", "V", "S6", "MF", "ME", "OS"]
    assert drv.description == "CANable 2.5 (Slcan 105) COM21"

def test_v25_normal_sequence():
    fake, drv, dev = make("v25")
    drv.open(dev, 250_000, listen_only=False)
    assert fake.commands[-6:] == ["C", "V", "S5", "MF", "ME", "ON"]

def test_legacy_normal_sequence():
    fake, drv, dev = make("legacy")
    drv.open(dev, 500_000, listen_only=False)
    assert fake.commands[-4:] == ["C", "V", "S6", "O"]

def test_legacy_listen_only_refused_and_nothing_opened():
    fake, drv, dev = make("legacy")
    with pytest.raises(ListenOnlyUnavailable):
        drv.open(dev, 500_000, listen_only=True)
    assert "O" not in fake.commands and "OS" not in fake.commands and fake.closed and not drv.is_open

def test_unsupported_bitrate_on_legacy():
    fake, drv, dev = make("legacy")
    with pytest.raises(DriverError, match="83.333 kbit/s"):
        drv.open(dev, 83_333, listen_only=False)

def test_feedback_error_reported():
    fake, drv, dev = make("v25", reject={"S6": "5"})
    with pytest.raises(DriverError, match="HAL error"):
        drv.open(dev, 500_000, listen_only=True)

def test_read_handles_split_lines_and_noise():
    fake, drv, dev = make("v25")
    drv.open(dev, 500_000, listen_only=True)
    fake.inject("t1238401F01")
    first = drv.read(0.01)
    fake.inject("0000000000\r\a#\rL27\rzzz\rT0CF004038000000803E000000\rE2310800C\r")
    items = first + drv.read(0.01)
    frames = [i for i in items if isinstance(i, CanFrame)]
    assert [f.arbitration_id for f in frames] == [0x123, 0x0CF00403]
    assert any(isinstance(i, BusErrorEvent) for i in items)

def test_unplug_raises_driver_error_and_closes():
    fake, drv, dev = make("v25")
    drv.open(dev, 500_000, listen_only=True)
    fake.unplug()
    with pytest.raises(DriverError, match="disconnected"):
        drv.read(0.01)
    assert not drv.is_open

def test_close_sends_C():
    fake, drv, dev = make("v25")
    drv.open(dev, 500_000, listen_only=True)
    drv.close()
    assert fake.commands[-1] == "C" and fake.closed
```

- [ ] **Step 3: Run** `.venv\Scripts\python -m pytest tests/test_canable.py -v`. Expected: FAIL.

- [ ] **Step 4: Implement `canable.py`.**
  - **`list_devices`:** open each listed port, send `\rC\r`, drain, send `V\r`, read the reply, close. Then:
    - v25 firmware: `"CANable 2.5 (Slcan N)"`
    - legacy firmware: `"slcan (legacy)"`
    - if `OSError` on open: `"unavailable (port in use)"` with no bitrates
  - **`open`:** run the spec's sequence ("CANable backend", steps 1–7). Call `_command(cmd) -> str`, which writes `cmd + "\r"` and reads until `\r` or `\a` with a 0.5 s timeout:
    - `\a` → `DriverError(f"CANable rejected '{cmd}'")`
    - `#<code>` → `DriverError(f"CANable rejected '{cmd}': {FEEDBACK_ERRORS[code]}")`
    - `C` takes no reply, so drain the port instead of waiting
    - for `MF`, accept either `\r` or `#\r`

    Checks before opening the channel:
    - Raise `ListenOnlyUnavailable` (closing the port first) before any open command if the firmware is legacy and `listen_only` is set. Message: `This CANable's firmware can't confirm listen-only mode. Switch listen-only off, or update it to CANable 2.5 firmware.`
    - Unsupported bitrate: `DriverError(f"{format_bitrate(b)} isn't supported by this CANable's firmware")`.

    Record `t0 = clock()` once the channel is open.
  - **`read`:**
    - Set the port timeout, then read `max(1, in_waiting)` bytes.
    - Keep a partial-line buffer. Split on `\r`, strip `\a` characters, and skip lines starting with `#`.
    - Call `slcan.parse_line(line, clock() - t0)` and drop `None` results.
    - On `OSError`: mark closed, close the port quietly, and raise `DriverError("CANable disconnected")`.
  - **`description`:** `f"CANable 2.5 (Slcan {v}) {port}"` for v25, or `f"CANable slcan {port}"` for legacy.

- [ ] **Step 5: Run the tests.** Expected: PASS.

- [ ] **Step 6: Commit** with `feat: CANable slcan driver with listen-only safety`.

---

### Task 4: Simulation driver

**Files:**

- Create: `buslens/bus/simulation.py`
- Test: `tests/test_simulation.py`

**Interfaces:**

- Consumes: Task 1, plus `LEGACY_BITRATES` and `V25_EXTRA_BITRATES` (Task 2).
- Produces: `class SimulationDriver(Driver)`:
  - `name = "Simulation"`
  - `__init__(self, true_bitrate: int | None = 500_000, clock: Callable[[], float] = time.perf_counter)`
  - `list_devices()` returns `[DeviceInfo("simulation", "SIM", "0", "Simulation", <all legacy + v25 bitrates>)]`
  - `description == "Simulation"`

- [ ] **Step 1: Write the failing tests:**

```python
def collect(drv, seconds):
    end = time.perf_counter() + seconds; out = []
    while time.perf_counter() < end:
        out += drv.read(0.02)
    return out

def test_traffic_at_true_bitrate():
    drv = SimulationDriver(500_000); dev = drv.list_devices()[0]
    drv.open(dev, 500_000, listen_only=True)
    items = collect(drv, 0.3); drv.close()
    ids = {i.arbitration_id for i in items if isinstance(i, CanFrame)}
    assert {0x123, 0x0CF00403} <= ids
    assert all(isinstance(i, CanFrame) for i in items)

def test_wrong_bitrate_gives_errors_not_frames():
    drv = SimulationDriver(250_000); dev = drv.list_devices()[0]
    drv.open(dev, 500_000, listen_only=True)
    items = collect(drv, 0.3); drv.close()
    assert not any(isinstance(i, CanFrame) for i in items)
    assert any(isinstance(i, BusErrorEvent) and i.last_error == ProtocolError.STUFF for i in items)

def test_silent_bus():
    drv = SimulationDriver(None); dev = drv.list_devices()[0]
    drv.open(dev, 500_000, listen_only=True)
    assert collect(drv, 0.2) == []
```

- [ ] **Step 2: Run the tests.** Expected: FAIL.

- [ ] **Step 3: Implement.**
  - **Frame schedule** (periods measured from open):
    - `0x123` std, 8 bytes, every 10 ms. Bytes 0–1 hold EngineSpeed raw (rpm×4, little endian), sweeping 800→3000 rpm. Byte 2 holds Gear 0–2.
    - `0x0CF00403` ext, 8 bytes, every 20 ms. Bytes 3–4 hold rpm×8, little endian.
    - `0x18FEF100` ext, 8 bytes, every 100 ms.
    - `0x321` std RTR, DLC 0, every 1000 ms.
  - **Wrong bitrate** (`true_bitrate` differs from the opened rate): emit `BusErrorEvent(state=WARNING, last_error=STUFF, flags=0x01, tx=0, rx=96)` every 100 ms.
  - **`true_bitrate=None`:** emit nothing.
  - **`read(timeout)`:** sleep until the next due item or the timeout, whichever comes first.

- [ ] **Step 4: Run the tests.** Expected: PASS.

- [ ] **Step 5: Commit** with `feat: simulation driver`.

---

### Task 5: Bus reader thread

**Files:**

- Create: `buslens/bus/reader.py`
- Test: `tests/test_reader.py`

**Interfaces:**

- Consumes: `Driver`, `DriverError` (Task 1); `SimulationDriver` (Task 4) in tests.
- Produces:
  - `@dataclass(frozen=True) class TraceNote: text: str`
  - `@dataclass(frozen=True) class ReaderStopped: reason: str` (`""` means stopped by the user)
  - `DisplayItem = CanFrame | BusErrorEvent | TraceNote | ReaderStopped`
  - `class BusReader`:
    - `__init__(self, driver: Driver, display_queue: queue.SimpleQueue)`
    - `start() -> None`
    - `stop(timeout: float = 2.0) -> None` (joins the thread and closes the driver)
    - `set_log_sink(sink: Callable[[CanFrame], None] | None) -> None` (thread-safe)
    - `running: bool`

- [ ] **Step 1: Write the failing tests:**

```python
def test_frames_go_to_display_and_log():
    drv = SimulationDriver(500_000); dev = drv.list_devices()[0]
    drv.open(dev, 500_000, True)
    q = queue.SimpleQueue(); logged = []
    r = BusReader(drv, q); r.set_log_sink(logged.append); r.start()
    time.sleep(0.2); r.stop()
    items = drain(q)
    assert any(isinstance(i, CanFrame) for i in items) and logged
    assert isinstance(items[-1], ReaderStopped) and items[-1].reason == ""
    assert not drv.is_open

def test_driver_error_stops_reader_with_reason():
    fake = FakeCanable("v25")
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "X")])
    drv.open(drv.list_devices()[0], 500_000, True)
    q = queue.SimpleQueue(); r = BusReader(drv, q); r.start()
    fake.unplug(); time.sleep(0.2)
    items = drain(q)
    assert isinstance(items[-1], ReaderStopped) and "disconnected" in items[-1].reason
    assert not r.running

def test_fd_note_once_per_session():
    # a stub Driver whose read() returns [FdFrameIgnored(0.0)] each call
    ...
    assert sum(isinstance(i, TraceNote) for i in items) == 1
```

(`drain(q)` is a small helper in the test file that empties the queue into a list.)

- [ ] **Step 2: Run the tests.** Expected: FAIL.

- [ ] **Step 3: Implement.**
  - The loop calls `driver.read(0.05)`.
  - Every `CanFrame` and `BusErrorEvent` goes onto the queue. `CanFrame`s also go to the current log sink, synchronously in this thread.
  - The first `FdFrameIgnored` of a session becomes `TraceNote("CAN FD frames seen on the bus; BusLens shows classic CAN only.")`; later ones are dropped.
  - On `DriverError`: close the driver and put `ReaderStopped(str(e))`.
  - On `stop()`: put `ReaderStopped("")`.

- [ ] **Step 4: Run the tests.** Expected: PASS.

- [ ] **Step 5: Commit** with `feat: bus reader thread`.

---

### Task 6: Bitrate finder

**Files:**

- Create: `buslens/bus/bitrate_finder.py`
- Test: `tests/test_bitrate_finder.py`

**Interfaces:**

- Consumes: `Driver`, `DeviceInfo`, `ListenOnlyUnavailable` (Task 1); `SimulationDriver` (Task 4); `FakeCanable` (Task 3).
- Produces:
  - `PREFERRED_ORDER = [500_000, 250_000, 125_000, 1_000_000, 100_000, 83_333, 50_000, 33_333, 20_000, 10_000]`
  - `candidate_order(supported: Iterable[int]) -> list[int]`
  - `find_bitrate(driver, device, *, listen_seconds=1.0, min_frames=5, enough_frames=20, cancel: threading.Event | None = None, progress: Callable[[int, str], None] | None = None) -> int | None`
  - Progress outcomes: `"trying"`, `"no traffic"`, `"errors"`, `"found"`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_candidate_order_preferred_then_rest_descending():
    assert candidate_order([5_000, 1_000_000, 500_000, 800_000, 83_333, 62_500]) == [500_000, 1_000_000, 83_333, 800_000, 62_500, 5_000]

def test_finds_true_rate_and_reports_progress():
    drv = SimulationDriver(250_000); log = []
    rate = find_bitrate(drv, drv.list_devices()[0], listen_seconds=0.3, progress=lambda r, o: log.append((r, o)))
    assert rate == 250_000
    assert (500_000, "errors") in log and log[-1] == (250_000, "found")
    assert not drv.is_open

def test_no_traffic_returns_none():
    drv = SimulationDriver(None)
    assert find_bitrate(drv, drv.list_devices()[0], listen_seconds=0.05) is None

def test_cancel_returns_none_and_closes():
    drv = SimulationDriver(None); ev = threading.Event(); ev.set()
    assert find_bitrate(drv, drv.list_devices()[0], listen_seconds=0.05, cancel=ev) is None
    assert not drv.is_open

def test_always_listen_only_and_legacy_refuses():
    fake = FakeCanable("legacy")
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "X")])
    with pytest.raises(ListenOnlyUnavailable):
        find_bitrate(drv, drv.list_devices()[0], listen_seconds=0.05)
```

- [ ] **Step 2: Run the tests.** Expected: FAIL.

- [ ] **Step 3: Implement.** For each rate in `candidate_order(device.bitrates)`:
  - Report `"trying"`, then call `driver.open(device, rate, listen_only=True)`.
  - Read until `listen_seconds` pass, or `enough_frames` frames arrive, or `cancel` is set.
  - Always close the driver in a `finally` block.
  - **Win:** at least `min_frames` frames, and no `BusErrorEvent` whose `last_error != ProtocolError.NONE`.
  - Otherwise report `"errors"` if any protocol error was seen, else `"no traffic"`.
  - Return the first rate that wins.

- [ ] **Step 4: Run the tests.** Expected: PASS.

- [ ] **Step 5: Commit** with `feat: bitrate finder`.

---

### Task 7: DBC database

**Files:**

- Create: `buslens/db/__init__.py`, `buslens/db/database.py`, `tests/fixtures/sample.dbc`, `tests/fixtures/conflict.dbc`, `tests/paths.py`
- Test: `tests/test_database.py`

**Interfaces:**

- Consumes: `CanFrame` (Task 1).
- Produces (`tests/paths.py`, imported by later UI tests):
  - `SAMPLE: str` and `CONFLICT: str` (absolute paths to the fixtures)
  - `SAMPLE_BYTES: bytes` (the content of `sample.dbc`)
- Produces:
  - `@dataclass(frozen=True) class SignalValue`, with fields:
    - `name: str`
    - `raw: int | float`
    - `physical: int | float`
    - `unit: str`
    - `text: str | None` (the value-table entry)

    Property `display -> str`: the `text`, or `f"{physical:g}"`, followed by ` {unit}` when a unit is set.
  - `class DatabaseError(Exception)`
  - `pgn_of(frame_id: int) -> int`
  - `class Database`:
    - `paths: list[str]` (property)
    - `associate(path: str) -> list[str]` (returns warnings; raises `DatabaseError`)
    - `dissociate(path: str) -> None`
    - `lookup(frame_id: int, is_extended: bool) -> cantools.database.can.Message | None`
    - `message_name(frame: CanFrame) -> str`
    - `decode(frame: CanFrame) -> list[SignalValue] | None`
    - `messages() -> list[cantools.database.can.Message]`

- [ ] **Step 1: Write the fixtures.** `tests/fixtures/sample.dbc` (exact content):

```text
VERSION ""

NS_ :

BS_:

BU_: ECU

BO_ 291 EngineData: 8 ECU
 SG_ EngineSpeed : 0|16@1+ (0.25,0) [0|16383.75] "rpm" Vector__XXX
 SG_ Gear : 16|4@1+ (1,0) [0|15] "" Vector__XXX

BO_ 2364539904 EEC1: 8 ECU
 SG_ EngSpeed : 24|16@1+ (0.125,0) [0|8031.875] "rpm" Vector__XXX

BA_DEF_ BO_  "VFrameFormat" ENUM  "StandardCAN","ExtendedCAN","reserved","J1939PG";
BA_DEF_DEF_  "VFrameFormat" "StandardCAN";
BA_ "VFrameFormat" BO_ 2364539904 3;

VAL_ 291 Gear 0 "Neutral" 1 "First" 2 "Second" ;
```

`tests/fixtures/conflict.dbc` has the same header plus `BO_ 291 OtherEngine: 8 ECU` with one signal `X : 0|8@1+ (1,0) [0|255] "" Vector__XXX`.

- [ ] **Step 2: Write the failing tests:**

```python
def frame(i, ext, data): return CanFrame(0.0, i, ext, False, len(data), data)

def test_pgn_of():
    assert pgn_of(0x0CF00403) == 0xF004 and pgn_of(0x18FEF100) == 0xFEF1 and pgn_of(0x18EAFF00) == 0xEA00

def test_decode_standard_with_value_table():
    db = Database(); assert db.associate(SAMPLE) == []
    sig = {s.name: s for s in db.decode(frame(0x123, False, bytes([0x40, 0x1F, 0x01, 0, 0, 0, 0, 0])))}
    assert sig["EngineSpeed"].physical == 2000.0 and sig["EngineSpeed"].display == "2000 rpm"
    assert sig["Gear"].raw == 1 and sig["Gear"].text == "First" and sig["Gear"].display == "First"

def test_j1939_pgn_fallback_any_source_address():
    db = Database(); db.associate(SAMPLE)
    f = frame(0x0CF00403, True, bytes([0, 0, 0, 0x80, 0x3E, 0, 0, 0]))
    assert db.message_name(f) == "EEC1"
    assert db.decode(f)[0].physical == 2000.0
    assert db.message_name(frame(0x18F00400, True, bytes(8))) == "EEC1"   # other priority
    assert db.message_name(frame(0x0F004, False, bytes(8))) == ""           # std frames never use PGN fallback

def test_conflict_first_wins_with_warning():
    db = Database(); db.associate(SAMPLE)
    assert db.associate(CONFLICT) == ["ID 0x123 is defined in sample.dbc and conflict.dbc; using sample.dbc"]
    assert db.message_name(frame(0x123, False, bytes(8))) == "EngineData"

def test_dissociate():
    db = Database(); db.associate(SAMPLE); db.dissociate(SAMPLE)
    assert db.paths == [] and db.message_name(frame(0x123, False, bytes(8))) == ""

def test_short_frame_decodes_available_signals_or_none():
    db = Database(); db.associate(SAMPLE)
    result = db.decode(frame(0x123, False, bytes([0x40, 0x1F])))
    assert result is None or [s.name for s in result] == ["EngineSpeed"]

def test_invalid_dbc_raises_database_error(tmp_path):
    p = tmp_path / "bad.dbc"; p.write_text("BO_ nonsense")
    with pytest.raises(DatabaseError):
        Database().associate(str(p))

def test_latin1_dbc_loads(tmp_path):
    p = tmp_path / "l1.dbc"
    p.write_bytes(SAMPLE_BYTES + b'\nCM_ BO_ 291 "Drehzahl \xe9";\n')
    assert Database().associate(str(p)) == []
```

- [ ] **Step 3: Run** `.venv\Scripts\python -m pytest tests/test_database.py -v`. Expected: FAIL.

- [ ] **Step 4: Implement.**
  - **Loading:** `cantools.database.load_file(path, database_format="dbc", strict=False, encoding="cp1252")`. Wrap any exception in `DatabaseError(f"Couldn't load {basename}: {e}")`.
  - **`pgn_of`:**

```python
pgn = (frame_id >> 8) & 0x3FFFF
if ((pgn >> 8) & 0xFF) < 240:
    pgn &= 0x3FF00
return pgn
```

  - **Which messages are J1939:** any of:
    - `message.protocol == "j1939"`
    - the message's `VFrameFormat` attribute resolves to `"J1939PG"`
    - the database attribute `ProtocolType == "J1939"` and the message is extended
  - **`lookup` order:**
    1. Exact `(frame_id, is_extended)` match, across DBCs in association order.
    2. Then, only for extended frames, a PGN match among J1939 messages.
  - **`decode`:** call `message.decode` twice, both with `allow_truncated=True`:
    - with `decode_choices=False, scaling=False` for the raw values
    - with `decode_choices=True, scaling=True` for the physical values; `NamedSignalValue` supplies `.name` (the text) and `.value`

    Return `None` on any decode exception.

- [ ] **Step 5: Run the tests.** Expected: PASS.

- [ ] **Step 6: Commit** with `feat: DBC association and decoding with J1939 PGN fallback`.

---

### Task 8: Filters

**Files:**

- Create: `buslens/filters/__init__.py`, `buslens/filters/model.py`
- Test: `tests/test_filters.py`

**Interfaces:**

- Consumes: `CanFrame`, `Direction` (Task 1).
- Produces:
  - `@dataclass class FilterEntry`, with fields:
    - `id_from: int`
    - `id_to: int`
    - `id_type: Literal["std", "ext", "all"] = "all"`
    - `msg_type: Literal["data", "rtr", "all"] = "all"`
    - `direction: Literal["rx", "tx", "all"] = "all"`
    - `channel: int | None = None`
    - `message_name: str | None = None`

    Method `matches(frame) -> bool`.
  - `@dataclass class NamedFilter`, with fields:
    - `name: str`
    - `filter_type: Literal["pass", "stop"]`
    - `entries: list[FilterEntry]`
    - `enabled: bool = True`
  - `@dataclass class AppliedFilters`, with fields:
    - `filter_names: list[str]`
    - `enabled: bool = False`
  - `is_blocked(frame: CanFrame, applied: AppliedFilters, library: list[NamedFilter]) -> bool`
  - `to_dict` and `from_dict` (module functions) for all three dataclasses, for the workspace.

- [ ] **Step 1: Write the failing tests:**

```python
STD = lambda i: CanFrame(0.0, i, False, False, 8, bytes(8))
EXT = lambda i: CanFrame(0.0, i, True, False, 8, bytes(8))

def test_disabled_never_blocks():
    lib = [NamedFilter("only", "pass", [FilterEntry(0x123, 0x123)])]
    assert not is_blocked(STD(0x200), AppliedFilters(["only"], enabled=False), lib)

def test_pass_filter():
    lib = [NamedFilter("only", "pass", [FilterEntry(0x123, 0x123)])]
    on = AppliedFilters(["only"], True)
    assert not is_blocked(STD(0x123), on, lib) and is_blocked(STD(0x200), on, lib)

def test_stop_filter_range():
    lib = [NamedFilter("noise", "stop", [FilterEntry(0x700, 0x7FF)])]
    on = AppliedFilters(["noise"], True)
    assert is_blocked(STD(0x7DF), on, lib) and not is_blocked(STD(0x123), on, lib)

def test_first_matching_filter_wins_else_last_filter_type_decides():
    lib = [NamedFilter("stop1xx", "stop", [FilterEntry(0x100, 0x1FF)]),
           NamedFilter("pass150", "pass", [FilterEntry(0x150, 0x150)])]
    on = AppliedFilters(["stop1xx", "pass150"], True)
    assert is_blocked(STD(0x150), on, lib)        # stop1xx matched first
    assert is_blocked(STD(0x300), on, lib)        # nothing matched; last filter is pass -> blocked

def test_id_type_and_missing_and_disabled_filters():
    lib = [NamedFilter("stdonly", "stop", [FilterEntry(0x123, 0x123, id_type="std")]),
           NamedFilter("off", "stop", [FilterEntry(0, 0x1FFFFFFF)], enabled=False)]
    on = AppliedFilters(["missing", "stdonly", "off"], True)
    assert is_blocked(STD(0x123), on, lib) and not is_blocked(EXT(0x123), on, lib)
```

- [ ] **Step 2: Run the tests.** Expected: FAIL.

- [ ] **Step 3: Implement `is_blocked`.** This is BUSMASTER's `bToBeBlocked`:

```python
if not applied.enabled: return False
blocked = False
for name in applied.filter_names:
    f = library_by_name.get(name)
    if f is None or not f.enabled: continue
    blocked = f.filter_type == "pass"
    if any(e.matches(frame) for e in f.entries):
        return not blocked
return blocked
```

  For `FilterEntry.matches`:
  - The ID must be in `[id_from, id_to]`.
  - `id_type` checks `is_extended`.
  - `msg_type` checks `is_remote`.
  - `direction` checks `frame.direction`.
  - `channel` checks `frame.channel`; `None` matches all channels.

- [ ] **Step 4: Run the tests.** Expected: PASS.

- [ ] **Step 5: Commit** with `feat: BUSMASTER-compatible filters`.

---

### Task 9: Time formatting, log format and log writer

**Files:**

- Create: `buslens/timefmt.py`, `buslens/logfile/__init__.py`, `buslens/logfile/format.py`, `buslens/logfile/writer.py`
- Test: `tests/test_timefmt.py`, `tests/test_logfile.py`

**Interfaces:**

- Consumes: `CanFrame`, `format_bitrate` (Task 1); `AppliedFilters`, `NamedFilter`, `is_blocked` (Task 8).
- Produces (`timefmt.py`):
  - `class TimeMode(Enum): SYSTEM = "system"; ABSOLUTE = "absolute"; RELATIVE = "relative"`
  - `TICKS_PER_SECOND = 10_000`
  - `format_ticks(ticks: int) -> str`
  - `system_ticks(start_wall: datetime, t: float) -> int`
  - `format_time(mode: TimeMode, start_wall: datetime, t: float, prev_t: float | None) -> str`
- Produces (`format.py`):
  - `format_id(frame_id: int, hex_mode: bool) -> str`
  - `format_data(data: bytes, hex_mode: bool) -> str`
  - `format_log_line(frame: CanFrame, time_text: str, hex_mode: bool) -> str`
  - `@dataclass(frozen=True) class LogHeaderInfo`, with fields:
    - `hex_mode: bool`
    - `time_mode: TimeMode`
    - `channels: list[tuple[int, str, int]]` (channel, description, bps)
    - `database_paths: list[str]`
  - `format_header(info: LogHeaderInfo, started: datetime) -> list[str]`
  - `format_footer(ended: datetime) -> list[str]`
- Produces (`writer.py`):
  - `@dataclass class LogConfig`, with fields:
    - `path: str = ""`
    - `time_mode: TimeMode = TimeMode.SYSTEM`
    - `hex_mode: bool = True`
    - `append: bool = False`
    - `channel: int | None = None`
    - `start_trigger_id: int | None = None`
    - `stop_trigger_id: int | None = None`
    - `filters: AppliedFilters = field(default_factory=lambda: AppliedFilters([]))`
  - `class LogError(Exception)`
  - `class LogWriter`:
    - `__init__(self, config: LogConfig, header: LogHeaderInfo, start_wall: datetime, library: list[NamedFilter], on_error: Callable[[str], None], now: Callable[[], datetime] = datetime.now)`
    - `start() -> None` (raises `LogError`)
    - `submit(frame: CanFrame) -> None` (thread-safe, non-blocking)
    - `stop() -> None`

- [ ] **Step 1: Write the failing tests:**

```python
def test_format_ticks():
    assert format_ticks(14 * 36_000_000 + 19 * 600_000 + 11 * 10_000 + 4184) == "14:19:11:4184"

def test_format_time_modes():
    start = datetime(2026, 12, 11, 14, 19, 11, 400_000)
    assert format_time(TimeMode.SYSTEM, start, 0.0184, None) == "14:19:11:4184"
    assert format_time(TimeMode.ABSOLUTE, start, 61.5, None) == "00:01:01:5000"
    assert format_time(TimeMode.RELATIVE, start, 2.0, 1.25) == "00:00:00:7500"
    assert format_time(TimeMode.RELATIVE, start, 2.0, None) == "00:00:00:0000"

def test_log_lines():
    z = CanFrame(0.0, 0x099, False, False, 8, bytes(8))
    assert format_log_line(z, "14:19:11:4184", True) == "14:19:11:4184 Rx 1 0x099 s 8 00 00 00 00 00 00 00 00 "
    assert format_log_line(z, "t", False) == "t Rx 1 0153 s 8 000 000 000 000 000 000 000 000"
    assert format_log_line(CanFrame(0.0, 0x18FEF100, True, False, 2, b"\x01\xff"), "t", True) == "t Rx 1 0x18FEF100 x 2 01 FF "
    assert format_log_line(CanFrame(0.0, 0x321, False, True, 0, b""), "t", True) == "t Rx 1 0x321 sr 0 "

def test_header_and_footer():
    info = LogHeaderInfo(True, TimeMode.SYSTEM, [(1, "CANable 2.5 (Slcan 105) COM21", 500_000)], [r"C:\dbc\truck.dbc"])
    assert format_header(info, datetime(2026, 12, 11, 9, 5, 3, 42_000)) == [
        "***BUSMASTER Ver 3.2.2***", "***PROTOCOL CAN***",
        "***NOTE: PLEASE DO NOT EDIT THIS DOCUMENT***", "***[START LOGGING SESSION]***",
        "***START DATE AND TIME 11:12:2026 9:5:3:42***", "***HEX***", "***SYSTEM MODE***",
        "***START CHANNEL BAUD RATE***", "***CHANNEL 1 - CANable 2.5 (Slcan 105) COM21 - 500000 bps***",
        "***END CHANNEL BAUD RATE***", "***START DATABASE FILES***", r"***C:\dbc\truck.dbc***",
        "***END DATABASE FILES***", "***<Time><Tx/Rx><Channel><CAN ID><Type><DLC><DataBytes>***"]
    assert format_footer(datetime(2026, 12, 11, 9, 6, 0, 711_000)) == [
        "***END DATE AND TIME 11:12:2026 9:6:0:711***", "***[STOP LOGGING SESSION]***", ""]

def test_writer_bytes_crlf(tmp_path):
    p = tmp_path / "a.log"
    times = iter([datetime(2026, 12, 11, 9, 5, 3, 42_000), datetime(2026, 12, 11, 9, 6, 0, 711_000)])
    w = LogWriter(LogConfig(str(p), TimeMode.ABSOLUTE), HEADER_ABS, datetime(2026, 12, 11, 9, 5, 3), [], errors.append, now=lambda: next(times))
    w.start(); w.submit(CanFrame(1.5, 0x123, False, False, 1, b"\x2a")); w.stop()
    text = p.read_bytes().decode("ascii")
    assert "\r\n00:00:01:5000 Rx 1 0x123 s 1 2A \r\n" in text
    assert text.endswith("***[STOP LOGGING SESSION]***\r\n\r\n") and "\n" not in text.replace("\r\n", "")

def test_append_mode_adds_second_session(tmp_path): ...  # two start/stop cycles with append=True -> header text appears twice

def test_triggers(tmp_path):
    # start_trigger_id=0x200: submit 0x100, 0x200, 0x100 -> logged IDs [0x200, 0x100]
    # stop_trigger_id=0x300:  submit 0x100, 0x300, 0x100 -> logged IDs [0x100, 0x300]
    ...

def test_filters_and_channel_applied(tmp_path): ...  # stop filter on 0x7DF enabled -> 0x7DF absent; channel=2 -> channel-1 frames absent

def test_start_raises_log_error_for_unwritable_path(tmp_path):
    w = LogWriter(LogConfig(str(tmp_path / "missing_dir" / "x.log")), HEADER_ABS, datetime.now(), [], print)
    with pytest.raises(LogError):
        w.start()
```

(`HEADER_ABS` is a module-level `LogHeaderInfo` in the test with `TimeMode.ABSOLUTE`. `errors` is a list.)

- [ ] **Step 2: Run** `.venv\Scripts\python -m pytest tests/test_timefmt.py tests/test_logfile.py -v`. Expected: FAIL.

- [ ] **Step 3: Implement.**
  - **Formats** (from `Sources/BUSMASTER/Include/Utils_macro.h`):
    - ID: `0x%03X` hex or `%04d` decimal
    - data: `%02X ` per byte (keeping the trailing space) in hex, or `%03d` joined by single spaces in decimal
    - RTR data is `""`
  - **Line:** `"%s %s %s %s %s %s %s"` over time, `Rx`/`Tx`, channel, id, type code, dlc, data.
  - **Header and footer dates** use unpadded `%d` fields: `day:month:year hour:min:sec:ms`.
  - **Time modes:**
    - Absolute: `round(t * 10_000)` ticks.
    - Relative: the delta from the previous *logged* frame (the first frame is 0).
    - System: `system_ticks`, which is the time of day of `start_wall + t` in ticks.
  - **Writer:**
    - Open the file with `encoding="ascii", errors="replace", newline="\r\n"`, mode `"a"` if `append` else `"w"`. Wrap `OSError` in `LogError(f"Can't open log file {path}: {e.strerror}")`.
    - Write the header at `start()`.
    - A worker thread pulls from a `queue.SimpleQueue` and applies, in order:
      1. the channel check
      2. `is_blocked`
      3. the triggers
    - The start-trigger frame is logged; nothing is logged before it. The stop-trigger frame is logged; nothing is logged after it.
    - Flush at least once a second.
    - On a write `OSError`: call `on_error(...)` once, close the file, and drop everything after.
    - `stop()` drains the queue, writes the footer and closes.

- [ ] **Step 4: Run the tests.** Expected: PASS.

- [ ] **Step 5: Commit** with `feat: BUSMASTER .log writer and time formatting`.

---

### Task 10: Message store (display model logic)

**Files:**

- Create: `buslens/display/__init__.py`, `buslens/display/message_store.py`
- Test: `tests/test_message_store.py`

**Interfaces:**

- Consumes: `CanFrame`, `BusErrorEvent` (Task 1).
- Produces:
  - `@dataclass class Row`, with fields:
    - `item: CanFrame | BusErrorEvent`
    - `count: int`
    - `period: float | None` (seconds since this key's previous item in overwrite mode, or since the previous row in append mode)
    - `prev_timestamp: float | None`
  - `@dataclass(frozen=True) class BatchResult`, with fields:
    - `removed_from_top: int`
    - `inserted: int`
    - `changed: list[int]` (row indices after removal)
  - `class MessageStore`:
    - `__init__(self, overwrite: bool = True, buffer_size: int = 5000)`
    - `add_batch(items: Sequence[CanFrame | BusErrorEvent]) -> BatchResult`
    - `rows: Sequence[Row]` (property)
    - `__len__`
    - `clear()`
    - `set_overwrite(overwrite: bool)` (also clears)
    - `set_buffer_size(n: int)`
  - Overwrite keys: `(channel, arbitration_id, is_extended, direction)` for frames, and `("ERR", channel)` for error events.

- [ ] **Step 1: Write the failing tests:**

```python
def f(t, i=0x123): return CanFrame(t, i, False, False, 8, bytes(8))

def test_overwrite_counts_and_period():
    s = MessageStore(overwrite=True)
    r = s.add_batch([f(0.0), f(0.01), f(0.02), f(0.02, 0x200)])
    assert (r.removed_from_top, r.inserted) == (0, 2) and len(s) == 2
    assert s.rows[0].count == 3 and s.rows[0].period == pytest.approx(0.01)
    r = s.add_batch([f(0.05)])
    assert r.inserted == 0 and r.changed == [0] and s.rows[0].count == 4

def test_append_bounded_buffer():
    s = MessageStore(overwrite=False, buffer_size=3)
    r = s.add_batch([f(i / 100) for i in range(5)])
    assert (r.removed_from_top, r.inserted, len(s)) == (0, 3, 3)
    assert s.rows[0].item.timestamp == 0.02
    r = s.add_batch([f(0.1), f(0.2)])
    assert (r.removed_from_top, r.inserted, len(s)) == (2, 2, 3)

def test_error_events_single_row_in_overwrite():
    s = MessageStore(overwrite=True)
    e = lambda t: BusErrorEvent(t, BusState.WARNING, ProtocolError.STUFF, 1, 0, 96)
    s.add_batch([e(0.0), e(0.1)])
    assert len(s) == 1 and s.rows[0].count == 2

def test_throughput_4000_frames_under_100ms():
    s = MessageStore(overwrite=True)
    batch = [f(i / 4000, 0x100 + i % 50) for i in range(4000)]
    t = time.perf_counter(); s.add_batch(batch)
    assert time.perf_counter() - t < 0.1 and len(s) == 50
```

- [ ] **Step 2: Run the tests.** Expected: FAIL.

- [ ] **Step 3: Implement.**
  - Overwrite mode uses a dict from key to row index, plus a list of rows.
  - Append mode uses `collections.deque(maxlen=buffer_size)`.
  - In a batch larger than the buffer, only the last `buffer_size` items are kept: `inserted` = min(n, buffer) and `removed_from_top` = rows evicted from the existing contents.

- [ ] **Step 4: Run the tests.** Expected: PASS.

- [ ] **Step 5: Commit** with `feat: message store for overwrite/append display`.

---

### Task 11: Workspace and app settings

**Files:**

- Create: `buslens/workspace.py`
- Test: `tests/test_workspace.py`

**Interfaces:**

- Consumes: `TimeMode` (Task 9), `LogConfig` (Task 9), `NamedFilter`, `AppliedFilters`, `to_dict`/`from_dict` (Task 8).
- Produces:
  - `DEFAULT_COLUMNS = ["Time", "Tx/Rx", "Channel", "Msg Type", "ID", "Message", "DLC", "Data Byte(s)", "Count", "Period"]`
  - `@dataclass class MessageWindowSettings`, with fields:
    - `overwrite: bool = True`
    - `interpret: bool = False`
    - `time_mode: TimeMode = TimeMode.SYSTEM`
    - `buffer_size: int = 5000`
    - `columns: list[str]` (default `DEFAULT_COLUMNS`)
    - `hidden_columns: list[str]` (default `["Count", "Period"]`)
    - `colors: dict[str, str]` (key `"0x123"` or a message name, value `"#RRGGBB"`)
  - `@dataclass class Workspace`, with fields:
    - `driver: str = "simulation"`
    - `device_serial: str = ""`
    - `bitrate: int = 500_000`
    - `listen_only: bool = True`
    - `databases: list[str]`
    - `filters: list[NamedFilter]`
    - `display_filters: AppliedFilters`
    - `log: LogConfig`
    - `logging_enabled: bool = False`
    - `msgwnd: MessageWindowSettings`
    - `hex_mode: bool = True`
    - `show_trace: bool = True`
    - `show_status: bool = True`
    - `geometry: dict[str, str]`
  - `load_workspace(path: str) -> tuple[Workspace, list[str]]` (returns warnings)
  - `save_workspace(ws: Workspace, path: str) -> None`
  - `@dataclass class AppSettings`, with fields:
    - `last_workspace: str | None = None`
    - `recent: list[str]` (max 5, most recent first)
  - `settings_path() -> Path` (`%APPDATA%\BusLens\settings.json`)
  - `load_app_settings(path: Path | None = None) -> AppSettings`
  - `save_app_settings(s: AppSettings, path: Path | None = None) -> None`
  - The JSON has a top-level `"version": 1`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_defaults():
    ws = Workspace()
    assert ws.listen_only and ws.bitrate == 500_000 and ws.msgwnd.overwrite and ws.msgwnd.buffer_size == 5000

def test_round_trip(tmp_path):
    ws = Workspace(driver="canable", device_serial="20A1338C36305011", bitrate=250_000, databases=[r"C:\a.dbc"],
                   filters=[NamedFilter("n", "stop", [FilterEntry(0x700, 0x7FF)])],
                   display_filters=AppliedFilters(["n"], True))
    ws.log.start_trigger_id = 0x200; ws.msgwnd.colors["0x123"] = "#FF0000"
    save_workspace(ws, str(tmp_path / "w.json"))
    loaded, warnings = load_workspace(str(tmp_path / "w.json"))
    assert loaded == ws and warnings == []

def test_corrupt_json_gives_defaults_and_warning(tmp_path):
    p = tmp_path / "w.json"; p.write_text("{not json")
    ws, warnings = load_workspace(str(p))
    assert ws == Workspace() and warnings and "w.json" in warnings[0]

def test_bad_field_type_falls_back_per_field(tmp_path):
    p = tmp_path / "w.json"; p.write_text('{"version": 1, "bitrate": "fast", "listen_only": false}')
    ws, warnings = load_workspace(str(p))
    assert ws.bitrate == 500_000 and ws.listen_only is False and any("bitrate" in w for w in warnings)

def test_recent_list_capped(tmp_path):
    s = AppSettings(recent=[f"w{i}.json" for i in range(7)])
    save_app_settings(s, tmp_path / "s.json")
    assert len(load_app_settings(tmp_path / "s.json").recent) == 5
```

- [ ] **Step 2: Run the tests.** Expected: FAIL.

- [ ] **Step 3: Implement.** Write JSON with `indent=2`. Enums are stored as their values. Unknown keys are ignored. A field with the wrong type gets its default plus the warning `f"Workspace field '{name}' was invalid; using the default"`. Unreadable JSON gives `Workspace()` plus `f"Couldn't read workspace {basename}: {error}; starting with defaults"`.

- [ ] **Step 4: Run the tests.** Expected: PASS.

- [ ] **Step 5: Commit** with `feat: workspace and app settings`.

---

### Task 12: Main window shell: ribbon, MDI, trace, status bar, connect

**Files:**

- Create: `buslens/ui/__init__.py`, `buslens/ui/ribbon.py`, `buslens/ui/main_window.py`, `buslens/app.py`
- Test: `tests/test_ui_shell.py`

**Interfaces:**

- Consumes: Tasks 1, 4, 5, 9 (`LogWriter`), and 11.
- Produces (`ribbon.py`):
  - `RIBBON_SPEC: list[tuple[str, list[tuple[str, list[ActionSpec]]]]]`, i.e. a list of (tab, list of (panel, actions))
  - `@dataclass(frozen=True) class ActionSpec`, with fields:
    - `id: str`
    - `text: str`
    - `stage: int = 1` (actions with stage > 1 are disabled)
    - `checkable: bool = False`
    - `group: str | None = None`
  - `class Ribbon(QWidget)` with `actions: dict[str, QAction]` and `tab_names() -> list[str]`
- Produces (`main_window.py`):
  - `class TraceDock(QDockWidget)` with `append(text: str) -> None` (prefix `HH:MM:SS `) and `lines() -> list[str]`
  - `class MainWindow(QMainWindow)`, with attributes:
    - `ribbon: Ribbon`
    - `mdi: QMdiArea`
    - `trace: TraceDock`
    - `db_label: QLabel`
    - `log_label: QLabel`
    - `channels_label: QLabel`
    - `bus_label: QLabel`
    - `file_menu: QMenu`
- Produces (`app.py`): `class AppController(QObject)`:
  - `__init__(self, window: MainWindow, drivers: dict[str, Driver], workspace: Workspace, workspace_path: str | None = None, now: Callable[[], datetime] = datetime.now)`
  - `select_driver(name: str, device: DeviceInfo | None = None) -> None`
  - `connect() -> bool`
  - `disconnect() -> None`
  - `is_connected: bool`
  - `drain() -> None` (the 50 ms timer slot; public for tests)
  - `drivers: dict[str, Driver]`
  - `current_device: DeviceInfo | None`
  - `workspace: Workspace`

**Ribbon content.** This follows `Sources/BUSMASTER/Application/Res/ribbon1.mfcribbon-ms`, minus LIN and Node Simulation. Action ids are shown with their text and the stage they arrive in.

- **CAN tab:**
  - **Hardware Configuration:**
    - `can.connect` "Connect" (checkable)
    - `can.driver_selection` "Driver Selection"
    - `can.channel_config` "Channel Configuration"
  - **Database:**
    - `can.db.associate` "Associate"
    - `can.db.dissociate` "Dissociate"
  - **Measurement Windows:**
    - `can.msgwnd.activate` "Message Window"
    - `can.msgwnd.configure` "Configure"
    - `can.msgwnd.clear` "Clear"
    - Time mode, a checkable group `time`: `can.msgwnd.time_system` "System Time", `can.msgwnd.time_absolute` "Absolute Time", `can.msgwnd.time_relative` "Relative Time"
    - `can.msgwnd.overwrite` "Overwrite" (checkable)
    - `can.msgwnd.interpret` "Interpret" (checkable)
    - `can.filters.configure` "Filters"
    - `can.msgwnd.enable_filters` "Enable Filters" (checkable)
    - `can.log.activate` "Logging" (checkable)
    - `can.log.configure` "Configure Logging"
    - `can.log.enable_filters` "Enable Log Filters" (checkable)
    - Stage 2: `can.signal_watch` "Signal Watch", `can.signal_graph` "Signal Graph", `can.network_stats` "Network Statistics"
  - **Simulation Windows:**
    - Stage 4: `can.tx_window` "Transmit Window", `can.replay` "Replay", `can.waveform` "Waveform Messages"
    - Stage 6: `can.test_automation` "Test Automation Executor"
  - **Diagnostics:** `can.diagnostics` "Diagnostics" (stage 6)
- **J1939 tab:** `j1939.activate`, `j1939.db.associate`, `j1939.msgwnd`, `j1939.signal_watch`, `j1939.logging`, `j1939.tx_window`, all stage 3.
- **View tab:**
  - **Hex\Dec:** `view.hex` "Hex" (checkable)
  - **View:** `view.trace` "Trace Window" (checkable), `view.status` "Status Bar" (checkable)
  - **Windows:** `view.cascade` "Cascade", `view.tile_v` "Tile Vertically", `view.tile_h` "Tile Horizontally", `view.arrange` "Arrange Icons"
- **Tools tab:** `tools.dbc_editor` "DBC Editor" (stage 5), `tools.test_editor` "Test Automation Editor" (stage 6).
- **Help tab:** `help.about` "About".

The File menu holds New, Open, Save, Save As, the recent list and Exit. It is wired in Task 15. For now it only has Exit.

- [ ] **Step 1: Write the failing tests:**

```python
@pytest.fixture
def app(qtbot):
    w = MainWindow(); qtbot.addWidget(w)
    c = AppController(w, {"simulation": SimulationDriver(500_000)}, Workspace())
    return w, c

def test_ribbon_tabs(app):
    assert app[0].ribbon.tab_names() == ["CAN", "J1939", "View", "Tools", "Help"]

def test_no_node_simulation_or_lin(app):
    texts = [a.text() for a in app[0].ribbon.actions.values()]
    assert not any("Node Simulation" in t or "LIN" in t for t in texts)

def test_later_stage_actions_disabled_with_tooltip(app):
    for aid in ["can.signal_watch", "can.tx_window", "j1939.activate", "tools.dbc_editor", "can.diagnostics"]:
        a = app[0].ribbon.actions[aid]
        assert not a.isEnabled() and a.toolTip() == "Coming in a later stage"

def test_view_toggles(app, qtbot):
    w, _ = app; w.show()
    w.ribbon.actions["view.trace"].trigger(); assert not w.trace.isVisible()
    w.ribbon.actions["view.status"].trigger(); assert not w.statusBar().isVisible()

def test_connect_simulation(app, qtbot):
    w, c = app; c.select_driver("simulation", c.drivers["simulation"].list_devices()[0])
    assert c.connect()
    qtbot.waitUntil(lambda: "Bus: Active" in w.bus_label.text(), timeout=2000)
    assert any("Connected to Simulation at 500 kbit/s, listen-only" in l for l in w.trace.lines())
    assert w.channels_label.text() == "Channels: 1" and w.ribbon.actions["can.connect"].isChecked()
    c.disconnect(); assert w.bus_label.text() == "Bus: Offline" and not c.is_connected

def test_unplug_goes_offline_and_closes_log(qtbot, tmp_path):
    fake = FakeCanable("v25")
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "X")])
    w = MainWindow(); qtbot.addWidget(w)
    ws = Workspace(driver="canable", logging_enabled=True); ws.log.path = str(tmp_path / "u.log")
    c = AppController(w, {"canable": drv}, ws)
    c.select_driver("canable", drv.list_devices()[0]); assert c.connect()
    fake.unplug()
    qtbot.waitUntil(lambda: not c.is_connected, timeout=2000)
    assert any("Disconnected: CANable disconnected" in l for l in w.trace.lines())
    assert (tmp_path / "u.log").read_text().rstrip().endswith("***[STOP LOGGING SESSION]***")
    assert not w.ribbon.actions["can.connect"].isChecked()
```

- [ ] **Step 2: Run** `.venv\Scripts\python -m pytest tests/test_ui_shell.py -v`. Expected: FAIL.

- [ ] **Step 3: Implement the widgets.**
  - **Ribbon:** a `QTabBar` above a `QStackedWidget`. Each panel is a framed box with the panel title along its bottom edge, holding `QToolButton`s (icon above text). Icons come from `QStyle` standard pixmaps; the exact styling is the builder's call, matched to the help screenshots in `busmaster/Documents/4 Help/images/`.
  - **MainWindow:**
    - central widget `QMdiArea`
    - `TraceDock` docked at the bottom
    - permanent status-bar widgets in this order: `db_label` ("DB: none"), `log_label` ("Log: off"), `channels_label` ("Channels: 1"), `bus_label` ("Bus: Offline")
- [ ] **Step 4: Implement the connect flow.**
  - **On connect:**
    - Open the driver with the workspace bitrate and listen-only setting, and record `start_wall = now()`.
    - Start a `BusReader` and the 50 ms `QTimer` that calls `drain()`.
    - If `workspace.logging_enabled`, start a `LogWriter` and pass `writer.submit` to `reader.set_log_sink`. Until Task 14 adds the `Database`, the header's `database_paths` is `workspace.databases`. Logging itself is finished in Task 14.
    - Trace: `f"Connected to {driver.description} at {format_bitrate(bitrate)}, {'listen-only' if listen_only else 'normal mode'}"`.
  - **On `DriverError`** (including `ListenOnlyUnavailable`): show `QMessageBox.warning`, add `f"Connect failed: {e}"` to the trace, uncheck Connect and return `False`.
  - **In `drain()`:**
    - Read everything in the queue.
    - `BusErrorEvent`: set `bus_label` to `f"Bus: {state} Tx {tx} Rx {rx}"`, using the state names `Active`, `Warning`, `Passive`, `Bus Off`. When the state changes, add `f"Bus state: {e.describe()}"` to the trace.
    - The first `CanFrame` after connect sets the bus label to `Bus: Active Tx 0 Rx 0` if no error event has arrived.
    - `TraceNote`: append it to the trace.
    - `ReaderStopped` with a reason: stop the log writer, stop the timer, set `Bus: Offline`, uncheck Connect, and add `f"Disconnected: {reason}"` to the trace.
  - Frames and errors are kept for the Message Window. They're dropped until Task 14 adds it.
  - **View tab wiring:**
    - `view.trace` and `view.status` show or hide the dock and the status bar. Their checked state starts from `workspace.show_trace` and `workspace.show_status`.
    - `view.cascade` calls `mdi.cascadeSubWindows()`.
    - `view.tile_v` lays the subwindows side by side in equal-width columns; `view.tile_h` stacks them in equal-height rows. `QMdiArea.tileSubWindows` doesn't do either, so set the geometry directly.
    - `view.arrange` lines minimized subwindows up along the bottom.

- [ ] **Step 5: Run the tests.** Expected: PASS.

- [ ] **Step 6: Commit** with `feat: main window shell, ribbon and connect flow`.

---

### Task 13: Driver selection, device dialog, channel configuration with Detect

**Files:**

- Create: `buslens/ui/connect_dialogs.py`
- Modify: `buslens/app.py` (wire `can.driver_selection` and `can.channel_config`)
- Test: `tests/test_ui_connect.py`

**Interfaces:**

- Consumes: `AppController` (Task 12), `find_bitrate`, `candidate_order` (Task 6), `ListenOnlyUnavailable` (Task 1).
- Produces:
  - `class DeviceDialog(QDialog)`:
    - `__init__(devices: list[DeviceInfo], parent=None)`
    - `selected() -> DeviceInfo | None`
  - `class ChannelConfigDialog(QDialog)`:
    - `__init__(driver: Driver, device: DeviceInfo, bitrate: int, listen_only: bool, connected: bool, finder_kwargs: dict | None = None, parent=None)`
    - `bitrate() -> int`
    - `bitrate_values() -> list[int]` (the combo's rates, in display order)
    - `detect_button: QPushButton`
    - `listen_only() -> bool`
    - `start_detect() -> None`
    - `cancel_detect() -> None`
    - `detect_log() -> list[str]`
    - signal `detect_finished(object)` (emits the rate or `None`)
  - `AppController.open_driver_selection(name: str) -> None` (shows DeviceDialog for CANable)
  - `AppController.open_channel_config() -> None`

- [ ] **Step 1: Write the failing tests:**

```python
def test_device_dialog_preselects_single(qtbot):
    d = DeviceDialog([DeviceInfo("canable", "COM21", "SER", "CANable 2.5 (Slcan 105)", (500_000,))]); qtbot.addWidget(d)
    assert d.selected().port == "COM21"

def test_bitrate_list_order_and_defaults(qtbot):
    drv = SimulationDriver(); dev = drv.list_devices()[0]
    d = ChannelConfigDialog(drv, dev, 500_000, True, connected=False); qtbot.addWidget(d)
    assert d.bitrate() == 500_000 and d.listen_only()
    assert d.bitrate_values()[:2] == [500_000, 250_000]

def test_detect_finds_simulated_rate(qtbot):
    drv = SimulationDriver(250_000); dev = drv.list_devices()[0]
    d = ChannelConfigDialog(drv, dev, 500_000, True, connected=False, finder_kwargs={"listen_seconds": 0.2}); qtbot.addWidget(d)
    with qtbot.waitSignal(d.detect_finished, timeout=10_000) as sig:
        d.start_detect()
    assert sig.args == [250_000] and d.bitrate() == 250_000
    assert "500 kbit/s: errors" in d.detect_log() and "250 kbit/s: found" in d.detect_log()

def test_detect_no_traffic_message(qtbot):
    drv = SimulationDriver(None); dev = drv.list_devices()[0]
    d = ChannelConfigDialog(drv, dev, 500_000, True, connected=False, finder_kwargs={"listen_seconds": 0.02}); qtbot.addWidget(d)
    with qtbot.waitSignal(d.detect_finished, timeout=10_000):
        d.start_detect()
    assert d.detect_log()[-1] == "No traffic seen. Is the ignition on and the adapter on the right pins?"

def test_detect_disabled_while_connected(qtbot):
    drv = SimulationDriver(); d = ChannelConfigDialog(drv, drv.list_devices()[0], 500_000, True, connected=True); qtbot.addWidget(d)
    assert not d.detect_button.isEnabled()

def test_detect_on_legacy_firmware_explains(qtbot):
    fake = FakeCanable("legacy")
    drv = CanableDriver(port_factory=fake.open, port_lister=lambda: [("COM21", "X")])
    d = ChannelConfigDialog(drv, drv.list_devices()[0], 500_000, True, connected=False); qtbot.addWidget(d)
    with qtbot.waitSignal(d.detect_finished, timeout=5000):
        d.start_detect()
    assert "can't confirm listen-only" in d.detect_log()[-1]
```

- [ ] **Step 2: Run the tests.** Expected: FAIL.

- [ ] **Step 3: Implement.**
  - **DeviceDialog:** a table with Port, Firmware and Serial columns.
  - **ChannelConfigDialog:**
    - Bitrate combo: `[500_000, 250_000]` first, then the rest of `device.bitrates` in descending order, using `format_bitrate` for the labels.
    - Listen-only checkbox.
    - Detect and Cancel buttons, and a progress list showing `f"{format_bitrate(r)}: {outcome}"`.
    - Detect runs `find_bitrate` on a `threading.Thread`, with results marshalled back to the dialog through a Qt signal. A `ListenOnlyUnavailable` shows its message as the last log line.
  - **AppController wiring:**
    - The `can.driver_selection` button opens a `QMenu` with "Simulation" and "CANable". Picking CANable opens DeviceDialog with `drivers["canable"].list_devices()`.
    - The choice is stored in `workspace.driver` and `workspace.device_serial`.
    - The result of `open_channel_config` is stored in `workspace.bitrate` and `workspace.listen_only`.
    - The trace logs the finder result: `f"Bitrate finder: found {format_bitrate(r)}"` or `"Bitrate finder: no traffic seen"`.

- [ ] **Step 4: Run the tests.** Expected: PASS.

- [ ] **Step 5: Commit** with `feat: driver selection, channel configuration and bitrate finder UI`.

---

### Task 14: Message Window, DBC panel, filters and logging UI

**Files:**

- Create: `buslens/ui/message_window.py`, `buslens/ui/filter_dialog.py`, `buslens/ui/log_dialog.py`
- Modify: `buslens/app.py`
- Test: `tests/test_ui_measurement.py`

**Interfaces:**

- Consumes: `MessageStore` (Task 10); `Database` (Task 7); `AppliedFilters`, `is_blocked` (Task 8); `LogWriter`, `LogConfig`, `LogHeaderInfo`, `format_time`, `format_id`, `format_data` (Task 9); `MessageWindowSettings` (Task 11).
- Produces:
  - `class MessageTableModel(QAbstractItemModel)`:
    - `__init__(store: MessageStore, db: Database, settings: MessageWindowSettings, hex_mode: Callable[[], bool], start_wall: Callable[[], datetime])`
    - `store: MessageStore`
    - `visible_columns() -> list[str]`
    - `apply(result: BatchResult) -> None`
    - `cell_text(row: int, column: str) -> str`
    - `signal_lines(row: int) -> list[str]`
  - `class MessageWindow(QMdiSubWindow)` with `model: MessageTableModel` and `view: QTreeView`
  - `class InterpretationWindow(QMdiSubWindow)`
  - `class MsgWndConfigDialog(QDialog)`
  - `class FilterConfigDialog(QDialog)`:
    - `__init__(library: list[NamedFilter], display: AppliedFilters, log: AppliedFilters, db: Database, parent=None)`
    - `result_filters() -> tuple[list[NamedFilter], AppliedFilters, AppliedFilters]`
  - `class LogConfigDialog(QDialog)`:
    - `__init__(config: LogConfig, parent=None)`
    - `result_config() -> LogConfig`
  - `AppController` gains:
    - `associate_databases(paths: list[str]) -> None`
    - `dissociate_databases(paths: list[str]) -> None`
    - `set_logging(enabled: bool) -> None`
    - `message_window: MessageWindow`
    - `database: Database`

- [ ] **Step 1: Write the failing tests:**

```python
@pytest.fixture
def ctl(qtbot, tmp_path):
    w = MainWindow(); qtbot.addWidget(w)
    c = AppController(w, {"simulation": SimulationDriver(500_000)}, Workspace())
    c.select_driver("simulation", c.drivers["simulation"].list_devices()[0])
    return w, c

def test_columns_and_cells(ctl, qtbot):
    w, c = ctl; c.associate_databases([SAMPLE]); c.connect()
    qtbot.waitUntil(lambda: len(c.message_window.model.store) >= 4, timeout=3000)
    m = c.message_window.model
    assert m.visible_columns() == ["Time", "Tx/Rx", "Channel", "Msg Type", "ID", "Message", "DLC", "Data Byte(s)"]
    row = next(i for i in range(len(m.store)) if m.cell_text(i, "ID") == "0x123")
    assert m.cell_text(row, "Message") == "EngineData" and m.cell_text(row, "Msg Type") == "s"
    j = next(i for i in range(len(m.store)) if m.cell_text(i, "ID") == "0xCF00403")
    assert m.cell_text(j, "Message") == "EEC1"
    assert any(m.cell_text(i, "Msg Type") == "sr" and m.cell_text(i, "Data Byte(s)") == "" for i in range(len(m.store)))

def test_hex_dec_toggle(ctl, qtbot):
    w, c = ctl; c.connect(); qtbot.waitUntil(lambda: len(c.message_window.model.store) > 0, timeout=3000)
    w.ribbon.actions["view.hex"].trigger()
    assert any(c.message_window.model.cell_text(i, "ID") == "0291" for i in range(len(c.message_window.model.store)))

def test_interpret_lines(ctl, qtbot):
    w, c = ctl; c.associate_databases([SAMPLE]); w.ribbon.actions["can.msgwnd.interpret"].trigger(); c.connect()
    qtbot.waitUntil(lambda: len(c.message_window.model.store) >= 4, timeout=3000)
    m = c.message_window.model
    row = next(i for i in range(len(m.store)) if m.cell_text(i, "ID") == "0x123")
    assert any(l.startswith("EngineSpeed = ") and " rpm  (raw " in l for l in m.signal_lines(row))
    assert any(l.startswith("Gear = ") for l in m.signal_lines(row))

def test_display_filter_applies(ctl, qtbot):
    w, c = ctl
    c.workspace.filters = [NamedFilter("only123", "pass", [FilterEntry(0x123, 0x123)])]
    c.workspace.display_filters = AppliedFilters(["only123"], False)
    w.ribbon.actions["can.msgwnd.enable_filters"].trigger(); c.connect()
    qtbot.wait(300)
    assert {c.message_window.model.cell_text(i, "ID") for i in range(len(c.message_window.model.store))} == {"0x123"}

def test_logging_writes_busmaster_file(ctl, qtbot, tmp_path):
    w, c = ctl; c.workspace.log.path = str(tmp_path / "s.log")
    c.set_logging(True); c.connect(); qtbot.wait(300); c.disconnect()
    text = (tmp_path / "s.log").read_text()
    assert text.startswith("***BUSMASTER Ver 3.2.2***") and " 0x123 s 8 " in text
    assert "***CHANNEL 1 - Simulation - 500000 bps***" in text
    assert w.log_label.text() == "Log: on"

def test_unwritable_log_path_turns_logging_off(ctl, qtbot, tmp_path):
    w, c = ctl; c.workspace.log.path = str(tmp_path / "nope" / "x.log")
    c.set_logging(True); assert c.connect()
    assert not w.ribbon.actions["can.log.activate"].isChecked() and w.log_label.text() == "Log: off"
    assert any(l.startswith("Can't open log file") for l in w.trace.lines()) and c.is_connected

def test_db_status_and_conflict_trace(ctl):
    w, c = ctl; c.associate_databases([SAMPLE, CONFLICT])
    assert w.db_label.text() == "DB: sample.dbc, conflict.dbc"
    assert any("using sample.dbc" in l for l in w.trace.lines())
    c.dissociate_databases([SAMPLE, CONFLICT]); assert w.db_label.text() == "DB: none"
```

- [ ] **Step 2: Run** `.venv\Scripts\python -m pytest tests/test_ui_measurement.py -v`. Expected: FAIL.

- [ ] **Step 3: Implement MessageTableModel and MessageWindow.**
  - **Cells:**
    - Time: `format_time(settings.time_mode, start_wall(), item.timestamp, row.prev_timestamp)`
    - ID: `format_id` (the error row shows `""`)
    - Data Byte(s): `format_data` for frames; `event.describe()` for error rows (Msg Type `ERR`)
    - Count: the count
    - Period: `f"{period * 1000:.1f} ms"`, or `""`
    - A row whose ID (in hex) or message name is a key in `settings.colors` uses that foreground color.
  - **Child rows**, only in interpret + overwrite mode: one per signal, with text `f"{s.name} = {s.display}  (raw {s.raw})"`, spanning the first column.
  - **`apply(result)`** maps a `BatchResult` to `beginRemoveRows`/`beginInsertRows`/`dataChanged` (coalesced min..max range). This keeps the UI responsive at 4,000 frames/s.
  - **Double-click** on a row opens an `InterpretationWindow` table (Signal, Raw, Physical, Unit) that refreshes on each drain.
  - **MsgWndConfigDialog** edits:
    - column visibility and order (a checkable `QListWidget` with up/down buttons)
    - the append buffer size (`QSpinBox` 100–100000)
    - the colors table (key and a color picker)
  - The message window opens on startup and on `can.msgwnd.activate`.
- [ ] **Step 4: Implement the ribbon wiring.**
  - Clear calls `store.clear()` and resets the model.
  - Overwrite and Time mode go to `store.set_overwrite` and `settings.time_mode`.
- [ ] **Step 5: Implement the FilterConfigDialog.**
  - A left list of named filters (add, remove, rename, Pass/Stop combo, enabled checkbox), plus two checkbox columns, "Message Window" and "Logging", that set the two `AppliedFilters.filter_names`.
  - A right table of entries (From, To, ID Type, Msg Type, Direction, Channel), with an "Add from database…" button that picks a DBC message by name (`id_from = id_to = frame_id`, `id_type` from the extended flag, `message_name` set).
  - The `can.msgwnd.enable_filters` and `can.log.enable_filters` toggles set `AppliedFilters.enabled`. The controller drops display-blocked frames before `store.add_batch`.
- [ ] **Step 6: Implement LogConfigDialog and logging.**
  - **LogConfigDialog:**
    - path with Browse (default `%USERPROFILE%\Documents\BusLens.log`)
    - Time mode combo
    - Hex/Dec radios
    - Append/Overwrite radios
    - Channel combo (All or 1)
    - Start and Stop trigger ID fields (hex text, empty means none)
  - **`set_logging(True)`:**
    - Store the choice in `workspace.logging_enabled`.
    - If connected, start a `LogWriter` immediately; otherwise it starts on connect.
    - Use a `LogHeaderInfo` with `channels=[(1, driver.description, bitrate)]` and `database_paths=database.paths`.
    - On `LogError`, put its message in the trace, set logging off and uncheck the action.
  - `on_error` from the writer is marshalled to the UI thread (queued signal) and turns logging off.
  - `log_label` shows `Log: on` or `Log: off`.
- [ ] **Step 7: Implement the Database panel.**
  - Associate opens `QFileDialog.getOpenFileNames` for `*.dbc` and calls `associate_databases`.
  - Dissociate shows a checkable list of the associated paths.
  - Each load error goes to `QMessageBox.warning` and the trace as `e`; conflict warnings go to the trace.
  - `db_label` shows `DB: ` followed by the basenames joined with `, `, or `DB: none`.
  - `workspace.databases` mirrors `database.paths`.

- [ ] **Step 8: Run the tests.** Expected: PASS.

- [ ] **Step 9: Commit** with `feat: message window, filters, logging and database UI`.

---

### Task 15: Workspace wiring, app entry, end-to-end and hardware checks

**Files:**

- Create: `buslens/__main__.py`
- Modify: `buslens/app.py`, `buslens/ui/main_window.py` (File menu, About)
- Test: `tests/test_ui_workspace.py`, `tests/test_hardware.py`

**Interfaces:**

- Consumes: everything above.
- Produces:
  - `AppController.new_workspace() -> None`
  - `open_workspace(path: str) -> None`
  - `save_workspace(path: str | None = None) -> None`
  - `modified: bool`
  - `main() -> int` in `__main__.py`

- [ ] **Step 1: Write the failing tests:**

```python
def test_save_and_reopen_restores_state(qtbot, tmp_path):
    w = MainWindow(); qtbot.addWidget(w)
    c = AppController(w, {"simulation": SimulationDriver()}, Workspace())
    c.associate_databases([SAMPLE]); w.ribbon.actions["view.hex"].trigger(); w.ribbon.actions["can.msgwnd.time_relative"].trigger()
    c.save_workspace(str(tmp_path / "w.json"))
    w2 = MainWindow(); qtbot.addWidget(w2)
    c2 = AppController(w2, {"simulation": SimulationDriver()}, Workspace()); c2.open_workspace(str(tmp_path / "w.json"))
    assert c2.database.paths == [SAMPLE] and not c2.workspace.hex_mode
    assert w2.ribbon.actions["can.msgwnd.time_relative"].isChecked()

def test_missing_dbc_on_load_warns_and_continues(qtbot, tmp_path):
    p = tmp_path / "w.json"; save_workspace(Workspace(databases=[str(tmp_path / "gone.dbc")]), str(p))
    w = MainWindow(); qtbot.addWidget(w)
    c = AppController(w, {"simulation": SimulationDriver()}, Workspace()); c.open_workspace(str(p))
    assert c.database.paths == [] and any("gone.dbc" in l for l in w.trace.lines())

def test_missing_device_on_connect_asks_for_device(qtbot, monkeypatch):
    # workspace.driver == "canable" with a serial that isn't plugged in:
    # connect() opens DeviceDialog; monkeypatch DeviceDialog.exec to return Rejected -> connect() returns False, trace says "No CANable selected"
    ...

def test_modified_flag(qtbot, tmp_path):
    w = MainWindow(); qtbot.addWidget(w)
    c = AppController(w, {"simulation": SimulationDriver()}, Workspace())
    assert not c.modified; w.ribbon.actions["view.hex"].trigger(); assert c.modified
    c.save_workspace(str(tmp_path / "w.json")); assert not c.modified and w.windowTitle() == "BusLens - w.json"
```

`tests/test_hardware.py` is marked `@pytest.mark.hardware`:

```python
def test_real_canable_listen_only():
    drv = CanableDriver(); devs = [d for d in drv.list_devices() if d.port == "COM21"]
    assert devs and devs[0].firmware.startswith("CANable 2.5")
    drv.open(devs[0], 500_000, listen_only=True)
    try:
        assert drv.description.startswith("CANable 2.5") and isinstance(drv.read(0.5), list)
    finally:
        drv.close()
```

- [ ] **Step 2: Run** `.venv\Scripts\python -m pytest tests/test_ui_workspace.py -v`. Expected: FAIL.

- [ ] **Step 3: Implement the workspace wiring.**
  - **File menu:**
    - New, Open… (`*.json`), Save, Save As…, the five most recent (from `AppSettings`) and Exit.
    - New, Open and Exit ask "Save changes to the workspace?" (Yes/No/Cancel) when `modified` is set.
    - Window title: `f"BusLens - {basename or 'Untitled'}"`, plus `*` when modified.
  - **`open_workspace`:**
    - Apply every field to the UI.
    - Re-associate DBCs; each failure becomes a trace warning and is skipped.
    - Add load warnings to the trace.
    - Restore geometry from `workspace.geometry` (base64 `saveGeometry`/`saveState`).
    - Update `AppSettings.last_workspace` and the recent list.
  - **Device matching:** match `workspace.device_serial` against `list_devices()` at connect. If there's no match, show DeviceDialog. If that's cancelled, return `False` and add `No CANable selected` to the trace.
  - **About** shows `BusLens (stage 1) - a BUSMASTER-style CAN monitor.`
- [ ] **Step 4: Implement `__main__.py`.**
  - Create the `QApplication` and the drivers `{"simulation": SimulationDriver(), "canable": CanableDriver()}`.
  - Load `AppSettings`. Open `last_workspace` if the file exists, otherwise start from `Workspace()`.
  - Build the `MainWindow` and `AppController`, show the window and run the event loop.
  - Closing the window disconnects and stops logging cleanly.

- [ ] **Step 5: Run the full suite.** `.venv\Scripts\python -m pytest -v`. Expected: all pass, with the hardware test deselected.

- [ ] **Step 6: Run the hardware check** with the CANable plugged in on COM21: `.venv\Scripts\python -m pytest -m hardware -v`. Expected: PASS.

- [ ] **Step 7: Manual smoke test.** Run `.venv\Scripts\python -m buslens`, then check each of these:
  1. Driver Selection → CANable shows COM21 as `CANable 2.5 (Slcan 105)`.
  2. Channel Configuration shows 500 kbit/s with listen-only checked. With the adapter not on a vehicle, Detect ends with `No traffic seen. Is the ignition on and the adapter on the right pins?`
  3. Connect puts `Connected to CANable 2.5 (Slcan 105) COM21 at 500 kbit/s, listen-only` in the trace.
  4. Disconnect works, and closing the app leaves no traceback.

  Report the results to the owner. The on-vehicle test is the owner's.

- [ ] **Step 8: Commit** with `feat: workspace wiring and app entry point`.
