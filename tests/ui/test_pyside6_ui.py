"""Headless PySide6 UI tests (pytest-qt + QT_QPA_PLATFORM=offscreen)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt

from tunnelscout.constants import resolve_app_paths
from tunnelscout.core import i18n
from tunnelscout.core.config import ConfigManager
from tunnelscout.core.database import DatabaseManager
from tunnelscout.core.locations import LocationManager
from tunnelscout.ui.dialogs.location_picker import LocationPickerDialog
from tunnelscout.ui.dialogs.port_selector import PortSelectorDialog
from tunnelscout.ui.dialogs.welcome_wizard import WelcomeWizardDialog
from tunnelscout.ui.icons import vector_icon
from tunnelscout.ui.models.results_model import ResultsTableModel, RouteFilterProxyModel
from tunnelscout.ui.models.starred_model import StarredTableModel
from tunnelscout.ui.theme import THEME_ORDER, THEMES, ThemeManager
from tunnelscout.ui.views.main_window import MainWindow
from tunnelscout.ui.widgets.controls import VelvetCheckBox


def _make_window(qtbot, tmp_path: Path) -> MainWindow:
    paths = resolve_app_paths(data_dir_override=tmp_path)
    cfg_mgr = ConfigManager(paths.config_file)
    cfg_data = cfg_mgr.load()
    cfg_data["welcome_seen"] = True
    db = DatabaseManager(paths.db_file, paths.reports_dir)
    loc_mgr = LocationManager(paths.locations_file)
    theme_mgr = ThemeManager("velvet")
    win = MainWindow(
        paths,
        cfg_mgr,
        db,
        loc_mgr,
        theme_mgr,
        cfg_data,
        disable_background_io=True,
    )
    qtbot.addWidget(win)
    return win


def test_main_window_live_theme_and_rtl_language_switch(qtbot, tmp_path):
    win = _make_window(qtbot, tmp_path)
    try:
        # Live theme switch across all 7 themes without restart
        for theme_name in THEME_ORDER:
            win.switch_theme(theme_name)
            assert win.theme_mgr.name == theme_name

        # Live switch to Persian (full RTL) and back to English (LTR)
        win.switch_language("fa")
        assert win.layoutDirection() == Qt.LayoutDirection.RightToLeft
        assert win.tab_bar.tabText(0) == i18n.STRINGS["tab_results"]["fa"]
        assert win.setup_view.combo_profiles.itemText(0) == i18n.STRINGS["choose_profile"]["fa"]

        # Verify all 3 focused pages and 4 Dashboard workspace tabs switch cleanly
        assert win.page_stack.count() == 3
        for p_idx in range(3):
            win.switch_page(p_idx)
            assert win.page_stack.currentIndex() == p_idx
        win.switch_page(0)
        assert win.tab_stack.count() == 4
        for t_idx in range(4):
            win.tab_bar.setCurrentIndex(t_idx, emit=True)
            assert win.tab_stack.currentIndex() == t_idx
            assert win.toolbar_stack.currentIndex() == t_idx
        win.tab_bar.setCurrentIndex(0, emit=True)

        win.switch_language("ru")
        assert win.layoutDirection() == Qt.LayoutDirection.LeftToRight
        assert win.tab_bar.tabText(0) == i18n.STRINGS["tab_results"]["ru"]

        win.switch_language("en")
        assert win.layoutDirection() == Qt.LayoutDirection.LeftToRight
        assert hasattr(win, "stats_strip")
    finally:
        win._shutdown()


def test_results_model_sorting_keeps_missing_last_and_updates_in_place():
    model = ResultsTableModel(THEMES["velvet"])
    model.load_rows(
        [
            {"city": "Slow", "node": "a", "country": "DE", "proto": "tcp", "port": 443, "status": "SUCCESS", "duration": 10.0, "ping": 200.0, "loss": 5.0, "speed_mbps": 4.0},
            {"city": "Missing", "node": "b", "country": "DE", "proto": "tcp", "port": 80, "status": "FAILURE", "duration": 0.0, "ping": None, "loss": None, "speed_mbps": None},
            {"city": "Fast", "node": "c", "country": "NL", "proto": "udp", "port": 53, "status": "SUCCESS", "duration": 5.0, "ping": 60.0, "loss": 0.0, "speed_mbps": 28.0},
        ]
    )
    proxy = RouteFilterProxyModel()
    proxy.setSourceModel(model)

    # Default unsorted order is Smart Rank (Fast -> Slow -> Missing)
    assert [proxy.index(r, 0).data() for r in range(3)] == ["Fast — c", "Slow — a", "Missing — b"]

    speed_col = 7
    col, order = proxy.cycle_sort(speed_col)
    assert col == speed_col and order == Qt.SortOrder.DescendingOrder
    assert [proxy.index(r, 0).data() for r in range(3)] == ["Fast — c", "Slow — a", "Missing — b"]

    col, order = proxy.cycle_sort(speed_col)
    assert order == Qt.SortOrder.AscendingOrder
    assert [proxy.index(r, 0).data() for r in range(3)] == ["Slow — a", "Fast — c", "Missing — b"]

    # 3rd click resets back to Smart Rank
    col, _order = proxy.cycle_sort(speed_col)
    assert col == -1
    assert [proxy.index(r, 0).data() for r in range(3)] == ["Fast — c", "Slow — a", "Missing — b"]


def test_location_picker_tree_tristate_and_search(qtbot, tmp_path):
    paths = resolve_app_paths(data_dir_override=tmp_path)
    locs = [
        {"city": "Frankfurt", "location": "Castle", "country": "Germany", "country_code": "de", "continent": "Europe", "is_free": True},
        {"city": "Berlin", "location": "Wall", "country": "Germany", "country_code": "de", "continent": "Europe", "is_free": False},
        {"city": "Miami", "location": "Vice", "country": "US East", "country_code": "us", "continent": "North America", "is_free": False},
    ]
    dlg = LocationPickerDialog(None, paths.assets_dir, locs, {"Frankfurt|Castle"}, set())
    qtbot.addWidget(dlg)
    assert dlg.model.rowCount() == 2
    dlg._select_region("USA")
    assert dlg.model.rowCount() == 1
    dlg._select_region("All")
    dlg.entry_search.setText("Miami")
    assert dlg.model.rowCount() == 1
    assert dlg.selected_keys() == {"Frankfurt|Castle"}


def test_welcome_wizard_slides_and_lang_switch(qtbot):
    wiz = WelcomeWizardDialog(None, cli_ok=True, diag_opt_in=True, dont_show_again=False)
    qtbot.addWidget(wiz)
    assert wiz.stack.currentIndex() == 0
    wiz.btn_next.click()
    assert wiz.stack.currentIndex() == 1
    wiz._switch_lang("fa")
    assert wiz.layoutDirection() == Qt.LayoutDirection.RightToLeft
    wiz._switch_lang("en")
    assert wiz.layoutDirection() == Qt.LayoutDirection.LeftToRight
    wiz.btn_next.click()
    assert wiz.stack.currentIndex() == 2


def test_location_picker_star_selected_and_port_selector_velvet_checkbox(qtbot, tmp_path):
    paths = resolve_app_paths(data_dir_override=tmp_path)
    locs = [
        {"city": "Frankfurt", "location": "Castle", "country": "Germany", "country_code": "de", "continent": "Europe", "is_free": True},
    ]
    starred_capture: list[tuple[list[dict], bool]] = []
    dlg = LocationPickerDialog(
        None,
        paths.assets_dir,
        locs,
        {"Frankfurt|Castle"},
        set(),
        on_star_keys=lambda items, flag: starred_capture.append((items, flag)),
    )
    qtbot.addWidget(dlg)
    dlg._star_selected()
    assert len(starred_capture) == 1
    assert starred_capture[0][1] is True
    assert starred_capture[0][0][0]["city"] == "Frankfurt"

    s_model = StarredTableModel(THEMES["velvet"])
    s_model.set_rows([{"city": "Frankfurt", "node": "Castle", "country": "Germany", "proto": "", "port": 0}])
    assert s_model.index(0, 2).data() == i18n.t("route_auto")

    pdlg = PortSelectorDialog(dlg, "udp", {53: True, 443: False}, THEMES["velvet"])
    qtbot.addWidget(pdlg)
    assert isinstance(pdlg._checks[53], VelvetCheckBox)
    assert pdlg.result_ports() == {53: True, 443: False}


def test_interactive_spotlight_tour_steps(qtbot, tmp_path):
    win = _make_window(qtbot, tmp_path)
    try:
        win.show()
        win._start_tour()
        assert win._tour_overlay.isVisible()
        assert len(win._tour_overlay._steps) == 4
        assert win.page_stack.currentIndex() == 1  # Setup page (scope_box)
        win._tour_overlay.next_step()
        assert win._tour_overlay._idx == 1
        assert win.page_stack.currentIndex() == 1  # Setup page (proto_card)
        win._tour_overlay.next_step()
        assert win.page_stack.currentIndex() == 0  # Dashboard (btn_quick)
        win._tour_overlay.next_step()
        assert win._tour_overlay._idx == 3
        assert win.page_stack.currentIndex() == 2  # Settings (chk_watchdog)
        win._tour_overlay.next_step()
        assert not win._tour_overlay.isVisible()
        assert win.page_stack.currentIndex() == 0  # Returns to Dashboard
        assert win.runner.running is False
    finally:
        win._shutdown()


def test_vector_icons_and_motion_skip_scrollarea(qtbot):
    from PySide6.QtWidgets import QTableView
    from tunnelscout.ui.motion import fade_in_widget

    for name in ("compass", "globe", "star", "star_filled", "activity", "terminal", "settings", "zap", "play", "shield"):
        ic = vector_icon(name, "#E5D9C5", 16)
        assert not ic.isNull()

    tbl = QTableView()
    qtbot.addWidget(tbl)
    tbl.show()
    assert fade_in_widget(tbl, duration=150) is None
    assert tbl.graphicsEffect() is None


def test_live_animations_do_not_crash_after_completion(qtbot, tmp_path, monkeypatch):
    from tunnelscout.ui.motion import set_reduced_motion

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    set_reduced_motion(False)
    win = _make_window(qtbot, tmp_path)
    try:
        win.show()

        # 1. ToggleSwitch animation across completion boundary
        sw = win.setup_view.chk_filter_favs
        sw.setChecked(True)
        qtbot.wait(190)
        sw.setChecked(False)
        qtbot.wait(50)

        # 2. NavigationSidebar + SegmentedControl animations across completion boundary
        win.nav.nav_button(1).click()
        qtbot.wait(210)
        win.nav.nav_button(2).click()
        qtbot.wait(210)
        win.nav.nav_button(0).click()
        qtbot.wait(50)
        win.tab_bar.setCurrentIndex(2, emit=True)
        qtbot.wait(190)
        win.tab_bar.setCurrentIndex(0, emit=True)
        qtbot.wait(40)

        # 2b. HeroStatusCard state transitions (connecting -> phase -> connected -> best disconnected)
        sample_route = {
            "city": "Frankfurt",
            "node": "Castle",
            "country": "Germany",
            "proto": "stealth",
            "port": 443,
            "ping": 118.0,
            "loss": 0.0,
            "duration": 9.2,
            "speed_mbps": 14.2,
        }
        win.hero.set_connecting(sample_route, country_code="de")
        win.hero.phase_bar.set_phase(0, "done", 0.4)
        win.hero.phase_bar.set_phase(1, "active")
        qtbot.wait(120)
        win.hero.set_idle_best(sample_route, sample_route, country_code="de", is_starred=True, has_faster=False)
        qtbot.wait(40)
        win.hero.set_idle_best(sample_route, None, country_code="de", is_starred=True, has_faster=False)
        assert win.hero._mode == "best"

        # 3. AnimatedYieldBar animation across completion boundary
        win.insights.update_results(
            [
                {"proto": "wireguard", "port": 1194, "status": "SUCCESS"},
                {"proto": "udp", "port": 53, "status": "FAILURE"},
            ]
        )
        qtbot.wait(270)
        win.insights.update_results(
            [
                {"proto": "wireguard", "port": 1194, "status": "FAILURE"},
                {"proto": "udp", "port": 53, "status": "SUCCESS"},
            ]
        )
        qtbot.wait(50)

        # 4. SpotlightTourOverlay spotlight rect animation across completion boundary
        win._start_tour()
        win._tour_overlay.next_step()
        qtbot.wait(270)
        win._tour_overlay.next_step()
        qtbot.wait(50)
        win._tour_overlay.stop()
    finally:
        set_reduced_motion(False)
        win._shutdown()


def test_constant_hero_height_widths_stage_reset_and_sort_stability(qtbot, tmp_path):
    win = _make_window(qtbot, tmp_path)
    try:
        win.resize(1240, 800)
        win.show()
        sample = {
            "city": "Frankfurt",
            "node": "Castle",
            "country": "Germany",
            "proto": "stealth",
            "port": 443,
            "status": "SUCCESS",
            "duration": 9.2,
            "ping": 118.0,
            "loss": 0.0,
            "speed_mbps": 14.2,
        }
        win._on_result_added(sample)
        win._on_result_added(
            {
                "city": "Zurich",
                "node": "Alphorn",
                "country": "Switzerland",
                "proto": "udp",
                "port": 53,
                "status": "FAILURE",
                "duration": 10.0,
                "ping": None,
                "loss": None,
                "speed_mbps": None,
            }
        )

        # 1. Constant 148px Hero height across all states
        assert win.hero.height() == 148
        win.hero.set_connecting(sample, country_code="de")
        assert win.hero.height() == 148
        win.hero.phase_bar.set_phase(0, "done", 0.5)
        win.hero.phase_bar.set_phase(1, "fail")
        win.hero.set_running_progress(2, 10, "Zurich", "Alphorn", "Switzerland", "udp:53", country_code="ch")
        assert win.hero.height() == 148
        # Verify stage reset cleared stale previous test colors
        assert [p._state for p in win.hero.phase_bar._pills] == ["idle", "idle", "idle", "idle", "idle"]

        win.hero.set_idle_best(sample, sample, country_code="de", is_starred=False, has_faster=True)
        assert win.hero.height() == 148
        w_unstarred = win.hero._btn_star.width()
        win.hero.set_idle_best(sample, sample, country_code="de", is_starred=True, has_faster=True)
        assert win.hero._btn_star.width() == w_unstarred
        assert win.hero.height() == 148

        # 2. Fixed Start button width when test count changes
        start_w0 = win.btn_start.width()
        win.btn_start.setText(i18n.t("start_n", n="7,020"))
        assert win.btn_start.width() == start_w0

        # 3. Table column widths stay identical on sort & Best per country; Shift+Click multi-sort works
        tbl = win.results_view.table
        before_widths = [tbl.columnWidth(c) for c in range(tbl.model().columnCount())]
        win.results_view._on_header_click(0, shift=False)
        after_widths = [tbl.columnWidth(c) for c in range(tbl.model().columnCount())]
        assert after_widths == before_widths
        assert win.results_view.proxy.sort_specs() == [("location", False)]
        win.results_view._on_header_click(4, shift=True)
        assert win.results_view.proxy.sort_specs() == [("location", False), ("connect", False)]
        win.results_view.reset_to_smart_rank()
        assert win.results_view.proxy.sort_column() == -1

        win.starred_view._on_header_click(0, shift=False)
        win.starred_view._on_header_click(1, shift=True)
        assert win.starred_view.proxy.sort_specs() == [("location", False), ("country", False)]
        win.starred_view.reset_to_smart_rank()
        assert win.starred_view.proxy.sort_column() == -1

        # Best routes Location column width invariant when toggling Best per country
        best_tbl = win.best_view.table
        w_b0 = best_tbl.columnWidth(0)
        win._on_best_per_country_toggled(True)
        assert best_tbl.columnWidth(0) == w_b0
        win._on_best_per_country_toggled(False)
        assert best_tbl.columnWidth(0) == w_b0

        # 4. Transient poll never drops connected Hero state; 2 explicit disconnects do
        win._set_connected("Frankfurt — Castle · stealth:443", sample)
        win._apply_polled_status({"connected": False, "transient": True, "explicit_disconnected": False})
        assert win._connected_label is not None
        win._apply_polled_status({"connected": False, "transient": False, "explicit_disconnected": True})
        assert win._connected_label is not None
        win._apply_polled_status({"connected": False, "transient": False, "explicit_disconnected": True})
        assert win._connected_label is None

        # 4b. Manual disconnect in Windscribe log clears connected Hero state immediately (even while transient)
        win._set_connected("Frankfurt — Castle · stealth:443", sample)
        win._apply_polled_status({"connected": False, "transient": True, "explicit_disconnected": False, "manual_disconnect": True})
        assert win._connected_label is None

        # 4c. Connection: Error clears connected state after 2 polls
        win._set_connected("Frankfurt — Castle · stealth:443", sample)
        win._apply_polled_status({"connected": False, "transient": False, "explicit_disconnected": False, "connection_error": True})
        assert win._connected_label is not None
        win._apply_polled_status({"connected": False, "transient": False, "explicit_disconnected": False, "connection_error": True})
        assert win._connected_label is None

        # 4c2. Even while Watchdog is running, persistent explicit disconnect and manual disconnect clear the green bar
        orig_wd_type = type(win.watchdog)
        class _FakeRunningWd:
            running = True
            stopped = False
            def stop(self):
                self.stopped = True
                self.running = False
        fake_wd = _FakeRunningWd()
        orig_wd = win.watchdog
        win.watchdog = fake_wd
        try:
            win._set_connected("Frankfurt — Castle · stealth:443", sample)
            win._apply_polled_status({"connected": False, "transient": False, "explicit_disconnected": True})
            assert win._connected_label is not None
            win._apply_polled_status({"connected": False, "transient": False, "explicit_disconnected": True})
            assert win._connected_label is None
            assert fake_wd.running is True  # watchdog itself stays armed for failover

            win._set_connected("Frankfurt — Castle · stealth:443", sample)
            win._apply_polled_status({"connected": False, "transient": True, "explicit_disconnected": False, "manual_disconnect": True})
            assert win._connected_label is None
            assert fake_wd.stopped is True
        finally:
            win.watchdog = orig_wd
            assert orig_wd_type is type(win.watchdog)

        # 4c3. Same server switching protocol/port (e.g. ikev2:500 -> TCP:8080) updates displayed route & Hero immediately
        old_ikev2 = {
            "city": "Frankfurt",
            "node": "Castle",
            "country": "Germany",
            "proto": "ikev2",
            "port": 500,
            "status": "SUCCESS",
            "ping": 120.0,
            "loss": 0.0,
            "duration": 2.1,
        }
        win.results_model.upsert_row(old_ikev2)
        win._set_connected("Frankfurt - Castle · IKEv2:500", old_ikev2)
        win._apply_polled_status({
            "connected": True,
            "transient": False,
            "explicit_disconnected": False,
            "server": "Frankfurt - Castle",
            "protocol": "TCP:8080",
        })
        assert win._active_route is not None
        assert win._active_route["proto"] == "tcp"
        assert win._active_route["port"] == 8080
        assert "TCP:8080" in (win._connected_label or "")
        assert "ikev2" not in (win._connected_label or "").lower()

        # 4d. Stale _poll_in_flight (> 10s) does not permanently freeze polling
        import time as _time
        win._disable_bg_io = False
        win._poll_in_flight = True
        win._poll_started_ts = _time.monotonic() - 15.0
        old_seq = win._poll_seq
        orig_probe = win.backend.probe_status_raw
        win.backend.probe_status_raw = lambda timeout=4.0: "Connection: Connected to Dallas - BBQ"
        win._on_poll_tick()
        assert win._poll_seq == old_seq + 1
        win._disable_bg_io = True
        win._poll_timer.stop()
        win.backend.probe_status_raw = orig_probe

        # 5. Green pill switches to Dashboard without disconnecting
        win._set_connected("Frankfurt — Castle · stealth:443", sample)
        win.switch_page(2)
        win._btn_connected_pill.click()
        assert win.page_stack.currentIndex() == 0
        assert win._connected_label is not None

        # 6. Inline DB count/clear work cleanly for Skip already tested OFF
        assert win.db.count_results() == 0
        win.db.record_result("Castle", "Frankfurt", "Germany", "stealth", 443, "SUCCESS", 3.0, 110.0, 0.0, "Manual", net_fp="n1")
        assert win.db.count_results("n1") == 1
        win.db.clear_results("n1")
        assert win.db.count_results("n1") == 0

        # 7. ModalOverlayHost frosted backdrop & centered card positioning
        win.modal_host.setGeometry(win.rect())
        win.modal_host._capture_blurred_backdrop()
        assert not win.modal_host._backdrop_pm.isNull()
    finally:
        win._shutdown()


def test_collapsed_sidebar_dot_centering_vector_star_and_referral_card(qtbot, tmp_path):
    from PySide6.QtWidgets import QLabel

    from tunnelscout.ui.models.results_model import ROLE_IS_STARRED

    win = _make_window(qtbot, tmp_path)
    try:
        win.resize(1240, 800)
        win.show()
        sample = {
            "city": "Frankfurt",
            "node": "Castle",
            "country": "Germany",
            "proto": "stealth",
            "port": 443,
            "status": "SUCCESS",
            "duration": 9.2,
            "ping": 118.0,
            "loss": 0.0,
            "speed_mbps": 14.2,
        }
        win._on_result_added(sample)
        win._set_routes_starred([sample], True)
        idx0 = win.results_model.index(0, 0)
        assert win.results_model.data(idx0, ROLE_IS_STARRED) is True
        assert "★" not in str(win.results_model.data(idx0, Qt.ItemDataRole.DisplayRole))

        # Collapsed sidebar dot sits dead-center inside the 38x38 dock card
        win.nav.set_cli_ready(True)
        win.nav.set_expanded(False)
        qtbot.wait(30)
        dot_center = win.nav._cli_dot.geometry().center()
        dock_center = win.nav._dock_card.rect().center()
        assert abs(dot_center.x() - dock_center.x()) <= 1
        assert abs(dot_center.y() - dock_center.y()) <= 1

        # Welcome referral card uses a single focusable surface + passive CTA badge label
        wiz = WelcomeWizardDialog(
            win,
            cli_ok=True,
            diag_opt_in=True,
            dont_show_again=False,
            palette=win.theme_mgr.palette,
            current_lang="en",
        )
        wiz._go(2)
        assert isinstance(wiz._lbl_ref_cta, QLabel)
        assert wiz._lbl_ref_cta.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        wiz._ref_card._apply_style(True)
        assert win.theme_mgr.palette.ACCENT in wiz._lbl_ref_cta.styleSheet()
        wiz._ref_card._apply_style(False)
        assert win.theme_mgr.palette.ACCENT_SOFT in wiz._lbl_ref_cta.styleSheet()
        wiz.close()

        # Parallel Docker workers combo stays locked at 1 when Docker is unavailable
        sv = win.settings_view
        assert not sv.combo_workers.isEnabled()
        assert sv.combo_workers.currentData() == 1
        sv.set_running_locked(True)
        sv.set_running_locked(False)
        assert not sv.combo_workers.isEnabled()
        sv.set_docker_status(True, "27.1.1")
        assert sv.combo_workers.isEnabled()
        sv.combo_workers.setCurrentIndex(2)
        assert sv.combo_workers.currentData() == 3
        sv.set_docker_status(False, "")
        assert not sv.combo_workers.isEnabled()
        assert sv.combo_workers.currentData() == 1
    finally:
        win._shutdown()


def test_v2_ui_polish_stats_click_log_filter_hover_table_and_combos(qtbot, tmp_path):
    from tunnelscout.ui.widgets.controls import VelvetComboBox

    win = _make_window(qtbot, tmp_path)
    try:
        win.resize(1240, 800)
        win.show()
        rows = [
            {
                "city": "Frankfurt",
                "node": "Castle",
                "country": "Germany",
                "proto": "stealth",
                "port": 443,
                "status": "SUCCESS",
                "duration": 8.0,
                "ping": 110.0,
                "loss": 0.0,
                "speed_mbps": 15.0,
            },
            {
                "city": "Paris",
                "node": "Seine",
                "country": "France",
                "proto": "udp",
                "port": 53,
                "status": "FAILURE",
                "duration": 20.0,
                "ping": None,
                "loss": None,
                "speed_mbps": None,
            },
        ]
        for r in rows:
            win._on_result_added(r)

        # StatsStrip click-to-filter and jump to Best routes
        win.stats_strip.cellClicked.emit("stat_connected")
        assert win.results_view.proxy.rowCount() == 1
        assert "Frankfurt" in str(win.results_view.proxy.index(0, 0).data())
        win.stats_strip.cellClicked.emit("stat_failed")
        assert win.results_view.proxy.rowCount() == 1
        assert "Paris" in str(win.results_view.proxy.index(0, 0).data())
        win.stats_strip.cellClicked.emit("stat_best")
        assert win.tab_bar.currentIndex() == 1

        # HoverTableView hover row state updates cleanly
        win.results_view.table._set_hovered_row(0)
        assert win.results_view.table.hovered_row() == 0
        assert win.results_view.table.property("hoveredRow") == 0

        # VelvetComboBox unified across Setup, Settings, and Network scope
        assert isinstance(win.setup_view.combo_profiles, VelvetComboBox)
        assert isinstance(win.settings_view.combo_theme, VelvetComboBox)
        assert isinstance(win.settings_view.combo_workers, VelvetComboBox)
        assert isinstance(win.network_scope._combo, VelvetComboBox)

        # LogView live search and Errors filter
        win.log_view.append_line("Connected to Frankfurt", "SUCCESS")
        win.log_view.append_line("Timeout on Paris", "FAILURE")
        win.log_view._on_filter("errors")
        txt_err = win.log_view.txt.toPlainText()
        assert "Timeout on Paris" in txt_err
        assert "Connected to Frankfurt" not in txt_err
        win.log_view._on_filter("all")
        win.log_view.entry_search.setText("frankfurt")
        assert "Connected to Frankfurt" in win.log_view.txt.toPlainText()
        assert "Timeout on Paris" not in win.log_view.txt.toPlainText()
        win.log_view.clear_log()
        assert win.log_view.txt.toPlainText() == ""
    finally:
        win._shutdown()


def test_responsive_narrow_layout_live_motion_uniform_yields_and_update_dialog(qtbot, tmp_path):
    from PySide6.QtWidgets import QBoxLayout

    from tunnelscout.ui.dialogs.update_dialog import UpdateDialog
    from tunnelscout.ui.motion import set_reduced_motion

    win = _make_window(qtbot, tmp_path)
    try:
        sample = {
            "city": "Ashburn",
            "node": "Bles Park",
            "country": "US East",
            "proto": "udp",
            "port": 53,
            "status": "SUCCESS",
            "duration": 10.1,
            "ping": 215.0,
            "loss": 15.0,
            "speed_mbps": 2.2,
        }
        win._on_result_added(sample)
        win._set_connected("Ashburn — Bles Park · udp:53", sample)

        # Narrow window (1040x660) stacks tab bar & search cleanly and collapses secondary buttons
        win.resize(1040, 660)
        win.show()
        qtbot.wait(40)
        assert win._bar_layout.direction() == QBoxLayout.Direction.TopToBottom
        assert win.btn_disconnect.text() == ""
        assert win.nav._btn_collapse.focusPolicy() == Qt.FocusPolicy.NoFocus

        # Wide window restores single-row layout and full labels
        win.resize(1240, 800)
        qtbot.wait(40)
        assert win._bar_layout.direction() == QBoxLayout.Direction.LeftToRight
        assert win.btn_disconnect.text() != ""

        # Uniform protocol yield badge & port button sizes
        yield_sizes = {entry[2].size() for entry in win.setup_view.protocol_list._row_widgets.values()}
        port_sizes = {entry[3].size() for entry in win.setup_view.protocol_list._row_widgets.values()}
        assert len(yield_sizes) == 1
        assert len(port_sizes) == 1

        # Live Reduce animations stops Hero pulse timer immediately mid-connection
        win.hero.set_connecting(sample, country_code="us")
        set_reduced_motion(True)
        win._on_reduced_motion_toggled(True)
        assert not win.hero._pulse_timer.isActive()
        set_reduced_motion(False)

        # UpdateDialog 3-state transitions (Notes -> Downloading -> Ready -> Retry)
        dlg = UpdateDialog(win, "v2.1.0", "## Changes\n- Faster sorting", True, palette=win.theme_mgr.palette)
        assert dlg._footer_stack.currentIndex() == 0
        dlg.set_progress(12 * 1024 * 1024, 24 * 1024 * 1024)
        assert dlg._footer_stack.currentIndex() == 1
        assert dlg._progress.value() == 50
        dlg.set_verifying()
        assert "SHA-256" in dlg._lbl_prog.text()
        dlg.set_ready()
        assert dlg._footer_stack.currentIndex() == 2
        dlg.set_failed("Checksum mismatch")
        assert dlg._failed is True
        dlg.close()
    finally:
        win._shutdown()


def test_rapid_header_sort_capsule_update_cli_path_and_all_themes(qtbot, tmp_path, monkeypatch):
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent

    from tunnelscout.ui.theme import THEME_ORDER, THEMES

    win = _make_window(qtbot, tmp_path)
    try:
        win.resize(1240, 800)
        win.show()
        rows = [
            {
                "city": "Zurich",
                "node": "Alphorn",
                "country": "Switzerland",
                "proto": "stealth",
                "port": 443,
                "status": "SUCCESS",
                "duration": 10.5,
                "ping": 150.0,
                "loss": 0.0,
                "speed_mbps": 8.0,
            },
            {
                "city": "Amsterdam",
                "node": "Tulip",
                "country": "Netherlands",
                "proto": "udp",
                "port": 53,
                "status": "SUCCESS",
                "duration": 5.2,
                "ping": 120.0,
                "loss": 5.0,
                "speed_mbps": 12.0,
            },
        ]
        for r in rows:
            win._on_result_added(r)

        # 1. 5 rapid header clicks (including Qt MouseButtonDblClick on clicks 2 & 4) all fire!
        hdr = win.results_view._header
        vp = hdr.viewport()
        sec_x = hdr.sectionViewportPosition(0) + hdr.sectionSize(0) / 2.0
        pt = QPointF(sec_x, hdr.height() / 2.0)
        emitted: list[tuple[int, bool]] = []
        hdr.sectionSortClicked.connect(lambda c, s: emitted.append((c, s)))
        seq = (
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.MouseButtonDblClick,
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.MouseButtonDblClick,
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
        )
        for ev_t in seq:
            ev = QMouseEvent(
                ev_t,
                pt,
                vp.mapToGlobal(pt.toPoint()),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton if ev_t != QEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
            if ev_t == QEvent.Type.MouseButtonPress:
                hdr.mousePressEvent(ev)
            elif ev_t == QEvent.Type.MouseButtonDblClick:
                hdr.mouseDoubleClickEvent(ev)
            else:
                hdr.mouseReleaseEvent(ev)
        assert len(emitted) == 5
        # After 5 plain clicks on Location: asc, desc, reset, asc, desc
        assert win.results_view.proxy.sort_specs() == [("location", True)]

        # In-place sort with active filter keeps filtering valid
        win.results_view.entry_search.setText("amsterdam")
        assert win.results_view.proxy.rowCount() == 1
        win.results_view._on_header_click(0, shift=False)
        assert win.results_view.proxy.rowCount() == 1
        win.results_view.entry_search.setText("")

        # 2. StarredView context menu uses testStarredRequested (no AttributeError)
        assert hasattr(win.starred_view, "testStarredRequested")
        assert not hasattr(win.starred_view, "testSelectedRequested")

        # 3. Manual update check when up-to-date never leaves stuck sidebar capsule
        win.nav.clear_update_pill()
        win._on_manual_update_checked(None, "older")
        assert win.nav._has_update is False
        assert not win.nav._btn_update.isVisible()

        # Simulated Antigravity auto-update shows downloading -> ready -> clears on apply
        win.check_updates_manual(force_simulate=True)
        assert win.nav._has_update is True
        assert win.nav._update_state == "downloading"
        assert win.nav._btn_update.isVisible()
        win.nav.set_update_capsule("Update ready · v2.1.0", state="ready")
        win._staged_update_path = win._staged_update_path or tmp_path / "sim"
        win._apply_staged_update()
        assert win.nav._has_update is False
        assert not win.nav._btn_update.isVisible()

        # Single top-bar Stop button reflects Stopping… immediately and resets symmetrically on finish
        from tunnelscout.core.i18n import t

        win.hero.set_connecting(rows[0], country_code="ch")
        win._set_running_ui(True)
        assert not hasattr(win.hero, "_btn_stop_hero")
        assert win.btn_stop.isVisible()
        win.stop_run()
        assert win.hero._lbl_caption.text() == t("stopping")
        assert not win.btn_stop.isEnabled()
        assert win.btn_stop.text() == t("stopping")
        win._on_connect_finished(rows[0], False, {"attempted": False})
        assert win.btn_stop.isEnabled()
        assert win.btn_stop.text() == t("stop")

        # 4. Settings Windscribe CLI box displays resolved path when config cli_path is empty
        fake_cli = str(tmp_path / "windscribe-cli.exe")
        (tmp_path / "windscribe-cli.exe").write_text("", encoding="utf-8")
        monkeypatch.setattr("tunnelscout.ui.views.main_window.resolve_cli_path", lambda _v="": fake_cli)
        win.settings_view.entry_cli.setText("")
        win._refresh_cli_status()
        assert win.settings_view.entry_cli.text() == fake_cli

        # 5. Live switching across all 7 themes updates Hero metric colors & Toast preserves kind
        win._set_connected("Zurich — Alphorn · stealth:443", rows[0])
        win.show_toast("Error test", kind="error", ms=0)
        for th in THEME_ORDER:
            win.switch_theme(th)
            qtbot.wait(10)
            pal = THEMES[th]
            conn_style = win.hero._metric_labels["connect_time"][1].styleSheet().lower()
            assert pal.TEXT.lower() in conn_style
            assert win.toast._last_kind == "error"
            assert pal.BAD_TEXT.lower() in win.toast._lbl.styleSheet().lower()
    finally:
        win._shutdown()


def test_single_instance_guard_qt_signals(qtbot, tmp_path):
    from tunnelscout.instance import SingleInstanceGuard, notify_existing_instance

    guard = SingleInstanceGuard(tmp_path)
    seen: list[str] = []
    guard.showRequested.connect(lambda: seen.append("SHOW"))
    guard.quitRequested.connect(lambda: seen.append("QUIT"))
    assert guard.start() is True
    try:
        assert notify_existing_instance(tmp_path, "SHOW") is True
        assert notify_existing_instance(tmp_path, "QUIT") is True
        qtbot.waitUntil(lambda: "SHOW" in seen and "QUIT" in seen, timeout=2000)
    finally:
        guard.stop()
