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


def test_untested_starred_routes_still_get_a_chance_after_the_winners():
    starred = [{"city": "Paris", "node": "La Defense", "country": "France",
                "proto": "udp", "port": 53}]
    history = diag.rank_history_for_quick_find([], starred, LOCS, history_limit=6)
    assert len(history) == 1 and history[0]["city"] == "Paris"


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
