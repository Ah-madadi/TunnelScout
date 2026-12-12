"""Regression tests for v1.7.1 UX & core fixes:
- Best routes health dots (working VPN routes at 200-350 ms must not show red).
- Already-connected Windscribe state populates the top `lbl_conn` pill on startup/idle.
- AmneziaWG active preset detection from Windscribe client.log (`wsnet` + service start).
- Quality check switch actually activates throughput probing and displays Speed in UI.
"""

import inspect
import json

import diagnostics as diag
import main
import views
import worker


def test_ping_thresholds_treat_working_vpn_latencies_reasonably():
    assert main.ping_quality(80) == "fast"
    assert main.ping_quality(210) == "fast"
    assert main.ping_color(210) == main.GOOD
    assert main.ping_quality(285) == "medium"
    assert main.ping_color(285) == main.WARN
    assert main.ping_quality(500) == "slow"
    assert main.ping_color(500) == main.BAD


def test_render_best_uses_green_or_amber_for_healthy_routes_and_red_only_for_unhealthy():
    inserted = []

    class DummyTree:
        def delete(self, *args):
            pass

        def get_children(self):
            return ()

    class DummyApp:
        best_tree = DummyTree()
        dots = {"fast": "GREEN", "medium": "AMBER", "slow": "RED"}

        def best_routes(self):
            return [
                {"id": 1, "city": "Detroit", "node": "Coney Dog", "country": "US East",
                 "proto": "udp", "port": 54783, "ping": 210.0, "loss": 0.0,
                 "duration": 15.5, "speed_mbps": 4.2},
                {"id": 2, "city": "Phoenix", "node": "Copper Cactus", "country": "US West",
                 "proto": "stealth", "port": 443, "ping": 285.0, "loss": 0.0,
                 "duration": 14.5, "speed_mbps": None},
                {"id": 3, "city": "San Jose", "node": "Santana", "country": "US West",
                 "proto": "stealth", "port": 21, "ping": 113.0, "loss": 60.0,
                 "duration": 12.0, "speed_mbps": 0.2},
            ]

        def tree_insert(self, tree, iid, text, img, values, tags):
            inserted.append((iid, img, values))

    views.render_best(DummyApp())
    assert inserted[0][1] == "GREEN"
    assert "4.2" in inserted[0][2][-1]
    assert inserted[1][1] == "AMBER"
    assert inserted[1][2][-1] == "–"
    # High packet loss (>35%) still marks the dot red so degraded routes stand out.
    assert inserted[2][1] == "RED"


def test_apply_windscribe_state_syncs_connected_banner_and_awg_badge():
    class DummyWidget:
        def __init__(self):
            self.props = {}
            self.visible = None
            self.configure_calls = 0

        def configure(self, **kw):
            self.configure_calls += 1
            self.props.update(kw)

        def grid(self):
            self.visible = True

        def grid_remove(self):
            self.visible = False

    class DummyApp:
        _apply_windscribe_state = main.App._apply_windscribe_state
        _ws_refreshing = True
        connected_to = None
        _running = False

        def __init__(self):
            self._ws_retry_left = 1
            self.btn_firewall = DummyWidget()
            self.btn_rotate_ip = DummyWidget()
            self.lbl_ws_state = DummyWidget()
            self.lbl_conn = DummyWidget()

        def worker_running(self):
            return self._running

        def refresh_windscribe_state(self):
            raise AssertionError("Must not recurse into refresh_windscribe_state")

    app = DummyApp()
    app._apply_windscribe_state({
        "connected": True,
        "server": "Detroit - Coney Dog",
        "protocol": "UDP:54783",
        "ip": "104.244.210.61",
        "firewall": False,
        "data_usage": "253.03 GB / Unlimited",
    })
    assert app.connected_to == "Detroit - Coney Dog · UDP:54783"
    assert app.lbl_conn.visible is True
    assert "Detroit - Coney Dog · UDP:54783" in app.lbl_conn.props["text"]

    # When disconnected externally while idle, banner clears.
    app._apply_windscribe_state({"connected": False, "firewall": False})
    assert app.connected_to is None
    assert app.lbl_conn.visible is False

    # When a test run is active, external status refresh must not clobber lbl_conn.
    app._running = True
    app.connected_to = "Test Owned"
    app.lbl_conn.visible = True
    app._apply_windscribe_state({"connected": False})
    assert app.connected_to == "Test Owned"
    assert app.lbl_conn.visible is True


def test_parse_active_amneziawg_reads_wsnet_and_service_logs():
    lines = [
        json.dumps({"tm": "2026-12-07 20:00:00", "lvl": "debug", "mod": "conn_1",
                    "msg": 'Starting Amnezia WireGuardService with config: "J - Iran Junk Packets"'}),
        json.dumps({"tm": "2026-12-07 20:05:00", "lvl": "info", "mod": "wsnet",
                    "msg": "ApiResourcesManager: amneziawg_config_id updated to H"}),
    ]
    res = diag.parse_active_amneziawg("\n".join(lines))
    assert res["id"] == "H"
    assert res["name"] == ""

    # Clearing the preset sets empty id/name cleanly.
    lines.append(json.dumps({"tm": "2026-12-07 20:10:00", "lvl": "info", "mod": "wsnet",
                             "msg": "ApiResourcesManager: amneziawg_config_id updated to "}))
    res_off = diag.parse_active_amneziawg("\n".join(lines))
    assert res_off == {"id": "", "name": ""}

    # Same preset running matches both id and full name.
    same = [
        json.dumps({"lvl": "info", "mod": "wsnet", "msg": "ApiResourcesManager: amneziawg_config_id updated to J"}),
        json.dumps({"lvl": "debug", "mod": "conn_2", "msg": 'Starting Amnezia WireGuardService with config: "J - Iran Junk Packets"'}),
    ]
    assert diag.parse_active_amneziawg("\n".join(same)) == {"id": "J", "name": "J - Iran Junk Packets"}


def test_quality_check_switch_wired_into_start_job():
    src = inspect.getsource(main.App.start_job)
    assert "sw_quality_check" in src, "start_job must read sw_quality_check toggle"


def test_worker_runs_quality_check_even_without_stop_on_success(monkeypatch):
    recorded = []
    speed_updates = []

    class FakeDB:
        def record_result(self, node, city, country, proto, port, status, duration,
                          ping_avg, loss, profile_name, reason="", net_fp="", speed_mbps=None):
            recorded.append((status, speed_mbps))

        def load_tested_keys(self, profile_name):
            return set()

    class FakeApp:
        def post(self, fn, *args, **kwargs):
            fn(*args, **kwargs)

        def begin_test(self, *a):
            pass

        def set_phase(self, *a):
            pass

        def add_result_row(self, city, node, country, proto, port, status, duration, ping, loss):
            pass

        def set_result_speed(self, city, node, country, proto, port, speed_mbps):
            speed_updates.append((city, proto, port, speed_mbps))

        def set_ping(self, *a):
            pass

        def set_connected(self, *a):
            pass

        def job_finished(self, *a):
            pass

        def log_message(self, *a):
            pass

    class FakeNet:
        @staticmethod
        def network_fingerprint():
            return "fp1", "eth0"

        @staticmethod
        def measure_tunnel_quality():
            return {"ok": True, "mbps": 4.25, "ttfb_ms": 240.0}

    monkeypatch.setattr(main, "_net", FakeNet, raising=False)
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
    monkeypatch.setattr(w, "is_connected_output", lambda s: s == "Connected" or "Connected" in s)
    monkeypatch.setattr(w, "settle_and_ping", lambda *a, **k: (True, {"avg": 210.0, "min": 200.0, "max": 220.0, "loss": 0.0}, None))
    monkeypatch.setattr(w, "read_status", lambda retries=1: "Connected" if state["on"] else "Disconnected")

    opts = {
        "routes": None, "keys": set(), "scoped": False,
        "resume": False, "timeout": 10, "settle": 0, "ping_count": 1, "ping_host": "1.1.1.1",
        "random_cities": False, "quick_find": False,
        "quality_check": True, "min_speed_mbps": 0.5,
        "chaos_mode": False, "stop_on_success": False,
        "probe_candidates": None, "profile_name": "default",
    }
    w._run({"udp": [54783]}, opts)
    assert recorded == [("SUCCESS", 4.25)]
    assert speed_updates == [("Detroit", "udp", 54783, 4.25)]


def test_support_report_records_active_amneziawg(monkeypatch, tmp_path):
    log_file = tmp_path / "ts.log"
    log_file.write_text("", encoding="utf-8")
    monkeypatch.setattr(diag, "read_active_amneziawg", lambda: {"id": "H", "name": "H - Iran 6 Nov 2026"})
    report = diag.build_support_report("TunnelScout", "1.7.1", str(log_file))
    assert "Active AmneziaWG: H - Iran 6 Nov 2026" in report


def test_starred_tab_renders_status_dots_muted_failures_and_speed():
    inserted = []

    class DummyTree:
        def delete(self, *args):
            pass

        def get_children(self):
            return ()

    class DummyLabel:
        def place(self, **kw):
            pass

        def place_forget(self):
            pass

    class DummyApp:
        starred_tree = DummyTree()
        lbl_starred_empty = DummyLabel()
        dots = {"SUCCESS": "GREEN", "FAILURE": "RED", "DROPPED": "AMBER", "UNTESTED": "DIM"}
        starred_sort_col = None
        starred_sort_desc = False
        starred = [
            {"city": "Detroit", "node": "Coney Dog", "country": "US East",
             "proto": "udp", "port": 54783, "status": "SUCCESS", "ping": 210, "speed_mbps": 5.2,
             "tested_at": "2026-12-08 02:47:26"},
            {"city": "Phoenix", "node": "Copper Cactus", "country": "US West",
             "proto": "wireguard", "port": 65142, "status": "FAILURE", "ping": None,
             "tested_at": "2026-12-08 01:41:00"},
            {"city": "Zurich", "node": "Lindenhof", "country": "Switzerland",
             "proto": "stealth", "port": 443, "status": None, "ping": None},
        ]

        @staticmethod
        def status_label(st):
            return {"SUCCESS": "Connected", "FAILURE": "Timed out"}.get(st, st)

        def tree_insert(self, tree, iid, text, img, values, tags):
            inserted.append((iid, img, values, tags))

    views.render_starred(DummyApp())
    assert inserted[0][1] == "GREEN"
    assert inserted[0][2][4] == "–"
    assert "5.2" in inserted[0][2][5]
    assert "muted" not in inserted[0][3]

    assert inserted[1][1] == "RED"
    assert "muted" in inserted[1][3]
    assert inserted[1][2][5] == "–"

    assert inserted[2][1] == "DIM"
    assert "muted" not in inserted[2][3]


def test_set_result_speed_and_result_values():
    class Bare:
        result_values = main.App.result_values
        set_result_speed = main.App.set_result_speed
        status_text = main.App.status_text
        status_label = main.App.status_label

        def __init__(self):
            self.results = [
                {"id": 0, "city": "Detroit", "node": "Coney Dog", "country": "US East",
                 "proto": "udp", "port": 54783, "status": "SUCCESS", "duration": 15.5,
                 "ping": 210.0, "loss": 0.0, "reason": "", "speed_mbps": None}
            ]
            self.rendered = 0

        def render_data(self):
            self.rendered += 1

    app = Bare()
    assert app.result_values(app.results[0])[6] == "–"   # speed; tested and network follow it
    app.set_result_speed("Detroit", "Coney Dog", "US East", "udp", 54783, 6.4)
    assert app.rendered == 1
    assert app.results[0]["speed_mbps"] == 6.4
    assert "6.4" in app.result_values(app.results[0])[6]


def test_unreadable_status_retries_without_clearing_connected_and_tray_restore_refreshes():
    class DummyWidget:
        def __init__(self):
            self.props = {}
            self.visible = True

        def configure(self, **kw):
            self.props.update(kw)

        def grid(self):
            self.visible = True

        def grid_remove(self):
            self.visible = False

    class DummyApp:
        _apply_windscribe_state = main.App._apply_windscribe_state
        _ws_refreshing = True
        _ws_retry_left = 1
        connected_to = "Miami - Vice · stealth:587"

        def __init__(self):
            self._ws_retry_left = 1
            self.btn_firewall = DummyWidget()
            self.btn_rotate_ip = DummyWidget()
            self.lbl_ws_state = DummyWidget()
            self.lbl_conn = DummyWidget()
            self.retries = []

        def worker_running(self):
            return False

        def refresh_windscribe_state(self, delay_ms=0, retries=0):
            self.retries.append((delay_ms, retries))

        def deiconify(self):
            pass

        def lift(self):
            pass

        def focus_force(self):
            pass

    app = DummyApp()
    app._apply_windscribe_state({"raw": "", "connected": False})
    assert app.connected_to == "Miami - Vice · stealth:587"
    assert app.retries == [(2000, 0)]

    import window_ops
    window_ops.show_from_tray(app)
    assert app.retries[-1] == (150, 0)
