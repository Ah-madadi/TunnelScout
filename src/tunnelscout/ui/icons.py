"""Pure QPainter HiDPI geometric vector icon engine (Lucide-inspired, zero QtSvg dependency)."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _draw_path(painter: QPainter, name: str, s: float, col: QColor) -> None:
    u = s / 24.0
    pen = QPen(col, max(1.4, 1.8 * u), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    def pt(x: float, y: float) -> QPointF:
        return QPointF(x * u, y * u)

    def rect(x: float, y: float, w: float, h: float) -> QRectF:
        return QRectF(x * u, y * u, w * u, h * u)

    if name == "compass":
        painter.drawEllipse(rect(3, 3, 18, 18))
        p = QPainterPath()
        p.moveTo(pt(16.2, 7.8))
        p.lineTo(pt(14.1, 14.1))
        p.lineTo(pt(7.8, 16.2))
        p.lineTo(pt(9.9, 9.9))
        p.closeSubpath()
        painter.drawPath(p)

    elif name == "globe":
        painter.drawEllipse(rect(3, 3, 18, 18))
        painter.drawLine(pt(3, 12), pt(21, 12))
        painter.drawEllipse(rect(8, 3, 8, 18))

    elif name in ("star", "star_filled"):
        import math
        cx, cy, r_out, r_in = 12.0 * u, 12.85 * u, 9.2 * u, 4.2 * u
        p = QPainterPath()
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            rad = r_out if i % 2 == 0 else r_in
            px, py = cx + rad * math.cos(ang), cy + rad * math.sin(ang)
            if i == 0:
                p.moveTo(px, py)
            else:
                p.lineTo(px, py)
        p.closeSubpath()
        if name == "star_filled":
            painter.setBrush(col)
        painter.drawPath(p)

    elif name == "activity":
        p = QPainterPath()
        p.moveTo(pt(2.5, 12))
        p.lineTo(pt(6.5, 12))
        p.lineTo(pt(9.5, 4.5))
        p.lineTo(pt(14.5, 19.5))
        p.lineTo(pt(17.5, 12))
        p.lineTo(pt(21.5, 12))
        painter.drawPath(p)

    elif name == "terminal":
        painter.drawRoundedRect(rect(3, 4, 18, 16), 2.5 * u, 2.5 * u)
        p = QPainterPath()
        p.moveTo(pt(7, 9))
        p.lineTo(pt(10.5, 12.5))
        p.lineTo(pt(7, 16))
        painter.drawPath(p)
        painter.drawLine(pt(12.5, 16), pt(17, 16))

    elif name == "settings":
        painter.drawEllipse(rect(9, 9, 6, 6))
        import math
        for i in range(8):
            ang = math.radians(i * 45)
            x1 = 12 + 6.5 * math.cos(ang)
            y1 = 12 + 6.5 * math.sin(ang)
            x2 = 12 + 9.2 * math.cos(ang)
            y2 = 12 + 9.2 * math.sin(ang)
            painter.drawLine(pt(x1, y1), pt(x2, y2))

    elif name == "zap":
        p = QPainterPath()
        p.moveTo(pt(13, 2.5))
        p.lineTo(pt(4.5, 13.5))
        p.lineTo(pt(11.5, 13.5))
        p.lineTo(pt(10.5, 21.5))
        p.lineTo(pt(19.5, 10.5))
        p.lineTo(pt(12.5, 10.5))
        p.closeSubpath()
        painter.drawPath(p)

    elif name == "play":
        p = QPainterPath()
        p.moveTo(pt(6.5, 4.5))
        p.lineTo(pt(19.5, 12))
        p.lineTo(pt(6.5, 19.5))
        p.closeSubpath()
        painter.drawPath(p)

    elif name == "square":
        painter.drawRoundedRect(rect(5.5, 5.5, 13, 13), 2.0 * u, 2.0 * u)

    elif name == "power":
        painter.drawArc(rect(4.5, 5.2, 15, 15), 130 * 16, 280 * 16)
        painter.drawLine(pt(12, 3.8), pt(12, 12.0))

    elif name == "target":
        painter.drawEllipse(rect(3, 3, 18, 18))
        painter.drawEllipse(rect(7.5, 7.5, 9, 9))
        painter.setBrush(col)
        painter.drawEllipse(rect(11, 11, 2, 2))

    elif name == "shield":
        p = QPainterPath()
        p.moveTo(pt(12, 2.5))
        p.lineTo(pt(19.5, 5.5))
        p.lineTo(pt(19.5, 11.5))
        p.quadTo(pt(19.5, 17.8), pt(12, 21.5))
        p.quadTo(pt(4.5, 17.8), pt(4.5, 11.5))
        p.lineTo(pt(4.5, 5.5))
        p.closeSubpath()
        painter.drawPath(p)

    elif name == "refresh":
        painter.drawArc(rect(4, 4, 16, 16), 35 * 16, 290 * 16)
        p = QPainterPath()
        p.moveTo(pt(15.5, 3.5))
        p.lineTo(pt(19.5, 7))
        p.lineTo(pt(15.2, 9.2))
        painter.drawPath(p)

    elif name == "download":
        p = QPainterPath()
        p.moveTo(pt(12, 4))
        p.lineTo(pt(12, 15))
        p.moveTo(pt(7.5, 11))
        p.lineTo(pt(12, 15.5))
        p.lineTo(pt(16.5, 11))
        p.moveTo(pt(4, 17.5))
        p.lineTo(pt(4, 19.5))
        p.lineTo(pt(20, 19.5))
        p.lineTo(pt(20, 17.5))
        painter.drawPath(p)

    elif name == "upload":
        p = QPainterPath()
        p.moveTo(pt(12, 15.5))
        p.lineTo(pt(12, 4.5))
        p.moveTo(pt(7.5, 8.5))
        p.lineTo(pt(12, 4))
        p.lineTo(pt(16.5, 8.5))
        p.moveTo(pt(4, 17.5))
        p.lineTo(pt(4, 19.5))
        p.lineTo(pt(20, 19.5))
        p.lineTo(pt(20, 17.5))
        painter.drawPath(p)

    elif name == "share":
        painter.drawEllipse(rect(15, 3, 5, 5))
        painter.drawEllipse(rect(4, 9.5, 5, 5))
        painter.drawEllipse(rect(15, 16, 5, 5))
        painter.drawLine(pt(8.7, 10.8), pt(15.3, 6.7))
        painter.drawLine(pt(8.7, 13.2), pt(15.3, 17.3))

    elif name == "save":
        p = QPainterPath()
        p.moveTo(pt(5, 4))
        p.lineTo(pt(16, 4))
        p.lineTo(pt(20, 8))
        p.lineTo(pt(20, 19.5))
        p.lineTo(pt(5, 19.5))
        p.closeSubpath()
        painter.drawPath(p)
        painter.drawRect(rect(8, 4, 7, 5))
        painter.drawRect(rect(7.5, 13, 9, 6.5))

    elif name == "trash":
        painter.drawLine(pt(4, 6.5), pt(20, 6.5))
        painter.drawLine(pt(9, 4), pt(15, 4))
        p = QPainterPath()
        p.moveTo(pt(6.5, 6.5))
        p.lineTo(pt(7.5, 20))
        p.lineTo(pt(16.5, 20))
        p.lineTo(pt(17.5, 6.5))
        painter.drawPath(p)

    elif name == "copy":
        painter.drawRoundedRect(rect(8.5, 8.5, 11.5, 11.5), 2.0 * u, 2.0 * u)
        p = QPainterPath()
        p.moveTo(pt(5.5, 15))
        p.lineTo(pt(4, 15))
        p.lineTo(pt(4, 4))
        p.lineTo(pt(15, 4))
        p.lineTo(pt(15, 5.5))
        painter.drawPath(p)

    elif name == "search":
        painter.drawEllipse(rect(3.5, 3.5, 13.5, 13.5))
        painter.drawLine(pt(15.2, 15.2), pt(20.5, 20.5))

    elif name == "sliders":
        painter.drawLine(pt(4, 7.5), pt(20, 7.5))
        painter.drawLine(pt(4, 16.5), pt(20, 16.5))
        painter.setBrush(col)
        painter.drawEllipse(rect(7, 5.5, 4, 4))
        painter.drawEllipse(rect(13, 14.5, 4, 4))

    elif name == "message":
        p = QPainterPath()
        p.moveTo(pt(4, 5))
        p.lineTo(pt(20, 5))
        p.lineTo(pt(20, 16.5))
        p.lineTo(pt(9.5, 16.5))
        p.lineTo(pt(5, 20.5))
        p.lineTo(pt(5, 16.5))
        p.lineTo(pt(4, 16.5))
        p.closeSubpath()
        painter.drawPath(p)

    elif name == "help":
        painter.drawEllipse(rect(3, 3, 18, 18))
        p = QPainterPath()
        p.moveTo(pt(9.5, 9.2))
        p.quadTo(pt(10, 6.8), pt(12.2, 6.8))
        p.quadTo(pt(14.5, 6.8), pt(14.5, 9))
        p.quadTo(pt(14.5, 11), pt(12, 12))
        p.lineTo(pt(12, 13.8))
        painter.drawPath(p)
        painter.setBrush(col)
        painter.drawEllipse(rect(11.3, 16.4, 1.4, 1.4))

    elif name == "chevron_left":
        p = QPainterPath()
        p.moveTo(pt(15, 6))
        p.lineTo(pt(9, 12))
        p.lineTo(pt(15, 18))
        painter.drawPath(p)

    elif name == "chevron_right":
        p = QPainterPath()
        p.moveTo(pt(9, 6))
        p.lineTo(pt(15, 12))
        p.lineTo(pt(9, 18))
        painter.drawPath(p)

    elif name == "chevron_down":
        p = QPainterPath()
        p.moveTo(pt(6, 9))
        p.lineTo(pt(12, 15))
        p.lineTo(pt(18, 9))
        painter.drawPath(p)

    elif name == "arrow_up":
        p = QPainterPath()
        p.moveTo(pt(6.5, 14.5))
        p.lineTo(pt(12, 9))
        p.lineTo(pt(17.5, 14.5))
        painter.drawPath(p)

    elif name == "arrow_down":
        p = QPainterPath()
        p.moveTo(pt(6.5, 9.5))
        p.lineTo(pt(12, 15))
        p.lineTo(pt(17.5, 9.5))
        painter.drawPath(p)

    elif name == "folder":
        p = QPainterPath()
        p.moveTo(pt(3.5, 6))
        p.lineTo(pt(9.5, 6))
        p.lineTo(pt(11.5, 8.5))
        p.lineTo(pt(20.5, 8.5))
        p.lineTo(pt(20.5, 18.5))
        p.lineTo(pt(3.5, 18.5))
        p.closeSubpath()
        painter.drawPath(p)

    elif name == "external":
        p = QPainterPath()
        p.moveTo(pt(14, 4.5))
        p.lineTo(pt(19.5, 4.5))
        p.lineTo(pt(19.5, 10))
        p.moveTo(pt(19.5, 4.5))
        p.lineTo(pt(11, 13))
        p.moveTo(pt(11, 5.5))
        p.lineTo(pt(4.5, 5.5))
        p.lineTo(pt(4.5, 19.5))
        p.lineTo(pt(18.5, 19.5))
        p.lineTo(pt(18.5, 13))
        painter.drawPath(p)

    elif name == "gift":
        painter.drawRect(rect(4, 10.5, 16, 9.5))
        painter.drawRect(rect(3, 7.5, 18, 3))
        painter.drawLine(pt(12, 7.5), pt(12, 20))
        painter.drawEllipse(rect(7.5, 4.0, 4.5, 3.5))
        painter.drawEllipse(rect(12, 4.0, 4.5, 3.5))

    elif name == "bug":
        painter.drawEllipse(rect(7, 7, 10, 13))
        painter.drawLine(pt(9, 4.5), pt(10.5, 7))
        painter.drawLine(pt(15, 4.5), pt(13.5, 7))
        painter.drawLine(pt(3.5, 12), pt(7, 12))
        painter.drawLine(pt(17, 12), pt(20.5, 12))
        painter.drawLine(pt(4.5, 17), pt(7.5, 15.5))
        painter.drawLine(pt(19.5, 17), pt(16.5, 15.5))

    elif name == "lightbulb":
        painter.drawArc(rect(6.5, 3.5, 11, 11), -35 * 16, 250 * 16)
        painter.drawLine(pt(9.5, 14.5), pt(9.5, 17.5))
        painter.drawLine(pt(14.5, 14.5), pt(14.5, 17.5))
        painter.drawLine(pt(9.5, 17.5), pt(14.5, 17.5))
        painter.drawLine(pt(10, 20), pt(14, 20))

    elif name == "check":
        p = QPainterPath()
        p.moveTo(pt(5, 12.5))
        p.lineTo(pt(9.5, 17))
        p.lineTo(pt(19, 7))
        painter.drawPath(p)

    elif name == "close":
        painter.drawLine(pt(6, 6), pt(18, 18))
        painter.drawLine(pt(18, 6), pt(6, 18))

    elif name == "grid":
        painter.drawRoundedRect(rect(4, 4, 6.5, 6.5), 1.5 * u, 1.5 * u)
        painter.drawRoundedRect(rect(13.5, 4, 6.5, 6.5), 1.5 * u, 1.5 * u)
        painter.drawRoundedRect(rect(4, 13.5, 6.5, 6.5), 1.5 * u, 1.5 * u)
        painter.drawRoundedRect(rect(13.5, 13.5, 6.5, 6.5), 1.5 * u, 1.5 * u)

    else:
        painter.drawEllipse(rect(5, 5, 14, 14))


@lru_cache(maxsize=512)
def vector_pixmap(name: str, color: str, size: int = 16, dpr: float = 2.0) -> QPixmap:
    """Render a crisp HiDPI geometric vector icon to a cached QPixmap."""
    px = max(8, int(round(size * dpr)))
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    _draw_path(painter, name, float(px), QColor(color))
    painter.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def vector_icon(name: str, color: str, size: int = 16) -> QIcon:
    """Return a QIcon backed by crisp cached HiDPI geometric vector art."""
    return QIcon(vector_pixmap(name, color, size=size, dpr=2.0))
