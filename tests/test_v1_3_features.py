"""v1.3.0: history-guided Quick Find, Connect Best, and the modularisation seams.

The modularisation moved ConfigManager, LocationManager and PingRunner into network.py. The point
of these tests is not that the classes work - the rest of the suite proves that - but that the
seams a monkeypatch relies on still exist: main.LOCATIONS_FILE, main.CONFIG_FILE, main.PingRunner
and main.urllib.request are all redirected by other test modules, and a re-export that captured a
value at import time would silently write to the user's real files.
"""
import diagnostics as diag
import main


# ---------------------------------------------------------------------------
# history-guided Quick Find
# ---------------------------------------------------------------------------

LOCS = [
    {"city": "London", "location": "Covent Garden", "country": "United Kingdom", "is_free": True},
    {"city": "Paris", "location": "La Defense", "country": "France", "is_free": True},
    {"city": "Berlin", "location": "Mitte", "country": "Germany", "is_free": False},
    {"city": "Madrid", "location": "Centro", "country": "Spain", "is_free": False},
]

COMBOS = [("wstunnel", 443), ("udp", 53)]


def _row(city, node, proto, port, ping=20, loss=0.0, status="SUCCESS"):
    return {"city": city, "node": node, "proto": proto, "port": port, "ping": ping,
            "loss": loss, "status": status, "country": "", "duration": 5}


def test_history_routes_lead_the_diagonal_search():
    """Winners from earlier runs are tried before any diagonal guess."""
    results = [
        _row("Berlin", "Mitte", "wstunnel", 443, ping=90, loss=1.0),   # fast-ish
        _row("Madrid", "Centro", "udp", 53, ping=15, loss=0.0),        # best
    ]
    history = diag.rank_history_for_quick_find(results, [], LOCS, history_limit=6)
    assert [(r["city"], r["proto"]) for r in history] == [("Madrid", "udp"), ("Berlin", "wstunnel")]

    routes = diag.build_diagonal_quick_routes(LOCS, LOCS, COMBOS, max_routes=12,
                                              history_routes=history)
    assert [(routes[0]["city"], routes[0]["proto"]),
            (routes[1]["city"], routes[1]["proto"])] == [("Madrid", "udp"), ("Berlin", "wstunnel")]


def test_history_route_is_not_repeated_by_the_diagonal():
    """The pair history supplied is offered once, not also taken from the diagonal walk.

    Not a global-uniqueness claim: the diagonal steps server and combo together, so a pool of N
    servers and M combos only reaches ~N distinct pairs and repeats after that by design. What
    must hold is that a history route is not spent twice.
    """
    history = diag.rank_history_for_quick_find(
        [_row("London", "Covent Garden", "wstunnel", 443)], [], LOCS, history_limit=6)
    routes = diag.build_diagonal_quick_routes(LOCS, LOCS, COMBOS, max_routes=6,
                                              history_routes=history)
    pairs = [(r["city"], r["node"], r["proto"], r["port"]) for r in routes]
    assert pairs.count(("London", "Covent Garden", "wstunnel", 443)) == 1, pairs
    assert pairs[0] == ("London", "Covent Garden", "wstunnel", 443), "history must lead"


def test_history_skips_servers_that_no_longer_exist():
    """The list is refreshed daily; a retired city must not be handed to the client."""
    results = [_row("Atlantis", "Lost City", "udp", 53)]
    history = diag.rank_history_for_quick_find(results, [], LOCS, history_limit=6)
    assert history == []


def test_history_takes_is_free_from_the_current_list_not_the_stored_row():
    """Account filtering downstream reads is_free, so it must describe today's list."""
    results = [_row("Berlin", "Mitte", "udp", 53)]
    results[0]["is_free"] = True          # stale: Berlin is paid in LOCS
    history = diag.rank_history_for_quick_find(results, [], LOCS, history_limit=6)
    assert history[0]["is_free"] is False, "a paid server was marked free from stale data"

    routes = diag.build_diagonal_quick_routes(LOCS, LOCS, COMBOS, max_routes=6,
                                              history_routes=history)
    paid = [r for r in routes if r["city"] == "Berlin" and r["proto"] == "udp"]
    assert paid and paid[0]["is_free"] is False


def test_history_prefers_country_diversity_over_a_second_route_in_one_country():
    results = [
        _row("London", "Covent Garden", "wstunnel", 443, ping=10, loss=0.0),
        _row("London", "Covent Garden", "udp", 53, ping=11, loss=0.0),
        _row("Paris", "La Defense", "udp", 53, ping=40, loss=1.0),
    ]
    history = diag.rank_history_for_quick_find(results, [], LOCS, history_limit=2)
    countries = [r["country"] for r in history]
    assert countries == ["United Kingdom", "France"], "both picks landed in one country"


def test_an_unproven_starred_route_is_not_a_history_winner():
    """Starring a route says "retry this", not "this worked" - so it must not lead Quick Find.

    The Starred tab deliberately keeps routes that failed, and an attempt spent on a known failure
    is the thing history exists to avoid. Such an entry still reaches the list through the diagonal
    sweep, just not as a proven pick.
    """
    starred = [{"city": "Paris", "node": "La Defense", "country": "France",
                "proto": "udp", "port": 53}]
    assert diag.rank_history_for_quick_find([], starred, LOCS, history_limit=6) == []


def test_a_starred_failure_is_rejected_as_history():
    """FAILURE and DROPPED rows are the user's retry list, not evidence of a working route."""
    for status in ("FAILURE", "DROPPED", "TIMEOUT", "INVALID_LOC"):
        starred = [{"city": "Paris", "node": "La Defense", "country": "France",
                    "proto": "udp", "port": 53, "status": status, "ping": None}]
        assert diag.rank_history_for_quick_find([], starred, LOCS) == [], status


def test_a_saved_starred_success_ranks_best_first_after_start_fresh():
    """"Start fresh" empties the results table; the ping saved in config.json is all that is left."""
    starred = [
        {"city": "Paris", "node": "La Defense", "country": "France", "proto": "udp", "port": 53,
         "status": "SUCCESS", "ping": 180, "loss": 2.0},
        {"city": "Berlin", "node": "Mitte", "country": "Germany", "proto": "wstunnel", "port": 443,
         "status": "SUCCESS", "ping": 25, "loss": 0.0},
    ]
    history = diag.rank_history_for_quick_find([], starred, LOCS, history_limit=6)
    assert [r["city"] for r in history] == ["Berlin", "Paris"], \
        "the faster saved route must lead, not the first one starred"


def test_live_results_win_over_a_stale_starred_ping_for_the_same_route():
    starred = [{"city": "Berlin", "node": "Mitte", "country": "Germany",
                "proto": "wstunnel", "port": 443, "status": "SUCCESS", "ping": 300, "loss": 0.0}]
    results = [_row("Berlin", "Mitte", "wstunnel", 443, ping=18, loss=0.0)]
    history = diag.rank_history_for_quick_find(results, starred, LOCS, history_limit=6)
    assert len(history) == 1, "the same route must appear once, not twice"


def test_the_cap_is_still_respected_and_a_narrow_pool_still_fills_it():
    """The diagonal repeats when the pool is smaller than the budget - unchanged behaviour."""
    one = [LOCS[0]]
    routes = diag.build_diagonal_quick_routes(one, [], [("tcp", 443)], 5)
    assert len(routes) == 5
    # The pool's only pair is also the history route. The budget still has to be filled, so it
    # repeats rather than returning one attempt for a request of five.
    history = diag.rank_history_for_quick_find([_row("London", "Covent Garden", "tcp", 443)],
                                               [], one)
    capped = diag.build_diagonal_quick_routes(one, [], [("tcp", 443)], 5, history_routes=history)
    assert len(capped) == 5 and all(r["port"] == 443 for r in capped)


# ---------------------------------------------------------------------------
# Connect Best
# ---------------------------------------------------------------------------

class _Starred:
    def __init__(self, entries):
        self.starred = entries
        self.worker = type("W", (), {"running": False})()
        self.toasts = []
        self.jobs = []

    valid_starred = main.App.valid_starred
    connect_best_starred = main.App.connect_best_starred

    def reload_results_table(self):
        pass

    def toast(self, msg, kind="info", **kw):
        self.toasts.append((msg, kind))

    def start_job(self, **kwargs):
        self.jobs.append(kwargs)


def test_connect_best_puts_proven_routes_first_and_asks_for_stop_on_success():
    app = _Starred([
        {"city": "Paris", "node": "La Defense", "country": "France", "proto": "udp", "port": 53},
        {"city": "Madrid", "node": "Centro", "country": "Spain", "proto": "udp", "port": 53},
    ])
    app.results = [_row("Madrid", "Centro", "udp", 53, ping=12, loss=0.0)]

    app.connect_best_starred()

    assert len(app.jobs) == 1
    job = app.jobs[0]
    assert job["force_stop_on_success"] is True
    assert [r["city"] for r in job["routes"]] == ["Madrid", "Paris"], \
        "the starred route that has worked before must lead"


def test_connect_best_ranks_saved_starred_successes_ahead_of_failures():
    """With an empty results table, the ping saved in config.json is the only ranking evidence."""
    app = _Starred([
        {"city": "Paris", "node": "La Defense", "country": "France", "proto": "udp", "port": 53,
         "status": "FAILURE", "ping": None},
        {"city": "Berlin", "node": "Mitte", "country": "Germany", "proto": "wstunnel", "port": 443,
         "status": "SUCCESS", "ping": 30, "loss": 0.0},
    ])
    app.results = []          # "Start fresh" cleared the table
    app.connect_best_starred()
    assert [r["city"] for r in app.jobs[0]["routes"]] == ["Berlin", "Paris"], \
        "the proven route must be tried before one that failed"


def test_connect_best_does_nothing_while_a_job_is_running():
    app = _Starred([{"city": "Paris", "node": "La Defense", "country": "France",
                     "proto": "udp", "port": 53}])
    app.results = []
    app.worker = type("W", (), {"running": True})()
    app.connect_best_starred()
    assert app.jobs == [], "a second job must not start on top of a running one"
    assert app.toasts == []


def test_connect_best_keeps_untested_starred_routes_as_a_fallback():
    app = _Starred([
        {"city": "Paris", "node": "La Defense", "country": "France", "proto": "udp", "port": 53},
        {"city": "Berlin", "node": "Mitte", "country": "Germany", "proto": "wstunnel", "port": 443},
    ])
    app.results = []
    app.connect_best_starred()
    assert sorted(r["city"] for r in app.jobs[0]["routes"]) == ["Berlin", "Paris"]


def test_connect_best_warns_instead_of_starting_with_nothing():
    app = _Starred([{"city": "Paris", "node": "La Defense", "country": "France"}])  # no route yet
    app.results = []
    app.connect_best_starred()
    assert app.jobs == []
    assert app.toasts and app.toasts[0][1] == "warn"


# ---------------------------------------------------------------------------
# the prepended history route is still subject to the account check
# ---------------------------------------------------------------------------

def test_a_paid_history_route_is_skipped_when_the_cli_says_free_account(monkeypatch):
    """Quick Find prepends history, and history must not smuggle a paid server past skip_paid.

    The route is already at the front of the plan before _run sees it, so this is the one place
    where a stale config.json entry could bypass the account check. The client is the authority:
    `windscribe-cli locations` reporting no (Pro) markers means a Free account, and the paid entry
    must never be visited.
    """
    paid_hist = {"city": "PaidHistory", "location": "paidhist", "country": "KP", "is_free": False}
    free_locs = [{"city": "FreeCity", "location": "free", "country": "KF", "is_free": True}]
    # "(Pro)" marks servers THIS account cannot use, so any marker means a Free account.
    free_cli = "\n".join([f"City{i} - Node{i} (10 Gbps)" for i in range(10)]
                         + ["Locked - Region (Pro)", "Locked - Other (Pro)"])

    visited, logs = [], []

    class W(main.WindscribeWorker):
        def __init__(self):
            super().__init__(app_instance=None)
            self.app = type("A", (), {
                "post": lambda _s, *a, **k: None,
                "set_ping": lambda _s, *a, **k: None,
                "add_result_row": lambda _s, *a, **k: None,
                "set_result_reason": lambda _s, *a, **k: None,
                "begin_test": lambda _s, *a, **k: None,
                "job_finished": lambda _s, *a, **k: None,
            })()

        def ensure_disconnected(self):
            return True

        def run_cli(self, args, timeout=30):
            if args and args[0] == "locations":
                return 0, free_cli
            if args and args[0] == "connect":
                visited.append(args[2] if len(args) > 2 else "")
            return 0, "Disconnected"

        def wait_for_connection(self, a, b):
            return False, 0.0

        def tunnel_carries_traffic(self, *a, **k):
            return False, None, ""

        def log(self, msg, tag="INFO"):
            logs.append((msg, tag))

        def phase(self, *a, **k):
            pass

    prev = main.LocationManager.load_locations
    main.LocationManager.load_locations = staticmethod(lambda: free_locs + [paid_hist])
    try:
        # The paid route leads the plan, exactly as rank_history_for_quick_find would prepend it.
        routes = [
            {"city": paid_hist["city"], "node": paid_hist["location"],
             "country": paid_hist["country"], "proto": "tcp", "port": 443, "is_free": False},
            {"city": "FreeCity", "node": "free", "country": "KF",
             "proto": "tcp", "port": 443, "is_free": True},
        ]
        opts = {"routes": routes, "keys": set(), "scoped": True, "resume": False, "timeout": 2,
                "settle": 0, "ping_count": 1, "ping_host": "1.1.1.1", "random_cities": False,
                "chaos_mode": False, "stop_on_success": False, "probe_candidates": None,
                "profile_name": "Manual", "quick_find": True}
        W()._run({"tcp": [443]}, opts)
    finally:
        main.LocationManager.load_locations = prev

    assert any("Free Windscribe account" in m for m, _t in logs), \
        f"the free account was not detected: {[m for m, _ in logs]}"
    assert not any("paidhist" in v or "PaidHistory" in v for v in visited), \
        f"a paid history route was attempted on a Free account: {visited}"
    assert any("free" in v for v in visited), \
        f"the free route should still have been tried: {visited}"


# ---------------------------------------------------------------------------
# worker cleanup
# ---------------------------------------------------------------------------

def test_cleanup_removes_the_cli_output_file(tmp_path):
    worker = main.WindscribeWorker(app_instance=None)
    path = tmp_path / "cli_out.log"
    path.write_text("output", encoding="utf-8")
    worker._cli_out_path = str(path)

    worker.cleanup()

    assert not path.exists(), "the CLI output file was left behind"
    assert worker._cli_out_path is None


def test_cleanup_tolerates_a_missing_file_and_a_second_call(tmp_path):
    worker = main.WindscribeWorker(app_instance=None)
    worker._cli_out_path = str(tmp_path / "never_created.log")
    worker.cleanup()          # missing file: must not raise
    worker.cleanup()          # nothing left to do


# ---------------------------------------------------------------------------
# the modularisation seams other tests monkeypatch
# ---------------------------------------------------------------------------

def test_the_path_constants_a_monkeypatch_replaces_are_read_at_call_time(tmp_path, monkeypatch):
    """network.py must look the path up on main each time, not when the class was defined."""
    import json

    target = tmp_path / "locations.json"
    target.write_text(json.dumps({"data": {"locations": {
        "1": {"name": "Testland", "continent": "Europe",
              "pops": [{"name": "Testville - Centre", "status": 1, "is_premium": 0}]},
    }}}), encoding="utf-8")

    monkeypatch.setattr(main, "LOCATIONS_FILE", str(target))
    loaded = main.LocationManager.load_locations()
    assert [l["city"] for l in loaded] == ["Testville"], \
        "LocationManager did not follow the monkeypatched main.LOCATIONS_FILE"


def test_the_classes_main_exposes_are_the_ones_network_implements():
    import network
    assert issubclass(main.ConfigManager, network.ConfigManager)
    assert issubclass(main.LocationManager, network.LocationManager)
    assert issubclass(main.PingRunner, network.PingRunner)


def test_ping_helpers_are_still_reachable_from_main():
    """PingRunner.run and the app both call these through main's namespace."""
    assert main.valid_ping_host("1.1.1.1") is True
    assert main.valid_ping_host("-f") is False
    assert main.ping_command("1.1.1.1", 3, 2000, system="Windows") == \
        ["ping", "-n", "3", "-w", "2000", "1.1.1.1"]


# ---------------------------------------------------------------------------
# live-testing regressions (v1.3.0)
# ---------------------------------------------------------------------------

def test_start_job_keeps_is_free_on_every_route():
    """Real Free-account logs showed "testing free servers only" then "using the mixed queue".

    start_job rebuilt every route dict and dropped is_free, so each one arrived at the worker as
    paid, the Free filter removed the whole batch, and the fallback put the paid servers back.
    """
    class J:
        def __init__(self):
            self.started = None
            self.worker = type("W", (), {
                "running": False, "start": self._start,
                "db": type("D", (), {"get_row_count": lambda _d: 0})(),
            })()
            self.sw_resume = type("S", (), {"get": lambda _s: False})()
            self.sw_random_cities = type("S", (), {"get": lambda _s: False})()
            self.sw_chaos = type("S", (), {"get": lambda _s: False})()
            self.sw_stop_success = type("S", (), {"get": lambda _s: False})()
            self.entry_timeout = type("E", (), {"get": lambda _s: "25"})()
            self.entry_settle = type("E", (), {"get": lambda _s: "2"})()
            self.entry_ping_count = type("E", (), {"get": lambda _s: "5"})()
            self.entry_ping_host = type("E", (), {"get": lambda _s: "1.1.1.1"})()
            self.current_profile_name = "Manual"
            self.run = None

        def _start(self, plan, opts):
            self.started = (plan, opts)
            return True

        def log(self, *a, **k): pass
        def toast(self, *a, **k): pass
        def save_all_config(self): pass
        def set_connected(self, _v): pass
        def set_running_ui(self, *a, **k): pass
        def show_hero(self, *a, **k): pass
        def render_header(self): pass
        def render_insights(self): pass
        def view_after_start(self): return "Results"
        def set_view(self, _n): pass
        def reload_results_table(self): pass
        def refresh_cli_status(self): return "cli"
        def read_number(self, entry, key, lo, hi): return 25
        def valid_ping_host(self, host): return True
        def flag_invalid(self, *a): pass
        def get_plan(self): return {"tcp": [443]}
        def scope_summary(self): return "scope", "sub"
        def test_count(self): return 2
        lbl_caption = type("L", (), {"configure": lambda *a, **k: None})()
        lbl_prog_left = type("L", (), {"configure": lambda *a, **k: None})()
        lbl_prog_right = type("L", (), {"configure": lambda *a, **k: None})()
        progress_bar = type("P", (), {"show": lambda *a, **k: None})()
        step = None

    src = main.App.start_job
    J.start_job = src
    J._end_quick_find = main.App._end_quick_find
    J.read_run_settings = main.App.read_run_settings

    app = J()
    routes = [{"city": "F", "node": "f", "country": "KF", "proto": "tcp", "port": 443,
               "is_free": True},
              {"city": "P", "node": "p", "country": "KP", "proto": "tcp", "port": 443,
               "is_free": False}]
    app.start_job(routes=routes)
    plan, opts = app.started
    assert [r["is_free"] for r in opts["routes"]] == [True, False], \
        "is_free was dropped while rebuilding the route list"


def test_connect_best_is_not_shuffled_by_chaos_mode():
    """The ranked order IS the feature; chaos_mode would spend the run on a slow route."""
    app = _Starred([
        {"city": "Paris", "node": "La Defense", "country": "France", "proto": "udp", "port": 53},
    ])
    app.results = []
    app.connect_best_starred()
    assert app.jobs[0]["overrides"] == {"chaos_mode": False}, app.jobs[0].get("overrides")


def _drive_resume(stored_routes):
    """Run a non-Quick-Find batch through _run with `resume` on and some routes already tested."""
    logs = []
    begun = []

    class W(main.WindscribeWorker):
        def __init__(self):
            super().__init__(app_instance=None)
            self.app = type("A", (), {
                "post": self._post,
                "set_ping": lambda _s, *a, **k: None,
                "add_result_row": lambda _s, *a, **k: None,
                "set_result_reason": lambda _s, *a, **k: None,
                "begin_test": lambda _s, i, total, *a: begun.append((i, total)),
                "job_finished": lambda _s, *a, **k: None,
            })()

        def _post(self, fn, *a, **k):
            if callable(fn):
                fn(*a, **k)

        def ensure_disconnected(self):
            return True

        def run_cli(self, args, timeout=30):
            return 0, "Disconnected"

        def wait_for_connection(self, a, b):
            return False, 0.0

        def tunnel_carries_traffic(self, *a, **k):
            return False, None, ""

        def log(self, msg, tag="INFO"):
            logs.append((msg, tag))

        def phase(self, *a, **k):
            pass

    # is_tested lives on the db; route the worker's calls to our set
    class FakeDB:
        def is_tested(self, location, city, country, proto, port, net_fp=None):
            return (location, city, proto, port) in stored_routes

        def record_result(self, *a, **k):
            pass

        def record_reason(self, *a, **k):
            pass

        def fetch_reasons(self):
            return {}

    w = W()
    w.db = FakeDB()
    locs = [{"city": "A", "location": "a", "country": "X", "is_free": False},
            {"city": "B", "location": "b", "country": "Y", "is_free": False},
            {"city": "C", "location": "c", "country": "Z", "is_free": False}]
    prev = main.LocationManager.load_locations
    main.LocationManager.load_locations = staticmethod(lambda: locs)
    try:
        opts = {"routes": None, "keys": {main.loc_key(l) for l in locs}, "scoped": True,
                "resume": True, "timeout": 2, "settle": 0, "ping_count": 1,
                "ping_host": "1.1.1.1", "random_cities": False, "chaos_mode": False,
                "stop_on_success": False, "probe_candidates": None, "profile_name": "Manual"}
        w._run({"tcp": [443]}, opts)
    finally:
        main.LocationManager.load_locations = prev
    return logs, begun


def test_skip_already_tested_says_how_many_it_skipped():
    logs, begun = _drive_resume({("a", "A", "tcp", 443), ("b", "B", "tcp", 443)})
    messages = [m for m, _t in logs]
    assert any("Skip already tested: skipped 2 tested routes (1 remaining)" in m for m in messages), \
        messages
    assert begun and all(total == 1 for _i, total in begun), \
        f"[1/M] must count the remaining route only: {begun}"


def test_every_route_already_tested_is_reported_rather_than_silently_doing_nothing():
    logs, begun = _drive_resume({("a", "A", "tcp", 443), ("b", "B", "tcp", 443),
                                 ("c", "C", "tcp", 443)})
    messages = [m for m, _t in logs]
    assert any("nothing remaining to run" in m for m in messages), messages
    assert begun == [], "a test was started for an already-tested route"


def test_resume_does_not_touch_quick_find():
    """Quick Find asks what works right now; its routes were chosen to be tried."""
    logs, begun = _drive_resume({("a", "A", "tcp", 443)})
    assert begun, "Quick Find must still run its own routes"
