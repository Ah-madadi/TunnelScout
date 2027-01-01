"""Main PySide6 multi-page application window orchestrating TunnelScout v2 (Linear-inspired shell)."""

from __future__ import annotations

import datetime
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QDesktopServices, QFontMetricsF, QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from tunnelscout import APP_NAME, APP_VERSION
from tunnelscout.backends.docker_pool import docker_available
from tunnelscout.backends.windscribe_cli import WindscribeCliBackend, resolve_cli_path
from tunnelscout.constants import (
    DEFAULT_CLI,
    DEFAULT_PROTOCOLS,
    LOG_MAX_BYTES,
    RELEASES_PAGE_URL,
    AppPaths,
)
from tunnelscout.core import diagnostics as diag
from tunnelscout.core.config import ConfigManager, clamp_workers, normalise_starred, route_key
from tunnelscout.core.database import DatabaseManager
from tunnelscout.core.i18n import detect_language, num, set_language, t
from tunnelscout.core.locations import LocationManager
from tunnelscout.core.models import IspAdvisory, NetworkInfo
from tunnelscout.core.network import (
    detect_physical_network,
    fetch_isp_if_vpn_disconnected,
    probe_https,
    valid_ping_host,
)
from tunnelscout.core.runner import TestRunner
from tunnelscout.core.telemetry import IspAdvisoryClient, TelemetryClient
from tunnelscout.core.updater import (
    InstallKind,
    apply_downloaded_update,
    can_self_update,
    check_for_update,
    close_other_windows_instances,
    detect_install_kind,
    download_and_verify_release_asset,
    find_checksums_url,
    release_notes,
    select_release_asset,
)
from tunnelscout.core.watchdog import TunnelWatchdog
from tunnelscout.ui.bridge import RunnerSignalBridge
from tunnelscout.ui.dialogs.feedback_dialog import FeedbackDialog
from tunnelscout.ui.dialogs.location_picker import LocationPickerDialog
from tunnelscout.ui.dialogs.network_dialog import NetworkManagerDialog
from tunnelscout.ui.dialogs.port_selector import PortSelectorDialog
from tunnelscout.ui.dialogs.update_dialog import UpdateDialog
from tunnelscout.ui.dialogs.welcome_wizard import WelcomeWizardDialog
from tunnelscout.ui.models.locations_model import location_key
from tunnelscout.ui.models.results_model import ResultsTableModel
from tunnelscout.ui.models.starred_model import StarredTableModel
from tunnelscout.ui.motion import set_reduced_motion
from tunnelscout.ui.resources import app_icon, load_bundled_fonts, ui_font
from tunnelscout.ui.theme import ThemeManager, ThemePalette, apply_windows_titlebar_tint, os_high_contrast_active
from tunnelscout.ui.tray import TrayManager
from tunnelscout.ui.views.log_view import LogView
from tunnelscout.ui.views.results_view import ResultsView
from tunnelscout.ui.views.settings_view import SettingsView
from tunnelscout.ui.views.setup_view import SetupView
from tunnelscout.ui.views.starred_view import StarredView
from tunnelscout.ui.widgets.controls import ActionButton, SegmentedControl, StatsStrip, esc_amp
from tunnelscout.ui.widgets.hero_card import HeroStatusCard
from tunnelscout.ui.widgets.modal_host import ModalOverlayHost
from tunnelscout.ui.widgets.nav_rail import NAV_PAGES, NavigationSidebar
from tunnelscout.ui.widgets.network_pill import NetworkScopeWidget
from tunnelscout.ui.widgets.toast import ToastOverlay
from tunnelscout.ui.widgets.tour_overlay import SpotlightTourOverlay, TourStep


UPDATE_CHECK_INTERVAL_S = 4 * 3600.0
UPDATE_RETRY_UNREACHABLE_S = 15 * 60.0


class _AsyncSignalHelper(QObject):
    invoke = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._lock = threading.Lock()
        self._closed = False
        self.invoke.connect(self._run)

    def post(self, fn: Callable[[], None]) -> None:
        with self._lock:
            if self._closed:
                return
        try:
            self.invoke.emit(fn)
        except RuntimeError:
            pass

    def close(self) -> None:
        with self._lock:
            self._closed = True

    def _run(self, fn: Callable[[], None]) -> None:
        with self._lock:
            if self._closed:
                return
        try:
            fn()
        except Exception as exc:
            print(f"UI callback error: {exc}")


class MainWindow(QMainWindow):
    """Primary TunnelScout v2 multi-page window."""

    def __init__(
        self,
        paths: AppPaths,
        config_mgr: ConfigManager,
        db: DatabaseManager,
        locations_mgr: LocationManager,
        theme_mgr: ThemeManager,
        config_data: dict[str, Any],
        *,
        start_minimized: bool = False,
        disable_background_io: bool = False,
    ) -> None:
        super().__init__()
        self.paths = paths
        self.config_mgr = config_mgr
        self.db = db
        self.locations_mgr = locations_mgr
        self.theme_mgr = theme_mgr
        self.config_data = config_data
        self._disable_bg_io = disable_background_io

        load_bundled_fonts(paths.assets_dir)
        lang = (config_data.get("language") or "").strip() or detect_language()
        set_language(lang)
        config_data["language"] = lang
        theme_choice = config_data.get("theme") or "velvet"
        if os_high_contrast_active() and not config_data.get("welcome_seen"):
            theme_choice = "high_contrast"
        pal = self.theme_mgr.apply(theme_choice, lang=lang)
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon(paths.assets_dir))
        self.resize(1240, 820)
        self.setMinimumSize(1040, 640)
        self._apply_direction()

        self._async = _AsyncSignalHelper(self)
        self.bridge = RunnerSignalBridge(self)
        self.telemetry = TelemetryClient(paths.log_file)
        self.advisory_client = IspAdvisoryClient(db)

        cli_path = resolve_cli_path(config_data.get("cli_path")) or str(config_data.get("cli_path") or "")
        self.backend = WindscribeCliBackend(cli_cmd=cli_path, log_fn=self._thread_log)
        self.runner = TestRunner(self.backend, self.db, self.locations_mgr, self.bridge)

        last = config_data.get("last_settings", {})
        self.saved_profiles: dict[str, Any] = dict(config_data.get("saved_profiles") or {})
        self.current_profile_name = "Manual"
        self.selected_keys: set[str] = set(last.get("selected") or [])
        self.client_favs: set[str] = set(last.get("client_favourites") or [])
        self.starred: list[dict[str, Any]] = normalise_starred(last.get("starred_routes") or [])
        self.locations: list[dict[str, Any]] = self.locations_mgr.load_locations()
        self._country_codes = self._build_country_code_map()

        self._active_route: dict[str, Any] | None = None
        self._connected_label: str | None = None
        self._probing_routes: list[dict[str, Any]] | None = None
        self._pending_update: dict[str, Any] | None = None
        self._staged_update_path: Path | None = None
        self._update_downloading = False
        self._update_check_lock = threading.Lock()
        self._update_check_in_flight = False
        self._last_update_check_ts = 0.0
        self._last_update_unreachable = False
        self._notified_tray_update_key = ""
        self._startup_run_orphaned = bool(config_data.get("run_in_progress", False))
        if self._startup_run_orphaned:
            config_data["run_in_progress"] = False
            try:
                self.config_mgr.save(config_data)
            except Exception:
                pass
        self._is_simulated_update = False
        self._sim_timer: QTimer | None = None
        self._coarse_isp: dict[str, str] = {"country": "", "city": "", "isp": "", "asn": ""}
        self._isp_refresh_lock = threading.Lock()
        self._isp_refresh_in_flight = False
        self._isp_last_attempt_ts = 0.0
        self._isp_verified_fp = ""
        self._current_net: NetworkInfo = NetworkInfo(net_fp="")
        self._current_advisory: IspAdvisory | None = None
        self._last_wd_log_offset = self.backend.read_client_log_offset()
        self._last_firewall_state: bool | None = None
        self._poll_disconnect_streak = 0
        self._poll_lock = threading.Lock()
        self._poll_in_flight = False
        self._poll_started_ts = 0.0
        self._poll_seq = 0
        self._last_poll_ts = 0.0
        self._last_poll_log_offset = self.backend.read_client_log_offset()
        self._connected_pill_full = ""
        self._compact_chrome: bool | None = None
        self._active_update_dlg: UpdateDialog | None = None
        self._scope_summary_line = ""
        self._remaining_tests = 0
        self._active_job_event = "run_finished"
        self._active_job_mode = "manual"
        self._active_log_offset = 0
        self._active_connect_log_offset = 0
        self._active_run_timeout_s = 25
        self._active_run_started_ts = 0.0

        self.watchdog = TunnelWatchdog(
            check_fn=lambda: bool(probe_https(timeout=3.0).get("ok")),
            candidates_fn=self._watchdog_candidates,
            on_failover=self._on_watchdog_failover,
            on_event=self.bridge.emit_watchdog,
            status_fn=self._watchdog_status_probe,
            net_check_fn=lambda: bool(probe_https(timeout=2.5).get("ok")),
        )

        self.results_model = ResultsTableModel(pal, paths.assets_dir, self._country_codes, best_mode=False)
        self.best_model = ResultsTableModel(pal, paths.assets_dir, self._country_codes, best_mode=True)
        self.starred_model = StarredTableModel(pal, paths.assets_dir, self._country_codes)

        self._build_ui(pal)
        self._connect_signals()
        self._load_initial_data()

        self.tray = TrayManager(
            self,
            app_icon(paths.assets_dir),
            on_show=self._restore_from_tray,
            on_quick_find=self.start_quick_find,
            on_disconnect=self.disconnect_vpn,
            on_exit=self._force_quit,
            on_update=self._on_tray_update_triggered,
        )
        self.tray.set_visible(bool(last.get("minimize_to_tray")))

        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._on_poll_tick)
        self._poll_timer.start(4000)

        if start_minimized and self.tray.is_supported():
            QTimer.singleShot(0, self.hide)

        if not self._disable_bg_io:
            QTimer.singleShot(350, self._startup_background_tasks)

        self.theme_mgr.themeChanged.connect(self._on_theme_changed)

    def _build_country_code_map(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for loc in self.locations:
            c = loc.get("country", "")
            cc = loc.get("country_code", "")
            if c and cc and c not in out:
                out[c] = cc
        return out

    def _apply_direction(self) -> None:
        lang = self.config_data.get("language", "en")
        rtl = lang == "fa"
        direction = Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setLayoutDirection(direction)
            app.setFont(ui_font(lang, 10))
        self.setLayoutDirection(direction)

    # ---------------- UI Construction ----------------
    def _build_ui(self, pal: ThemePalette) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        shell = QHBoxLayout(central)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        self.nav = NavigationSidebar(self.paths.assets_dir, pal, central)
        self.nav.set_expanded(bool(self.config_data.get("sidebar_open", True)), emit=False)
        shell.addWidget(self.nav)

        right_wrap = QWidget(central)
        right_lay = QVBoxLayout(right_wrap)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)
        shell.addWidget(right_wrap, 1)

        # --- Top Command Bar ---
        self._top_bar = QFrame(right_wrap)
        self._top_bar.setObjectName("TopBar")
        hdr = QHBoxLayout(self._top_bar)
        hdr.setContentsMargins(20, 12, 20, 12)
        hdr.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self._lbl_header_title = QLabel(t("nav_dashboard"), self._top_bar)
        self._lbl_header_title.setStyleSheet("font-size: 17px; font-weight: 700;")
        self._lbl_header_sub = QLabel("", self._top_bar)
        self._lbl_header_sub.setProperty("role", "muted")
        self._lbl_header_sub.setStyleSheet("font-size: 11.5px;")
        title_col.addWidget(self._lbl_header_title)
        title_col.addWidget(self._lbl_header_sub)
        hdr.addLayout(title_col, 1)

        self._btn_connected_pill = QPushButton("", self._top_bar)
        self._btn_connected_pill.setProperty("variant", "good")
        self._btn_connected_pill.setMaximumWidth(185)
        self._btn_connected_pill.setVisible(False)
        self._btn_connected_pill.clicked.connect(self._on_connected_pill_clicked)
        hdr.addWidget(self._btn_connected_pill)

        self.network_scope = NetworkScopeWidget(self._top_bar, pal)
        hdr.addWidget(self.network_scope)

        self.btn_disconnect = ActionButton(esc_amp(t("disconnect")), "power", pal.TEXT_2, 14, self._top_bar)
        self.btn_disconnect.setToolTip(t("disconnect_tip"))
        self.btn_quick = ActionButton(esc_amp(t("quick_find")), "zap", pal.GOOD_TEXT, 14, self._top_bar)
        self.btn_quick.setProperty("variant", "good")
        self.btn_quick.setToolTip(t("quick_find_tip"))
        self.btn_start = ActionButton(esc_amp(t("start")), "play", pal.ON_ACCENT, 14, self._top_bar)
        self.btn_start.setProperty("variant", "primary")
        self.btn_start.setToolTip(t("start_tip"))
        self.btn_stop = ActionButton(esc_amp(t("stop")), "square", pal.BAD_TEXT, 13, self._top_bar)
        self.btn_stop.setProperty("variant", "danger")
        self.btn_stop.setToolTip(t("stop_tip"))
        self.btn_stop.setVisible(False)

        for b in (self.btn_disconnect, self.btn_quick, self.btn_start, self.btn_stop):
            b.setFixedHeight(32)
            hdr.addWidget(b)
        self._sync_topbar_widths()
        right_lay.addWidget(self._top_bar)

        # --- Multi-Page Body ---
        body_wrap = QWidget(right_wrap)
        body_lay = QVBoxLayout(body_wrap)
        body_lay.setContentsMargins(20, 16, 20, 16)
        body_lay.setSpacing(0)
        right_lay.addWidget(body_wrap, 1)

        self.page_stack = QStackedWidget(body_wrap)
        body_lay.addWidget(self.page_stack, 1)

        # Page 0: Dashboard (Hero + StatsStrip + Results/Best segmented table)
        dash = QWidget(self.page_stack)
        dash_lay = QVBoxLayout(dash)
        dash_lay.setContentsMargins(0, 0, 0, 0)
        dash_lay.setSpacing(12)

        self.hero = HeroStatusCard(self.paths.assets_dir, pal, dash)
        dash_lay.addWidget(self.hero)

        self.stats_strip = StatsStrip(pal, dash)
        dash_lay.addWidget(self.stats_strip)

        self._bar_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._bar_layout.setContentsMargins(0, 0, 0, 0)
        self._bar_layout.setSpacing(10)
        self.tab_bar = SegmentedControl(
            pal,
            dash,
            accent_active=False,
            items=[
                ("results", t("tab_results")),
                ("best", t("tab_best")),
                ("starred", t("tab_starred")),
                ("log", t("tab_log")),
            ],
        )

        self.toolbar_stack = QStackedWidget(dash)
        self.toolbar_stack.setMaximumHeight(38)

        self.results_view = ResultsView(self.results_model, best_mode=False, palette=pal, parent=dash)
        self.best_view = ResultsView(self.best_model, best_mode=True, palette=pal, parent=dash)
        self.starred_view = StarredView(self.starred_model, palette=pal, parent=dash)
        self.log_view = LogView(pal, dash)

        self.tab_stack = QStackedWidget(dash)
        for view in (self.results_view, self.best_view, self.starred_view, self.log_view):
            self.tab_stack.addWidget(view)
            self.toolbar_stack.addWidget(view.toolbar)

        self._bar_layout.addWidget(self.tab_bar, 0)
        self._bar_layout.addWidget(self.toolbar_stack, 1)
        dash_lay.addLayout(self._bar_layout)
        dash_lay.addWidget(self.tab_stack, 1)

        # Pages 1..2
        self.setup_view = SetupView(pal, self.page_stack)
        self.insights = self.setup_view.insights
        self.settings_view = SettingsView(pal, self.page_stack)

        for page in (dash, self.setup_view, self.settings_view):
            self.page_stack.addWidget(page)

        self.toast = ToastOverlay(right_wrap, pal)
        self.modal_host = ModalOverlayHost(self, pal)
        self._tour_overlay = SpotlightTourOverlay(self, pal)
        self._refresh_action_icons(pal)

    def _sync_topbar_widths(self) -> None:
        self.btn_start.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_start.set_reserved_texts((t("start"), t("start_n", n="99,999")))
        self.btn_stop.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_stop.set_reserved_texts((t("stop"), t("stopping")))

    def _on_connected_pill_clicked(self) -> None:
        self.switch_page(0)
        self.tab_bar.setCurrentIndex(0, emit=True)

    def _refresh_action_icons(self, pal: ThemePalette) -> None:
        self.btn_disconnect.set_vector_icon("power", pal.TEXT_2, 14)
        self.btn_quick.set_vector_icon("zap", pal.GOOD_TEXT, 14)
        self.btn_start.set_vector_icon("play", pal.ON_ACCENT, 14)
        self.btn_stop.set_vector_icon("square", pal.BAD_TEXT, 13)

    def _connect_signals(self) -> None:
        self.nav.pageSelected.connect(self.switch_page)
        self.nav.collapseToggled.connect(self._on_nav_collapsed)
        self.nav.updatePillClicked.connect(self.handle_update_pill_click)
        self.nav.feedbackRequested.connect(self.open_feedback_dialog)
        self.nav.welcomeRequested.connect(self.open_welcome_wizard)
        self.nav.firewallToggleRequested.connect(self.toggle_firewall)
        self.nav.rotateIpRequested.connect(self.rotate_ip)
        self._tour_overlay.finished.connect(lambda: self.switch_page(0))

        self.tab_bar.currentChanged.connect(self._on_tab_changed)
        self.stats_strip.cellClicked.connect(self._on_stat_cell_clicked)

        self.setup_view.saveProfileRequested.connect(self.prompt_save_profile)
        self.setup_view.loadProfileRequested.connect(self.load_profile)
        self.setup_view.deleteProfileRequested.connect(self.delete_profile)
        self.setup_view.sharePresetRequested.connect(self.export_profile)
        self.setup_view.loadPresetRequested.connect(self.import_profile)
        self.setup_view.chooseLocationsRequested.connect(self.open_location_picker)
        self.setup_view.updateLocationsRequested.connect(self.update_locations_async)
        self.setup_view.smartProbeRequested.connect(self.start_smart_probe)
        self.setup_view.protocol_list.portsRequested.connect(self.open_port_selector)
        self.setup_view.settingsChanged.connect(self._on_settings_changed)

        self.settings_view.themeChanged.connect(self.switch_theme)
        self.settings_view.languageChanged.connect(self.switch_language)
        self.settings_view.browseCliRequested.connect(self.browse_cli)
        self.settings_view.firewallToggleRequested.connect(self.toggle_firewall)
        self.settings_view.rotateIpRequested.connect(self.rotate_ip)
        self.settings_view.settingsChanged.connect(self._on_settings_changed)
        self.settings_view.watchdogToggled.connect(self._on_watchdog_toggled)
        self.settings_view.qualityToggled.connect(self._on_quality_toggled)
        self.settings_view.trayToggled.connect(lambda on: self.tray.set_visible(on))
        self.settings_view.reducedMotionToggled.connect(self._on_reduced_motion_toggled)
        self.settings_view.checkUpdatesRequested.connect(self.check_updates_manual)
        self.settings_view.openReleasesRequested.connect(lambda: QDesktopServices.openUrl(QUrl(RELEASES_PAGE_URL)))

        self.btn_quick.clicked.connect(self.start_quick_find)
        self.btn_start.clicked.connect(self.start_manual_run)
        self.btn_stop.clicked.connect(self.stop_run)
        self.btn_disconnect.clicked.connect(self.disconnect_vpn)
        self.network_scope.scopeChanged.connect(self._on_network_scope_changed)
        self.network_scope.manageClicked.connect(self.open_network_manager)

        self.hero.connectRequested.connect(self.connect_route)
        self.hero.disconnectRequested.connect(self.disconnect_vpn)
        self.hero.stopRequested.connect(self.stop_run)
        self.hero.starToggled.connect(self._toggle_single_star)
        self.hero.switchFasterRequested.connect(self.switch_faster_route)
        self.hero.quickFindRequested.connect(self.start_quick_find)
        self.hero.smartProbeRequested.connect(self.start_smart_probe)
        self.insights.applyAdvisoryRequested.connect(self._apply_isp_advisory)
        self.insights.advisoryWindowChanged.connect(self._on_advisory_window_changed)

        self.results_view.exportCsvRequested.connect(self.export_csv)
        for view in (self.results_view, self.best_view):
            view.connectRequested.connect(self.connect_route)
            view.testSelectedRequested.connect(self.test_routes)
            view.starToggleRequested.connect(self._set_routes_starred)
            view.toastRequested.connect(self.show_toast)
        self.best_view.bestPerCountryToggled.connect(self._on_best_per_country_toggled)

        self.starred_view.connectRequested.connect(self.connect_route)
        self.starred_view.connectBestRequested.connect(self.connect_best_starred)
        self.starred_view.testStarredRequested.connect(self.test_starred_routes)
        self.starred_view.syncWindscribeRequested.connect(self.sync_windscribe_to_starred)
        self.starred_view.unstarRequested.connect(lambda rows: self._set_routes_starred(rows, False))
        self.starred_view.exportRequested.connect(self.export_starred)
        self.starred_view.importRequested.connect(self.import_profile)
        self.starred_view.toastRequested.connect(self.show_toast)

        self.log_view.supportReportRequested.connect(self.save_support_report)
        self.log_view.feedbackRequested.connect(self.open_feedback_dialog)
        self.log_view.toastRequested.connect(self.show_toast)

        self.bridge.logEmitted.connect(self._append_log)
        self.bridge.phaseChanged.connect(self.hero.phase_bar.set_phase)
        self.bridge.testStarted.connect(self._on_test_started)
        self.bridge.resultAdded.connect(self._on_result_added)
        self.bridge.toastRequested.connect(self.show_toast)
        self.bridge.jobFinished.connect(self._on_job_finished)
        self.bridge.connectFinished.connect(self._on_connect_finished)
        self.bridge.disconnectFinished.connect(self._on_disconnect_finished)
        self.bridge.watchdogEvent.connect(self._on_watchdog_event)

    def switch_page(self, idx: int) -> None:
        if not (0 <= idx < self.page_stack.count()):
            return
        self.page_stack.setCurrentIndex(idx)
        self.nav.set_current_page(idx)
        self._refresh_page_header()

    def _refresh_page_header(self) -> None:
        idx = self.page_stack.currentIndex()
        if self.runner.running and idx == 0:
            return
        _icon, title_key = NAV_PAGES[idx]
        self._lbl_header_title.setText(t(title_key))
        if self._scope_summary_line:
            self._lbl_header_sub.setText(t("ready_sub", scope=self._scope_summary_line, n=num(self._remaining_tests)))
        else:
            self._lbl_header_sub.setText("")

    def _on_reduced_motion_toggled(self, on: bool) -> None:
        set_reduced_motion(on)
        self.hero.sync_motion_state()

    def _sync_connected_pill_text(self) -> None:
        if not self._connected_pill_full:
            return
        short = self._connected_pill_full.split(" · ", 1)[0]
        fm = QFontMetricsF(self._btn_connected_pill.font())
        max_px = 148 if not self._compact_chrome else 124
        elided = fm.elidedText(short, Qt.TextElideMode.ElideRight, max_px)
        self._btn_connected_pill.setText(f"●  {elided}")

    def _sync_responsive_chrome(self, *, force: bool = False) -> None:
        sidebar_w = 216 if self.nav.is_expanded() else 58
        avail_w = self.width() - sidebar_w
        compact = avail_w < 930
        if not force and compact == self._compact_chrome:
            return
        self._compact_chrome = compact
        # Note: Qt6 automatically mirrors QBoxLayout.LeftToRight when layoutDirection is RightToLeft.
        self._bar_layout.setDirection(QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight)
        self._lbl_header_sub.setVisible(not compact)
        if compact:
            self.btn_disconnect.setText("")
            self.btn_disconnect.setFixedWidth(36)
            self.btn_start.set_reserved_texts((t("start"),))
            self.btn_start.setText(esc_amp(t("start")))
            tip_cnt = t("start_n", n=num(self._remaining_tests)) if self._remaining_tests > 0 else t("start")
            self.btn_start.setToolTip(f"{tip_cnt} · {t('start_tip')}")
        else:
            self.btn_disconnect.setMinimumWidth(0)
            self.btn_disconnect.setMaximumWidth(16777215)
            self.btn_disconnect.setText(esc_amp(t("disconnect")))
            self._sync_topbar_widths()
            start_lbl = t("start_n", n=num(self._remaining_tests)) if self._remaining_tests > 0 else t("start")
            self.btn_start.setText(esc_amp(start_lbl))
            self.btn_start.setToolTip(t("start_tip"))
        self._sync_connected_pill_text()

    def _on_nav_collapsed(self, expanded: bool) -> None:
        self.config_data["sidebar_open"] = expanded
        self._sync_responsive_chrome(force=True)
        self.save_all_config()

    def _on_tab_changed(self, idx: int) -> None:
        self.tab_stack.setCurrentIndex(idx)
        self.toolbar_stack.setCurrentIndex(idx)

    def _on_stat_cell_clicked(self, key: str) -> None:
        self.switch_page(0)
        if key == "stat_connected":
            self.tab_bar.setCurrentIndex(0, emit=True)
            self.results_view.set_status_filter("connected")
        elif key == "stat_failed":
            self.tab_bar.setCurrentIndex(0, emit=True)
            self.results_view.set_status_filter("failed")
        elif key == "stat_best":
            self.tab_bar.setCurrentIndex(1, emit=True)

    def _load_initial_data(self) -> None:
        self._apply_settings_to_ui(self.config_data.get("last_settings", {}))
        saved_cli = str(self.config_data.get("cli_path") or "").strip()
        auto_cli = resolve_cli_path("") or ""
        display_cli = saved_cli or (os.path.normpath(auto_cli) if auto_cli else "")
        self.settings_view.entry_cli.setText(display_cli)
        self.setup_view.set_profiles(sorted(self.saved_profiles.keys()))
        self.settings_view.set_theme_selection(self.theme_mgr.name)
        self.settings_view.set_language_selection(self.config_data.get("language", "en"))

        rows = self.db.fetch_all_results()
        self.results_model.load_rows(rows)
        self.best_model.load_rows(rows)
        self._sync_starred_views()
        self._refresh_cli_status()
        self._update_scope_preview()
        self._refresh_hero_and_insights()

        cached_adv = self.advisory_client.load_cached()
        if cached_adv and self._coarse_isp.get("isp"):
            self._current_advisory = self.advisory_client.get_for_isp(self._coarse_isp["isp"])
            self.insights.set_advisory(self._current_advisory)

    # ---------------- Keyboard Shortcuts ----------------
    def keyPressEvent(self, event: QKeyEvent) -> None:
        mods = event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        key = event.key()

        if key == Qt.Key.Key_F5 or (ctrl and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            self.start_manual_run()
            return
        if key == Qt.Key.Key_Escape:
            if self._tour_overlay.isVisible():
                self._tour_overlay.stop()
                return
            if self.runner.running:
                self.stop_run()
                return
        if ctrl and key == Qt.Key.Key_L:
            self.open_location_picker()
            return
        if ctrl and key == Qt.Key.Key_B:
            nxt = not self.nav.is_expanded()
            self.nav.set_expanded(nxt, emit=True)
            return
        if ctrl and key == Qt.Key.Key_S:
            self.prompt_save_profile()
            return
        if ctrl and key == Qt.Key.Key_E:
            self.export_csv()
            return
        if ctrl and key in (Qt.Key.Key_1, Qt.Key.Key_2, Qt.Key.Key_3):
            self.switch_page(key - Qt.Key.Key_1)
            return
        if ctrl and key == Qt.Key.Key_F:
            if self.page_stack.currentIndex() == 0:
                tidx = self.tab_bar.currentIndex()
                if tidx == 0:
                    self.results_view.focus_search()
                elif tidx == 1:
                    self.best_view.focus_search()
                elif tidx == 2:
                    self.starred_view.focus_search()
            return
        if ctrl and key == Qt.Key.Key_A:
            fw = QApplication.focusWidget()
            if not isinstance(fw, (type(self.results_view.entry_search), type(self.log_view.txt))):
                if self.page_stack.currentIndex() == 0:
                    tidx = self.tab_bar.currentIndex()
                    if tidx == 0:
                        self.results_view.select_all_rows()
                    elif tidx == 1:
                        self.best_view.select_all_rows()
                    elif tidx == 2:
                        self.starred_view.select_all_rows()
                    return
        if key == Qt.Key.Key_Delete and self.page_stack.currentIndex() == 0 and self.tab_bar.currentIndex() == 2:
            self.starred_view.delete_selected()
            return
        super().keyPressEvent(event)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if (
            event.type() == QEvent.Type.ActivationChange
            and self.isActiveWindow()
            and not self._disable_bg_io
            and not self.runner.running
        ):
            self._ensure_poll_timer_active()
            if (time.monotonic() - self._last_poll_ts) >= 1.2:
                self._on_poll_tick()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_bar_layout"):
            self._sync_responsive_chrome()
        if hasattr(self, "toast"):
            self.toast.reposition()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.settings_view.chk_tray.isChecked() and self.tray.is_supported() and self.isVisible():
            event.ignore()
            self.hide()
            return
        if self.runner.running:
            if not self.modal_host.ask_confirm(t("quit"), t("quit_q"), confirm_text=t("quit"), danger=True):
                event.ignore()
                return
        self._shutdown()
        event.accept()
        QApplication.quit()

    def _force_quit(self) -> None:
        self._shutdown()
        QApplication.quit()

    def _shutdown(self) -> None:
        self._async.close()
        self._poll_timer.stop()
        if self._sim_timer is not None:
            self._sim_timer.stop()
            self._sim_timer.deleteLater()
            self._sim_timer = None
        self.modal_host.close_all()
        self.watchdog.stop()
        self.runner.stop()
        self.runner.cleanup()
        self.tray.stop()
        self.config_data["run_in_progress"] = False
        self.save_all_config()
        self.db.close()

    def present_window(self) -> None:
        if self.isMinimized():
            self.showNormal()
        elif not self.isVisible():
            self.show()
        self.setWindowState((self.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive)
        self.raise_()
        self.activateWindow()

    def _restore_from_tray(self) -> None:
        self.present_window()

    # ---------------- Config & Settings ----------------
    def _gather_settings(self) -> dict[str, Any]:
        order, protos_cfg = self.setup_view.protocol_list.export_state()
        return {
            "timeout": self.settings_view.entry_timeout.text().strip(),
            "settle": self.settings_view.entry_settle.text().strip(),
            "ping_host": self.settings_view.entry_ping_host.text().strip(),
            "ping_count": self.settings_view.entry_ping_count.text().strip(),
            "selected": sorted(self.selected_keys),
            "starred_routes": list(self.starred),
            "client_favourites": sorted(self.client_favs),
            "filter_favourites": self.setup_view.chk_filter_favs.isChecked(),
            "filter_free": self.setup_view.chk_filter_free.isChecked(),
            "best_per_country": self.best_view.chk_per_country.isChecked() if self.best_view.chk_per_country else False,
            "parallel_workers": clamp_workers(self.settings_view.combo_workers.currentData()),
            "resume": self.settings_view.chk_resume.isChecked(),
            "random_cities": self.settings_view.chk_shuffle.isChecked(),
            "chaos_mode": self.settings_view.chk_chaos.isChecked(),
            "stop_on_success": self.settings_view.chk_stop_success.isChecked(),
            "quality_check": self.settings_view.chk_quality.isChecked(),
            "watchdog_enabled": self.settings_view.chk_watchdog.isChecked(),
            "minimize_windscribe": self.settings_view.chk_min_ws.isChecked(),
            "minimize_to_tray": self.settings_view.chk_tray.isChecked(),
            "reduced_motion": "on" if self.settings_view.chk_reduced_motion.isChecked() else "off",
            "use_isp_advisory": self.settings_view.chk_advisory.isChecked(),
            "advisory_window": self.config_data.get("last_settings", {}).get("advisory_window", "48h"),
            "network_scope": self.network_scope.current_scope(),
            "priority_order": order,
            "protocols": protos_cfg,
        }

    def _apply_settings_to_ui(self, s: dict[str, Any]) -> None:
        self.setup_view._updating = True
        self.settings_view._updating = True
        try:
            self.settings_view.entry_timeout.setText(str(s.get("timeout", "25")))
            self.settings_view.entry_settle.setText(str(s.get("settle", "1")))
            self.settings_view.entry_ping_host.setText(str(s.get("ping_host", "1.1.1.1")))
            self.settings_view.entry_ping_count.setText(str(s.get("ping_count", "5")))
            self.selected_keys = set(s.get("selected") or [])
            self.setup_view.chk_filter_favs.setChecked(bool(s.get("filter_favourites", False)))
            self.setup_view.chk_filter_free.setChecked(bool(s.get("filter_free", False)))
            self.settings_view.chk_resume.setChecked(bool(s.get("resume", False)))
            self.settings_view.chk_shuffle.setChecked(bool(s.get("random_cities", True)))
            self.settings_view.chk_chaos.setChecked(bool(s.get("chaos_mode", False)))
            self.settings_view.chk_stop_success.setChecked(bool(s.get("stop_on_success", False)))
            q_on = bool(s.get("quality_check", True))
            self.settings_view.chk_quality.setChecked(q_on)
            self.settings_view.chk_watchdog.setChecked(bool(s.get("watchdog_enabled", False)))
            self.settings_view.chk_min_ws.setChecked(bool(s.get("minimize_windscribe", True)))
            self.settings_view.chk_tray.setChecked(bool(s.get("minimize_to_tray", False)))
            self.settings_view.chk_advisory.setChecked(bool(s.get("use_isp_advisory", True)))
            rm_on = s.get("reduced_motion") == "on"
            self.settings_view.chk_reduced_motion.setChecked(rm_on)
            set_reduced_motion(rm_on)

            w_idx = self.settings_view.combo_workers.findData(clamp_workers(s.get("parallel_workers", 1)))
            self.settings_view.combo_workers.setCurrentIndex(max(0, w_idx))

            self.setup_view.protocol_list.load_state(
                list(s.get("priority_order") or DEFAULT_PROTOCOLS.keys()),
                dict(s.get("protocols") or {}),
            )

            bpc = bool(s.get("best_per_country", False))
            if self.best_view.chk_per_country:
                self.best_view.chk_per_country.setChecked(bpc)
            self.best_model.set_best_per_country(bpc)

            scope = str(s.get("network_scope") or "all")
            self.results_model.set_network_scope(scope)
            self.best_model.set_network_scope(scope)
            self._on_quality_toggled(q_on)
        finally:
            self.setup_view._updating = False
            self.settings_view._updating = False

    def save_all_config(self) -> None:
        self.config_data["last_settings"] = self._gather_settings()
        raw_cli = self.settings_view.entry_cli.text().strip()
        auto_cli = resolve_cli_path("") or ""
        if (
            raw_cli
            and auto_cli
            and os.path.normcase(os.path.normpath(raw_cli)) == os.path.normcase(os.path.normpath(auto_cli))
            and not str(self.config_data.get("cli_path") or "").strip()
        ):
            self.config_data["cli_path"] = ""
        else:
            self.config_data["cli_path"] = raw_cli
        self.config_data["sidebar_open"] = self.nav.is_expanded()
        self.config_data["theme"] = self.theme_mgr.name
        self.config_mgr.save(self.config_data)

    def _on_settings_changed(self) -> None:
        self._update_scope_preview()
        self.save_all_config()

    def _on_quality_toggled(self, on: bool) -> None:
        self.hero.set_speed_visible(on)
        self.results_view.set_speed_visible(on)
        self.best_view.set_speed_visible(on)
        self.starred_view.set_speed_visible(on)

    def _on_best_per_country_toggled(self, on: bool) -> None:
        self.best_model.set_best_per_country(on)
        self.save_all_config()

    # ---------------- Theme & Language Live Switching ----------------
    def switch_theme(self, theme_name: str) -> None:
        self.theme_mgr.apply(theme_name, lang=self.config_data.get("language", "en"))
        self.config_data["theme"] = self.theme_mgr.name
        self.config_data["high_contrast"] = self.theme_mgr.name == "high_contrast"
        self.save_all_config()

    def _on_theme_changed(self, pal: ThemePalette) -> None:
        apply_windows_titlebar_tint(self, pal)
        self.nav.apply_palette(pal)
        self.network_scope.apply_palette(pal)
        self.hero.apply_palette(pal)
        self.tab_bar.apply_palette(pal)
        self.stats_strip.apply_palette(pal)
        self.setup_view.apply_palette(pal)
        self.settings_view.apply_palette(pal)
        self.results_view.apply_palette(pal)
        self.best_view.apply_palette(pal)
        self.starred_view.apply_palette(pal)
        self.log_view.apply_palette(pal)
        self.toast.apply_palette(pal)
        self.modal_host.apply_palette(pal)
        self._tour_overlay.apply_palette(pal)
        self.results_model.set_palette(pal)
        self.best_model.set_palette(pal)
        self.starred_model.set_palette(pal)
        self._refresh_action_icons(pal)
        self._refresh_cli_status()

    def switch_language(self, lang: str) -> None:
        if self.runner.running:
            self.show_toast(t("lang_busy"), "warn")
            self.settings_view.set_language_selection(self.config_data.get("language", "en"))
            return
        set_language(lang)
        self.config_data["language"] = lang
        self.settings_view.set_language_selection(lang)
        self._apply_direction()
        self.theme_mgr.apply(self.theme_mgr.name, lang=lang)
        self.retranslate_ui()
        self.save_all_config()

    def retranslate_ui(self) -> None:
        self.nav.retranslate()
        self.setup_view.retranslate()
        self.settings_view.retranslate()
        self.hero.retranslate()
        self.stats_strip.retranslate()
        self.network_scope.retranslate()
        self.results_view.retranslate()
        self.best_view.retranslate()
        self.starred_view.retranslate()
        self.log_view.retranslate()
        self.tray.retranslate()
        self._tour_overlay.retranslate()

        for idx, tkey in enumerate(("tab_results", "tab_best", "tab_starred", "tab_log")):
            self.tab_bar.setTabText(idx, t(tkey))
        self.btn_quick.setText(esc_amp(t("quick_find")))
        self.btn_stop.setText(esc_amp(t("stop")))
        self.btn_stop.setToolTip(t("stop_tip"))
        self.btn_disconnect.setText(esc_amp(t("disconnect")))
        self._sync_topbar_widths()
        self._sync_responsive_chrome(force=True)
        self._update_scope_preview()
        self._refresh_cli_status()
        self._refresh_hero_and_insights()

    # ---------------- Scope & Locations ----------------
    def _all_favourite_keys(self) -> set[str]:
        starred_locs = {f"{r.get('city', '')}|{r.get('node', '')}" for r in self.starred if r.get("city")}
        return set(self.client_favs) | starred_locs

    def scope_locations(self) -> list[dict[str, Any]]:
        fav_only = self.setup_view.chk_filter_favs.isChecked()
        free_only = self.setup_view.chk_filter_free.isChecked()
        fav_keys = self._all_favourite_keys() if fav_only else set()
        out = []
        for loc in self.locations:
            lk = location_key(loc)
            if self.selected_keys and lk not in self.selected_keys:
                continue
            if fav_only and lk not in fav_keys:
                continue
            if free_only and not loc.get("is_free"):
                continue
            out.append(loc)
        return out

    def _update_scope_preview(self) -> None:
        locs = self.scope_locations()
        plan = self.setup_view.protocol_list.work_plan()
        n_routes = sum(len(ports) for ports in plan.values())
        total = len(locs) * n_routes
        if self.settings_view.chk_resume.isChecked():
            net_fp = self._current_net.net_fp or None
            tested = self.db.tested_route_keys(net_fp=net_fp)
            remaining = sum(
                1
                for loc in locs
                for proto, ports in plan.items()
                for port in ports
                if (loc.get("location", ""), loc["city"], loc["country"], proto, int(port)) not in tested
            )
        else:
            remaining = total

        countries = len({l["country"] for l in locs})
        if not self.locations:
            summary = t("no_list_hint")
        elif not self.selected_keys:
            summary = f"{t('all_servers')} ({num(len(locs))})"
        elif countries == 1:
            summary = t("servers_in_one", n=num(len(locs)))
        else:
            summary = t("servers_in", n=num(len(locs)), c=num(countries))

        math_str = t("scope_math", s=num(len(locs)), r=num(n_routes))
        self.setup_view.set_scope_summary(f"{summary}\n{math_str}")
        self._scope_summary_line = summary
        self._remaining_tests = remaining
        self._sync_responsive_chrome(force=True)
        self._refresh_page_header()

    def open_location_picker(self) -> None:
        if self.runner.running:
            self.show_toast(t("wait_run"), "warn")
            return
        dlg = LocationPickerDialog(
            self,
            self.paths.assets_dir,
            self.locations,
            self.selected_keys,
            self._all_favourite_keys(),
            palette=self.theme_mgr.palette,
            on_sync_favs=self.refresh_favourites_async,
            on_update_list=self.update_locations_async,
            on_star_keys=self._star_locations_without_route,
            show_favourites=self.setup_view.chk_filter_favs.isChecked(),
            show_free=self.setup_view.chk_filter_free.isChecked(),
        )
        if self.modal_host.exec_dialog(dlg):
            self.selected_keys = dlg.selected_keys()
            self._update_scope_preview()
            self.save_all_config()

    def open_port_selector(self, proto: str) -> None:
        ports = self.setup_view.protocol_list.ports_for(proto)
        dlg = PortSelectorDialog(self, proto, ports, self.theme_mgr.palette)
        if self.modal_host.exec_dialog(dlg):
            self.setup_view.protocol_list.set_ports_for(proto, dlg.result_ports())
            self._update_scope_preview()
            self.save_all_config()

    # ---------------- Validation & Runs ----------------
    def _validate_timing(self) -> tuple[int, int, str, int] | None:
        def _int_in(text: str, lo: int, hi: int, name_key: str) -> int | None:
            try:
                v = int(text.strip())
            except ValueError:
                v = -1
            if not (lo <= v <= hi):
                self.show_toast(t("must_be_number", name=t(name_key), a=lo, b=hi), "warn")
                return None
            return v

        timeout = _int_in(self.settings_view.entry_timeout.text(), 3, 300, "name_timeout")
        if timeout is None:
            return None
        settle = _int_in(self.settings_view.entry_settle.text(), 0, 60, "name_settle")
        if settle is None:
            return None
        ping_count = _int_in(self.settings_view.entry_ping_count.text(), 1, 20, "name_pings")
        if ping_count is None:
            return None
        ping_host = self.settings_view.entry_ping_host.text().strip()
        if not valid_ping_host(ping_host):
            self.show_toast(t("bad_host"), "warn")
            return None
        return timeout, settle, ping_host, ping_count

    def _set_running_ui(self, running: bool) -> None:
        self.setup_view.set_running_locked(running)
        self.settings_view.set_running_locked(running)
        self.btn_start.setVisible(not running)
        self.btn_stop.setVisible(running)
        self.btn_quick.setEnabled(not running)
        self.btn_disconnect.setEnabled(not running)
        self.results_view.set_running(running)
        self.best_view.set_running(running)
        self.starred_view.set_running(running)

    def _refresh_cli_status(self) -> str | None:
        auto_cli = resolve_cli_path("") or ""
        if (
            not self.settings_view.entry_cli.text().strip()
            and auto_cli
            and not self.settings_view.entry_cli.hasFocus()
        ):
            self.settings_view.entry_cli.setText(os.path.normpath(auto_cli))
        resolved = resolve_cli_path(self.settings_view.entry_cli.text())
        ok = bool(resolved)
        if resolved and not self.runner.running:
            self.backend.cli_cmd = resolved
        self.settings_view.set_detected_cli_hint(os.path.normpath(resolved) if resolved else "", DEFAULT_CLI)
        self.nav.set_cli_ready(ok)
        return resolved

    def browse_cli(self) -> None:
        filt = "windscribe-cli (windscribe-cli.exe);;All (*.*)" if os.name == "nt" else "All (*)"
        path, _ = QFileDialog.getOpenFileName(self, t("locate_cli"), "", filt)
        if path:
            self.settings_view.entry_cli.setText(os.path.normpath(path))
            if self._refresh_cli_status():
                self.show_toast(t("cli_found"), "success", 2200)
            self.save_all_config()

    def _start_job(
        self,
        *,
        routes: list[dict[str, Any]] | None = None,
        force_stop_on_success: bool | None = None,
        overrides: dict[str, Any] | None = None,
        probe_candidates: list[dict[str, Any]] | None = None,
    ) -> None:
        if self.runner.running:
            return
        if not self._refresh_cli_status():
            self.show_toast(t("set_cli_path"), "warn")
            return
        ov = overrides or {}
        plan = self.setup_view.protocol_list.work_plan()
        if routes is None and not plan:
            self.show_toast(t("need_protocol"), "warn")
            return
        validated = self._validate_timing()
        if validated is None:
            return
        timeout, settle, ping_host, ping_count = validated

        if routes is None and not probe_candidates and not self.settings_view.chk_resume.isChecked():
            existing = self.db.count_results(self._current_net.net_fp or None)
            if existing > 0:
                if not self.modal_host.ask_confirm(
                    t("start_fresh"),
                    t("start_fresh_q", n=num(existing)),
                    confirm_text=t("start_fresh"),
                    danger=True,
                ):
                    return
                self.db.clear_results(self._current_net.net_fp or None)
                rows = self.db.fetch_all_results()
                self.results_model.load_rows(rows)
                self.best_model.load_rows(rows)
                self._refresh_hero_and_insights()

        self.watchdog.stop()
        locs = self.scope_locations()
        keys = {location_key(l) for l in locs}
        scoped = bool(self.selected_keys or self.setup_view.chk_filter_favs.isChecked() or self.setup_view.chk_filter_free.isChecked())
        opts: dict[str, Any] = {
            "routes": routes,
            "keys": keys,
            "scoped": scoped,
            "resume": (routes is None and not probe_candidates and self.settings_view.chk_resume.isChecked()),
            "timeout": ov.get("timeout", timeout),
            "settle": ov.get("settle", settle),
            "ping_host": ping_host,
            "ping_count": ov.get("ping_count", ping_count),
            "random_cities": self.settings_view.chk_shuffle.isChecked(),
            "chaos_mode": ov.get("chaos_mode", self.settings_view.chk_chaos.isChecked()),
            "stop_on_success": force_stop_on_success if force_stop_on_success is not None else self.settings_view.chk_stop_success.isChecked(),
            "quality_check": ov.get("quality_check", self.settings_view.chk_quality.isChecked()),
            "min_speed_mbps": 0.5,
            "minimize_windscribe": self.settings_view.chk_min_ws.isChecked(),
            "parallel_workers": (
                clamp_workers(self.settings_view.combo_workers.currentData())
                if self.settings_view.is_docker_ready()
                else 1
            ),
            "probe_candidates": probe_candidates,
            "profile_name": self.current_profile_name,
            "net_fp": self._current_net.net_fp,
            "quick_find": bool(ov.get("quick_find")),
            "advisory_combos": ov.get("advisory_combos") or [],
        }

        log_off = self._snapshot_log_offset()
        if self.runner.start(plan, opts):
            self.config_data["run_in_progress"] = True
            self.save_all_config()
            self._active_log_offset = log_off
            self._active_run_timeout_s = int(opts.get("timeout") or 25)
            self._active_run_started_ts = time.monotonic()
            if opts["quick_find"]:
                self._active_job_event = "quick_find"
                self._active_job_mode = "quick_find"
            elif probe_candidates:
                self._active_job_event = "run_finished"
                self._active_job_mode = "smart_probe"
            else:
                self._active_job_event = "run_finished"
                self._active_job_mode = "manual"
            self.switch_page(0)
            self._set_running_ui(True)
            self.hero.set_speed_visible(bool(opts["quality_check"]))
            self.hero.phase_bar.reset()
            self._lbl_header_title.setText(t("testing", scope=self.current_profile_name))
            self._lbl_header_sub.setText(t("started", t=datetime.datetime.now().strftime("%H:%M")))

    def start_manual_run(self) -> None:
        self._probing_routes = None
        if not self.scope_locations():
            self.show_toast(t("nothing_to_test"), "warn")
            return
        self._start_job()

    def start_quick_find(self) -> None:
        if self.runner.running:
            return
        if not self._refresh_cli_status():
            self.show_toast(t("set_cli_path"), "warn")
            return
        available = self.backend.discover_combos(DEFAULT_PROTOCOLS)
        advisory_pairs: list[tuple[str, int]] = []
        if self.settings_view.chk_advisory.isChecked() and self._current_advisory:
            recs = self._current_advisory.w48h or self._current_advisory.w7d
            advisory_pairs = [(r.proto, r.port) for r in recs]
        combos = diag.quick_probe_combos(available, advisory_combos=advisory_pairs) or available[:12]
        if not combos:
            self.show_toast(t("nothing_to_test"), "warn")
            return
        history = diag.rank_history_for_quick_find(
            self.results_model.all_raw_rows(),
            self.starred,
            self.locations,
            current_net_fp=self._current_net.net_fp,
        )
        qf_locs = self.locations
        if self.runner.last_detected_free is True:
            free_only = [loc for loc in self.locations if loc.get("is_free")]
            if free_only:
                qf_locs = free_only
        routes = diag.build_diagonal_quick_routes(
            qf_locs, self.locations, combos, mix_tiers=True, history_routes=history
        )
        if not routes:
            self.show_toast(t("nothing_to_test"), "warn")
            return
        self._probing_routes = None
        self._start_job(
            routes=routes,
            force_stop_on_success=True,
            overrides={
                "timeout": 18,
                "ping_count": 4,
                "chaos_mode": False,
                "quick_find": True,
                "quality_check": self.settings_view.chk_quality.isChecked(),
            },
        )

    def _snapshot_log_offset(self) -> int:
        try:
            return self.paths.log_file.stat().st_size if self.paths.log_file.is_file() else 0
        except OSError:
            return 0

    def start_smart_probe(self) -> None:
        if self.runner.running:
            return
        if not self._refresh_cli_status():
            self.show_toast(t("set_cli_path"), "warn")
            return
        scope_pool = self.scope_locations()
        if self.runner.last_detected_free is True:
            free_scope = [loc for loc in scope_pool if loc.get("is_free")]
            if free_scope:
                scope_pool = free_scope
        candidates = diag.pick_probe_locations(scope_pool, self.locations, max_candidates=3, randomize=True)
        if not candidates:
            self.show_toast(t("nothing_to_test"), "warn")
            return
        advisory_pairs: list[tuple[str, int]] = []
        if self.settings_view.chk_advisory.isChecked() and self._current_advisory:
            recs = self._current_advisory.w48h or self._current_advisory.w7d
            advisory_pairs = [(r.proto, r.port) for r in recs]
        raw_combos = self.backend.discover_combos(DEFAULT_PROTOCOLS)
        ordered_raw = diag.order_protocol_combos(raw_combos)
        offered_set = {(str(p), int(port)) for p, port in ordered_raw}
        seen_p: set[tuple[str, int]] = set()
        combos: list[tuple[str, int]] = []
        for proto, port in advisory_pairs:
            pair = (str(proto).lower(), int(port))
            if pair in offered_set and pair not in seen_p:
                seen_p.add(pair)
                combos.append(pair)
        for pair in ordered_raw:
            if pair not in seen_p:
                seen_p.add(pair)
                combos.append(pair)
        combos = diag.quick_probe_combos(combos, advisory_combos=advisory_pairs) or combos
        all_routes = [
            {
                "city": loc["city"],
                "node": loc.get("location", ""),
                "country": loc["country"],
                "proto": proto,
                "port": int(port),
                "is_free": bool(loc.get("is_free")),
            }
            for loc in candidates
            for proto, port in combos
        ]
        initial = [r for r in all_routes if r["city"] == candidates[0]["city"] and r["node"] == candidates[0].get("location", "")]
        self._probing_routes = all_routes
        self._start_job(
            routes=initial,
            force_stop_on_success=None,
            overrides={"timeout": 18, "ping_count": 4, "advisory_combos": advisory_pairs},
            probe_candidates=candidates,
        )

    def test_routes(self, rows: list[dict[str, Any]]) -> None:
        routes = [
            {
                "city": r["city"],
                "node": r.get("node", ""),
                "country": r["country"],
                "proto": r["proto"],
                "port": int(r["port"]),
                "is_free": bool(r.get("is_free")),
            }
            for r in rows
            if r.get("proto") and r.get("port")
        ]
        if routes:
            self._probing_routes = None
            self._start_job(routes=routes)

    def test_starred_routes(self, rows: list[dict[str, Any]]) -> None:
        src = rows if rows else self.starred
        plan = self.setup_view.protocol_list.work_plan()
        expanded: list[dict[str, Any]] = []
        for r in src:
            if r.get("proto") and r.get("port"):
                expanded.append(r)
            elif plan:
                for proto, ports in plan.items():
                    for port in ports:
                        expanded.append(
                            {
                                "city": r["city"],
                                "node": r.get("node", ""),
                                "country": r.get("country", ""),
                                "proto": proto,
                                "port": int(port),
                                "is_free": bool(r.get("is_free")),
                            }
                        )
        if not expanded:
            self.show_toast(t("nothing_to_test"), "warn")
            return
        self.test_routes(expanded)

    def _reset_stop_buttons(self) -> None:
        self.btn_stop.setEnabled(True)
        self.btn_stop.setText(esc_amp(t("stop")))
        self.hero.reset_stop_button()

    def stop_run(self) -> None:
        self.runner.stop()
        self.btn_stop.setEnabled(False)
        self.btn_stop.setText(esc_amp(t("stopping")))
        self.hero.set_stopping()

    def connect_route(self, route: dict[str, Any]) -> None:
        if self.runner.running:
            self.show_toast(t("wait_run"), "warn")
            return
        if not route.get("proto") or not route.get("port"):
            plan = self.setup_view.protocol_list.work_plan()
            candidates = [
                {
                    "city": route["city"],
                    "node": route.get("node", ""),
                    "country": route.get("country", ""),
                    "proto": proto,
                    "port": int(port),
                    "is_free": bool(route.get("is_free")),
                }
                for proto, ports in plan.items()
                for port in ports
            ]
            if not candidates:
                self.show_toast(t("favourite_no_route"), "warn")
                return
            self._start_job(routes=candidates, force_stop_on_success=True)
            return
        if not self._refresh_cli_status():
            self.show_toast(t("set_cli_path"), "warn")
            return
        validated = self._validate_timing()
        timeout, settle, ping_host, ping_count = validated or (25, 1, "1.1.1.1", 5)
        self.watchdog.stop()
        self._active_connect_log_offset = self._snapshot_log_offset()
        if self.runner.connect_to(
            route,
            timeout=timeout,
            ping_host=ping_host,
            settle=settle,
            ping_count=ping_count,
            quality_check=self.settings_view.chk_quality.isChecked(),
            net_fp=self._current_net.net_fp,
            minimize_client=self.settings_view.chk_min_ws.isChecked(),
        ):
            self.switch_page(0)
            self._set_running_ui(True)
            cc = self._country_codes.get(route.get("country", ""), "")
            self.hero.set_speed_visible(self.settings_view.chk_quality.isChecked())
            self.hero.set_connecting(route, country_code=cc, timeout_s=int(timeout))

    def connect_best_starred(self) -> None:
        ranked = diag.rank_best_routes([r for r in self.starred if r.get("proto") and r.get("port")])
        if not ranked:
            ranked = [r for r in self.starred if r.get("proto") and r.get("port")]
        if not ranked:
            self.show_toast(t("nothing_to_test"), "warn")
            return
        self._start_job(routes=ranked, force_stop_on_success=True)

    def switch_faster_route(self) -> None:
        best_rows = self.best_model.visible_raw_rows()
        cur_id = route_key(self._active_route) if self._active_route else None
        candidates = [r for r in best_rows if route_key(r) != cur_id]
        if not candidates:
            self.start_quick_find()
            return
        self._start_job(routes=candidates, force_stop_on_success=True)

    def disconnect_vpn(self) -> None:
        if self.runner.running:
            return
        self.watchdog.stop()
        if self.runner.disconnect():
            self._set_running_ui(True)
            self.hero.set_disconnecting()

    # ---------------- Runner Signal Handlers ----------------
    def _thread_log(self, msg: str, tag: str = "INFO") -> None:
        self.bridge.on_log(msg, tag)

    def _append_log(self, msg: str, tag: str = "INFO") -> None:
        line = self.log_view.append_line(msg, tag)
        try:
            lp = self.paths.log_file
            if lp.is_file() and lp.stat().st_size > LOG_MAX_BYTES:
                bak = Path(str(lp) + ".1")
                os.replace(lp, bak)
            with open(lp, "a", encoding="utf-8", errors="replace") as f:
                f.write(line + "\n")
        except OSError:
            pass

    def _on_test_started(self, idx: int, total: int, executed: int, city: str, node: str, country: str, route: str) -> None:
        cc = self._country_codes.get(country, "")
        eta_s: float | None = None
        avg_s: float | None = None
        done = max(0, int(executed) - 1)
        remaining = max(0, int(total) - int(idx) + 1)
        if done >= 2 and self._active_run_started_ts > 0 and remaining > 0:
            avg_s = (time.monotonic() - self._active_run_started_ts) / done
            eta_s = avg_s * remaining
        self.hero.set_running_progress(
            idx, total, city, node, country, route,
            country_code=cc, timeout_s=self._active_run_timeout_s, eta_s=eta_s, avg_s=avg_s,
        )

    def _on_result_added(self, row: dict[str, Any]) -> None:
        self.results_model.upsert_row(row)
        self.best_model.upsert_row(row)
        self._update_starred_from_row(row)
        self._refresh_hero_and_insights()

    def _on_job_finished(self, kept_connection: str | None, kept_route: dict[str, Any] | None, ok: int, fail: int) -> None:
        self._set_running_ui(False)
        self._reset_stop_buttons()
        self._ensure_poll_timer_active()

        was_probes = self._probing_routes is not None
        was_stopped = self.runner.stop_event.is_set()
        job_event = self._active_job_event
        job_mode = self._active_job_mode
        log_off = self._active_log_offset

        if was_probes:
            probed = self._probing_routes
            self._probing_routes = None
            self._apply_probe_results(probed, stopped=was_stopped)

        if kept_connection and kept_route:
            self._set_connected(kept_connection, kept_route)
            self._arm_watchdog_if_enabled(kept_route)
            self._retry_pending_network_ops()
            self.show_toast(t("connected_to", x=kept_connection), "success")
        elif not was_probes:
            if ok == 0 and fail >= 3 and not was_stopped and job_mode != "quick_find":
                self.show_toast(t("finished_zero_try_qf", fail=num(fail)), "warn", 5500)
            else:
                self.show_toast(t("finished_toast", ok=num(ok), fail=num(fail)), "info")

        self._update_scope_preview()
        self._refresh_hero_and_insights()
        if self.config_data.get("run_in_progress"):
            self.config_data["run_in_progress"] = False
            self.save_all_config()
        extra_data: dict[str, Any] = {"ok": ok, "fail": fail, "kept": bool(kept_connection), "mode": job_mode}
        if self.runner.last_detected_free is not None:
            extra_data["free"] = bool(self.runner.last_detected_free)
        stop_reason = str(getattr(self.runner, "last_stop_reason", "") or "").strip()
        if stop_reason:
            extra_data["stop_reason"] = stop_reason
        skipped_disc = int(getattr(self.runner, "last_skipped_disconnect", 0) or 0)
        if skipped_disc > 0:
            extra_data["skipped"] = skipped_disc
        qc_errs = {k: int(v) for k, v in (getattr(self.runner, "last_qc_errors", None) or {}).items() if int(v or 0) > 0}
        if qc_errs:
            extra_data["qc_err"] = qc_errs
        run_scope = getattr(self.runner, "last_scope", None) or {}
        if int(run_scope.get("tests") or 0) > 0:
            extra_data["scope"] = {"loc": int(run_scope.get("loc") or 0), "tests": int(run_scope["tests"])}
        if kept_connection and kept_route:
            qual: dict[str, Any] = {}
            if kept_route.get("speed_mbps") is not None:
                qual["mbps"] = round(float(kept_route["speed_mbps"]), 2)
            kept_ttfb = getattr(self.runner, "last_kept_ttfb_ms", None)
            if kept_ttfb is not None:
                qual["ttfb_ms"] = round(float(kept_ttfb), 1)
            if qual:
                extra_data["quality"] = qual
        self.telemetry.send_async(
            event=job_event,
            client_id=self.config_data.get("install_id", ""),
            isp_info=self._coarse_isp,
            extra=extra_data,
            opted_in=bool(self.config_data.get("diagnostics_opt_in")),
            log_start_offset=log_off,
        )

    def _on_connect_finished(self, route: dict[str, Any], connected: bool, kw: dict[str, Any]) -> None:
        self._set_running_ui(False)
        self._reset_stop_buttons()
        self._ensure_poll_timer_active()
        place = f"{route['city']} — {route['node']}" if route.get("node") else route["city"]
        r_str = f"{route['proto']}:{route['port']}"
        live_row: dict[str, Any] = route
        if kw.get("attempted"):
            ping_res = kw.get("ping_res") or {}
            live_row = {
                "city": route["city"],
                "node": route.get("node", ""),
                "country": route.get("country", ""),
                "proto": route["proto"],
                "port": int(route["port"]),
                "status": kw.get("status_str", "FAILURE"),
                "duration": kw.get("duration", 0.0),
                "ping": ping_res.get("avg"),
                "loss": ping_res.get("loss"),
                "reason": kw.get("reason", ""),
                "net_fp": kw.get("net_fp", ""),
                "speed_mbps": kw.get("speed_mbps"),
                "tested_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            self.db.record_result(
                live_row["node"], live_row["city"], live_row["country"], live_row["proto"], live_row["port"],
                live_row["status"], live_row["duration"], live_row["ping"], live_row["loss"],
                self.current_profile_name, reason=live_row["reason"], net_fp=live_row["net_fp"], speed_mbps=live_row["speed_mbps"],
            )
            self._on_result_added(live_row)
            self.telemetry.send_async(
                event="run_finished",
                client_id=self.config_data.get("install_id", ""),
                isp_info=self._coarse_isp,
                extra={
                    "ok": 1 if connected else 0,
                    "fail": 0 if connected else 1,
                    "kept": bool(connected),
                    "mode": "connect",
                },
                opted_in=bool(self.config_data.get("diagnostics_opt_in")),
                log_start_offset=self._active_connect_log_offset,
            )
        if connected:
            self._set_connected(f"{place} · {r_str}", live_row)
            self._arm_watchdog_if_enabled(live_row)
            self._retry_pending_network_ops()
            self.show_toast(t("connected_via", w=place, r=r_str), "success")
        else:
            self._set_connected(None, None)
            self.show_toast(t("could_not_connect", w=place, r=r_str), "error")

    def _on_disconnect_finished(self, ok: bool) -> None:
        self._set_running_ui(False)
        self._reset_stop_buttons()
        self._ensure_poll_timer_active()
        if ok:
            self._set_connected(None, None)
            self._refresh_real_isp_async(force=True)
            self.show_toast(t("disconnected"), "info")
        else:
            self.show_toast(t("could_not_disconnect"), "error")

    def _apply_probe_results(self, probe_routes: list[dict[str, Any]], stopped: bool) -> None:
        if stopped:
            self.show_toast(t("probe_stopped"), "info", 4500)
            return
        probed_keys = {route_key(r) for r in probe_routes}
        winning = [
            r
            for r in self.results_model.all_raw_rows()
            if r.get("status") == "SUCCESS" and route_key(r) in probed_keys
        ]
        ranked = diag.rank_best_routes(winning)
        winners: list[tuple[str, int]] = []
        seen: set[tuple[str, int]] = set()
        for r in ranked + winning:
            pair = (r["proto"], int(r["port"]))
            if pair not in seen:
                seen.add(pair)
                winners.append(pair)
        if not winners:
            self.show_toast(t("probe_none"), "warn", 4500)
            return
        single_port = {p for p, ports in DEFAULT_PROTOCOLS.items() if len(ports) <= 1}
        order, _ = self.setup_view.protocol_list.export_state()
        narrowed = diag.narrow_plan_from_probe(winners, order, DEFAULT_PROTOCOLS, preserve_protos=single_port)
        if not narrowed:
            self.show_toast(t("probe_none"), "warn", 4500)
            return
        new_order, en_protos, en_ports = narrowed
        self.setup_view.protocol_list.apply_narrowed_plan(new_order, en_protos, en_ports)
        self._update_scope_preview()
        self.save_all_config()
        self.show_toast(t("probe_done", n=num(len(winners))), "success", 5500)

    # ---------------- Connection State & Watchdog ----------------
    def _set_connected(self, label: str | None, route: dict[str, Any] | None) -> None:
        self._poll_disconnect_streak = 0
        self._connected_label = label
        self._active_route = route
        if label:
            self._last_poll_log_offset = self.backend.read_client_log_offset()
            self._connected_pill_full = label
            self._sync_connected_pill_text()
            self._btn_connected_pill.setToolTip(t("connected_chip", x=label))
            self._btn_connected_pill.setVisible(True)
            self.tray.update_tooltip(f"{APP_NAME} — {label}")
        else:
            self._connected_pill_full = ""
            self._btn_connected_pill.setVisible(False)
            self.tray.update_tooltip(APP_NAME)
        self.nav.set_windscribe_status(bool(label), self._last_firewall_state, "", "")
        self._refresh_hero_and_insights()

    def _on_watchdog_toggled(self, on: bool) -> None:
        if not on:
            self.watchdog.stop()
        elif self._active_route:
            self._arm_watchdog_if_enabled(self._active_route)

    def _arm_watchdog_if_enabled(self, route: dict[str, Any]) -> None:
        if self.settings_view.chk_watchdog.isChecked():
            self._last_wd_log_offset = self.backend.read_client_log_offset()
            self.watchdog.start(current_route=route, net_fp=self._current_net.net_fp)

    def _watchdog_candidates(self) -> list[dict[str, Any]]:
        rows = self.best_model.visible_raw_rows()
        return rows or self.db.fetch_best_for_network(self._current_net.net_fp, limit=25)

    def _watchdog_status_probe(self) -> str | None:
        tail = self.backend.read_client_log_since(self._last_wd_log_offset)
        self._last_wd_log_offset = self.backend.read_client_log_offset()
        if tail and self.backend.saw_manual_disconnect(tail):
            return "manual_disconnect"
        raw = self.backend.probe_status_raw(timeout=4.0)
        up = raw.upper()
        if "CONNECTING" in up or "CHECKING THE CONNECTION" in up:
            return "grace"
        return "ok"

    def _on_watchdog_failover(self, nxt: dict[str, Any]) -> None:
        self._async.post(lambda: self.connect_route(nxt))

    def _on_watchdog_event(self, kind: str, payload: Any) -> None:
        def _apply() -> None:
            if kind == "manual_disconnect":
                self.settings_view.chk_watchdog.setChecked(False)
                self._poll_disconnect_streak = 0
                if self._connected_label is not None:
                    self._set_connected(None, None)
                    self._refresh_real_isp_async(force=True)
                self.show_toast(t("watchdog_manual_disarmed"), "info")
            elif kind == "waiting_for_net":
                self.show_toast(t("watchdog_waiting_net"), "warn")
            elif kind == "net_restored" and isinstance(payload, dict):
                self.show_toast(t("watchdog_net_restored", route=f"{payload.get('city')} · {payload.get('proto')}:{payload.get('port')}"), "info")
            elif kind == "reconnect_same" and isinstance(payload, dict):
                self.show_toast(t("watchdog_retrying_same", route=f"{payload.get('proto')}:{payload.get('port')}"), "warn")
            elif kind == "failover" and isinstance(payload, dict):
                self.show_toast(t("watchdog_switched", route=f"{payload.get('city')} · {payload.get('proto')}:{payload.get('port')}"), "success")
            elif kind == "no_fallback":
                self.show_toast(t("watchdog_exhausted"), "warn")

        self._async.post(_apply)

    def _ensure_poll_timer_active(self) -> None:
        if self._disable_bg_io or not hasattr(self, "_poll_timer"):
            return
        if not self._poll_timer.isActive():
            self._poll_timer.start(4000 if self.isVisible() else 12000)

    def _on_poll_tick(self) -> None:
        if self._disable_bg_io or self.runner.running:
            return
        self._maybe_periodic_update_check()
        now = time.monotonic()
        with self._poll_lock:
            if self._poll_in_flight and (now - self._poll_started_ts) < 10.0:
                return
            self._poll_in_flight = True
            self._poll_started_ts = now
            self._poll_seq += 1
            seq = self._poll_seq
            prev_log_off = self._last_poll_log_offset
        self._poll_timer.setInterval(4000 if self.isVisible() else 12000)
        if not self._poll_timer.isActive():
            self._poll_timer.start()
        self._last_poll_ts = now

        def work() -> None:
            parsed: dict[str, Any] = {"connected": False, "transient": True, "explicit_disconnected": False}
            saw_manual_disc = False
            new_log_off = prev_log_off
            try:
                new_log_off = self.backend.read_client_log_offset()
                if new_log_off != prev_log_off:
                    tail = self.backend.read_client_log_since(prev_log_off)
                    saw_manual_disc = bool(tail and self.backend.saw_manual_disconnect(tail))
                raw = self.backend.probe_status_raw(timeout=4.0)
                parsed = diag.parse_cli_status(raw)
                if saw_manual_disc:
                    parsed["manual_disconnect"] = True
            finally:
                with self._poll_lock:
                    if seq == self._poll_seq:
                        self._poll_in_flight = False
                        self._last_poll_log_offset = new_log_off
            with self._poll_lock:
                if seq != self._poll_seq:
                    return
            self._async.post(lambda: self._apply_polled_status(parsed))

        threading.Thread(target=work, daemon=True, name="StatusPoll").start()

    def _apply_polled_status(self, parsed: dict[str, Any]) -> None:
        connected = bool(parsed.get("connected"))
        transient = bool(parsed.get("transient"))
        disconnecting = bool(parsed.get("disconnecting"))
        explicit_disc = bool(parsed.get("explicit_disconnected"))
        conn_err = bool(parsed.get("connection_error"))
        manual_disc = bool(parsed.get("manual_disconnect"))
        srv = str(parsed.get("server") or "")
        proto = str(parsed.get("protocol") or "")
        if parsed.get("firewall") is not None:
            self._last_firewall_state = parsed.get("firewall")
        vpn_ip = str(parsed.get("ip") or "")
        data_usage = str(parsed.get("data_usage") or "")
        keep_conn_visual = connected or (bool(self._connected_label and transient) and not manual_disc and not disconnecting)
        self.nav.set_windscribe_status(keep_conn_visual, self._last_firewall_state, vpn_ip, data_usage)

        if connected:
            self._poll_disconnect_streak = 0
            p_name, p_port = self._parse_cli_proto(proto)
            lbl = f"{srv} · {proto}" if proto else srv
            srv_changed = False
            proto_changed = False
            if self._active_route:
                if srv:
                    cur_combo = f"{self._active_route.get('city', '')} - {self._active_route.get('node', '')}".strip(" -").lower()
                    srv_low = srv.lower()
                    srv_changed = srv_low not in (
                        cur_combo,
                        str(self._active_route.get("city", "")).lower(),
                        str(self._active_route.get("node", "")).lower(),
                    )
                if p_name:
                    cur_proto = str(self._active_route.get("proto") or "").strip().lower()
                    try:
                        cur_port = int(self._active_route.get("port") or 0)
                    except (TypeError, ValueError):
                        cur_port = 0
                    proto_changed = (p_name != cur_proto) or (p_port > 0 and p_port != cur_port)
            if not self._connected_label or srv_changed or proto_changed:
                ext_route = self._resolve_external_route(srv, proto)
                self._set_connected(lbl, ext_route)
                if self.watchdog.running and ext_route is not None:
                    self.watchdog.set_current_route(ext_route, net_fp=self._current_net.net_fp)
            return

        was_connected = bool(self._connected_label)
        if manual_disc and was_connected:
            wd_was_running = bool(self.watchdog.running)
            if wd_was_running:
                self.watchdog.stop()
                self.settings_view.chk_watchdog.setChecked(False)
                self.show_toast(t("watchdog_manual_disarmed"), "info")
            self._poll_disconnect_streak = 0
            self._set_connected(None, None)
            self._refresh_real_isp_async(force=True)
            return

        if disconnecting and was_connected:
            QTimer.singleShot(900, self._on_poll_tick)
            return

        if transient or (not explicit_disc and not conn_err):
            return
        if was_connected:
            self._poll_disconnect_streak += 1
            if self._poll_disconnect_streak >= 2:
                self._poll_disconnect_streak = 0
                self._set_connected(None, None)
                self._refresh_real_isp_async(force=True)
            else:
                QTimer.singleShot(900, self._on_poll_tick)
        elif not was_connected and not self.runner.running and explicit_disc:
            # Cleanly disconnected and no verified real ISP cached for this physical network.
            if not self._coarse_isp.get("isp") or self._isp_verified_fp != self._current_net.net_fp:
                self._refresh_real_isp_async(force=False)

    @staticmethod
    def _parse_cli_proto(proto_raw: str) -> tuple[str, int]:
        """Parse CLI protocol text like `TCP:8080`, `WireGuard:443`, `tcp (8080)`, or `Stealth`."""
        text = (proto_raw or "").strip()
        if not text:
            return "", 0
        m = re.match(r"^([A-Za-z0-9]+)\s*(?::|\()\s*(\d+)\s*\)?$", text)
        if m:
            return m.group(1).lower(), int(m.group(2))
        token = re.split(r"[\s:(]+", text, maxsplit=1)[0].strip().lower()
        return token, 0

    def _resolve_external_route(self, srv: str, proto_raw: str) -> dict[str, Any] | None:
        raw = srv.strip()
        if not raw:
            return None
        low = raw.lower()
        proto_name, proto_port = self._parse_cli_proto(proto_raw)

        same_server_success: dict[str, Any] | None = None
        for r in self.results_model.all_raw_rows():
            city = str(r.get("city") or "")
            node = str(r.get("node") or "")
            combo = f"{city} - {node}" if node else city
            if combo.lower() == low or city.lower() == low or node.lower() == low:
                if r.get("status") != "SUCCESS":
                    continue
                r_proto = str(r.get("proto") or "").strip().lower()
                try:
                    r_port = int(r.get("port") or 0)
                except (TypeError, ValueError):
                    r_port = 0
                if proto_name and r_proto == proto_name and (proto_port == 0 or r_port == proto_port):
                    return dict(r)
                if same_server_success is None:
                    same_server_success = dict(r)
        if not proto_name and same_server_success is not None:
            return same_server_success
        for loc in self.locations:
            city = str(loc.get("city") or "")
            node = str(loc.get("location") or "")
            combo = f"{city} - {node}" if node else city
            if combo.lower() == low or city.lower() == low or node.lower() == low:
                return {
                    "city": city,
                    "node": node,
                    "country": str(loc.get("country") or ""),
                    "proto": proto_name,
                    "port": proto_port,
                }
        parts = [x.strip() for x in raw.split(" - ", 1)]
        return {
            "city": parts[0],
            "node": parts[1] if len(parts) > 1 else "",
            "country": "",
            "proto": proto_name,
            "port": proto_port,
        }

    # ---------------- Starred, StatsStrip, Hero & Insights ----------------
    def _refresh_hero_and_insights(self) -> None:
        best_rows = self.best_model.visible_raw_rows()
        visible_rows = self.results_model.visible_raw_rows()
        best = best_rows[0] if best_rows else None
        target = self._active_route or best
        cc = self._country_codes.get(target.get("country", ""), "") if target else ""
        starred = bool(target and route_key(target) in {route_key(r) for r in self.starred})
        cur_id = route_key(self._active_route) if self._active_route else None
        has_faster = bool(self._active_route and any(route_key(r) != cur_id for r in best_rows))
        if not self.runner.running:
            self.hero.set_idle_best(best, self._active_route, country_code=cc, is_starred=starred, has_faster=has_faster)
        self.stats_strip.update_stats(visible_rows)
        self.setup_view.update_protocol_yields(visible_rows)
        self.insights.update_results(visible_rows)

    def _sync_starred_views(self) -> None:
        keys = {route_key(r) for r in self.starred}
        self.results_model.set_starred_keys(keys)
        self.best_model.set_starred_keys(keys)
        self.results_view.set_starred_keys(keys)
        self.best_view.set_starred_keys(keys)
        self.starred_model.set_rows(self.starred)
        self.nav.set_starred_count(len(self.starred))
        self.tab_bar.set_badge(2, str(len(self.starred)) if self.starred else "")

    def _update_starred_from_row(self, row: dict[str, Any]) -> None:
        rk = route_key(row)
        changed = False
        for entry in self.starred:
            if route_key(entry) == rk:
                for k in ("status", "ping", "loss", "duration", "speed_mbps", "tested_at", "reason", "net_fp"):
                    entry[k] = row.get(k)
                changed = True
        if changed:
            self._sync_starred_views()
            self.save_all_config()

    def _toggle_single_star(self, route: dict[str, Any]) -> None:
        rk = route_key(route)
        is_star = rk in {route_key(r) for r in self.starred}
        self._set_routes_starred([route], not is_star)

    def _set_routes_starred(self, routes: list[dict[str, Any]], make_starred: bool) -> None:
        have = {route_key(r): i for i, r in enumerate(self.starred)}
        if make_starred:
            for r in routes:
                norm = normalise_starred([r])
                if not norm:
                    continue
                item = norm[0]
                rk = route_key(item)
                if rk not in have:
                    self.starred.append(item)
                    have[rk] = len(self.starred) - 1
        else:
            drop = {route_key(r) for r in routes}
            self.starred = [r for r in self.starred if route_key(r) not in drop]
        self._sync_starred_views()
        self._refresh_hero_and_insights()
        self.save_all_config()

    def _star_locations_without_route(self, locs: list[dict[str, Any]], make_starred: bool) -> None:
        rows = [{"city": l["city"], "node": l.get("location", ""), "country": l["country"], "proto": "", "port": 0, "is_free": l.get("is_free")} for l in locs]
        self._set_routes_starred(rows, make_starred)
        if make_starred and locs:
            self.show_toast(t("starred_locations_added", n=num(len(locs))), "success", 3200)

    # ---------------- Profiles, Presets & Exports ----------------
    def prompt_save_profile(self) -> None:
        name, ok = self.modal_host.ask_text(
            t("save_profile"),
            t("profile_name"),
            initial=self.current_profile_name if self.current_profile_name != "Manual" else "",
        )
        if ok and name.strip():
            clean_name = name.strip()
            self.saved_profiles[clean_name] = self._gather_settings()
            self.config_data["saved_profiles"] = self.saved_profiles
            self.current_profile_name = clean_name
            self.setup_view.set_profiles(sorted(self.saved_profiles.keys()), selected=clean_name)
            self.save_all_config()
            self.show_toast(t("profile_saved", n=clean_name), "success")

    def load_profile(self, name: str) -> None:
        if name in self.saved_profiles:
            self._apply_settings_to_ui(self.saved_profiles[name])
            self.current_profile_name = name
            self._update_scope_preview()
            self.show_toast(t("profile_loaded", n=name), "info")

    def delete_profile(self) -> None:
        name = str(self.setup_view.combo_profiles.currentData() or "")
        if name not in self.saved_profiles:
            self.show_toast(t("choose_to_delete"), "warn")
            return
        if not self.modal_host.ask_confirm(
            t("delete_profile"),
            t("delete_profile_q", n=name),
            confirm_text=t("delete_profile"),
            danger=True,
        ):
            return
        del self.saved_profiles[name]
        self.config_data["saved_profiles"] = self.saved_profiles
        self.current_profile_name = "Manual"
        self.setup_view.set_profiles(sorted(self.saved_profiles.keys()))
        self.save_all_config()
        self.show_toast(t("profile_deleted", n=name), "info")

    def export_profile(self) -> None:
        selected = str(self.setup_view.combo_profiles.currentData() or "")
        name = selected if selected in self.saved_profiles else (self.current_profile_name or "TunnelScout Preset")
        settings = self.saved_profiles[selected] if selected in self.saved_profiles else self._gather_settings()
        stars_to_include: list[dict[str, Any]] | None = None
        if self.starred:
            if self.modal_host.ask_confirm(
                t("export_profile"),
                t("export_profile_include_starred_q", n=num(len(self.starred))),
                confirm_text=t("done"),
            ):
                stars_to_include = self.starred

        path, _ = QFileDialog.getSaveFileName(self, t("export_profile"), f"{name}.json", "JSON (*.json)")
        if not path:
            return
        payload = ConfigManager.build_shared_preset_payload(name, settings, stars_to_include)
        try:
            Path(path).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            self.show_toast(f"{t('export_profile')}: {exc}", "error")
            return
        self.show_toast(t("profile_exported", n=name, f=os.path.basename(path)), "success")

    def import_profile(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, t("import_profile"), "", "JSON (*.json)")
        if not path:
            return
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
            name, clean, stars = ConfigManager.parse_imported_payload(
                raw, self.saved_profiles, fallback_name=Path(path).stem
            )
            if clean is None and not stars:
                raise ValueError("unrecognized preset format")

            added_stars = 0
            if stars:
                have = {route_key(r) for r in self.starred}
                fresh = [s for s in stars if route_key(s) not in have]
                if fresh:
                    self.starred.extend(fresh)
                    added_stars = len(fresh)
                    self._sync_starred_views()

            if clean is not None and name is not None:
                self.saved_profiles[name] = clean
                self.config_data["saved_profiles"] = self.saved_profiles
                self._apply_settings_to_ui(clean)
                self.current_profile_name = name
                self.setup_view.set_profiles(sorted(self.saved_profiles.keys()), selected=name)
                self.save_all_config()
                if added_stars:
                    self.show_toast(t("profile_imported_with_starred", n=name, s=num(added_stars)), "success")
                else:
                    self.show_toast(t("profile_imported", n=name), "success")
            else:
                self.save_all_config()
                self.show_toast(t("starred_imported", n=num(added_stars)), "success")
        except Exception as exc:
            self.show_toast(t("profile_import_failed", e=str(exc)), "error")

    def export_starred(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, t("export_starred"), "starred-routes.json", "JSON (*.json)")
        if not path:
            return
        payload = {"starred_routes": self.starred}
        try:
            Path(path).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            self.show_toast(f"{t('export_starred')}: {exc}", "error")
            return
        self.show_toast(t("starred_exported", n=num(len(self.starred)), f=os.path.basename(path)), "success")

    def export_csv(self) -> None:
        n, out = self.db.export_to_csv(self.current_profile_name)
        if n < 0:
            self.show_toast(t("csv_failed", e=out), "error")
        else:
            self.show_toast(
                t("exported", n=num(n), f=os.path.basename(out)),
                "success",
                action_text=t("open_folder"),
                action_cb=lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.paths.reports_dir))),
            )

    def save_support_report(self) -> None:
        report = diag.build_support_report(APP_NAME, APP_VERSION, self.paths.log_file)
        path, _ = QFileDialog.getSaveFileName(self, t("support_report"), "tunnelscout-support.txt", "Text (*.txt)")
        if not path:
            return
        try:
            Path(path).write_text(report, encoding="utf-8")
            self.show_toast(t("support_saved", f=os.path.basename(path)), "success")
        except OSError as exc:
            self.show_toast(t("support_failed", e=str(exc)), "error")

    # ---------------- Network Identity & ISP Advisory ----------------
    def _detect_and_store_network(
        self,
        *,
        allow_fetch: bool = False,
    ) -> tuple[NetworkInfo, dict[str, str], bool]:
        """Identify physical network, fetch fresh ISP when VPN is cleanly off, or fall back to cached net_fp.

        Returns `(network_info, isp_info, verified_isp)`.
        """
        info = detect_physical_network()
        saved = self.db.get_network(info.net_fp) if info.net_fp else None
        isp_info = {"country": "", "city": "", "isp": "", "asn": ""}
        verified = False
        fresh = False
        if allow_fetch and not self._disable_bg_io:
            fetched = fetch_isp_if_vpn_disconnected(
                lambda: self.backend.probe_status_raw(timeout=4.0),
                is_busy_fn=lambda: self.runner.running,
                timeout=3.0,
            )
            if fetched is not None:
                isp_info = fetched
                verified = True
                fresh = True
        if not fresh and saved and (saved.get("isp") or saved.get("country")):
            isp_info = {
                "country": saved.get("country", ""),
                "city": saved.get("city", ""),
                "isp": saved.get("isp", ""),
                "asn": saved.get("asn", ""),
            }
            verified = True
        if info.net_fp:
            self.db.upsert_network(
                info.net_fp,
                isp=isp_info.get("isp", "") if fresh else "",
                asn=isp_info.get("asn", "") if fresh else "",
                country=isp_info.get("country", "") if fresh else "",
                city=isp_info.get("city", "") if fresh else "",
                iface_hint=info.iface_hint,
                replace_isp=fresh,
            )
            saved = self.db.get_network(info.net_fp)
            if saved:
                info.label = saved.get("label", "")
                info.isp = saved.get("isp", "") or (isp_info.get("isp", "") if verified else "")
                info.country = saved.get("country", "")
                info.city = saved.get("city", "")
        return info, isp_info, verified

    def _refresh_real_isp_async(self, *, force: bool = False) -> None:
        if self._disable_bg_io or self.runner.running:
            return
        now = time.monotonic()
        with self._isp_refresh_lock:
            if self._isp_refresh_in_flight:
                return
            if not force and (now - self._isp_last_attempt_ts) < 60.0:
                return
            self._isp_refresh_in_flight = True
            self._isp_last_attempt_ts = now
        advisory_win = str(self.config_data.get("last_settings", {}).get("advisory_window") or "48h")

        def work() -> None:
            try:
                net, isp_info, verified = self._detect_and_store_network(allow_fetch=True)
                adv = None
                if verified and isp_info.get("isp"):
                    adv = self.advisory_client.get_for_isp(isp_info["isp"])

                def _apply(
                    n: NetworkInfo = net,
                    isp: dict[str, str] = isp_info,
                    ok: bool = verified,
                    a: IspAdvisory | None = adv,
                ) -> None:
                    self._current_net = n
                    if ok:
                        self._coarse_isp = isp
                        self._isp_verified_fp = n.net_fp
                        if a is not None:
                            self._current_advisory = a
                            self.insights.set_advisory(a, advisory_win)
                    self._refresh_networks_ui()

                self._async.post(_apply)
            finally:
                with self._isp_refresh_lock:
                    self._isp_refresh_in_flight = False

        threading.Thread(target=work, daemon=True, name="IspRefresh").start()

    def _refresh_networks_ui(self) -> None:
        nets = self.db.list_networks()
        scope = str(self.config_data.get("last_settings", {}).get("network_scope") or "all")
        self.network_scope.set_networks(
            nets,
            self._current_net.net_fp,
            scope,
            vpn_active=bool(self._connected_label),
        )

    def _on_network_scope_changed(self, scope: str) -> None:
        self.results_model.set_network_scope(scope)
        self.best_model.set_network_scope(scope)
        self._refresh_hero_and_insights()
        self.save_all_config()

    def open_network_manager(self) -> None:
        def redetect() -> list[dict[str, str]]:
            net, isp_info, verified = self._detect_and_store_network(allow_fetch=True)
            self._current_net = net
            if verified:
                self._coarse_isp = isp_info
                self._isp_verified_fp = net.net_fp
            self._refresh_networks_ui()
            return self.db.list_networks()

        dlg = NetworkManagerDialog(
            self,
            self.db.list_networks(),
            self._current_net.net_fp,
            on_rename=lambda fp, lbl: (self.db.rename_network(fp, lbl), self._refresh_networks_ui()),
            on_redetect=redetect,
            ask_text_fn=lambda title, label, initial: self.modal_host.ask_text(title, label, initial=initial),
        )
        self.modal_host.exec_dialog(dlg)

    def _apply_isp_advisory(self, pairs: list[tuple[str, int]]) -> None:
        self.setup_view.protocol_list.apply_advisory_order(pairs)
        self._update_scope_preview()
        self.save_all_config()
        isp_name = self._current_advisory.display_name if self._current_advisory else "ISP"
        self.show_toast(t("advisory_applied", isp=isp_name), "success")

    def _on_advisory_window_changed(self, win: str) -> None:
        self.config_data.setdefault("last_settings", {})["advisory_window"] = win
        self.save_all_config()

    # ---------------- Windscribe Extra Controls & Dialogs ----------------
    def update_locations_async(self) -> None:
        if self.runner.running:
            return
        self.setup_view._btn_update_list.setEnabled(False)
        self.setup_view._btn_update_list.setText(t("updating"))

        def work() -> None:
            try:
                self.locations_mgr.download()
                locs = self.locations_mgr.load_locations()
                self._async.post(lambda: self._on_locations_updated(locs, None))
            except Exception as exc:
                self._async.post(lambda e=exc: self._on_locations_updated(None, str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _on_locations_updated(self, locs: list[dict[str, Any]] | None, err: str | None) -> None:
        self.setup_view._btn_update_list.setEnabled(True)
        self.setup_view._btn_update_list.setText(esc_amp(t("update_list")))
        if err:
            self.show_toast(t("update_failed", e=err), "error")
            return
        if locs is not None:
            self.locations = locs
            self._country_codes = self._build_country_code_map()
            self.results_model.set_country_codes(self._country_codes)
            self.best_model.set_country_codes(self._country_codes)
            self.starred_model.set_country_codes(self._country_codes)
            self._update_scope_preview()
            countries = len({l["country"] for l in locs})
            self.show_toast(t("list_updated", n=num(len(locs)), c=num(countries)), "success")

    def refresh_favourites_async(self) -> None:
        if not self._refresh_cli_status():
            self.show_toast(t("set_cli_path"), "warn")
            return

        locs_snap = list(self.locations)

        def work() -> None:
            favs, err = self.backend.read_favourites()
            if err:
                self._async.post(lambda e=err: self.show_toast(t("favourites_failed", e=e), "error"))
                return
            fav_set = set(favs or [])
            keys = {
                location_key(l)
                for l in locs_snap
                if (l["city"], l.get("location", "")) in fav_set
                or any(fc == l["city"] and not fn for fc, fn in fav_set)
            }
            self._async.post(lambda k=keys: self._apply_favourites(k))

        threading.Thread(target=work, daemon=True).start()

    def _apply_favourites(self, keys: set[str]) -> None:
        self.client_favs = keys
        self.save_all_config()
        self._update_scope_preview()
        self.show_toast(t("favourites_loaded", n=num(len(keys))), "success")

    def sync_windscribe_to_starred(self) -> None:
        if not self._refresh_cli_status():
            self.show_toast(t("set_cli_path"), "warn")
            return

        locs_snap = list(self.locations)

        def work() -> None:
            favs, err = self.backend.read_favourites()
            if err:
                self._async.post(lambda e=err: self.show_toast(t("favourites_failed", e=e), "error"))
                return
            fav_set = set(favs or [])
            matched = [
                l
                for l in locs_snap
                if (l["city"], l.get("location", "")) in fav_set
                or any(fc == l["city"] and not fn for fc, fn in fav_set)
            ]
            self._async.post(lambda m=matched: self._merge_ws_favs_into_starred(m))

        threading.Thread(target=work, daemon=True).start()

    def _merge_ws_favs_into_starred(self, matched: list[dict[str, Any]]) -> None:
        keys = {location_key(l) for l in matched}
        self.client_favs = keys
        existing_locs = {(r.get("city", ""), r.get("node", "")) for r in self.starred}
        to_add = [
            {
                "city": l["city"],
                "node": l.get("location", ""),
                "country": l["country"],
                "proto": "",
                "port": 0,
                "is_free": bool(l.get("is_free")),
            }
            for l in matched
            if (l["city"], l.get("location", "")) not in existing_locs
        ]
        if to_add:
            self._set_routes_starred(to_add, True)
        self.save_all_config()
        self._update_scope_preview()
        self.show_toast(t("favourites_loaded", n=num(len(keys))), "success")

    def _set_silent_client_favs(self, keys: set[str]) -> None:
        self.client_favs = keys
        self.save_all_config()
        self._update_scope_preview()

    def toggle_firewall(self) -> None:
        target = not bool(self._last_firewall_state)

        def work() -> None:
            ok, _ = self.backend.set_firewall(target)
            self._async.post(lambda: self._on_firewall_toggled(ok, target))

        threading.Thread(target=work, daemon=True).start()

    def _on_firewall_toggled(self, ok: bool, state: bool) -> None:
        if ok:
            self._last_firewall_state = state
            self.nav.set_windscribe_status(bool(self._connected_label), state, "", "")
        else:
            self.show_toast(t("firewall_failed"), "error")

    def rotate_ip(self) -> None:
        def work() -> None:
            ok, _ = self.backend.rotate_ip()
            self._async.post(
                lambda: self.show_toast(t("rotate_ip_done" if ok else "rotate_ip_failed"), "success" if ok else "error")
            )

        threading.Thread(target=work, daemon=True).start()

    def open_feedback_dialog(self) -> None:
        def submit(extra: dict[str, str], on_done: Callable[[bool, str], None]) -> bool:
            def ui_cb(ok: bool, err: str) -> None:
                self._async.post(
                    lambda: (
                        on_done(ok, err),
                        self.show_toast(t("feedback_sent" if ok else "feedback_failed"), "success" if ok else "warn"),
                    )
                )

            return self.telemetry.send_async(
                event="feedback",
                client_id=self.config_data.get("install_id", ""),
                isp_info=self._coarse_isp,
                extra=extra,
                force=True,
                on_done=ui_cb,
            )

        dlg = FeedbackDialog(self, submit, lambda msg: self.show_toast(msg, "warn"), palette=self.theme_mgr.palette)
        self.modal_host.exec_dialog(dlg)

    def open_welcome_wizard(self) -> None:
        cli_ok = bool(self._refresh_cli_status())
        dlg = WelcomeWizardDialog(
            self,
            cli_ok=cli_ok,
            diag_opt_in=bool(self.config_data.get("diagnostics_opt_in", True)),
            dont_show_again=bool(self.config_data.get("welcome_seen", False)),
            palette=self.theme_mgr.palette,
            current_lang=self.config_data.get("language", "en"),
            on_lang_switch=self.switch_language,
            on_start_tour=self._start_tour,
            on_open_feedback=self.open_feedback_dialog,
        )
        self.modal_host.exec_dialog(dlg, close_on_backdrop=False)
        self.config_data["diagnostics_opt_in"] = dlg.chk_diag.isChecked()
        self.config_data["diagnostics_prompted"] = True
        self.config_data["welcome_seen"] = dlg.chk_dont_show.isChecked()
        self.save_all_config()

    def _start_tour(self) -> None:
        steps = [
            TourStep(
                "tour_1_title",
                "tour_1_body",
                lambda: self.setup_view.scope_box,
                before_show=lambda: self.switch_page(1),
            ),
            TourStep(
                "tour_3_title",
                "tour_3_body",
                lambda: self.setup_view.proto_card,
                before_show=lambda: self.switch_page(1),
            ),
            TourStep(
                "tour_2_title",
                "tour_2_body",
                lambda: self.btn_quick,
                before_show=lambda: self.switch_page(0),
            ),
            TourStep(
                "tour_4_title",
                "tour_4_body",
                lambda: self.settings_view.chk_watchdog,
                before_show=lambda: self.switch_page(2),
            ),
        ]
        self._tour_overlay.start(steps)

    def _end_tour(self) -> None:
        self._tour_overlay.stop()

    # ---------------- Startup, Advisory, Telemetry & Updates ----------------
    def _startup_background_tasks(self) -> None:
        if not self.config_data.get("welcome_seen"):
            QTimer.singleShot(250, self.open_welcome_wizard)

        # Snapshot GUI/mutable state on the main thread before spawning StartupBg.
        cli_text = self.settings_view.entry_cli.text()
        locs_snap = list(self.locations)
        favs_snap = set(self.client_favs)
        install_id = str(self.config_data.get("install_id", ""))
        diag_opt_in = bool(self.config_data.get("diagnostics_opt_in"))
        advisory_win = str(self.config_data.get("last_settings", {}).get("advisory_window") or "48h")

        def work() -> None:
            dok, dinfo = docker_available()
            self._async.post(lambda: self.settings_view.set_docker_status(dok, dinfo))

            if resolve_cli_path(cli_text):
                favs, err = self.backend.read_favourites()
                if not err and favs:
                    fav_set = set(favs)
                    keys = {
                        location_key(l)
                        for l in locs_snap
                        if (l["city"], l.get("location", "")) in fav_set
                        or any(fc == l["city"] and not fn for fc, fn in fav_set)
                    }
                    if keys and keys != favs_snap:
                        self._async.post(lambda k=keys: self._set_silent_client_favs(k))

            net, isp_info, verified = self._detect_and_store_network(allow_fetch=True)

            def _apply_net(
                n: NetworkInfo = net,
                isp: dict[str, str] = isp_info,
                ok: bool = verified,
            ) -> None:
                self._current_net = n
                if ok:
                    self._coarse_isp = isp
                    self._isp_verified_fp = n.net_fp
                self._refresh_networks_ui()

            self._async.post(_apply_net)

            if self.advisory_client.is_stale():
                self.advisory_client.fetch_sync()
            if verified and isp_info.get("isp"):
                adv = self.advisory_client.get_for_isp(isp_info["isp"])

                def _apply_adv(a: IspAdvisory | None = adv) -> None:
                    self._current_advisory = a
                    self.insights.set_advisory(a, advisory_win)

                self._async.post(_apply_adv)

            upd_status = ""
            rel_res = self._run_guarded_update_check()
            if rel_res is not None:
                rel, reason = rel_res
                if reason == "newer" and rel:
                    upd_status = str(rel.get("tag_name") or "").lstrip("v")[:24]
                    self._async.post(lambda r=rel: self._handle_discovered_update(r))
                elif reason == "unreachable":
                    upd_status = "fail"

            session_extra: dict[str, Any] = {}
            if self.runner.last_detected_free is not None:
                session_extra["free"] = bool(self.runner.last_detected_free)
            if upd_status:
                session_extra["upd"] = upd_status
            if self._startup_run_orphaned:
                session_extra["last_run_orphaned"] = True
            self.telemetry.send_async(
                event="session",
                client_id=install_id,
                isp_info=isp_info if verified else {"country": "", "city": "", "isp": "", "asn": ""},
                extra=session_extra or None,
                opted_in=diag_opt_in,
            )

        threading.Thread(target=work, daemon=True, name="StartupBg").start()

    def _retry_pending_network_ops(self) -> None:
        if self._disable_bg_io:
            return
        install_id = str(self.config_data.get("install_id", ""))
        diag_opt_in = bool(self.config_data.get("diagnostics_opt_in"))
        coarse_isp_snap = dict(self._coarse_isp)
        isp_verified = bool(self._isp_verified_fp and self._isp_verified_fp == self._current_net.net_fp)
        check_update = self._pending_update is None

        def work() -> None:
            isp_info = coarse_isp_snap
            verified = isp_verified
            if not verified:
                net, fetched, ok = self._detect_and_store_network(allow_fetch=True)
                if ok:
                    isp_info = fetched
                    verified = True

                    def _apply_net(n: NetworkInfo = net, isp: dict[str, str] = fetched) -> None:
                        self._current_net = n
                        self._coarse_isp = isp
                        self._isp_verified_fp = n.net_fp
                        self._refresh_networks_ui()

                    self._async.post(_apply_net)
            session_extra = {"free": bool(self.runner.last_detected_free)} if self.runner.last_detected_free is not None else None
            if self.telemetry.retry_pending and not self.telemetry.sent_session:
                self.telemetry.send_async(
                    event="session",
                    client_id=install_id,
                    isp_info=isp_info if verified else {"country": "", "city": "", "isp": "", "asn": ""},
                    extra=session_extra,
                    opted_in=diag_opt_in,
                )
            elif (
                verified
                and isp_info.get("isp")
                and self.telemetry.sent_session
                and not self.telemetry.sent_session_with_isp
                and not self.telemetry.sent_late_geo
            ):
                late_extra = {"late_geo": True, **(session_extra or {})}
                self.telemetry.send_async(
                    event="session",
                    client_id=install_id,
                    isp_info=isp_info,
                    extra=late_extra,
                    opted_in=diag_opt_in,
                )
            if self.advisory_client.is_stale():
                self.advisory_client.fetch_sync()
                if verified and isp_info.get("isp"):
                    adv = self.advisory_client.get_for_isp(isp_info["isp"])

                    def _apply_adv(a: IspAdvisory | None = adv) -> None:
                        self._current_advisory = a
                        self.insights.set_advisory(a)

                    self._async.post(_apply_adv)
            if check_update:
                rel_res = self._run_guarded_update_check()
                if rel_res is not None:
                    rel, reason = rel_res
                    if reason == "newer" and rel:
                        self._async.post(lambda r=rel: self._handle_discovered_update(r))

        threading.Thread(target=work, daemon=True).start()

    def _run_guarded_update_check(self) -> tuple[dict[str, Any] | None, str] | None:
        with self._update_check_lock:
            if self._update_check_in_flight:
                return None
            self._update_check_in_flight = True
            self._last_update_check_ts = time.monotonic()
        try:
            rel, reason = check_for_update(APP_VERSION)
            with self._update_check_lock:
                self._last_update_unreachable = reason == "unreachable"
            return rel, reason
        finally:
            with self._update_check_lock:
                self._update_check_in_flight = False

    def _maybe_periodic_update_check(self) -> None:
        if (
            self._disable_bg_io
            or self.runner.running
            or self._pending_update is not None
            or self._staged_update_path is not None
            or self._update_downloading
            or self._last_update_check_ts <= 0
        ):
            return
        interval = UPDATE_RETRY_UNREACHABLE_S if self._last_update_unreachable else UPDATE_CHECK_INTERVAL_S
        if (time.monotonic() - self._last_update_check_ts) < interval:
            return

        def work() -> None:
            rel_res = self._run_guarded_update_check()
            if rel_res is not None:
                rel, reason = rel_res
                if reason == "newer" and rel:
                    self._async.post(lambda r=rel: self._handle_discovered_update(r))

        threading.Thread(target=work, daemon=True, name="UpdateCheckBg").start()

    def _on_tray_update_triggered(self) -> None:
        if self._staged_update_path is not None and not self.runner.running:
            self._apply_staged_update()
            return
        self.present_window()
        self.handle_update_pill_click()

    def _handle_discovered_update(self, rel: dict[str, Any], *, manual: bool = False) -> None:
        self._is_simulated_update = False
        self._pending_update = rel
        tag = str(rel.get("tag_name") or "")
        kind = detect_install_kind()
        has_asset = bool(select_release_asset(rel, kind)[1])
        can_auto = can_self_update(kind) and has_asset
        if can_auto:
            self._begin_update_download(rel, kind)
            if manual and self._active_update_dlg is None:
                self._prompt_and_download_update(rel, already_downloading=True)
        else:
            self.nav.set_update_capsule(
                t("update_pill_version", v=tag),
                state="available",
                tooltip=t("update_available", v=tag),
            )
            self.tray.set_update_state(tag, ready=False)
            nkey = f"avail:{tag}"
            if not self.isVisible() and self._notified_tray_update_key != nkey:
                self._notified_tray_update_key = nkey
                self.tray.notify(t("update_available", v=tag), t("open_release_page"))
            if manual and self._active_update_dlg is None:
                self._prompt_and_download_update(rel)

    def check_updates_manual(self, *, force_simulate: bool = False) -> None:
        if force_simulate:
            self.start_simulated_update()
            return
        if self._update_downloading or self._staged_update_path is not None or self._pending_update is not None:
            self.handle_update_pill_click()
            return
        self.settings_view.set_update_busy(True)

        def check_work() -> None:
            rel, reason = check_for_update(APP_VERSION)
            self._async.post(lambda: self._on_manual_update_checked(rel, reason))

        threading.Thread(target=check_work, daemon=True).start()

    def start_simulated_update(self) -> None:
        if self._sim_timer is not None:
            self._sim_timer.stop()
            self._sim_timer.deleteLater()
            self._sim_timer = None
        tag = "v2.1.0"
        sim_rel: dict[str, Any] = {
            "tag_name": tag,
            "body": (
                "### Preview Auto-Update (Simulation)\n\n"
                "- **Silent background download** with Antigravity-style capsule progress in the sidebar.\n"
                "- **SHA-256 checksum verification** before staging the installer.\n"
                "- **One-click Restart to update** directly from the capsule or Settings."
            ),
        }
        self._is_simulated_update = True
        self._pending_update = sim_rel
        self._staged_update_path = None
        self._update_downloading = True

        total_bytes = 24 * 1024 * 1024
        step = [0]
        total_steps = 24

        self.nav.set_update_capsule(
            t("update_capsule_dl_pct", v=tag, pct=0),
            state="downloading",
            progress=0.0,
            tooltip=t("update_available", v=tag),
        )
        if self._active_update_dlg is not None:
            self._active_update_dlg.set_progress(0, total_bytes)

        timer = QTimer(self)
        timer.setInterval(90)
        self._sim_timer = timer

        def _tick() -> None:
            step[0] += 1
            if step[0] <= total_steps:
                pct = int(round((step[0] / total_steps) * 100))
                done_bytes = int(round((step[0] / total_steps) * total_bytes))
                self.nav.set_update_capsule(
                    t("update_capsule_dl_pct", v=tag, pct=pct),
                    state="downloading",
                    progress=step[0] / total_steps,
                    tooltip=t("update_available", v=tag),
                )
                if self._active_update_dlg is not None:
                    self._active_update_dlg.set_progress(done_bytes, total_bytes)
                return
            timer.stop()
            self.nav.set_update_capsule(
                t("update_capsule_verifying", v=tag),
                state="downloading",
                progress=1.0,
                tooltip=t("update_verifying_sha"),
            )
            if self._active_update_dlg is not None:
                self._active_update_dlg.set_verifying()

            def _finish() -> None:
                if not self._is_simulated_update:
                    return
                self._update_downloading = False
                self._staged_update_path = Path("__simulated_v2.1.0__")
                self.nav.set_update_capsule(
                    t("update_capsule_ready", v=tag),
                    state="ready",
                    tooltip=t("update_capsule_ready_tip", v=tag),
                )
                self.tray.set_update_state(tag, ready=True)
                if self._active_update_dlg is not None:
                    self._active_update_dlg.set_ready()
                else:
                    if not self.isVisible():
                        nkey = f"ready:{tag}"
                        if self._notified_tray_update_key != nkey:
                            self._notified_tray_update_key = nkey
                            self.tray.notify(t("update_ready", v=tag), t("update_capsule_ready_tip", v=tag))
                    self.show_toast(
                        t("update_ready", v=tag),
                        "success",
                        action_text=t("restart_to_update"),
                        action_cb=self._apply_staged_update,
                    )

            QTimer.singleShot(450, _finish)

        timer.timeout.connect(_tick)
        timer.start()

    def handle_update_pill_click(self) -> None:
        if self._update_downloading:
            if self._pending_update is not None and self._active_update_dlg is None:
                self._prompt_and_download_update(self._pending_update, already_downloading=True)
            return
        if self._staged_update_path is not None:
            if self._pending_update is not None and self._active_update_dlg is None:
                self._prompt_and_download_update(self._pending_update, staged=True)
                return
            self._apply_staged_update()
            return
        if self._pending_update is None:
            self.check_updates_manual()
            return
        self._prompt_and_download_update(self._pending_update)

    def _apply_staged_update(self) -> None:
        if self._is_simulated_update:
            if self._sim_timer is not None:
                self._sim_timer.stop()
                self._sim_timer.deleteLater()
                self._sim_timer = None
            self._is_simulated_update = False
            self._update_downloading = False
            self._pending_update = None
            self._staged_update_path = None
            self._notified_tray_update_key = ""
            self.nav.clear_update_pill()
            self.tray.set_update_state(None)
            self.show_toast(t("update_sim_done"), "success", 5500)
            return
        if self._staged_update_path is None:
            return
        if self.runner.running:
            self.show_toast(t("update_busy"), "warn")
            return
        close_other_windows_instances()
        ok, mode = apply_downloaded_update(self._staged_update_path)
        if ok:
            self._force_quit()
        else:
            self.show_toast(mode, "error")

    def _on_manual_update_checked(self, rel: dict[str, Any] | None, reason: str) -> None:
        self.settings_view.set_update_busy(False)
        if reason == "newer" and rel:
            self._handle_discovered_update(rel, manual=True)
        else:
            if self._pending_update is None and self._staged_update_path is None:
                self.nav.clear_update_pill()
                self.tray.set_update_state(None)
            if reason in ("same", "older"):
                self.show_toast(t("update_uptodate", v=APP_VERSION), "info")
            else:
                self.show_toast(t("update_unreachable"), "warn")

    def _prompt_and_download_update(
        self,
        rel: dict[str, Any],
        *,
        staged: bool = False,
        already_downloading: bool = False,
    ) -> None:
        tag = str(rel.get("tag_name") or "")
        kind = detect_install_kind()
        can_auto = True if self._is_simulated_update else can_self_update(kind)
        dlg = UpdateDialog(
            self,
            tag,
            release_notes(rel),
            can_auto,
            palette=self.theme_mgr.palette,
            current_version=APP_VERSION,
            staged=staged,
            releases_url=str(rel.get("html_url") or RELEASES_PAGE_URL),
        )
        if already_downloading:
            dlg.set_downloading()
        self._active_update_dlg = dlg
        dlg.startDownloadRequested.connect(
            lambda: self.start_simulated_update() if self._is_simulated_update else self._begin_update_download(rel, kind)
        )
        dlg.applyUpdateRequested.connect(self._apply_staged_update)
        try:
            self.modal_host.exec_dialog(dlg)
        finally:
            if self._active_update_dlg is dlg:
                self._active_update_dlg = None

    def _begin_update_download(self, rel: dict[str, Any], kind: InstallKind) -> None:
        if self._update_downloading:
            return
        tag = str(rel.get("tag_name") or "")
        asset_name, asset_url = select_release_asset(rel, kind)
        if not asset_name or not asset_url:
            QDesktopServices.openUrl(QUrl(RELEASES_PAGE_URL))
            return
        sums_url = find_checksums_url(rel)
        self._update_downloading = True
        last_pct = [-1]
        self.nav.set_update_capsule(
            t("update_capsule_dl_pct", v=tag, pct=0),
            state="downloading",
            progress=0.0,
            tooltip=t("update_available", v=tag),
        )

        def on_prog(done: int, total: int) -> None:
            pct = max(0, min(100, int(round((done / total) * 100)))) if total > 0 else -1

            def _ui() -> None:
                if self._active_update_dlg is not None:
                    self._active_update_dlg.set_progress(done, total)
                if pct != last_pct[0]:
                    last_pct[0] = pct
                    if pct >= 0:
                        self.nav.set_update_capsule(
                            t("update_capsule_dl_pct", v=tag, pct=pct),
                            state="downloading",
                            progress=pct / 100.0,
                            tooltip=t("update_available", v=tag),
                        )
                    else:
                        self.nav.set_update_capsule(
                            t("update_pill_downloading", v=tag),
                            state="downloading",
                            progress=0.25,
                            tooltip=t("update_available", v=tag),
                        )

            self._async.post(_ui)

        def dl_work() -> None:
            def _verify_ui() -> None:
                if self._active_update_dlg is not None:
                    self._active_update_dlg.set_verifying()
                self.nav.set_update_capsule(
                    t("update_capsule_verifying", v=tag),
                    state="downloading",
                    progress=1.0,
                    tooltip=t("update_verifying_sha"),
                )

            ok, dest, _err = download_and_verify_release_asset(
                asset_name,
                asset_url,
                sums_url,
                on_progress=on_prog,
                on_verifying=lambda: self._async.post(_verify_ui),
            )
            self._async.post(lambda: self._on_update_downloaded(ok, dest, tag))

        threading.Thread(target=dl_work, daemon=True).start()

    def _on_update_downloaded(self, ok: bool, dest: Path | None, tag: str) -> None:
        self._update_downloading = False
        if not ok or dest is None:
            self.nav.set_update_capsule(
                t("update_pill_version", v=tag),
                state="available",
                tooltip=t("update_download_failed"),
            )
            if self._active_update_dlg is not None:
                self._active_update_dlg.set_failed(t("update_download_failed"))
            else:
                self.show_toast(t("update_download_failed"), "error")
            return
        self._staged_update_path = dest
        self.nav.set_update_capsule(
            t("update_capsule_ready", v=tag),
            state="ready",
            tooltip=t("update_capsule_ready_tip", v=tag),
        )
        self.tray.set_update_state(tag, ready=True)
        if self._active_update_dlg is not None:
            self._active_update_dlg.set_ready()
        else:
            if not self.isVisible():
                nkey = f"ready:{tag}"
                if self._notified_tray_update_key != nkey:
                    self._notified_tray_update_key = nkey
                    self.tray.notify(t("update_ready", v=tag), t("update_capsule_ready_tip", v=tag))
            self.show_toast(
                t("update_ready", v=tag),
                "success",
                action_text=t("restart_to_update"),
                action_cb=self._apply_staged_update,
            )

    def show_toast(
        self,
        msg: str,
        kind: str = "info",
        ms: int = 4000,
        action_text: str | None = None,
        action_cb: Callable[[], None] | None = None,
    ) -> None:
        self.toast.show_toast(msg, kind=kind, ms=ms, action_text=action_text, action_cb=action_cb)
