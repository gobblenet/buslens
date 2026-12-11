# BusLens — Stage 1 Design: Main Window and Watching the Bus

*BusLens is a working name; rename freely.*

## Intent

A Python desktop application that looks and works like BUSMASTER's CAN side,
built around a CANable USB adapter. The owner uses it to **watch the CAN bus
of cars and semi trucks** without disturbing them. BUSMASTER itself (C++/MFC,
VS 2013 toolchain) was the starting point, but building a CANable driver for
it meant porting ~320k lines of C++ to a modern compiler; a Python rewrite of
the parts the owner uses is the cheaper and more maintainable path.

The reference implementation is the BUSMASTER source checked out at
`c:\Users\gobbl\Programs\busmaster\busmaster` (v3.2.2). When this document
says "as BUSMASTER does", that source is the authority. BUSMASTER is not
built on this machine, so for **what it looks like** use the help
screenshots in `Documents\4 Help\images\` (e.g. `CAN_Channel_Configuration.bmp`,
`CAN_Channel_Selection.bmp`, `configure_filter.bmp`, `display_filter.bmp`,
`ConfigureMsgDisplay*.bmp`) and the help topics alongside them.

## Roadmap (whole project)

Each stage is usable before the next starts. This document designs **stage 1
only**; later stages get their own design pass.

1. **Main window and watching the bus** (this document)
2. Signal Watch, Signal Graph, Network Statistics
3. J1939 tab (PGN names, source addresses, multi-frame reassembly)
4. Transmit Window, Replay, Waveform Messages
5. DBC editor (Tools tab)
6. Test Automation, Diagnostics (UDS)

**Out of scope for the whole project:** Node Simulation (owner does not need
it), LIN, BUSMASTER's .cfx config files, BUSMASTER's DBF database format,
Format Converter.

## Goals (stage 1)

- BUSMASTER's main-window layout: ribbon, windows inside the main window,
  trace window, status bar.
- Connect to a CANable (stock slcan firmware or ElmüSoft CANable 2.5 slcan
  firmware) and display traffic live.
- **Listen-only by default**, with a bitrate finder.
- Associate DBC files and show decoded message names and signals.
- Display filters and log filters.
- Logging in BUSMASTER's `.log` text format.
- Save and load the workspace.

## Non-goals (stage 1)

- Transmitting frames from the UI (stage 4). Normal mode exists so the
  adapter can ACK, but nothing in stage 1 sends frames.
- CAN FD. The owner's CANable 2.0 supports it, but stage 1 is classic CAN
  only (BUSMASTER 3.2.2 has no FD either). Revisit after stage 6.
- Hardware other than CANable and the built-in Simulation driver.
- More than one CANable at a time. The data model carries a channel number
  so multi-channel can come later.

## Anti-goals (would make it a failure even if it works)

- **Transmitting anything onto a vehicle bus when the user chose
  listen-only.** This includes ACK bits and error frames. If the app cannot
  confirm the adapter is in silent mode, it must refuse to go online.
- Silently dropping frames from a log file because the screen fell behind.
- A layout that doesn't feel like BUSMASTER to someone who uses BUSMASTER.

## Constraints

- **Windows 10**, Python **3.13** (installed at
  `C:\Users\gobbl\AppData\Local\Programs\Python\Python313`). Python 3.15 is
  also installed but is too new to depend on.
- Libraries: **PySide6** (Qt 6) for the UI, **cantools** for DBC parsing and
  decoding, **pyserial** for the CANable, **python-can** for the Simulation
  driver's virtual bus (and as the path to other hardware later), **pytest**
  for tests.
- The owner's adapter: **CANable 2.0 (STM32G431)** on **COM21**, USB VID
  `16D0` PID `117E`, running **ElmüSoft CANable 2.5 firmware, Slcan module
  version 105**. Its `V` reply is tab-separated:
  `+Board: Multiboard\tMCU: STM32G431\tDevID: 1128\tFirmware: 2494465\tSlcan: 105\tClock: 160\tChannels: 1\t...`
- CANable 2.5 protocol reference: "User & Developer Manual.htm", Slcan
  section, at <https://github.com/Elmue/CANable-2.5-firmware-Slcan-and-Candlelight>

## Approaches considered

**A. One program with a background reader thread (chosen).** A reader thread
owns the serial port, timestamps frames, and hands each frame to (a) a log
writer that never waits on the UI and (b) a display queue the UI drains about
20 times a second in batches. Simple to build and debug; handles a fully
loaded 500 kbit/s bus.

**B. Two processes (bus reader + UI) talking over a pipe.** Most robust under
extreme load, roughly double the moving parts (lifecycle, IPC, debugging).
Rejected: A's logging path already protects logs from a slow UI.

**C. Browser-based UI.** Rejected: the owner wants BUSMASTER's desktop layout.

**Earlier rejected path:** a C++ CANable driver DLL inside BUSMASTER. It
required either porting BUSMASTER to the VS 2026 toolchain or installing
VS 2013. Superseded by the Python rewrite.

## Design

### Main window layout

Matches BUSMASTER's ribbon (`Sources/BUSMASTER/Application/Res/ribbon1.mfcribbon-ms`),
minus LIN and Node Simulation. Buttons for later stages are **shown but
disabled** with a "coming in a later stage" tooltip, so the layout is
complete from day one *(builder's call on exact styling)*.

```text
┌──────────────────────────────────────────────────────────────────────────┐
│ [File]  CAN │ J1939 │ View │ Tools │ Help                                │
├──────────────────────────────────────────────────────────────────────────┤
│ Hardware Config   │ Database        │ Measurement Windows   │ Simulation │
│ [Connect]         │ [Associate]     │ [Message Window ▾]    │ (disabled  │
│ [Driver Selection]│ [Dissociate]    │ [Filters] [Logging ▾] │  until     │
│ [Channel Config]  │                 │ [Signal Watch]…       │  stage 4)  │
├──────────────────────────────────────────────────────────────────────────┤
│ ┌ Message Window - CAN ───────────────────────────────────────────────┐  │
│ │ Time │ Tx/Rx │ Channel │ Msg Type │ ID │ Message │ DLC │ Data Byte(s)│  │
│ │ ...                                                                 │  │
│ └─────────────────────────────────────────────────────────────────────┘  │
├──────────────────────────────────────────────────────────────────────────┤
│ Trace Window: Connected to CANable 2.0 (COM21) at 500 kbit/s, listen-only│
├──────────────────────────────────────────────────────────────────────────┤
│ Ready │ DB: truck.dbc │ [log icon] │ Channels: 1 │ Bus: Active  Tx 0 Rx 0 │
└──────────────────────────────────────────────────────────────────────────┘
```

- **File menu** (BUSMASTER's application button): New, Load, Save, Save As
  workspace; recent workspaces; Exit.
- **CAN tab panels (stage 1 active parts):**
  - *Hardware Configuration:* Connect (toggle), Driver Selection, Channel
    Configuration.
  - *Database:* Associate, Dissociate.
  - *Measurement Windows:* Message Window (Activate, Configure, Clear, Time
    Mode: System/Absolute/Relative, Overwrite, Interpret), Filters (Configure,
    Enable Filters), Logging (Activate, Configure, Enable Filters).
    Signal Watch, Signal Graph, Network Statistics are disabled (stage 2).
  - *Simulation Windows:* all disabled (stage 4/6). No Node Simulation button.
  - *Diagnostics:* disabled (stage 6).
- **J1939 tab:** present, all disabled (stage 3).
- **View tab:** Hex/Dec toggle; show/hide Trace Window and Status Bar;
  Windows: Cascade, Tile Vertically, Tile Horizontally, Arrange Icons.
- **Tools tab:** DBC Editor and Test Automation Editor, disabled.
- **Help tab:** About.
- Windows (Message Window etc.) are **MDI child windows** (`QMdiArea`).
- **Trace Window:** a docked log of app events (connect/disconnect, driver
  errors, bus-state changes, bitrate finder results).
- **Status bar:** status text, active database name(s), CAN logging icon
  (on/off), channel count, plus bus state and error counters (an addition
  BUSMASTER shows elsewhere; useful because there's no Network Statistics
  until stage 2).

### Drivers

**Driver Selection** lists: *Simulation* (first, as in BUSMASTER) and
*CANable*.

- **Simulation:** a python-can virtual bus with a built-in generator that
  emits realistic test traffic (a few periodic 11- and 29-bit IDs). Used for
  demos and tests without hardware *(generator details are the builder's
  call)*.
- **CANable:** a BusLens-owned slcan backend over pyserial (not python-can's
  `slcan` interface). Reason: python-can's slcan class doesn't know the
  CANable 2.5 command set, and the two firmwares put listen-only on different
  commands; getting that wrong would transmit onto a vehicle bus.

After choosing CANable, a device dialog lists every CANable found by USB
VID/PID (`16D0:117E`), showing COM port, firmware type and serial number. The
user picks one; with exactly one present it is preselected.

### CANable backend

All commands end in `\r`. Sequence on connect:

1. Open the COM port (baud rate irrelevant; USB full speed).
2. Send `\rC\r` (close/reset; no reply on 2.5 firmware), drain input.
3. Send `V\r`. If the reply split on tabs has **7 or more parts**, it's CANable
   2.5 firmware; record the Slcan version. Otherwise treat it as **stock/legacy
   slcan**.
4. Set bitrate: `S0`–`S8` presets, plus on 2.5 firmware `S9` (83.333k),
   `SA` (75k), `SB` (62.5k), `SC` (33.333k), `SD` (5k).
5. On 2.5 firmware: enable advanced feedback `MF` and error reports `ME`
   (from then on, wait for `#` after each command; `#n` is an error).
6. Open:
   - Listen-only on 2.5 firmware: `OS`.
   - Normal on 2.5 firmware: `ON`.
   - On legacy firmware, normal mode: `O`.
   - On legacy firmware, listen-only: **refuse to go online** with a clear
     message, unless the builder can confirm the legacy firmware's silent-mode
     command and verify it took effect. *(Owner's adapter is 2.5, so this only
     affects other CANables.)*
7. Disconnect: `C\r`, close port.

**Receiving:** parse `t`/`T`/`r`/`R` lines (3- or 8-hex-digit ID, DLC 0–8,
hex data). Ignore `d`/`D`/`b`/`B` (FD) with one trace-window note per
session. Parse 2.5 error reports `E` + 8 hex digits: bus state (active/
warning/passive/bus-off), last protocol error, firmware flags, Tx and Rx
error counters. Update the status bar and write state *changes* to the trace
window. `L` busload lines and anything unknown are ignored.

**Timestamps:** the firmware has none; the reader thread stamps each frame on
arrival using a monotonic high-resolution clock anchored to wall-clock time
at connect. Expect ~1 ms jitter from USB batching.

**Device unplugged mid-session:** go offline, note it in the trace window,
keep what's on screen and close the log cleanly.

### Channel Configuration

A dialog with: bitrate dropdown (all presets the firmware supports; 500k and
250k at the top; **500k is the default** for new workspaces), **Listen-only**
checkbox (checked by default, and the default for new workspaces), and a
**Detect** button.

**Bitrate finder (Detect):**

- Works only in listen-only, so it's safe on a live vehicle; available on
  both firmware types *(on legacy firmware only if listen-only is confirmed,
  per the rule above)*.
- Tries rates in this order: 500k, 250k, 125k, 1M, 100k, 83.333k, 50k,
  33.333k, 20k, 10k (then the remaining 2.5 presets).
- For each rate: open silent, listen for up to ~1 s, close.
- A rate **wins** when at least 5 valid frames arrive and, on 2.5 firmware,
  no protocol-error report arrives during the window.
- Shows progress per rate, puts the winner in the dropdown, and logs the
  result to the trace window.
- If no rate sees traffic: say so plainly ("No traffic seen. Is the ignition
  on and the adapter on the right pins?").
- Cancelable.
- Not available while connected.

### DBC (Database panel)

- **Associate** opens one or more `.dbc` files (cantools, non-strict parse so
  real-world DBCs with quirks still load). **Dissociate** removes them.
- Multiple DBCs may be associated. If two define the same frame ID, the
  first-associated wins and the trace window notes the conflict.
- Message name lookup by frame ID; signal decoding with value tables
  (choices) and units.
- **J1939 DBCs (trucks):** a J1939 message's real CAN ID varies with the
  sender's source address and priority, so exact-ID lookup misses most truck
  traffic. For 29-bit frames with no exact match, fall back to matching by
  **PGN** against DBC messages marked J1939 (`VFrameFormat` J1939PG or
  `ProtocolType` J1939). This is single-frame decoding only; multi-frame
  reassembly and the J1939 tab are stage 3. *(Design call, made because the
  owner watches semi trucks and stage 3 is two stages away.)*
- Associated DBC paths are saved in the workspace and written in log
  headers.

### Message Window

Columns, in BUSMASTER's order: **Time, Tx/Rx, Channel, Msg Type, ID,
Message, DLC, Data Byte(s)** (`Sources/BUSMASTER/Application/MsgFrmtWnd.cpp`).

- **Msg Type** uses BUSMASTER's codes: `s` standard, `x` extended, `sr`/`xr`
  for RTR.
- **Overwrite mode** (default): one row per (channel, ID, direction). Columns
  are updated in place, plus a hidden-by-default *Count* and *Period*
  *(builder's call whether to show them by default)*.
- **Append mode:** chronological rows with a bounded buffer (default 5,000
  rows, configurable); the oldest rows drop off the screen. The log file is
  unaffected.
- **Time modes:**
  - *System* (wall clock, `HH:MM:SS:mmmm` as BUSMASTER prints).
  - *Absolute* (since connect).
  - *Relative* (time since the previous frame; in overwrite mode, since the
    previous frame of the same ID).
- **Hex/Dec** toggle affects ID and data display.
- **Interpret:** in overwrite mode, a message row with DBC info expands to
  show its signals (name, raw, physical value, unit, or value-table text).
  Double-clicking a row opens a small interpretation window for that message.
- **Clear** empties the window.
- **Bus error events** (2.5 firmware `E` reports): show them in the Message
  Window the way BUSMASTER shows error frames, if it does *(builder: check
  `MsgFrmtWnd.cpp` / error-flag handling and match)*; they always go to the
  trace window and status bar.
- **Configure:** show/hide and reorder columns, set the append buffer size,
  and per-message display color by ID or DBC message name.
- The UI drains the display queue on a ~50 ms timer and updates in batches;
  it must stay responsive with ~4,000 frames/s arriving.

### Filters

Same model as BUSMASTER's filter dialog (`Sources/BUSMASTER/Filter/`).

- A **named filter** is a list of entries. Each entry has:
  - *Type* Pass or Stop
  - an ID range (*From*/*To*), or a DBC message picked by name
  - *ID Type* (std/ext/all)
  - *Msg Type* (data/RTR/all)
  - *Direction* (Rx/Tx/all)
  - *Channel* (1/all)
- Filters are defined once (Filters > Configure) and **applied separately**
  to the Message Window and to Logging, each with its own **Enable Filters**
  toggle, as BUSMASTER does.
- Pass/Stop precedence and evaluation order follow BUSMASTER's filter
  implementation *(builder: read `Sources/BUSMASTER/Filter/` and match it)*.

### Logging

Writes BUSMASTER's `.log` format so logs open in BUSMASTER and BusLens. The
header and line format come from
`Sources/BUSMASTER/FrameProcessor/BaseLogObject.cpp`; this sample is from
`Tests/AutoIt/Module_AutomationV2/TestData/LogFileFormatConv.log`:

```text
***BUSMASTER Ver 3.2.2***
***PROTOCOL CAN***
***NOTE: PLEASE DO NOT EDIT THIS DOCUMENT***
***[START LOGGING SESSION]***
***START DATE AND TIME 20:11:2013 14:19:9:538***
***HEX***
***SYSTEM MODE***
***START CHANNEL BAUD RATE***
***CHANNEL 1 - CANable 2.0 (COM21) - 500000 bps***
***END CHANNEL BAUD RATE***
***START DATABASE FILES (DBF/DBC)***
***C:\path\to\truck.dbc***
***END DATABASE FILES (DBF/DBC)***
***<Time><Tx/Rx><Channel><CAN ID><Type><DLC><DataBytes>***
14:19:11:4184 Rx 1 0x099 s 8 00 00 00 00 00 00 00 00
...
***END DATE AND TIME 20:11:2013 14:19:24:711***
***[STOP LOGGING SESSION]***
```

- The version string written is BUSMASTER's (`3.2.2`), so BUSMASTER accepts
  the file.
- Configure dialog has these options:
  - file path
  - time mode (System/Absolute/Relative)
  - Hex/Dec
  - append to or overwrite an existing file
  - channel
  - start/stop **triggers** (start or stop logging when a given ID is seen),
    as BUSMASTER's logging dialog offers
- Logging gets frames from the **reader thread via its own queue and writer
  thread**, never through the UI. Frames are flushed at least once a second,
  and the file is closed cleanly on disconnect, stop or app exit.
- Status bar log icon reflects on/off.

### Workspace

A JSON file holding:

- driver, device serial and bitrate
- listen-only flag
- associated DBCs
- filters and which windows have filters enabled
- Message Window settings
- logging settings
- window positions and the View options

The last workspace reopens on start. It does not read BUSMASTER `.cfx` files.

### Code layout *(builder's call; suggested)*

```text
buslens/
  bus/       frame model, driver interface, canable.py, simulation.py,
             reader thread, bitrate finder
  db/        DBC association and decoding (cantools)
  filters/   filter model and evaluation
  logging_/  BUSMASTER .log writer (and a reader, for tests)
  ui/        ribbon, main window, MDI windows, dialogs, trace, status bar
  workspace/ JSON load/save
tests/
```

### Testing

- Unit tests (pytest), no hardware needed, for:
  - slcan line parsing (including 2.5 `E` reports and FD lines)
  - the command sequence, run against a **fake serial port** that mimics
    both firmware types, including listen-only refusal on legacy firmware
  - bitrate finder decision logic
  - filter evaluation
  - log writer output (byte-for-byte against the format above)
  - DBC decoding
  - workspace round-trip
- UI smoke tests with the Simulation driver.
- Final manual check on the owner's CANable (COM21), listen-only. The owner
  runs the vehicle test.

## Left to the builder

The items marked *(builder's call)* above, plus:

- package management (venv + `requirements.txt` or `pyproject.toml`)
- icons
- exact dialog layouts within BUSMASTER's look
- how the ribbon is drawn
- launch method (`python -m buslens`; a packaged `.exe` can come later)
