"""Tests for Docker worker hookup, network-aware DB ranking, and v1.9.0 TunnelWatchdog safe recovery."""

import connection_ops
import db as _db
import docker_pool
import main
import watchdog
import worker


def test_fetch_best_for_network_prioritizes_matching_fingerprint(tmp_path):
    store = _db.DatabaseManager(db_file=str(tmp_path / "r.db"), reports_dir=str(tmp_path / "rep"))
    try:
        store.record_result("Cactus", "Phoenix", "US West", "stealth", 443, "SUCCESS",
                            11.0, 180.0, 0.0, "default", net_fp="fp-home", speed_mbps=4.0)
        store.record_result("Coney Dog", "Detroit", "US East", "udp", 54783, "SUCCESS",
                            10.0, 120.0, 0.0, "default", net_fp="fp-mobile", speed_mbps=6.0)
        store.record_result("Knoll", "Dallas", "US Central", "tcp", 443, "FAILURE",
                            0.0, None, None, "default", net_fp="fp-home")

        home_best = store.fetch_best_for_network("fp-home")
        assert len(home_best) == 2
        assert home_best[0]["city"] == "Phoenix"

        mobile_best = store.fetch_best_for_network("fp-mobile")
        assert mobile_best[0]["city"] == "Detroit"
    finally:
        store.conn.close()


def test_watchdog_safe_recovery_ladder_same_route_same_server_same_country():
    """Never crosses countries by default: retry same route -> same server -> same country."""
    clock_now = [100.0]
    switched = []
    events = []

    candidates = [
        {"city": "Detroit", "node": "Coney Dog", "country": "US East", "proto": "udp", "port": 54783,
         "ping": 210, "loss": 0, "net_fp": "fp-home", "speed_mbps": 5.0},
        {"city": "Detroit", "node": "Coney Dog", "country": "US East", "proto": "stealth", "port": 443,
         "ping": 260, "loss": 0, "net_fp": "fp-home", "speed_mbps": 4.0},
        {"city": "Phoenix", "node": "Cactus", "country": "US East", "proto": "wireguard", "port": 1194,
         "ping": 240, "loss": 0, "net_fp": "fp-home", "speed_mbps": 6.0},
        {"city": "Frankfurt", "node": "Castle", "country": "Germany", "proto": "wireguard", "port": 443,
         "ping": 90, "loss": 0, "net_fp": "fp-home", "speed_mbps": 12.0},
    ]

    wd = watchdog.TunnelWatchdog(
        check_fn=lambda: False,
        candidates_fn=lambda: candidates,
        on_failover=lambda r: switched.append((r["city"], r["proto"], r["port"])),
        on_event=lambda k, p: events.append(k),
        max_failures=2,
        cooldown_sec=30.0,
        allow_country_switch=False,
        clock=lambda: clock_now[0],
    )
    wd.set_current_route(candidates[0], net_fp="fp-home")

    # Stage 1: reconnect exact same route first.
    assert wd.run_once() == "degraded"
    assert wd.run_once() == "reconnect_same"
    assert switched[-1] == ("Detroit", "udp", 54783)

    # Cooldown guards against thrashing right after reconnect.
    clock_now[0] = 105.0
    assert wd.run_once() == "degraded"
    assert wd.run_once() == "cooldown"

    # Stage 2: once cooldown expires, immediately switches protocol on the SAME server (Detroit stealth:443).
    clock_now[0] = 150.0
    assert wd.run_once() == "failover"
    assert switched[-1] == ("Detroit", "stealth", 443)

    # First failure on new route also tries Stage 1 same-route retry before moving servers.
    clock_now[0] = 200.0
    assert wd.run_once() == "degraded"
    assert wd.run_once() == "reconnect_same"

    # Stage 3: escalates to another server in the SAME country (Phoenix US East, never Frankfurt!).
    clock_now[0] = 260.0
    assert wd.run_once() == "degraded"
    assert wd.run_once() == "failover"
    assert switched[-1] == ("Phoenix", "wireguard", 1194)

    #Exhausts same-country options rather than silently jumping US -> Germany.
    clock_now[0] = 320.0
    assert wd.run_once() == "degraded"
    assert wd.run_once() == "reconnect_same"
    clock_now[0] = 380.0
    assert wd.run_once() == "degraded"
    assert wd.run_once() == "exhausted"
    assert "Germany" not in [c for c, *_ in switched]


def test_watchdog_pauses_when_base_internet_is_down_and_respects_grace():
    clock_now = [100.0]
    net_up = [False]
    status_state = ["grace"]
    switched = []
    orig = {"city": "Detroit", "node": "Coney Dog", "country": "US East", "proto": "udp", "port": 54783}

    wd = watchdog.TunnelWatchdog(
        check_fn=lambda: False,
        candidates_fn=lambda: [],
        on_failover=lambda r: switched.append(r["city"]),
        status_fn=lambda: status_state[0],
        net_check_fn=lambda: net_up[0],
        max_failures=2,
        clock=lambda: clock_now[0],
    )
    wd.set_current_route(orig)

    # While Windscribe is already handshaking, watchdog waits without counting failures.
    assert wd.run_once() == "grace"
    assert wd.run_once() == "grace"

    # Once past handshake, base ISP outage enters waiting_for_net without burning servers.
    status_state[0] = "ok"
    assert wd.run_once() == "degraded"
    assert wd.run_once() == "waiting_for_net"
    assert wd.run_once() == "waiting_for_net"
    assert switched == []

    # When base internet comes back, it reconnects to the ORIGINAL server first.
    net_up[0] = True
    assert wd.run_once() == "failover"
    assert switched == ["Detroit"]


def test_disconnect_vpn_disarms_active_watchdog():
    stopped = []

    class FakeWD:
        def stop(self):
            stopped.append(True)

    class FakeWorker:
        running = False

        def disconnect(self):
            return False

    class FakeApp:
        disconnect_vpn = main.App.disconnect_vpn
        _disarm_watchdog = main.App._disarm_watchdog
        worker = FakeWorker()

        def __init__(self):
            self._watchdog = FakeWD()

        def refresh_cli_status(self):
            return "windscribe-cli"

    app = FakeApp()
    app.disconnect_vpn()
    assert stopped == [True]
    assert app._watchdog is None


def test_worker_delegates_to_docker_pool_when_available_and_falls_back(monkeypatch):
    class FakeDB:
        def load_tested_keys(self, profile):
            return set()

    class FakeApp:
        def post(self, fn, *a):
            fn(*a)

        def job_finished(self, *a):
            pass

        def log_message(self, *a):
            pass

    locs = [
        {"city": "Detroit", "location": "Coney Dog", "country": "US East", "is_free": True},
        {"city": "Phoenix", "location": "Cactus", "country": "US West", "is_free": True},
    ]
    monkeypatch.setattr(main.LocationManager, "load_locations", staticmethod(lambda: locs))

    pool_runs = []

    class FakePool:
        def __init__(self, app, db, workers=2):
            self.workers = workers
            self.stop_event = main.threading.Event()

        def run(self, tasks, opts):
            pool_runs.append((len(tasks), self.workers))
            return {"ok": 2, "fail": 0, "ran": 2}

        def cleanup(self):
            pass

    monkeypatch.setattr(docker_pool, "docker_available", lambda: (True, "27.3.1"))
    monkeypatch.setattr(docker_pool, "ParallelDockerPool", FakePool)

    w = worker.WindscribeWorker(FakeApp(), "windscribe-cli")
    w.db = FakeDB()
    monkeypatch.setattr(w, "run_cli", lambda *a, **k: (0, ""))

    opts = {
        "routes": None, "keys": set(), "scoped": False,
        "resume": False, "timeout": 10, "settle": 0, "ping_count": 1, "ping_host": "1.1.1.1",
        "random_cities": False, "quick_find": False, "quality_check": False,
        "chaos_mode": False, "stop_on_success": False,
        "probe_candidates": None, "profile_name": "default", "parallel_workers": 3,
    }
    w._run({"udp": [54783]}, opts)
    assert pool_runs == [(2, 3)]


def test_default_settings_includes_watchdog_flag():
    assert main.ConfigManager.default_settings()["watchdog_enabled"] is False


def test_watchdog_disarms_on_manual_disconnect_without_reconnecting():
    import diagnostics as diag
    events = []
    failovers = []

    assert diag.saw_manual_disconnect('{"msg": "ConnectionManager::clickDisconnect()"}') is True
    assert diag.saw_manual_disconnect('{"msg": "tunnel timed out"}') is False

    wd = watchdog.TunnelWatchdog(
        check_fn=lambda: False,
        candidates_fn=lambda: [{"city": "A", "node": "a", "country": "X", "proto": "udp", "port": 53}],
        on_failover=failovers.append,
        on_event=lambda k, p: events.append((k, p)),
        status_fn=lambda: "manual_disconnect",
        max_failures=1,
    )
    res = wd.run_once()
    assert res == "manual_disconnect"
    assert failovers == []
    assert any(k == "manual_disconnect" for k, _ in events)


def test_arm_watchdog_returns_grace_while_worker_is_running(monkeypatch):
    import connection_ops
    import diagnostics as diag

    captured = {}

    class FakeWatchdog:
        def __init__(self, **kw):
            captured.update(kw)

        def start(self, current_route=None):
            pass

        def stop(self):
            pass

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(connection_ops._watchdog, "TunnelWatchdog", FakeWatchdog)
    monkeypatch.setattr(diag, "client_log_offset", lambda: 0)
    monkeypatch.setattr(diag, "read_client_log_since", lambda off: "clickDisconnect")
    monkeypatch.setattr(diag, "saw_manual_disconnect", lambda txt: True)

    class AppStub:
        def __init__(self):
            self.config_data = {"watchdog_enabled": True}
            self.sw_watchdog = type("SW", (), {"get": lambda _s: 1})()
            self.worker = type(
                "W", (), {"read_full_status": lambda _s, retries=0: {"connected": False, "connection": ""}}
            )()

        def worker_running(self):
            return True

        def best_routes(self):
            return []

        def _disarm_watchdog(self):
            pass

        def _handle_watchdog_event(self, k, p):
            pass

        def _on_watchdog_failover(self, route):
            pass

        def post(self, fn, *a, **k):
            pass

    app = AppStub()
    connection_ops.arm_watchdog(app, main, {"city": "A", "node": "a", "country": "X", "proto": "udp", "port": 53})
    assert captured["status_fn"]() == "grace"


def test_connect_result_disarms_watchdog_before_connecting(monkeypatch):
    import connection_ops

    calls = []

    class WorkerStub:
        running = False

        def connect_to(self, route, *a):
            calls.append(("connect_to", route["city"]))

    class AppStub:
        def __init__(self):
            self.worker = WorkerStub()
            self.entry_ping_host = type("E", (), {"get": lambda _s: "1.1.1.1"})()
            self.btn_connect = type("B", (), {"configure": lambda _s, **kw: None})()
            self.lbl_caption = type("L", (), {"configure": lambda _s, **kw: None})()

        def worker_running(self):
            return False

        def read_run_settings(self):
            return (10, 0, 2)

        def _end_quick_find(self):
            calls.append(("end_qf",))

        def _disarm_watchdog(self):
            calls.append(("disarm",))

        def refresh_cli_status(self):
            return {"ready": True, "msg": "ok"}

        def set_running_ui(self, r, stoppable=True):
            pass

        def set_connect_target(self, *a, **k):
            pass

        def post(self, fn, *a, **k):
            pass

        def manual_connect_finished(self, *a, **k):
            pass

        def toast(self, *a, **k):
            pass

    app = AppStub()
    connection_ops.connect_result(app, main, {"city": "Miami", "node": "Vice", "country": "US", "proto": "stealth", "port": 8443})
    assert calls.index(("disarm",)) < calls.index(("connect_to", "Miami"))


def test_watchdog_preserves_retried_history_across_reconnect_and_clears_on_manual_connect(monkeypatch):
    import connection_ops
    import diagnostics as diag

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(diag, "client_log_offset", lambda: 0)

    armed = []
    logs = []
    posts = []

    class AppStub:
        def __init__(self):
            self.config_data = {"watchdog_enabled": True}
            self.sw_watchdog = type("SW", (), {"get": lambda _s: 1})()
            self.worker = type("W", (), {
                "running": False,
                "read_full_status": lambda _s, retries=0: {"connected": True},
                "pinger": type("P", (), {"run": lambda _s, *a, **k: (None, "timeout")})(),
            })()
            self.entry_ping_host = type("E", (), {"get": lambda _s: "1.1.1.1"})()
            self.results = []
            self.connected = []

        def worker_running(self):
            return False

        def _disarm_watchdog(self):
            wd = self.__dict__.pop("_watchdog", None)
            if wd is not None:
                wd.stop()

        def post(self, fn, *a, **k):
            posts.append((fn, a, k))
            fn(*a, **k)

        def log_message(self, msg, kind="INFO"):
            logs.append((kind, msg))

        def toast(self, *a, **k):
            pass

        def connect_result(self, route):
            self.__dict__.pop("_wd_connecting", False)
            self.connected.append(route)
            connection_ops.arm_watchdog(self, main, route)

    app = AppStub()
    miami = {"city": "Miami", "node": "Vice", "country": "US East", "proto": "stealth", "port": 587}
    connection_ops.arm_watchdog(app, main, miami)
    wd1 = app._watchdog
    armed.append(wd1)
    # Trigger failover on wd1 directly via its registered _on_failover callback.
    wd1._retried_same.add(("US East", "Miami", "Vice", "stealth", 587))
    wd1._on_failover(miami)

    # Re-armed watchdog after failover must remember Miami was already retried!
    wd2 = app._watchdog
    assert wd2 is not wd1
    assert ("US East", "Miami", "Vice", "stealth", 587) in wd2._retried_same
    assert any("Auto-failover watchdog" in m for _, m in logs)
    wd2.stop()

    # Manual connect_result clears any pending handoff cleanly.
    app._wd_handoff = {"retried": {("US East", "Miami", "Vice", "stealth", 587)}, "failed": set(), "at": 1e18}
    app.read_run_settings = lambda: (10, 0, 2)
    app._end_quick_find = lambda: None
    app.refresh_cli_status = lambda: "cli"
    app.worker.connect_to = lambda *a, **k: False
    connection_ops.connect_result(app, main, miami)
    assert app._wd_handoff is None


def test_watchdog_no_fallback_emits_once_and_preserves_original_across_handoff():
    events = []
    wd = watchdog.TunnelWatchdog(
        check_fn=lambda: False,
        candidates_fn=lambda: [],
        on_failover=lambda _r: None,
        on_event=lambda k, p: events.append((k, p)),
        retry_same_once=False,
        max_failures=1,
        cooldown_sec=0.0,
    )
    orig = {"city": "Zurich", "node": "Alphorn", "country": "Switzerland", "proto": "udp", "port": 443}
    backup = {"city": "Zurich", "node": "Alphorn", "country": "Switzerland", "proto": "stealth", "port": 443}
    wd.start(current_route=backup, original_route=orig)
    try:
        assert wd._original == orig
        assert wd.run_once() == "exhausted"
        assert wd.run_once() == "exhausted"
        assert sum(1 for k, _ in events if k == "no_fallback") == 1
    finally:
        wd.stop()


def test_arm_watchdog_zombie_loss_net_outage_and_events(monkeypatch):
    import connection_ops
    import network as _net

    captured = {}
    logs = []
    toasts = []

    class FakeWD:
        def __init__(self, **kw):
            captured.update(kw)
            self._retried_same = set()
            self._failed_keys = set()
            self._original = None

        def start(self, current_route=None, original_route=None):
            captured["started"] = (current_route, original_route)

        def stop(self):
            pass

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(connection_ops._watchdog, "TunnelWatchdog", FakeWD)
    monkeypatch.setattr(_net, "network_fingerprint", lambda: ("aa:bb:cc:dd:ee:ff", "192.168.1.1"))
    https_box = [False]
    monkeypatch.setattr(_net, "probe_https", lambda timeout=3.0: {"ok": https_box[0], "mbps": None, "ttfb_ms": None, "error": "down"})

    status_box = [{"connected": True, "connection": "Connected", "firewall": "off"}]
    ping_box = [({"avg": 200.0, "min": 180.0, "max": 220.0, "loss": 67.0}, None)]

    class StubApp:
        def __init__(self):
            self.sw_watchdog = type("SW", (), {"get": lambda _s: 1})()
            self.entry_ping_host = type("E", (), {"get": lambda _s: "1.1.1.1"})()
            self.results = []
            self.worker = type("W", (), {
                "read_full_status": lambda _s, retries=0: dict(status_box[0]),
                "pinger": type("P", (), {"run": lambda _s, *a, **k: ping_box[0]})(),
                "db": object(),
            })()

        def worker_running(self):
            return False

        def _disarm_watchdog(self):
            pass

        def post(self, fn, *a, **k):
            fn(*a, **k)

        def log_message(self, msg, kind="INFO"):
            logs.append((kind, msg))

        def toast(self, msg, kind="info", ms=3000):
            toasts.append((kind, msg))

        def connect_result(self, route):
            pass

    app = StubApp()
    route = {"city": "Detroit", "node": "Coney Dog", "country": "US East", "proto": "udp", "port": 54783}
    connection_ops.arm_watchdog(app, main, route)

    # 67% ping loss with failed HTTPS fails health check (zombie tunnel); 0% ping + failed HTTPS ALSO fails (fake connect!).
    assert captured["check_fn"]() is False
    ping_box[0] = ({"avg": 120.0, "min": 100.0, "max": 140.0, "loss": 0.0}, None)
    assert captured["check_fn"]() is False
    https_box[0] = True
    assert captured["check_fn"]() is True
    https_box[0] = False

    # Disconnected + firewall off + ping/HTTPS down must report base internet DOWN even when router MAC exists.
    status_box[0] = {"connected": False, "connection": "Disconnected", "firewall": "off"}
    ping_box[0] = (None, "timed out")
    assert captured["net_check_fn"]() is False

    # Base internet up via Windscribe status 'yes' must pass immediately (no false offline on filtered ICMP).
    status_box[0] = {"connected": False, "connection": "Disconnected", "firewall": "off", "internet": "yes"}
    assert captured["net_check_fn"]() is True

    # Waiting/exhausted events reach log and toast.
    captured["on_event"]("waiting_for_net", route)
    captured["on_event"]("no_fallback", route)
    assert any("base internet offline" in m.lower() for _, m in logs)
    assert any("no healthy backup" in m.lower() for _, m in logs)
    assert len(toasts) >= 2


def test_measure_tunnel_quality_keeps_partial_bytes_on_slow_timeout(monkeypatch):
    import network as _net

    clock = iter([10.0, 10.2, 13.2])  # 3.0s transfer before read timeout
    monkeypatch.setattr(_net.time, "monotonic", lambda: next(clock))

    class SlowPartialResp:
        def __init__(self):
            self.calls = 0

        def read(self, _n=-1):
            self.calls += 1
            if self.calls == 1:
                return b"x" * 75_000  # 0.20 Mbps over 3.0s
            raise TimeoutError("timed out mid-stream")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(_net.urllib.request, "urlopen", lambda req, timeout=7.0: SlowPartialResp())
    res = _net.measure_tunnel_quality()
    assert res["ok"] is True
    assert res["mbps"] == 0.2


def test_min_windscribe_switch_persists_and_stays_live():
    import job_ops
    from test_v1_7_6_ui_and_network_key import LockedApp

    assert main.ConfigManager.default_settings()["minimize_windscribe"] is True
    assert ("sw_min_windscribe", "minimize_windscribe") in main.SWITCH_SETTINGS
    assert "sw_min_windscribe" not in job_ops.LOCKED_SWITCHES
    app = LockedApp()
    app.sw_min_windscribe = type(app.sw_tray)()
    app.set_settings_locked(True)
    assert app.sw_min_windscribe.state == "normal"


def test_watchdog_groups_us_regions_and_skips_crawling_routes():
    atlanta = {"city": "Atlanta", "node": "Magic City", "country": "US Central", "proto": "stealth", "port": 8080, "ping": 250, "loss": 0, "speed_mbps": 0.04}
    la_crawl = {"city": "Los Angeles", "node": "Cube", "country": "US West", "proto": "tcp", "port": 443, "ping": 200, "loss": 0, "speed_mbps": 0.1}
    phoenix = {"city": "Phoenix", "node": "Copper Cactus", "country": "US West", "proto": "wireguard", "port": 443, "ping": 290, "loss": 0, "speed_mbps": 4.57}
    frankfurt = {"city": "Frankfurt", "node": "Castle", "country": "Germany", "proto": "wireguard", "port": 443, "ping": 90, "loss": 0, "speed_mbps": 12.0}

    nxt = watchdog.pick_fallback_route([la_crawl, phoenix, frankfurt], atlanta, allow_country_switch=False)
    assert nxt is phoenix, "US Central must fall back to fast US West rather than exhausting or picking Germany or 0.1 Mbps crawl"


def test_rank_best_routes_demotes_crawling_routes_below_fast_usable_routes():
    import diagnostics as diag
    crawl = {"city": "Atlanta", "node": "Magic City", "country": "US Central", "proto": "stealth", "port": 8080, "status": "SUCCESS", "ping": 252.6, "loss": 0.0, "speed_mbps": 0.04, "duration": 20.0}
    fast = {"city": "Phoenix", "node": "Copper Cactus", "country": "US West", "proto": "wireguard", "port": 443, "status": "SUCCESS", "ping": 290.0, "loss": 0.0, "speed_mbps": 4.57, "duration": 9.5}
    ranked = diag.rank_best_routes([crawl, fast])
    assert ranked[0]["city"] == "Phoenix"


def test_measure_tunnel_quality_stops_at_wall_deadline_on_trickling_stream(monkeypatch):
    import network as _net

    pc = iter([100.0, 100.5, 105.0])  # hits wall deadline after first 16KB chunk instead of reading 600KB for 37s
    monkeypatch.setattr(_net.time, "perf_counter", lambda: next(pc))
    mono = iter([10.0, 10.5, 14.0])
    monkeypatch.setattr(_net.time, "monotonic", lambda: next(mono))

    class TrickleResp:
        def __init__(self):
            self.reads = 0

        def read(self, _n=-1):
            self.reads += 1
            return b"x" * 16_384

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    resp = TrickleResp()
    monkeypatch.setattr(_net.urllib.request, "urlopen", lambda req, timeout=5.5: resp)
    res = _net.measure_tunnel_quality(timeout=5.5)
    assert res["ok"] is True
    assert resp.reads == 2  # initial chunk + deadline break chunk, never 20+ chunks


def test_all_route_rankers_prefer_verified_speed_over_none_over_crawl(tmp_path):
    import db
    import diagnostics as diag
    import views

    detroit_none = {"id": 1, "city": "Detroit", "node": "Coney Dog", "country": "US East",
                    "proto": "udp", "port": 123, "status": "SUCCESS", "ping": 248.0,
                    "loss": 0.0, "speed_mbps": None, "duration": 14.7}
    atlanta_crawl = {"id": 2, "city": "Atlanta", "node": "Magic City", "country": "US Central",
                     "proto": "stealth", "port": 8080, "status": "SUCCESS", "ping": 252.6,
                     "loss": 0.0, "speed_mbps": 0.04, "duration": 20.0}
    phoenix_fast = {"id": 3, "city": "Phoenix", "node": "Copper Cactus", "country": "US West",
                    "proto": "wireguard", "port": 443, "status": "SUCCESS", "ping": 290.0,
                    "loss": 0.0, "speed_mbps": 4.57, "duration": 9.5}
    pool = [detroit_none, atlanta_crawl, phoenix_fast]

    assert [r["city"] for r in diag.rank_best_routes(pool)] == ["Phoenix", "Detroit", "Atlanta"]

    assert [r["city"] for r in views._smart_rank_results(pool)] == ["Phoenix", "Detroit", "Atlanta"]

    nxt = watchdog.pick_fallback_route(pool, {"city": "Dallas", "node": "X", "country": "US Central", "proto": "udp", "port": 53}, allow_country_switch=False)
    assert nxt["city"] == "Phoenix"

    mgr = db.DatabaseManager(db_file=str(tmp_path / "r.db"), reports_dir=str(tmp_path / "rep"))
    try:
        for r in pool:
            mgr.record_result(r["node"], r["city"], r["country"], r["proto"], r["port"],
                              "SUCCESS", r["duration"], r["ping"], r["loss"], "Manual",
                              speed_mbps=r["speed_mbps"])
        db_rows = mgr.fetch_best_for_network("", limit=10)
        assert [r["city"] for r in db_rows] == ["Phoenix", "Detroit", "Atlanta"]
    finally:
        mgr.conn.close()

    captured = {}

    class SwitchApp:
        worker = type("W", (), {"running": False})()
        results = pool
        _active_route = None

        def start_job(self, **kw):
            captured["routes"] = kw["routes"]

    connection_ops.switch_faster_route(SwitchApp(), main)
    assert [r["city"] for r in captured["routes"]] == ["Phoenix", "Detroit", "Atlanta"]


def test_render_best_marks_crawling_speed_route_as_slow_dot(monkeypatch):
    import views

    monkeypatch.setattr(views, "host", main)
    inserted = []

    class FakeBestTree:
        def get_children(self):
            return []

        def delete(self, *a):
            pass

    crawl = {"id": 1, "city": "Atlanta", "node": "Magic City", "country": "US Central",
             "proto": "stealth", "port": 8080, "status": "SUCCESS", "ping": 252.6,
             "loss": 0.0, "speed_mbps": 0.04, "duration": 20.0}

    app = type("A", (), {
        "best_routes": lambda self: [crawl],
        "best_tree": FakeBestTree(),
        "best_sort_specs": [],
        "best_sort_col": None,
        "best_sort_desc": False,
        "dots": {"good": "G", "ok": "O", "slow": "S"},
        "tree_insert": lambda self, tree, iid, text, dot, vals, tags: inserted.append(dot),
    })()
    views.render_best(app)
    assert inserted == ["S"]


def test_watchdog_resumes_scanning_if_failover_reconnect_fails(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    armed_with = []

    class FakeWD:
        max_failures = 2

        def __init__(self, **kw):
            self._failures = 0
            self._retried_same = set()
            self._failed_keys = set()

        def start(self, current_route=None, original_route=None):
            armed_with.append((current_route, original_route, set(self._failed_keys), self._failures))

        def stop(self):
            pass

    monkeypatch.setattr(connection_ops._watchdog, "TunnelWatchdog", FakeWD)

    class _Var:
        def __init__(self, v):
            self._v = v

        def get(self):
            return self._v

    class FailApp:
        def __init__(self):
            self.sw_watchdog = _Var(True)
            self.entry_ping_host = _Var("1.1.1.1")
            self.worker = type("W", (), {
                "stop_requested": False,
                "db": None,
                "read_full_status": lambda _s, retries=0: {"connected": False},
            })()
            self._watchdog = None
            self._wd_handoff = {
                "original": {"city": "Phoenix", "node": "Copper Cactus", "country": "US West", "proto": "wireguard", "port": 443},
                "retried": set(),
                "failed": set(),
                "at": main.time.monotonic(),
            }

        def worker_running(self):
            return False

        def set_running_ui(self, _v):
            pass

        def toast(self, *a, **kw):
            pass

        def render_hero(self):
            pass

        def _disarm_watchdog(self):
            self._watchdog = None

        def _arm_watchdog(self, route):
            connection_ops.arm_watchdog(self, main, route)

        def _resume_watchdog_after_failed_failover(self, route, cancelled=False):
            return connection_ops.resume_watchdog_after_failed_failover(self, main, route, cancelled=cancelled)

    app = FailApp()
    failed_backup = {"city": "Los Angeles", "node": "Cube", "country": "US West", "proto": "tcp", "port": 443}
    main.App.manual_connect_finished(app, failed_backup, connected=False, attempted=False)
    assert app._watchdog is not None
    assert app._watchdog._failures == 1  # triggers next candidate on next poll
    assert watchdog.route_id(failed_backup) in armed_with[0][2]

    # Explicit cancel/stop clears handoff instead of restarting watchdog.
    app._wd_handoff = {"original": failed_backup, "retried": set(), "failed": set(), "at": main.time.monotonic()}
    assert connection_ops.resume_watchdog_after_failed_failover(app, main, failed_backup, cancelled=True) is False
    assert app._wd_handoff is None


def test_best_routes_keeps_degraded_usable_routes_above_grey_and_red_and_aligns_auto_best():
    import diagnostics as diag
    import starred_ops
    import views

    vienna = {"id": 1, "city": "Vienna", "node": "Couch of Freud", "country": "Austria",
              "proto": "ikev2", "port": 500, "status": "SUCCESS",
              "ping": 119.6, "loss": 0.0, "speed_mbps": 6.03, "duration": 5.32}
    brussels = {"id": 2, "city": "Brussels", "node": "Funfrites", "country": "Belgium",
                "proto": "wireguard", "port": 1194, "status": "SUCCESS",
                "ping": 153.6, "loss": 0.0, "speed_mbps": 6.14, "duration": 7.37}
    vancouver = {"id": 3, "city": "Vancouver", "node": "Stanley", "country": "Canada West",
                 "proto": "udp", "port": 80, "status": "SUCCESS",
                 "ping": 270.6, "loss": 0.0, "speed_mbps": 3.17, "duration": 10.51}
    phoenix_sluggish = {"id": 4, "city": "Phoenix", "node": "Copper Cactus", "country": "US West",
                        "proto": "stealth", "port": 3306, "status": "SUCCESS",
                        "ping": 247.6, "loss": 0.0, "speed_mbps": 0.64, "duration": 13.63}
    taipei_yellow = {"id": 5, "city": "Taipei", "node": "Tianlong", "country": "Taiwan",
                     "proto": "wireguard", "port": 1194, "status": "SUCCESS",
                     "ping": 381.8, "loss": 20.0, "speed_mbps": 2.79, "duration": 8.42}
    detroit_grey = {"id": 6, "city": "Detroit", "node": "Coney Dog", "country": "US East",
                    "proto": "udp", "port": 123, "status": "SUCCESS",
                    "ping": 248.0, "loss": 0.0, "speed_mbps": None, "duration": 14.73}
    atlanta_red = {"id": 7, "city": "Atlanta", "node": "Magic City", "country": "US Central",
                   "proto": "stealth", "port": 8080, "status": "SUCCESS",
                   "ping": 252.6, "loss": 0.0, "speed_mbps": 0.04, "duration": 20.01}
    singapore_red = {"id": 8, "city": "Singapore", "node": "SMRT", "country": "Singapore",
                     "proto": "udp", "port": 53, "status": "SUCCESS",
                     "ping": 271.7, "loss": 40.0, "speed_mbps": None, "duration": 17.82}

    pool = [singapore_red, atlanta_red, detroit_grey, taipei_yellow,
            phoenix_sluggish, vancouver, brussels, vienna]
    expected_order = [
        "Vienna", "Brussels", "Vancouver", "Phoenix",
        "Taipei", "Detroit", "Singapore", "Atlanta",
    ]
    assert [r["city"] for r in diag.rank_best_routes(pool)] == expected_order
    assert [r["city"] for r in views._smart_rank_results(pool)] == expected_order

    # render_best must emit dots in strict GREEN -> YELLOW -> GREY -> RED bands (never stray yellow/green).
    rendered_dots = []

    class DotApp:
        best_tree = type("T", (), {"delete": lambda *_a: None, "get_children": lambda *_a: ()})()
        dots = {"fast": "GREEN", "medium": "YELLOW", "slow": "RED", "UNTESTED": "GREY"}

        @staticmethod
        def best_routes():
            return diag.rank_best_routes(pool)

        @staticmethod
        def tree_insert(_tree, iid, _name, img, _vals, _tags):
            rendered_dots.append((iid, img))

    views.render_best(DotApp())
    assert [d for _, d in rendered_dots] == [
        "GREEN", "GREEN", "YELLOW", "YELLOW", "YELLOW", "GREY", "RED", "RED",
    ]

    # Switch faster must agree with Best routes (Vienna leads Brussels despite 0.11 Mbps diff).
    switch_captured = {}

    class SwitchApp:
        worker = type("W", (), {"running": False})()
        results = pool
        _active_route = None

        def start_job(self, **kw):
            switch_captured["routes"] = kw["routes"]

    connection_ops.switch_faster_route(SwitchApp(), main)
    assert [r["city"] for r in switch_captured["routes"]] == expected_order

    # Connect Best (Starred) must agree too, putting Vancouver (3.17 Mbps) ahead of Phoenix (0.64 Mbps).
    starred_captured = {}

    class StarApp:
        worker = type("W", (), {"running": False})()
        results = pool
        starred = [dict(r) for r in reversed(pool)]
        _active_route = None
        _testing_starred = False

        def valid_starred(self):
            return self.starred

        def reload_results_table(self):
            pass

        def start_job(self, **kw):
            starred_captured["routes"] = kw["routes"]

    starred_ops.connect_best_starred(StarApp(), main)
    assert [r["city"] for r in starred_captured["routes"]] == expected_order





