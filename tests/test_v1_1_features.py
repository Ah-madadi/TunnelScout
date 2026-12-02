"""Tests for TunnelScout v1.1: db extraction, failure reasons, Smart Probe, Best per country, Support report."""
import os
import sqlite3
import sys

import pytest

import db as _db
import diagnostics as diag
import i18n
import main


def _no_real_window():
    ctk = sys.modules.get("customtkinter")
    if ctk is None or getattr(ctk, "__file__", None) is None:
        return True
    return sys.platform.startswith("linux") and not os.environ.get("DISPLAY")


needs_display = pytest.mark.skipif(_no_real_window(),
                                   reason="building a real Tk window needs a GUI toolkit and a display")


# --- db.py --------------------------------------------------------------------------------------

def test_db_records_and_migrates_reason_column(tmp_path):
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE tests (id INTEGER PRIMARY KEY AUTOINCREMENT, location TEXT, city TEXT, "
        "country TEXT, protocol TEXT, port INTEGER, status TEXT, duration REAL, ping REAL, "
        "packet_loss REAL, profile_name TEXT, timestamp TEXT, "
        "UNIQUE(location, city, country, protocol, port))"
    )
    conn.execute(
        "INSERT INTO tests (location, city, country, protocol, port, status, duration, ping, "
        "packet_loss, profile_name, timestamp) VALUES "
        "('Oval', 'Adelaide', 'Australia', 'ikev2', 500, 'SUCCESS', 5.0, 120.0, 0.0, 'p', 't')"
    )
    conn.commit()
    conn.close()

    store = _db.DatabaseManager(db_file=str(db_path), reports_dir=str(tmp_path / "reports"))
    try:
        cols = {r[1] for r in store.cursor.execute("PRAGMA table_info(tests)").fetchall()}
        assert "reason" in cols
        store.record_result("King James", "Cleveland", "US East", "stealth", 443, "FAILURE",
                            25.0, None, None, "Manual", reason="handshake_blocked")
        reasons = store.fetch_reasons()
        assert reasons[("Cleveland", "King James", "US East", "stealth", 443)] == "handshake_blocked"
        assert len(store.fetch_results()) == 2
    finally:
        store.conn.close()


# --- diagnostics.py -----------------------------------------------------------------------------

def test_order_protocol_combos_puts_high_yield_tls_ahead_of_exotic_tcp():
    ordered = diag.order_protocol_combos([("tcp", 21), ("wireguard", 443), ("wstunnel", 443), ("stealth", 443)])
    assert ordered[0] == ("wstunnel", 443)
    assert ordered[1] == ("stealth", 443)
    assert ordered[-1] == ("tcp", 21)


def test_discover_client_combos_queries_ports_and_falls_back():
    calls = []

    def fake_run(args):
        calls.append(tuple(args))
        if args[1] == "wireguard":
            return 0, "Available ports: 443, 53"
        return 1, ""

    combos = diag.discover_client_combos("cli", {"wireguard": [443, 80, 53], "ikev2": [500]}, run_fn=fake_run)
    assert ("wireguard", 443) in combos
    assert ("wireguard", 53) in combos
    assert ("wireguard", 80) not in combos   # CLI reported only 443 and 53
    assert ("ikev2", 500) in combos          # fallback used when CLI errored


def test_narrow_plan_from_probe_orders_working_first_and_disables_dead():
    all_protos = {"wireguard": [443, 80, 53], "stealth": [443, 8443], "tcp": [443, 21]}
    priority = ["wireguard", "tcp", "stealth"]
    narrowed = diag.narrow_plan_from_probe([("stealth", 443), ("wireguard", 53)], priority, all_protos)
    assert narrowed is not None
    order, enabled_protos, enabled_ports = narrowed
    assert order == ["stealth", "wireguard", "tcp"]
    assert enabled_protos == {"wireguard": True, "stealth": True, "tcp": False}
    assert enabled_ports["wireguard"] == {443: False, 80: False, 53: True}
    assert enabled_ports["stealth"] == {443: True, 8443: False}
    assert enabled_ports["tcp"] == {443: False, 21: False}
    assert diag.narrow_plan_from_probe([], priority, all_protos) is None


def test_read_client_log_since_tracks_offsets_and_truncation(tmp_path):
    log = tmp_path / "client.log"
    log.write_text("old line\n", encoding="utf-8")
    off = diag.client_log_offset(str(log))
    assert off > 0

    with open(log, "a", encoding="utf-8") as f:
        f.write("Handshake did not complete\n")
    chunk = diag.read_client_log_since(off, str(log))
    assert "Handshake did not complete" in chunk
    assert "old line" not in chunk

    # Rotation/truncation resets offset to 0.
    log.write_text("fresh line after rotate\n", encoding="utf-8")
    assert "fresh line" in diag.read_client_log_since(off + 500, str(log))


def test_classify_failure_signals():
    assert diag.classify_failure("error: Handshake did not complete", "FAILURE") == "handshake_blocked"
    assert diag.classify_failure("Timeout while contacting DNS servers", "DROPPED") == "dns_timeout"
    assert diag.classify_failure("network interference detected", "DROPPED") == "network_interference"
    assert diag.classify_failure("openvpn: AUTH_FAILED", "FAILURE") == "auth_failed"
    assert diag.classify_failure("", "FAILURE", "connected to Oslo instead of Rome") == "wrong_server"
    assert diag.classify_failure("", "CLI_STUCK") == "engine_error"


def test_rank_best_routes_per_country():
    results = [
        {"city": "Frankfurt", "country": "Germany", "status": "SUCCESS", "ping": 95, "loss": 0, "duration": 4},
        {"city": "Berlin", "country": "Germany", "status": "SUCCESS", "ping": 70, "loss": 0, "duration": 5},
        {"city": "Zurich", "country": "Switzerland", "status": "SUCCESS", "ping": 85, "loss": 0, "duration": 3},
        {"city": "London", "country": "UK", "status": "FAILURE", "ping": None, "loss": None, "duration": 0},
    ]
    all_best = diag.rank_best_routes(results, per_country=False)
    assert [r["city"] for r in all_best] == ["Berlin", "Zurich", "Frankfurt"]

    one_each = diag.rank_best_routes(results, per_country=True)
    assert [r["city"] for r in one_each] == ["Berlin", "Zurich"]


def test_build_support_report_summarises_log(tmp_path):
    log = tmp_path / "tunnelscout.log"
    log.write_text(
        "2026-12-02 10:00:00  [HEADER] [1/2] Berlin (Germany) via stealth:443\n"
        "2026-12-02 10:00:08  [SUCCESS] Connected to Berlin via stealth:443 in 8.0s\n"
        "2026-12-02 10:00:12  [INFO] Ping avg 90 ms (min 80 / max 100), loss 0%\n",
        encoding="utf-8",
    )
    report = diag.build_support_report("TunnelScout", "1.1.0", str(log))
    assert "TunnelScout 1.1.0 Support Report" in report
    assert "stealth:443" in report
    assert "100.0%" in report


# --- App integration ----------------------------------------------------------------------------

def test_status_text_includes_translated_reason():
    prev = i18n.LANG
    try:
        i18n.set_language("en")
        txt = main.App.status_text({"status": "FAILURE", "reason": "handshake_blocked"})
        assert txt == "Timed out · Handshake blocked"
        assert main.App.status_text({"status": "SUCCESS", "reason": "handshake_blocked"}) == "Connected"

        i18n.set_language("fa")
        fa_txt = main.App.status_text({"status": "DROPPED", "reason": "network_interference"})
        assert "افتاد" in fa_txt and "اختلال DPI" in fa_txt
    finally:
        i18n.set_language(prev)


def test_apply_probe_results_updates_protocol_vars_and_leaves_untouched_on_empty():
    class FakeVar:
        def __init__(self, val=True):
            self.val = val

        def get(self):
            return self.val

        def set(self, val):
            self.val = val

    class BareApp:
        apply_probe_results = main.App.apply_probe_results

        def __init__(self):
            self.priority_order = list(main.DEFAULT_PROTOCOLS.keys())
            self.protocol_vars = {p: FakeVar(True) for p in main.DEFAULT_PROTOCOLS}
            self.port_vars = {p: {port: FakeVar(True) for port in ports}
                              for p, ports in main.DEFAULT_PROTOCOLS.items()}
            self.results = []
            self.toasts = []
            self.saved = 0
            self.refreshed = 0

        def refresh_protocol_list(self):
            self.refreshed += 1

        def save_all_config(self):
            self.saved += 1

        def toast(self, msg, kind="info", ms=0):
            self.toasts.append((msg, kind))

    app = BareApp()
    probed = [
        {"city": "Berlin", "node": "Castle", "country": "Germany", "proto": "stealth", "port": 443},
        {"city": "Berlin", "node": "Castle", "country": "Germany", "proto": "wireguard", "port": 443},
    ]
    # No winners -> untouched
    app.apply_probe_results(probed)
    assert app.saved == 0
    assert app.toasts[-1][1] == "warn"

    # One winner -> narrows to stealth:443
    app.results = [
        {"city": "Berlin", "node": "Castle", "country": "Germany", "proto": "stealth", "port": 443,
         "status": "SUCCESS", "ping": 95, "loss": 0, "duration": 6.0},
        {"city": "Berlin", "node": "Castle", "country": "Germany", "proto": "wireguard", "port": 443,
         "status": "FAILURE", "ping": None, "loss": None, "duration": 0.0},
    ]
    app.apply_probe_results(probed)
    assert app.saved == 1
    assert app.refreshed == 1
    assert app.priority_order[0] == "stealth"
    assert app.protocol_vars["stealth"].get() is True
    assert app.protocol_vars["wireguard"].get() is False
    assert app.port_vars["stealth"][443].get() is True
    assert app.port_vars["stealth"][8443].get() is False
    assert app.toasts[-1][1] == "success"


def test_export_support_report_writes_file(tmp_path, monkeypatch):
    out = tmp_path / "support.txt"
    monkeypatch.setattr(main.filedialog, "asksaveasfilename", lambda **k: str(out))
    log = tmp_path / "tunnelscout.log"
    log.write_text("2026-12-02 10:00:00  [INFO] hello\n", encoding="utf-8")
    monkeypatch.setattr(main, "LOG_FILE", str(log))

    class BareApp:
        export_support_report = main.App.export_support_report

        def __init__(self):
            self.toasts = []

        def toast(self, msg, kind="info", ms=0):
            self.toasts.append((msg, kind))

    app = BareApp()
    app.export_support_report()
    assert out.exists()
    content = out.read_text(encoding="utf-8")
    assert "TunnelScout" in content
    assert "hello" in content
    assert app.toasts[-1][1] == "success"


@needs_display
def test_best_per_country_toggle_updates_real_best_tree(real_app):
    real_app.results = [
        {"id": 0, "city": "Frankfurt", "node": "a", "country": "Germany", "proto": "ikev2",
         "port": 500, "status": "SUCCESS", "duration": 3.0, "ping": 120, "loss": 0, "reason": ""},
        {"id": 1, "city": "Berlin", "node": "b", "country": "Germany", "proto": "stealth",
         "port": 443, "status": "SUCCESS", "duration": 3.0, "ping": 80, "loss": 0, "reason": ""},
        {"id": 2, "city": "Zurich", "node": "c", "country": "Switzerland", "proto": "ikev2",
         "port": 500, "status": "SUCCESS", "duration": 3.0, "ping": 95, "loss": 0, "reason": ""},
    ]
    real_app.best_per_country = False
    real_app.render_best()
    assert len(real_app.best_tree.get_children()) == 3

    real_app.sw_best_country.select()
    real_app.toggle_best_per_country()
    assert real_app.best_per_country is True
    assert len(real_app.best_tree.get_children()) == 2
    real_app.sw_best_country.deselect()
    real_app.toggle_best_per_country()
