"""Regression tests for PySide6 UI bug-fix and audit-hardening items."""

from __future__ import annotations

import inspect
import os
import sqlite3
import threading
import time
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionComboBox, QWidget

from tunnelscout.core.database import DatabaseManager
from tunnelscout.core.diagnostics import build_telemetry_payload
from tunnelscout.core.i18n import set_language, t
from tunnelscout.core.models import NetworkInfo
from tunnelscout.core.updater import release_notes
from tunnelscout.ui.dialogs.feedback_dialog import FeedbackDialog
from tunnelscout.ui.dialogs.location_picker import LocationPickerDialog
from tunnelscout.ui.dialogs.update_dialog import UpdateDialog
from tunnelscout.ui.theme import THEMES, build_qss
from tunnelscout.ui.tray import TrayManager
from tunnelscout.ui.views import main_window as mw_mod
from tunnelscout.ui.widgets.controls import VelvetComboBox
from tunnelscout.ui.widgets.network_pill import NetworkScopeWidget


def _get_qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


def test_feedback_dialog_marshals_background_callback_to_gui_thread():
    app = _get_qapp()
    parent = QWidget()
    gui_thread = threading.get_ident()
    seen_threads: list[int] = []
    worker_done = threading.Event()
    accepted = []

    def on_submit(_extra, done):
        def _bg():
            done(True, "")
            worker_done.set()

        threading.Thread(target=_bg, daemon=True).start()
        return True

    dlg = FeedbackDialog(parent, on_submit=on_submit, on_warn=lambda _m: None)
    orig_done = dlg._on_submit_done

    def _spy(ok: bool, err: str) -> None:
        seen_threads.append(threading.get_ident())
        orig_done(ok, err)

    dlg._submit_done.disconnect(orig_done)
    dlg._submit_done.connect(_spy)
    dlg.accept = lambda: accepted.append(True)  # type: ignore[method-assign]
    dlg.show()
    dlg.txt_msg.setPlainText("Great app!")
    dlg._submit()

    assert worker_done.wait(timeout=3.0)
    deadline = time.monotonic() + 2.0
    while not seen_threads and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)

    assert seen_threads == [gui_thread]
    assert accepted == [True]
    assert dlg._btn_send.isEnabled() is True
    dlg.close()
    parent.close()


def test_location_picker_on_star_keys_annotation():
    sig = inspect.signature(LocationPickerDialog.__init__)
    ann = str(sig.parameters["on_star_keys"].annotation)
    assert "list[dict[str, Any]]" in ann


def test_async_signal_helper_drops_callbacks_after_close():
    app = _get_qapp()
    helper = mw_mod._AsyncSignalHelper()
    ran = []
    helper.post(lambda: ran.append("before"))
    app.processEvents()
    assert ran == ["before"]

    helper.close()
    helper.post(lambda: ran.append("after"))
    app.processEvents()
    assert ran == ["before"]


def test_networks_asn_migration_and_detect_store_network_fallback(tmp_path, monkeypatch):
    db_path = tmp_path / "net_legacy.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE networks (
            net_fp TEXT PRIMARY KEY, label TEXT NOT NULL DEFAULT '',
            isp TEXT NOT NULL DEFAULT '', country TEXT NOT NULL DEFAULT '',
            city TEXT NOT NULL DEFAULT '', iface_hint TEXT NOT NULL DEFAULT '',
            first_seen TEXT NOT NULL, last_seen TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO networks VALUES ('v2:home', 'Home', 'Irancell', 'Iran', 'Tehran', 'wlan0', '2026-01-01', '2026-01-01')"
    )
    conn.commit()
    conn.close()

    db = DatabaseManager(db_path, tmp_path / "reports")
    try:
        # 1. Existing cached ISP for v2:home: when VPN is active or fetch fails, falls back to SQLite row
        fetch_calls = []
        monkeypatch.setattr(
            mw_mod,
            "detect_physical_network",
            lambda: NetworkInfo(net_fp="v2:home", iface_hint="wlan0"),
        )
        monkeypatch.setattr(
            mw_mod,
            "fetch_isp_if_vpn_disconnected",
            lambda *_a, **_kw: (fetch_calls.append(True), None)[1],
        )
        stub = SimpleNamespace(
            db=db,
            _disable_bg_io=False,
            runner=SimpleNamespace(running=False),
            backend=SimpleNamespace(probe_status_raw=lambda timeout=4.0: "Connection: Connected to Paris - Seine"),
        )
        info, isp_info, verified = mw_mod.MainWindow._detect_and_store_network(stub, allow_fetch=True)
        assert verified is True
        assert isp_info["isp"] == "Irancell"
        assert isp_info["country"] == "Iran"
        assert isp_info["city"] == "Tehran"
        assert info.label == "Home"
        assert len(fetch_calls) == 1

        # 2. When VPN is cleanly Disconnected, fresh live fetch OVERWRITES cached SQLite row (including city/asn)
        monkeypatch.setattr(
            mw_mod,
            "fetch_isp_if_vpn_disconnected",
            lambda *_a, **_kw: {"country": "Iran", "city": "Isfahan", "isp": "Shatel", "asn": "AS31549"},
        )
        info_fresh, isp_fresh, verified_fresh = mw_mod.MainWindow._detect_and_store_network(stub, allow_fetch=True)
        assert verified_fresh is True
        assert isp_fresh == {"country": "Iran", "city": "Isfahan", "isp": "Shatel", "asn": "AS31549"}
        saved_home = db.get_network("v2:home")
        assert saved_home is not None
        assert (saved_home["isp"], saved_home["country"], saved_home["city"], saved_home["asn"]) == (
            "Shatel",
            "Iran",
            "Isfahan",
            "AS31549",
        )
        assert info_fresh.isp == "Shatel"
        assert info_fresh.city == "Isfahan"

        # 3. Verify telemetry payload keeps country, city, isp, and asn
        payload = build_telemetry_payload("TunnelScout", "2.0.1", None, event="session", isp_info=isp_fresh)
        assert (payload["country"], payload["city"], payload["isp"], payload["asn"]) == (
            "Iran",
            "Isfahan",
            "Shatel",
            "AS31549",
        )

        # 4. Unknown net_fp while VPN is active does NOT persist fake VPN country
        monkeypatch.setattr(
            mw_mod,
            "detect_physical_network",
            lambda: NetworkInfo(net_fp="v2:cafe", iface_hint="wlan0"),
        )
        monkeypatch.setattr(mw_mod, "fetch_isp_if_vpn_disconnected", lambda *_a, **_kw: None)
        _info2, isp_info2, verified2 = mw_mod.MainWindow._detect_and_store_network(stub, allow_fetch=True)
        assert verified2 is False
        assert isp_info2["isp"] == ""
        cafe_row = db.get_network("v2:cafe")
        assert cafe_row is not None and cafe_row["isp"] == "" and cafe_row["country"] == ""
        assert NetworkScopeWidget._display_label(cafe_row, vpn_active=True) == t("net_unknown_vpn")
        assert NetworkScopeWidget._display_label(db.get_network("v2:home"), vpn_active=True) == "Home"

        # 5. Once VPN disconnects, real ISP + city + ASN are fetched and persisted
        monkeypatch.setattr(
            mw_mod,
            "fetch_isp_if_vpn_disconnected",
            lambda *_a, **_kw: {"country": "Iran", "city": "Shiraz", "isp": "MCI", "asn": "AS197207"},
        )
        info3, isp_info3, verified3 = mw_mod.MainWindow._detect_and_store_network(stub, allow_fetch=True)
        assert verified3 is True
        assert isp_info3["asn"] == "AS197207"
        saved_cafe = db.get_network("v2:cafe")
        assert saved_cafe is not None
        assert (saved_cafe["isp"], saved_cafe["country"], saved_cafe["city"], saved_cafe["asn"]) == (
            "MCI",
            "Iran",
            "Shiraz",
            "AS197207",
        )
        assert info3.isp == "MCI"
    finally:
        db.close()


def test_update_dialog_renders_full_github_compare_link():
    _get_qapp()
    parent = QWidget()
    body = "**Full Changelog**: https://github.com/Ah-madadi/TunnelScout/compare/v2.0.1...v2.0.2"
    dlg = UpdateDialog(
        parent,
        "v2.0.2",
        release_notes({"body": body}),
        True,
        releases_url="https://github.com/Ah-madadi/TunnelScout/releases/tag/v2.0.2",
    )
    html = dlg._notes.toHtml()
    assert 'href="https://github.com/Ah-madadi/TunnelScout/compare/v2.0.1...v2.0.2"' in html
    assert dlg._releases_url.endswith("/releases/tag/v2.0.2")
    dlg.close()
    parent.close()


def test_rtl_velvet_combobox_symmetric_edit_field_and_network_pill():
    app = _get_qapp()
    prev_dir = app.layoutDirection()
    prev_qss = app.styleSheet()
    set_language("fa")
    try:
        app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        app.setStyleSheet(build_qss(THEMES["velvet"], "fa"))

        cb = VelvetComboBox()
        cb.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        cb.apply_palette(THEMES["velvet"])
        cb.addItem("این شبکه: TP-Link")
        cb.resize(200, 32)
        opt = QStyleOptionComboBox()
        cb.initStyleOption(opt)
        edit_rect = cb.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox,
            opt,
            QStyle.SubControl.SC_ComboBoxEditField,
            cb,
        )
        right_margin = cb.width() - (edit_rect.x() + edit_rect.width())
        assert right_margin <= 16, f"unexpected RTL dead space on right: {right_margin}px"
        assert edit_rect.width() >= 140

        pill = NetworkScopeWidget(palette=THEMES["velvet"])
        pill.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        pill.set_networks(
            [{"net_fp": "v2:tp", "label": "TP-Link", "isp": "", "iface_hint": "wlan0"}],
            "v2:tp",
            "v2:tp",
        )
        assert "TP-Link" in pill._combo.currentText()
        assert "TP-Link" in pill._combo.toolTip()
        assert pill._combo.minimumWidth() >= 136
        assert pill._combo.maximumWidth() >= 250
        # Smoke paint in RTL offscreen
        pill.resize(260, 32)
        pill.grab()
    finally:
        set_language("en")
        app.setLayoutDirection(prev_dir)
        app.setStyleSheet(prev_qss)


def test_tray_manager_update_action_and_retranslate():
    _get_qapp()
    parent = QWidget()
    clicked: list[str] = []
    tray = TrayManager(
        parent,
        QIcon(),
        on_show=lambda: clicked.append("show"),
        on_quick_find=lambda: clicked.append("quick"),
        on_disconnect=lambda: clicked.append("disc"),
        on_exit=lambda: clicked.append("exit"),
        on_update=lambda: clicked.append("update"),
    )
    assert tray._act_update.isVisible() is False
    tray.set_update_state("v2.0.3", ready=False)
    assert tray._act_update.isVisible() is True
    assert "v2.0.3" in tray._act_update.text()

    set_language("fa")
    try:
        tray.set_update_state("v2.0.3", ready=True)
        tray.retranslate()
        assert "v2.0.3" in tray._act_update.text()
        tray._on_message_clicked()
        assert clicked == ["update"]
        tray.set_update_state(None)
        assert tray._act_update.isVisible() is False
    finally:
        set_language("en")
        tray.stop()
        parent.close()
