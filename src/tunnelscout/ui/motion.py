"""Shared Qt6 motion & color-interpolation helpers respecting Reduced Motion."""

from __future__ import annotations

import os
from typing import Callable

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QPropertyAnimation, QVariantAnimation
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractScrollArea, QGraphicsOpacityEffect, QWidget

_REDUCED_MOTION = False


def set_reduced_motion(enabled: bool) -> None:
    global _REDUCED_MOTION
    _REDUCED_MOTION = bool(enabled)


def is_reduced_motion() -> bool:
    return _REDUCED_MOTION or bool(os.environ.get("PYTEST_CURRENT_TEST"))


def lerp_color(c1: QColor, c2: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, float(t)))
    return QColor(
        round(c1.red() + (c2.red() - c1.red()) * t),
        round(c1.green() + (c2.green() - c1.green()) * t),
        round(c1.blue() + (c2.blue() - c1.blue()) * t),
        round(c1.alpha() + (c2.alpha() - c1.alpha()) * t),
    )


def fade_in_widget(
    widget: QWidget,
    *,
    duration: int = 180,
    on_finished: Callable[[], None] | None = None,
) -> QPropertyAnimation | None:
    """Smoothly fade a widget in, skipping QAbstractScrollArea trees to avoid Qt6 viewport blackouts."""
    has_scroll = isinstance(widget, QAbstractScrollArea) or bool(widget.findChildren(QAbstractScrollArea))
    if has_scroll or is_reduced_motion() or duration <= 0 or not widget.isVisible():
        widget.setGraphicsEffect(None)  # type: ignore[arg-type]
        if on_finished:
            on_finished()
        return None

    eff = QGraphicsOpacityEffect(widget)
    eff.setOpacity(0.0)
    widget.setGraphicsEffect(eff)

    anim = QPropertyAnimation(eff, b"opacity", widget)
    anim.setDuration(duration)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _cleanup() -> None:
        if widget.graphicsEffect() is eff:
            widget.setGraphicsEffect(None)  # type: ignore[arg-type]
        if on_finished:
            on_finished()

    anim.finished.connect(_cleanup)
    anim.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
    return anim


def animate_float(
    parent: QWidget,
    start: float,
    end: float,
    on_value: Callable[[float], None],
    *,
    duration: int = 180,
    easing: QEasingCurve.Type = QEasingCurve.Type.OutCubic,
    on_finished: Callable[[], None] | None = None,
) -> QVariantAnimation | None:
    if is_reduced_motion() or duration <= 0:
        on_value(end)
        if on_finished:
            on_finished()
        return None

    anim = QVariantAnimation(parent)
    anim.setDuration(duration)
    anim.setStartValue(float(start))
    anim.setEndValue(float(end))
    anim.setEasingCurve(easing)
    anim.valueChanged.connect(lambda v: on_value(float(v)))
    if on_finished:
        anim.finished.connect(on_finished)
    anim.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
    return anim
