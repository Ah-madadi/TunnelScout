"""Compact Community ISP Advisory card (48h / 7d) integrated cleanly into SetupView."""

from __future__ import annotations

import collections
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from tunnelscout.constants import PROTO_NAMES
from tunnelscout.core.i18n import ltr, t
from tunnelscout.core.models import IspAdvisory
from tunnelscout.ui.theme import ThemePalette
from tunnelscout.ui.widgets.controls import ActionButton, SegmentedControl, esc_amp


class InsightsPanel(QWidget):
    """Compact Community ISP Advisory card; per-protocol yield badges live inline in ProtocolPriorityList."""

    applyAdvisoryRequested = Signal(object)  # list[tuple[str, int]]
    advisoryWindowChanged = Signal(str)

    def __init__(self, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._advisory: IspAdvisory | None = None
        self._window = "48h"
        self.last_dead_names: list[str] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._adv_box = QFrame(self)
        self._adv_box.setObjectName("AdvisoryCard")
        adv_lay = QVBoxLayout(self._adv_box)
        adv_lay.setContentsMargins(16, 14, 16, 14)
        adv_lay.setSpacing(10)

        adv_top = QHBoxLayout()
        adv_top.setSpacing(8)
        self._lbl_adv_title = QLabel(t("advisory_title"), self._adv_box)
        self._lbl_adv_title.setStyleSheet("font-weight: 700; font-size: 14px;")
        self.win_seg = SegmentedControl(
            palette,
            self._adv_box,
            accent_active=True,
            items=[("48h", t("advisory_window_48h")), ("7d", t("advisory_window_7d"))],
        )
        self.win_seg.keySelected.connect(self._set_window)
        adv_top.addWidget(self._lbl_adv_title, 1)
        adv_top.addWidget(self.win_seg, 0)
        adv_lay.addLayout(adv_top)

        self._lbl_adv_body = QLabel(t("advisory_none"), self._adv_box)
        self._lbl_adv_body.setProperty("role", "secondary")
        self._lbl_adv_body.setStyleSheet("font-size: 12px;")
        self._lbl_adv_body.setWordWrap(True)
        adv_lay.addWidget(self._lbl_adv_body)

        self._btn_apply_adv = ActionButton(esc_amp(t("advisory_apply_btn")), "check", palette.GOOD_TEXT, 14, self._adv_box)
        self._btn_apply_adv.setProperty("variant", "good")
        self._btn_apply_adv.setVisible(False)
        self._btn_apply_adv.clicked.connect(self._on_apply_advisory)
        adv_lay.addWidget(self._btn_apply_adv, 0, Qt.AlignmentFlag.AlignLeft)

        outer.addWidget(self._adv_box)
        self.apply_palette(palette)

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self.win_seg.apply_palette(pal)
        self._btn_apply_adv.set_vector_icon("check", pal.GOOD_TEXT, 14)

    def update_results(self, rows: list[dict[str, Any]]) -> list[str]:
        stats: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
        for r in rows:
            p = str(r.get("proto") or "").lower()
            if not p:
                continue
            stats[p][1] += 1
            if r.get("status") == "SUCCESS":
                stats[p][0] += 1
        self.last_dead_names = [
            PROTO_NAMES.get(p, p) for p, (ok, total) in stats.items() if ok == 0 and total >= 2
        ]
        return self.last_dead_names

    def set_advisory(self, advisory: IspAdvisory | None, window: str | None = None) -> None:
        self._advisory = advisory
        if window in ("48h", "7d"):
            self._window = window
        self._render_advisory()

    def _set_window(self, win: str) -> None:
        self._window = win
        self.advisoryWindowChanged.emit(win)
        self._render_advisory()

    def _render_advisory(self) -> None:
        self.win_seg.set_active_key(self._window, emit=False)
        if not self._advisory:
            self._lbl_adv_body.setText(t("advisory_none"))
            self._btn_apply_adv.setVisible(False)
            return
        recs = self._advisory.w48h if self._window == "48h" else self._advisory.w7d
        if not recs:
            recs = self._advisory.w7d if self._window == "48h" else self._advisory.w48h
        if not recs:
            self._lbl_adv_body.setText(t("advisory_none"))
            self._btn_apply_adv.setVisible(False)
            return
        top_parts = [ltr(f"{r.route_str} ({round(r.rate * 100)}%)") for r in recs[:4]]
        win_label = t("advisory_window_48h" if self._window == "48h" else "advisory_window_7d")
        self._lbl_adv_body.setText(
            t("advisory_summary", isp=ltr(self._advisory.display_name), win=win_label, top=" · ".join(top_parts))
        )
        self._btn_apply_adv.setVisible(True)

    def _on_apply_advisory(self) -> None:
        if not self._advisory:
            return
        recs = self._advisory.w48h if self._window == "48h" else self._advisory.w7d
        if not recs:
            recs = self._advisory.w7d
        if recs:
            self.applyAdvisoryRequested.emit([(r.proto, r.port) for r in recs])

    def retranslate(self) -> None:
        self._lbl_adv_title.setText(t("advisory_title"))
        self.win_seg.setTabText(0, t("advisory_window_48h"))
        self.win_seg.setTabText(1, t("advisory_window_7d"))
        self._btn_apply_adv.setText(esc_amp(t("advisory_apply_btn")))
        self._render_advisory()
