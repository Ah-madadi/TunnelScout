"""RTL-aware status delegates, monospace route pills, and O(1) full-row hover QTableView."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QKeyEvent, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableView, QWidget

from tunnelscout.ui.icons import vector_pixmap
from tunnelscout.ui.models.results_model import ROLE_DOT_COLOR, ROLE_IS_STARRED, ROLE_STAR_COLOR
from tunnelscout.ui.theme import THEMES, ThemePalette
from tunnelscout.ui.widgets.controls import optical_text_cy


def _paint_row_bg(painter: QPainter, opt: QStyleOptionViewItem, index: QModelIndex, pal: ThemePalette) -> None:
    """Paint subtle full-row hover tint or selection background shared across all delegates."""
    view = opt.widget
    hovered_row = int(view.property("hoveredRow")) if (view is not None and view.property("hoveredRow") is not None) else -1
    if opt.state & QStyle.StateFlag.State_Selected:
        painter.fillRect(opt.rect, QColor(pal.SELECTED))
    elif hovered_row == index.row():
        tint = QColor(pal.HOVER)
        tint.setAlpha(190)
        painter.fillRect(opt.rect, tint)


class HoverTableView(QTableView):
    """QTableView with O(1) per-row hover repaint and keyboard Enter/S shortcuts."""

    activateRequested = Signal()
    starShortcutRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._hovered_row = -1
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setProperty("hoveredRow", -1)

    def hovered_row(self) -> int:
        return self._hovered_row

    def _set_hovered_row(self, row: int) -> None:
        if row == self._hovered_row:
            return
        old = self._hovered_row
        self._hovered_row = row
        self.setProperty("hoveredRow", row)
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if row >= 0 else Qt.CursorShape.ArrowCursor)
        vp = self.viewport()
        for r in (old, row):
            if r >= 0:
                y = self.rowViewportPosition(r)
                h = self.rowHeight(r)
                if h > 0:
                    vp.update(QRect(0, y, vp.width(), h))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        idx = self.indexAt(event.position().toPoint())
        self._set_hovered_row(idx.row() if idx.isValid() else -1)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._set_hovered_row(-1)
        super().leaveEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (mods & Qt.KeyboardModifier.ControlModifier):
            self.activateRequested.emit()
            event.accept()
            return
        if key == Qt.Key.Key_S and mods == Qt.KeyboardModifier.NoModifier:
            self.starShortcutRequested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class StatusDotDelegate(QStyledItemDelegate):
    """Paints a colored circle, cached golden vector star, and leading-edge selection marker."""

    DOT_SIZE = 8
    STAR_SIZE = 13
    STAR_GAP = 6
    GAP = 8
    PAD = 10

    def __init__(self, parent: QWidget | None = None, palette: ThemePalette | None = None) -> None:
        super().__init__(parent)
        self._palette = palette or THEMES["velvet"]
        self._star_cache: dict[tuple[str, int], QPixmap] = {}

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self._star_cache.clear()

    def _star_pixmap(self, color_hex: str) -> QPixmap:
        key = (color_hex, self.STAR_SIZE)
        pm = self._star_cache.get(key)
        if pm is None:
            pm = vector_pixmap("star_filled", color_hex, size=self.STAR_SIZE, dpr=2.0)
            self._star_cache[key] = pm
        return pm

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        dot_color = index.data(ROLE_DOT_COLOR)
        if not isinstance(dot_color, QColor):
            super().paint(painter, option, index)
            return

        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)

        style = opt.widget.style() if opt.widget else None
        painter.save()
        _paint_row_bg(painter, opt, index, self._palette)

        is_rtl = opt.direction == Qt.LayoutDirection.RightToLeft
        is_starred = bool(index.data(ROLE_IS_STARRED))
        star_hex = str(index.data(ROLE_STAR_COLOR) or self._palette.WARN)
        r = opt.rect

        if opt.state & QStyle.StateFlag.State_Selected:
            mx = float(r.right() - 2) if is_rtl else float(r.left())
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self._palette.ACCENT))
            painter.drawRect(QRectF(mx, float(r.top() + 3), 2.5, max(4.0, float(r.height() - 6))))

        cy = optical_text_cy(float(r.top()), float(r.height()), opt.font)
        half = self.DOT_SIZE / 2.0
        star_x = 0.0
        if is_rtl:
            dot_x = r.right() - self.PAD - self.DOT_SIZE
            if is_starred:
                star_x = float(dot_x - self.STAR_GAP - self.STAR_SIZE)
                text_right = int(star_x) - self.GAP
            else:
                text_right = dot_x - self.GAP
            text_rect = QRect(r.left() + self.PAD, r.top(), max(0, text_right - (r.left() + self.PAD)), r.height())
            align = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        else:
            dot_x = r.left() + self.PAD
            if is_starred:
                star_x = float(dot_x + self.DOT_SIZE + self.STAR_GAP)
                text_left = int(star_x) + self.STAR_SIZE + self.GAP
            else:
                text_left = dot_x + self.DOT_SIZE + self.GAP
            text_rect = QRect(text_left, r.top(), max(0, r.right() - self.PAD - text_left), r.height())
            align = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(dot_color)
        painter.drawEllipse(QRectF(float(dot_x), cy - half, float(self.DOT_SIZE), float(self.DOT_SIZE)))

        if is_starred:
            star_y = cy - self.STAR_SIZE / 2.0
            painter.drawPixmap(QPointF(star_x, star_y), self._star_pixmap(star_hex))

        fg_role = index.data(Qt.ItemDataRole.ForegroundRole)
        text_color = fg_role if isinstance(fg_role, QColor) else opt.palette.text().color()
        painter.setPen(text_color)
        painter.setFont(opt.font)
        elided = opt.fontMetrics.elidedText(opt.text, Qt.TextElideMode.ElideRight, max(10, text_rect.width()))
        if style is not None:
            style.drawItemText(painter, text_rect, align, opt.palette, True, elided)
        else:
            painter.drawText(text_rect, align, elided)
        painter.restore()


class RouteCellDelegate(QStyledItemDelegate):
    """Renders protocol:port values as crisp compact monospace pills matching the Velvet theme."""

    def __init__(self, parent: QWidget | None = None, palette: ThemePalette | None = None) -> None:
        super().__init__(parent)
        self._palette = palette or THEMES["velvet"]

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = str(opt.text or "").strip()
        if not text:
            super().paint(painter, option, index)
            return

        p = self._palette
        painter.save()
        _paint_row_bg(painter, opt, index, p)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        f = opt.font
        f.setPointSize(max(8, f.pointSize() - 0))
        painter.setFont(f)
        fm = QFontMetricsF(f)
        avail_w = max(24.0, float(opt.rect.width()) - 6.0)
        elided = fm.elidedText(text, Qt.TextElideMode.ElideRight, int(avail_w - 10.0))
        pill_w = min(avail_w, fm.horizontalAdvance(elided) + 12.0)
        pill_h = 22.0
        px = float(opt.rect.center().x()) - pill_w / 2.0
        py = float(opt.rect.center().y()) - pill_h / 2.0
        pill = QRectF(px, py, pill_w, pill_h)

        painter.setPen(QPen(QColor(p.BORDER_2 if (opt.state & QStyle.StateFlag.State_Selected) else p.BORDER), 1.0))
        painter.setBrush(QColor(p.DEEP))
        painter.drawRoundedRect(pill, 6.5, 6.5)

        fg_role = index.data(Qt.ItemDataRole.ForegroundRole)
        fg = fg_role if isinstance(fg_role, QColor) else QColor(p.TEXT_2)
        painter.setPen(fg)
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, elided)
        painter.restore()


class RowHoverDelegate(QStyledItemDelegate):
    """Lightweight delegate adding unified full-row hover tint to plain table columns."""

    def __init__(self, parent: QWidget | None = None, palette: ThemePalette | None = None) -> None:
        super().__init__(parent)
        self._palette = palette or THEMES["velvet"]

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        painter.save()
        _paint_row_bg(painter, opt, index, self._palette)
        painter.restore()
        # Clear selection/hover flags so base paint doesn't draw a conflicting fill rectangle.
        clean = QStyleOptionViewItem(option)
        clean.state &= ~QStyle.StateFlag.State_Selected
        clean.state &= ~QStyle.StateFlag.State_MouseOver
        clean.backgroundBrush = QColor(0, 0, 0, 0)
        super().paint(painter, clean, index)
