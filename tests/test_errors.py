import sys

import pytest
from PySide6.QtGui import QAction

from buslens.errors import error_log_path, install_excepthook
from buslens.ui.main_window import MainWindow


def test_error_log_lives_with_the_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert error_log_path() == tmp_path / "BusLens" / "error.log"


@pytest.mark.qt_no_exception_capture  # the hook under test replaces pytest-qt's
def test_error_in_a_slot_reaches_the_trace_and_error_log(qtbot, tmp_path):
    # From the desktop shortcut there is no console: an error in a button handler must still show up.
    w = MainWindow()
    qtbot.addWidget(w)
    log = tmp_path / "BusLens" / "error.log"
    action = QAction("Boom", w)

    def explode():
        raise RuntimeError("boom")

    action.triggered.connect(explode)
    previous = sys.excepthook
    try:
        install_excepthook(w.trace.append, log)
        action.trigger()
    finally:
        sys.excepthook = previous
    assert "Error: RuntimeError: boom" in "\n".join(w.trace.lines())
    assert str(log) in "\n".join(w.trace.lines())
    text = log.read_text(encoding="utf-8")
    assert "Traceback" in text and "explode" in text and "RuntimeError: boom" in text


@pytest.mark.qt_no_exception_capture  # the hook under test replaces pytest-qt's
def test_error_log_problems_never_raise(tmp_path):
    lines = []
    blocked = tmp_path / "file-not-dir"
    blocked.write_text("x")
    previous = sys.excepthook
    try:
        hook = install_excepthook(lines.append, blocked / "error.log")  # parent is a file: can't write
        try:
            raise ValueError("bad")
        except ValueError:
            hook(*sys.exc_info())
    finally:
        sys.excepthook = previous
    assert lines and "ValueError: bad" in lines[0]
