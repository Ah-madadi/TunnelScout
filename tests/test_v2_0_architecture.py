"""Architecture & low-end optimization tests for v2.0 modular split (update_ops & starred_ops)."""

import inspect
import re

import config_ops
import i18n
import connection_ops
import live_ops
import job_ops
import main
import protocol_ops
import results_ops
import scope_ops
import starred_ops
import update_ops
import views
import window_ops

from test_starred_view_ui import needs_display


def test_extracted_ops_modules_have_no_host_global_and_no_frozen_theme():
    for mod in (update_ops, starred_ops, config_ops, connection_ops, window_ops,
                protocol_ops, live_ops, scope_ops, results_ops, job_ops):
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


def test_add_result_row_lists_each_route_once():
    class Bare:
        add_result_row = main.App.add_result_row
        visible_results = main.App.visible_results
        results = []
        starred = []

        def apply_live_starred(self, *a, **kw):
            pass

        def render_data(self):
            pass

    app = Bare()
    app.add_result_row("Frankfurt", "Castle", "Germany", "wireguard", 443, "SUCCESS", 8.0, 95.0, 0.0)
    app.add_result_row("Frankfurt", "Castle", "Germany", "wireguard", 443, "SUCCESS", 8.0, 90.0, 0.0)
    assert len(app.results) == 1, "the same route twice is one row"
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

# ---------------------------------------------------------------------------
# protocol_ops: the priority list and the port summary
# ---------------------------------------------------------------------------

class OrderStub:
    move = main.App.move
    update_summary = main.App.update_summary

    def __init__(self, order):
        self.priority_order = list(order)
        self.port_vars = {}
        self.port_buttons = {}
        self.refreshes = 0

    def refresh_protocol_list(self):
        # the forwarder would hit protocol_ops; count instead of rebuilding widgets
        self.refreshes += 1


def test_move_swaps_within_the_list():
    app = OrderStub(["ikev2", "tcp", "udp", "stealth"])
    protocol_ops.move(app, "tcp", -1)
    assert app.priority_order == ["tcp", "ikev2", "udp", "stealth"]
    assert app.refreshes == 1, "a real move must rebuild the rows"


def test_move_off_either_end_is_a_no_op():
    app = OrderStub(["ikev2", "tcp", "udp"])
    protocol_ops.move(app, "ikev2", -1)      # already first
    protocol_ops.move(app, "udp", 1)         # already last
    assert app.priority_order == ["ikev2", "tcp", "udp"]
    assert app.refreshes == 0, "nothing moved, so nothing to rebuild"


def test_move_ignores_an_unknown_protocol():
    app = OrderStub(["ikev2", "tcp"])
    try:
        protocol_ops.move(app, "wireguard", 1)
    except ValueError:
        pass                                  # list.index raises; either is acceptable
    assert app.priority_order == ["ikev2", "tcp"]
    assert app.refreshes == 0


class SummaryStub:
    update_summary = main.App.update_summary

    def __init__(self, ports):
        self.port_vars = {"tcp": ports}
        self.port_buttons = {"tcp": self.Btn()}

    class Btn:
        def __init__(self):
            self.text = None
            self.colour = None

        def configure(self, **kw):
            self.text = kw.get("text", self.text)
            self.colour = kw.get("text_color", self.colour)


def _flag(value):
    return type("V", (), {"get": lambda self: value})()


def test_update_summary_says_none_when_nothing_is_ticked():
    i18n.set_language("en")
    app = SummaryStub({"500": _flag(False), "4500": _flag(False), "443": _flag(False)})
    protocol_ops.update_summary(app, main, "tcp")
    btn = app.port_buttons["tcp"]
    assert btn.text == i18n.t("ports_none")
    assert btn.colour == main.WARN, "an empty port set is a warning, not a value"


def test_update_summary_lists_at_most_two_ports_by_name():
    i18n.set_language("en")
    app = SummaryStub({"500": _flag(True), "4500": _flag(False), "443": _flag(False)})
    protocol_ops.update_summary(app, main, "tcp")
    assert app.port_buttons["tcp"].text == "500"
    assert app.port_buttons["tcp"].colour == main.TEXT_2

    app = SummaryStub({"500": _flag(True), "4500": _flag(True), "443": _flag(False)})
    protocol_ops.update_summary(app, main, "tcp")
    assert app.port_buttons["tcp"].text == "500, 4500"


def test_update_summary_counts_a_partial_selection():
    i18n.set_language("en")
    app = SummaryStub({"500": _flag(True), "4500": _flag(True), "443": _flag(True),
                       "80": _flag(False), "53": _flag(False)})
    protocol_ops.update_summary(app, main, "tcp")
    assert app.port_buttons["tcp"].text == "3 of 5"


def test_update_summary_says_all_only_above_two_ports():
    i18n.set_language("en")
    app = SummaryStub({"500": _flag(True), "4500": _flag(True), "443": _flag(True)})
    protocol_ops.update_summary(app, main, "tcp")
    assert app.port_buttons["tcp"].text == "all 3"

    # Two ports, both on: naming them reads better than "all 2", and the rule says total > 2.
    app = SummaryStub({"500": _flag(True), "4500": _flag(True)})
    protocol_ops.update_summary(app, main, "tcp")
    assert app.port_buttons["tcp"].text == "500, 4500"


def test_update_summary_survives_a_protocol_with_no_button_yet():
    app = SummaryStub({"500": _flag(True)})
    app.port_buttons = {}
    protocol_ops.update_summary(app, main, "tcp")     # must not raise


# ---------------------------------------------------------------------------
# config_ops: profiles
# ---------------------------------------------------------------------------

class ProfileStub:
    save_profile = main.App.save_profile
    load_profile = main.App.load_profile
    delete_profile = main.App.delete_profile
    export_profile = main.App.export_profile
    import_profile = main.App.import_profile
    import_starred = main.App.import_starred

    def __init__(self):
        self.saved_profiles = {}
        self.config_data = {"saved_profiles": self.saved_profiles}
        self.starred = []
        self.current_profile_name = "Manual"
        self.applied = []
        self.refreshed = []
        self.toasts = []
        self.logs = []
        self.combo = self.Combo()
        self.combo_profiles = self.combo

    class Combo:
        def __init__(self):
            self.values = []
            self.value = ""

        def configure(self, **kw):
            self.values = kw.get("values", self.values)

        def set(self, v):
            self.value = v

        def get(self):
            return self.value

    def gather_config_data(self):
        return {"parallel_workers": 2, "profile": self.current_profile_name}

    def save_all_config(self):
        return True

    def apply_config_to_ui(self, settings):
        self.applied.append(settings)

    def set_profile_placeholder(self):
        pass

    def update_scope_preview(self):
        pass

    def _refresh_view(self, tab):
        self.refreshed.append(tab)

    def log_message(self, msg, tag="INFO"):
        self.logs.append((msg, tag))

    def toast(self, msg, kind="info", ms=4000):
        self.toasts.append((msg, kind))


def test_save_profile_stores_and_selects_it():
    i18n.set_language("en")
    app = ProfileStub()
    config_ops.save_profile(app, main, "Home")
    assert app.saved_profiles["Home"]["parallel_workers"] == 2
    assert app.config_data["saved_profiles"] is app.saved_profiles
    assert app.combo.value == "Home" and app.combo.values == ["Home"]
    assert app.current_profile_name == "Home"
    assert app.toasts and "Home" in app.toasts[0][0]


def test_load_profile_applies_the_saved_settings():
    i18n.set_language("en")
    app = ProfileStub()
    app.saved_profiles["Work"] = {"parallel_workers": 4}
    app.combo.set("Work")
    config_ops.load_profile(app, main)
    assert app.applied == [{"parallel_workers": 4}]
    assert app.current_profile_name == "Work"


def test_load_profile_ignores_an_unknown_name():
    app = ProfileStub()
    app.combo.set("Nope")
    config_ops.load_profile(app, main)
    assert app.applied == []


def test_delete_profile_asks_first_and_respects_no(monkeypatch):
    i18n.set_language("en")
    app = ProfileStub()
    app.saved_profiles["Old"] = {}
    app.combo.set("Old")
    monkeypatch.setattr(main, "ask_yes_no", lambda *a, **k: False)
    config_ops.delete_profile(app, main)
    assert "Old" in app.saved_profiles, "declining the question must keep the profile"


def test_delete_profile_removes_it_on_yes(monkeypatch):
    i18n.set_language("en")
    saved = []
    app = ProfileStub()
    app.saved_profiles["Old"] = {}
    app.combo.set("Old")
    monkeypatch.setattr(main, "ask_yes_no", lambda *a, **k: True)
    monkeypatch.setattr(main.ConfigManager, "save_config",
                        staticmethod(lambda data: saved.append(data)))
    config_ops.delete_profile(app, main)
    assert "Old" not in app.saved_profiles
    assert app.current_profile_name == "Manual"
    assert saved, "the removal must reach disk"


def test_export_profile_strips_personal_data_and_saves_json(monkeypatch, tmp_path):
    import json

    i18n.set_language("en")
    out = tmp_path / "irancell.json"
    app = ProfileStub()
    app.saved_profiles["Irancell"] = {
        "timeout": "20",
        "selected": ["Vienna|Couch of Freud"],
        "parallel_workers": 99,
        "priority_order": ["UDP", "WStunnel"],
        "protocols": {"UDP": {"enabled": True, "ports": {"80": True}}},
        "random_cities": True,
        "client_favourites": ["SecretHomeServer"],
        "starred_routes": [{"city": "Vienna", "node": "Couch of Freud"}],
        "show_favourites": True,
        "filter_favourites": True,
        "cli_path": "C:\\Users\\secret\\windscribe-cli.exe",
        "client_id": "secret-id-123",
        "minimize_to_tray": True,
    }
    app.combo.set("Irancell")
    monkeypatch.setattr(main.filedialog, "asksaveasfilename", lambda **kw: str(out))
    app.export_profile()

    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["tunnelscout_profile"] == 1
    assert data["name"] == "Irancell"
    settings = data["settings"]
    assert settings["timeout"] == "20"
    assert settings["parallel_workers"] == 4
    assert settings["selected"] == ["Vienna|Couch of Freud"]
    assert settings["protocols"]["UDP"]["ports"]["80"] is True
    for forbidden in ("client_favourites", "starred_routes", "show_favourites",
                      "filter_favourites", "cli_path", "client_id", "minimize_to_tray"):
        assert forbidden not in settings
    assert app.toasts and app.toasts[-1][1] == "success"


def test_import_profile_deduplicates_name_strips_unsafe_and_applies(monkeypatch, tmp_path):
    import json

    i18n.set_language("en")
    src = tmp_path / "mci-preset.json"
    src.write_text(json.dumps({
        "tunnelscout_profile": 1,
        "name": "MCI",
        "settings": {
            "timeout": "18",
            "quality_check": True,
            "priority_order": ["WStunnel", "IKEv2"],
            "client_favourites": ["ShouldBeStripped"],
            "cli_path": "/secret/path",
        },
    }), encoding="utf-8")

    app = ProfileStub()
    app.saved_profiles["MCI"] = {"timeout": "25"}
    monkeypatch.setattr(main.filedialog, "askopenfilename", lambda **kw: str(src))
    app.import_profile()

    assert "MCI (2)" in app.saved_profiles
    imported = app.saved_profiles["MCI (2)"]
    assert imported["timeout"] == "18"
    assert imported["quality_check"] is True
    assert "client_favourites" not in imported
    assert "cli_path" not in imported
    assert app.applied == [imported]
    assert app.current_profile_name == "MCI (2)"
    assert app.combo.value == "MCI (2)"
    assert app.toasts and app.toasts[-1][1] == "success"


def test_import_profile_rejects_empty_or_invalid_json(monkeypatch, tmp_path):
    i18n.set_language("en")
    bad = tmp_path / "bad.json"
    bad.write_text('{"unrelated": 1}', encoding="utf-8")
    app = ProfileStub()
    monkeypatch.setattr(main.filedialog, "askopenfilename", lambda **kw: str(bad))
    app.import_profile()
    assert app.saved_profiles == {}
    assert app.applied == []
    assert app.toasts and app.toasts[-1][1] == "error"


def test_export_profile_optionally_includes_starred_routes(monkeypatch, tmp_path):
    import json

    i18n.set_language("en")
    app = ProfileStub()
    app.starred = [{"city": "Vienna", "node": "Couch of Freud", "country": "Austria",
                    "proto": "ikev2", "port": 500, "is_free": False}]
    out_yes = tmp_path / "with-stars.json"
    monkeypatch.setattr(main, "ask_yes_no", lambda *a, **k: True)
    monkeypatch.setattr(main.filedialog, "asksaveasfilename", lambda **kw: str(out_yes))
    app.export_profile()
    yes_data = json.loads(out_yes.read_text(encoding="utf-8"))
    assert len(yes_data.get("starred_routes") or []) == 1

    out_no = tmp_path / "no-stars.json"
    monkeypatch.setattr(main, "ask_yes_no", lambda *a, **k: False)
    monkeypatch.setattr(main.filedialog, "asksaveasfilename", lambda **kw: str(out_no))
    app.export_profile()
    no_data = json.loads(out_no.read_text(encoding="utf-8"))
    assert "starred_routes" not in no_data


def test_cross_format_preset_and_starred_imports_do_not_confuse_users(monkeypatch, tmp_path):
    import json

    i18n.set_language("en")
    # 1) Preset containing both settings and starred_routes loaded via Profile -> Load
    bundled = tmp_path / "irancell-bundle.json"
    bundled.write_text(json.dumps({
        "tunnelscout_profile": 1,
        "name": "Irancell",
        "settings": {"timeout": "19", "priority_order": ["UDP", "IKEv2"]},
        "starred_routes": [{"city": "Tirana", "node": "Besa", "country": "Albania",
                            "proto": "wstunnel", "port": 443}],
    }), encoding="utf-8")
    app = ProfileStub()
    monkeypatch.setattr(main.filedialog, "askopenfilename", lambda **kw: str(bundled))
    app.import_profile()
    assert "Irancell" in app.saved_profiles
    assert len(app.starred) == 1 and app.starred[0]["city"] == "Tirana"

    # 2) Bare starred-routes.json accidentally opened via Profile -> Load still adds stars cleanly
    starred_only = tmp_path / "starred-only.json"
    starred_only.write_text(json.dumps({
        "starred_routes": [{"city": "Miami", "node": "Vice", "country": "US East",
                            "proto": "ikev2", "port": 500}],
    }), encoding="utf-8")
    monkeypatch.setattr(main.filedialog, "askopenfilename", lambda **kw: str(starred_only))
    app.import_profile()
    assert len(app.starred) == 2

    # 3) Preset-only JSON accidentally opened via ★ Starred -> Import loads the preset cleanly
    preset_only = tmp_path / "mci-only.json"
    preset_only.write_text(json.dumps({
        "tunnelscout_profile": 1,
        "name": "MCI",
        "settings": {"timeout": "22"},
    }), encoding="utf-8")
    monkeypatch.setattr(main.filedialog, "askopenfilename", lambda **kw: str(preset_only))
    app.import_starred()
    assert "MCI" in app.saved_profiles


# ---------------------------------------------------------------------------
# connection_ops
# ---------------------------------------------------------------------------

class WatchdogStub:
    on_watchdog_toggle = main.App.on_watchdog_toggle
    disconnect_finished = main.App.disconnect_finished

    def __init__(self, switch=None, connected=None, route=None):
        self.sw_watchdog = None if switch is None else type("S", (), {"get": lambda s: switch})()
        self.connected_to = connected
        self._active_route = route
        self.armed = []
        self.disarmed = 0
        self.running_flags = []
        self.toasts = []

    def _disarm_watchdog(self):
        self.disarmed += 1

    def _arm_watchdog(self, route):
        self.armed.append(route)

    def set_running_ui(self, flag, stoppable=False):
        self.running_flags.append(flag)

    def set_connected(self, text):
        self.connected_to = text

    def toast(self, msg, kind="info", ms=4000):
        self.toasts.append((msg, kind))


def test_toggling_the_watchdog_off_disarms_it():
    i18n.set_language("en")
    app = WatchdogStub(switch=False, connected="Berlin")
    connection_ops.on_watchdog_toggle(app)
    assert app.disarmed == 1 and app.armed == []


def test_a_missing_switch_disarms_rather_than_crashes():
    app = WatchdogStub(switch=None)
    connection_ops.on_watchdog_toggle(app)
    assert app.disarmed == 1


def test_toggling_on_arms_only_when_already_connected():
    route = {"city": "Berlin", "proto": "tcp", "port": 443}
    app = WatchdogStub(switch=True, connected="Berlin", route=route)
    connection_ops.on_watchdog_toggle(app)
    assert app.armed == [route]

    # Switched on while disconnected: nothing to watch yet, so nothing is armed.
    idle = WatchdogStub(switch=True, connected=None, route=None)
    connection_ops.on_watchdog_toggle(idle)
    assert idle.armed == [] and idle.disarmed == 0


def test_disconnect_finished_clears_the_active_route():
    i18n.set_language("en")
    app = WatchdogStub(connected="Berlin", route={"city": "Berlin"})
    connection_ops.disconnect_finished(app, main, True)
    assert app.running_flags == [False]
    assert app._active_route is None
    assert app.connected_to is None
    assert app.toasts == [(i18n.t("disconnected"), "info")]


def test_disconnect_failure_is_reported_and_keeps_the_route():
    i18n.set_language("en")
    route = {"city": "Berlin"}
    app = WatchdogStub(connected="Berlin", route=route)
    connection_ops.disconnect_finished(app, main, False)
    assert app._active_route is route, "a failed disconnect is still connected"
    assert app.connected_to == "Berlin"
    assert app.toasts == [(i18n.t("could_not_disconnect"), "error")]


# ---------------------------------------------------------------------------
# window_ops: shortcuts are dispatched by keycode, not by character
# ---------------------------------------------------------------------------

class ShortcutStub:
    _on_shortcut = main.App._on_shortcut
    SHORTCUT_KEYS = main.App.SHORTCUT_KEYS

    def __init__(self):
        self.calls = []
        self.widget = type("W", (), {"winfo_toplevel": lambda s: self})()

    def focus_get(self):
        return None

    def export_csv(self):
        self.calls.append("export")

    def ask_profile_name(self):
        self.calls.append("save")

    def open_location_picker(self):
        self.calls.append("locations")

    def toggle_sidebar(self):
        self.calls.append("sidebar")

    def set_view(self, name):
        self.calls.append(("view", name))

    entry_search = type("E", (), {"focus_set": lambda s: None})()


def _event(keycode, ctrl=True, char="", widget=None):
    return type("E", (), {
        "keycode": keycode, "state": 0x4 if ctrl else 0, "char": char,
        "widget": widget,
    })()


def test_shortcuts_are_dispatched_by_keycode_whatever_the_layout():
    """Tk resolves <Control-b> against the keyboard layout; a Persian layout would miss it."""
    for char in ("b", "\u0628", "\u0438", ""):
        app = ShortcutStub()
        app._on_shortcut(_event(66, char=char, widget=app.widget))
        assert app.calls == ["sidebar"], f"keycode 66 should be sidebar regardless of {char!r}"


def test_every_shortcut_key_reaches_its_handler():
    expected = {69: "export", 83: "save", 76: "locations", 66: "sidebar"}
    for keycode, action in expected.items():
        app = ShortcutStub()
        app._on_shortcut(_event(keycode, widget=app.widget))
        assert app.calls == [action], (keycode, action)


def test_a_shortcut_without_ctrl_is_ignored():
    app = ShortcutStub()
    app._on_shortcut(_event(66, ctrl=False, widget=app.widget))
    assert app.calls == []


def test_an_unbound_keycode_is_ignored():
    app = ShortcutStub()
    app._on_shortcut(_event(90, widget=app.widget))
    assert app.calls == []


def test_find_is_left_alone_while_typing():
    """Ctrl+F in the search box belongs to the entry, not to the table."""
    class Entry:
        def winfo_toplevel(self):
            return None

    app = ShortcutStub()
    entry = Entry()
    app._on_shortcut(_event(70, widget=entry))
    assert app.calls == []


# ---------------------------------------------------------------------------
# Best routes: the column headings are clickable
# ---------------------------------------------------------------------------

@needs_display
def test_best_route_headings_carry_sort_commands(real_app):
    """A heading is clickable only if it was given a command when the tree was built."""
    for key, _text, _width, _sortable in main.App.BEST_COLUMNS:
        command = real_app.best_tree.heading(real_app.tree_key(key), "command")
        assert command, f"the {key!r} heading has no click handler"


@needs_display
def test_clicking_a_best_heading_cycles_ascending_descending_smart_rank(real_app):
    saved = (real_app.__dict__.get("best_sort_col"), real_app.__dict__.get("best_sort_desc"))
    try:
        real_app.best_sort_col, real_app.best_sort_desc = None, False
        real_app.on_best_sort("country")
        assert (real_app.best_sort_col, real_app.best_sort_desc) == ("country", False)
        real_app.on_best_sort("country")
        assert (real_app.best_sort_col, real_app.best_sort_desc) == ("country", True)
        real_app.on_best_sort("country")
        assert (real_app.best_sort_col, real_app.best_sort_desc) == (None, False), \
            "the third click restores Smart Rank order"
    finally:
        real_app.best_sort_col, real_app.best_sort_desc = saved
def test_log_message_caps_widget_lines_while_preserving_disk_log(tmp_path):
    deletes = []
    inserted = []

    class FakeLogBox:
        def configure(self, **kw):
            pass

        def insert(self, idx, text, tag=None):
            inserted.append((idx, text, tag))

        def delete(self, start_idx, end_idx):
            deletes.append((start_idx, end_idx))

        def see(self, idx):
            pass

    disk_path = tmp_path / "full.log"

    class Stub:
        MAX_LOG_LINES = 5
        LOG_TRIM_BATCH = 2
        log_message = main.App.log_message
        clear_logs = main.App.clear_logs

        def __init__(self):
            self.log_box = FakeLogBox()
            self.log_file = open(disk_path, "w", encoding="utf-8")
            self._log_line_count = 0

    app = Stub()
    try:
        for i in range(8):
            app.log_message(f"line-{i}", "INFO")
        assert deletes == [("1.0", "3.0")]
        assert app._log_line_count == 6
    finally:
        app.log_file.close()

    disk_lines = disk_path.read_text(encoding="utf-8").splitlines()
    assert len(disk_lines) == 8
    assert "line-0" in disk_lines[0] and "line-7" in disk_lines[-1]

    app.clear_logs()
    assert app._log_line_count == 0


def test_job_finished_updates_active_route_for_subsequent_faster_switch():
    armed = []

    class Btn:
        def __init__(self):
            self.state = None

        def configure(self, **kw):
            if "state" in kw:
                self.state = kw["state"]

        def grid(self):
            pass

        def grid_remove(self):
            pass

    class DummyWorker:
        stop_event = type("E", (), {"is_set": staticmethod(lambda: False)})()

    class Stub:
        job_finished = main.App.job_finished
        set_running_ui = main.App.set_running_ui

        def __init__(self):
            self.worker = DummyWorker()
            self.run = {}
            self.results = [
                {"id": 0, "city": "Frankfurt", "node": "Castle", "country": "Germany",
                 "proto": "wireguard", "port": 443, "status": "SUCCESS", "duration": 6.0,
                 "ping": 80.0, "loss": 0.0}
            ]
            self._active_route = None
            self.btn_start = Btn()
            self.btn_stop = Btn()
            self.btn_disconnect = Btn()
            self.btn_connect_best = Btn()
            self.btn_next_faster = Btn()

        def title(self, *_a):
            pass

        def on_tunnel_connected(self):
            pass

        def render_header(self):
            pass

        def render_data(self):
            pass

        def update_scope_preview(self):
            pass

        def sync_starred_pings(self):
            pass

        def set_connected(self, text):
            self.connected_to = text

        def _arm_watchdog(self, route):
            armed.append(route["city"])

        def log_message(self, *_a):
            pass

        def toast(self, *_a, **_kw):
            pass

        def refresh_locations_quietly(self):
            pass

        def bell(self):
            pass

    app = Stub()
    app.set_running_ui(True)
    assert app.btn_next_faster.state == "disabled"
    app.job_finished("Frankfurt – Castle · wireguard:443", 1, 0)
    assert app.btn_next_faster.state == "normal"
    assert app._active_route is not None and app._active_route["city"] == "Frankfurt"
    assert armed == ["Frankfurt"]



# ---------------------------------------------------------------------------
# scope_ops: the scope summary, the pending count and the picker result
# ---------------------------------------------------------------------------

LOCS = [
    {"country": "Germany", "city": "Berlin", "location": "Castle", "continent": "Europe",
     "is_free": False},
    {"country": "Germany", "city": "Frankfurt", "location": "Tower", "continent": "Europe",
     "is_free": False},
    {"country": "France", "city": "Paris", "location": "Metro", "continent": "Europe",
     "is_free": False},
    {"country": "Thailand", "city": "Bangkok", "location": "Lumphini", "continent": "Asia",
     "is_free": True},
]


class ScopeStub:
    scope_locations = main.App.scope_locations
    scope_summary = main.App.scope_summary
    # staticmethod on the way in too: rebinding a bare function would pass self and shift the args
    servers_in = staticmethod(main.App.servers_in)
    pending_test_count = main.App.pending_test_count
    test_count = main.App.test_count
    on_locations_chosen = main.App.on_locations_chosen

    def __init__(self, selected=(), resume=False, plane=None):
        self.locations = list(LOCS)
        self.selected_keys = set(selected)
        self.all_keys = {main.loc_key(l) for l in self.locations}
        self.filter_favourites = False
        self.client_favs = set()
        self.starred = []
        self.sw_resume = type("S", (), {"get": lambda s: resume})()
        self.sw_sidebar_fav = type("S", (), {"get": lambda s: False})()
        self._plane = plane or {"tcp": [443, 80]}
        self.toasts = []
        self.saved = 0
        self.previews = []
        self.worker = None

    def get_plan(self):
        return self._plane

    def starred_keys(self):
        return set()

    def toast(self, msg, kind="info", ms=4000):
        self.toasts.append((msg, kind))

    def save_all_config(self):
        self.saved += 1

    def update_scope_preview(self, user_change=False):
        self.previews.append(user_change)


def test_scope_summary_names_all_servers_when_nothing_is_selected():
    i18n.set_language("en")
    app = ScopeStub()
    title, sub = scope_ops.scope_summary(app, main)
    assert title == i18n.t("all_servers")
    assert sub == i18n.t("servers_in", n="4", c="3")


def test_scope_summary_names_a_whole_continent():
    i18n.set_language("en")
    europe = {main.loc_key(l) for l in LOCS if l["continent"] == "Europe"}
    app = ScopeStub(selected=europe)
    title, sub = scope_ops.scope_summary(app, main)
    assert title == i18n.region_name("Europe")
    assert sub == i18n.t("servers_in", n="3", c="2"), sub


def test_scope_summary_names_cities_when_only_part_of_a_country_is_picked():
    i18n.set_language("en")
    berlin = {main.loc_key(l) for l in LOCS if l["city"] == "Berlin"}
    app = ScopeStub(selected=berlin)
    title, _sub = scope_ops.scope_summary(app, main)
    assert title == "Berlin"


def test_a_whole_country_is_named_rather_than_its_cities():
    i18n.set_language("en")
    germany = {main.loc_key(l) for l in LOCS if l["country"] == "Germany"}
    app = ScopeStub(selected=germany)
    title, _sub = scope_ops.scope_summary(app, main)
    assert title == "Germany"


def test_more_than_two_groups_are_truncated_with_a_count():
    i18n.set_language("en")
    mixed = {main.loc_key(l) for l in LOCS if l["city"] in ("Berlin", "Paris", "Bangkok")}
    app = ScopeStub(selected=mixed)
    title, _sub = scope_ops.scope_summary(app, main)
    assert title.endswith(i18n.t("more", n="1")), title


def test_pending_count_is_the_full_scope_when_skip_tested_is_off():
    app = ScopeStub(resume=False)
    assert scope_ops.test_count(app) == 8
    assert scope_ops.pending_test_count(app) == 8


class FakeDB:
    def __init__(self, tested):
        self._tested = tested

    def tested_route_keys(self, net_fp=None):
        return self._tested


def test_pending_count_skips_the_routes_already_tested():
    app = ScopeStub(resume=True, plane={"tcp": [443]})
    # Bangkok 443 is the only route already recorded, so three of four remain.
    app.db = FakeDB({("Lumphini", "Bangkok", "Thailand", "tcp", 443)})
    assert scope_ops.pending_test_count(app) == 3
    assert scope_ops.test_count(app) == 4, "the unskipped scope is still four"


def test_pending_count_falls_back_when_the_db_has_no_index():
    class Old:
        pass

    app = ScopeStub(resume=True, plane={"tcp": [443]})
    app.db = Old()
    assert scope_ops.pending_test_count(app) == 4


def test_pending_count_survives_a_db_that_raises():
    class Broken:
        def tested_route_keys(self, net_fp=None):
            raise RuntimeError("no such table")

    app = ScopeStub(resume=True, plane={"tcp": [443]})
    app.db = Broken()
    assert scope_ops.pending_test_count(app) == 4


def test_an_empty_selection_is_rejected_not_treated_as_everything():
    i18n.set_language("en")
    app = ScopeStub()
    scope_ops.on_locations_chosen(app, main, set())
    assert app.selected_keys == set()
    assert app.toasts and app.toasts[0][0] == i18n.t("picker_needs_one")
    assert app.saved == 0, "a refused selection must not be written to disk"


def test_keys_that_match_nothing_are_rejected_too():
    app = ScopeStub()
    scope_ops.on_locations_chosen(app, main, {"Nowhere|Nothing|None"})
    assert app.toasts, "an unmatched key set is the same as an empty one"
    assert app.saved == 0


def test_choosing_everything_collapses_to_the_empty_selection():
    app = ScopeStub()
    scope_ops.on_locations_chosen(app, main, set(app.all_keys))
    assert app.selected_keys == set(), "all keys are stored as 'no filter', not as a list"
    assert app.saved == 1
    assert app.previews == [True]


def test_a_partial_selection_is_stored_as_given():
    app = ScopeStub()
    keys = {main.loc_key(LOCS[0]), main.loc_key(LOCS[3])}
    scope_ops.on_locations_chosen(app, main, keys)
    assert app.selected_keys == keys
    assert app.saved == 1


# ---------------------------------------------------------------------------
# job_ops: the plan, the clamped settings and the Stop path
# ---------------------------------------------------------------------------

class Flag:
    def __init__(self, on):
        self.on = on

    def get(self):
        return self.on


class Entry:
    def __init__(self, text="", on=None):
        self.text = text

    def get(self):
        return self.text

    def configure(self, **kw):
        self.kw = kw

    def focus_set(self):
        self.focused = True


class Widget:
    def __init__(self):
        self.grid_on = None
        self.state = None
        self.text = None

    def grid(self):
        self.grid_on = True

    def grid_remove(self):
        self.grid_on = False

    def configure(self, **kw):
        if "state" in kw:
            self.state = kw["state"]
        if "text" in kw:
            self.text = kw["text"]


class PlanStub:
    get_plan = main.App.get_plan
    read_number = main.App.read_number
    read_run_settings = main.App.read_run_settings
    flag_invalid = main.App.flag_invalid

    def __init__(self):
        self.priority_order = ["ikev2", "tcp", "udp", "stealth"]
        self.protocol_vars = {p: Flag(True) for p in self.priority_order}
        self.port_vars = {
            "ikev2": {500: Flag(True), 4500: Flag(True)},
            "tcp": {443: Flag(True)},
            "udp": {53: Flag(True)},
            "stealth": {443: Flag(True)},
        }
        self.entry_timeout = Entry("25")
        self.entry_settle = Entry("2")
        self.entry_ping_count = Entry("5")
        self.sidebar_open = True
        self.toasts = []
        self.timing_opened = 0
        self.sidebar_toggles = 0

    def toast(self, msg, kind="info", ms=4000):
        self.toasts.append((msg, kind))

    def toggle_sidebar(self):
        self.sidebar_toggles += 1
        self.sidebar_open = not self.sidebar_open

    def toggle_timing(self, force_open=None):
        self.timing_opened += 1


def test_get_plan_keeps_the_priority_order():
    app = PlanStub()
    plan = job_ops.get_plan(app)
    assert list(plan) == ["ikev2", "tcp", "udp", "stealth"]
    assert plan["ikev2"] == [500, 4500]


def test_a_disabled_protocol_is_left_out():
    app = PlanStub()
    app.protocol_vars["tcp"] = Flag(False)
    assert "tcp" not in job_ops.get_plan(app)


def test_a_protocol_with_no_ports_ticked_is_left_out():
    app = PlanStub()
    app.port_vars["udp"] = {53: Flag(False), 123: Flag(False)}
    plan = job_ops.get_plan(app)
    assert "udp" not in plan, "an empty port list contributes nothing to a run"
    assert list(plan) == ["ikev2", "tcp", "stealth"], "the others keep their places"


def test_no_plan_at_all_is_an_empty_dict():
    app = PlanStub()
    for p in app.protocol_vars:
        app.protocol_vars[p] = Flag(False)
    assert job_ops.get_plan(app) == {}


def test_read_number_accepts_the_boundaries():
    app = PlanStub()
    assert job_ops.read_number(app, main, Entry("3"), "name_timeout", 3, 300) == 3
    assert job_ops.read_number(app, main, Entry("300"), "name_timeout", 3, 300) == 300
    assert job_ops.read_number(app, main, Entry("0"), "name_settle", 0, 60) == 0
    assert not app.toasts


def test_read_number_rejects_out_of_range_with_a_message():
    i18n.set_language("en")
    app = PlanStub()
    for bad in ("2", "301", "-5"):
        assert job_ops.read_number(app, main, Entry(bad), "name_timeout", 3, 300) is None
    assert len(app.toasts) == 3
    assert app.toasts[0][1] == "error"
    assert i18n.t("name_timeout") in app.toasts[0][0]


def test_read_number_rejects_a_non_integer():
    app = PlanStub()
    for bad in ("", "  ", "abc", "2.5", "1e3"):
        assert job_ops.read_number(app, main, Entry(bad), "name_pings", 1, 20) is None
    assert app.toasts, "every rejected field is flagged"


def test_flag_invalid_opens_the_drawer_and_points_at_the_field():
    app = PlanStub()
    app.sidebar_open = False
    widget = Entry("x")
    job_ops.flag_invalid(app, main, widget, "nope")
    assert app.sidebar_open is True, "the drawer must be open for the field to be visible"
    assert app.timing_opened == 1, "and the timing block expanded"
    assert widget.kw["border_color"] == main.BAD
    assert getattr(widget, "focused", False)
    assert app.toasts == [("nope", "error")]


def test_flag_invalid_does_not_close_an_open_drawer():
    app = PlanStub()
    job_ops.flag_invalid(app, main, Entry("x"), "nope")
    assert app.sidebar_toggles == 0


def test_read_run_settings_returns_the_three_values():
    app = PlanStub()
    assert job_ops.read_run_settings(app) == (25, 2, 5)


def test_read_run_settings_stops_at_the_first_bad_field():
    app = PlanStub()
    app.entry_settle = Entry("999")
    assert job_ops.read_run_settings(app) is None
    assert len(app.toasts) == 1, "only the offending field is reported"


class StopStub:
    stop_job = main.App.stop_job

    def __init__(self, running):
        self.worker = type("W", (), {"running": running, "stop": lambda s: setattr(s, "stopped", True)})()
        self.btn_stop = Widget()
        self.lbl_caption = Widget()


def test_stop_job_only_acts_while_a_run_is_going():
    i18n.set_language("en")
    idle = StopStub(running=False)
    job_ops.stop_job(idle, main)
    assert idle.btn_stop.state is None and idle.lbl_caption.text is None
    assert not getattr(idle.worker, "stopped", False)


def test_stop_job_disables_the_button_and_updates_the_caption():
    i18n.set_language("en")
    app = StopStub(running=True)
    job_ops.stop_job(app, main)
    assert app.worker.stopped is True
    assert app.btn_stop.state == "disabled"
    assert app.btn_stop.text == i18n.t("stopping")
    assert app.lbl_caption.text == i18n.t("cap_stopping").upper()


def test_shift_click_multi_column_sort_cycles_and_breaks_ties():
    specs = views._cycle_multi_sort([], "ping", add=False)
    assert specs == [("ping", False)]
    # Shift+Click second column appends it as a tie-breaker (#2).
    specs = views._cycle_multi_sort(specs, "loss", add=True)
    assert specs == [("ping", False), ("loss", False)]
    # Second and subsequent Shift+Clicks on secondary only flip its direction cleanly without disturbing #1.
    specs = views._cycle_multi_sort(specs, "loss", add=True)
    assert specs == [("ping", False), ("loss", True)]
    specs = views._cycle_multi_sort(specs, "loss", add=True)
    assert specs == [("ping", False), ("loss", False)]
    # Plain click while multi-sorting replaces with the newly clicked column.
    specs = views._cycle_multi_sort([("ping", False), ("loss", False)], "speed", add=False)
    assert specs == [("speed", True)]


@needs_display
def test_connect_column_width_fits_sort_arrow_and_shift_double_click_is_bound(real_app):
    needed = real_app.text_width("Connect  ↓2", main.sans(11, True)) + 20
    res_time_w = next(w for k, _, w, _ in main.App.RESULT_COLUMNS if k == "time")
    best_time_w = next(w for k, _, w, _ in main.App.BEST_COLUMNS if k == "time")
    assert res_time_w >= needed and best_time_w >= needed
    assert real_app.tree.bind("<Shift-Double-Button-1>")
    assert real_app.tree.bind("<Shift-Triple-Button-1>")
    assert real_app.tree.bind("<Button-1>")
    assert real_app.tree.bind("<Triple-Button-1>")

    class PlainHeadingTreeStub:
        def identify_region(self, x, y):
            return "heading"

        def identify_column(self, x):
            return "#1"

        def column(self, cid, opt):
            return "ping"

    seen = []
    evt = type("E", (), {"x": 1, "y": 5, "state": 0})()
    assert real_app._on_heading_click(evt, PlainHeadingTreeStub(), lambda c, add=False: seen.append((c, add))) == "break"
    assert seen == [("ping", False)]


@needs_display
def test_shift_click_sort_breaks_ties_in_best_and_starred_tables(real_app):
    saved_results = list(real_app.results)
    saved_starred = list(real_app.starred)
    saved_best = (real_app.__dict__.get("best_sort_col"), real_app.__dict__.get("best_sort_desc"), list(real_app.__dict__.get("best_sort_specs", [])))
    saved_st = (real_app.__dict__.get("starred_sort_col"), real_app.__dict__.get("starred_sort_desc"), list(real_app.__dict__.get("starred_sort_specs", [])))
    real_app.best_routes = lambda: [
        {"id": 1, "city": "A", "node": "n1", "country": "US", "proto": "udp", "port": 53, "ping": 200.0, "loss": 20.0, "duration": 5.0, "speed_mbps": 1.0, "status": "SUCCESS"},
        {"id": 2, "city": "B", "node": "n2", "country": "US", "proto": "tcp", "port": 443, "ping": 200.0, "loss": 0.0, "duration": 5.0, "speed_mbps": 5.0, "status": "SUCCESS"},
        {"id": 3, "city": "C", "node": "n3", "country": "DE", "proto": "wg", "port": 80, "ping": 150.0, "loss": 0.0, "duration": 5.0, "speed_mbps": 8.0, "status": "SUCCESS"},
    ]
    try:
        real_app.best_sort_col, real_app.best_sort_desc, real_app.best_sort_specs = None, False, []
        real_app.on_best_sort("ping", add=False)
        real_app.on_best_sort("loss", add=True)
        assert real_app.best_sort_specs == [("ping", False), ("loss", False)]
        assert list(real_app.best_tree.get_children()) == ["3", "2", "1"]
        ping_hdr = real_app.best_tree.heading(real_app.tree_key("ping"), "text")
        loss_hdr = real_app.best_tree.heading(real_app.tree_key("loss"), "text")
        assert "↑1" in ping_hdr and "↑2" in loss_hdr

        real_app.starred = [
            {"city": "S1", "node": "a", "country": "US", "proto": "udp", "port": 53, "status": "SUCCESS", "ping": 200, "loss": 0, "speed_mbps": 2.0, "tested_at": "2026-01-01T10:00:00"},
            {"city": "S2", "node": "b", "country": "US", "proto": "tcp", "port": 443, "status": "SUCCESS", "ping": 200, "loss": 0, "speed_mbps": 9.0, "tested_at": "2026-01-01T10:05:00"},
        ]
        real_app.starred_sort_col, real_app.starred_sort_desc, real_app.starred_sort_specs = None, False, []
        real_app.on_starred_sort("ping", add=False)
        real_app.on_starred_sort("speed", add=True)
        assert real_app.starred_sort_specs == [("ping", False), ("speed", True)]
        # Primary ping=200 tie broken by Speed descending -> index 1 ("S2", 9.0 Mbps) comes first.
        assert list(real_app.starred_tree.get_children()) == ["1", "0"]
    finally:
        if "best_routes" in real_app.__dict__:
            del real_app.__dict__["best_routes"]
        real_app.results = saved_results
        real_app.starred = saved_starred
        real_app.best_sort_col, real_app.best_sort_desc, real_app.best_sort_specs = saved_best
        real_app.starred_sort_col, real_app.starred_sort_desc, real_app.starred_sort_specs = saved_st
        real_app.render_best()
        real_app.render_starred()


@needs_display
def test_unsorted_default_uses_smart_rank_across_all_three_route_tabs(real_app):
    assert "btn_results_smart" not in real_app.__dict__
    assert "btn_best_smart" not in real_app.__dict__
    assert "btn_starred_smart" not in real_app.__dict__

    saved_results = list(real_app.results)
    saved_starred = list(real_app.starred)
    saved_res_state = (
        real_app.sort_col, real_app.sort_desc, list(real_app.sort_specs),
        real_app.entry_search.get(), real_app.result_filter,
    )
    saved_st_state = (
        real_app.starred_sort_col, real_app.starred_sort_desc, list(real_app.starred_sort_specs),
    )
    saved_best_state = (real_app.best_sort_col, real_app.best_sort_desc, list(real_app.best_sort_specs))
    try:
        real_app.entry_search.delete(0, "end")
        real_app.result_filter = "All"
        real_app.results = [
            {"id": 10, "city": "FastBadLoss", "node": "a", "country": "US", "proto": "udp", "port": 53,
             "status": "SUCCESS", "duration": 4.0, "ping": 90.0, "loss": 50.0, "speed_mbps": 1.0},
            {"id": 11, "city": "Timed", "node": "b", "country": "DE", "proto": "tcp", "port": 443,
             "status": "FAILURE", "duration": 25.0, "ping": None, "loss": None},
            {"id": 12, "city": "HealthyBest", "node": "c", "country": "US", "proto": "wg", "port": 80,
             "status": "SUCCESS", "duration": 5.0, "ping": 180.0, "loss": 0.0, "speed_mbps": 8.0},
        ]
        real_app.sort_col, real_app.sort_desc, real_app.sort_specs = None, False, []
        real_app.render_results()
        # Unsorted Results defaults to Smart Rank: tier-0 HealthyBest (12) -> degraded (10) -> failed (11).
        assert list(real_app.tree.get_children()) == ["12", "10", "11"]

        # 3rd-click cycle returns to Smart Rank automatically.
        real_app.on_sort("ping")
        assert list(real_app.tree.get_children()) == ["10", "12", "11"]
        real_app.on_sort("ping")
        real_app.on_sort("ping")
        assert real_app.sort_col is None and list(real_app.tree.get_children()) == ["12", "10", "11"]

        # Real Shift+Click heading handler appends secondary & tertiary columns in a single click.
        class HeadingTreeStub:
            def identify_region(self, x, y):
                return "heading"

            def identify_column(self, x):
                return f"#{x}"

            def column(self, cid, opt):
                return {"#1": "loss", "#2": "speed"}[cid]

        real_app.on_sort("ping")
        evt_loss = type("E", (), {"x": 1, "y": 5})()
        evt_speed = type("E", (), {"x": 2, "y": 5})()
        assert real_app._on_heading_shift_click(evt_loss, HeadingTreeStub(), real_app.on_sort) == "break"
        assert real_app.sort_specs == [("ping", False), ("loss", False)]
        assert real_app._on_heading_shift_click(evt_speed, HeadingTreeStub(), real_app.on_sort) == "break"
        assert real_app.sort_specs == [("ping", False), ("loss", False), ("speed", True)]

        real_app.starred = [
            {"city": "Untested", "node": "u", "country": "US", "proto": "udp", "port": 53},
            {"city": "Lossy", "node": "l", "country": "US", "proto": "tcp", "port": 443,
             "status": "SUCCESS", "ping": 80, "loss": 50, "speed_mbps": 1.0},
            {"city": "Clean", "node": "c", "country": "DE", "proto": "wg", "port": 80,
             "status": "SUCCESS", "ping": 150, "loss": 0, "speed_mbps": 5.0},
        ]
        real_app.starred_sort_col, real_app.starred_sort_desc, real_app.starred_sort_specs = None, False, []
        real_app.render_starred()
        # Unsorted Starred defaults to Smart Rank: healthy Clean (2) -> Lossy (1) -> Untested (0).
        assert list(real_app.starred_tree.get_children()) == ["2", "1", "0"]
    finally:
        real_app.results = saved_results
        real_app.starred = saved_starred
        (real_app.sort_col, real_app.sort_desc, real_app.sort_specs,
         sq, real_app.result_filter) = saved_res_state
        real_app.entry_search.delete(0, "end")
        if sq:
            real_app.entry_search.insert(0, sq)
        real_app.starred_sort_col, real_app.starred_sort_desc, real_app.starred_sort_specs = saved_st_state
        real_app.best_sort_col, real_app.best_sort_desc, real_app.best_sort_specs = saved_best_state
        real_app.render_data()


def test_single_instance_wakeup_listener_and_tray_hwnd_teardown(tmp_path):
    import threading
    import tray

    port_file = tmp_path / "wakeup.port"
    shown = threading.Event()

    class StubApp:
        def post(self, fn, *a, **k):
            fn(*a, **k)

        def show_from_tray(self):
            shown.set()

    srv = window_ops.start_instance_wakeup_listener(StubApp(), port_file=str(port_file))
    try:
        assert window_ops.signal_existing_instance(port_file=str(port_file)) is True
        assert shown.wait(timeout=2.0)
    finally:
        window_ops.stop_instance_wakeup_listener(srv)
    assert not port_file.exists()

    ctrl = tray.TrayController(dispatch=lambda fn: fn())
    ctrl._hwnd = None
    nid = ctrl._make_nid(hwnd=54321)
    assert nid.hWnd == 54321


@needs_display
def test_every_location_country_has_bundled_hero_and_badge_flag_pngs(real_app):
    import json
    import os

    flag_dir = main._flag_dir()
    assert os.path.isdir(flag_dir)
    loc_file = os.path.join(os.path.dirname(main.__file__), "locations.json")
    raw = json.load(open(loc_file, encoding="utf-8"))["data"]["locations"]
    countries = {entry["name"].strip() for entry in raw.values() if entry.get("name")}
    assert len(countries) >= 70
    for country in sorted(countries):
        iso = real_app.country_iso(country)
        assert iso, f"Missing ISO mapping for {country!r}"
        assert os.path.isfile(os.path.join(flag_dir, f"{iso}.png")), f"Missing {iso}.png"
        assert os.path.isfile(os.path.join(flag_dir, f"{iso}_s.png")), f"Missing {iso}_s.png"

    real_app.set_hero_flag("rec", "US East")
    assert real_app.lbl_rec_flag.cget("image")
    assert real_app.lbl_rec_flag_bg.cget("image")
    assert real_app.lbl_rec_flag_bg.winfo_manager() == "canvas"
    real_app.set_hero_flag("live", "Canada East")
    assert real_app.lbl_target_flag.cget("image")
    assert real_app.lbl_target_flag_bg.winfo_manager() == "canvas"
    real_app.set_hero_flag("live", None)
    assert real_app.lbl_target_flag_bg.winfo_manager() == ""


@needs_display
def test_hero_card_shows_connected_server_with_blue_accent_and_returns_to_best_on_disconnect(real_app):
    saved_results = list(real_app.results)
    saved_conn = real_app.connected_to
    saved_active = real_app.__dict__.get("_active_route")
    try:
        real_app.results = [
            {"id": 1, "city": "Detroit", "node": "Coney Dog", "country": "US East",
             "proto": "udp", "port": 54783, "status": "SUCCESS", "duration": 9.0,
             "ping": 150.0, "loss": 0.0, "speed_mbps": 5.0},
            {"id": 2, "city": "Miami", "node": "Vice", "country": "US East",
             "proto": "stealth", "port": 587, "status": "SUCCESS", "duration": 14.8,
             "ping": 233.0, "loss": 0.0, "speed_mbps": 1.2},
        ]
        real_app._active_route = None
        real_app.set_connected(None)
        # Disconnected: Hero shows best route (Detroit, 150ms) with Connect styling.
        assert real_app.lbl_rec_name.cget("text") == main.loc_name("Detroit", "Coney Dog")
        assert real_app.btn_rec_connect.cget("text") == main.vis(i18n.t("connect_btn"))
        assert real_app.rec_card.cget("fg_color") == main.REC_BG

        # Connected: Hero flips to Miami with Windscribe blue accent and Disconnect action.
        real_app.set_connected("Miami - Vice · stealth:587")
        assert real_app.lbl_rec_name.cget("text") == main.loc_name("Miami", "Vice")
        assert real_app.rec_stats["ping"].cget("text") == f"233 {i18n.t('ms')}"
        assert real_app.btn_rec_connect.cget("text") == main.vis(i18n.t("disconnect"))
        assert real_app.rec_card.cget("fg_color") == main.CONN_BG
        assert real_app.rec_card.cget("border_color") == main.CONN_LINE
        assert real_app.rec_canvas.find_all()

        # Disconnecting reverts Hero back to best route (Detroit) and normal card border.
        real_app.set_connected(None)
        assert real_app.lbl_rec_name.cget("text") == main.loc_name("Detroit", "Coney Dog")
        assert real_app.btn_rec_connect.cget("text") == main.vis(i18n.t("connect_btn"))
        assert real_app.rec_card.cget("fg_color") == main.REC_BG
    finally:
        real_app.results = saved_results
        real_app._active_route = saved_active
        real_app.set_connected(saved_conn)


@needs_display
def test_welcome_dialog_prototype_opens_and_records_seen_flag(real_app):
    saved_seen = real_app.config_data.get("welcome_seen")
    try:
        real_app.config_data["welcome_seen"] = False
        dlg = real_app.open_welcome_dialog(startup=True)
        assert dlg is not None and dlg.winfo_exists()
        assert dlg.title() == i18n.vis(i18n.t("welcome_title"))
        # Don't-show toggle must always start unchecked.
        assert dlg._dont_show_var.get() is False
        assert real_app.open_welcome_dialog(startup=False) is dlg
        dlg.update()
        dlg._close_welcome()
        real_app.update()
        assert real_app.config_data.get("welcome_seen") is False

        dlg2 = real_app.open_welcome_dialog(startup=False)
        assert dlg2._dont_show_var.get() is False
        dlg2._dont_show_var.set(True)
        dlg2._close_welcome()
        real_app.update()
        assert real_app.config_data.get("welcome_seen") is True
        assert not dlg2.winfo_exists()
    finally:
        try:
            dlg.destroy()
        except Exception:
            pass
        real_app.config_data["welcome_seen"] = saved_seen


@needs_display
def test_hero_canvas_and_live_flag_stay_above_internal_ctk_canvas(real_app):
    stack = list(real_app.rec_card.tk.splitlist(real_app.rec_card.tk.call("winfo", "children", real_app.rec_card._w)))
    assert stack.index(real_app.rec_canvas._w) > stack.index(real_app.rec_card._canvas._w)
    assert stack.index(real_app.btn_rec_connect._w) > stack.index(real_app.rec_canvas._w)
    assert stack.index(real_app.btn_rec_star._w) > stack.index(real_app.rec_canvas._w)

    real_app.set_hero_flag("live", "Canada East")
    lstack = list(real_app.live_top.tk.splitlist(real_app.live_top.tk.call("winfo", "children", real_app.live_top._w)))
    assert lstack.index(real_app.live_canvas._w) > lstack.index(real_app.live_top._canvas._w)
    assert real_app.live_canvas.find_all()
    real_app.set_hero_flag("live", None)


@needs_display
def test_hero_elements_never_overlap_across_window_sizes(real_app, monkeypatch):
    saved_geom = real_app.geometry()
    saved_results = list(real_app.results)
    saved_conn = real_app.connected_to
    saved_active = real_app.__dict__.get("_active_route")
    saved_lang = i18n.LANG
    # Prevent any in-flight startup Windscribe CLI status thread from overwriting Hero mid-test.
    monkeypatch.setattr(real_app, "refresh_windscribe_state", lambda *a, **k: None)
    monkeypatch.setattr(real_app, "_apply_windscribe_state", lambda _s: None)
    if hasattr(real_app, "_ui_queue"):
        while not real_app._ui_queue.empty():
            try:
                real_app._ui_queue.get_nowait()
            except Exception:
                break
    try:
        if i18n.LANG != "en":
            real_app.set_lang("en")
        real_app.deiconify()
        real_app.state("normal")
        real_app.results = [
            {"id": 1, "city": "Boston", "node": "MIT", "country": "US East",
             "proto": "stealth", "port": 8443, "status": "SUCCESS", "duration": 18.3,
             "ping": 398.0, "loss": 0.0, "speed_mbps": 3.0},
        ]
        real_app._active_route = None
        real_app.set_connected("Boston - MIT · stealth:8443")
        real_app.live_card.grid_remove()
        real_app.rec_card.grid(row=1, column=0, sticky="ew", pady=(0, 12))

        for geom in ("1100x720", "1280x820", "1705x1000"):
            real_app.geometry(geom)
            for _ in range(6):
                real_app.update()
            c = real_app.rec_canvas
            btn_left = real_app.btn_rec_connect.winfo_x() - c.winfo_x()
            texts = {c.itemcget(i, "text"): c.bbox(i) for i in c.find_all() if c.type(i) == "text"}
            imgs = [c.bbox(i) for i in c.find_all() if c.type(i) == "image"]
            # Side-anchored Windscribe backdrop always backs the server title on the start edge.
            wide_b = max(imgs, key=lambda b: b[2] - b[0])
            assert wide_b[2] - wide_b[0] >= 340 and wide_b[0] <= 20, (
                f"geom={geom} imgs={imgs} keys={list(texts.keys())} state={real_app._hero_state}"
            )
            # Quick Find must stay inside the header frame (never clipped to "Qu") at every size.
            hw = real_app.header_frame.winfo_width()
            q_right = real_app.btn_quick.winfo_x() + real_app.btn_quick.winfo_width()
            assert q_right <= hw + 2, f"geom={geom} Quick Find clipped: {q_right} > {hw}"

            country_b = texts[main.vis("US East")]
            route_b = texts[" stealth:8443 "]
            assert country_b[2] < route_b[0]

            ping_b = texts["398 ms"]
            loss_b = texts["0%"]
            time_b = texts["18.3 s"]
            speed_b = texts["3.0 Mbps"]
            assert ping_b[2] < loss_b[0]
            assert loss_b[2] < time_b[0]
            assert time_b[2] < speed_b[0]
            assert speed_b[2] < btn_left

            name_b = next(b for k, b in texts.items() if k.startswith("Boston"))
            assert name_b[2] < ping_b[0]

        # Live card also draws flag + route + ping on live_canvas without overlaps.
        real_app.rec_card.grid_remove()
        real_app.live_card.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        real_app.set_target("cap_connecting", "Montreal", "Expo 67", "Canada East", "wstunnel:443")
        for _ in range(6):
            real_app.update()
        lc = real_app.live_canvas
        ltexts = {lc.itemcget(i, "text"): lc.bbox(i) for i in lc.find_all() if lc.type(i) == "text"}
        assert ltexts[main.vis("Canada East")][2] < ltexts[" wstunnel:443 "][0]
        assert ltexts[" wstunnel:443 "][2] < ltexts["–"][0]
    finally:
        if i18n.LANG != saved_lang:
            real_app.set_lang(saved_lang)
        real_app.live_card.grid_remove()
        real_app.rec_card.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        real_app.geometry(saved_geom)
        real_app.results = saved_results
        real_app._active_route = saved_active
        real_app.set_connected(saved_conn)
        real_app.withdraw()


@needs_display
def test_hero_hides_speed_when_quality_check_disabled_and_clears_card_corners(real_app, monkeypatch):
    saved_q = bool(real_app.sw_quality_check.get())
    saved_results = list(real_app.results)
    saved_conn = real_app.connected_to
    saved_active = real_app.__dict__.get("_active_route")
    monkeypatch.setattr(real_app, "refresh_windscribe_state", lambda *a, **k: None)
    monkeypatch.setattr(real_app, "_apply_windscribe_state", lambda _s: None)
    try:
        # Both canvases must sit horizontally past scaled CTkFrame corner radii.
        rec_info = real_app.rec_canvas.grid_info()
        live_info = real_app.live_top.grid_info()
        rec_padx = int(rec_info["padx"][0]) if isinstance(rec_info["padx"], tuple) else int(rec_info["padx"])
        live_padx = int(live_info["padx"][0]) if isinstance(live_info["padx"], tuple) else int(live_info["padx"])
        assert rec_padx >= int(round(16 * getattr(real_app, "scale", 1.0))) + 2
        assert live_padx >= int(round(12 * getattr(real_app, "scale", 1.0))) + 2

        real_app.results = [
            {"id": 1, "city": "Boston", "node": "MIT", "country": "US East",
             "proto": "stealth", "port": 8443, "status": "SUCCESS", "duration": 18.3,
             "ping": 398.0, "loss": 0.0, "speed_mbps": 3.0},
        ]
        real_app._active_route = None
        real_app.sw_quality_check.select()
        real_app.on_quality_toggle()
        real_app.set_connected("Boston - MIT · stealth:8443")
        on_texts = [
            real_app.rec_canvas.itemcget(i, "text")
            for i in real_app.rec_canvas.find_all()
            if real_app.rec_canvas.type(i) == "text"
        ]
        assert "3.0 Mbps" in on_texts and i18n.vis(i18n.t("col_speed")) in on_texts
        assert real_app.phase_frames[4].winfo_manager() == "grid"

        # Toggling quality_check off immediately removes Speed from both Hero and live phase bars.
        real_app.sw_quality_check.deselect()
        real_app.on_quality_toggle()
        off_texts = [
            real_app.rec_canvas.itemcget(i, "text")
            for i in real_app.rec_canvas.find_all()
            if real_app.rec_canvas.type(i) == "text"
        ]
        assert "3.0 Mbps" not in off_texts
        assert i18n.vis(i18n.t("col_speed")) not in off_texts
        assert "398 ms" in off_texts and "0%" in off_texts and "18.3 s" in off_texts
        assert real_app.phase_frames[4].winfo_manager() == ""
    finally:
        real_app.sw_quality_check.select() if saved_q else real_app.sw_quality_check.deselect()
        real_app.on_quality_toggle()
        real_app.results = saved_results
        real_app._active_route = saved_active
        real_app.set_connected(saved_conn)


def test_apply_windscribe_state_follows_connecting_handshake_without_redundant_hero_redraws():
    class DummyWidget:
        def configure(self, **kw):
            pass

        def grid(self):
            pass

        def grid_remove(self):
            pass

    class DummyApp:
        _apply_windscribe_state = main.App._apply_windscribe_state
        _ws_refreshing = True

        def __init__(self):
            self.connected_to = "Miami - Vice · Stealth:587"
            self._hero_connected = True
            self.btn_firewall = DummyWidget()
            self.btn_rotate_ip = DummyWidget()
            self.lbl_ws_state = DummyWidget()
            self.lbl_conn = DummyWidget()
            self.rec_card = object()
            self.hero_renders = 0
            self.refreshes = []

        def worker_running(self):
            return False

        def render_hero(self):
            self.hero_renders += 1

        def refresh_windscribe_state(self, delay_ms=0, retries=0):
            self.refreshes.append(delay_ms)

    app = DummyApp()
    # Same connected route on idle poll must not trigger redundant Hero redraws.
    app._apply_windscribe_state({
        "raw": "Connection: Connected to Miami - Vice",
        "connected": True,
        "server": "Miami - Vice",
        "protocol": "Stealth:587",
    })
    assert app.hero_renders == 0

    # In-flight Windscribe handshake schedules a quick 2.5s follow-up poll.
    app._apply_windscribe_state({
        "raw": "Connection: Connecting...",
        "connected": False,
        "connection": "Connecting...",
    })
    assert app.refreshes == [2500]
    assert app.hero_renders == 1

    # Transient checking state or missing Connection line (spdlog warning only) never flips Hero to Best Route.
    app.connected_to = "Miami - Vice · Stealth:587"
    app._hero_connected = True
    app.hero_renders = 0
    app.refreshes.clear()
    app._apply_windscribe_state({
        "raw": "Connection: Connected to Miami - Vice (checking the connection)",
        "connected": False,
        "connection": "Connected to Miami - Vice (checking the connection)",
    })
    assert app.connected_to == "Miami - Vice · Stealth:587"
    assert app.hero_renders == 0
    assert app.refreshes == [2500]

    app._apply_windscribe_state({
        "raw": "spdlog init failed: permission denied",
        "connected": False,
        "connection": "",
    })
    assert app.connected_to == "Miami - Vice · Stealth:587"
    assert app.hero_renders == 0


def test_ask_yes_no_wires_messagebox_and_quick_find_reads_live_quality_switch(monkeypatch):
    import probe

    assert hasattr(main, "messagebox")
    asked = []
    monkeypatch.setattr(main.messagebox, "askyesno", lambda title, msg, parent=None: asked.append((title, msg)) or True)
    assert main.ask_yes_no(None, "Start fresh?", "Confirm") is True
    assert len(asked) == 1

    started = []

    class DummyQFApp:
        worker = type("W", (), {"running": False})()
        locations = [{"city": "A", "location": "a", "country": "US", "continent": "NA", "is_free": True}]
        results = []
        starred = []
        last_settings = {"quality_check": True}
        sw_quality_check = type("SW", (), {"get": lambda _s: False})()

        def refresh_cli_status(self):
            return "cli"

        def start_job(self, **kw):
            started.append(kw)

        def toast(self, *a, **k):
            pass

    monkeypatch.setattr(probe.diag, "discover_client_combos", lambda *_a: [("stealth", 443)])
    probe.start_quick_find(DummyQFApp())
    assert started and started[0]["overrides"]["quality_check"] is False

def test_the_periodic_tick_only_calls_methods_that_exist():
    """Removing a method left _tick calling it: the exception killed the after() chain."""
    import re

    src = inspect.getsource(main.App._tick)
    called = set(re.findall(r"self\.([A-Za-z_][A-Za-z0-9_]*)\(", src))
    missing = sorted(name for name in called if not hasattr(main.App, name))
    assert not missing, f"_tick calls what is gone: {missing}"


def test_hero_flags_keep_aspect_ratio_and_soft_live_canvas_feather():
    import pathlib
    import sys

    tools_dir = str(pathlib.Path(__file__).resolve().parents[1] / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import build_hero_flags as bf

    w, h, px = bf.read_png(str(pathlib.Path(bf.TARGET) / "jp.png"))
    assert (w, h) == (360, 114)
    # 3:2 flag inside 360x114 fits at ~171 px wide centered, leaving outer columns transparent.
    assert px[(57 * w + 10) * 4 + 3] == 0
    assert px[(57 * w + 350) * 4 + 3] == 0
    # Center sun (crimson) glows stronger than bright white stripe at y=57, and y=9 edge stays <= 12.
    sun_a = px[(57 * w + 180) * 4 + 3]
    white_a = px[(57 * w + 115) * 4 + 3]
    y9_max_a = max(px[(9 * w + x) * 4 + 3] for x in range(w))
    assert sun_a > white_a > 0
    assert y9_max_a <= 12


def test_connected_hero_paints_top_aura_and_clean_caption():
    for lang in ("en", "fa", "ru"):
        assert "network" not in i18n.STRINGS["best_route_caption"][lang].lower()
        assert "network" not in i18n.STRINGS["connected_route_caption"][lang].lower()
        assert "network" not in i18n.STRINGS["welcome_f2_title"][lang].lower()

    rects = []

    class FakeCanvas:
        def create_rectangle(self, x0, y0, x1, y1, **kw):
            rects.append((x0, y0, x1, y1, kw.get("fill")))

    main.App._paint_top_aura(FakeCanvas(), 900, 96, "#3B8CE6", "#0E2238", 0.34, rtl=False)
    assert rects
    assert all(r[2] < 900 for r in rects)
    assert any(r[4] != "#0E2238" for r in rects)


def test_fetch_extras_prefers_newest_row_when_route_has_legacy_and_current_rows(tmp_path):
    import db

    mgr = db.DatabaseManager(str(tmp_path / "r.db"))
    mgr.record_result("Castle", "Frankfurt", "Germany", "stealth", 443, "FAILURE", 9.0, None, None, "p",
                      reason="old_fail", net_fp="OLD_FP", speed_mbps=None)
    mgr.record_result("Castle", "Frankfurt", "Germany", "stealth", 443, "SUCCESS", 3.5, 95.0, 0.0, "p",
                      reason="", net_fp="", speed_mbps=7.5)
    # Also verify SQL ORDER BY id is present even regardless of scan order.
    assert "ORDER BY id" in inspect.getsource(mgr.fetch_extras)
    extras = mgr.fetch_extras()
    entry = extras[("Frankfurt", "Castle", "Germany", "stealth", 443)]
    assert entry["reason"] == ""
    assert entry["speed_mbps"] == 7.5


def test_welcome_wizard_has_three_slides_and_persists_diagnostics_opt_in(real_app, monkeypatch):
    saved_seen = real_app.config_data.get("welcome_seen")
    saved_diag = real_app.config_data.get("diagnostics_opt_in")
    monkeypatch.setattr(main.ConfigManager, "save_config", lambda _d: None)
    try:
        dlg = real_app.open_welcome_dialog(startup=True)
        real_app.update()
        assert hasattr(dlg, "_show_slide") and hasattr(dlg, "_diag_var")
        dlg._show_slide(1)
        dlg._diag_var.set(False)
        dlg._show_slide(2)
        dlg._close_welcome()
        assert real_app.config_data.get("diagnostics_opt_in") is False
    finally:
        real_app.config_data["welcome_seen"] = saved_seen
        real_app.config_data["diagnostics_opt_in"] = saved_diag


def test_theme_swatch_pairs_distinguish_light_dark_and_high_contrast(real_app):
    swatches = real_app.theme_menu._swatches
    assert swatches[main.t("theme_light")] != swatches[main.t("theme_dark")]
    assert swatches[main.t("theme_high_contrast")] != swatches[main.t("theme_dark")]
    assert swatches[main.t("theme_light")][0] == "#FFFFFF"


def test_diagnostics_sanitize_scrubs_local_user_paths_from_reports_and_payloads(tmp_path):
    user_log = tmp_path / "tunnelscout.log"
    user_log.write_text(
        r"2026-12-13 ERROR failed reading C:\Users\AliceExample\AppData\Local\secret.txt" + "\n"
        r"2026-12-13 WARN connected via stealth:443 -> Connected" + "\n",
        encoding="utf-8",
    )
    report = main.diag.build_support_report(
        "TunnelScout", "1.8.0", r"C:\Users\AliceExample\AppData\Local\tunnelscout.log"
    )
    assert "AliceExample" not in report
    assert "Log file: <app>/tunnelscout.log" in report

    payload = main.diag.build_telemetry_payload(
        "TunnelScout",
        "1.8.0",
        str(user_log),
        event="run_finished",
        isp_info={"country": "ExampleCountry", "city": "ExampleCity", "isp": "ExampleISP"},
        client_id="ts-abc123",
    )
    assert payload["event"] == "run_finished"
    assert payload["client_id"] == "ts-abc123"
    assert payload["country"] == "ExampleCountry"
    assert payload["city"] == "ExampleCity"
    assert payload["isp"] == "ExampleISP"
    assert "AliceExample" not in payload["log_excerpt"]
    assert "<user>" in payload["log_excerpt"]


def test_telemetry_url_is_empty_or_a_single_https_endpoint():
    """Whatever is here is where every opted-in run posts, so a typo would lose them silently."""
    url = main.TELEMETRY_URL.strip()
    assert url == "" or re.fullmatch(r"https://[A-Za-z0-9.-]+/telemetry", url), url

def test_send_telemetry_async_is_gated_by_opt_in_and_endpoint(real_app, monkeypatch):
    saved_diag = real_app.config_data.get("diagnostics_opt_in")
    monkeypatch.setattr(main, "TELEMETRY_URL", "")
    try:
        real_app.config_data["diagnostics_opt_in"] = True
        assert real_app.send_telemetry_async("run_finished") is False

        monkeypatch.setattr(main, "TELEMETRY_URL", "https://example.workers.dev/telemetry")
        real_app.config_data["diagnostics_opt_in"] = False
        assert real_app.send_telemetry_async("run_finished") is False

        real_app.config_data["diagnostics_opt_in"] = True
        assert real_app.send_telemetry_async("run_finished", extra={"ok": 0, "fail": 0, "kept": False}) is False
    finally:
        real_app.config_data["diagnostics_opt_in"] = saved_diag


def test_refresh_coarse_isp_retries_empty_lookups_after_cooldown(real_app, monkeypatch):
    saved_diag = real_app.config_data.get("diagnostics_opt_in")
    saved_ws = real_app.__dict__.get("_last_ws_state")
    saved_isp = real_app.__dict__.get("_coarse_isp")
    saved_at = real_app.__dict__.get("_coarse_isp_at")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(main.threading, "Thread", lambda target, daemon=True: type("T", (), {"start": lambda _s: target()})())
    monkeypatch.setattr(real_app, "post", lambda fn, *a: fn(*a))

    replies = iter([
        {"country": "", "city": "", "isp": ""},
        {"country": "Iran", "city": "Tehran", "isp": "Hamrah-e Aval"},
    ])
    monkeypatch.setattr(main._net, "fetch_coarse_isp_info", lambda timeout=3.0: next(replies))
    clock = [100.0]
    monkeypatch.setattr(main.time, "monotonic", lambda: clock[0])

    try:
        real_app.config_data["diagnostics_opt_in"] = True
        real_app._last_ws_state = {"connected": False}
        real_app._coarse_isp = None
        real_app._coarse_isp_at = -1e9

        # First lookup returns empty -> must NOT lock _coarse_isp with empty dict.
        real_app.refresh_coarse_isp_async()
        assert real_app._coarse_isp is None

        # Within 30s cooldown, repeated focus events skip redundant HTTP calls.
        clock[0] = 110.0
        real_app.refresh_coarse_isp_async()
        assert real_app._coarse_isp is None

        # Once past 30s cooldown, next disconnected check retries and caches valid ISP info.
        clock[0] = 140.0
        real_app.refresh_coarse_isp_async()
        assert real_app._coarse_isp == {"country": "Iran", "city": "Tehran", "isp": "Hamrah-e Aval"}
    finally:
        real_app.config_data["diagnostics_opt_in"] = saved_diag
        real_app._last_ws_state = saved_ws
        real_app._coarse_isp = saved_isp
        if saved_at is None:
            real_app.__dict__.pop("_coarse_isp_at", None)
        else:
            real_app._coarse_isp_at = saved_at


def test_welcome_modal_is_frameless_and_interactive_tour_steps_cleanly(real_app, monkeypatch, tmp_path):
    cfg_path = tmp_path / "missing_cfg.json"
    monkeypatch.setattr(main, "CONFIG_FILE", str(cfg_path))
    fresh = main.ConfigManager.load_config()
    assert fresh["diagnostics_opt_in"] is True
    assert fresh["theme"] == "velvet"
    assert fresh["install_id"].startswith("ts-") and len(fresh["install_id"]) >= 11

    cfg_path.write_text('{"diagnostics_opt_in": false}', encoding="utf-8")
    assert main.ConfigManager.load_config()["diagnostics_opt_in"] is True
    cfg_path.write_text('{"diagnostics_opt_in": false, "diagnostics_prompted": true}', encoding="utf-8")
    assert main.ConfigManager.load_config()["diagnostics_opt_in"] is False

    saved_seen = real_app.config_data.get("welcome_seen")
    saved_diag = real_app.config_data.get("diagnostics_opt_in")
    saved_prompted = real_app.config_data.get("diagnostics_prompted")
    monkeypatch.setattr(main.ConfigManager, "save_config", lambda _d: None)
    try:
        dlg = real_app.open_welcome_dialog(startup=True)
        assert bool(dlg.overrideredirect()) is True
        dlg._close_welcome()
        assert real_app.config_data.get("diagnostics_prompted") is True

        tour = real_app.start_interactive_tour()
        assert bool(tour.overrideredirect()) is True
        assert tour._step_index[0] == 0
        tour._show_step(2)
        assert tour._step_index[0] == 2
        tour._close_tour()
        assert "_tour_dialog" not in real_app.__dict__
    finally:
        real_app.config_data["welcome_seen"] = saved_seen
        real_app.config_data["diagnostics_opt_in"] = saved_diag
        real_app.config_data["diagnostics_prompted"] = saved_prompted


def test_render_tip_never_discards_working_protocols_below_40_pct(monkeypatch):
    from test_v1_6_views import InsightsApp

    app = InsightsApp(monkeypatch)
    monkeypatch.setattr(main, "PROTO_NAMES", {"stealth": "Stealth", "wireguard": "WireGuard", "udp": "UDP", "tcp": "TCP"})
    app.results = (
        [{"proto": "stealth", "status": "SUCCESS" if i < 8 else "FAILURE"} for i in range(22)]
        + [{"proto": "wireguard", "status": "SUCCESS" if i < 4 else "FAILURE"} for i in range(14)]
        + [{"proto": "udp", "status": "FAILURE"} for _ in range(7)]
        + [{"proto": "tcp", "status": "FAILURE"} for _ in range(11)]
    )
    app.render_insights()
    tip_text = app.lbl_tip.conf.get("text", "")
    assert "Stealth" not in tip_text
    assert "WireGuard" not in tip_text
    assert "UDP" in tip_text and "TCP" in tip_text


def test_location_picker_expand_all_and_country_flags(real_app):
    picker = main.LocationPicker(real_app, real_app.locations, set(), lambda *a: None)
    try:
        assert len(picker.country_items) >= 1
        picker.toggle_expand_all()
        assert picker._all_expanded is True
        assert all(bool(picker.tree.item(cid, "open")) for cid in picker.country_items)
        picker.toggle_expand_all()
        assert picker._all_expanded is False
        assert all(not bool(picker.tree.item(cid, "open")) for cid in picker.country_items)
    finally:
        picker.close()


def test_rail_icons_perform_distinct_actions_and_redraw_is_balanced(real_app):
    was_open = real_app.sidebar_open
    was_timing = real_app.timing_open
    leaked_toggle = real_app.__dict__.pop("toggle_sidebar", None)
    leaked_picker = real_app.__dict__.pop("open_location_picker", None)
    try:
        if real_app.sidebar_open:
            real_app.toggle_sidebar()
        assert real_app.sidebar_open is False

        # Locations rail button opens the picker directly without expanding the sidebar drawer.
        real_app.rail_buttons["globe"].invoke()
        picker = real_app.__dict__.get("_picker")
        assert picker is not None and picker.winfo_exists()
        assert real_app.sidebar_open is False
        picker.destroy()
        real_app._picker = None

        # Protocols rail button expands the drawer and scrolls to the Protocols header.
        real_app.rail_buttons["list"].invoke()
        assert real_app.sidebar_open is True
        y_top, _ = real_app.sidebar_scroll._parent_canvas.yview()
        assert y_top > 0.05

        # Sliders rail button expands the drawer, opens Ping & timing, and scrolls to bottom.
        real_app.toggle_sidebar()
        real_app.rail_buttons["sliders"].invoke()
        assert real_app.sidebar_open is True
        assert real_app.timing_open is True
        _, y_bot = real_app.sidebar_scroll._parent_canvas.yview()
        assert y_bot == 1.0

        # Nested Win32 redraw guards never leak a non-zero pause count.
        assert real_app.__dict__.get("_redraw_depth", 0) == 0
    finally:
        picker = real_app.__dict__.get("_picker")
        if picker is not None:
            try:
                picker.destroy()
            except Exception:
                pass
            real_app._picker = None
        if real_app.timing_open != was_timing:
            real_app.toggle_timing(was_timing)
        if real_app.sidebar_open != was_open:
            real_app.toggle_sidebar()
        if real_app.sidebar_open:
            real_app.sidebar_scroll._parent_canvas.yview_moveto(0.0)
        if leaked_toggle is not None:
            real_app.__dict__["toggle_sidebar"] = leaked_toggle
        if leaked_picker is not None:
            real_app.__dict__["open_location_picker"] = leaked_picker


def test_all_tab_toolbars_inline_when_wide_and_wrap_when_narrow(real_app, monkeypatch):
    prev_view = getattr(real_app, "view", "Results")
    try:
        for view_name, (bar, _w) in real_app._view_toolbars.items():
            monkeypatch.setattr(real_app.results_tab_bar, "winfo_width", lambda: 1100)
            real_app.set_view(view_name)
            real_app.update_idletasks()
            assert bar.winfo_manager() == "pack", f"{view_name} toolbar must inline when wide"

            monkeypatch.setattr(real_app.results_tab_bar, "winfo_width", lambda: 400)
            real_app._layout_view_toolbar(view_name)
            real_app.update_idletasks()
            assert bar.winfo_manager() == "grid", f"{view_name} toolbar must wrap to row 1 when narrow"
    finally:
        real_app.set_view(prev_view)


def test_defaults_version_2_migrates_legacy_once_and_preserves_later_choices(tmp_path, monkeypatch):
    cfg = tmp_path / "config.json"
    monkeypatch.setattr(main, "CONFIG_FILE", str(cfg))

    # 1. Fresh install starts on defaults_version 2 with velvet + general-public switches.
    fresh = main.ConfigManager.load_config()
    assert fresh["defaults_version"] == 2
    assert fresh["theme"] == "velvet"
    assert fresh["sidebar_open"] is False
    assert fresh["last_settings"]["random_cities"] is True
    assert fresh["last_settings"]["quality_check"] is True
    assert fresh["last_settings"]["minimize_windscribe"] is True
    assert fresh["last_settings"]["watchdog_enabled"] is False
    assert fresh["last_settings"]["minimize_to_tray"] is False

    # 2. Legacy v1.7 config migrates once without dropping profiles/starred/servers/timing.
    legacy = {
        "saved_profiles": {"Home": {"timeout": "40"}},
        "high_contrast": False,
        "cli_path": "custom/cli.exe",
        "last_settings": {
            "timeout": "35",
            "random_cities": False,
            "quality_check": False,
            "watchdog_enabled": True,
            "selected": ["Canada|Toronto|Comfort Zone"],
            "starred_routes": [{"city": "Toronto", "node": "Comfort Zone", "country": "Canada",
                                "proto": "wireguard", "port": 443, "ping": 80}],
        },
    }
    cfg.write_text(__import__("json").dumps(legacy), encoding="utf-8")
    upgraded = main.ConfigManager.load_config()
    assert upgraded["defaults_version"] == 2
    assert upgraded["theme"] == "velvet"
    assert upgraded["sidebar_open"] is False
    assert upgraded["saved_profiles"] == {"Home": {"timeout": "40"}}
    assert upgraded["cli_path"] == "custom/cli.exe"
    assert upgraded["last_settings"]["timeout"] == "35"
    assert upgraded["last_settings"]["selected"] == ["Canada|Toronto|Comfort Zone"]
    assert len(upgraded["last_settings"]["starred_routes"]) == 1
    assert upgraded["last_settings"]["random_cities"] is True
    assert upgraded["last_settings"]["quality_check"] is True
    assert upgraded["last_settings"]["watchdog_enabled"] is False

    # 3. Legacy High Contrast preference is respected instead of overwritten by Velvet.
    cfg.write_text(__import__("json").dumps({"high_contrast": True, "last_settings": {}}), encoding="utf-8")
    hc = main.ConfigManager.load_config()
    assert hc["defaults_version"] == 2
    assert hc["theme"] == "high_contrast"
    assert hc["high_contrast"] is True

    # 4. Already at defaults_version 2: user overrides persist untouched.
    upgraded["theme"] = "dark"
    upgraded["sidebar_open"] = True
    upgraded["last_settings"]["random_cities"] = False
    upgraded["last_settings"]["watchdog_enabled"] = True
    upgraded["last_settings"]["minimize_to_tray"] = True
    upgraded["last_settings"]["quality_check"] = False
    main.ConfigManager.save_config(upgraded)
    reloaded = main.ConfigManager.load_config()
    assert reloaded["defaults_version"] == 2
    assert reloaded["theme"] == "dark"
    assert reloaded["sidebar_open"] is True
    assert reloaded["last_settings"]["random_cities"] is False
    assert reloaded["last_settings"]["watchdog_enabled"] is True
    assert reloaded["last_settings"]["minimize_to_tray"] is True
    assert reloaded["last_settings"]["quality_check"] is False


def test_location_picker_uses_even_circle_marks_and_clarifies_empty_filter_count(real_app):
    picker = main.LocationPicker(real_app, real_app.locations, set(), lambda _k: None)
    try:
        picker.entry.insert(0, "Austria")
        picker.render()
        assert "Select shown" in picker.lbl_count.cget("text")
        picker.select_shown()
        marks = [picker.tree.item(cid, "values")[0] for cid in picker.country_items]
        assert any("◉" in m for m in marks)
        assert "selected" in picker.lbl_count.cget("text")
        assert "Select shown" not in picker.lbl_count.cget("text")
        src = __import__("inspect").getsource(main.LocationPicker.__init__)
        assert "checkmark_color=host.ON_ACCENT" in src
    finally:
        picker.destroy()


def test_render_best_does_not_mark_untested_speed_route_green_when_speed_data_exists(monkeypatch):
    import views

    inserted = []

    class DummyApp:
        dots = {"fast": "GREEN", "medium": "AMBER", "slow": "RED", "UNTESTED": "GREY"}
        best_tree = type("T", (), {"delete": lambda *_a: None, "get_children": lambda *_a: ()})()

        @staticmethod
        def best_routes():
            return [
                {"id": 1, "city": "Frankfurt", "node": "Castle", "country": "Germany",
                 "proto": "wireguard", "port": 443, "ping": 200.0, "loss": 0.0,
                 "duration": 8.0, "speed_mbps": 5.0},
                {"id": 2, "city": "Cleveland", "node": "King", "country": "US East",
                 "proto": "stealth", "port": 443, "ping": 520.0, "loss": 0.0,
                 "duration": 14.0, "speed_mbps": 1.1},
                {"id": 3, "city": "Detroit", "node": "Coney Dog", "country": "US East",
                 "proto": "udp", "port": 123, "ping": 248.0, "loss": 0.0,
                 "duration": 14.0, "speed_mbps": None},
                {"id": 4, "city": "Atlanta", "node": "Magic City", "country": "US Central",
                 "proto": "stealth", "port": 8080, "ping": 253.0, "loss": 0.0,
                 "duration": 20.0, "speed_mbps": 0.1},
            ]

        @staticmethod
        def tree_insert(_tree, iid, _name, img, _vals, _tags):
            inserted.append((iid, img))

    views.render_best(DummyApp())
    assert inserted == [("1", "GREEN"), ("2", "AMBER"), ("3", "GREY"), ("4", "RED")]

    # When quality_check is off across all rows (no speed readings at all), <250ms stays green.
    inserted.clear()
    DummyApp.best_routes = staticmethod(lambda: [
        {"id": 2, "city": "Detroit", "node": "Coney Dog", "country": "US East",
         "proto": "udp", "port": 123, "ping": 248.0, "loss": 0.0, "duration": 14.0, "speed_mbps": None},
    ])
    views.render_best(DummyApp())
    assert inserted == [("2", "GREEN")]


def test_location_picker_renders_flags_in_rtl(real_app, monkeypatch):
    monkeypatch.setattr(main.i18n, "RTL", True)
    flag_calls = []
    orig_get = real_app.get_flag_image
    monkeypatch.setattr(
        real_app, "get_flag_image",
        lambda country, small=True: (flag_calls.append(country), orig_get(country, small=small))[1],
    )
    picker = main.LocationPicker(real_app, real_app.locations[:6], set(), lambda _k: None)
    try:
        assert flag_calls, "RTL LocationPicker must request country flags"
        first = picker.tree.get_children("")[0]
        assert picker.tree.item(first, "image"), "RTL country row must render its flag image"
        assert str(picker.tree.cget("show")[0]) == "tree"
        assert str(picker.tree.column("sel", "anchor")) == "e"
    finally:
        picker.destroy()


def test_tour_restores_sidebar_only_when_it_opened_it(real_app):
    was_open = real_app.sidebar_open
    leaked_toggle = real_app.__dict__.pop("toggle_sidebar", None)
    try:
        if real_app.sidebar_open:
            real_app.toggle_sidebar()
        assert real_app.sidebar_open is False
        tour = real_app.start_interactive_tour()
        tour._show_step(2)
        assert real_app.sidebar_open is True
        tour._close_tour()
        assert real_app.sidebar_open is False, "tour closing must re-collapse sidebar it auto-opened"

        # If the user opened the sidebar themselves beforehand, closing the tour keeps it open.
        real_app.toggle_sidebar()
        assert real_app.sidebar_open is True
        tour2 = real_app.start_interactive_tour()
        tour2._show_step(2)
        tour2._close_tour()
        assert real_app.sidebar_open is True
    finally:
        if real_app.sidebar_open != was_open:
            real_app.toggle_sidebar()
        if leaked_toggle is not None:
            real_app.__dict__["toggle_sidebar"] = leaked_toggle


def test_fmt_ping_rounds_decimals_in_starred_and_copy():
    assert views._fmt_ping(338.6, main) == f"339 {i18n.t('ms')}"
    assert views._fmt_ping(120.2, main) == f"120 {i18n.t('ms')}"
    assert views._fmt_ping(None, main) == "–"


def test_feedback_forces_telemetry_and_tunnel_connect_retries_pending_session(real_app, monkeypatch):
    sent = []
    saved_diag = real_app.config_data.get("diagnostics_opt_in")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(main, "TELEMETRY_URL", "https://example.workers.dev/telemetry")
    monkeypatch.setattr(main.threading, "Thread", lambda target, daemon=True: type("T", (), {"start": lambda _s: target()})())
    monkeypatch.setattr(real_app, "post", lambda fn, *a: fn(*a))

    def fake_urlopen(req, timeout=10, context=None):
        sent.append(json.loads(req.data.decode("utf-8")))
        if sent[-1]["event"] == "session" and len(sent) == 2:
            raise OSError("offline")
        return type("Resp", (), {"__enter__": lambda s: s, "__exit__": lambda *a: None})()

    import json
    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen)
    try:
        real_app.config_data["diagnostics_opt_in"] = False
        done_results = []
        ok = real_app.send_telemetry_async(
            "feedback",
            extra={"message": "hello", "contact": "@user"},
            force=True,
            on_done=lambda res, err: done_results.append((res, err)),
        )
        assert ok is True
        assert done_results == [(True, "")]
        assert sent[0]["event"] == "feedback"
        assert sent[0]["extra"]["message"] == "hello"

        # Offline session telemetry sets retry flag, then succeeds once tunnel connects
        real_app.config_data["diagnostics_opt_in"] = True
        real_app.__dict__["_telemetry_sent_session"] = False
        real_app.__dict__["_telemetry_retry_pending"] = False
        real_app.send_telemetry_async("session")
        assert real_app.__dict__["_telemetry_retry_pending"] is True

        real_app.on_tunnel_connected()
        assert real_app.__dict__["_telemetry_retry_pending"] is False
        assert real_app.__dict__["_telemetry_sent_session"] is True
        assert sent[-1]["event"] == "session"
    finally:
        real_app.config_data["diagnostics_opt_in"] = saved_diag


def test_installer_script_and_wm_class_wiring():
    import os

    src = inspect.getsource(main.App.__init__)
    assert "className=APP_NAME" in src
    iss_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "installer", "TunnelScout.iss")
    iss = open(iss_path, encoding="utf-8").read()
    assert "PrivilegesRequired=lowest" in iss
    assert "windscribe-cli.exe" in iss
    assert "https://windscribe.com/yo/dblis5jh" in iss


def test_posix_self_update_replaces_binary_and_relaunches_cleanly(tmp_path, monkeypatch):
    import updater

    app_dir = tmp_path / "bin"
    app_dir.mkdir()
    target = app_dir / "TunnelScout"
    target.write_bytes(b"old-elf")
    staged = app_dir / "TunnelScout.new"
    staged.write_bytes(b"new-elf")

    spawned = []
    monkeypatch.setenv("_MEIPASS2", "/tmp/old_mei")
    monkeypatch.setattr(updater.subprocess, "Popen", lambda cmd, **kw: spawned.append((cmd, kw)))
    ok = updater.apply_posix_update(str(staged), app_dir=str(app_dir), system="Linux", relaunch=True)
    assert ok is True
    assert target.read_bytes() == b"new-elf"
    assert not staged.exists()
    assert spawned and spawned[0][0] == [str(target)]
    assert "_MEIPASS2" not in spawned[0][1]["env"]
    assert spawned[0][1]["env"].get("PYINSTALLER_RESET_ENVIRONMENT") == "1"

    # Restart flow on non-Windows routes through apply_posix_update cleanly
    order = []

    class PosixApp:
        restart_to_update = main.App.restart_to_update

        def __init__(self):
            self._staged_update = str(staged)

        def worker_running(self):
            return False

        def on_close(self):
            order.append("on_close")

    monkeypatch.setattr(main, "IS_WINDOWS", False)
    monkeypatch.setattr(main._updater, "apply_posix_update", lambda p: order.append(("posix", p)) or True)
    PosixApp().restart_to_update()
    assert order == [("posix", str(staged)), "on_close"]


def test_linux_right_click_uses_release_and_popup_offset(monkeypatch):
    src_main = inspect.getsource(main.App.build_results_card)
    assert "<ButtonRelease-3>" in src_main
    src_picker = inspect.getsource(main.LocationPicker.__init__)
    assert "<ButtonRelease-3>" in src_picker

    popped = []
    monkeypatch.setattr(views.host, "IS_LINUX", True)
    stub = type("A", (), {
        "row_menu": type("M", (), {"tk_popup": lambda _s, x, y: popped.append((x, y)), "grab_release": lambda _s: None})(),
        "result_at": lambda _s, _t, _r: {"city": "Vienna", "node": "Freud", "country": "Austria", "proto": "ikev2", "port": 500},
        "results": [{"city": "Vienna", "node": "Freud", "country": "Austria", "proto": "ikev2", "port": 500}],
        "starred": [],
        "worker": type("W", (), {"running": False})(),
        "build_row_menu": lambda *_a, **_k: None,
    })()
    tree = type("T", (), {
        "identify_row": lambda _s, _y: "0",
        "selection": lambda _s: ("0",),
        "selection_set": lambda _s, _x: None,
        "focus": lambda _s, _x: None,
    })()
    res = views.show_row_menu(stub, type("E", (), {"y": 10, "x_root": 100, "y_root": 200})(), tree)
    assert res == "break"
    assert popped == [(106, 206)]


def test_starred_search_bar_filters_safely_and_ctrl_f_stays_in_starred(real_app):
    real_app.starred = [
        {"city": "Vienna", "node": "Couch of Freud", "country": "Austria", "proto": "ikev2", "port": 500, "ping": 120},
        {"city": "Tirana", "node": "Besa", "country": "Albania", "proto": "wstunnel", "port": 443, "ping": 140},
        {"city": "Berlin", "node": "Bier", "country": "Germany", "proto": "", "port": 0, "ping": None},
    ]
    try:
        real_app.set_view("Starred")
        real_app.entry_starred_search.delete(0, "end")
        real_app.render_starred()
        assert len(real_app.starred_tree.get_children()) == 3

        real_app.entry_starred_search.insert(0, "tirana wstunnel")
        real_app.render_starred()
        assert len(real_app.starred_tree.get_children()) == 1

        # Routeless favourited servers without a status must not crash search
        real_app.entry_starred_search.delete(0, "end")
        real_app.entry_starred_search.insert(0, "berlin")
        real_app.render_starred()
        assert len(real_app.starred_tree.get_children()) == 1

        # Non-matching query displays empty_filter state
        real_app.entry_starred_search.delete(0, "end")
        real_app.entry_starred_search.insert(0, "no-such-city-xyz")
        real_app.render_starred()
        assert len(real_app.starred_tree.get_children()) == 0
        assert main.t("empty_filter") in real_app.lbl_starred_empty.cget("text")

        # Ctrl+F while viewing Starred focuses entry_starred_search cleanly
        focused = []
        real_app.entry_starred_search.focus_set = lambda: focused.append("starred_search")
        real_app.view = "Starred"
        real_app.focus_get = lambda: real_app.starred_tree
        real_app._on_shortcut(type("E", (), {
            "state": 0x4,
            "keycode": real_app.SHORTCUT_KEYS and 70,
            "widget": real_app.starred_tree,
        })())
        assert focused == ["starred_search"]
    finally:
        real_app.entry_starred_search.delete(0, "end")
        real_app.starred = []
        real_app.render_starred()










