"""Page 1: Servers & Protocols with Profile & Protocols on the top row and inline yield badges."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from tunnelscout.core.i18n import t
from tunnelscout.ui.theme import ThemePalette
from tunnelscout.ui.widgets.controls import ActionButton, SettingRow, ToggleSwitch, VelvetComboBox, esc_amp
from tunnelscout.ui.widgets.insights_panel import InsightsPanel
from tunnelscout.ui.widgets.protocol_list import ProtocolPriorityList


class SetupView(QWidget):
    """Top row: Profile (left) & Protocols (right); below left: Locations & Community ISP Advisory."""

    saveProfileRequested = Signal()
    loadProfileRequested = Signal(str)
    deleteProfileRequested = Signal()
    sharePresetRequested = Signal()
    loadPresetRequested = Signal()
    chooseLocationsRequested = Signal()
    updateLocationsRequested = Signal()
    smartProbeRequested = Signal()
    settingsChanged = Signal()

    def __init__(self, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._updating = False
        self._last_dead_names: list[str] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll, 1)

        container = QWidget(scroll)
        scroll.setWidget(container)
        cols = QHBoxLayout(container)
        cols.setContentsMargins(0, 0, 4, 12)
        cols.setSpacing(14)

        # === LEFT COLUMN: Profile (top) -> Locations -> Community ISP Advisory ===
        left_col = QVBoxLayout()
        left_col.setSpacing(14)

        prof_card = QFrame(container)
        prof_card.setObjectName("Card")
        pc_lay = QVBoxLayout(prof_card)
        pc_lay.setContentsMargins(16, 14, 16, 14)
        pc_lay.setSpacing(10)

        p_hdr = QHBoxLayout()
        self._lbl_profile = QLabel(t("profile"), prof_card)
        self._lbl_profile.setStyleSheet("font-size: 14px; font-weight: 700;")
        self._btn_share = ActionButton(esc_amp(t("share_preset")), "share", palette.TEXT_2, 14, prof_card)
        self._btn_share.setProperty("variant", "ghost")
        self._btn_share.setToolTip(t("export_profile_tip"))
        self._btn_share.clicked.connect(self.sharePresetRequested.emit)

        self._btn_load_p = ActionButton(esc_amp(t("load_preset")), "upload", palette.TEXT_2, 14, prof_card)
        self._btn_load_p.setProperty("variant", "ghost")
        self._btn_load_p.setToolTip(t("import_profile_tip"))
        self._btn_load_p.clicked.connect(self.loadPresetRequested.emit)

        p_hdr.addWidget(self._lbl_profile)
        p_hdr.addStretch(1)
        p_hdr.addWidget(self._btn_share)
        p_hdr.addWidget(self._btn_load_p)
        pc_lay.addLayout(p_hdr)

        p_row = QHBoxLayout()
        p_row.setSpacing(8)
        self.combo_profiles = VelvetComboBox(palette.MUTED, palette.DIM, prof_card)
        self.combo_profiles.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.combo_profiles.currentTextChanged.connect(self._on_profile_pick)

        self._btn_save_prof = ActionButton("", "save", palette.TEXT_2, 15, prof_card)
        self._btn_save_prof.setFixedSize(32, 32)
        self._btn_save_prof.setToolTip(t("save_profile_tip"))
        self._btn_save_prof.clicked.connect(self.saveProfileRequested.emit)

        self._btn_del_prof = ActionButton("", "trash", palette.BAD, 15, prof_card)
        self._btn_del_prof.setFixedSize(32, 32)
        self._btn_del_prof.setToolTip(t("delete_profile_tip"))
        self._btn_del_prof.clicked.connect(self.deleteProfileRequested.emit)

        p_row.addWidget(self.combo_profiles, 1)
        p_row.addWidget(self._btn_save_prof)
        p_row.addWidget(self._btn_del_prof)
        pc_lay.addLayout(p_row)
        left_col.addWidget(prof_card)

        loc_card = QFrame(container)
        loc_card.setObjectName("Card")
        lc_lay = QVBoxLayout(loc_card)
        lc_lay.setContentsMargins(16, 14, 16, 14)
        lc_lay.setSpacing(12)

        l_hdr = QHBoxLayout()
        self._lbl_locs = QLabel(t("locations"), loc_card)
        self._lbl_locs.setStyleSheet("font-size: 14px; font-weight: 700;")
        self._btn_update_list = ActionButton(esc_amp(t("update_list")), "refresh", palette.TEXT_2, 14, loc_card)
        self._btn_update_list.setProperty("variant", "ghost")
        self._btn_update_list.setToolTip(t("update_tip"))
        self._btn_update_list.clicked.connect(self.updateLocationsRequested.emit)
        l_hdr.addWidget(self._lbl_locs)
        l_hdr.addStretch(1)
        l_hdr.addWidget(self._btn_update_list)
        lc_lay.addLayout(l_hdr)

        self.scope_box = QFrame(loc_card)
        self.scope_box.setObjectName("ScopeBox")
        sb_lay = QHBoxLayout(self.scope_box)
        sb_lay.setContentsMargins(12, 12, 12, 12)
        sb_lay.setSpacing(10)
        self._lbl_scope_summary = QLabel(t("all_servers"), self.scope_box)
        self._lbl_scope_summary.setWordWrap(True)
        self._lbl_scope_summary.setStyleSheet("font-size: 13px; font-weight: 600;")
        self._btn_change_loc = ActionButton(esc_amp(t("change")), "globe", palette.ON_ACCENT, 14, self.scope_box)
        self._btn_change_loc.setProperty("variant", "primary")
        self._btn_change_loc.setToolTip(t("change_tip"))
        self._btn_change_loc.clicked.connect(self.chooseLocationsRequested.emit)
        sb_lay.addWidget(self._lbl_scope_summary, 1)
        sb_lay.addWidget(self._btn_change_loc, 0)
        lc_lay.addWidget(self.scope_box)

        self.chk_filter_favs = ToggleSwitch("", palette, loc_card)
        self.chk_filter_favs.toggled.connect(lambda _: self._emit_settings())
        self._row_favs = SettingRow(t("sidebar_favourites"), "", self.chk_filter_favs, loc_card)

        self.chk_filter_free = ToggleSwitch("", palette, loc_card)
        self.chk_filter_free.toggled.connect(lambda _: self._emit_settings())
        self._row_free = SettingRow(t("filter_free"), "", self.chk_filter_free, loc_card)

        lc_lay.addWidget(self._row_favs)
        lc_lay.addWidget(self._row_free)
        left_col.addWidget(loc_card)

        self.insights = InsightsPanel(palette, container)
        left_col.addWidget(self.insights)
        left_col.addStretch(1)

        # === RIGHT COLUMN: Protocols card (top row!) with inline yield badges + tip banner ===
        self.proto_card = QFrame(container)
        self.proto_card.setObjectName("Card")
        pr_lay = QVBoxLayout(self.proto_card)
        pr_lay.setContentsMargins(16, 14, 16, 14)
        pr_lay.setSpacing(10)

        pr_hdr = QHBoxLayout()
        pr_hdr.setSpacing(8)
        pr_titles = QVBoxLayout()
        pr_titles.setSpacing(1)
        self._lbl_protos = QLabel(t("protocols"), self.proto_card)
        self._lbl_protos.setStyleSheet("font-size: 14px; font-weight: 700;")
        self._lbl_top_first = QLabel(t("top_first"), self.proto_card)
        self._lbl_top_first.setProperty("role", "muted")
        self._lbl_top_first.setStyleSheet("font-size: 11px;")
        pr_titles.addWidget(self._lbl_protos)
        pr_titles.addWidget(self._lbl_top_first)

        self._btn_probe = ActionButton(esc_amp(t("smart_probe")), "target", palette.TEXT_2, 14, self.proto_card)
        self._btn_probe.setToolTip(t("smart_probe_tip"))
        self._btn_probe.clicked.connect(self.smartProbeRequested.emit)

        pr_hdr.addLayout(pr_titles, 1)
        pr_hdr.addWidget(self._btn_probe)
        pr_lay.addLayout(pr_hdr)

        self.protocol_list = ProtocolPriorityList(palette, self.proto_card)
        self.protocol_list.changed.connect(self._emit_settings)
        pr_lay.addWidget(self.protocol_list)

        self._tip_box = QFrame(self.proto_card)
        self._tip_box.setObjectName("InsightsTipBox")
        self._tip_box.setVisible(False)
        tb_lay = QVBoxLayout(self._tip_box)
        tb_lay.setContentsMargins(12, 9, 12, 9)
        self._lbl_tip = QLabel("", self._tip_box)
        self._lbl_tip.setWordWrap(True)
        tb_lay.addWidget(self._lbl_tip)
        pr_lay.addWidget(self._tip_box)
        pr_lay.addStretch(1)

        cols.addLayout(left_col, 1)
        cols.addWidget(self.proto_card, 1)
        self.apply_palette(palette)

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self.combo_profiles.apply_palette(pal)
        self.insights.apply_palette(pal)
        self.protocol_list.apply_palette(pal)
        self.chk_filter_favs.apply_palette(pal)
        self.chk_filter_free.apply_palette(pal)
        self._btn_save_prof.set_vector_icon("save", pal.TEXT_2, 15)
        self._btn_del_prof.set_vector_icon("trash", pal.BAD, 15)
        self._btn_share.set_vector_icon("share", pal.TEXT_2, 14)
        self._btn_load_p.set_vector_icon("upload", pal.TEXT_2, 14)
        self._btn_change_loc.set_vector_icon("globe", pal.ON_ACCENT, 14)
        self._btn_update_list.set_vector_icon("refresh", pal.TEXT_2, 14)
        self._btn_probe.set_vector_icon("target", pal.TEXT_2, 14)
        self._tip_box.setStyleSheet(
            f"QFrame#InsightsTipBox {{ background-color: {pal.WARN_SOFT}; border: 1px solid {pal.WARN}; border-radius: 10px; }}"
        )
        self._lbl_tip.setStyleSheet(f"color: {pal.WARN_TEXT}; font-size: 12px; font-weight: 600; border: none; background: transparent;")

    def update_protocol_yields(self, rows: list[dict[str, Any]]) -> None:
        self._last_dead_names = self.protocol_list.update_yields(rows)
        self._refresh_dead_tip()

    def _refresh_dead_tip(self) -> None:
        if self._last_dead_names:
            joined = ", ".join(self._last_dead_names[:3])
            self._lbl_tip.setText(t("tip_one" if len(self._last_dead_names) == 1 else "tip_many", names=joined))
            self._tip_box.setVisible(True)
        else:
            self._tip_box.setVisible(False)

    def set_running_locked(self, locked: bool) -> None:
        self.protocol_list.set_locked(locked)
        for w in (
            self.combo_profiles,
            self._btn_save_prof,
            self._btn_del_prof,
            self._btn_change_loc,
            self._btn_update_list,
            self._btn_probe,
            self.chk_filter_favs,
            self.chk_filter_free,
        ):
            w.setEnabled(not locked)

    def set_scope_summary(self, text: str) -> None:
        self._lbl_scope_summary.setText(text)

    def set_profiles(self, names: list[str], selected: str = "") -> None:
        self._updating = True
        try:
            self.combo_profiles.clear()
            self.combo_profiles.addItem(t("choose_profile"), "")
            for n in names:
                self.combo_profiles.addItem(n, n)
            if selected and selected in names:
                idx = self.combo_profiles.findData(selected)
                if idx >= 0:
                    self.combo_profiles.setCurrentIndex(idx)
        finally:
            self._updating = False

    def retranslate(self) -> None:
        self._lbl_profile.setText(t("profile"))
        self._btn_share.setText(esc_amp(t("share_preset")))
        self._btn_share.setToolTip(t("export_profile_tip"))
        self._btn_load_p.setText(esc_amp(t("load_preset")))
        self._btn_load_p.setToolTip(t("import_profile_tip"))
        self._btn_save_prof.setToolTip(t("save_profile_tip"))
        self._btn_del_prof.setToolTip(t("delete_profile_tip"))
        if self.combo_profiles.count() > 0 and self.combo_profiles.itemData(0) == "":
            self.combo_profiles.setItemText(0, t("choose_profile"))

        self._lbl_locs.setText(t("locations"))
        self._btn_update_list.setText(esc_amp(t("update_list")))
        self._btn_update_list.setToolTip(t("update_tip"))
        self._btn_change_loc.setText(esc_amp(t("change")))
        self._btn_change_loc.setToolTip(t("change_tip"))
        self._row_favs.set_texts(t("sidebar_favourites"))
        self._row_free.set_texts(t("filter_free"))

        self._lbl_protos.setText(t("protocols"))
        self._lbl_top_first.setText(t("top_first"))
        self._btn_probe.setText(esc_amp(t("smart_probe")))
        self._btn_probe.setToolTip(t("smart_probe_tip"))
        self.protocol_list.retranslate()
        self.insights.retranslate()
        self._refresh_dead_tip()

    def _on_profile_pick(self, _text: str) -> None:
        if self._updating:
            return
        name = str(self.combo_profiles.currentData() or "")
        if name:
            self.loadProfileRequested.emit(name)

    def _emit_settings(self) -> None:
        if not self._updating:
            self.settingsChanged.emit()
