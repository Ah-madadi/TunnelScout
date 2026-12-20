"""RTL-aware status dot delegate (draws health dot on the right in RTL and left in LTR)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from tunnelscout.ui.icons import vector_pixmap
from tunnelscout.ui.models.results_model import ROLE_DOT_COLOR, ROLE_IS_STARRED, ROLE_STAR_COLOR
from tunnelscout.ui.widgets.controls import optical_text_cy


class StatusDotDelegate(QStyledItemDelegate):
    """Paints a crisp colored circle and optional golden vector star beside item text, mirroring in RTL."""

    DOT_SIZE = 8
    STAR_SIZE = 13
    STAR_GAP = 6
    GAP = 8
    PAD = 10

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        dot_color = index.data(ROLE_DOT_COLOR)
        if not isinstance(dot_color, QColor):
            super().paint(painter, option, index)
            return

        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)

        style = opt.widget.style() if opt.widget else None
        painter.save()
        if opt.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(opt.rect, opt.palette.highlight())

        is_rtl = opt.direction == Qt.LayoutDirection.RightToLeft
        is_starred = bool(index.data(ROLE_IS_STARRED))
        star_hex = str(index.data(ROLE_STAR_COLOR) or "#F2C46D")
        r = opt.rect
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
            pm = vector_pixmap("star_filled", star_hex, size=self.STAR_SIZE, dpr=2.0)
            painter.drawPixmap(QPointF(star_x, star_y), pm)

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
