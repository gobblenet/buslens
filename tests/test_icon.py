import struct

from buslens.__main__ import create_main_window
from buslens.icon import ICON_PATH, app_icon
from buslens.workspace import AppSettings

WINDOWS_SIZES = {16, 20, 24, 32, 40, 48, 64, 256}  # taskbar, title bar, Explorer and desktop at 100-250% scaling


def ico_sizes(data: bytes) -> set[int]:
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    assert (reserved, kind) == (0, 1), "not an .ico file"
    sizes = set()
    for i in range(count):
        width = data[6 + 16 * i]
        sizes.add(width or 256)  # 0 means 256
    return sizes


def test_icon_file_has_every_windows_size():
    assert WINDOWS_SIZES <= ico_sizes(ICON_PATH.read_bytes())


def test_app_icon_loads_every_size(qapp):  # QIcon needs a QApplication
    icon = app_icon()
    assert not icon.isNull()
    assert WINDOWS_SIZES <= {s.width() for s in icon.availableSizes()}


def test_main_window_shows_the_buslens_icon(qtbot):
    window, controller = create_main_window(AppSettings(), {})
    qtbot.addWidget(window)
    assert not window.windowIcon().isNull()
    assert WINDOWS_SIZES <= {s.width() for s in window.windowIcon().availableSizes()}
