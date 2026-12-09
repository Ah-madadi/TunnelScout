"""Architecture & low-end optimization tests for v2.0 modular split (update_ops & starred_ops)."""

import inspect

import config_ops
import connection_ops
import main
import starred_ops
import update_ops
import views
import window_ops


def test_extracted_ops_modules_have_no_host_global_and_no_frozen_theme():
    for mod in (update_ops, starred_ops, config_ops, connection_ops, window_ops):
        assert not hasattr(mod, "host"), f"{mod.__name__} must not introduce a module-global host"
        assert "from theme import" not in inspect.getsource(mod)


def test_schedule_render_coalesces_large_active_sweeps():
    class Dummy:
        schedule_render = main.App.schedule_render
        _flush_render = main.App._flush_render

        def __init__(self, running, count):
            self._running = running
            self.results = [{}] * count
            self.renders = 0
            self.afters = []

        def worker_running(self):
            return self._running

        def render_data(self):
            self.renders += 1

        def after(self, ms, fn):
            self.afters.append((ms, fn))
            return len(self.afters)

    # Small list or idle renders synchronously at once.
    idle = Dummy(running=False, count=50)
    idle.schedule_render()
    assert idle.renders == 1 and idle.afters == []

    # Large active sweep coalesces multiple calls into one timer callback.
    busy = Dummy(running=True, count=30)
    busy.schedule_render()
    busy.schedule_render()
    busy.schedule_render()
    assert busy.renders == 0
    assert len(busy.afters) == 1
    busy.afters[0][1]()
    assert busy.renders == 1


def test_update_and_starred_forwarders_pass_live_main_module(monkeypatch):
    monkeypatch.setattr(main, "APP_VERSION", "9.9.9-test")
    captured = []

    class Stub:
        _check_updates = main.App._check_updates

        def toast(self, *a, **k):
            pass

    monkeypatch.setattr(update_ops, "check_updates",
                        lambda app, host, **kw: captured.append(host.APP_VERSION))
    Stub()._check_updates()
    assert captured == ["9.9.9-test"]


def test_o1_result_lookup_handles_updates_and_list_replacement():
    class Bare:
        add_result_row = main.App.add_result_row
        set_result_speed = main.App.set_result_speed
        results = []
        starred = []

        def apply_live_starred(self, *a):
            pass

        def render_data(self):
            pass

    app = Bare()
    app.add_result_row("Detroit", "Coney", "US East", "udp", 54783, "FAILURE", 0, None, None)
    app.add_result_row("Detroit", "Coney", "US East", "udp", 54783, "SUCCESS", 10.0, 210.0, 0.0)
    assert len(app.results) == 1
    assert app.results[0]["status"] == "SUCCESS"

    app.set_result_speed("Detroit", "Coney", "US East", "udp", 54783, 5.5)
    assert app.results[0]["speed_mbps"] == 5.5

    # Replacing app.results with a new list of identical length invalidates the cache safely.
    app.results = [{"id": 0, "city": "Berlin", "node": "B", "country": "Germany",
                    "proto": "stealth", "port": 443, "status": "SUCCESS",
                    "duration": 5.0, "ping": 90.0, "loss": 0.0, "speed_mbps": None}]
    app.set_result_speed("Berlin", "B", "Germany", "stealth", 443, 8.2)
    assert app.results[0]["speed_mbps"] == 8.2


def test_tick_uses_slower_cadence_when_hidden_and_idle():
    scheduled = []

    class DummyApp:
        _tick = main.App._tick
        run = None
        _state = "withdrawn"
        _running = False

        def worker_running(self):
            return self._running

        def _maybe_verify_connection(self):
            pass

        def state(self):
            return self._state

        def after(self, ms, fn):
            scheduled.append(ms)

    app = DummyApp()
    app._tick()
    app._state = "normal"
    app._tick()
    app._state = "withdrawn"
    app._running = True
    app._tick()
    assert scheduled == [3000, 1000, 1000]


def test_render_results_skips_redundant_filter_button_reconfigures():
    reconfigs = []

    class Btn:
        def configure(self, **kw):
            reconfigs.append(kw["text"])

    class Entry:
        def __init__(self, q=""):
            self.q = q

        def get(self):
            return self.q

    class Tree:
        def delete(self, *a):
            pass

        def get_children(self):
            return ()

        def tag_configure(self, *a, **k):
            pass

    class Lbl:
        def place(self, **k):
            pass

        def place_forget(self):
            pass

        def configure(self, **k):
            pass

    class Stub:
        FILTER_KEYS = main.App.FILTER_KEYS
        SORT_KEYS = main.App.SORT_KEYS
        result_values = main.App.result_values
        status_text = main.App.status_text
        status_label = main.App.status_label

        def __init__(self):
            self.tree = Tree()
            self.entry_search = Entry("")
            self.lbl_empty = Lbl()
            self.filter_buttons = {k: Btn() for k in self.FILTER_KEYS}
            self.result_filter = "All"
            self.sort_col = None
            self.sort_desc = False
            self.starred = []
            self.dots = {"SUCCESS": "G", "FAILURE": "R"}
            self.results = [
                {"id": 0, "city": "Detroit", "node": "Coney", "country": "US East",
                 "proto": "udp", "port": 54783, "status": "SUCCESS", "duration": 10.0,
                 "ping": 210.0, "loss": 0.0, "reason": ""}
            ]

        def tree_insert(self, *a):
            pass

    app = Stub()
    views.render_results(app)
    first_count = len(reconfigs)
    assert first_count == 3

    # Typing a search query with unchanged filter/results must NOT re-configure the 3 pills.
    app.entry_search.q = "det"
    views.render_results(app)
    assert len(reconfigs) == first_count


def test_connection_and_window_ops_forward_live_host(monkeypatch):
    toasts = []
    opened = []

    class FakeDB:
        def export_to_csv(self, profile):
            return 3, "reports/out.csv"

    class Stub:
        export_csv = main.App.export_csv
        worker = type("W", (), {"db": FakeDB()})()
        current_profile_name = "Default"

        def toast(self, msg, kind="info", action=None, action_text=None, ms=4000):
            toasts.append((msg, kind, action))

    monkeypatch.setattr(main, "REPORTS_DIR", "D:/custom/reports")
    monkeypatch.setattr(main, "open_path", lambda p: opened.append(p))

    Stub().export_csv()
    assert len(toasts) == 1 and toasts[0][1] == "success"
    toasts[0][2]()
    assert opened == ["D:/custom/reports"]


def test_add_result_row_stamps_active_network_fingerprint():
    class Bare:
        add_result_row = main.App.add_result_row
        visible_results = main.App.visible_results
        results = []
        starred = []
        network_only = True
        _current_net_fp = "wifi-home-123"

        def apply_live_starred(self, *a, **kw):
            pass

        def render_data(self):
            pass

    app = Bare()
    app.add_result_row("Frankfurt", "Castle", "Germany", "wireguard", 443, "SUCCESS", 8.0, 95.0, 0.0)
    assert app.results[0]["net_fp"] == "wifi-home-123"
    assert len(app.visible_results()) == 1


def test_three_tab_sorting_keeps_missing_last_and_speed_highest_first():
    rows = [
        {"id": 0, "city": "Slow", "node": "a", "country": "X", "proto": "tcp", "port": 443,
         "status": "SUCCESS", "duration": 10.0, "ping": 200.0, "loss": 10.0, "speed_mbps": 5.0},
        {"id": 1, "city": "NoneRow", "node": "b", "country": "X", "proto": "tcp", "port": 80,
         "status": "FAILURE", "duration": 0.0, "ping": None, "loss": None, "speed_mbps": None},
        {"id": 2, "city": "Fast", "node": "c", "country": "X", "proto": "udp", "port": 53,
         "status": "SUCCESS", "duration": 5.0, "ping": 60.0, "loss": 0.0, "speed_mbps": 42.0},
    ]

    # Speed opens descending (fastest Mbps first), and missing stays last in BOTH directions!
    col, desc = views._cycle_sort_state(None, False, "speed")
    assert (col, desc) == ("speed", True)
    ordered = views._sort_missing_last(rows, col, main.App.SORT_KEYS[col], desc)
    assert [r["city"] for r in ordered] == ["Fast", "Slow", "NoneRow"]

    col, desc = views._cycle_sort_state(col, desc, "speed")
    assert (col, desc) == ("speed", False)
    ordered = views._sort_missing_last(rows, col, main.App.SORT_KEYS[col], desc)
    assert [r["city"] for r in ordered] == ["Slow", "Fast", "NoneRow"]

    # Ping opens ascending, and descending STILL keeps NoneRow at the bottom.
    col, desc = views._cycle_sort_state(None, False, "ping")
    col, desc = views._cycle_sort_state(col, desc, "ping")
    assert (col, desc) == ("ping", True)
    ordered = views._sort_missing_last(rows, col, main.App.SORT_KEYS[col], desc)
    assert [r["city"] for r in ordered] == ["Slow", "Fast", "NoneRow"]


def test_starred_columns_include_loss_and_compact_tested():
    cols = [k for k, *_ in main.App.STARRED_COLUMNS]
    assert cols[:5] == ["#0", "country", "route", "status", "ping"]
    assert "loss" in cols
    assert views._format_tested_display("2025-04-03 14:22:59") == "04-03 14:22"
    today_ts = views.datetime.date.today().strftime("%Y-%m-%d") + " 09:15:42"
    assert "09:15" in views._format_tested_display(today_ts) and ":42" not in views._format_tested_display(today_ts)


def test_switch_faster_route_skips_active_route(monkeypatch):
    started = []

    class Stub:
        switch_faster_route = main.App.switch_faster_route
        worker = type("W", (), {"running": False})()
        _active_route = {"city": "Slow", "node": "s1", "country": "US", "proto": "udp", "port": 53}
        results = [
            {"id": 0, "city": "Slow", "node": "s1", "country": "US", "proto": "udp", "port": 53,
             "status": "SUCCESS", "duration": 6.0, "ping": 80.0, "loss": 0.0, "speed_mbps": 4.0},
            {"id": 1, "city": "Fast", "node": "f1", "country": "DE", "proto": "wireguard", "port": 443,
             "status": "SUCCESS", "duration": 7.0, "ping": 95.0, "loss": 0.0, "speed_mbps": 55.0},
        ]

        def visible_results(self):
            return self.results

        def start_job(self, routes=None, force_stop_on_success=None, overrides=None):
            started.append((routes, force_stop_on_success))

        def start_quick_find(self):
            started.append(("quick_find",))

        def toast(self, *a, **kw):
            pass

    Stub().switch_faster_route()
    assert len(started) == 1
    routes, stop_ok = started[0]
    assert stop_ok is True
    assert [r["city"] for r in routes] == ["Fast"]



