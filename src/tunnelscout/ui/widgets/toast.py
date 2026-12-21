"""Animated non-blocking toast notification pill with optical dot and countdown hairline."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from tunnelscout.ui.motion import is_reduced_motion
from tunnelscout.ui.theme import ThemePalette


class _ToastDot(QWidget):
    """Custom-painted optical status dot with soft halo."""

    def __init__(self, color_hex: str = "#E5D4B8", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = QColor(color_hex)
        self.setFixedSize(12, 12)

    def set_color(self, color_hex: str) -> None:
        self._color = QColor(color_hex)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        halo = QColor(self._color)
        halo.setAlpha(48)
        painter.setBrush(halo)
        painter.drawEllipse(QRectF(0.5, 0.5, 11.0, 11.0))
        painter.setBrush(self._color)
        painter.drawEllipse(QRectF(2.5, 2.5, 7.0, 7.0))
        painter.end()


class ToastOverlay(QFrame):
    """Floating bottom-center notification pill with persistent slide animation and countdown bar."""

    def __init__(self, parent: QWidget, palette: ThemePalette) -> None:
        super().__init__(parent)
        self._palette = palette
        self._action_cb: Callable[[], None] | None = None
        self._bar_color = QColor(palette.ACCENT)
        self._bar_progress = 0.0
        self._last_kind = "info"

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

        self._pos_anim = QPropertyAnimation(self, b"pos", self)
        self._pos_anim.setDuration(190)
        self._pos_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._bar_anim = QVariantAnimation(self)
        self._bar_anim.setStartValue(1.0)
        self._bar_anim.setEndValue(0.0)
        self._bar_anim.valueChanged.connect(self._on_bar_tick)

        self.setObjectName("ToastOverlay")
        self.setVisible(False)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 9, 14, 11)
        lay.setSpacing(9)

        self._dot = _ToastDot(palette.ACCENT, self)
        self._lbl = QLabel(self)
        self._lbl.setWordWrap(True)
        self._btn_action = QPushButton(self)
        self._btn_action.setVisible(False)
        self._btn_action.clicked.connect(self._trigger_action)
        lay.addWidget(self._dot, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self._lbl, 1)
        lay.addWidget(self._btn_action, 0)
        self.apply_palette(palette)

    def _on_bar_tick(self, val) -> None:
        self._bar_progress = float(val)
        self.update()

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self._style_kind(self._last_kind)

    def _style_kind(self, kind: str) -> None:
        self._last_kind = kind
        p = self._palette
        bg, fg, border, dot = {
            "success": (p.GOOD_SOFT, p.GOOD_TEXT, p.GOOD_LINE, p.GOOD),
            "warn": (p.WARN_SOFT, p.WARN_TEXT, p.WARN, p.WARN),
            "error": (p.BAD_SOFT, p.BAD_TEXT, p.BAD_LINE, p.BAD),
        }.get(kind, (p.CARD, p.TEXT, p.BORDER_2, p.ACCENT))
        self.setStyleSheet(
            f"QFrame#ToastOverlay {{ background-color: {bg}; border: 1px solid {border}; border-radius: 11px; }}"
        )
        self._dot.set_color(dot)
        self._bar_color = QColor(dot)
        self._lbl.setStyleSheet(f"color: {fg}; font-weight: 600; border: none; background: transparent;")

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._bar_progress > 0.005:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            bar_c = QColor(self._bar_color)
            bar_c.setAlpha(150)
            painter.setBrush(bar_c)
            pad_x = 12.0
            full_w = max(0.0, float(self.width()) - pad_x * 2.0)
            painter.drawRoundedRect(
                QRectF(pad_x, float(self.height() - 3.5), full_w * self._bar_progress, 2.0),
                1.0,
                1.0,
            )
            painter.end()

    def show_toast(
        self,
        message: str,
        kind: str = "info",
        ms: int = 4000,
        action_text: str | None = None,
        action_cb: Callable[[], None] | None = None,
    ) -> None:
        self._timer.stop()
        self._pos_anim.stop()
        self._bar_anim.stop()
        self._bar_progress = 0.0
        self._style_kind(kind)
        self._lbl.setText(message)
        self._lbl.setAccessibleName(message)
        self._lbl.setWordWrap(len(message) > 64)
        self._action_cb = action_cb
        if action_text and callable(action_cb):
            self._btn_action.setText(action_text)
            self._btn_action.setVisible(True)
        else:
            self._btn_action.setVisible(False)
        self.adjustSize()
        self.reposition()
        end_pos = self.pos()
        self.show()
        self.raise_()

        if not is_reduced_motion():
            start_pos = QPoint(end_pos.x(), end_pos.y() + 12)
            self.move(start_pos)
            self._pos_anim.setStartValue(start_pos)
            self._pos_anim.setEndValue(end_pos)
            self._pos_anim.start()
            if ms > 0:
                self._bar_progress = 1.0
                self._bar_anim.setDuration(ms)
                self._bar_anim.start()

        if ms > 0:
            self._timer.start(ms)

    def hideEvent(self, event) -> None:
        self._pos_anim.stop()
        self._bar_anim.stop()
        super().hideEvent(event)

    def reposition(self) -> None:
        p = self.parentWidget()
        if p is None:
            return
        max_w = max(260, min(560, p.width() - 48))
        self.setMaximumWidth(max_w)
        self.adjustSize()
        x = max(16, (p.width() - self.width()) // 2)
        y = max(16, p.height() - self.height() - 22)
        self.move(x, y)

    def _trigger_action(self) -> None:
        cb = self._action_cb
        self.hide()
        if cb:
            cb()
