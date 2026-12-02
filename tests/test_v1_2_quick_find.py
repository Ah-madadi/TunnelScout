"""Quick Find: the one-phase diagonal search, and the quality gate on stop-on-success.

Both exist because of what manual testing showed: the two-phase probe was slow and rewrote the
user's protocol plan, and stop-on-success latched onto tunnels losing 40% of their packets,
leaving the user "connected" but unusable.
"""
import main


def route(city="Berlin", node="Castle", country="Germany", proto="stealth", port=443,
          status="SUCCESS", ping=120, loss=0):
    return {"city": city, "node": node, "country": country, "proto": proto, "port": port,
            "status": status, "ping": ping, "loss": loss, "duration": 1.0}


class QuickApp:
    """App with just what Quick Find touches, and the real methods bound on."""

    start_quick_find = main.App.start_quick_find
    _end_quick_find = main.App._end_quick_find
    job_finished = main.App.job_finished
    start_job = main.App.start_job
    read_run_settings = main.App.read_run_settings

    def __init__(self, results=(), locations=None, filter_free=False):
        self.results = list(results)
        self.starred = []
        self.locations = locations if locations is not None else [
            {"city": "Berlin", "location": "Castle", "country": "Germany", "is_free": True},
            {"city": "Paris", "location": "Garden", "country": "France", "is_free": True},
        ]
        self.filter_free = filter_free
        self.selected_keys = set()
        self.priority_order = list(main.DEFAULT_PROTOCOLS.keys())
        self.protocol_vars = {p: _Var(True) for p in main.DEFAULT_PROTOCOLS}
        self.port_vars = {p: {port: _Var(True) for port in ports}
                          for p, ports in main.DEFAULT_PROTOCOLS.items()}
        self.toasts = []
        self.jobs = []
        self.view = "Results"
        self.run = None
        self.step = None
        self._quick_find = None
        self._probing_routes = None
        self.current_profile_name = "Manual"
        self.worker = type("W", (), {
            "running": False,
            "stop_event": type("E", (), {"is_set": lambda _s: False})(),
            "db": type("D", (), {"get_row_count": lambda _d: 0, "clear_db": self._clear})(),
            "start": self._start,
            "cli_cmd": "",
        })()
        self.sw_resume = type("S", (), {"get": lambda _s: False})()
        self.sw_random_cities = type("S", (), {"get": lambda _s: False})()
        self.sw_chaos = type("S", (), {"get": lambda _s: False})()
        self.sw_stop_success = type("S", (), {"get": lambda _s: False})()
        self.entry_timeout = type("E", (), {"get": lambda _s: "25"})()
        self.entry_settle = type("E", (), {"get": lambda _s: "1"})()
        self.entry_ping_count = type("E", (), {"get": lambda _s: "5"})()
        self.entry_ping_host = type("E", (), {"get": lambda _s: "1.1.1.1"})()
        self.cleared = 0

    # -- stubs -----------------------------------------------------------------------------
    def _clear(self):
        self.cleared += 1

    def _start(self, plan, opts):
        self.jobs.append((plan, opts))
        return True

    def toast(self, text, kind=None, ms=None, **_kw):
        self.toasts.append(text)

    # widgets start_job paints after the decision is made
    lbl_caption = type("L", (), {"configure": lambda *a, **k: None})()
    lbl_prog_left = type("L", (), {"configure": lambda *a, **k: None})()
    lbl_prog_right = type("L", (), {"configure": lambda *a, **k: None})()
    progress_bar = type("P", (), {"show": lambda *a, **k: None})()
    btn_stop = type("B", (), {"configure": lambda *a, **k: None})()

    def refresh_cli_status(self):
        return "cli"

    def focus_cli_entry(self):
        pass

    def scope_locations(self):
        return self.locations

    def scope_summary(self):
        return "scope", "sub"

    def get_plan(self):
        return {"stealth": [443]}

    def test_count(self):
        return 1

    def read_number(self, widget, key, lo, hi):
        return int(widget.get())

    def valid_ping_host(self, host):
        return True

    def flag_invalid(self, *a):
        pass

    def save_all_config(self):
        pass

    def set_connected(self, _v):
        pass

    def set_running_ui(self, *a, **k):
        pass

    def show_hero(self, *a, **k):
        pass

    def render_header(self):
        pass

    def render_insights(self):
        pass

    def render_data(self):
        pass

    def view_after_start(self):
        return "Results"

    def set_view(self, _n):
        pass

    def reload_results_table(self):
        pass

    def sync_starred_pings(self):
        pass

    def bell(self):
        pass

    def title(self, *_a):
        pass

    def log_message(self, *_a):
        pass

    def job_finished_hooks(self):
        pass


class _Var:
    def __init__(self, v):
        self.v = v

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


def _finished(app, stopped=False):
    """Drive the job_finished tail Quick Find hangs off."""
    app.worker.stop_event = type("E", (), {"is_set": lambda _s: stopped})()
    app.job_finished(None, 0, 0)


# --- the diagonal builder -----------------------------------------------------------------------

def test_the_diagonal_changes_server_and_protocol_every_attempt():
    locs = [{"city": f"C{i}", "location": f"n{i}", "country": f"K{i}"} for i in range(6)]
    routes = main.diag.build_diagonal_quick_routes(locs, [], list(main.diag.QUICK_PROBE_COMBOS), 12)

    first6 = routes[:6]
    assert len({(r["proto"], r["port"]) for r in first6}) == 6, \
        f"six attempts must use six routes, got {[(r['proto'], r['port']) for r in first6]}"
    assert len({r["country"] for r in first6}) == 6, \
        f"six attempts must use six servers, got {[r['country'] for r in first6]}"


def test_the_first_six_cover_every_protocol_family():
    locs = [{"city": f"C{i}", "location": f"n{i}", "country": f"K{i}"} for i in range(8)]
    routes = main.diag.build_diagonal_quick_routes(locs, [], list(main.diag.QUICK_PROBE_COMBOS), 12)
    families = {r["proto"] for r in routes[:6]}
    assert families == {"wstunnel", "udp", "wireguard", "stealth", "ikev2", "tcp"}, families


def test_free_servers_are_tried_first():
    free = [{"city": "F", "location": "f", "country": "Free", "is_free": True}]
    paid = [{"city": "P", "location": "p", "country": "Paid", "is_free": False}]
    routes = main.diag.build_diagonal_quick_routes(free + paid, [], [("tcp", 443), ("udp", 53)], 2)
    assert routes[0]["country"] == "Free", "a free server must lead when one exists"


def test_the_builder_caps_and_survives_empty_inputs():
    locs = [{"city": "C", "location": "c", "country": "K"}]
    assert len(main.diag.build_diagonal_quick_routes(locs, [], [("tcp", 443)], 5)) == 5
    assert main.diag.build_diagonal_quick_routes([], [], [("tcp", 443)]) == []
    assert main.diag.build_diagonal_quick_routes(locs, [], []) == []


# --- start_quick_find: one phase, settings untouched --------------------------------------------

def test_quick_find_is_a_single_phase_run():
    app = QuickApp()
    app.start_quick_find()
    assert len(app.jobs) == 1, "Quick Find must launch exactly one job, not chain two"
    _plan, opts = app.jobs[0]
    assert opts["stop_on_success"] is True, "it must latch onto the first working route"
    assert opts["timeout"] <= 15 and opts["settle"] <= 1 and opts["ping_count"] <= 4
    assert opts["chaos_mode"] is False, "chaos would scramble the diagonal order"
    assert len(opts["routes"]) > 1, "it must try several combinations"


def test_quick_find_never_touches_the_users_protocol_plan():
    app = QuickApp()
    before_order = list(app.priority_order)
    before_protos = {p: v.get() for p, v in app.protocol_vars.items()}
    before_ports = {p: {port: v.get() for port, v in ports.items()}
                    for p, ports in app.port_vars.items()}

    app.start_quick_find()
    _finished(app)

    assert app.priority_order == before_order
    assert {p: v.get() for p, v in app.protocol_vars.items()} == before_protos
    assert {p: {port: v.get() for port, v in ports.items()}
            for p, ports in app.port_vars.items()} == before_ports
    assert app._probing_routes is None, "no probe scope, so apply_probe_results must never run"


def test_a_manual_run_still_clears_quick_find():
    app = QuickApp()
    app._quick_find = {"routes": [route()]}
    app.start_job(routes=[route()])
    assert app._quick_find is None


def test_the_free_account_hint_appears_only_when_nothing_connected():
    app = QuickApp(results=[route(status="INVALID_LOC", ping=None) for _ in range(4)])
    app._quick_find = {"routes": [route()]}
    _finished(app)
    assert main.t("quick_free_hint") in app.toasts

    ok = QuickApp(results=[route(status="INVALID_LOC", ping=None) for _ in range(4)] + [route()])
    ok._quick_find = {"routes": [route()]}
    _finished(ok)
    assert main.t("quick_free_hint") not in ok.toasts


def test_quick_probe_combos_cover_every_major_protocol():
    offered = [(p, port) for p, ports in main.DEFAULT_PROTOCOLS.items() for port in ports]
    combos = main.diag.quick_probe_combos(offered)
    protos = {p for p, _ in combos}
    assert protos == {"wstunnel", "stealth", "udp", "wireguard", "ikev2", "tcp"}, \
        f"a family is missing from the quick probe: {protos}"


def test_quick_probe_combos_only_returns_offered_pairs():
    """Filtered, and in the family-interleaved order the fastest attempts depend on."""
    combos = main.diag.quick_probe_combos([("stealth", 443), ("udp", 53)])
    assert set(combos) == {("stealth", 443), ("udp", 53)}
    assert combos == [("udp", 53), ("stealth", 443)], "must keep QUICK_PROBE_COMBOS order"


def test_header_grid_has_room_for_the_quick_button():
    """gcol(5, 5) wrapped to -1 in RTL, putting the button on top of another column."""
    prev = main.i18n.RTL
    try:
        for rtl in (False, True):
            main.i18n.RTL = rtl
            for i in range(6):
                col = main.gcol(i, 6)
                assert 0 <= col <= 5, f"gcol({i}, 6) = {col} with RTL={rtl}"
    finally:
        main.i18n.RTL = prev


# --- the quality gate on stop-on-success --------------------------------------------------------

def _drive_run(ping_loss, carried=True, stop=True):
    """Run one route through the real _run loop and collect the worker's log."""
    logs = []

    class W(main.WindscribeWorker):
        def __init__(self):
            super().__init__(app_instance=None)
            self.app = type("A", (), {
                "post": lambda _s, *_a, **_k: None,
                "set_ping": lambda _s, *_a, **_k: None,
                "add_result_row": lambda _s, *_a, **_k: None,
                "set_result_reason": lambda _s, *_a, **_k: None,
                "begin_test": lambda _s, *_a, **_k: None,
                "job_finished": lambda _s, *_a, **_k: None,
            })()

        def ensure_disconnected(self):
            return True

        def run_cli(self, args, timeout=30):
            return 0, "Disconnected"

        def wait_for_connection(self, a, b):
            return True, 1.0

        def tunnel_carries_traffic(self, host, count, expected=None):
            return carried, {"avg": 90.0, "min": 80.0, "max": 99.0, "loss": ping_loss}, None

        def log(self, msg, tag="INFO"):
            logs.append((msg, tag))

        def phase(self, *a, **k):
            pass

    prev = main.LocationManager.load_locations
    main.LocationManager.load_locations = staticmethod(
        lambda: [{"city": "Berlin", "location": "Castle", "country": "Germany", "is_free": True}])
    try:
        w = W()
        opts = {"routes": None, "keys": {"Germany|Berlin|Castle"}, "scoped": True,
                "resume": False, "timeout": 5, "settle": 0, "ping_count": 1,
                "ping_host": "1.1.1.1", "random_cities": False, "chaos_mode": False,
                "stop_on_success": stop, "probe_candidates": None, "profile_name": "Manual"}
        w._run({"stealth": [443]}, opts)
    finally:
        main.LocationManager.load_locations = prev
    return w, logs


def test_stop_on_success_refuses_a_tunnel_losing_40_percent():
    _w, logs = _drive_run(ping_loss=40)
    assert any("40% packet loss" in m for m, _t in logs), \
        f"a 40% loss route must be rejected, logs={[m for m, _ in logs]}"
    assert not any("Stop on success" in m for m, _t in logs)


def test_stop_on_success_refuses_a_tunnel_losing_75_percent():
    _w, logs = _drive_run(ping_loss=75)
    assert any("75% packet loss" in m for m, _t in logs)
    assert not any("Stop on success" in m for m, _t in logs)


def test_stop_on_success_keeps_a_clean_tunnel():
    _w, logs = _drive_run(ping_loss=5)
    assert any("Stop on success" in m for m, _t in logs)
    assert not any("packet loss" in m for m, _t in logs)


def test_the_gate_is_off_when_stop_on_success_is_off():
    _w, logs = _drive_run(ping_loss=75, stop=False)
    assert not any("Stop on success" in m for m, _t in logs)
    assert not any("packet loss" in m for m, _t in logs)
