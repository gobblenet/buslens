import pytest
from PySide6.QtWidgets import QMessageBox


@pytest.fixture(autouse=True)
def isolated_app_settings(monkeypatch, tmp_path):
    """Keep tests away from the real %APPDATA%\\BusLens, and never block on a save prompt.

    Autouse fixtures are set up before qtbot, so these patches are still in place when
    qtbot closes the test windows (which runs the unsaved-changes check).
    """
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    asked: list[str] = []

    def answer_no(*args, **kwargs):
        asked.append(args[2] if len(args) > 2 else "")
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", staticmethod(answer_no))
    return asked
