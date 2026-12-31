"""Signature constant-height Hero card with smoky flag backdrop, 5 live states, and tabular KPI strip."""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from tunnelscout.core.i18n import ltr, num, t
from tunnelscout.ui.motion import is_reduced_motion
from tunnelscout.ui.resources import render_hero_flag, small_flag_icon
from tunnelscout.ui.theme import ThemePalette
from tunnelscout.ui.widgets.controls import ActionButton, esc_amp

PHASE_KEYS = ("phase_disconnect", "phase_connect", "phase_settle", "phase_ping", "phase_speed")


class _PhasePill(QWidget):
    """Single custom-painted stage pill with status marker and live shimmer sweep when active."""

    def __init__(self, key: str, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._key = key
        self._palette = palette
        self._state = "idle"
        self._secs: float | None = None
        self._custom: str | None = None
        self._shimmer = 0.0
        self.setFixedHeight(28)
        self.setAccessibleName(t(key))

    def set_data(self, state: str, secs: float | None, custom: str | None) -> None:
        self._state = state
        self._secs = secs
        self._custom = custom
        self.update()

    def set_shimmer(self, phase: float) -> None:
        if self._state == "active":
            self._shimmer = phase
            self.update()

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self.update()

    def _label_text(self) -> str:
        base = t(self._key)
        if self._state == "done":
            if self._custom:
                return f"✓ {base} · {self._custom}"
            if self._secs is not None:
                return f"✓ {base} · {self._secs:.1f}s"
            return f"✓ {base}"
        if self._state == "active":
            return f"● {base} · {self._custom}" if self._custom else f"● {base}"
        if self._state == "fail":
            return f"✕ {base} · {self._custom}" if self._custom else f"✕ {base}"
        return f"{base} · {self._custom}" if self._custom else base

    def paintEvent(self, _event) -> None:
        p = self._palette
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        if self._state == "active":
            bg, fg, bd = QColor(p.ACCENT_SOFT), QColor(p.CHIP_TEXT), QColor(p.ACCENT)
        elif self._state == "done":
            bg, fg, bd = QColor(p.GOOD_SOFT), QColor(p.GOOD_TEXT), QColor(p.GOOD_LINE)
        elif self._state == "fail":
            bg, fg, bd = QColor(p.BAD_SOFT), QColor(p.BAD_TEXT), QColor(p.BAD_LINE)
        elif self._state == "skip":
            bg, fg, bd = QColor(p.DEEP), QColor(p.DIM), QColor(p.BORDER)
        else:
            bg, fg, bd = QColor(p.DEEP), QColor(p.MUTED), QColor(p.BORDER)

        painter.setPen(QPen(bd, 1.25 if self._state == "active" else 1.0))
        painter.setBrush(bg)
        painter.drawRoundedRect(r, 8.5, 8.5)

        if self._state == "active" and not is_reduced_motion():
            sx = -0.35 + self._shimmer * 1.7
            grad = QLinearGradient(r.width() * sx, 0, r.width() * (sx + 0.35), 0)
            glow = QColor(p.ACCENT)
            glow.setAlpha(0)
            peak = QColor(p.ACCENT)
            peak.setAlpha(55)
            grad.setColorAt(0.0, glow)
            grad.setColorAt(0.5, peak)
            grad.setColorAt(1.0, glow)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(grad)
            painter.drawRoundedRect(r.adjusted(1, 1, -1, -1), 7.5, 7.5)

        painter.setPen(fg)
        f = self.font()
        f.setPointSize(max(8, f.pointSize() - 1))
        f.setBold(self._state in ("active", "done"))
        painter.setFont(f)
        painter.drawText(r, Qt.AlignmentFlag.AlignCenter, self._label_text())
        painter.end()


class PhaseProgressBar(QWidget):
    """Animated 5-stage visual progress bar (Disconnect · Connect · Settle · Ping · Speed)."""

    def __init__(self, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._shimmer_t = 0.0

        self._tick = QTimer(self)
        self._tick.setInterval(36)
        self._tick.timeout.connect(self._step_shimmer)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self._pills: list[_PhasePill] = []
        for key in PHASE_KEYS:
            pill = _PhasePill(key, palette, self)
            lay.addWidget(pill, 1)
            self._pills.append(pill)

    def _step_shimmer(self) -> None:
        self._shimmer_t = (self._shimmer_t + 0.032) % 1.0
        for p in self._pills:
            p.set_shimmer(self._shimmer_t)

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        for p in self._pills:
            p.apply_palette(pal)

    def set_speed_visible(self, visible: bool) -> None:
        self._pills[4].setVisible(bool(visible))

    def reset(self) -> None:
        self._tick.stop()
        for p in self._pills:
            p.set_data("idle", None, None)

    def set_phase(self, idx: int, state: str, secs: float | None = None, label_text: str | None = None) -> None:
        if 0 <= idx < 5:
            self._pills[idx].set_data(state, secs, label_text)
            any_active = any(p._state == "active" for p in self._pills)
            if any_active and not is_reduced_motion():
                if not self._tick.isActive():
                    self._tick.start()
            else:
                self._tick.stop()

    def sync_motion_state(self) -> None:
        any_active = any(p._state == "active" for p in self._pills)
        if any_active and not is_reduced_motion():
            if not self._tick.isActive():
                self._tick.start()
        else:
            self._tick.stop()
        for p in self._pills:
            p.update()

    def retranslate(self) -> None:
        for p in self._pills:
            p.update()


class HeroStatusCard(QFrame):
    """Constant-height (148px) 5-state Hero card with smoky flag backdrop and tabular KPI strip."""

    connectRequested = Signal(object)
    disconnectRequested = Signal()
    stopRequested = Signal()
    starToggled = Signal(object)
    switchFasterRequested = Signal()
    quickFindRequested = Signal()
    smartProbeRequested = Signal()

    HERO_HEIGHT = 148

    def __init__(self, assets_dir: Path, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._assets_dir = assets_dir
        self._palette = palette
        self._mode = "idle"  # "idle" | "best" | "connecting" | "disconnecting" | "scouting" | "connected"
        self._route: dict[str, Any] | None = None
        self._connected_route: dict[str, Any] | None = None
        self._country_code = ""
        self._is_starred = False
        self._has_faster = False
        self._running = False
        self._speed_visible = True
        self._pulse_phase = 0.0
        self._compact_hero = False
        self._cached_flag: tuple[tuple[str, int, int, bool], QPixmap] | None = None
        self._live_started_ts = 0.0
        self._live_timeout_s = 25
        self._live_idx = 0
        self._live_total = 0
        self._live_eta_s: float | None = None
        self._live_avg_s: float | None = None

        self.setObjectName("HeroCard")
        self.setFixedHeight(self.HERO_HEIGHT)

        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(45)
        self._pulse_timer.timeout.connect(self._tick_pulse)

        self._live_timer = QTimer(self)
        self._live_timer.setInterval(250)
        self._live_timer.timeout.connect(self._refresh_live_elapsed)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 13, 20, 11)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(16)

        # Left side: Status pill badge + primary title + flag/country/route subline
        left = QVBoxLayout()
        left.setSpacing(4)

        cap_row = QHBoxLayout()
        cap_row.setContentsMargins(0, 0, 0, 0)
        self._status_pill = QFrame(self)
        self._status_pill.setObjectName("HeroStatusBadge")
        sp_lay = QHBoxLayout(self._status_pill)
        sp_lay.setContentsMargins(9, 2, 10, 2)
        sp_lay.setSpacing(6)
        self._lbl_dot = QLabel("○", self._status_pill)
        self._lbl_dot.setStyleSheet("font-size: 9px; border: none; background: transparent;")
        self._lbl_caption = QLabel(t("cap_disconnected_ready"), self._status_pill)
        self._lbl_caption.setStyleSheet("font-size: 11px; font-weight: 600; border: none; background: transparent;")
        sp_lay.addWidget(self._lbl_dot)
        sp_lay.addWidget(self._lbl_caption)
        cap_row.addWidget(self._status_pill, 0)
        cap_row.addStretch(1)

        self._lbl_title = QLabel(t("press_start"), self)
        self._lbl_title.setStyleSheet("font-size: 20px; font-weight: 700;")
        self._lbl_title.setMinimumWidth(140)
        self._lbl_title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        sub_row = QHBoxLayout()
        sub_row.setSpacing(8)
        self._lbl_flag_small = QLabel(self)
        self._lbl_flag_small.setVisible(False)
        self._lbl_country = QLabel(t("hero_idle_sub"), self)
        self._lbl_country.setProperty("role", "secondary")
        self._lbl_country.setWordWrap(False)
        self._lbl_country.setMinimumWidth(0)
        self._lbl_route_pill = QLabel("", self)
        self._lbl_route_pill.setProperty("mono", "true")
        self._lbl_route_pill.setVisible(False)
        sub_row.addWidget(self._lbl_flag_small)
        sub_row.addWidget(self._lbl_country)
        sub_row.addWidget(self._lbl_route_pill)
        sub_row.addStretch(1)

        left.addLayout(cap_row)
        left.addWidget(self._lbl_title)
        left.addLayout(sub_row)
        top.addLayout(left, 1)

        # Middle-Right: Unified borderless tabular telemetry strip
        self._metrics_widget = QFrame(self)
        self._metrics_widget.setObjectName("HeroMetricsStrip")
        self._metrics_widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        m_lay = QHBoxLayout(self._metrics_widget)
        m_lay.setContentsMargins(14, 8, 14, 8)
        m_lay.setSpacing(12)
        self._metric_cols: dict[str, QWidget] = {}
        self._metric_labels: dict[str, tuple[QLabel, QLabel]] = {}
        self._metric_dividers: list[QFrame] = []
        mkeys = ("ping", "loss", "connect_time", "col_speed")
        for idx, mkey in enumerate(mkeys):
            if idx > 0:
                div = QFrame(self._metrics_widget)
                div.setObjectName("HeroMetricDivider")
                div.setFrameShape(QFrame.Shape.VLine)
                div.setFixedWidth(1)
                m_lay.addWidget(div)
                self._metric_dividers.append(div)

            col_w = QWidget(self._metrics_widget)
            mc = QVBoxLayout(col_w)
            mc.setContentsMargins(2, 0, 2, 0)
            mc.setSpacing(2)
            lk = QLabel(t(mkey), col_w)
            lk.setProperty("role", "muted")
            lk.setStyleSheet("font-size: 10.5px; font-weight: 600; border: none; background: transparent;")
            lv = QLabel("—", col_w)
            lv.setProperty("mono", "true")
            lv.setStyleSheet("font-size: 15.5px; font-weight: 700; border: none; background: transparent;")
            mc.addWidget(lk)
            mc.addWidget(lv)
            m_lay.addWidget(col_w)
            self._metric_cols[mkey] = col_w
            self._metric_labels[mkey] = (lk, lv)
        self._metrics_widget.setVisible(False)
        top.addWidget(self._metrics_widget, 0, Qt.AlignmentFlag.AlignVCenter)

        # Live connecting / testing / disconnecting telemetry strip (same visual language as HeroMetricsStrip)
        self._live_metrics_widget = QFrame(self)
        self._live_metrics_widget.setObjectName("HeroLiveStrip")
        self._live_metrics_widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        lm_lay = QHBoxLayout(self._live_metrics_widget)
        lm_lay.setContentsMargins(14, 8, 14, 8)
        lm_lay.setSpacing(12)
        self._live_cols: dict[str, QWidget] = {}
        self._live_labels: dict[str, tuple[QLabel, QLabel]] = {}
        self._live_dividers: dict[str, QFrame] = {}
        for idx, lkey in enumerate(("elapsed", "mid", "right")):
            if idx > 0:
                div = QFrame(self._live_metrics_widget)
                div.setObjectName("HeroLiveDivider")
                div.setFrameShape(QFrame.Shape.VLine)
                div.setFixedWidth(1)
                lm_lay.addWidget(div)
                self._live_dividers[lkey] = div
            col_w = QWidget(self._live_metrics_widget)
            mc = QVBoxLayout(col_w)
            mc.setContentsMargins(2, 0, 2, 0)
            mc.setSpacing(2)
            lk = QLabel("", col_w)
            lk.setProperty("role", "muted")
            lk.setStyleSheet("font-size: 10.5px; font-weight: 600; border: none; background: transparent;")
            lv = QLabel("—", col_w)
            lv.setProperty("mono", "true")
            lv.setStyleSheet("font-size: 15.5px; font-weight: 700; border: none; background: transparent;")
            mc.addWidget(lk)
            mc.addWidget(lv)
            lm_lay.addWidget(col_w)
            self._live_cols[lkey] = col_w
            self._live_labels[lkey] = (lk, lv)
        self._live_metrics_widget.setVisible(False)
        top.addWidget(self._live_metrics_widget, 0, Qt.AlignmentFlag.AlignVCenter)

        # Idle quick-launch actions (optically centered ActionButtons)
        self._idle_actions = QWidget(self)
        ia_lay = QHBoxLayout(self._idle_actions)
        ia_lay.setContentsMargins(0, 0, 0, 0)
        ia_lay.setSpacing(8)
        self._btn_hero_qf = ActionButton(esc_amp(t("quick_find")), "zap", palette.GOOD_TEXT, 14, self._idle_actions)
        self._btn_hero_qf.setProperty("variant", "good")
        self._btn_hero_qf.setFixedHeight(34)
        self._btn_hero_qf.clicked.connect(self.quickFindRequested.emit)
        self._btn_hero_probe = ActionButton(esc_amp(t("smart_probe")), "target", palette.TEXT_2, 14, self._idle_actions)
        self._btn_hero_probe.setFixedHeight(34)
        self._btn_hero_probe.clicked.connect(self.smartProbeRequested.emit)
        ia_lay.addWidget(self._btn_hero_qf)
        ia_lay.addWidget(self._btn_hero_probe)
        top.addWidget(self._idle_actions, 0, Qt.AlignmentFlag.AlignVCenter)

        # Active / Connected / Running action cluster
        btn_col = QHBoxLayout()
        btn_col.setSpacing(8)
        self._btn_connect = ActionButton(esc_amp(t("connect_btn")), "play", palette.ON_ACCENT, 14, self)
        self._btn_connect.setProperty("variant", "primary")
        self._btn_connect.setFixedHeight(34)
        self._btn_connect.setVisible(False)
        self._btn_connect.clicked.connect(self._on_connect)

        self._btn_disconnect_hero = ActionButton(esc_amp(t("disconnect")), "power", palette.BAD_TEXT, 14, self)
        self._btn_disconnect_hero.setProperty("variant", "danger")
        self._btn_disconnect_hero.setFixedHeight(34)
        self._btn_disconnect_hero.setVisible(False)
        self._btn_disconnect_hero.clicked.connect(self.disconnectRequested.emit)

        self._btn_faster = ActionButton(esc_amp(t("next_faster")), "zap", palette.TEXT_2, 14, self)
        self._btn_faster.setFixedHeight(34)
        self._btn_faster.setToolTip(t("next_faster_tip"))
        self._btn_faster.setVisible(False)
        self._btn_faster.clicked.connect(self.switchFasterRequested.emit)

        self._btn_star = ActionButton(esc_amp(t("star_btn")), "star", palette.TEXT_2, 14, self)
        self._btn_star.setFixedHeight(34)
        self._btn_star.setVisible(False)
        self._btn_star.clicked.connect(self._on_star)

        for b in (
            self._btn_connect,
            self._btn_disconnect_hero,
            self._btn_faster,
            self._btn_star,
        ):
            btn_col.addWidget(b)
        top.addLayout(btn_col, 0)
        root.addLayout(top, 1)

        # Constant-height 34px bottom slot: Page 0 = calm hint footer, Page 1 = live stage pipeline
        self._bottom_stack = QStackedWidget(self)
        self._bottom_stack.setFixedHeight(34)

        footer_page = QWidget(self._bottom_stack)
        fp_lay = QVBoxLayout(footer_page)
        fp_lay.setContentsMargins(0, 0, 0, 0)
        fp_lay.setSpacing(5)
        self._footer_line = QFrame(footer_page)
        self._footer_line.setFixedHeight(1)
        self._lbl_footer_hint = QLabel(t("hero_footer_idle"), footer_page)
        self._lbl_footer_hint.setStyleSheet("font-size: 11.5px; border: none; background: transparent;")
        fp_lay.addWidget(self._footer_line)
        fp_lay.addWidget(self._lbl_footer_hint)
        fp_lay.addStretch(1)
        self._bottom_stack.addWidget(footer_page)

        stage_page = QWidget(self._bottom_stack)
        st_lay = QVBoxLayout(stage_page)
        st_lay.setContentsMargins(0, 0, 0, 0)
        st_lay.setSpacing(3)
        self._progress = QProgressBar(stage_page)
        self._progress.setFixedHeight(4)
        self._progress.setTextVisible(False)
        self._progress.setVisible(False)
        self.phase_bar = PhaseProgressBar(palette, stage_page)
        st_lay.addWidget(self._progress)
        st_lay.addWidget(self.phase_bar)
        self._bottom_stack.addWidget(stage_page)

        root.addWidget(self._bottom_stack, 0)

        self._sync_star_button_width()
        self.apply_palette(palette)

    def _sync_star_button_width(self) -> None:
        if self._compact_hero:
            self._btn_star.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            self._btn_star.set_reserved_texts(())
            self._btn_star.setText("")
            self._btn_star.setFixedWidth(36)
        else:
            self._btn_star.setMinimumWidth(0)
            self._btn_star.setMaximumWidth(16777215)
            self._btn_star.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            self._btn_star.set_reserved_texts((t("star_btn"), t("starred_btn")))
            self._btn_star.setText(esc_amp(t("starred_btn") if self._is_starred else t("star_btn")))
        self._btn_star.setToolTip(t("starred_btn") if self._is_starred else t("star_btn"))

    def _sync_compact_hero(self) -> None:
        compact = self.width() > 0 and self.width() < 890
        if compact == self._compact_hero:
            return
        self._compact_hero = compact
        self._lbl_title.setStyleSheet(f"font-size: {'16.5px' if compact else '20px'}; font-weight: 700;")
        if self._metrics_widget.layout() is not None:
            m = (10, 6, 10, 6) if compact else (14, 8, 14, 8)
            self._metrics_widget.layout().setContentsMargins(*m)
            self._metrics_widget.layout().setSpacing(8 if compact else 12)
        if self._metrics_widget.isVisible():
            self._metrics_widget.setMinimumWidth(0)
            self._metrics_widget.adjustSize()
            self._metrics_widget.setMinimumWidth(self._metrics_widget.sizeHint().width())
        if compact:
            self._btn_faster.set_reserved_texts(())
            self._btn_faster.setText("")
            self._btn_faster.setFixedWidth(36)
        else:
            self._btn_faster.setMinimumWidth(0)
            self._btn_faster.setMaximumWidth(16777215)
            self._btn_faster.setText(esc_amp(t("next_faster")))
        self._btn_faster.setToolTip(t("next_faster_tip"))
        self._sync_star_button_width()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_compact_hero()

    def sync_motion_state(self) -> None:
        self._sync_pulse()
        self.phase_bar.sync_motion_state()
        self.update()

    def _tick_pulse(self) -> None:
        self._pulse_phase = (self._pulse_phase + 0.12) % 6.28318
        self.update()

    def _sync_pulse(self) -> None:
        active = self._mode in ("connecting", "disconnecting", "scouting")
        want = active and not is_reduced_motion()
        if want and not self._pulse_timer.isActive():
            self._pulse_timer.start()
        elif not want and self._pulse_timer.isActive():
            self._pulse_timer.stop()
        if active and not self._live_timer.isActive():
            self._live_timer.start()
        elif not active and self._live_timer.isActive():
            self._live_timer.stop()

    @staticmethod
    def _format_eta(seconds: float | None) -> str:
        if seconds is None or seconds < 0:
            return "—"
        secs = int(round(seconds))
        if secs < 60:
            return f"~{num(secs)}s"
        mins, rem = divmod(secs, 60)
        if mins < 60:
            return f"~{num(mins)}m {num(rem)}s" if rem and mins < 10 else f"~{num(mins)}m"
        hrs, rmins = divmod(mins, 60)
        return f"~{num(hrs)}h {num(rmins)}m"

    def _refresh_live_elapsed(self, elapsed_override: float | None = None) -> None:
        if self._mode not in ("connecting", "disconnecting", "scouting"):
            return
        p = self._palette
        if elapsed_override is not None:
            elapsed = max(0.0, float(elapsed_override))
        else:
            elapsed = max(0.0, time.monotonic() - self._live_started_ts) if self._live_started_ts > 0 else 0.0
        lk, lv = self._live_labels["elapsed"]
        lk.setText(t("hero_elapsed"))
        if self._mode == "disconnecting":
            lv.setText(ltr(f"{elapsed:.1f}s"))
            col = p.WARN_TEXT
        else:
            tout = max(1, int(self._live_timeout_s or 25))
            shown = min(int(elapsed), tout)
            lv.setText(ltr(f"{num(shown)}s / {num(tout)}s"))
            ratio = elapsed / tout
            col = p.BAD if ratio >= 0.9 else (p.WARN if ratio >= 0.7 else p.TEXT)
        lv.setStyleSheet(f"font-size: 15.5px; font-weight: 700; color: {col}; border: none; background: transparent;")
        self._live_metrics_widget.setMinimumWidth(0)
        self._live_metrics_widget.adjustSize()

    def _populate_live_strip(self) -> None:
        p = self._palette
        self._refresh_live_elapsed()
        if self._mode == "connecting":
            route = self._route or {}
            ping_val = route.get("ping")
            spd_val = route.get("speed_mbps")
            has_ping = ping_val is not None
            has_spd = spd_val is not None and self._speed_visible
            self._live_cols["mid"].setVisible(has_ping)
            self._live_dividers["mid"].setVisible(has_ping)
            if has_ping:
                lk, lv = self._live_labels["mid"]
                lk.setText(t("hero_last_ping"))
                lv.setText(ltr(f"{num(round(float(ping_val)))} {t('ms')}"))
                pc = p.GOOD if float(ping_val) < 400 else p.WARN
                lv.setStyleSheet(f"font-size: 15.5px; font-weight: 700; color: {pc}; border: none; background: transparent;")
            self._live_cols["right"].setVisible(has_spd)
            self._live_dividers["right"].setVisible(has_spd)
            self._live_cols["right"].setToolTip("")
            if has_spd:
                lk, lv = self._live_labels["right"]
                lk.setText(t("hero_last_speed"))
                lv.setText(f"{float(spd_val):.1f} {t('mbps')}")
                sc = p.GOOD if float(spd_val) >= 1.0 else (p.BAD if float(spd_val) < 0.5 else p.TEXT)
                lv.setStyleSheet(f"font-size: 15.5px; font-weight: 700; color: {sc}; border: none; background: transparent;")
        elif self._mode == "scouting":
            self._live_cols["mid"].setVisible(False)
            self._live_dividers["mid"].setVisible(False)
            self._live_cols["right"].setVisible(True)
            self._live_dividers["right"].setVisible(True)
            rk, rv = self._live_labels["right"]
            rk.setText(t("hero_eta"))
            rv.setText(ltr(self._format_eta(self._live_eta_s)))
            tip = t("hero_eta_tip", s=num(round(self._live_avg_s, 1))) if self._live_avg_s is not None else ""
            self._live_cols["right"].setToolTip(tip)
            rv.setStyleSheet(
                f"font-size: 15.5px; font-weight: 700; color: {p.TEXT_2 if self._live_eta_s is not None else p.MUTED}; "
                "border: none; background: transparent;"
            )
        else:
            self._live_cols["mid"].setVisible(False)
            self._live_dividers["mid"].setVisible(False)
            self._live_cols["right"].setVisible(False)
            self._live_dividers["right"].setVisible(False)
        self._live_metrics_widget.setMinimumWidth(0)
        self._live_metrics_widget.setVisible(True)
        self._live_metrics_widget.adjustSize()

    def set_speed_visible(self, visible: bool) -> None:
        self._speed_visible = bool(visible)
        self._metric_cols["col_speed"].setVisible(self._speed_visible)
        if len(self._metric_dividers) >= 3:
            self._metric_dividers[2].setVisible(self._speed_visible)
        self.phase_bar.set_speed_visible(self._speed_visible)

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self._cached_flag = None
        self.phase_bar.apply_palette(pal)
        self._lbl_route_pill.setStyleSheet(
            f"background-color: {pal.DEEP}; color: {pal.CHIP_TEXT}; border: 1px solid {pal.BORDER_2}; "
            f"border-radius: 7px; padding: 2px 9px; font-weight: 600; font-size: 11px;"
        )
        for div in self._metric_dividers:
            div.setStyleSheet(f"background-color: {pal.BORDER}; border: none;")
        for div in self._live_dividers.values():
            div.setStyleSheet(f"background-color: {pal.BORDER}; border: none;")
        self._btn_hero_qf.set_vector_icon("zap", pal.GOOD_TEXT, 14)
        self._btn_hero_probe.set_vector_icon("target", pal.TEXT_2, 14)
        self._btn_connect.set_vector_icon("play", pal.ON_ACCENT, 14)
        self._btn_disconnect_hero.set_vector_icon("power", pal.BAD_TEXT, 14)
        self._btn_faster.set_vector_icon("zap", pal.TEXT_2, 14)
        self._refresh_star_icon()
        self._refresh_metric_colors()
        self._refresh_mode_chrome()
        self.update()

    def _refresh_metric_colors(self) -> None:
        target = self._route
        if target is None:
            return
        p = self._palette
        ping_val = target.get("ping")
        loss_val = target.get("loss")
        dur_val = target.get("duration")
        spd_val = target.get("speed_mbps")

        ping_col = p.GOOD if (ping_val is not None and float(ping_val) < 400) else (p.WARN if ping_val is not None else p.MUTED)
        self._metric_labels["ping"][1].setStyleSheet(
            f"font-size: 15.5px; font-weight: 700; color: {ping_col}; border: none; background: transparent;"
        )
        loss_col = p.WARN if (loss_val is not None and float(loss_val) > 0) else (p.TEXT if loss_val is not None else p.MUTED)
        self._metric_labels["loss"][1].setStyleSheet(
            f"font-size: 15.5px; font-weight: 700; color: {loss_col}; border: none; background: transparent;"
        )
        self._metric_labels["connect_time"][1].setStyleSheet(
            f"font-size: 15.5px; font-weight: 700; color: {p.TEXT if dur_val else p.MUTED}; border: none; background: transparent;"
        )
        spd_col = p.GOOD if (spd_val is not None and float(spd_val) >= 1.0) else (p.BAD if (spd_val is not None and float(spd_val) < 0.5) else p.MUTED)
        self._metric_labels["col_speed"][1].setStyleSheet(
            f"font-size: 15.5px; font-weight: 700; color: {spd_col}; border: none; background: transparent;"
        )

    def _refresh_star_icon(self) -> None:
        p = self._palette
        iname = "star_filled" if self._is_starred else "star"
        col = p.WARN if self._is_starred else p.TEXT_2
        self._btn_star.set_vector_icon(iname, col, 14)

    def _refresh_mode_chrome(self) -> None:
        p = self._palette
        if self._mode == "connected":
            pill_bg, pill_bd, dot_ch, dot_col, cap_col = p.GOOD_SOFT, p.GOOD_LINE, "●", p.GOOD, p.GOOD_TEXT
            foot_line, foot_fg = p.GOOD_LINE, p.GOOD_TEXT
        elif self._mode == "connecting":
            pill_bg, pill_bd, dot_ch, dot_col, cap_col = p.ACCENT_SOFT, p.ACCENT, "●", p.ACCENT, p.CHIP_TEXT
            foot_line, foot_fg = p.BORDER, p.MUTED
        elif self._mode == "disconnecting":
            pill_bg, pill_bd, dot_ch, dot_col, cap_col = p.WARN_SOFT, p.WARN, "●", p.WARN, p.WARN_TEXT
            foot_line, foot_fg = p.BORDER, p.MUTED
        elif self._mode == "scouting":
            pill_bg, pill_bd, dot_ch, dot_col, cap_col = p.ACCENT_SOFT, p.ACCENT_LINE, "●", p.ACCENT, p.CHIP_TEXT
            foot_line, foot_fg = p.BORDER, p.MUTED
        elif self._mode == "best":
            pill_bg, pill_bd, dot_ch, dot_col, cap_col = p.DEEP, p.BORDER_2, "○", p.ACCENT, p.TEXT_2
            foot_line, foot_fg = p.BORDER, p.MUTED
        else:
            pill_bg, pill_bd, dot_ch, dot_col, cap_col = p.DEEP, p.BORDER, "○", p.MUTED, p.MUTED
            foot_line, foot_fg = p.BORDER, p.MUTED

        self._status_pill.setStyleSheet(
            f"QFrame#HeroStatusBadge {{ background-color: {pill_bg}; border: 1px solid {pill_bd}; border-radius: 9px; }}"
        )
        self._lbl_dot.setText(dot_ch)
        self._lbl_dot.setStyleSheet(f"font-size: 9px; color: {dot_col}; border: none; background: transparent;")
        self._lbl_caption.setStyleSheet(
            f"font-size: 11px; font-weight: 600; color: {cap_col}; border: none; background: transparent;"
        )
        self._footer_line.setStyleSheet(f"background-color: {foot_line}; border: none;")
        self._lbl_footer_hint.setStyleSheet(
            f"font-size: 11.5px; color: {foot_fg}; border: none; background: transparent;"
        )

        strip_bd = p.GOOD_LINE if self._mode == "connected" else p.BORDER_2
        self._metrics_widget.setStyleSheet(
            f"QFrame#HeroMetricsStrip {{ background-color: {p.DEEP}; border: 1px solid {strip_bd}; border-radius: 12px; }}"
        )
        self._progress.setStyleSheet(
            f"QProgressBar {{ background-color: {p.BORDER_2}; border: none; border-radius: 2px; }}"
            f"QProgressBar::chunk {{ background-color: {p.ACCENT}; border-radius: 2px; }}"
        )
        live_bd = p.ACCENT_LINE if self._mode in ("connecting", "scouting") else p.BORDER_2
        self._live_metrics_widget.setStyleSheet(
            f"QFrame#HeroLiveStrip {{ background-color: {p.DEEP}; border: 1px solid {live_bd}; border-radius: 12px; }}"
        )

    def _get_flag_pixmap(self) -> QPixmap:
        if not self._country_code or self.width() <= 60:
            return QPixmap()
        req_w = min(420, max(140, int(self.width() * 0.46)))
        req_h = max(114, self.height() - 4)
        key = (self._country_code, req_w, req_h, self._palette.is_dark)
        if self._cached_flag is not None and self._cached_flag[0] == key:
            return self._cached_flag[1]
        pm = render_hero_flag(self._assets_dir, self._country_code, req_w, req_h, is_dark=self._palette.is_dark)
        self._cached_flag = (key, pm)
        return pm

    def paintEvent(self, _event) -> None:
        p = self._palette
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft

        r = QRectF(1.0, 1.0, max(4.0, self.width() - 2.0), max(4.0, self.height() - 2.0))
        path = QPainterPath()
        path.addRoundedRect(r, 16.0, 16.0)

        painter.save()
        painter.setClipPath(path)

        if self._mode == "connected":
            painter.fillPath(path, QColor(p.CONN_BG))
            grad = QLinearGradient(r.right(), 0, r.left() + r.width() * 0.35, 0) if is_rtl else QLinearGradient(
                r.left(), 0, r.left() + r.width() * 0.65, 0
            )
            c0 = QColor(p.GOOD)
            c0.setAlpha(40)
            c1 = QColor(p.GOOD)
            c1.setAlpha(0)
            grad.setColorAt(0.0, c0)
            grad.setColorAt(1.0, c1)
            painter.fillRect(r, grad)
            border_col = QColor(p.CONN_LINE)
            border_w = 1.5
        elif self._mode in ("connecting", "scouting", "disconnecting"):
            painter.fillPath(path, QColor(p.CARD))
            pulse = 0.5 + 0.5 * math.sin(self._pulse_phase) if not is_reduced_motion() else 0.5
            tint = QColor(p.WARN if self._mode == "disconnecting" else p.ACCENT)
            grad = QLinearGradient(r.right(), 0, r.left() + r.width() * 0.45, 0) if is_rtl else QLinearGradient(
                r.left(), 0, r.left() + r.width() * 0.55, 0
            )
            c0 = QColor(tint)
            c0.setAlpha(int(16 + 18 * pulse))
            c1 = QColor(tint)
            c1.setAlpha(0)
            grad.setColorAt(0.0, c0)
            grad.setColorAt(1.0, c1)
            painter.fillRect(r, grad)
            border_col = QColor(tint)
            border_col.setAlpha(int(130 + 105 * pulse))
            border_w = 1.5
        elif self._mode == "best":
            painter.fillPath(path, QColor(p.REC_BG))
            grad = QLinearGradient(r.right(), 0, r.left() + r.width() * 0.5, 0) if is_rtl else QLinearGradient(
                r.left(), 0, r.left() + r.width() * 0.5, 0
            )
            c0 = QColor(p.ACCENT)
            c0.setAlpha(16)
            c1 = QColor(p.ACCENT)
            c1.setAlpha(0)
            grad.setColorAt(0.0, c0)
            grad.setColorAt(1.0, c1)
            painter.fillRect(r, grad)
            border_col = QColor(p.REC_LINE)
            border_w = 1.0
        else:
            painter.fillPath(path, QColor(p.CARD))
            border_col = QColor(p.BORDER_2)
            border_w = 1.0

        pm = self._get_flag_pixmap()
        if not pm.isNull():
            fx = (self.width() - pm.width() - 12) if is_rtl else 12
            fy = (self.height() - pm.height()) // 2
            painter.drawPixmap(fx, fy, pm)

        if self._mode == "connected":
            bx = float(self.width() - 9) if is_rtl else 5.0
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p.GOOD))
            painter.drawRoundedRect(QRectF(bx, 14.0, 4.0, max(12.0, self.height() - 28.0)), 2.0, 2.0)

        painter.restore()
        painter.setPen(QPen(border_col, border_w))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.end()

    def _sync_title_alignment(self) -> None:
        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        align = (Qt.AlignmentFlag.AlignRight if is_rtl else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter
        self._lbl_title.setAlignment(align)
        self._lbl_footer_hint.setAlignment(align)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.LayoutDirectionChange:
            self._sync_title_alignment()

    def _set_route_identity(self, route: dict[str, Any], country_code: str) -> None:
        self._sync_title_alignment()
        city = str(route.get("city") or "")
        node = str(route.get("node") or "")
        country = str(route.get("country") or "")
        proto = str(route.get("proto") or "")
        port = route.get("port") or ""
        self._lbl_title.setText(ltr(f"{city} — {node}" if node else city))
        self._lbl_country.setText(ltr(country) if country else "")
        self._set_small_flag(country_code)
        route_str = f"{proto}:{port}" if proto and port else proto
        self._lbl_route_pill.setText(ltr(route_str))
        self._lbl_route_pill.setVisible(bool(route_str))

    def set_connecting(self, route: dict[str, Any], country_code: str = "", timeout_s: int = 25) -> None:
        self._mode = "connecting"
        self._running = True
        self._route = dict(route)
        self._country_code = country_code
        self._live_started_ts = time.monotonic()
        self._live_timeout_s = max(1, int(timeout_s or 25))
        self._lbl_caption.setText(t("cap_connecting"))
        self._set_route_identity(route, country_code)

        self._idle_actions.setVisible(False)
        self._metrics_widget.setVisible(False)
        self._btn_connect.setVisible(False)
        self._btn_disconnect_hero.setVisible(False)
        self._btn_faster.setVisible(False)
        self._btn_star.setVisible(False)
        self._progress.setVisible(False)
        self.phase_bar.reset()
        self.phase_bar.set_speed_visible(self._speed_visible)
        self._bottom_stack.setCurrentIndex(1)
        self._populate_live_strip()
        self._refresh_mode_chrome()
        self._sync_pulse()
        self.update()

    def set_disconnecting(self) -> None:
        self._mode = "disconnecting"
        self._running = True
        self._live_started_ts = time.monotonic()
        self._lbl_caption.setText(t("cap_disconnecting"))
        if self._route:
            self._set_route_identity(self._route, self._country_code)
        self._idle_actions.setVisible(False)
        self._metrics_widget.setVisible(False)
        self._btn_connect.setVisible(False)
        self._btn_disconnect_hero.setVisible(False)
        self._btn_faster.setVisible(False)
        self._btn_star.setVisible(False)
        self._progress.setVisible(False)
        self.phase_bar.reset()
        self.phase_bar.set_speed_visible(False)
        self.phase_bar.set_phase(0, "active")
        self._bottom_stack.setCurrentIndex(1)
        self._populate_live_strip()
        self._refresh_mode_chrome()
        self._sync_pulse()
        self.update()

    def set_running_progress(
        self,
        idx: int,
        total: int,
        city: str,
        node: str,
        country: str,
        route: str,
        country_code: str = "",
        timeout_s: int = 25,
        eta_s: float | None = None,
        avg_s: float | None = None,
    ) -> None:
        self._mode = "scouting"
        self._running = True
        self._country_code = country_code
        self._live_started_ts = time.monotonic()
        self._live_timeout_s = max(1, int(timeout_s or 25))
        self._live_idx = int(idx)
        self._live_total = int(total)
        self._live_eta_s = eta_s
        self._live_avg_s = avg_s
        self._sync_title_alignment()
        pct = int(round((idx / max(1, total)) * 100))
        self._lbl_caption.setText(f"{t('cap_testing')}  ·  {num(idx)} / {num(total)} ({num(pct)}%)")
        place = f"{city} — {node}" if node else city
        self._lbl_title.setText(ltr(place))
        self._lbl_country.setText(ltr(country))
        self._lbl_route_pill.setText(ltr(route))
        self._lbl_route_pill.setVisible(bool(route))
        self._set_small_flag(country_code)

        self._idle_actions.setVisible(False)
        self._metrics_widget.setVisible(False)
        self._progress.setRange(0, max(1, total))
        self._progress.setValue(idx)
        self._progress.setVisible(True)
        # Clear stale green/red stage colors from the previous test before showing the new route.
        self.phase_bar.reset()
        self.phase_bar.set_speed_visible(self._speed_visible)
        self._bottom_stack.setCurrentIndex(1)
        self._btn_connect.setVisible(False)
        self._btn_disconnect_hero.setVisible(False)
        self._btn_star.setVisible(False)
        self._btn_faster.setVisible(False)
        self._populate_live_strip()
        self._refresh_mode_chrome()
        self._sync_pulse()
        self.update()

    def set_idle_best(
        self,
        best: dict[str, Any] | None,
        connected_route: dict[str, Any] | None,
        country_code: str = "",
        is_starred: bool = False,
        has_faster: bool = False,
    ) -> None:
        self._running = False
        self._live_metrics_widget.setVisible(False)
        self._progress.setVisible(False)
        self._bottom_stack.setCurrentIndex(0)
        self._connected_route = connected_route
        self._route = connected_route or best
        self._country_code = country_code
        self._is_starred = is_starred
        self._has_faster = has_faster

        target = self._route
        if target is None:
            self._sync_title_alignment()
            self._mode = "idle"
            self._lbl_caption.setText(t("cap_disconnected_ready"))
            self._lbl_title.setText(t("press_start"))
            self._lbl_country.setText(t("hero_idle_sub"))
            self._lbl_footer_hint.setText(t("hero_footer_idle"))
            self._lbl_flag_small.setVisible(False)
            self._lbl_route_pill.setVisible(False)
            self._metrics_widget.setMinimumWidth(0)
            self._metrics_widget.setVisible(False)
            self._idle_actions.setVisible(True)
            self._btn_connect.setVisible(False)
            self._btn_disconnect_hero.setVisible(False)
            self._btn_star.setVisible(False)
            self._btn_faster.setVisible(False)
            self._country_code = ""
            self._refresh_mode_chrome()
            self._sync_pulse()
            self.update()
            return

        is_conn = connected_route is not None
        self._mode = "connected" if is_conn else "best"
        self._idle_actions.setVisible(False)
        self._lbl_caption.setText(t("cap_connected_active" if is_conn else "cap_best_disconnected"))
        self._lbl_footer_hint.setText(t("hero_footer_connected" if is_conn else "hero_footer_best"))
        self._set_route_identity(target, country_code)

        ping_val = target.get("ping")
        loss_val = target.get("loss")
        dur_val = target.get("duration")
        spd_val = target.get("speed_mbps")

        ping_lbl = self._metric_labels["ping"][1]
        ping_lbl.setText(ltr(f"{num(round(float(ping_val)))} {t('ms')}") if ping_val is not None else "—")

        loss_lbl = self._metric_labels["loss"][1]
        loss_lbl.setText(ltr(f"{round(float(loss_val))}%") if loss_val is not None else "—")

        conn_lbl = self._metric_labels["connect_time"][1]
        conn_lbl.setText(ltr(f"{float(dur_val):.1f} s") if dur_val else "—")

        spd_lbl = self._metric_labels["col_speed"][1]
        spd_lbl.setText(f"{float(spd_val):.1f} {t('mbps')}" if spd_val is not None else "—")
        self._refresh_metric_colors()

        self._metrics_widget.setMinimumWidth(0)
        self._metrics_widget.setVisible(True)
        self._metrics_widget.adjustSize()
        self._metrics_widget.setMinimumWidth(self._metrics_widget.sizeHint().width())

        self._btn_star.setVisible(True)
        self._sync_star_button_width()
        self._refresh_star_icon()
        self._btn_connect.setVisible(not is_conn)
        self._btn_disconnect_hero.setVisible(is_conn)
        self._btn_faster.setVisible(has_faster)
        self._sync_compact_hero()
        self._refresh_mode_chrome()
        self._sync_pulse()
        self.update()

    def _set_small_flag(self, cc: str) -> None:
        if cc:
            ic = small_flag_icon(self._assets_dir, cc)
            if not ic.isNull():
                self._lbl_flag_small.setPixmap(ic.pixmap(18, 13))
                self._lbl_flag_small.setVisible(True)
                return
        self._lbl_flag_small.setVisible(False)

    def set_stopping(self) -> None:
        self._lbl_caption.setText(t("stopping") if self._mode == "connecting" else t("cap_stopping"))

    def reset_stop_button(self) -> None:
        pass

    def retranslate(self) -> None:
        self.phase_bar.retranslate()
        self._btn_hero_qf.setText(esc_amp(t("quick_find")))
        self._btn_hero_probe.setText(esc_amp(t("smart_probe")))
        self._btn_connect.setText(esc_amp(t("connect_btn")))
        self._btn_disconnect_hero.setText(esc_amp(t("disconnect")))
        self._btn_faster.setText("" if self._compact_hero else esc_amp(t("next_faster")))
        self._btn_faster.setToolTip(t("next_faster_tip"))
        self._sync_star_button_width()
        for mkey, (lk, _) in self._metric_labels.items():
            lk.setText(t(mkey))
        if self._mode in ("connecting", "disconnecting", "scouting"):
            self._populate_live_strip()
        if self._mode == "idle":
            self._lbl_caption.setText(t("cap_disconnected_ready"))
            self._lbl_title.setText(t("press_start"))
            self._lbl_country.setText(t("hero_idle_sub"))
            self._lbl_footer_hint.setText(t("hero_footer_idle"))
        elif self._mode == "best":
            self._lbl_caption.setText(t("cap_best_disconnected"))
            self._lbl_footer_hint.setText(t("hero_footer_best"))
        elif self._mode == "connected":
            self._lbl_caption.setText(t("cap_connected_active"))
            self._lbl_footer_hint.setText(t("hero_footer_connected"))
        elif self._mode == "connecting":
            self._lbl_caption.setText(t("cap_connecting"))
        elif self._mode == "disconnecting":
            self._lbl_caption.setText(t("cap_disconnecting"))

    def _on_connect(self) -> None:
        if self._route:
            self.connectRequested.emit(self._route)

    def _on_star(self) -> None:
        if self._route:
            self.starToggled.emit(self._route)
