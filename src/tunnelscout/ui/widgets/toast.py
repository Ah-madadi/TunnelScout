"""Animated non-blocking toast notification pill respecting Reduced Motion."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QPoint, QPropertyAnimation, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from tunnelscout.ui.motion import fade_in_widget, is_reduced_motion
from tunnelscout.ui.theme import ThemePalette


class ToastOverlay(QFrame):
    """Floating bottom-center notification pill with slide-up + fade entrance."""

    def __init__(self, parent: QWidget, palette: ThemePalette) -> None:
        super().__init__(parent)
        self._palette = palette
        self._action_cb: Callable[[], None] | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

        self.setObjectName("ToastOverlay")
        self.setVisible(False)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 9, 14, 9)
        lay.setSpacing(10)

        self._dot = QLabel("●", self)
        self._dot.setStyleSheet("font-size: 9px;")
        self._lbl = QLabel(self)
        self._lbl.setWordWrap(True)
        self._btn_action = QPushButton(self)
        self._btn_action.setVisible(False)
        self._btn_action.clicked.connect(self._trigger_action)
        lay.addWidget(self._dot, 0)
        lay.addWidget(self._lbl, 1)
        lay.addWidget(self._btn_action, 0)
        self.apply_palette(palette)

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self._style_kind("info")

    def _style_kind(self, kind: str) -> None:
        p = self._palette
        bg, fg, border, dot = {
            "success": (p.GOOD_SOFT, p.GOOD_TEXT, p.GOOD_LINE, p.GOOD),
            "warn": (p.WARN_SOFT, p.WARN_TEXT, p.WARN, p.WARN),
            "error": (p.BAD_SOFT, p.BAD_TEXT, p.BAD_LINE, p.BAD),
        }.get(kind, (p.CARD, p.TEXT, p.BORDER_2, p.ACCENT))
        self.setStyleSheet(
            f"QFrame#ToastOverlay {{ background-color: {bg}; border: 1px solid {border}; border-radius: 11px; }}"
        )
        self._dot.setStyleSheet(f"color: {dot}; font-size: 9px;")
        self._lbl.setStyleSheet(f"color: {fg}; font-weight: 600;")

    def show_toast(
        self,
        message: str,
        kind: str = "info",
        ms: int = 4000,
        action_text: str | None = None,
        action_cb: Callable[[], None] | None = None,
    ) -> None:
        self._timer.stop()
        self._style_kind(kind)
        self._lbl.setText(message)
        self._lbl.setAccessibleName(message)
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
            pos_anim = QPropertyAnimation(self, b"pos", self)
            pos_anim.setDuration(190)
            pos_anim.setStartValue(start_pos)
            pos_anim.setEndValue(end_pos)
            pos_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            pos_anim.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
            fade_in_widget(self, duration=170)

        if ms > 0:
            self._timer.start(ms)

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
