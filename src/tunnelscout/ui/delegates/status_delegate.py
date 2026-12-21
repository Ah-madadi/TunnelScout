"""RTL-aware status delegates, monospace route pills, and O(1) full-row hover QTableView."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QKeyEvent, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHeaderView, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableView, QWidget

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


class SortableHeaderView(QHeaderView):
    """Crisp custom-painted table header supporting Shift+Click multi-sort without clipping text."""

    sectionSortClicked = Signal(int, bool)  # (logical_index, shift_held)

    def __init__(self, orientation: Qt.Orientation, parent: QWidget | None = None, palette: ThemePalette | None = None) -> None:
        super().__init__(orientation, parent)
        self._palette = palette or THEMES["velvet"]
        self._specs_by_col: dict[int, tuple[int, bool]] = {}
        self._col_keys: tuple[str, ...] = ()
        self._pressed_sec = -1
        self._hover_sec = -1
        self.setSectionsClickable(True)
        self.setHighlightSections(False)
        self.setSortIndicatorShown(False)
        self.setStretchLastSection(False)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self.viewport().update()

    def set_sort_specs(self, col_keys: tuple[str, ...], specs: list[tuple[str, bool]]) -> None:
        self._col_keys = col_keys
        self._specs_by_col = {}
        for rank, (k, desc) in enumerate(specs, 1):
            if k in col_keys:
                self._specs_by_col[col_keys.index(k)] = (rank, desc)
        self.viewport().update()

    def _is_resize_cursor(self) -> bool:
        return self.cursor().shape() in (Qt.CursorShape.SplitHCursor, Qt.CursorShape.SizeHorCursor)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._is_resize_cursor():
            self._pressed_sec = self.logicalIndexAt(event.position().toPoint())
        else:
            self._pressed_sec = -1
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._is_resize_cursor():
            self._pressed_sec = self.logicalIndexAt(event.position().toPoint())
            event.accept()
            return
        self._pressed_sec = -1
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        sec = self.logicalIndexAt(event.position().toPoint())
        if sec != self._hover_sec:
            self._hover_sec = sec
            self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_sec != -1:
            self._hover_sec = -1
            self.viewport().update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        sec_down = self._pressed_sec
        self._pressed_sec = -1
        if (
            event.button() == Qt.MouseButton.LeftButton
            and sec_down >= 0
            and not self._is_resize_cursor()
            and self.logicalIndexAt(event.position().toPoint()) == sec_down
        ):
            shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            super().mouseReleaseEvent(event)
            self.sectionSortClicked.emit(sec_down, shift)
            return
        super().mouseReleaseEvent(event)

    def paintSection(self, painter: QPainter, rect: QRect, logicalIndex: int) -> None:
        p = self._palette
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        bg = QColor(p.HOVER if logicalIndex == self._hover_sec else p.DEEP)
        painter.fillRect(rect, bg)
        painter.setPen(QPen(QColor(p.BORDER_2), 1.0))
        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())

        model = self.model()
        title = str(model.headerData(logicalIndex, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole) or "") if model else ""
        sort_info = self._specs_by_col.get(logicalIndex)
        multi = len(self._specs_by_col) > 1

        f = self.font()
        f.setPointSize(max(8, f.pointSize() - 1))
        f.setBold(True)
        painter.setFont(f)
        fm = QFontMetricsF(f)

        badge_w = 0.0
        rank_txt = ""
        if sort_info is not None:
            rank, desc = sort_info
            rank_txt = str(rank) if multi else ""
            badge_w = 4.0 + 10.0 + (fm.horizontalAdvance(rank_txt) + 1.0 if rank_txt else 0.0)

        pad_x = 6.0
        avail_w = max(8.0, float(rect.width()) - pad_x * 2.0)
        text_avail = max(8.0, avail_w - badge_w)
        elided = fm.elidedText(title, Qt.TextElideMode.ElideRight, int(text_avail))
        tw = fm.horizontalAdvance(elided)
        total_w = tw + badge_w

        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        start_x = float(rect.left()) + (float(rect.width()) - total_w) / 2.0
        start_x = max(float(rect.left()) + pad_x, start_x)

        painter.setPen(QColor(p.TEXT if sort_info is not None else p.MUTED))
        cy = optical_text_cy(float(rect.top()), float(rect.height()), f)

        if sort_info is not None:
            rank, desc = sort_info
            icon_name = "arrow_down" if desc else "arrow_up"
            pm = vector_pixmap(icon_name, p.ACCENT, size=10, dpr=2.0)
            if is_rtl:
                ix = start_x + (fm.horizontalAdvance(rank_txt) + 1.0 if rank_txt else 0.0)
                tx = ix + 14.0
                if rank_txt:
                    rf = f
                    rf.setPointSize(max(7, f.pointSize() - 1))
                    painter.setFont(rf)
                    painter.setPen(QColor(p.ACCENT))
                    painter.drawText(QRectF(start_x, float(rect.top()), fm.horizontalAdvance(rank_txt) + 2.0, float(rect.height())), Qt.AlignmentFlag.AlignCenter, rank_txt)
                    painter.setFont(f)
                    painter.setPen(QColor(p.TEXT))
            else:
                tx = start_x
                ix = tx + tw + 4.0
                if rank_txt:
                    painter.setPen(QColor(p.ACCENT))
                    painter.drawText(QRectF(ix + 11.0, float(rect.top()), fm.horizontalAdvance(rank_txt) + 2.0, float(rect.height())), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, rank_txt)
                    painter.setPen(QColor(p.TEXT))
            painter.drawPixmap(QPointF(ix, cy - 5.0), pm)
            painter.drawText(QRectF(tx, float(rect.top()), tw + 2.0, float(rect.height())), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)
        else:
            painter.drawText(QRectF(start_x, float(rect.top()), tw + 2.0, float(rect.height())), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)

        painter.restore()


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
