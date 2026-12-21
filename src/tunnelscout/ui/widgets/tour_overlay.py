"""Interactive full-window Spotlight Tour overlay with animated cutout, glowing ring, and popover."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QRect,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from tunnelscout.core.i18n import t
from tunnelscout.ui.motion import fade_in_widget, is_reduced_motion
from tunnelscout.ui.theme import ThemePalette
from tunnelscout.ui.widgets.controls import esc_amp


@dataclass
class TourStep:
    title_key: str
    body_key: str
    target_fn: Callable[[], QWidget | None]
    before_show: Callable[[], None] | None = None


class SpotlightTourOverlay(QWidget):
    """Dimmable spotlight tour overlay that highlights real live widgets and responds to clicks."""

    finished = Signal()

    def __init__(self, parent: QWidget, palette: ThemePalette) -> None:
        super().__init__(parent)
        self._palette = palette
        self._steps: list[TourStep] = []
        self._idx = 0
        self._spot_rect = QRectF(40, 40, 180, 60)
        self._pulse_phase = 0.0
        self._anim_start_rect = QRectF()
        self._anim_goal_rect = QRectF()
        self._rect_anim = QVariantAnimation(self)
        self._rect_anim.setDuration(240)
        self._rect_anim.setStartValue(0.0)
        self._rect_anim.setEndValue(1.0)
        self._rect_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._rect_anim.valueChanged.connect(self._on_rect_anim_tick)

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setVisible(False)
        parent.installEventFilter(self)

        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(40)
        self._pulse_timer.timeout.connect(self._tick_pulse)

        self._recompute_timer = QTimer(self)
        self._recompute_timer.setSingleShot(True)
        self._recompute_timer.setInterval(25)
        self._recompute_timer.timeout.connect(self._on_recompute_timer)
        self._pending_animate_spot = False

        # Popover card
        self._popover = QFrame(self)
        self._popover.setObjectName("TourPopover")
        self._popover.setFixedWidth(330)
        pop_lay = QVBoxLayout(self._popover)
        pop_lay.setContentsMargins(16, 14, 16, 14)
        pop_lay.setSpacing(8)

        top_r = QHBoxLayout()
        top_r.setSpacing(8)
        self._lbl_badge = QLabel("", self._popover)
        self._lbl_badge.setStyleSheet("font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 6px;")
        top_r.addWidget(self._lbl_badge)
        top_r.addStretch(1)
        self._dots_lay = QHBoxLayout()
        self._dots_lay.setSpacing(5)
        self._dots: list[QLabel] = []
        top_r.addLayout(self._dots_lay)
        pop_lay.addLayout(top_r)

        self._lbl_title = QLabel("", self._popover)
        self._lbl_title.setStyleSheet("font-size: 15px; font-weight: 700;")
        self._lbl_title.setWordWrap(True)
        pop_lay.addWidget(self._lbl_title)

        self._lbl_body = QLabel("", self._popover)
        self._lbl_body.setProperty("role", "secondary")
        self._lbl_body.setStyleSheet("font-size: 12.5px;")
        self._lbl_body.setWordWrap(True)
        pop_lay.addWidget(self._lbl_body)

        self._lbl_hint = QLabel(t("tour_interactive_hint"), self._popover)
        self._lbl_hint.setProperty("role", "muted")
        self._lbl_hint.setStyleSheet("font-size: 11px;")
        self._lbl_hint.setWordWrap(True)
        pop_lay.addWidget(self._lbl_hint)

        btn_r = QHBoxLayout()
        btn_r.setSpacing(6)
        self._btn_skip = QPushButton(esc_amp(t("tour_skip")), self._popover)
        self._btn_skip.setProperty("variant", "ghost")
        self._btn_skip.clicked.connect(self.stop)

        self._btn_back = QPushButton(esc_amp(t("welcome_back")), self._popover)
        self._btn_back.clicked.connect(self.prev_step)

        self._btn_next = QPushButton(esc_amp(t("welcome_next")), self._popover)
        self._btn_next.setProperty("variant", "primary")
        self._btn_next.clicked.connect(self.next_step)

        btn_r.addWidget(self._btn_skip)
        btn_r.addStretch(1)
        btn_r.addWidget(self._btn_back)
        btn_r.addWidget(self._btn_next)
        pop_lay.addLayout(btn_r)

        self.apply_palette(palette)

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self._popover.setStyleSheet(
            f"QFrame#TourPopover {{ background-color: {pal.CARD}; border: 1.5px solid {pal.ACCENT}; border-radius: 14px; }}"
        )
        self._lbl_badge.setStyleSheet(
            f"background-color: {pal.ACCENT_SOFT}; color: {pal.CHIP_TEXT}; "
            f"border: 1px solid {pal.ACCENT_LINE}; border-radius: 6px; padding: 2px 8px; font-size: 11px; font-weight: 700;"
        )
        self._update_dots()
        self.update()

    def set_steps(self, steps: list[TourStep]) -> None:
        self._steps = list(steps)
        while self._dots_lay.count():
            it = self._dots_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self._dots.clear()
        for _ in self._steps:
            d = QLabel("●", self._popover)
            d.setStyleSheet("font-size: 9px;")
            self._dots_lay.addWidget(d)
            self._dots.append(d)

    def start(self, steps: list[TourStep] | None = None) -> None:
        if steps is not None:
            self.set_steps(steps)
        if not self._steps:
            return
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
        self._idx = 0
        self.setVisible(True)
        self.raise_()
        self.setFocus()
        if not is_reduced_motion():
            self._pulse_timer.start()
        self._apply_step(animate_spot=False)
        fade_in_widget(self._popover, duration=180)

    def stop(self) -> None:
        self._pulse_timer.stop()
        self._recompute_timer.stop()
        self._rect_anim.stop()
        self.setVisible(False)
        self.finished.emit()

    def next_step(self) -> None:
        if self._idx + 1 >= len(self._steps):
            self.stop()
        else:
            self._idx += 1
            self._apply_step(animate_spot=True)

    def prev_step(self) -> None:
        if self._idx > 0:
            self._idx -= 1
            self._apply_step(animate_spot=True)

    def retranslate(self) -> None:
        self._lbl_hint.setText(t("tour_interactive_hint"))
        self._btn_skip.setText(esc_amp(t("tour_skip")))
        self._btn_back.setText(esc_amp(t("welcome_back")))
        if self.isVisible() and self._steps:
            self._refresh_texts()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize and self.isVisible():
            self.setGeometry(watched.rect())
            self._recompute_positions(animate=False)
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.stop()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Right, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.next_step()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Left:
            self.prev_step()
            event.accept()
            return
        super().keyPressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._steps:
            pos = event.position() if hasattr(event, "position") else QPoint(event.pos())
            # Clicking inside the spotlighted region advances the tour safely without firing destructive actions
            if self._spot_rect.contains(pos):
                self.next_step()
                return
        super().mouseReleaseEvent(event)

    def _tick_pulse(self) -> None:
        self._pulse_phase = (self._pulse_phase + 0.09) % 6.28318
        self.update()

    def _update_dots(self) -> None:
        p = self._palette
        for i, d in enumerate(self._dots):
            d.setStyleSheet(f"font-size: 9px; color: {p.ACCENT if i == self._idx else p.DIM};")

    def _refresh_texts(self) -> None:
        step = self._steps[self._idx]
        total = len(self._steps)
        self._lbl_badge.setText(t("tour_step_fmt", i=self._idx + 1, n=total))
        self._lbl_title.setText(t(step.title_key))
        self._lbl_body.setText(t(step.body_key))
        self._btn_back.setVisible(self._idx > 0)
        self._btn_next.setText(esc_amp(t("tour_done") if self._idx + 1 >= total else t("welcome_next")))
        self._update_dots()

    def _apply_step(self, *, animate_spot: bool) -> None:
        step = self._steps[self._idx]
        if step.before_show is not None:
            step.before_show()
        self._refresh_texts()
        self._pending_animate_spot = animate_spot
        self._recompute_timer.start()

    def _on_recompute_timer(self) -> None:
        if self.isVisible():
            self._recompute_positions(animate=self._pending_animate_spot)

    def _target_rect_in_overlay(self, target: QWidget | None) -> QRectF:
        parent = self.parentWidget()
        if target is None or parent is None or not target.isVisible() or not parent.isAncestorOf(target):
            return QRectF(self.width() * 0.5 - 120, 80, 240, 64)
        top_left = target.mapTo(parent, QPoint(0, 0)) - self.pos()
        x1 = max(6.0, float(top_left.x() - 4))
        y1 = max(6.0, float(top_left.y() - 4))
        x2 = min(float(self.width() - 6), float(top_left.x() + target.width() + 4))
        y2 = min(float(self.height() - 6), float(top_left.y() + target.height() + 4))
        return QRectF(x1, y1, max(24.0, x2 - x1), max(24.0, y2 - y1))

    def _on_rect_anim_tick(self, val) -> None:
        t_val = float(val)
        start = self._anim_start_rect
        goal = self._anim_goal_rect
        self._spot_rect = QRectF(
            start.x() + (goal.x() - start.x()) * t_val,
            start.y() + (goal.y() - start.y()) * t_val,
            start.width() + (goal.width() - start.width()) * t_val,
            start.height() + (goal.height() - start.height()) * t_val,
        )
        self.update()

    def _recompute_positions(self, *, animate: bool) -> None:
        if not self._steps:
            return
        target = self._steps[self._idx].target_fn()
        goal = self._target_rect_in_overlay(target)

        self._rect_anim.stop()
        if animate and not is_reduced_motion():
            self._anim_start_rect = QRectF(self._spot_rect)
            self._anim_goal_rect = goal
            self._rect_anim.start()
        else:
            self._spot_rect = goal
            self.update()

        self._place_popover(goal)

    def _place_popover(self, spot: QRectF) -> None:
        self._popover.adjustSize()
        pw, ph = self._popover.width(), self._popover.height()
        margin = 16
        gap = 16

        # Candidate placements: right, left, below, above
        candidates = [
            QPoint(int(spot.right() + gap), int(max(margin, min(spot.top(), self.height() - ph - margin)))),
            QPoint(int(spot.left() - pw - gap), int(max(margin, min(spot.top(), self.height() - ph - margin)))),
            QPoint(int(max(margin, min(spot.center().x() - pw / 2, self.width() - pw - margin))), int(spot.bottom() + gap)),
            QPoint(int(max(margin, min(spot.center().x() - pw / 2, self.width() - pw - margin))), int(spot.top() - ph - gap)),
        ]
        chosen = None
        bounds = QRect(margin, margin, max(1, self.width() - 2 * margin), max(1, self.height() - 2 * margin))
        for pt in candidates:
            cand_rect = QRect(pt.x(), pt.y(), pw, ph)
            if bounds.contains(cand_rect):
                chosen = pt
                break
        if chosen is None:
            chosen = QPoint(
                max(margin, min(int(spot.center().x() - pw / 2), self.width() - pw - margin)),
                max(margin, min(int(spot.bottom() + gap), self.height() - ph - margin)),
            )
        self._popover.move(chosen)
        self._popover.raise_()

    def paintEvent(self, _event) -> None:
        import math

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Dim backdrop with smooth rounded spotlight cutout
        outer = QPainterPath()
        outer.setFillRule(Qt.FillRule.OddEvenFill)
        outer.addRect(QRectF(self.rect()))
        outer.addRoundedRect(self._spot_rect, 12.0, 12.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 172 if self._palette.is_dark else 122))
        painter.drawPath(outer)

        # Animated glowing accent ring around spotlighted widget
        p = self._palette
        pulse = 0.5 + 0.5 * math.sin(self._pulse_phase) if not is_reduced_motion() else 0.7
        halo = QColor(p.ACCENT)
        halo.setAlpha(int(55 + 75 * pulse))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(halo, 5.0))
        painter.drawRoundedRect(self._spot_rect.adjusted(-2, -2, 2, 2), 14.0, 14.0)

        painter.setPen(QPen(QColor(p.ACCENT), 2.0))
        painter.drawRoundedRect(self._spot_rect, 12.0, 12.0)
        painter.end()
