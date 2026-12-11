# BusLens

A BUSMASTER-style CAN bus monitor for CANable adapters. It's for watching a car's or truck's bus,
and starts in listen-only mode so it never transmits.

## Set up on a Windows PC

1. Install Python 3.13 from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
2. Unzip BusLens.zip to a folder you'll keep, such as `Documents\BusLens`. Don't run it from
   inside the zip.
3. Double-click `setup.bat`. It needs internet access and downloads about 700 MB of libraries
   (mostly Qt). When it finishes, there's a BusLens shortcut on the desktop.
4. Plug in the CANable. Windows gives it a COM port by itself, with no driver to install.
   In BusLens, open the CAN tab, click Driver Selection, choose CANable and pick the adapter.

If you move the folder later, delete its `.venv` folder and run `setup.bat` again.
Python environments only work in the folder they were made in.

## Files

- `buslens/`: the app. Start it with `.venv\Scripts\python -m buslens` from this folder.
- `tests/`: automated tests. Run `.venv\Scripts\python -m pytest`, or add `-m hardware` to
  check a plugged-in CANable 2.5.
- `tools/make_icon.py`: draws the app icon.
- `docs/superpowers/`: the stage 1 design and build plan.
- Unexpected errors are written to `%APPDATA%\BusLens\error.log`.
