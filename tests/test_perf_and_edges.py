"""Performance and edge cases on the real render path.

Both bugs were silent: two identical starred routes rendered as one row, and a star-marked table did
O(rows x stars) string work on every search keystroke.
"""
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
    real_app.render_results()
    real_app.update()

    # 200 rows + 10 starred keys is the one-pass cost. Per-row is_starred would be 200 x 11 = 2200.
    assert len(calls) <= 260, f"{len(calls)} route_key calls for 200 rows and 10 stars"
    real_app.starred = []
    real_app.results = []
