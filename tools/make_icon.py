"""Draw the BusLens icon and write buslens/resources/buslens.ico (all Windows sizes) and buslens.png.

Run from the project root:  .venv\\Scripts\\python tools\\make_icon.py [preview.png]

The picture: CAN-H (amber) and CAN-L (cyan) split apart for each dominant bit, seen through a lens.
Sizes up to 32 px get a simpler drawing (just the lens and one bold bit) so they stay readable.
"""

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPen, QRadialGradient)

SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
RESOURCES = Path(__file__).resolve().parent.parent / "buslens" / "resources"

TILE_TOP = QColor("#24395A")
TILE_BOTTOM = QColor("#0F1A2C")
CAN_H = QColor("#FFB21E")
CAN_L = QColor("#38C8FF")
METAL = QColor("#E8EEF6")
METAL_SHADE = QColor("#9FB0C6")

BITS = [1, 0, 1, 1, 0, 0, 1, 0, 1, 1]  # 1 = recessive (wires together), 0 = dominant (wires apart)


def _bus_path(x0: float, x1: float, mid: float, offset: float, bits: list[int]) -> QPainterPath:
    """One wire: just off mid when recessive, pushed out by offset when dominant, with sloped edges."""
    step = (x1 - x0) / len(bits)
    slope = step * 0.18
    rest = mid + (3.5 if offset > 0 else -3.5)
    path = QPainterPath()
    y_prev = None
    for i, bit in enumerate(bits):
        y = rest if bit else mid + offset
        x = x0 + i * step
        if y_prev is None:
            path.moveTo(x, y)
        elif y != y_prev:
            path.lineTo(x + slope, y)
        path.lineTo(x + step, y)
        y_prev = y
    return path


def _draw_bus(p: QPainter, x0: float, x1: float, mid: float, swing: float, width: float, bits: list[int]) -> None:
    for color, offset in ((CAN_L, swing), (CAN_H, -swing)):
        pen = QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawPath(_bus_path(x0, x1, mid, offset, bits))


def draw(size: int) -> QImage:
    simple = size <= 32
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 256, size / 256)

    # Tile
    tile = QPainterPath()
    margin = 4 if simple else 8
    tile.addRoundedRect(QRectF(margin, margin, 256 - 2 * margin, 256 - 2 * margin), 48, 48)
    grad = QLinearGradient(0, 0, 0, 256)
    grad.setColorAt(0, TILE_TOP)
    grad.setColorAt(1, TILE_BOTTOM)
    p.fillPath(tile, QBrush(grad))

    center = QPointF(108, 108) if simple else QPointF(112, 112)
    radius = 80 if simple else 72
    ring = 26 if simple else 16

    # The bus across the tile, dimmed outside the lens
    if not simple:
        p.save()
        p.setClipPath(tile)
        p.setOpacity(0.55)
        _draw_bus(p, 8, 248, center.y(), 22, 7, BITS)
        p.restore()

    # Inside the lens: the same bus, magnified
    lens = QPainterPath()
    lens.addEllipse(center, radius, radius)
    p.save()
    p.setClipPath(lens)
    glass = QRadialGradient(center.x() - radius * 0.35, center.y() - radius * 0.35, radius * 1.4)
    glass.setColorAt(0, QColor(255, 255, 255, 70))
    glass.setColorAt(1, QColor(255, 255, 255, 18))
    p.fillPath(lens, QBrush(glass))
    if simple:
        _draw_bus(p, center.x() - radius, center.x() + radius, center.y(), 32, 20, [1, 0, 0, 1])
    else:
        p.translate(center)
        p.scale(1.6, 1.6)
        p.translate(-center)
        _draw_bus(p, 8, 248, center.y(), 22, 7, BITS)
    p.restore()

    # Handle, then the ring on top of its end
    direction = QPointF(0.7071, 0.7071)
    start = center + direction * (radius + ring * 0.3)
    end = QPointF(224, 224) if not simple else QPointF(232, 232)
    handle_width = 40 if simple else 28
    p.setPen(QPen(METAL_SHADE, handle_width + (0 if simple else 6), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(start, end)
    p.setPen(QPen(METAL, handle_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(start, end)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(METAL, ring))
    p.drawEllipse(center, radius, radius)
    if not simple:  # a thin shade on the inside edge of the ring for depth
        p.setPen(QPen(METAL_SHADE, 3))
        p.drawEllipse(center, radius - ring / 2, radius - ring / 2)
    p.end()
    return img


def _png_bytes(img: QImage) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def _dib_bytes(img: QImage) -> bytes:
    """A 32-bit BGRA bitmap entry (what Windows expects below 256 px), bottom-up, with an empty AND mask."""
    img = img.convertToFormat(QImage.Format.Format_ARGB32)  # little-endian memory order: B, G, R, A
    w, h = img.width(), img.height()
    bits = bytes(img.constBits())
    stride = img.bytesPerLine()
    rows = [bits[y * stride:y * stride + w * 4] for y in range(h)]
    pixels = b"".join(reversed(rows))
    mask = b"\x00" * (((w + 31) // 32) * 4 * h)
    header = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, len(pixels) + len(mask), 0, 0, 0, 0)
    return header + pixels + mask


def write_ico(images: list[QImage], path: Path) -> None:
    entries = [(img.width(), _png_bytes(img) if img.width() >= 256 else _dib_bytes(img)) for img in images]
    out = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    for size, data in entries:
        dim = 0 if size >= 256 else size
        out += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    out += b"".join(data for _, data in entries)
    path.write_bytes(out)


def preview(path: Path) -> None:
    """All sizes on a light and a dark strip, plus 4x zooms of the small ones, for eyeballing."""
    width = sum(SIZES) + 12 * len(SIZES) + 12
    sheet = QImage(width, 2 * (256 + 24) + 4 * 32 + 24, QImage.Format.Format_ARGB32)
    sheet.fill(QColor("#F3F3F3"))
    p = QPainter(sheet)
    p.fillRect(0, 256 + 24, width, 256 + 24, QColor("#202020"))
    for row in range(2):
        x = 12
        for size in SIZES:
            p.drawImage(x, row * (256 + 24) + 12 + (256 - size), draw(size))
            x += size + 12
    x = 12
    for size in (16, 20, 24, 32):
        p.drawImage(QRectF(x, 2 * (256 + 24) + 12, size * 4, size * 4), draw(size))
        x += size * 4 + 12
    p.end()
    sheet.save(str(path))


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)  # noqa: F841 - fonts/painting need it
    RESOURCES.mkdir(parents=True, exist_ok=True)
    write_ico([draw(s) for s in SIZES], RESOURCES / "buslens.ico")
    draw(256).save(str(RESOURCES / "buslens.png"))
    if len(sys.argv) > 1:
        preview(Path(sys.argv[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
