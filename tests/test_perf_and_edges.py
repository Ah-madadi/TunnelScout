"""Performance and edge cases on the real render path.

Both bugs were silent: two identical starred routes rendered as one row, and a star-marked table did
O(rows x stars) string work on every search keystroke.
"""
import main
import pytest

from test_ux_fixes_ui import needs_display


@pytest.fixture(autouse=True)
def no_config_writes(monkeypatch):
    """This module must not persist: the window is shared and config.json is the user's."""
    import main as m
    monkeypatch.setattr(m.App, "save_all_config", lambda self: None, raising=False)


def route(i, proto="ikev2", port=None):
    return {"city": f"C{i}", "node": f"n{i}", "country": "X", "proto": proto,
            "port": port if port is not None else 500 + i, "status": "SUCCESS",
            "duration": 1.0, "ping": 90, "loss": 0}


def reset_shared(real_app):
    """Undo what these tests do to the one window the session shares.

    star_selected() calls save_all_config(), which writes config.json and leaves last_settings behind
    for whatever runs next. Three unrelated tests in other modules failed until this file stopped
    persisting: the window is shared for the session, so one module's writes are visible to the next.
    """
    real_app.starred = []
    real_app.selected_keys = set()
    real_app.results = []


@needs_display
def test_two_identical_starred_routes_both_render(real_app):
    """The iid must come from the row, not from its value.

    render_starred used self.starred.index(r), and list.index() returns the FIRST dict equal to r.
    Two starred routes with the same fields therefore produced the same iid twice, and the second
    silently replaced the first - one row where the user had two.
    """
    real_app.starred = [{"city": "A", "node": "a", "country": "X", "proto": "ikev2", "port": 500,
                         "ping": 1},
                        {"city": "A", "node": "a", "country": "X", "proto": "ikev2", "port": 500,
                         "ping": 1}]
    real_app.set_view("Starred")
    real_app.render_starred()
    real_app.update()
    rows = real_app.starred_tree.get_children()
    assert len(rows) == 2, f"both starred entries must render, got {rows}"
    assert len(set(rows)) == 2, f"and with distinct ids, got {rows}"


@needs_display
def test_a_sorted_starred_view_still_addresses_every_row(real_app):
    # After sorting, each iid must still point at the row it was built from, or unstar/connect act
    # on the wrong entry.
    real_app.starred = [{"city": c, "node": "n", "country": "X", "proto": "ikev2", "port": 500 + i,
                         "ping": 1} for i, c in enumerate(("C", "A", "B"))]
    real_app.set_view("Starred")
    real_app.render_starred()
    real_app.update()
    real_app.on_starred_sort("#0")
    real_app.update()

    rows = real_app.starred_tree.get_children()
    cities = [real_app.starred[int(i)]["city"] for i in rows]
    assert cities == ["A", "B", "C"], f"iids must follow the rows, got {cities}"
    reset_shared(real_app)


@needs_display
def test_results_mark_starred_rows_from_one_key_set(real_app):
    # The whole render must compute the starred keys once, then test membership. Asserted through the
    # visible result - a star in the row name - because that is what the optimisation protects.
    real_app.starred = [route(0), route(2)]
    real_app.results = [route(i) | {"id": i} for i in range(5)]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    names = {iid: real_app.tree.item(iid, "text") for iid in real_app.tree.get_children()}
    # The tree indents the #0 column by two spaces, so the star is not at position 0.
    marked = {iid for iid, text in names.items() if "★" in text}
    assert marked == {"0", "2"}, f"starred rows are 0 and 2, got {marked}"
    reset_shared(real_app)


@needs_display
def test_starring_a_mixed_selection_adds_the_unstarred_ones_in_order(real_app):
    # One action, one direction: a mixed selection is starred whole, and the already-starred row is
    # not duplicated. The old loop rebuilt self.starred per row.
    real_app.starred = [route(0), route(1)]
    real_app.results = [route(i) | {"id": i} for i in range(4)]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    real_app.tree.selection_set(("0", "1", "3"))    # routes 0 and 1 are already starred
    real_app.star_selected(real_app.tree)
    # A mixed selection is starred whole: the unstarred rows are appended, the starred ones are not
    # duplicated, and nothing is removed. The old loop rebuilt self.starred per row.
    ports = sorted(r["port"] for r in real_app.starred)
    assert ports == [500, 501, 503], f"all three starred, no duplicates; got {ports}"
    assert len(real_app.starred) == len({r["port"] for r in real_app.starred})
    # The shared fixture writes config through save_all_config; leave the scope as it was so a later
    # test does not inherit this one's starred list.
    reset_shared(real_app)


@needs_display
def test_unstarring_a_fully_starred_selection_keeps_the_rest(real_app):
    real_app.starred = [route(0), route(1), route(2)]
    real_app.set_view("Starred")
    real_app.render_starred()
    real_app.update()
    rows = real_app.starred_tree.get_children()
    real_app.starred_tree.selection_set(rows[1:])
    real_app.unstar_selected(real_app.starred_tree)
    ports = [r["port"] for r in real_app.starred]
    assert ports == [500], f"only the untouched row survives; got {ports}"
    reset_shared(real_app)


@needs_display
def test_rendering_does_not_recompute_star_keys_per_row(real_app, monkeypatch):
    """The optimisation is about how many keys are built, so count them.

    The behaviour tests above cannot tell the two implementations apart: both mark the same rows. This
    one fails if render_results goes back to calling is_starred() - which rebuilds the row's key and
    then rebuilds every starred key - once per row.
    """
    import main as m

    real_app.starred = [route(i) for i in range(10)]
    real_app.results = [route(i) | {"id": i} for i in range(200)]

    calls = []
    original = m.route_key

    def counting(route_dict):
        calls.append(1)
        return original(route_dict)

    monkeypatch.setattr(m, "route_key", counting)
    real_app.set_view("Results")
    # One render, not two: set_view now draws the tab on the way in when it is stale, so an
    # explicit render_results() here would measure the pass twice and double the count.
    calls.clear()
    real_app.render_results()
    real_app.update()

    # 200 rows + 10 starred keys is the one-pass cost. Per-row is_starred would be 200 x 11 = 2200.
    assert len(calls) <= 260, f"{len(calls)} route_key calls for 200 rows and 10 stars"
    real_app.starred = []
    real_app.results = []


# --- an unreadable results count must never clear the database -------------------------------

def test_an_unreadable_row_count_is_not_zero():
    """A failed count and an empty table look identical if the failure returns 0.

    start_job asks "start fresh?" based on this number and then calls clear_db(). A silent 0 on a
    read error therefore wiped a full sweep without asking - which is why it returns None now.
    """
    import main as m
    import sqlite3
    db = m.DatabaseManager.__new__(m.DatabaseManager)
    db.lock = __import__("threading").RLock()
    db.conn = sqlite3.connect(":memory:")
    db.cursor = db.conn.cursor()
    db.cursor.execute("DROP TABLE IF EXISTS tests")     # make the SELECT fail
    assert db.get_row_count() is None, "an unreadable count must not be reported as 0"


def test_a_readable_row_count_still_returns_its_number():
    import main as m
    import sqlite3
    db = m.DatabaseManager.__new__(m.DatabaseManager)
    db.lock = __import__("threading").RLock()
    db.conn = sqlite3.connect(":memory:")
    db.cursor = db.conn.cursor()
    db.cursor.execute("CREATE TABLE tests (id INTEGER)")
    db.cursor.execute("INSERT INTO tests DEFAULT VALUES")
    assert db.get_row_count() == 1


@needs_display
def test_a_sync_key_without_three_parts_is_skipped_not_fatal(real_app):
    """Driven through the real callback: a malformed key must not abort the sync.

    favourite_keys() is the only producer and always emits three parts, but this callback also appends
    to the starred list and saves - a ValueError here leaves the dialog half-updated and the user
    with nothing.
    """
    real_app.starred = []
    picker = main.LocationPicker(real_app, real_app.locations, set(), lambda *a: None)
    picker.update()
    try:
        picker.favourites = {"Romania|Bucharest|No Vampires", "broken-key"}   # one is malformed
        real_app.toast = lambda *a, **k: None
        picker._favourites_loaded(set(), None)                                # no error from the CLI
    finally:
        picker.destroy()
    cities = [r["city"] for r in real_app.starred]
    assert cities == ["Bucharest"], f"the good key must still sync, got {cities}"
    real_app.starred = []


# --- five bugs found by the independent review ------------------------------------------------

@needs_display
def test_a_dropped_route_renders_instead_of_crashing(real_app):
    """DROPPED is a status the worker really emits: the handshake worked, the tunnel died before a
    ping came back. self.dots had no entry for it, so render_results raised KeyError and the table
    never drew - the app looked frozen after a run that had just measured something."""
    real_app.results = []
    real_app.add_result_row("Cleveland", "King James", "United States", "ikev2", 500,
                            "DROPPED", 12.5, None, None)
    real_app.render_results()                        # must not raise
    assert real_app.tree.get_children(), "the dropped row must be in the table"
    # and it must keep its own colour: falling back to FAILURE would draw a dropped tunnel as a plain
    # failure, which is a different thing from a route that never got a tunnel at all.
    assert "DROPPED" in real_app.dots, "DROPPED needs its own dot, not the FAILURE fallback"
    assert real_app.dots["DROPPED"] != real_app.dots["FAILURE"], \
        "a dropped tunnel is a warning, not a failure"


@needs_display
def test_an_unknown_status_still_draws(real_app):
    """get() not []: one status nobody anticipated must not take the whole table down."""
    real_app.results = []
    real_app.add_result_row("Lima", "Miraflores", "Peru", "udp", 443, "SOMETHING_NEW", 1.0, None, None)
    real_app.render_results()
    assert real_app.tree.get_children()


def test_the_grace_window_starts_now_not_at_the_deadline():
    """A tunnel test that runs past `timeout` must still get its full grace seconds.

    grace_until was start + timeout + CONNECT_GRACE_SECONDS. Once the "(checking the connection)"
    window pushed the clock past start + timeout, that deadline was already in the past, so the very
    next pass fell through to the return and the grace seconds were never actually waited.
    """
    import sys
    sys.path.insert(0, "tests")
    from test_connection_grace import Clock, Waiter, CHECKING, CONNECTED_ONLY, CONNECTING_ONLY

    # 24s of plain attempts, one checking reading that opens a 20s window, then Connected at the end
    seq = [CONNECTING_ONLY] * 24 + [CHECKING] * 20 + [CONNECTED_ONLY] * 6
    clock = Clock(limit=400)
    ok, _ = Waiter(clock, seq).wait_for_connection(0.0, timeout=25)
    assert ok, "a route that connects after the tunnel test must still be reported as connected"
    assert clock.now() > 25 + 4, "and it must have been given a window that started at the grace point"


@needs_display
def test_unstarring_from_the_tab_forgets_the_client_favourite(real_app):
    """The whole path: Delete in the Starred tab must leave client_favs too.

    client_favs is what survives a restart and what the favourites filter reads, so a server that left
    the Starred tab but stayed in client_favs came back on the next start.
    """
    real_app.starred = [{"country": "Romania", "city": "Bucharest", "node": "No Vampires",
                         "proto": "tcp", "port": 443, "ping": 40}]
    real_app.client_favs = {"Romania|Bucharest|No Vampires"}
    real_app.render_starred()
    iid = real_app.starred_tree.get_children()[0]
    real_app.starred_tree.selection_set(iid)
    real_app.unstar_selected(real_app.starred_tree)
    assert real_app.starred == [], "the row must be gone from the starred list"
    assert real_app.client_favs == set(), \
        f"and its client favourite must go with it, got {real_app.client_favs}"


@needs_display
def test_unstarring_one_server_keeps_the_other_favourites(real_app):
    """The cleanup must be surgical: only the server that lost its last route leaves client_favs."""
    real_app.starred = [
        {"country": "Romania", "city": "Bucharest", "node": "No Vampires",
         "proto": "tcp", "port": 443, "ping": 40},
        {"country": "Peru", "city": "Lima", "node": "Miraflores", "proto": "udp", "port": 443,
         "ping": 90},
    ]
    real_app.client_favs = {"Romania|Bucharest|No Vampires", "Peru|Lima|Miraflores"}
    real_app.render_starred()
    iid = real_app.starred_tree.get_children()[0]
    real_app.starred_tree.selection_set(iid)
    real_app.unstar_selected(real_app.starred_tree)
    assert [r["city"] for r in real_app.starred] == ["Lima"], "only the picked row is unstarred"
    assert real_app.client_favs == {"Peru|Lima|Miraflores"}, \
        f"the other favourite must survive, got {real_app.client_favs}"
    real_app.client_favs = set()


def test_a_starred_route_keeps_its_client_favourite():
    class Store:
        starred = [{"country": "Peru", "city": "Lima", "node": "Miraflores", "proto": "", "port": 0}]
        client_favs = {"Peru|Lima|Miraflores"}

    Store.forget_client_favourites = main.App.forget_client_favourites
    Store.forget_client_favourites(Store)
    assert Store.client_favs == {"Peru|Lima|Miraflores"}


@needs_display
def test_a_sync_keeps_servers_starred_from_the_dialog(real_app):
    """_favourites_loaded replaced client_favs with the client's reply. A server starred from the
    dialog is not in that reply, so syncing silently unstarred it."""
    real_app.starred = []
    real_app.client_favs = {"Peru|Lima|Miraflores"}      # starred in the dialog, unknown to the client
    picker = main.LocationPicker(real_app, real_app.locations, set(), lambda *a: None)
    picker.update()
    try:
        real_app.toast = lambda *a, **k: None
        picker._favourites_loaded({"Romania|Bucharest|No Vampires"}, None)
    finally:
        picker.destroy()
    assert real_app.client_favs == {"Romania|Bucharest|No Vampires", "Peru|Lima|Miraflores"}, \
        f"the client's reply must merge, not replace, got {real_app.client_favs}"
    real_app.client_favs = set()
    real_app.starred = []


@needs_display
def test_ctrl_a_in_the_log_tab_selects_the_log(real_app):
    """The Log tab is a tk.Text. is_text_widget did not include tk.Text, so Ctrl+A there ran the table
    handler and selected rows in a widget the user cannot even see."""
    assert main.is_text_widget(real_app.log_box), "the log box is a text widget"
    assert main.is_text_widget(real_app.entry_search), "and so is the search box"


@needs_display
def test_a_routeless_favourite_does_not_break_the_row_menu(real_app):
    """route_key({}) is a KeyError. A synced favourite has no route until it is given one, so opening
    the row menu on it used to close the app."""
    real_app.starred = [{"country": "Peru", "city": "Lima", "node": "Miraflores",
                         "proto": "", "port": 0, "ping": None}]
    real_app.render_starred()
    iid = real_app.starred_tree.get_children()[0]
    real_app.starred_tree.selection_set(iid)
    # show_row_menu reads event.y to decide what was clicked; a bare event object is enough there.
    real_app.show_row_menu(type("E", (), {"y": 0})(), tree=real_app.starred_tree)   # must not raise


@needs_display
def test_test_starred_gives_a_route_to_a_newly_synced_favourite(real_app):
    """A synced favourite has no protocol. Giving it one only when NOTHING else was testable meant
    that as soon as one starred route existed, the newly synced favourites were silently skipped: the
    run tested the old route and reported success, and the new server was never tried."""
    real_app.starred = [
        {"country": "Romania", "city": "Bucharest", "node": "No Vampires",
         "proto": "tcp", "port": 443, "ping": 40},                        # already has a route
        {"country": "Peru", "city": "Lima", "node": "Miraflores",
         "proto": "", "port": 0, "ping": None},                            # freshly synced
    ]
    real_app.get_plan = lambda: {"udp": [443]}
    started = {}
    real_app.start_job = lambda routes=None: started.update(routes=routes)
    real_app.worker.running = True
    real_app.test_starred_routes()
    tested = {(r["city"], r["proto"]) for r in started["routes"]}
    assert ("Lima", "udp") in tested, f"the synced favourite must be given a route, got {tested}"
    assert ("Bucharest", "tcp") in tested, "and the route that already worked must stay"
    real_app.starred = []
    real_app.worker.running = False


@needs_display
def test_unstar_by_context_menu_forgets_the_client_favourite(real_app):
    """Unstar from the row menu goes through star_selected, which was the one path that did not prune
    client_favs: the server kept showing in the favourites filter and came back on the next start."""
    real_app.starred = [{"country": "Romania", "city": "Bucharest", "node": "No Vampires",
                         "proto": "tcp", "port": 443, "ping": 40}]
    real_app.client_favs = {"Romania|Bucharest|No Vampires"}
    real_app.render_starred()
    iid = real_app.starred_tree.get_children()[0]
    real_app.starred_tree.selection_set(iid)
    real_app.star_selected(real_app.starred_tree)      # every selected row is starred -> clears them
    assert real_app.starred == [], "the row must be unstarred"
    assert real_app.client_favs == set(), \
        f"and its client favourite must go with it, got {real_app.client_favs}"


@needs_display
def test_unstar_from_the_hero_card_forgets_the_client_favourite(real_app):
    """The hero card button goes through toggle_favourite, which also did not prune client_favs."""
    route = {"country": "Romania", "city": "Bucharest", "node": "No Vampires",
             "proto": "tcp", "port": 443, "ping": 40, "status": "SUCCESS"}
    real_app.starred = [dict(route)]
    real_app.client_favs = {"Romania|Bucharest|No Vampires"}
    real_app.toggle_favourite(route)                   # already starred -> unstars
    assert real_app.starred == [], "the route must be unstarred"
    assert real_app.client_favs == set(), \
        f"and its client favourite must go with it, got {real_app.client_favs}"


@needs_display
def test_starring_from_the_hero_card_keeps_the_client_favourite(real_app):
    """The other direction: starring must not prune the entry the favourite just created."""
    route = {"country": "Peru", "city": "Lima", "node": "Miraflores",
             "proto": "udp", "port": 443, "ping": 90, "status": "SUCCESS"}
    real_app.starred = []
    real_app.client_favs = {"Peru|Lima|Miraflores"}
    real_app.toggle_favourite(route)                   # not starred -> stars
    assert len(real_app.starred) == 1, "the route must be starred"
    assert real_app.client_favs == {"Peru|Lima|Miraflores"}, \
        f"starring must not drop the favourite, got {real_app.client_favs}"
    real_app.client_favs = set()
    real_app.starred = []

@needs_display
def test_a_starred_row_shows_the_numbers_from_the_current_network(real_app):
    """A row from another network used to win by being tested last."""
    real_app.starred = [{"city": "A", "node": "a", "country": "X", "proto": "ikev2",
                         "port": 500, "ping": 300, "status": "SUCCESS", "net_fp": "B"}]
    real_app.results = [
        {"city": "A", "node": "a", "country": "X", "proto": "ikev2", "port": 500,
         "ping": 80, "status": "SUCCESS", "net_fp": "A"},
        {"city": "A", "node": "a", "country": "X", "proto": "ikev2", "port": 500,
         "ping": 300, "status": "SUCCESS", "net_fp": "B"},
    ]
    real_app._current_net_fp = "A"
    real_app.set_view("Starred")
    real_app.render_starred()
    real_app.update()
    row = real_app.starred_tree.get_children()[0]
    cells = " ".join(str(c) for c in real_app.starred_tree.item(row, "values"))
    assert "80" in cells, f"the current network measured 80, got {cells}"
    assert "300" not in cells, f"another network leaked into the row: {cells}"
