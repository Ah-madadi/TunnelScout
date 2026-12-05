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
    pending_test_count = main.App.pending_test_count
    update_scope_preview = main.App.update_scope_preview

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


# --- free vs pro account handling ---------------------------------------------------------------

def test_detect_free_account_sees_the_pro_markers():
    out = "\n".join([
        "US East - Ashburn - Bles Park (10 Gbps) (Pro)",
        "US West - Seattle - Hendrix (Pro)",
    ])
    assert main.diag.detect_free_account_from_locations_cli(out) is True


def test_detect_free_account_treats_a_clean_list_as_pro():
    out = "\n".join(f"US East - City{i} - Node{i} (10 Gbps)" for i in range(12))
    assert main.diag.detect_free_account_from_locations_cli(out) is False


def test_detect_free_account_gives_up_on_nothing_useful():
    assert main.diag.detect_free_account_from_locations_cli("") is None
    assert main.diag.detect_free_account_from_locations_cli("   ") is None
    assert main.diag.detect_free_account_from_locations_cli("Error: unknown command") is None
    # a handful of lines is not enough evidence either way
    assert main.diag.detect_free_account_from_locations_cli("A - B - C\nD - E - F") is None


def test_mix_tiers_reaches_pro_nodes_in_the_opening_attempts():
    locs = ([{"city": f"F{i}", "location": f"f{i}", "country": f"KF{i}", "is_free": True}
             for i in range(25)]
            + [{"city": f"P{i}", "location": f"p{i}", "country": f"KP{i}", "is_free": False}
               for i in range(10)])
    combos = list(main.diag.QUICK_PROBE_COMBOS)
    mixed = main.diag.build_diagonal_quick_routes(locs, [], combos, max_routes=20, mix_tiers=True)
    paid_early = [r for r in mixed[:8] if not r["is_free"]]
    assert paid_early, f"a Pro account must reach a paid node early, got {[(r['city'], r['is_free']) for r in mixed[:8]]}"


def test_without_mix_tiers_free_still_leads():
    locs = ([{"city": f"F{i}", "location": f"f{i}", "country": f"KF{i}", "is_free": True}
             for i in range(5)]
            + [{"city": "P0", "location": "p0", "country": "KP", "is_free": False}])
    routes = main.diag.build_diagonal_quick_routes(locs, [], [("tcp", 443)], max_routes=5)
    assert all(r["is_free"] for r in routes), "the default still spends its opening on free nodes"


def test_every_route_carries_its_tier():
    locs = [{"city": "F", "location": "f", "country": "KF", "is_free": True},
            {"city": "P", "location": "p", "country": "KP", "is_free": False}]
    routes = main.diag.build_diagonal_quick_routes(locs, [], [("tcp", 443)], max_routes=2)
    assert [r["is_free"] for r in routes] == [True, False]


def _drive_quick(tasks_locs, locations_cli_out, invalid_on_paid=False, normal_start=False):
    """Run a quick_find batch through the real _run and report which servers were visited."""
    visited = []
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
            if args and args[0] == "locations":
                return (0, locations_cli_out) if locations_cli_out is not None else (-1, "")
            if args and args[0] == "status":
                last = visited[-1] if visited else ""
                if invalid_on_paid and "paid" in last:
                    return 0, "Location does not exist"
                return 0, "Disconnected"
            return 0, "Disconnected"

        def wait_for_connection(self, a, b):
            return False, 0.0          # never connects: we only care which servers were tried

        def tunnel_carries_traffic(self, *a, **k):
            return False, None, ""

        def log(self, msg, tag="INFO"):
            logs.append((msg, tag))

        def phase(self, *a, **k):
            pass

    prev = main.LocationManager.load_locations
    main.LocationManager.load_locations = staticmethod(lambda: tasks_locs)
    try:
        w = W()
        w.run_cli_orig = w.run_cli

        def run_cli(args, timeout=30):
            # record every server a connect was attempted against
            if args and args[0] == "connect":
                visited.append(args[2] if len(args) > 2 else "")
            return w.run_cli_orig(args, timeout)

        w.run_cli = run_cli
        routes = [{"city": l["city"], "node": l["location"], "country": l["country"],
                   "proto": "tcp", "port": 443, "is_free": l.get("is_free")}
                  for l in tasks_locs]
        if normal_start:
            # A plain Start is a scope sweep: routes is None, the server list comes from
            # load_locations. That is the path the account check must also cover.
            opts = {"routes": None, "keys": {main.loc_key(l) for l in tasks_locs}, "scoped": True,
                    "resume": False, "timeout": 2, "settle": 0, "ping_count": 1,
                    "ping_host": "1.1.1.1", "random_cities": False, "chaos_mode": False,
                    "stop_on_success": False, "probe_candidates": None, "profile_name": "Manual"}
        else:
            opts = {"routes": routes, "keys": set(), "scoped": True, "resume": False,
                    "timeout": 2, "settle": 0, "ping_count": 1, "ping_host": "1.1.1.1",
                    "random_cities": False, "chaos_mode": False, "stop_on_success": False,
                    "probe_candidates": None, "profile_name": "Manual",
                    "quick_find": True}
        w._run({"tcp": [443]}, opts)
    finally:
        main.LocationManager.load_locations = prev
    return visited, logs


def test_a_free_account_never_visits_paid_servers():
    free = [{"city": "FreeCity", "location": "free", "country": "KF", "is_free": True}]
    paid = [{"city": "PaidCity", "location": "paid", "country": "KP", "is_free": False}]
    pro_out = "US East - Ashburn - Bles (Pro)\nUS West - Seattle - Hendrix (Pro)"
    visited, logs = _drive_quick(free + paid, pro_out)
    assert any("Free Windscribe account" in m for m, _t in logs), \
        f"the free account was not reported: {[m for m, _ in logs]}"
    assert not any("paid" in v or "PaidCity" in v for v in visited), \
        f"a paid server was attempted on a free account: {visited}"


def test_a_pro_account_keeps_the_mixed_queue():
    free = [{"city": "FreeCity", "location": "free", "country": "KF", "is_free": True}]
    paid = [{"city": "PaidCity", "location": "paid", "country": "KP", "is_free": False}]
    pro_out = "\n".join(f"US - City{i} - Node{i} (10 Gbps)" for i in range(12))
    visited, logs = _drive_quick(free + paid, pro_out)
    assert any("Pro account detected" in m for m, _t in logs), [m for m, _ in logs]
    assert any("paid" in v for v in visited), f"a Pro account must still try paid servers: {visited}"


def test_the_reactive_skip_fires_when_the_cli_check_failed():
    """A mid-batch INVALID_LOC must stop the REST of that batch's paid nodes, not just be logged."""
    free = [{"city": "FreeCity", "location": "free", "country": "KF", "is_free": True}]
    paid = [{"city": "PaidCity", "location": "paid1", "country": "KP", "is_free": False},
            {"city": "PaidCity2", "location": "paid2", "country": "KP", "is_free": False}]
    # locations fails -> detection returns None, so only the INVALID_LOC path can notice
    visited, logs = _drive_quick(paid + free, None, invalid_on_paid=True)
    assert any("Skipping paid-only servers" in m for m, _t in logs), \
        f"the reactive path did not fire: {[m for m, _ in logs]}"

    # the first paid node tripped the switch; the second must never be attempted
    assert not any("paid2" in v or "PaidCity2" in v for v in visited), \
        f"a paid node ran after skip_paid was set mid-batch: {visited}"
    # ...and the free node still has to run, or the filter would be worse than the bug
    assert any("free" in v or "FreeCity" in v for v in visited), \
        f"the free node was skipped as collateral: {visited}"


# --- Stop must not throw away a working tunnel ------------------------------------------------

def _drive_stop(carried, stop_during_test):
    """Run one route through _run with Stop pressed, and report what happened after it."""
    calls = []
    logs = []
    state = {"stop": False}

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
            if args:
                calls.append(args[0])
            if args and args[0] == "status" and state["stop"]:
                return 0, "Connected to Berlin - Castle"
            return 0, "Disconnected"

        def wait_for_connection(self, a, b):
            return True, 1.0

        def tunnel_carries_traffic(self, host, count, expected=None):
            if stop_during_test:
                state["stop"] = True
                self.stop_event.set()         # the real Event _run actually reads
            return carried, ({"avg": 90.0, "min": 80.0, "max": 99.0, "loss": 0.0}
                             if carried else None), None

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
                "stop_on_success": False, "probe_candidates": None, "profile_name": "Manual"}
        w._run({"stealth": [443]}, opts)
    finally:
        main.LocationManager.load_locations = prev
    return calls, logs


def test_stop_while_connected_keeps_the_tunnel():
    """The user waited for the tunnel; Stop must not hand them back a disconnected machine."""
    calls, logs = _drive_stop(carried=True, stop_during_test=True)
    assert "disconnect" not in calls, f"Stop disconnected a working tunnel: {calls}"
    assert any("Stopped while connected" in m for m, _t in logs), [m for m, _ in logs]


def test_stop_while_not_connected_still_disconnects():
    calls, _logs = _drive_stop(carried=False, stop_during_test=True)
    assert "disconnect" in calls, f"a Dead-end Stop must clean up: {calls}"


# --- Quick Find widens past a narrow forgotten selection ---------------------------------------

def test_a_narrow_scope_still_reaches_the_rest_of_the_list():
    all_locs = [{"city": f"C{i}", "location": f"n{i}", "country": f"K{i}", "is_free": i % 2 == 0}
                for i in range(10)]
    scope = all_locs[:2]
    routes = main.diag.build_diagonal_quick_routes(scope, all_locs, [("tcp", 443)],
                                                   max_routes=10, mix_tiers=True)
    cities = [r["city"] for r in routes]
    assert cities[:2] == ["C0", "C1"], f"the scope must lead, got {cities[:2]}"
    assert len(set(cities)) > 2, f"a narrow scope must widen, stuck on {set(cities)}"


# --- a plain Start sweep also respects the account type ---------------------------------------

def test_a_normal_start_sweep_also_skips_paid_servers_on_a_free_account():
    visited, logs = _drive_quick(
        [{"city": "FreeCity", "location": "free", "country": "KF", "is_free": True},
         {"city": "PaidCity", "location": "paid", "country": "KP", "is_free": False}],
        "US East - Ashburn - Bles (Pro)\nUS West - Seattle - Hendrix (Pro)",
        normal_start=True)
    assert any("Free Windscribe account" in m for m, _t in logs), [m for m, _ in logs]
    assert not any("paid" in v for v in visited), f"paid servers were tested: {visited}"


# --- Quick Find ignores the sidebar scope on purpose ------------------------------------------

def test_quick_find_ignores_a_narrow_scope_and_searches_everything():
    """Start honours the selection; Quick Find is the rescue button and does not."""
    narrow = [{"city": "OnlyCity", "location": "only", "country": "K1", "is_free": True}]
    everything = narrow + [
        {"city": f"C{i}", "location": f"n{i}", "country": f"K{i}", "is_free": i % 2 == 0}
        for i in range(6)
    ]
    app = QuickApp(locations=everything)
    app.scope_locations = lambda: narrow          # the user ticked one city and forgot
    app.start_quick_find()

    assert app.jobs, "Quick Find did not launch"
    _plan, opts = app.jobs[0]
    cities = {r["city"] for r in opts["routes"]}
    assert len(cities) > 1, f"Quick Find was trapped in the scope: {cities}"
    assert "OnlyCity" not in cities or len(cities) > 1, \
        f"the narrow scope must not be the whole search: {cities}"
    assert cities <= {l["city"] for l in everything}


def test_start_still_honours_the_narrow_scope():
    """The contrast that makes the previous test meaningful."""
    narrow = [{"city": "OnlyCity", "location": "only", "country": "K1", "is_free": True}]
    everything = narrow + [{"city": f"C{i}", "location": f"n{i}", "country": f"K{i}",
                            "is_free": True} for i in range(6)]
    app = QuickApp(locations=everything)
    app.scope_locations = lambda: narrow
    app.start_job()

    assert app.jobs, "Start did not launch"
    _plan, opts = app.jobs[0]
    assert opts.get("routes") is None, "Start builds its scope itself, not from a route list"
