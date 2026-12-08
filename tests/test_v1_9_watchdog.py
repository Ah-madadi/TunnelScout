"""Tests for Docker worker hookup, network-aware DB ranking, and v1.9.0 TunnelWatchdog failover."""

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


def test_watchdog_failover_respects_threshold_cooldown_and_net_fp():
    clock_now = [100.0]
    checks = [True, False, False, False, False, True, False, False]
    events = []
    switched = []

    candidates = [
        {"city": "Detroit", "node": "Coney Dog", "country": "US East", "proto": "udp", "port": 54783,
         "ping": 210, "loss": 0, "net_fp": "fp-home", "speed_mbps": 5.0},
        {"city": "Phoenix", "node": "Cactus", "country": "US West", "proto": "stealth", "port": 443,
         "ping": 240, "loss": 0, "net_fp": "fp-home", "speed_mbps": 4.0},
        {"city": "Frankfurt", "node": "Castle", "country": "Germany", "proto": "wireguard", "port": 443,
         "ping": 150, "loss": 0, "net_fp": "fp-other", "speed_mbps": 8.0},
    ]

    wd = watchdog.TunnelWatchdog(
        check_fn=lambda: checks.pop(0),
        candidates_fn=lambda: candidates,
        on_failover=lambda r: switched.append(r["city"]),
        on_event=lambda k, p: events.append(k),
        max_failures=2,
        cooldown_sec=30.0,
        clock=lambda: clock_now[0],
    )
    wd.set_current_route(candidates[0], net_fp="fp-home")

    assert wd.run_once() == "healthy"
    assert wd.run_once() == "degraded"
    # Second failure triggers failover prioritizing matching net_fp ("Phoenix" over "Frankfurt").
    assert wd.run_once() == "failover"
    assert switched == ["Phoenix"]

    # Immediate re-failure within cooldown reaches max_failures -> returns cooldown without thrashing.
    clock_now[0] = 105.0
    assert wd.run_once() == "degraded"
    assert wd.run_once() == "cooldown"

    # Healthy check resets failure counter.
    assert wd.run_once() == "healthy"
    assert "recovered" in events

    # Past cooldown, next consecutive drops fail over to the last remaining candidate ("Frankfurt").
    clock_now[0] = 200.0
    assert wd.run_once() == "degraded"
    assert wd.run_once() == "failover"
    assert switched == ["Phoenix", "Frankfurt"]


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
