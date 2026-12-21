"""Dedicated Page 5: Grouped Linear Settings View (Appearance, Behaviour, Connection, Engine)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from tunnelscout import APP_VERSION
from tunnelscout.core.i18n import LANGUAGES, t
from tunnelscout.ui.theme import THEME_ORDER, ThemePalette
from tunnelscout.ui.widgets.controls import ActionButton, SegmentedControl, SettingRow, ToggleSwitch, VelvetComboBox, esc_amp


class SettingsView(QWidget):
    """Scrollable clean grouped settings cards with zero clutter."""

    themeChanged = Signal(str)
    languageChanged = Signal(str)
    browseCliRequested = Signal()
    firewallToggleRequested = Signal()
    rotateIpRequested = Signal()
    settingsChanged = Signal()
    watchdogToggled = Signal(bool)
    qualityToggled = Signal(bool)
    trayToggled = Signal(bool)
    reducedMotionToggled = Signal(bool)
    checkUpdatesRequested = Signal()
    openReleasesRequested = Signal()

    def __init__(self, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._updating = False
        self._docker_ok = False
        self._running_locked = False
        self._dividers: list[QFrame] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll, 1)

        body = QWidget(scroll)
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 4, 12)
        lay.setSpacing(14)

        # --- Group 1: Appearance & Language ---
        c1, c1_lay, self._hdr_app = self._make_card(body, "settings_group_appearance")
        self.lang_seg = SegmentedControl(
            palette,
            c1,
            accent_active=True,
            items=[(code, name) for code, name in LANGUAGES.items()],
        )
        self.lang_seg.keySelected.connect(self.languageChanged.emit)
        self._row_lang = SettingRow(t("language"), "", self.lang_seg, c1)

        self.combo_theme = VelvetComboBox(palette.MUTED, palette.DIM, c1)
        self.combo_theme.setMinimumWidth(180)
        for th in THEME_ORDER:
            self.combo_theme.addItem(t(f"theme_{th}"), th)
        self.combo_theme.currentIndexChanged.connect(self._on_theme_pick)
        self._row_theme = SettingRow(t("opt_theme"), "", self.combo_theme, c1)

        self.chk_reduced_motion = ToggleSwitch("", palette, c1)
        self.chk_reduced_motion.toggled.connect(lambda on: self._on_sw(self.chk_reduced_motion, on))
        self._row_motion = SettingRow(t("opt_reduced_motion"), t("opt_reduced_motion_tip"), self.chk_reduced_motion, c1)

        c1_lay.addWidget(self._row_lang)
        c1_lay.addWidget(self._make_divider(c1))
        c1_lay.addWidget(self._row_theme)
        c1_lay.addWidget(self._make_divider(c1))
        c1_lay.addWidget(self._row_motion)
        lay.addWidget(c1)

        # --- Group 2: Scouting Behaviour ---
        c2, c2_lay, self._hdr_test = self._make_card(body, "settings_group_testing")
        self.chk_resume = ToggleSwitch("", palette, c2)
        self.chk_stop_success = ToggleSwitch("", palette, c2)
        self.chk_quality = ToggleSwitch("", palette, c2)
        self.chk_advisory = ToggleSwitch("", palette, c2)
        self.chk_shuffle = ToggleSwitch("", palette, c2)
        self.chk_chaos = ToggleSwitch("", palette, c2)

        self._behaviour_rows: list[tuple[SettingRow, ToggleSwitch, str, str]] = [
            (SettingRow(t("opt_resume"), t("opt_resume_tip"), self.chk_resume, c2), self.chk_resume, "opt_resume", "opt_resume_tip"),
            (SettingRow(t("opt_stop"), t("opt_stop_tip"), self.chk_stop_success, c2), self.chk_stop_success, "opt_stop", "opt_stop_tip"),
            (SettingRow(t("opt_quality"), t("opt_quality_tip"), self.chk_quality, c2), self.chk_quality, "opt_quality", "opt_quality_tip"),
            (SettingRow(t("advisory_opt_use"), t("advisory_opt_tip"), self.chk_advisory, c2), self.chk_advisory, "advisory_opt_use", "advisory_opt_tip"),
            (SettingRow(t("opt_shuffle"), t("opt_shuffle_tip"), self.chk_shuffle, c2), self.chk_shuffle, "opt_shuffle", "opt_shuffle_tip"),
            (SettingRow(t("opt_chaos"), t("opt_chaos_tip"), self.chk_chaos, c2), self.chk_chaos, "opt_chaos", "opt_chaos_tip"),
        ]
        for i, (row, sw, _k1, _k2) in enumerate(self._behaviour_rows):
            if i > 0:
                c2_lay.addWidget(self._make_divider(c2))
            sw.toggled.connect(lambda on, s=sw: self._on_sw(s, on))
            c2_lay.addWidget(row)
        lay.addWidget(c2)

        # --- Group 3: Connection, Watchdog & Tray ---
        c3, c3_lay, self._hdr_conn = self._make_card(body, "settings_group_connection")
        self.chk_watchdog = ToggleSwitch("", palette, c3)
        self.chk_min_ws = ToggleSwitch("", palette, c3)
        self.chk_tray = ToggleSwitch("", palette, c3)

        self._conn_rows: list[tuple[SettingRow, ToggleSwitch, str, str]] = [
            (SettingRow(t("opt_watchdog"), t("opt_watchdog_tip"), self.chk_watchdog, c3), self.chk_watchdog, "opt_watchdog", "opt_watchdog_tip"),
            (SettingRow(t("opt_min_windscribe"), t("opt_min_windscribe_tip"), self.chk_min_ws, c3), self.chk_min_ws, "opt_min_windscribe", "opt_min_windscribe_tip"),
            (SettingRow(t("opt_tray"), t("opt_tray_tip"), self.chk_tray, c3), self.chk_tray, "opt_tray", "opt_tray_tip"),
        ]
        for i, (row, sw, _k1, _k2) in enumerate(self._conn_rows):
            if i > 0:
                c3_lay.addWidget(self._make_divider(c3))
            sw.toggled.connect(lambda on, s=sw: self._on_sw(s, on))
            c3_lay.addWidget(row)
        lay.addWidget(c3)

        # --- Group 4: Timing, CLI & Parallel Docker ---
        c4, c4_lay, self._hdr_eng = self._make_card(body, "settings_group_engine")
        self.entry_ping_host = QLineEdit("1.1.1.1", c4)
        self.entry_ping_count = QLineEdit("5", c4)
        self.entry_timeout = QLineEdit("25", c4)
        self.entry_settle = QLineEdit("1", c4)
        self._timing_rows: list[tuple[SettingRow, str]] = []
        for i, (lkey, le) in enumerate((
            ("ping_host", self.entry_ping_host),
            ("pings_per_test", self.entry_ping_count),
            ("connect_timeout", self.entry_timeout),
            ("settle_delay", self.entry_settle),
        )):
            if i > 0:
                c4_lay.addWidget(self._make_divider(c4))
            le.setFixedWidth(120)
            le.editingFinished.connect(self._emit_settings)
            row = SettingRow(t(lkey), "", le, c4)
            c4_lay.addWidget(row)
            self._timing_rows.append((row, lkey))

        c4_lay.addWidget(self._make_divider(c4))
        cli_wrap = QWidget(c4)
        cw_lay = QHBoxLayout(cli_wrap)
        cw_lay.setContentsMargins(0, 0, 0, 0)
        cw_lay.setSpacing(6)
        self.entry_cli = QLineEdit(cli_wrap)
        self.entry_cli.setMinimumWidth(340)
        self.entry_cli.setClearButtonEnabled(True)
        self.entry_cli.editingFinished.connect(self._emit_settings)
        self._btn_browse_cli = ActionButton(esc_amp(t("browse")), "folder", palette.TEXT_2, 14, cli_wrap)
        self._btn_browse_cli.setFixedHeight(30)
        self._btn_browse_cli.clicked.connect(self.browseCliRequested.emit)
        cw_lay.addWidget(self.entry_cli, 1)
        cw_lay.addWidget(self._btn_browse_cli)
        self._row_cli = SettingRow("Windscribe CLI", "", cli_wrap, c4)
        c4_lay.addWidget(self._row_cli)

        c4_lay.addWidget(self._make_divider(c4))
        self.combo_workers = VelvetComboBox(palette.MUTED, palette.DIM, c4)
        self.combo_workers.setFixedWidth(120)
        for n in (1, 2, 3, 4):
            self.combo_workers.addItem(str(n), n)
        self.combo_workers.setEnabled(False)
        self.combo_workers.setToolTip(t("docker_status_missing"))
        self.combo_workers.currentIndexChanged.connect(lambda _: self._emit_settings())
        self._row_docker = SettingRow(t("opt_parallel_workers"), t("opt_parallel_tip"), self.combo_workers, c4)
        c4_lay.addWidget(self._row_docker)

        self._lbl_docker_status = QLabel("", c4)
        self._lbl_docker_status.setStyleSheet("font-size: 11.5px;")
        c4_lay.addWidget(self._lbl_docker_status)
        lay.addWidget(c4)

        # --- Group 5: About & Updates ---
        c5, c5_lay, self._hdr_about = self._make_card(body, "settings_group_about")
        upd_wrap = QWidget(c5)
        uw_lay = QHBoxLayout(upd_wrap)
        uw_lay.setContentsMargins(0, 0, 0, 0)
        uw_lay.setSpacing(8)
        self.btn_check_updates = ActionButton(esc_amp(t("check_updates_btn")), "refresh", palette.TEXT_2, 14, upd_wrap)
        self.btn_check_updates.setFixedHeight(32)
        self.btn_check_updates.setToolTip(t("check_updates_btn_tip"))
        self.btn_check_updates.clicked.connect(self.checkUpdatesRequested.emit)
        self.btn_open_releases = ActionButton(esc_amp(t("open_release_page")), "external", palette.TEXT_2, 13, upd_wrap)
        self.btn_open_releases.setProperty("variant", "ghost")
        self.btn_open_releases.setFixedHeight(32)
        self.btn_open_releases.clicked.connect(self.openReleasesRequested.emit)
        uw_lay.addWidget(self.btn_check_updates)
        uw_lay.addWidget(self.btn_open_releases)
        self._row_about = SettingRow(f"TunnelScout v{APP_VERSION}", t("about_version_sub", v=APP_VERSION), upd_wrap, c5)
        c5_lay.addWidget(self._row_about)
        lay.addWidget(c5)

        lay.addStretch(1)
        self._switches = [
            self.chk_reduced_motion,
            self.chk_resume,
            self.chk_stop_success,
            self.chk_quality,
            self.chk_advisory,
            self.chk_shuffle,
            self.chk_chaos,
            self.chk_watchdog,
            self.chk_min_ws,
            self.chk_tray,
        ]
        self.apply_palette(palette)

    @staticmethod
    def _make_card(parent: QWidget, header_key: str) -> tuple[QFrame, QVBoxLayout, QLabel]:
        card = QFrame(parent)
        card.setObjectName("SettingCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(18, 14, 18, 14)
        cl.setSpacing(8)
        lbl = QLabel(t(header_key), card)
        lbl.setStyleSheet("font-size: 14px; font-weight: 700; margin-bottom: 2px;")
        cl.addWidget(lbl)
        return card, cl, lbl

    def _make_divider(self, parent: QWidget) -> QFrame:
        line = QFrame(parent)
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFixedHeight(1)
        line.setStyleSheet(f"background-color: {self._palette.BORDER}; border: none;")
        self._dividers.append(line)
        return line

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self.lang_seg.apply_palette(pal)
        self.combo_theme.apply_palette(pal)
        self.combo_workers.apply_palette(pal)
        for sw in self._switches:
            sw.apply_palette(pal)
        for div in self._dividers:
            div.setStyleSheet(f"background-color: {pal.BORDER}; border: none;")
        self._btn_browse_cli.set_vector_icon("folder", pal.TEXT_2, 14)
        self.btn_check_updates.set_vector_icon("refresh", pal.TEXT_2, 14)
        self.btn_open_releases.set_vector_icon("external", pal.TEXT_2, 13)
        self._lbl_docker_status.setStyleSheet(f"color: {pal.GOOD if self._docker_ok else pal.MUTED}; font-size: 11.5px;")

    def set_detected_cli_hint(self, resolved_path: str, default_cmd: str) -> None:
        self.entry_cli.setPlaceholderText(resolved_path or t("cli_auto_placeholder", p=default_cmd))
        self.entry_cli.setToolTip(resolved_path or default_cmd)

    def set_update_busy(self, busy: bool) -> None:
        self.btn_check_updates.setEnabled(not busy)
        self.btn_check_updates.setText(esc_amp(t("update_checking") if busy else t("check_updates_btn")))

    def is_docker_ready(self) -> bool:
        return self._docker_ok

    def set_running_locked(self, locked: bool) -> None:
        self._running_locked = bool(locked)
        for w in (
            self.chk_resume,
            self.chk_shuffle,
            self.chk_chaos,
            self.chk_stop_success,
            self.chk_quality,
            self.chk_min_ws,
            self.chk_advisory,
            self.entry_ping_host,
            self.entry_ping_count,
            self.entry_timeout,
            self.entry_settle,
            self.entry_cli,
            self._btn_browse_cli,
        ):
            w.setEnabled(not self._running_locked)
        self.combo_workers.setEnabled((not self._running_locked) and self._docker_ok)

    def set_docker_status(self, ok: bool, detail: str) -> None:
        p = self._palette
        self._docker_ok = bool(ok)
        if not self._docker_ok:
            self._updating = True
            try:
                self.combo_workers.setCurrentIndex(0)
            finally:
                self._updating = False
            self.combo_workers.setToolTip(t("docker_status_missing"))
        else:
            self.combo_workers.setToolTip(t("opt_parallel_tip"))
        self.combo_workers.setEnabled((not self._running_locked) and self._docker_ok)
        self._lbl_docker_status.setText(t("docker_status_ready", v=detail) if self._docker_ok else t("docker_status_missing"))
        self._lbl_docker_status.setStyleSheet(f"color: {p.GOOD if self._docker_ok else p.MUTED}; font-size: 11.5px;")

    def set_windscribe_status(self, _connected: bool, _firewall: bool | None, _vpn_ip: str, _data_usage: str) -> None:
        # Windscribe Firewall, Rotate IP, IP, and Data controls live in NavigationSidebar dock.
        return

    def set_theme_selection(self, theme_name: str) -> None:
        self._updating = True
        try:
            idx = self.combo_theme.findData(theme_name)
            if idx >= 0:
                self.combo_theme.setCurrentIndex(idx)
        finally:
            self._updating = False

    def set_language_selection(self, lang_code: str) -> None:
        self.lang_seg.set_active_key(lang_code, emit=False)

    def retranslate(self) -> None:
        self._hdr_app.setText(t("settings_group_appearance"))
        self._hdr_test.setText(t("settings_group_testing"))
        self._hdr_conn.setText(t("settings_group_connection"))
        self._hdr_eng.setText(t("settings_group_engine"))
        self._hdr_about.setText(t("settings_group_about"))
        self._row_about.set_texts(f"TunnelScout v{APP_VERSION}", t("about_version_sub", v=APP_VERSION))
        self.btn_check_updates.setText(esc_amp(t("check_updates_btn")))
        self.btn_check_updates.setToolTip(t("check_updates_btn_tip"))
        self.btn_open_releases.setText(esc_amp(t("open_release_page")))

        self._row_lang.set_texts(t("language"))
        self._row_theme.set_texts(t("opt_theme"))
        self._row_motion.set_texts(t("opt_reduced_motion"), t("opt_reduced_motion_tip"))
        for row, _sw, k1, k2 in self._behaviour_rows + self._conn_rows:
            row.set_texts(t(k1), t(k2))
        for row, lkey in self._timing_rows:
            row.set_texts(t(lkey))
        self._row_docker.set_texts(t("opt_parallel_workers"), t("opt_parallel_tip"))
        self.combo_workers.setToolTip(t("opt_parallel_tip") if self._docker_ok else t("docker_status_missing"))
        self._btn_browse_cli.setText(esc_amp(t("browse")))

        self._updating = True
        try:
            cur_t = self.combo_theme.currentData()
            self.combo_theme.clear()
            for th in THEME_ORDER:
                self.combo_theme.addItem(t(f"theme_{th}"), th)
            idx = self.combo_theme.findData(cur_t)
            if idx >= 0:
                self.combo_theme.setCurrentIndex(idx)
        finally:
            self._updating = False

    def _on_theme_pick(self, idx: int) -> None:
        if not self._updating and idx >= 0:
            self.themeChanged.emit(str(self.combo_theme.itemData(idx)))

    def _on_sw(self, sw: ToggleSwitch, checked: bool) -> None:
        if self._updating:
            return
        if sw is self.chk_watchdog:
            self.watchdogToggled.emit(checked)
        elif sw is self.chk_quality:
            self.qualityToggled.emit(checked)
        elif sw is self.chk_tray:
            self.trayToggled.emit(checked)
        elif sw is self.chk_reduced_motion:
            self.reducedMotionToggled.emit(checked)
        self.settingsChanged.emit()

    def _emit_settings(self) -> None:
        if not self._updating:
            self.settingsChanged.emit()
