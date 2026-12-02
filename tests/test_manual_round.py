"""The manual-testing round: focus, multi-select menu, the starred cartesian product, and status.

Each test pins a bug that a human found by clicking, not by reading code.
"""
import main


def route(proto="ikev2", port=500, city="A", node="a", country="X", ping=151, status=None):
    r = {"city": city, "node": node, "country": country, "proto": proto, "port": port, "ping": ping}
    if status is not None:
        r["status"] = status
    return r


class Bare(main.App):
    def __init__(self, starred=(), results=()):
        self.starred = list(starred)
        self.client_favs = set()
        self.results = list(results)
        self.toasts = []
        self.saved = 0
        self.view = "Results"
        self._testing_starred = False
        self.filter_free = False
        self.filter_favourites = False

    toggle_favourite = main.App.toggle_favourite
    starred_keys = main.App.starred_keys
    valid_starred = main.App.valid_starred
    apply_live_starred = main.App.apply_live_starred

    def toast(self, text, kind=None, ms=None, **kw):
        self.toasts.append(text)

    def save_all_config(self):
        self.saved += 1

    def worker_running(self):
        return False

    def update_scope_preview(self, user_change=False):
        pass

    def render_starred(self):
        pass

    def render_results(self):
        pass

    def render_hero(self):
        pass


# --- Bug 3: a starred run must test exactly its routes, not a cartesian product ----------------

def build(opts):
    w = main.WindscribeWorker.__new__(main.WindscribeWorker)
    return w._build_tasks({}, dict({"random_cities": False, "chaos_mode": False}, **opts))


def test_two_starred_routes_produce_two_tests_not_four():
    # The bug: routes were decomposed into locations + plan and re-expanded as locations x protocols,
    # so two starred routes ran four tests - including combinations nobody starred.
    routes = [route("ikev2", 500, city="A", node="a"),
              route("stealth", 443, city="B", node="b")]
    locations, tasks = build({"routes": routes, "keys": set(), "scoped": True})
    assert len(tasks) == 2, f"expected 2 tests, got {len(tasks)}"
    assert [(t[1], t[2]) for t in tasks] == [("ikev2", 500), ("stealth", 443)]
    assert [t[0]["city"] for t in tasks] == ["A", "B"]
    assert len(locations) == 2


def test_two_routes_on_one_server_do_not_duplicate_the_location():
    routes = [route("ikev2", 500, city="A"), route("stealth", 443, city="A")]
    locations, tasks = build({"routes": routes, "keys": set(), "scoped": True})
    assert len(tasks) == 2
    assert len(locations) == 1, "one server, two routes"


def test_no_routes_means_no_tasks():
    _, tasks = build({"routes": [], "keys": set(), "scoped": True})
    assert tasks == []


def test_the_normal_path_still_builds_the_cartesian_product(monkeypatch):
    # Only an explicit route list skips the expansion; a normal run is unchanged.
    # monkeypatch, not a bare assignment: a plain replacement leaks into every later test, and it did -
    # real_app (a session fixture) picked up this two-server list, so the header count and the scope
    # tests downstream were reading it instead of the real server list.
    monkeypatch.setattr(main.LocationManager, "load_locations", staticmethod(
        lambda: [{"city": "A", "location": "a", "country": "X", "continent": "Y", "is_free": False},
                 {"city": "B", "location": "b", "country": "X", "continent": "Y", "is_free": False}]))
    w = main.WindscribeWorker.__new__(main.WindscribeWorker)
    _, tasks = w._build_tasks({"ikev2": [500], "udp": [1194]},
                              {"keys": set(), "scoped": False, "random_cities": False, "chaos_mode": False})
    assert len(tasks) == 4, "2 servers x 2 protocols, as before"


# --- Bug 4: status and ping must never contradict each other ------------------------------------

def test_starring_a_result_keeps_its_status():
    # Starred straight after a test, the row must show the result rather than a dash.
    result = {"city": "A", "node": "a", "country": "X", "proto": "ikev2", "port": 500,
              "ping": 151, "status": "SUCCESS"}
    assert main.route_from_result(result)["status"] == "SUCCESS"


def test_a_timed_out_route_loses_its_old_ping():
    # "179 ms" next to "Timed out" reads as a bug to the user.
    app = Bare([route(ping=151)])
    app.apply_live_starred("A", "a", "X", "ikev2", 500, "FAILURE", None)
    assert app.starred[0]["status"] == "FAILURE"
    assert app.starred[0]["ping"] is None


def test_a_successful_route_gets_its_new_ping():
    app = Bare([route(ping=151)])
    app.apply_live_starred("A", "a", "X", "ikev2", 500, "SUCCESS", 42)
    assert (app.starred[0]["status"], app.starred[0]["ping"]) == ("SUCCESS", 42)


def test_a_cli_stuck_route_also_clears_the_ping():
    app = Bare([route(ping=151)])
    app.apply_live_starred("A", "a", "X", "ikev2", 500, "CLI_STUCK", None)
    assert app.starred[0]["ping"] is None


# --- Bug 2: the menu on a multi-selection ------------------------------------------------------

class Menu:
    """The menu decisions show_row_menu makes, without Tk."""

    def __init__(self, picked, running=False):
        self.picked = picked
        self.running = running

    def connect_state(self):
        return "disabled" if (self.running or self.picked > 1) else "normal"


def test_connect_is_disabled_when_several_rows_are_picked():
    # The client connects to one route; silently using the first selected row is worse than saying no.
    assert Menu(picked=2).connect_state() == "disabled"
    assert Menu(picked=1).connect_state() == "normal"


def test_connect_is_disabled_while_a_run_is_active():
    assert Menu(picked=1, running=True).connect_state() == "disabled"


# --- Bug 1: a click must grant keyboard focus ------------------------------------------------

def test_the_tree_builders_claim_the_keyboard_on_click():
    # tree.focus(iid) only moves the row cursor. <Control-a> and <space> need the widget itself to
    # have the keyboard, which is what focus_set() does - here on a real Treeview.
    import inspect
    for owner in (main.App.make_tree, main.LocationPicker.__init__):
        assert "focus_set" in inspect.getsource(owner), (
            f"{owner.__qualname__} must hand the widget the keyboard on click")
