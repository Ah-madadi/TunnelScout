"""Clean Linear-inspired Velvet Qt6 controls: ToggleSwitch, VelvetCheckBox, StatsStrip, and SettingRow."""

from __future__ import annotations

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    Property,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QStyleOptionComboBox,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)

from tunnelscout.core.i18n import ltr, t
from tunnelscout.ui.icons import vector_pixmap
from tunnelscout.ui.motion import is_reduced_motion, lerp_color
from tunnelscout.ui.theme import THEMES, ThemePalette


def esc_amp(text: str) -> str:
    """Escape `&` so Qt never turns ampersands inside labels/buttons into missing mnemonics."""
    return str(text or "").replace("&", "&&")


def optical_text_cy(top: float, height: float, font: QFont) -> float:
    """Return the exact visual cap-height vertical center for aligning icons/dots/checkboxes beside text."""
    fm = QFontMetricsF(font)
    cap = fm.capHeight()
    if cap <= 0:
        cap = fm.ascent() * 0.72
    return top + (height - fm.height()) / 2.0 + fm.ascent() - cap / 2.0


class _PillTrack(QAbstractButton):
    def __init__(self, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._pos = 0.0
        self._hovered = False
        self._anim = QPropertyAnimation(self, b"knobPos", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.setCheckable(True)
        self.setFixedSize(38, 21)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(self._animate_to)

    def _get_pos(self) -> float:
        return self._pos

    def _set_pos(self, val: float) -> None:
        self._pos = float(val)
        self.update()

    knobPos = Property(float, _get_pos, _set_pos)

    def _animate_to(self, checked: bool) -> None:
        target = 1.0 if checked else 0.0
        self._anim.stop()
        if is_reduced_motion():
            self._pos = target
            self.update()
            return
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(target)
        self._anim.start()

    def setChecked(self, checked: bool) -> None:
        was = self.isChecked()
        super().setChecked(bool(checked))
        if was == bool(checked):
            self._pos = 1.0 if checked else 0.0
            self.update()

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def sizeHint(self) -> QSize:
        return QSize(38, 21)

    def paintEvent(self, _event) -> None:
        p = self._palette
        enabled = self.isEnabled()

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if not enabled:
            track_col = QColor(p.BORDER)
            knob_col = QColor(p.DIM)
        else:
            track_col = lerp_color(QColor(p.BORDER_2), QColor(p.ACCENT), self._pos)
            knob_col = lerp_color(QColor(p.TEXT_2), QColor(p.ON_ACCENT), self._pos)

        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        if self._hovered and enabled:
            halo = QColor(p.ACCENT)
            halo.setAlpha(42)
            painter.setPen(QPen(halo, 1.5))
        else:
            painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track_col)
        painter.drawRoundedRect(rect, 9.5, 9.5)

        knob_d = 15.0
        y = (self.height() - knob_d) / 2.0
        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        t_x = (1.0 - self._pos) if is_rtl else self._pos
        x = 3.0 + t_x * (self.width() - knob_d - 6.0)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(knob_col)
        painter.drawEllipse(QRectF(x, y, knob_d, knob_d))
        painter.end()


class ToggleSwitch(QWidget):
    """Animated labelled pill toggle switch."""

    toggled = Signal(bool)

    def __init__(self, text: str = "", palette: ThemePalette | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette or THEMES["velvet"]
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(10)

        self._lbl = QLabel(text, self)
        self._lbl.setWordWrap(True)
        self._lbl.setMinimumWidth(0)
        self._lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._pill = _PillTrack(self._palette, self)
        self._pill.toggled.connect(self.toggled.emit)
        self._pill.setAccessibleName(text)

        lay.addWidget(self._lbl, 1)
        lay.addWidget(self._pill, 0)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if self.isEnabled() and event.button() == Qt.MouseButton.LeftButton:
            self._pill.toggle()
        super().mouseReleaseEvent(event)

    def isChecked(self) -> bool:
        return self._pill.isChecked()

    def setChecked(self, checked: bool) -> None:
        self._pill.setChecked(bool(checked))

    def setText(self, text: str) -> None:
        self._lbl.setText(text)
        self._pill.setAccessibleName(text)

    def setToolTip(self, tip: str) -> None:
        super().setToolTip(tip)
        self._lbl.setToolTip(tip)
        self._pill.setToolTip(tip)

    def setEnabled(self, enabled: bool) -> None:
        super().setEnabled(enabled)
        self._pill.setEnabled(enabled)
        self._lbl.setStyleSheet("" if enabled else f"color: {self._palette.DIM};")

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self._pill.apply_palette(pal)
        if not self.isEnabled():
            self._lbl.setStyleSheet(f"color: {pal.DIM};")


class SettingRow(QWidget):
    """Linear-style setting row with bold title, muted subtitle, and right-aligned control."""

    def __init__(
        self,
        title: str,
        subtitle: str = "",
        control: QWidget | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(14)

        txt_col = QVBoxLayout()
        txt_col.setContentsMargins(0, 0, 0, 0)
        txt_col.setSpacing(2)
        self.lbl_title = QLabel(title, self)
        self.lbl_title.setStyleSheet("font-size: 13px; font-weight: 600;")
        self.lbl_sub = QLabel(subtitle, self)
        self.lbl_sub.setProperty("role", "muted")
        self.lbl_sub.setStyleSheet("font-size: 11.5px;")
        self.lbl_sub.setWordWrap(True)
        self.lbl_sub.setVisible(bool(subtitle))
        txt_col.addWidget(self.lbl_title)
        txt_col.addWidget(self.lbl_sub)

        lay.addLayout(txt_col, 1)
        if control is not None:
            lay.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_texts(self, title: str, subtitle: str = "") -> None:
        self.lbl_title.setText(title)
        self.lbl_sub.setText(subtitle)
        self.lbl_sub.setVisible(bool(subtitle))


class VelvetCheckBox(QCheckBox):
    """Crisp custom-painted checkbox with accurate sizeHint and vector checkmark."""

    def __init__(self, text: str = "", palette: ThemePalette | None = None, parent: QWidget | None = None) -> None:
        super().__init__(esc_amp(text), parent)
        self._palette = palette or THEMES["velvet"]
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def setText(self, text: str) -> None:
        super().setText(esc_amp(text))
        self.updateGeometry()

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self.update()

    def sizeHint(self) -> QSize:
        txt = self.text().replace("&&", "&")
        fm = self.fontMetrics()
        w = 24 + (fm.horizontalAdvance(txt) + 6 if txt else 0)
        h = max(24, fm.height() + 8)
        return QSize(w, h)

    def minimumSizeHint(self) -> QSize:
        return QSize(48, max(24, self.fontMetrics().height() + 8))

    def paintEvent(self, _event) -> None:
        p = self._palette
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        box = 16.0
        cy = optical_text_cy(0.0, float(self.height()), self.font())
        by = cy - box / 2.0
        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        bx = float(self.width()) - box - 2.0 if is_rtl else 2.0

        checked = self.isChecked()
        enabled = self.isEnabled()

        rect = QRectF(bx + 0.5, by + 0.5, box - 1.0, box - 1.0)
        if checked:
            fill = QColor(p.ACCENT if enabled else p.DIM)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, 4.5, 4.5)

            pen = QPen(QColor(p.ON_ACCENT), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawLine(QPointF(bx + 4.0, by + 8.2), QPointF(bx + 7.0, by + 11.2))
            painter.drawLine(QPointF(bx + 7.0, by + 11.2), QPointF(bx + 12.2, by + 5.2))
        else:
            border_hex = p.ACCENT_LINE if (self.underMouse() and enabled) else (p.BORDER_2 if enabled else p.BORDER)
            painter.setPen(QPen(QColor(border_hex), 1.3))
            painter.setBrush(QColor(p.INPUT))
            painter.drawRoundedRect(rect, 4.5, 4.5)

        txt = self.text().replace("&&", "&")
        if txt:
            painter.setPen(QColor(p.TEXT if enabled else p.DIM))
            painter.setFont(self.font())
            pad = int(box) + 10
            avail_w = max(0, self.width() - pad)
            elided = painter.fontMetrics().elidedText(txt, Qt.TextElideMode.ElideRight, avail_w)
            if is_rtl:
                trect = QRectF(0, 0, avail_w, self.height())
                align = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            else:
                trect = QRectF(pad, 0, avail_w, self.height())
                align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            painter.drawText(trect, align, elided)
        painter.end()


class _StatCell(QWidget):
    """Lightweight KPI cell with optional hover surface and click action."""

    clicked = Signal(str)

    def __init__(self, key: str, interactive: bool, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._key = key
        self._interactive = interactive
        self._palette = palette
        self._hovered = False
        if interactive:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self.update()

    def enterEvent(self, event) -> None:
        if self._interactive:
            self._hovered = True
            self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if self._interactive:
            self._hovered = False
            self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._interactive and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._key)
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        if self._interactive and self._hovered:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self._palette.HOVER))
            painter.drawRoundedRect(QRectF(2.0, 0.0, max(0.0, self.width() - 4.0), float(self.height())), 8.0, 8.0)
            painter.end()


class StatsStrip(QFrame):
    """5-column live KPI strip with crisp vertical hairline dividers and clickable filter cells."""

    cellClicked = Signal(str)

    _INTERACTIVE_TIPS: dict[str, str] = {
        "stat_connected": "stat_connected_tip",
        "stat_failed": "stat_failed_tip",
        "stat_best": "stat_best_tip",
    }

    def __init__(self, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self.setObjectName("StatsStrip")
        self.setMaximumHeight(66)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(0)

        self._cells: dict[str, tuple[QLabel, QLabel]] = {}
        self._cell_widgets: list[_StatCell] = []
        self._dividers: list[QFrame] = []
        keys = ("stat_connected", "stat_failed", "stat_rate", "stat_best", "stat_avg")
        for idx, key in enumerate(keys):
            interactive = key in self._INTERACTIVE_TIPS
            cell = _StatCell(key, interactive, palette, self)
            if interactive:
                cell.setToolTip(t(self._INTERACTIVE_TIPS[key]))
                cell.clicked.connect(self.cellClicked.emit)
            col = QVBoxLayout(cell)
            col.setContentsMargins(12, 2, 12, 2)
            col.setSpacing(2)
            lbl_k = QLabel(t(key), cell)
            lbl_k.setProperty("role", "muted")
            lbl_k.setStyleSheet("font-size: 11px; font-weight: 600;")
            lbl_v = QLabel("0" if key in ("stat_connected", "stat_failed") else "—", cell)
            lbl_v.setProperty("mono", "true")
            lbl_v.setStyleSheet("font-size: 16.5px; font-weight: 700;")
            col.addWidget(lbl_k)
            col.addWidget(lbl_v)
            lay.addWidget(cell, 1)
            self._cells[key] = (lbl_k, lbl_v)
            self._cell_widgets.append(cell)

            if idx < len(keys) - 1:
                div = QFrame(self)
                div.setFrameShape(QFrame.Shape.VLine)
                div.setFixedWidth(1)
                lay.addWidget(div)
                self._dividers.append(div)

        self.apply_palette(palette)

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        for cell in self._cell_widgets:
            cell.apply_palette(pal)
        self._cells["stat_connected"][1].setStyleSheet(f"font-size: 16.5px; font-weight: 700; color: {pal.GOOD};")
        self._cells["stat_failed"][1].setStyleSheet(f"font-size: 16.5px; font-weight: 700; color: {pal.BAD};")
        self._cells["stat_rate"][1].setStyleSheet(f"font-size: 16.5px; font-weight: 700; color: {pal.ACCENT};")
        self._cells["stat_best"][1].setStyleSheet(f"font-size: 16.5px; font-weight: 700; color: {pal.GOOD};")
        self._cells["stat_avg"][1].setStyleSheet(f"font-size: 16.5px; font-weight: 700; color: {pal.TEXT};")
        for div in self._dividers:
            div.setStyleSheet(f"background-color: {pal.BORDER}; border: none;")

    def update_stats(self, rows: list[dict]) -> None:
        from tunnelscout.core.i18n import num

        ok_rows = [r for r in rows if r.get("status") == "SUCCESS"]
        fail_rows = [r for r in rows if r.get("status") != "SUCCESS"]
        ok_n, fail_n = len(ok_rows), len(fail_rows)
        total = ok_n + fail_n

        self._cells["stat_connected"][1].setText(num(ok_n))
        self._cells["stat_failed"][1].setText(num(fail_n))
        self._cells["stat_rate"][1].setText(ltr(f"{num(round(ok_n / total * 100))}%") if total else "—")

        pings = [float(r["ping"]) for r in ok_rows if r.get("ping") is not None]
        self._cells["stat_best"][1].setText(ltr(f"{num(round(min(pings)))} {t('ms')}") if pings else "—")

        durs = [float(r["duration"]) for r in ok_rows if r.get("duration")]
        self._cells["stat_avg"][1].setText(ltr(f"{sum(durs) / len(durs):.1f} s") if durs else "—")

    def retranslate(self) -> None:
        for key, (lbl_k, _) in self._cells.items():
            lbl_k.setText(t(key))
        for cell in self._cell_widgets:
            if cell._key in self._INTERACTIVE_TIPS:
                cell.setToolTip(t(self._INTERACTIVE_TIPS[cell._key]))


class _SegButton(QPushButton):
    """Flat custom-painted segment button supporting crisp centered text + optional badge pill."""

    def __init__(self, label: str, palette: ThemePalette, *, accent_active: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(label, parent)
        self._palette = palette
        self._accent_active = accent_active
        self._active = False
        self._badge = ""
        self.setFlat(True)
        self.setFixedHeight(28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(label)

    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = active
            self.update()

    def set_badge(self, badge: str) -> None:
        if self._badge != badge:
            self._badge = badge
            self.updateGeometry()
            self.update()

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self.update()

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        tw = fm.horizontalAdvance(self.text())
        bw = (max(18, fm.horizontalAdvance(self._badge) + 10) + 6) if self._badge else 0
        return QSize(max(44, tw + 24 + bw), 28)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, _event) -> None:
        p = self._palette
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._active:
            fg = p.ON_ACCENT if self._accent_active else p.TEXT
        elif self.underMouse():
            fg = p.TEXT_2
        else:
            fg = p.MUTED

        f = self.font()
        f.setWeight(QFont.Weight.DemiBold if self._active else QFont.Weight.Normal)
        painter.setFont(f)
        fm = painter.fontMetrics()
        txt = self.text()
        tw = fm.horizontalAdvance(txt)

        if not self._badge:
            painter.setPen(QColor(fg))
            painter.drawText(QRectF(0, 0, self.width(), self.height()), Qt.AlignmentFlag.AlignCenter, txt)
            painter.end()
            return

        fb = self.font()
        fb.setPointSize(max(7, fb.pointSize() - 2))
        fb.setBold(True)
        bw = max(18, painter.fontMetrics().horizontalAdvance(self._badge) + 10)
        gap = 6
        total_w = tw + gap + bw
        start_x = (self.width() - total_w) / 2.0
        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft

        if is_rtl:
            brect = QRectF(start_x, (self.height() - 17) / 2.0, bw, 17.0)
            trect = QRectF(brect.right() + gap, 0, tw, self.height())
        else:
            trect = QRectF(start_x, 0, tw, self.height())
            brect = QRectF(trect.right() + gap, (self.height() - 17) / 2.0, bw, 17.0)

        painter.setPen(QColor(fg))
        painter.drawText(trect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)

        painter.setPen(Qt.PenStyle.NoPen)
        badge_bg = p.ACCENT_SOFT if (self._active and not self._accent_active) else (p.DEEP if self._active else p.CHIP)
        badge_fg = p.CHIP_TEXT if not (self._active and self._accent_active) else p.TEXT
        painter.setBrush(QColor(badge_bg))
        painter.drawRoundedRect(brect, 8.5, 8.5)
        painter.setFont(fb)
        painter.setPen(QColor(badge_fg))
        painter.drawText(brect, Qt.AlignmentFlag.AlignCenter, self._badge)
        painter.end()


class SegmentedControl(QFrame):
    """Animated rounded segmented pill control with optional per-segment badges."""

    currentChanged = Signal(int)
    keySelected = Signal(str)

    def __init__(
        self,
        palette: ThemePalette,
        parent: QWidget | None = None,
        *,
        accent_active: bool = False,
        items: list[tuple[str, str]] | None = None,
    ) -> None:
        super().__init__(parent)
        self._palette = palette
        self._accent_active = accent_active
        self._keys: list[str] = []
        self._btns: list[_SegButton] = []
        self._current_idx = 0
        self._pill_rect = QRectF()
        self._anim_start = QRectF()
        self._anim_goal = QRectF()

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(160)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_tick)

        self.setObjectName("SegmentedControl")
        self.setFixedHeight(34)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(3, 3, 3, 3)
        self._lay.setSpacing(2)

        if items:
            self.set_items(items)

    def set_items(self, items: list[tuple[str, str]]) -> None:
        for b in self._btns:
            self._lay.removeWidget(b)
            b.deleteLater()
        self._btns.clear()
        self._keys.clear()
        for idx, (key, label) in enumerate(items):
            btn = _SegButton(label, self._palette, accent_active=self._accent_active, parent=self)
            btn.clicked.connect(lambda _c=False, i=idx: self.setCurrentIndex(i, emit=True))
            self._lay.addWidget(btn)
            self._btns.append(btn)
            self._keys.append(key)
        self._current_idx = 0 if self._btns else -1
        for i, b in enumerate(self._btns):
            b.set_active(i == self._current_idx)
        self.updateGeometry()
        self.update()

    def currentIndex(self) -> int:
        return self._current_idx

    def currentKey(self) -> str:
        if 0 <= self._current_idx < len(self._keys):
            return self._keys[self._current_idx]
        return ""

    def tabText(self, idx: int) -> str:
        if 0 <= idx < len(self._btns):
            return self._btns[idx].text()
        return ""

    def setTabText(self, idx: int, text: str) -> None:
        if 0 <= idx < len(self._btns):
            self._btns[idx].setText(text)
            self._btns[idx].setAccessibleName(text)
            self._btns[idx].updateGeometry()
            self.updateGeometry()
            self.update()

    def set_badge(self, idx: int, badge: str) -> None:
        if 0 <= idx < len(self._btns):
            self._btns[idx].set_badge(badge)
            self.updateGeometry()
            self.update()

    def setCurrentIndex(self, idx: int, *, emit: bool = False) -> None:
        if not (0 <= idx < len(self._btns)):
            return
        if idx == self._current_idx:
            if emit:
                self.currentChanged.emit(idx)
                self.keySelected.emit(self._keys[idx])
            return
        prev_rect = (
            QRectF(self._pill_rect)
            if self._anim.state() == QAbstractAnimation.State.Running and not self._pill_rect.isEmpty()
            else QRectF(self._btns[self._current_idx].geometry())
        )
        self._current_idx = idx
        for i, b in enumerate(self._btns):
            b.set_active(i == idx)
        goal = QRectF(self._btns[idx].geometry())
        self._anim.stop()
        if emit and self.isVisible() and not is_reduced_motion() and not prev_rect.isEmpty() and not goal.isEmpty():
            self._anim_start = prev_rect
            self._anim_goal = goal
            self._pill_rect = prev_rect
            self._anim.start()
        else:
            self._pill_rect = goal
            self.update()
        if emit:
            self.currentChanged.emit(idx)
            self.keySelected.emit(self._keys[idx])

    def set_active_key(self, key: str, *, emit: bool = False) -> None:
        if key in self._keys:
            self.setCurrentIndex(self._keys.index(key), emit=emit)

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        for b in self._btns:
            b.apply_palette(pal)
        self.update()

    def _on_anim_tick(self, val) -> None:
        t_val = float(val)
        s, g = self._anim_start, self._anim_goal
        self._pill_rect = QRectF(
            s.x() + (g.x() - s.x()) * t_val,
            s.y() + (g.y() - s.y()) * t_val,
            s.width() + (g.width() - s.width()) * t_val,
            s.height() + (g.height() - s.height()) * t_val,
        )
        self.update()

    def paintEvent(self, _event) -> None:
        p = self._palette
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        painter.setPen(QPen(QColor(p.BORDER), 1.0))
        painter.setBrush(QColor(p.DEEP))
        painter.drawRoundedRect(r, 10.0, 10.0)

        if 0 <= self._current_idx < len(self._btns):
            pill = (
                self._pill_rect
                if self._anim.state() == QAbstractAnimation.State.Running and not self._pill_rect.isEmpty()
                else QRectF(self._btns[self._current_idx].geometry())
            )
            if not pill.isEmpty():
                if self._accent_active:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(p.ACCENT))
                else:
                    painter.setPen(QPen(QColor(p.BORDER_2), 1.0))
                    painter.setBrush(QColor(p.SEG_SELECTED))
                painter.drawRoundedRect(pill.adjusted(0.5, 0.5, -0.5, -0.5), 7.5, 7.5)
        painter.end()


class ActionButton(QPushButton):
    """QSS-styled push button with optically cap-height-aligned HiDPI vector icon and text."""

    def __init__(
        self,
        text: str = "",
        icon_name: str = "",
        icon_color: str = "",
        icon_size: int = 14,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self._icon_name = icon_name
        self._icon_color = icon_color
        self._icon_size = int(icon_size)
        self._reserved_texts: tuple[str, ...] = ()
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_reserved_texts(self, texts: tuple[str, ...] | list[str]) -> None:
        self._reserved_texts = tuple(s.replace("&&", "&") for s in texts if s)
        self.updateGeometry()
        self.update()

    def setText(self, text: str) -> None:
        super().setText(text)
        self.updateGeometry()
        self.update()

    def set_vector_icon(self, icon_name: str, color: str, size: int = 14) -> None:
        self._icon_name = icon_name
        self._icon_color = color
        self._icon_size = int(size)
        self.updateGeometry()
        self.update()

    def _clean_text(self) -> str:
        return self.text().replace("&&", "&")

    def sizeHint(self) -> QSize:
        fm = QFontMetricsF(self.font())
        txt = self._clean_text()
        candidate_texts = [s for s in (txt, *self._reserved_texts) if s]
        tw = max((fm.horizontalAdvance(s) for s in candidate_texts), default=0.0)
        has_text = bool(candidate_texts)
        iw = (self._icon_size + 7.0) if (self._icon_name and has_text) else (float(self._icon_size) if self._icon_name else 0.0)
        pad_x = 26.0 if has_text else 14.0
        return QSize(max(32, int(round(tw + iw + pad_x))), max(32, int(round(fm.height() + 14.0))))

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, _event) -> None:
        sp = QStylePainter(self)
        sp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        sp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        opt.text = ""
        opt.icon = QIcon()
        sp.drawControl(QStyle.ControlElement.CE_PushButtonBevel, opt)
        sp.save()
        sp.setClipRect(self.rect().adjusted(2, 1, -2, -1))

        txt = self._clean_text()
        enabled = self.isEnabled()
        fg = opt.palette.color(opt.palette.ColorGroup.Normal if enabled else opt.palette.ColorGroup.Disabled, opt.palette.ColorRole.ButtonText)
        icon_hex = self._icon_color if (enabled and self._icon_color) else fg.name()

        fm = QFontMetricsF(self.font())
        tw = fm.horizontalAdvance(txt) if txt else 0.0
        has_icon = bool(self._icon_name)
        gap = 7.0 if (has_icon and txt) else 0.0
        iw = float(self._icon_size) if has_icon else 0.0
        total_w = iw + gap + tw
        start_x = (float(self.width()) - total_w) / 2.0
        press_dy = 1.0 if (self.isDown() and enabled and not is_reduced_motion()) else 0.0
        cy = optical_text_cy(0.0, float(self.height()), self.font()) + press_dy
        iy = cy - iw / 2.0
        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft

        if has_icon:
            pm = vector_pixmap(self._icon_name, icon_hex, size=self._icon_size, dpr=2.0)
            if not txt:
                ix = (float(self.width()) - iw) / 2.0
                sp.drawPixmap(QPointF(ix, (float(self.height()) - iw) / 2.0 + press_dy), pm)
                sp.restore()
                sp.end()
                return
            if is_rtl:
                ix = start_x + tw + gap
                tx = start_x
            else:
                ix = start_x
                tx = start_x + iw + gap
            sp.drawPixmap(QPointF(ix, iy), pm)
        else:
            tx = start_x

        if txt:
            sp.setFont(self.font())
            sp.setPen(fg)
            trect = QRectF(tx, press_dy, tw + 2.0, float(self.height()))
            sp.drawText(trect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)
        sp.restore()
        sp.end()


class VelvetComboBox(QComboBox):
    """QComboBox with symmetric LTR/RTL elided text and a crisp vector chevron."""

    def __init__(self, chevron_hex: str = "#A39C92", disabled_hex: str = "#6B6763", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._chevron_hex = chevron_hex
        self._disabled_hex = disabled_hex
        self._text_hex: str | None = None
        self._disabled_text_hex: str | None = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_chevron_color(self, color_hex: str, disabled_hex: str | None = None) -> None:
        self._chevron_hex = color_hex
        if disabled_hex is not None:
            self._disabled_hex = disabled_hex
        self.update()

    def apply_palette(self, pal: ThemePalette) -> None:
        self._text_hex = pal.TEXT
        self._disabled_text_hex = pal.DIM
        self.set_chevron_color(pal.MUTED, pal.DIM)

    def paintEvent(self, _event) -> None:
        sp = QStylePainter(self)
        sp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        sp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        raw_text = opt.currentText
        raw_icon = opt.currentIcon
        opt.currentText = ""
        opt.currentIcon = QIcon()
        sp.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, opt)

        edit_rect = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox,
            opt,
            QStyle.SubControl.SC_ComboBoxEditField,
            self,
        )
        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        enabled = self.isEnabled()

        if not raw_icon.isNull() and edit_rect.isValid():
            icon_sz = min(16, max(12, edit_rect.height()))
            mode = QIcon.Mode.Normal if enabled else QIcon.Mode.Disabled
            pm_icon = raw_icon.pixmap(icon_sz, icon_sz, mode)
            iy = edit_rect.top() + (edit_rect.height() - icon_sz) // 2
            if is_rtl:
                ix = edit_rect.right() - icon_sz + 1
                edit_rect = edit_rect.adjusted(0, 0, -(icon_sz + 6), 0)
            else:
                ix = edit_rect.left()
                edit_rect = edit_rect.adjusted(icon_sz + 6, 0, 0, 0)
            sp.drawPixmap(ix, iy, pm_icon)

        if raw_text and edit_rect.width() > 0:
            fg_hex = self._text_hex if enabled else self._disabled_text_hex
            if fg_hex:
                fg = QColor(fg_hex)
            else:
                group = opt.palette.ColorGroup.Normal if enabled else opt.palette.ColorGroup.Disabled
                fg = opt.palette.color(group, opt.palette.ColorRole.ButtonText)
            sp.setFont(self.font())
            sp.setPen(fg)
            elided = sp.fontMetrics().elidedText(raw_text, Qt.TextElideMode.ElideRight, max(0, edit_rect.width()))
            align = Qt.AlignmentFlag.AlignVCenter | (
                Qt.AlignmentFlag.AlignRight if is_rtl else Qt.AlignmentFlag.AlignLeft
            )
            sp.drawText(edit_rect, align, elided)

        col = self._chevron_hex if enabled else self._disabled_hex
        pm = vector_pixmap("chevron_down", col, size=12, dpr=2.0)
        x = 8.0 if is_rtl else float(self.width()) - 20.0
        y = (float(self.height()) - 12.0) / 2.0
        sp.drawPixmap(QPointF(x, y), pm)
        sp.end()
