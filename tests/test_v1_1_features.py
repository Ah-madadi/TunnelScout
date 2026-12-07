"""Tests for TunnelScout v1.1: db extraction, failure reasons, Smart Probe, Best per country, Support report."""
import json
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
    assert isinstance(off, tuple) and off[1] > 0

    with open(log, "a", encoding="utf-8") as f:
        f.write("Handshake did not complete\n")
    chunk = diag.read_client_log_since(off, str(log))
    assert "Handshake did not complete" in chunk
    assert "old line" not in chunk

    # Rotation/truncation resets offset to 0 (both legacy int offsets and stamp tuples).
    log.write_text("fresh line after rotate\n", encoding="utf-8")
    assert "fresh line" in diag.read_client_log_since(off[1] + 500, str(log))
    actual_size = log.stat().st_size
    fake_older_same_size = (off[0] - 10_000_000, actual_size)
    assert "fresh line" in diag.read_client_log_since(fake_older_same_size, str(log))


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

def test_status_text_stays_a_clean_verdict():
    """The Status column shows the verdict only; the reason lives in the log, DB, CSV and report."""
    prev = i18n.LANG
    try:
        i18n.set_language("en")
        assert main.App.status_text({"status": "FAILURE", "reason": "handshake_blocked"}) == "Timed out"
        assert main.App.status_text({"status": "DROPPED", "reason": "network_interference"}) == "Dropped"
        assert main.App.status_text({"status": "SUCCESS", "reason": "handshake_blocked"}) == "Connected"
        assert main.App.status_text({"status": "FAILURE", "reason": ""}) == "Timed out"

        i18n.set_language("fa")
        assert main.App.status_text({"status": "DROPPED", "reason": "network_interference"}) == "افتاد"
    finally:
        i18n.set_language(prev)


def test_the_reason_still_reaches_the_log_line():
    """Removing it from the table must not remove the diagnosis from the log."""
    prev = i18n.LANG
    try:
        i18n.set_language("en")
        assert main.failure_suffix("handshake_blocked") == " — Handshake blocked"
        assert main.failure_suffix("tunnel_dropped") == " — Tunnel dropped"
        assert main.failure_suffix("") == ""
        assert main.failure_suffix("something_unknown") == "", "an untranslated key is not shown"
    finally:
        i18n.set_language(prev)


def test_the_reason_is_still_stored_in_the_database(tmp_path):
    store = _db.DatabaseManager(db_file=str(tmp_path / "s.db"), reports_dir=str(tmp_path))
    store.record_result("Castle", "Berlin", "Germany", "stealth", 443, "FAILURE", 0.0,
                        None, None, "Manual", reason="handshake_blocked")
    assert store.fetch_reasons()[("Berlin", "Castle", "Germany", "stealth", 443)] == "handshake_blocked"
    count, csv_path = store.export_to_csv("Manual")
    assert count == 1
    assert "handshake_blocked" in open(csv_path, encoding="utf-8").read()


def _drive_connect(worker_carried=True, settle=0, ping_count=3, connected=True):
    """Run one _connect_one against stubs and return (phases, logs, set_ping_calls)."""
    phases, logs, pings = [], [], []

    class FakeApp:
        def post(self, fn, *a, **kw):
            # The worker posts UI callbacks; call them so set_ping is actually observable.
            if getattr(fn, "__name__", "") in ("set_ping", "manual_connect_finished"):
                fn(*a, **kw)

        def set_ping(self, *a):
            pings.append(a)

        def manual_connect_finished(self, *a, **kw):
            pass

    worker = main.WindscribeWorker(app_instance=None)
    worker.app = FakeApp()
    worker.phase = lambda idx, state, secs=None: phases.append((idx, state))
    worker.log = lambda msg, tag="INFO": logs.append((msg, tag))
    worker.ensure_disconnected = lambda: True
    worker.run_cli = lambda *a, **k: (0, "Disconnected")
    worker.wait_for_connection = lambda *a, **k: (connected, 1.5)
    worker.tunnel_carries_traffic = lambda *a, **k: (
        worker_carried,
        {"avg": 151.0, "min": 120.0, "max": 200.0, "loss": 0.0} if worker_carried else None,
        None if worker_carried else "the connection dropped during the ping")

    r = {"city": "Berlin", "node": "Castle", "country": "Germany", "proto": "stealth", "port": 443}
    worker._connect_one(r, 5, settle=settle, ping_count=ping_count)
    return phases, logs, pings


def test_single_connect_runs_the_four_phases_in_the_same_order_as_a_batch():
    W = main.WindscribeWorker
    phases, logs, pings = _drive_connect(settle=0)

    order = [p for p in phases]
    assert order == [
        (W.DISCONNECT, "active"), (W.DISCONNECT, "done"),
        (W.CONNECT, "active"), (W.CONNECT, "done"),
        (W.SETTLE, "skip"),
        (W.PING, "active"), (W.PING, "done"),
    ], f"phase order must mirror _run, got {order}"

    assert len(pings) == 1, f"set_ping must be posted exactly once, got {len(pings)}"
    assert any(m.startswith("Ping avg") and tag == "INFO" for m, tag in logs)
    assert any("Connected to" in m for m, tag in logs)


def test_single_connect_waits_when_a_settle_is_configured():
    W = main.WindscribeWorker
    phases, _logs, _pings = _drive_connect(settle=3)
    settle_phases = [s for i, s in phases if i == W.SETTLE]
    assert settle_phases == ["active", "done"], f"settle must run, got {settle_phases}"
    assert (W.SETTLE, "done") in phases


def test_a_dropped_single_connect_fails_the_ping_pill_not_the_connect_pill():
    W = main.WindscribeWorker
    phases, logs, _pings = _drive_connect(worker_carried=False)
    assert (W.CONNECT, "done") in phases, "the handshake did succeed; Connect must show that"
    assert (W.PING, "fail") in phases
    assert (W.CONNECT, "fail") not in phases, "Ping already carries the failure; Connect is not re-failed"
    assert any("carries no traffic" in m for m, tag in logs)


def test_a_failed_single_connect_fails_the_connect_pill_and_skips_ping():
    W = main.WindscribeWorker
    phases, logs, pings = _drive_connect(connected=False)
    assert (W.CONNECT, "fail") in phases
    assert (W.PING, "active") not in phases, "no tunnel means nothing to ping"
    assert pings == []
    assert any("Could not connect" in m for m, tag in logs)


def test_connect_to_passes_settle_and_ping_count_through():
    worker = main.WindscribeWorker(app_instance=None)
    captured = {}

    def fake_thread(target=None, args=(), daemon=None, **kw):
        captured["args"] = args
        return type("T", (), {"start": lambda self: None})()

    real = main.threading.Thread
    main.threading.Thread = fake_thread
    try:
        assert worker.connect_to({"city": "C", "node": "n", "country": "X",
                                  "proto": "ikev2", "port": 500}, 10, "1.1.1.1", 4, 7) is True
    finally:
        main.threading.Thread = real
    assert captured["args"] == ({"city": "C", "node": "n", "country": "X",
                                 "proto": "ikev2", "port": 500}, 10, "1.1.1.1", 4, 7)


def test_connect_to_keeps_its_old_two_and_three_arg_calls_working():
    worker = main.WindscribeWorker(app_instance=None)

    class T:
        def __init__(self, *a, **k):
            pass

        def start(self):
            pass

    real = main.threading.Thread
    main.threading.Thread = T
    try:
        assert worker.connect_to({"city": "C", "node": "n", "country": "X",
                                  "proto": "ikev2", "port": 500}, 10) is True
    finally:
        main.threading.Thread = real
    worker.running = False
    main.threading.Thread = T
    try:
        assert worker.connect_to({"city": "C", "node": "n", "country": "X",
                                  "proto": "ikev2", "port": 500}, 10, "9.9.9.9") is True
    finally:
        main.threading.Thread = real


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
        _end_quick_find = main.App._end_quick_find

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

        def refresh_locations_quietly(self):
            pass            # a bare App has no background refresh; the real one is tested separately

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


def test_pick_probe_locations_prefers_free_and_diverse_countries():
    locs = [
        {"city": "Tirana", "location": "Besa", "country": "Albania", "is_free": False},
        {"city": "Montreal", "location": "Expo 67", "country": "Canada", "is_free": True},
        {"city": "Toronto", "location": "Comfort Zone", "country": "Canada", "is_free": True},
        {"city": "Frankfurt", "location": "Castle", "country": "Germany", "is_free": True},
    ]
    picks = diag.pick_probe_locations([], locs, max_candidates=3)
    assert len(picks) == 3
    assert all(p.get("is_free") for p in picks)
    assert picks[0]["country"] != picks[1]["country"]
    assert picks[0]["city"] != "Tirana"

    # Paid-only scope still works if no free servers exist inside it.
    paid_only = [{"city": "Tirana", "location": "Besa", "country": "Albania", "is_free": False}]
    assert [p["city"] for p in diag.pick_probe_locations(paid_only, locs)] == ["Tirana"]


def test_rank_best_routes_prefers_lower_loss_over_raw_ping():
    results = [
        {"city": "FastLossy", "country": "DE", "status": "SUCCESS", "ping": 60, "loss": 50, "duration": 2},
        {"city": "CleanSlow", "country": "NL", "status": "SUCCESS", "ping": 120, "loss": 0, "duration": 4},
        {"city": "CleanFast", "country": "CH", "status": "SUCCESS", "ping": 95, "loss": 0, "duration": 3},
    ]
    ranked = diag.rank_best_routes(results, per_country=False)
    assert [r["city"] for r in ranked] == ["CleanFast", "CleanSlow", "FastLossy"]


def test_classify_failure_reads_bottom_up_and_unescapes_json():
    snippet = (
        '{"message": "openvpn: AUTH_FAILED\\n"}\n'
        '{"message": "wireguard: Handshake did not complete\\n"}\n'
    )
    assert diag.classify_failure(snippet, "FAILURE") == "handshake_blocked"


def _line(mod, msg):
    return json.dumps({"tm": "2026-12-02 19:38:53.370", "lvl": "info", "mod": mod, "msg": msg})


def test_wsnet_background_timeouts_are_not_a_route_verdict():
    # Real Windscribe chatter: the client's own API/DNS layer times out with no route under test.
    # Before the module filter, 15 of 22 windows of a real log with no test in them got a reason.
    noise = "\n".join([
        _line("wsnet", "API request Session failed with error = cares: Timeout while contacting DNS servers"),
        _line("wsnet", "Connection timed out after 5000 milliseconds\\n"),
        _line("wsnet", "Tunnel test +13018 ms probe ipv6: failed: cares: Timeout while contacting DNS servers"),
        _line("basic", "Servers locations changed"),
    ])
    assert diag.classify_failure(noise, "FAILURE") == ""
    assert diag.classify_failure(noise, "") == ""


def test_real_tunnel_failures_are_classified():
    assert diag.classify_failure(_line("openvpn", ">LOG:1,N,Connection reset, restarting [-1]"), "FAILURE") \
        == "tunnel_reset"
    assert diag.classify_failure(
        _line("openvpn", ">LOG:1,N,TLS Error: unknown opcode received from [AF_INET]1.2.3.4:443 op=29"),
        "FAILURE") == "handshake_blocked"
    assert diag.classify_failure(_line("wstunnel", "wstunnel process error: exit code 3"), "FAILURE") \
        == "engine_error"


def test_a_tunnel_error_beats_the_dropped_fallback():
    # DROPPED with a concrete tunnel error in the log must report the error, not the generic drop.
    log = _line("wireguard", "Connection reset, restarting")
    assert diag.classify_failure(log, "DROPPED") == "tunnel_reset"


def test_dropped_without_a_specific_signal_gets_its_own_reason():
    assert diag.classify_failure("", "DROPPED") == "tunnel_dropped"
    assert diag.classify_failure(_line("wsnet", "Connection timed out after 5000 milliseconds"), "DROPPED") \
        == "tunnel_dropped"
    assert set(i18n.STRINGS["reason_tunnel_dropped"]) == {"en", "fa", "ru"}


def test_new_reason_keys_are_translated_in_all_three_languages():
    for key in ("reason_tunnel_reset", "reason_tunnel_dropped", "probe_stopped"):
        assert set(i18n.STRINGS[key]) == {"en", "fa", "ru"}, key
        assert all(i18n.STRINGS[key].values()), key


# --- ranking: health tiers ----------------------------------------------------------------------

def _row(city, ping, loss, duration=1.0):
    return {"city": city, "country": "X", "status": "SUCCESS", "ping": ping,
            "loss": loss, "duration": duration}


def test_a_fast_clean_route_beats_a_slow_clean_one():
    ranked = diag.rank_best_routes([_row("Slow", 300, 0), _row("Fast", 40, 0)])
    assert [r["city"] for r in ranked] == ["Fast", "Slow"]


def test_ten_percent_loss_at_10ms_beats_five_percent_at_1000ms():
    # Sorting on loss alone ranked the 1000 ms route first; ten ms per percent fixes that.
    ranked = diag.rank_best_routes([_row("SlowClean", 1000, 5), _row("FastLossy", 10, 10)])
    assert [r["city"] for r in ranked] == ["FastLossy", "SlowClean"]


def test_a_route_that_barely_carries_traffic_never_tops_the_list():
    ranked = diag.rank_best_routes([_row("Falling", 80, 75), _row("Steady", 90, 0)])
    assert [r["city"] for r in ranked] == ["Steady", "Falling"]


def test_ranking_survives_a_missing_loss_reading():
    ranked = diag.rank_best_routes([_row("NoLoss", 50, None), _row("HasLoss", 60, 0)])
    assert [r["city"] for r in ranked] == ["NoLoss", "HasLoss"]


def test_per_country_keeps_the_best_of_each():
    rows = [_row("A1", 40, 0), _row("A2", 90, 0), _row("B1", 200, 0)]
    rows[0]["country"] = "A"
    rows[1]["country"] = "A"
    rows[2]["country"] = "B"
    ranked = diag.rank_best_routes(rows, per_country=True)
    assert [r["city"] for r in ranked] == ["A1", "B1"]


# --- preserve_protos: one bad server must not veto a single-port protocol -----------------------

def test_preserve_protos_keeps_single_port_protocols_enabled_but_demoted():
    priority = ["wireguard", "ikev2", "wstunnel", "stealth"]
    all_protos = {"wireguard": [443, 53], "ikev2": [500], "wstunnel": [443], "stealth": [443, 8443]}
    # Only wireguard won: ikev2 and wstunnel never got a fair test on this one server.
    narrowed = diag.narrow_plan_from_probe([("wireguard", 443)], priority, all_protos,
                                           preserve_protos={"ikev2", "wstunnel"})
    new_order, enabled_protos, enabled_ports = narrowed
    assert enabled_protos["ikev2"] is True, "a single-port protocol must not be switched off"
    assert enabled_protos["wstunnel"] is True
    assert enabled_ports["ikev2"] == {500: True}
    assert enabled_ports["wstunnel"] == {443: True}
    assert new_order[0] == "wireguard", "the winner still leads"
    assert new_order.index("ikev2") < new_order.index("stealth"), "preserved beats untested-dead"


def test_without_preserve_protos_the_old_behaviour_is_unchanged():
    priority = ["wireguard", "ikev2"]
    all_protos = {"wireguard": [443], "ikev2": [500]}
    _o, enabled, _p = diag.narrow_plan_from_probe([("wireguard", 443)], priority, all_protos)
    assert enabled["ikev2"] is False


def test_preserve_protos_still_returns_none_when_nothing_won_and_nothing_is_preserved():
    assert diag.narrow_plan_from_probe([], ["wireguard"], {"wireguard": [443]}) is None


def test_preserve_protos_alone_still_produces_a_plan():
    # Every combo failed, but ikev2 is protected: the plan must not be None, or the caller loses them.
    narrowed = diag.narrow_plan_from_probe([], ["ikev2", "wireguard"],
                                           {"ikev2": [500], "wireguard": [443]},
                                           preserve_protos={"ikev2"})
    assert narrowed is not None
    order, enabled, ports = narrowed
    assert enabled["ikev2"] is True and enabled["wireguard"] is False


# --- locations.json mirrors ---------------------------------------------------------------------

def _payload(servers=200):
    pops = [{"status": 1, "name": f"Pop {i}", "is_premium": 0} for i in range(servers)]
    return json.dumps({"data": {"locations": {"1": {"name": "Country", "pops": pops}}}}).encode()


def test_download_falls_back_to_the_second_mirror(tmp_path, monkeypatch):
    import datetime as dt

    target = tmp_path / "locations.json"
    target.write_text('{"old": true}', encoding="utf-8")
    monkeypatch.setattr(main, "LOCATIONS_FILE", str(target))
    # The mirror must look newer than the local file, or the timestamp guard (correctly) refuses it.
    monkeypatch.setattr(main.LocationManager, "_local_stamp",
                        staticmethod(lambda: dt.datetime(2026, 12, 1, 0, 0, 0)))
    monkeypatch.setattr(main.LocationManager, "_mirror_source_time",
                        staticmethod(lambda: dt.datetime(2026, 12, 2, 0, 0, 0)))
    good = _payload()

    def fake(url):
        if "api.windscribe.com" in url:
            raise OSError("blocked on this network")
        return good

    monkeypatch.setattr(main.LocationManager, "_fetch_locations", staticmethod(fake))
    main.LocationManager.download()
    assert json.loads(target.read_text(encoding="utf-8"))["data"]["locations"]


def test_download_leaves_the_old_file_when_every_mirror_fails(tmp_path, monkeypatch):
    import datetime as dt

    target = tmp_path / "locations.json"
    target.write_text('{"old": true}', encoding="utf-8")
    monkeypatch.setattr(main, "LOCATIONS_FILE", str(target))
    monkeypatch.setattr(main.LocationManager, "_local_stamp",
                        staticmethod(lambda: dt.datetime(2026, 12, 1, 0, 0, 0)))
    monkeypatch.setattr(main.LocationManager, "_mirror_source_time",
                        staticmethod(lambda: dt.datetime(2026, 12, 2, 0, 0, 0)))

    def fake(url):
        raise OSError("blocked")

    monkeypatch.setattr(main.LocationManager, "_fetch_locations", staticmethod(fake))
    with pytest.raises(OSError):
        main.LocationManager.download()
    assert target.read_text(encoding="utf-8") == '{"old": true}'


def test_download_refuses_to_downgrade_a_newer_local_list(tmp_path, monkeypatch):
    """API blocked, local file newer than the mirror: keep the local file and say why."""
    import datetime as dt

    target = tmp_path / "locations.json"
    target.write_text('{"local": "newer"}', encoding="utf-8")
    monkeypatch.setattr(main, "LOCATIONS_FILE", str(target))
    monkeypatch.setattr(main.LocationManager, "_local_stamp",
                        staticmethod(lambda: dt.datetime(2026, 12, 2, 21, 0, 0)))
    monkeypatch.setattr(main.LocationManager, "_mirror_source_time",
                        staticmethod(lambda: dt.datetime(2026, 12, 1, 3, 0, 0)))

    def api_blocked(url):
        raise OSError("api.windscribe.com is blocked")

    monkeypatch.setattr(main.LocationManager, "_fetch_locations", staticmethod(api_blocked))

    with pytest.raises(RuntimeError) as err:
        main.LocationManager.download()

    assert "not newer" in str(err.value)
    assert target.read_text(encoding="utf-8") == '{"local": "newer"}', "the local file must survive"


def test_download_installs_a_strictly_newer_mirror(tmp_path, monkeypatch):
    import datetime as dt

    target = tmp_path / "locations.json"
    target.write_text('{"local": "older"}', encoding="utf-8")
    monkeypatch.setattr(main, "LOCATIONS_FILE", str(target))
    monkeypatch.setattr(main.LocationManager, "_local_stamp",
                        staticmethod(lambda: dt.datetime(2026, 12, 1, 3, 0, 0)))
    monkeypatch.setattr(main.LocationManager, "_mirror_source_time",
                        staticmethod(lambda: dt.datetime(2026, 12, 2, 3, 0, 0)))
    good = _payload()

    def fake(url):
        if "api.windscribe.com" in url:
            raise OSError("api.windscribe.com is blocked")
        return good

    monkeypatch.setattr(main.LocationManager, "_fetch_locations", staticmethod(fake))
    main.LocationManager.download()
    assert json.loads(target.read_text(encoding="utf-8"))["data"]["locations"]


def test_download_installs_when_there_is_no_local_file(tmp_path, monkeypatch):
    import datetime as dt

    target = tmp_path / "locations.json"
    monkeypatch.setattr(main, "LOCATIONS_FILE", str(target))
    monkeypatch.setattr(main.LocationManager, "_local_stamp", staticmethod(lambda: None))
    monkeypatch.setattr(main.LocationManager, "_mirror_source_time",
                        staticmethod(lambda: dt.datetime(2026, 12, 2, 3, 0, 0)))
    good = _payload()

    monkeypatch.setattr(main.LocationManager, "_fetch_locations",
                        staticmethod(lambda url: good if "windscribe.com" not in url
                                     else (_ for _ in ()).throw(OSError("blocked"))))
    main.LocationManager.download()
    assert target.exists()


def test_a_successful_api_fetch_does_not_consult_the_mirror(tmp_path, monkeypatch):
    target = tmp_path / "locations.json"
    monkeypatch.setattr(main, "LOCATIONS_FILE", str(target))
    called = {"mirror": False}

    def fake(url):
        if "windscribe.com" in url:
            return _payload()
        called["mirror"] = True
        return _payload()

    monkeypatch.setattr(main.LocationManager, "_fetch_locations", staticmethod(fake))
    main.LocationManager.download()
    assert called["mirror"] is False, "a working API must not fall through to the mirror"


def test_fetch_locations_rejects_a_captive_portal_page():
    # The guard has to live in the validator, not in download(): a hotel wifi page is exactly what a
    # filtered network returns, and it must never be written over a good server list.
    import io

    class FakeResponse(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch_target = main.urllib.request
    real = monkeypatch_target.urlopen
    try:
        monkeypatch_target.urlopen = lambda req, timeout=0: FakeResponse(b"<html>login to wifi</html>")
        with pytest.raises(Exception):
            main.LocationManager._fetch_locations("https://example.invalid/locations.json")
    finally:
        monkeypatch_target.urlopen = real


# --- Smart Probe must not spend the user's full ping budget -------------------------------------

def test_smart_probe_caps_timeout_pings_and_settle():
    captured = {}

    class FakeApp:
        def start_smart_probe(self):
            pass

    app = _ProbeApp()
    app.worker = type("W", (), {"running": False})()
    app.refresh_cli_status = lambda: "windscribe-cli"
    app.scope_locations = lambda: [{"city": "A", "location": "a", "country": "X", "is_free": True}]
    app.locations = app.scope_locations()
    app._probing_routes = None
    app.start_smart_probe = main.App.start_smart_probe.__get__(app)

    def fake_start_job(**kw):
        captured.update(kw)

    app.start_job = fake_start_job
    app.start_smart_probe()

    assert captured["timeout_override"] == 12
    assert captured["ping_count_override"] == 4
    assert captured["settle_override"] == 0


# --- Smart Probe: Stop must not rewrite the user's settings ---------------------------------------

class _ProbeApp:
    """A bare App stand-in: only the attributes apply_probe_results touches."""

    def __init__(self):
        self.priority_order = ["wireguard", "stealth", "ikev2"]
        self.protocol_vars = {p: _Var(True) for p in main.DEFAULT_PROTOCOLS}
        self.port_vars = {p: {port: _Var(True) for port in ports}
                          for p, ports in main.DEFAULT_PROTOCOLS.items()}
        self.results = []
        self.toasts = []
        self.saved = 0

    def toast(self, *a, **kw):
        self.toasts.append((a, kw))

    def refresh_protocol_list(self):
        pass

    def save_all_config(self):
        self.saved += 1

    apply_probe_results = main.App.apply_probe_results
    _end_quick_find = main.App._end_quick_find


class _Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


def _probe_row(city, proto, port, status="SUCCESS"):
    return {"city": city, "node": "", "country": "X", "proto": proto, "port": port, "status": status}


def test_stopping_smart_probe_leaves_protocols_untouched():
    app = _ProbeApp()
    before_order = list(app.priority_order)
    before_protos = {p: v.get() for p, v in app.protocol_vars.items()}
    before_ports = {p: {port: v.get() for port, v in ports.items()}
                    for p, ports in app.port_vars.items()}

    # Some routes succeeded before the user hit Stop: a partial result, not a verdict.
    probe_routes = [_probe_row("A", "wireguard", 443), _probe_row("A", "stealth", 443)]
    app.results = [_probe_row("A", "wireguard", 443)]
    app.apply_probe_results(probe_routes, stopped=True)

    assert app.priority_order == before_order, "Stop must not reorder protocols"
    assert {p: v.get() for p, v in app.protocol_vars.items()} == before_protos
    assert {p: {port: v.get() for port, v in ports.items()}
            for p, ports in app.port_vars.items()} == before_ports
    assert app.saved == 0, "a cancelled probe must not persist anything"
    assert app.toasts and app.toasts[0][0][0] == main.t("probe_stopped")


def test_export_columns_includes_reason():
    assert "reason" in _db.DatabaseManager.EXPORT_COLUMNS


def test_smart_probe_fallback_on_invalid_loc_and_zero_winners(tmp_path):
    class FakeDB:
        def __init__(self):
            self.rows = []

        def is_tested(self, *a):
            return False

        def record_result(self, node, city, country, proto, port, status, dur, ping, loss, prof, reason=""):
            self.rows.append((city, proto, port, status))

    class FakeApp:
        def __init__(self):
            self.posted = []

        def post(self, fn, *a, **k):
            self.posted.append((getattr(fn, "__name__", str(fn)), a))

        def begin_test(self, *a):
            pass

        def add_result_row(self, *a):
            pass

        def set_ping(self, *a):
            pass

        def set_result_reason(self, *a):
            pass

        def set_phase(self, *a):
            pass

        def log_message(self, *a):
            pass

        def job_finished(self, *a):
            pass

    def make_worker(script_fn):
        w = main.WindscribeWorker(FakeApp(), "windscribe-cli")
        w.db = FakeDB()
        w.ensure_disconnected = lambda: True
        w.run_cli = script_fn
        w.stop_event.wait = lambda _s=0: False
        return w

    candidates = [
        {"city": "Tirana", "location": "Besa", "country": "Albania"},
        {"city": "Montreal", "location": "Expo 67", "country": "Canada"},
        {"city": "Frankfurt", "location": "Castle", "country": "Germany"},
    ]
    opts_base = {
        "routes": [
            {"city": "Tirana", "node": "Besa", "country": "Albania", "proto": "wireguard", "port": 443},
            {"city": "Tirana", "node": "Besa", "country": "Albania", "proto": "stealth", "port": 443},
        ],
        "keys": set(),
        "scoped": True,
        "resume": False,
        "timeout": 5,
        "settle": 0,
        "ping_count": 1,
        "ping_host": "1.1.1.1",
        "random_cities": False,
        "chaos_mode": False,
        "stop_on_success": False,
        "probe_candidates": candidates,
        "profile_name": "Manual",
    }

    # Case 1: Candidate 1 returns Location does not exist -> switches immediately without trying stealth,
    # succeeds on Candidate 2, and never touches Candidate 3.
    seen_targets = []

    def run_cli_invalid(args, timeout=None):
        if args[0] == "connect":
            seen_targets.append((args[2], args[3]))
        if args[0] == "status":
            if seen_targets and seen_targets[-1][0] == "Besa":
                return 0, "Location does not exist"
            return 0, "Connected: Montreal Expo 67"
        return 0, ""

    w1 = make_worker(run_cli_invalid)
    w1.wait_for_connection = lambda _ts, _t: (seen_targets[-1][1] == "stealth:443", 2.0)
    w1.tunnel_carries_traffic = lambda _h, _c, expected="": (
        True, {"avg": 85.0, "min": 80.0, "max": 90.0, "loss": 0.0}, "")
    w1._run({"wireguard": [443], "stealth": [443]}, dict(opts_base))
    assert seen_targets == [
        ("Besa", "wireguard:443"),
        ("Expo 67", "wireguard:443"),
        ("Expo 67", "stealth:443"),
    ]
    assert ("Montreal", "stealth", 443, "SUCCESS") in w1.db.rows

    # Case 2: Candidate 1 yields 0 successes -> falls back to Candidate 2.
    seen2 = []

    def run_cli_dead(args, timeout=None):
        if args[0] == "connect":
            seen2.append((args[2], args[3]))
        if args[0] == "status":
            return 0, "Disconnected"
        return 0, ""

    w2 = make_worker(run_cli_dead)
    w2.wait_for_connection = lambda _ts, _t: (seen2[-1][0] == "Expo 67", 1.5)
    w2.tunnel_carries_traffic = lambda _h, _c, expected="": (
        True, {"avg": 92.0, "min": 90.0, "max": 95.0, "loss": 0.0}, "")
    w2._run({"wireguard": [443], "stealth": [443]}, dict(opts_base))
    assert any(city == "Montreal" and st == "SUCCESS" for city, _, _, st in w2.db.rows)
    assert not any(city == "Frankfurt" for city, _, _, _ in w2.db.rows)


def test_manual_connect_and_sweep_update_and_persist_starred():
    class StubApp:
        add_result_row = main.App.add_result_row
        apply_live_starred = main.App.apply_live_starred
        sync_starred_pings = main.App.sync_starred_pings
        manual_connect_finished = main.App.manual_connect_finished
        update_scope_preview = main.App.update_scope_preview
        on_tunnel_connected = main.App.on_tunnel_connected
        _refresh_view = main.App._refresh_view

        def __init__(self):
            self.results = []
            self.starred = [{
                "city": "Frankfurt", "node": "Castle", "country": "Germany",
                "proto": "stealth", "port": 443, "status": None, "ping": None, "tested_at": None,
            }]
            self.view = "Results"
            self.current_profile_name = "Manual"
            self.worker = None
            self.saved = 0
            self.rendered_starred = 0
            self.toasts = []
            self.connected = None

        def set_running_ui(self, *_a):
            pass

        def refresh_locations_quietly(self):
            pass

        def render_data(self):
            pass

        def render_starred(self):
            self.rendered_starred += 1

        def render_hero(self):
            pass

        def set_connected(self, val):
            self.connected = val

        def toast(self, msg, kind="info", ms=0):
            self.toasts.append((msg, kind))

        def save_all_config(self):
            self.saved += 1

    app = StubApp()
    route = {"city": "Frankfurt", "node": "Castle", "country": "Germany", "proto": "stealth", "port": 443}
    app.manual_connect_finished(
        route, True,
        ping_res={"avg": 88.6, "loss": 0.0}, duration=3.4, status_str="SUCCESS", attempted=True,
    )
    assert app.starred[0]["status"] == "SUCCESS"
    assert app.starred[0]["ping"] == 89
    assert app.starred[0]["tested_at"] is not None
    assert app.saved == 1
    # This stub is on the Results tab, so the Starred table is marked dirty instead of rebuilt;
    # set_view draws it when the user switches over. set_view itself needs real widgets, so the
    # mark is what this test can check - tests/test_v1_6_views.py covers the switch.
    assert app.rendered_starred == 0
    assert "Starred" in app._dirty_views

    # Normal sweep updating a starred route also persists when sync_starred_pings runs.
    app.add_result_row("Frankfurt", "Castle", "Germany", "stealth", 443, "DROPPED", 4.0, None, None)
    assert app.starred[0]["status"] == "DROPPED"
    assert app.starred[0]["ping"] is None
    app.sync_starred_pings()
    assert app.saved == 2

