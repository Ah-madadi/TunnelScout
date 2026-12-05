"""The four findings from the independent review: B1, S4, S2, S1.

Each one is reproduced here as the failure it was, so a regression fails a test rather than
silently reaching a user's run.
"""
import contextlib

import main


def loc(i):
    return {"city": f"C{i}", "location": f"N{i}", "country": "X", "continent": "Y", "is_free": False}


LOCS = [loc(i) for i in range(5)]


def result(proto="ikev2", port=500, status="SUCCESS", ping=120):
    return {"country": "Romania", "city": "Bucharest", "node": "No Vampires", "proto": proto,
            "port": port, "ping": ping, "status": status, "duration": 3.0, "loss": 0}


class Bare(main.App):
    def __init__(self, starred=(), client_favs=()):
        self.starred = list(starred)
        self.client_favs = set(client_favs)
        self.toasts = []
        self.saved = 0
        self.locations = LOCS

    toggle_favourite = main.App.toggle_favourite
    is_starred = main.App.is_starred
    starred_keys = main.App.starred_keys
    valid_starred = main.App.valid_starred

    def toast(self, text, kind=None, ms=None):
        self.toasts.append((text, kind))

    def save_all_config(self):
        self.saved += 1

    def worker_running(self):
        return False

    def update_scope_preview(self, user_change=False):
        pass

    def render_hero(self):
        pass

    def render_results(self):
        pass

    def render_starred(self):
        pass


# --- S4: an empty answer is zero favourites, not a failure ---------------------------------------

def test_an_empty_answer_means_no_favourites(monkeypatch):
    # The CLI exiting 0 with no output is a clean "this account has none". Reporting it as a failure
    # showed an error toast on every sync for a user who simply had not starred anything yet.
    w = main.WindscribeWorker.__new__(main.WindscribeWorker)
    w.run_cli = lambda *a, **k: (0, "")
    w.log = lambda *a, **k: None
    favourites, error = w.read_favourites()
    assert favourites == [] and error is None


def test_a_cli_that_never_answered_is_still_a_failure():
    w = main.WindscribeWorker.__new__(main.WindscribeWorker)
    w.run_cli = lambda *a, **k: (-1, "")
    w.log = lambda *a, **k: None
    favourites, error = w.read_favourites()
    assert favourites is None and error


# --- S2: only a route that connected can be starred ----------------------------------------------

def test_a_failed_route_can_now_be_starred():
    # The S2 restriction was removed on request: the user may keep a route that failed and re-test
    # it later with Test Starred.
    app = Bare()
    app.toggle_favourite(result(status="FAILURE"))
    assert len(app.starred) == 1
    assert app.saved == 1


def test_a_successful_route_can_be_starred():
    app = Bare()
    app.toggle_favourite(result(status="SUCCESS"))
    assert len(app.starred) == 1


def test_an_already_starred_route_can_always_be_unstarred():
    # The guard is on adding only. Otherwise a route starred when it did work could never be removed
    # from a stale FAILURE row.
    app = Bare([{"city": "Bucharest", "node": "No Vampires", "country": "Romania",
                 "proto": "ikev2", "port": 500, "ping": 120}])
    app.toggle_favourite(result(status="FAILURE"))
    assert app.starred == []


# --- S1: client favourites are not starred routes ------------------------------------------------

def test_client_favourites_stay_out_of_the_starred_tab():
    # A server favourited in Windscribe has no protocol or port, so it cannot be re-tested.
    app = Bare(client_favs={"Romania|Bucharest|No Vampires"})
    assert app.starred == [], "the Starred tab holds routes, not servers"
    assert app.valid_starred() == []
    # but the location filter still honours it
    assert app.starred_keys() == {"Romania|Bucharest|No Vampires"}


def test_the_filter_sees_both_sources():
    route = {"city": "Bucharest", "node": "No Vampires", "country": "Romania", "proto": "ikev2",
             "port": 500, "ping": 120}
    app = Bare([route], client_favs={"Thailand|Bangkok|Lumphini"})
    assert app.starred_keys() == {"Romania|Bucharest|No Vampires",
                                  "Thailand|Bangkok|Lumphini"}


def test_only_routes_with_a_protocol_are_testable():
    app = Bare([{"city": "A", "node": "a", "country": "X", "proto": "ikev2", "port": 500, "ping": 1},
                {"city": "B", "node": "b", "country": "X", "proto": "", "port": 0, "ping": None}])
    assert [r["city"] for r in app.valid_starred()] == ["A"]


# --- persistence of both lists -------------------------------------------------------------------

def test_both_lists_are_persisted_separately():
    d = main.ConfigManager.default_settings()
    assert d["starred_routes"] == [] and d["client_favourites"] == []


# --- B1: an empty scope must never become a full sweep --------------------------------------------

def build(opts):
    # Patched as a context manager on purpose: assigning straight onto the class used to leak a
    # fake server list into every later test in the session, which surfaced as an unrelated
    # module failing a few hundred tests away.
    with _fake_locations():
        w = main.WindscribeWorker.__new__(main.WindscribeWorker)
        return w._build_tasks({"ikev2": [500]}, dict({"random_cities": False, "chaos_mode": False}, **opts))


@contextlib.contextmanager
def _fake_locations():
    saved = main.LocationManager.load_locations
    main.LocationManager.load_locations = staticmethod(lambda: LOCS)
    try:
        yield
    finally:
        main.LocationManager.load_locations = saved


def test_an_empty_scoped_selection_queues_nothing():
    locations, tasks = build({"keys": set(), "scoped": True})
    assert locations == [] and tasks == []


def test_an_empty_unscoped_selection_still_means_every_server():
    locations, _ = build({"keys": set()})
    assert len(locations) == 5


# --- S1, the other half: what the sync button writes ------------------------------------------

class SyncPicker:
    """Just enough of LocationPicker to run _favourites_loaded."""

    def __init__(self, app):
        self.app = app
        self.favourites = set()
        self.btn_fav = type("B", (), {"configure": lambda *a, **k: None})()

    def winfo_exists(self):
        return True

    def render(self):
        pass

    _favourites_loaded = main.LocationPicker._favourites_loaded


def test_syncing_from_the_client_makes_the_server_visible_and_starred():
    # On request, a synced favourite now appears in the Starred tab as a protocol-less entry, so the
    # user can see it and Test Starred can give it a route.
    app = Bare()
    picker = SyncPicker(app)
    picker._favourites_loaded({"Thailand|Bangkok|Lumphini"}, None)
    assert len(app.starred) == 1, "the synced server must be visible in the Starred tab"
    assert app.starred[0]["proto"] == "", "with no protocol: nothing has tested it yet"
    assert app.client_favs == {"Thailand|Bangkok|Lumphini"}
    assert app.saved == 1


def test_syncing_preserves_existing_starred_routes():
    route = {"city": "Bucharest", "node": "No Vampires", "country": "Romania", "proto": "ikev2",
             "port": 500, "ping": 151}
    app = Bare([route])
    picker = SyncPicker(app)
    picker._favourites_loaded({"Thailand|Bangkok|Lumphini"}, None)
    assert len(app.starred) == 2
    assert app.starred[0]["proto"] == "ikev2", "the tested route keeps its protocol"


def test_syncing_twice_does_not_duplicate_the_same_server():
    app = Bare()
    picker = SyncPicker(app)
    picker._favourites_loaded({"Thailand|Bangkok|Lumphini"}, None)
    picker._favourites_loaded({"Thailand|Bangkok|Lumphini"}, None)
    assert len(app.starred) == 1, "a second sync must not add the same server again"
