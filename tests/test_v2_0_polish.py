"""Tests for Speed live phase, slow-route toast, Docker UI colors/drawer, SQLite WAL & network filter."""

import inspect

import db as _db
import i18n
import main
import worker


def test_new_v2_keys_exist_in_all_three_languages():
    keys = ("phase_speed", "no_https", "quality_rejected_toast", "this_network",
            "this_network_tip", "reason_quality_slow")
    for k in keys:
        for lang in ("en", "fa", "ru"):
            i18n.set_language(lang)
            txt = i18n.t(k, route="udp:53", detail="0.2 Mbps")
            assert isinstance(txt, str) and txt.strip()
    i18n.set_language("en")


def test_speed_phase_and_toast_on_slow_quality_reject(monkeypatch):
    phases = []
    toasts = []
    recorded = []

    class FakeDB:
        def record_result(self, node, city, country, proto, port, status, duration,
                          ping_avg, loss, profile_name, reason="", net_fp="", speed_mbps=None):
            recorded.append((status, reason, speed_mbps))

        def load_tested_keys(self, profile_name):
            return set()

    class FakeApp:
        def post(self, fn, *args, **kwargs):
            fn(*args, **kwargs)

        def begin_test(self, *a):
            pass

        def set_phase(self, idx, state, secs=None, label_text=None):
            phases.append((idx, state, label_text))

        def add_result_row(self, *a):
            pass

        def set_result_reason(self, *a):
            pass

        def set_result_speed(self, *a):
            pass

        def set_ping(self, *a):
            pass

        def set_connected(self, *a):
            pass

        def job_finished(self, *a):
            pass

        def log_message(self, *a):
            pass

        def toast(self, msg, kind="info", ms=0):
            toasts.append((msg, kind))

    class SlowNet:
        @staticmethod
        def network_fingerprint():
            return "fp1", "eth0"

        @staticmethod
        def measure_tunnel_quality():
            return {"ok": True, "mbps": 0.2, "ttfb_ms": 900.0}

    monkeypatch.setattr(main, "_net", SlowNet, raising=False)
    monkeypatch.setattr(main.LocationManager, "load_locations",
                        staticmethod(lambda: [{"city": "Detroit", "location": "Coney Dog",
                                               "country": "US East", "is_free": True}]))

    w = worker.WindscribeWorker(FakeApp(), "windscribe-cli")
    w.db = FakeDB()
    state = {"on": False}

    def fake_cli(args, timeout=30):
        if args and args[0] == "connect":
            state["on"] = True
            return (0, "Connected")
        if args and args[0] == "disconnect":
            state["on"] = False
            return (0, "Disconnected")
        if args == ["status"]:
            return (0, "Connected" if state["on"] else "Disconnected")
        return (0, "")

    monkeypatch.setattr(w, "run_cli", fake_cli)
    monkeypatch.setattr(w, "is_connected_output", lambda s: "Connected" in s)
    monkeypatch.setattr(w, "settle_and_ping", lambda *a, **k: (True, {"avg": 190.0, "min": 180.0, "max": 200.0, "loss": 0.0}, None))
    monkeypatch.setattr(w, "read_status", lambda retries=1: "Connected" if state["on"] else "Disconnected")

    opts = {
        "routes": None, "keys": set(), "scoped": False,
        "resume": False, "timeout": 10, "settle": 0, "ping_count": 1, "ping_host": "1.1.1.1",
        "random_cities": False, "quick_find": False,
        "quality_check": True, "min_speed_mbps": 0.5,
        "chaos_mode": False, "stop_on_success": True,
        "probe_candidates": None, "profile_name": "default",
    }
    w._run({"udp": [54783]}, opts)
    assert "phase_speed" in main.App.PHASES
    assert (w.SPEED, "active", None) in phases
    assert any(p[0] == w.SPEED and p[1] == "fail" and "0.2" in (p[2] or "") for p in phases)
    assert recorded == [("SUCCESS", "quality_slow", 0.2)]
    assert toasts and toasts[0][1] == "warn"


def test_docker_widget_lives_in_timing_drawer_and_colors_errors_red():
    src = inspect.getsource(main.App.build_sidebar)
    assert "self.timing_frame" in src
    assert "frame(self.timing_frame)" in src
    assert "label(self.timing_frame" in src

    class Seg:
        def configure(self, **kw):
            pass

        def set(self, v):
            pass

    class Lbl:
        def __init__(self):
            self.color = None

        def configure(self, **kw):
            self.color = kw.get("text_color", self.color)

    class DummyApp:
        _apply_docker_state = main.App._apply_docker_state
        _docker_probing = True

        def __init__(self):
            self.seg_workers = Seg()
            self.lbl_docker_status = Lbl()

    app = DummyApp()
    app._apply_docker_state(False, "not installed")
    assert app.lbl_docker_status.color == main.BAD
    app._apply_docker_state(True, "27.1")
    assert app.lbl_docker_status.color == main.GOOD


def test_database_uses_wal_mode_and_indexes(tmp_path):
    store = _db.DatabaseManager(db_file=str(tmp_path / "wal.db"), reports_dir=str(tmp_path / "rep"))
    try:
        mode = store.cursor.execute("PRAGMA journal_mode").fetchone()[0]
        assert str(mode).lower() == "wal"
        idxs = {r[1] for r in store.cursor.execute("PRAGMA index_list(tests)").fetchall()}
        assert "idx_tests_status_ping" in idxs
        assert "idx_tests_net_fp" in idxs
    finally:
        store.conn.close()


def test_network_filter_narrows_visible_and_best_routes():
    class Bare:
        visible_results = main.App.visible_results
        toggle_network_filter = main.App.toggle_network_filter
        best_routes = main.App.best_routes
        best_result = main.App.best_result

        def __init__(self):
            self._current_net_fp = "fp-wifi"
            self.network_only = False
            self.rendered = 0
            self.results = [
                {"city": "Detroit", "node": "Coney", "country": "US East", "proto": "udp", "port": 54783,
                 "status": "SUCCESS", "duration": 10.0, "ping": 210.0, "loss": 0.0, "net_fp": "fp-wifi"},
                {"city": "Frankfurt", "node": "Castle", "country": "Germany", "proto": "wireguard", "port": 443,
                 "status": "SUCCESS", "duration": 9.0, "ping": 95.0, "loss": 0.0, "net_fp": "fp-lte"},
            ]

        def render_data(self):
            self.rendered += 1

    app = Bare()
    assert len(app.visible_results()) == 2
    assert app.best_result()["city"] == "Frankfurt"

    app.toggle_network_filter()
    assert app.network_only is True
    assert app.rendered == 1
    assert [r["city"] for r in app.visible_results()] == ["Detroit"]
    assert app.best_result()["city"] == "Detroit"

def test_one_route_tested_on_three_networks_is_one_row():
    """A row per network is how the filter works, but Results must not repeat the route."""
    class Bare:
        visible_results = main.App.visible_results

        def __init__(self):
            self._current_net_fp = "aa|44244"
            self.network_only = False
            self.results = [
                {"city": "Berlin", "node": "x", "country": "Germany", "proto": "tcp", "port": 443,
                 "status": "SUCCESS", "duration": 9.0, "ping": 300.0, "loss": 0.0, "net_fp": "bb|44244"},
                {"city": "Berlin", "node": "x", "country": "Germany", "proto": "tcp", "port": 443,
                 "status": "SUCCESS", "duration": 9.0, "ping": 80.0, "loss": 0.0, "net_fp": "aa|44244"},
                {"city": "Berlin", "node": "x", "country": "Germany", "proto": "tcp", "port": 443,
                 "status": "SUCCESS", "duration": 9.0, "ping": 200.0, "loss": 0.0, "net_fp": "cc|44244"},
            ]

    app = Bare()
    rows = app.visible_results()
    assert len(rows) == 1, f"one route, got {len(rows)} rows"
    assert rows[0]["net_fp"] == "aa|44244", "the row from the network in use has to win"

    app.network_only = True
    assert len(app.visible_results()) == 1
    app._current_net_fp = "dd|44244"
    assert app.visible_results() == [], "no row on this network, and the filter is on"
