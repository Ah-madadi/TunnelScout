"""Quick Find: the two-phase one-click run, and everything that can go wrong around it.

The feature exists to save a non-technical user from building a plan by hand, so the things that
matter are the ones that would quietly make it a lie: chaining the phases, not rewriting the
user's settings, stopping when told, and not wiping a results table mid-run.
"""
import main


def route(city="Berlin", node="Castle", country="Germany", proto="stealth", port=443,
          status="SUCCESS", ping=120, loss=0):
    return {"city": city, "node": node, "country": country, "proto": proto, "port": port,
            "status": status, "ping": ping, "loss": loss, "duration": 1.0}


class QuickApp:
    """App with just what Quick Find touches, and the real methods bound on."""

    start_quick_find = main.App.start_quick_find
    _quick_find_winners = main.App._quick_find_winners
    _start_quick_find_sweep = main.App._start_quick_find_sweep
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


# --- Phase 1 -> Phase 2 chaining ----------------------------------------------------------------

def test_phase_one_chains_into_a_sweep_with_the_ranked_winner_combos():
    app = QuickApp()
    probed = [route(proto="stealth", port=443), route(proto="ikev2", port=500)]
    app._quick_find = {"phase": "probe", "routes": probed}
    app.results = [route(proto="stealth", port=443, ping=120),
                   route(proto="ikev2", port=500, ping=90)]
    _finished(app)

    assert len(app.jobs) == 1, "the sweep must be launched exactly once"
    _plan, opts = app.jobs[0]
    routes = opts["routes"]
    pairs = [(r["proto"], r["port"]) for r in routes]
    assert pairs[0] == ("ikev2", 500), f"the faster route must lead, got {pairs[:2]}"
    assert set(pairs) == {("ikev2", 500), ("stealth", 443)}


def test_chaining_never_touches_the_users_protocol_settings():
    app = QuickApp()
    before_order = list(app.priority_order)
    before_protos = {p: v.get() for p, v in app.protocol_vars.items()}
    before_ports = {p: {port: v.get() for port, v in ports.items()}
                    for p, ports in app.port_vars.items()}

    app._quick_find = {"phase": "probe", "routes": [route()]}
    app.results = [route(proto="wstunnel", port=443)]
    _finished(app)

    assert app.priority_order == before_order
    assert {p: v.get() for p, v in app.protocol_vars.items()} == before_protos
    assert {p: {port: v.get() for port, v in ports.items()}
            for p, ports in app.port_vars.items()} == before_ports


def test_the_sweep_asks_for_stop_on_success_and_no_fresh_prompt():
    app = QuickApp()
    app._quick_find = {"phase": "probe", "routes": [route()]}
    app.results = [route()]
    _finished(app)

    _plan, opts = app.jobs[0]
    assert opts["stop_on_success"] is True
    assert opts["timeout"] <= 25 and opts["ping_count"] <= 4


def test_the_sweep_never_asks_to_start_fresh(monkeypatch):
    app = QuickApp()
    asked = []
    monkeypatch.setattr(main, "ask_yes_no", lambda *a, **k: asked.append(1) or True)
    app._quick_find = {"phase": "probe", "routes": [route()]}
    app.results = [route()]
    _finished(app)
    assert asked == [], "Phase 2 must not put a modal in front of a one-click run"


def test_no_winners_ends_the_run_with_a_message():
    app = QuickApp()
    app._quick_find = {"phase": "probe", "routes": [route()]}
    app.results = [route(status="FAILURE", ping=None)]
    _finished(app)

    assert app.jobs == [], "nothing worked, so nothing should be launched"
    assert app._quick_find is None
    assert main.t("probe_none") in app.toasts, f"expected the no-route warning, got {app.toasts}"


# --- cancellation -------------------------------------------------------------------------------

def test_stop_during_phase_one_never_launches_the_sweep():
    app = QuickApp()
    app._quick_find = {"phase": "probe", "routes": [route()]}
    app.results = [route()]
    _finished(app, stopped=True)

    assert app.jobs == []
    assert app._quick_find is None


def test_a_manual_run_abandons_quick_find():
    app = QuickApp()
    app._quick_find = {"phase": "probe", "routes": [route()]}
    app.start_job(routes=[route()])
    assert app._quick_find is None


def test_a_second_phase_completion_clears_the_state():
    app = QuickApp()
    app._quick_find = {"phase": "sweep"}
    _finished(app)
    assert app._quick_find is None
    assert app.jobs == []


# --- probe early stop ---------------------------------------------------------------------------

def test_the_probe_stops_once_the_target_protocol_count_is_reached(monkeypatch):
    """Two distinct protocols carrying traffic is all Quick Find needs from a server.

    Drives the real _run loop with a worker that reports every route as working, and asserts it
    did not test all 12 when only 2 were needed.
    """
    tested = []

    class ProbeWorker(main.WindscribeWorker):
        def __init__(self):
            super().__init__(app_instance=None)
            self.app = type("A", (), {
                "post": lambda _s, *_a, **_k: None,
                "set_ping": lambda _s, *_a, **_k: None,
                "add_result_row": lambda _s, *_a, **_k: None,
                "set_result_reason": lambda _s, *_a, **_k: None,
                "begin_test": lambda _s, *_a, **_k: None,
                "job_finished": lambda _s, *_a, **_k: None,
                "manual_connect_finished": lambda _s, *_a, **_k: None,
            })()

        def ensure_disconnected(self):
            return True

        def run_cli(self, args, timeout=30):
            if args and args[0] == "connect":
                tested.append(args[-1])
            return 0, "Disconnected"

        def wait_for_connection(self, start_ts, timeout):
            return True, 1.0

        def tunnel_carries_traffic(self, ping_host, ping_count, expected=None):
            return True, {"avg": 100.0, "min": 90.0, "max": 120.0, "loss": 0.0}, None

        def log(self, msg, tag="INFO"):
            pass

        def phase(self, *a, **k):
            pass

    one = {"city": "Berlin", "location": "Castle", "country": "Germany", "is_free": True}
    monkeypatch.setattr(main.LocationManager, "load_locations", staticmethod(lambda: [one]))
    worker = ProbeWorker()
    opts = {
        "routes": [{"city": "Berlin", "node": "Castle", "country": "Germany",
                    "proto": proto, "port": port}
                   for proto, port in main.diag.PROBE_ORDER[:12]],
        "keys": set(), "scoped": True, "resume": False, "timeout": 10, "settle": 0,
        "ping_count": 3, "ping_host": "1.1.1.1", "random_cities": False, "chaos_mode": False,
        "stop_on_success": False, "probe_candidates": None, "profile_name": "Manual",
        "probe_target_protos": 2,
    }
    worker._run({"stealth": [443]}, opts)

    assert len(tested) < 12, f"the probe must stop early, tested {len(tested)} of 12"
    assert len(tested) >= 2


# --- the wiring test that would have caught the first bug ---------------------------------------

def test_start_quick_find_does_not_wipe_its_own_state():
    """start_job used to call _end_quick_find unconditionally, so Phase 1 erased itself."""
    app = QuickApp()
    app.start_quick_find()                       # REAL start_quick_find -> REAL start_job
    assert app.jobs, "Phase 1 never launched"
    assert app._quick_find is not None, \
        "start_job erased the Quick Find state before Phase 1 could use it"
    assert app._quick_find["phase"] == "probe"

    _plan, opts = app.jobs[0]
    assert opts["stop_on_success"] is False, "Phase 1 must not stop at the first success"
    assert opts["timeout"] <= 10 and opts["ping_count"] <= 3
    assert opts["probe_target_protos"] == 2


def test_a_manual_start_job_still_cancels_quick_find():
    app = QuickApp()
    app._quick_find = {"phase": "probe", "routes": [route()]}
    app.start_job(routes=[route()])
    assert app._quick_find is None, "a deliberate manual run must end the chain"


def test_quick_probe_combos_cover_every_major_protocol():
    offered = [(p, port) for p, ports in main.DEFAULT_PROTOCOLS.items() for port in ports]
    combos = main.diag.quick_probe_combos(offered)
    protos = {p for p, _ in combos}
    assert protos == {"wstunnel", "stealth", "udp", "wireguard", "ikev2", "tcp"}, \
        f"a family is missing from the quick probe: {protos}"
    assert len(combos) == 12
    # order is the declared one, not the client's
    assert combos[0] == ("wstunnel", 443)


def test_quick_probe_combos_only_returns_offered_pairs():
    combos = main.diag.quick_probe_combos([("stealth", 443), ("udp", 53)])
    assert combos == [("stealth", 443), ("udp", 53)]


def test_phase_two_runs_shuffled_but_not_chaotic():
    """Phase 2 shuffles servers and keeps the ranked order within each server."""
    app = QuickApp()
    app._quick_find = {"phase": "probe", "routes": [route()]}
    app.results = [route()]
    _finished(app)
    _plan, opts = app.jobs[0]
    assert opts["random_cities"] is True
    assert opts["chaos_mode"] is False, "chaos would shuffle the ranked protocols too"


def test_phase_one_keeps_its_order_deterministic():
    app = QuickApp()
    app.start_quick_find()
    _plan, opts = app.jobs[0]
    assert opts["random_cities"] is False
    assert opts["chaos_mode"] is False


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
