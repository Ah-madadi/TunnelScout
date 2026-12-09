"""Tests for Docker worker hookup, network-aware DB ranking, and v1.9.0 TunnelWatchdog safe recovery."""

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

