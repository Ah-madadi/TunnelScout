"""The behaviours behind the UX round, driven through a real App.

The unit tests in test_ux_fixes.py call copies of the logic. That is not enough here: three of the
four fixes are one-line guards inside methods that touch the tree and the config, and a mutation of
each one survived a suite built on copies. These build the actual window, where the guard is what
runs.

Skipped where there is no display.
"""
import os
import sys

import pytest

needs_display = pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
    reason="building a real Tk window needs a display",
)


def route(city="Bucharest", node="No Vampires", proto="ikev2", port=500, ping=151):
    return {"city": city, "node": node, "country": "Romania", "proto": proto, "port": port, "ping": ping}


@pytest.fixture(autouse=True)
def empty(real_app):
    real_app.starred = []
    real_app.results = []
    real_app.view = "Results"
    real_app.starred_sort_col = None
    real_app.starred_sort_desc = False


# --- the right-click guard ------------------------------------------------------------------------

@needs_display
def test_right_click_on_a_selected_row_keeps_the_whole_selection(real_app):
    # real_app.show_row_menu's first move must not collapse a Shift/Ctrl selection to one row.
    # tk_popup blocks, so it is replaced; everything up to and including the guard still runs.
    real_app.starred = [route("A", "a"), route("B", "b"), route("C", "c")]
    real_app.render_starred()
    real_app.update()
    rows = real_app.starred_tree.get_children()
    real_app.starred_tree.selection_set(rows)
    assert len(real_app.starred_tree.selection()) == 3

    seen = {}

    def fake_popup(*a, **k):
        seen["selection"] = set(real_app.starred_tree.selection())

    real_app.row_menu.tk_popup = fake_popup
    real_app.row_menu.grab_release = lambda *a, **k: None
    original_identify = real_app.starred_tree.identify_row
    real_app.starred_tree.identify_row = lambda _y, _r=rows[1]: _r
    try:
        real_app.show_row_menu(type("E", (), {"y": 0, "x_root": 0, "y_root": 0})(), real_app.starred_tree)
    finally:
        real_app.starred_tree.identify_row = original_identify

    assert seen["selection"] == set(rows), "the multi-selection was collapsed"


@needs_display
def test_right_click_on_an_unselected_row_picks_only_it(real_app):
    real_app.starred = [route("A", "a"), route("B", "b")]
    real_app.render_starred()
    real_app.update()
    rows = real_app.starred_tree.get_children()
    real_app.starred_tree.selection_set(rows[0])

    seen = {}
    real_app.row_menu.tk_popup = lambda *a, **k: seen.update(selection=set(real_app.starred_tree.selection()))
    real_app.row_menu.grab_release = lambda *a, **k: None
    original_identify = real_app.starred_tree.identify_row
    real_app.starred_tree.identify_row = lambda _y, _r=rows[1]: _r
    try:
        real_app.show_row_menu(type("E", (), {"y": 0, "x_root": 0, "y_root": 0})(), real_app.starred_tree)
    finally:
        real_app.starred_tree.identify_row = original_identify

    assert seen["selection"] == {rows[1]}


# --- sorting through the real tree ----------------------------------------------------------------

@needs_display
def test_clicking_the_ping_heading_reorders_the_starred_rows(real_app):
    real_app.starred = [route("Slow", "s", ping=300), route("Fast", "f", ping=40)]
    real_app.set_view("Starred")
    real_app.render_starred()
    real_app.update()
    before = [real_app.starred_tree.item(i, "text").strip() for i in real_app.starred_tree.get_children()]
    assert "Slow" in before[0], "insertion order is what we start from"

    real_app.on_starred_sort("ping")
    real_app.update()
    after = [real_app.starred_tree.item(i, "text").strip() for i in real_app.starred_tree.get_children()]
    assert "Fast" in after[0], "ascending by ping puts the fastest first"
    # and clicking again reverses it
    real_app.on_starred_sort("ping")
    real_app.update()
    desc = [real_app.starred_tree.item(i, "text").strip() for i in real_app.starred_tree.get_children()]
    assert "Slow" in desc[0]


@needs_display
def test_the_starred_heading_carries_a_sort_command(real_app):
    for col in ("#0", "country", "route", "status", "ping"):
        assert real_app.starred_tree.heading(real_app.tree_key(col))["command"], f"{col} is not sortable"


# --- Ctrl+A on the tables -------------------------------------------------------------------------

@needs_display
def test_ctrl_a_selects_every_results_row(real_app):
    real_app.results = [{"id": i, "city": f"C{i}", "node": f"N{i}", "country": "X", "proto": "ikev2",
                    "port": 500, "status": "SUCCESS", "duration": 1.0, "ping": 100, "loss": 0}
                   for i in range(3)]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    real_app.select_all_rows(real_app.tree)
    assert len(real_app.tree.selection()) == 3


# --- live updates while the Starred tab is open ---------------------------------------------------

@needs_display
def test_a_result_updates_the_starred_row_while_the_tab_is_open(real_app):
    # The user watches the run on the Starred tab; the row must change as each test returns.
    real_app.starred = [route(proto="ikev2", port=500, ping=151)]
    real_app.set_view("Starred")
    real_app.render_starred()
    real_app.update()
    first = real_app.starred_tree.item(real_app.starred_tree.get_children()[0], "values")
    assert first[3] == "151 ms"

    real_app.apply_live_starred("Bucharest", "No Vampires", "Romania", "ikev2", 500, "SUCCESS", 42)
    real_app.update()
    row = real_app.starred_tree.item(real_app.starred_tree.get_children()[0], "values")
    assert row[3] == "42 ms", "the ping must update in front of the user"
    assert row[2] == real_app.status_label("SUCCESS")


@needs_display
def test_starting_a_run_from_the_starred_tab_keeps_the_user_there(real_app):
    # view_after_start is the real method start_job calls; jumping to Results hid live progress.
    real_app.view = "Starred"
    assert real_app.view_after_start() == "Starred"
    real_app.view = "Results"
    assert real_app.view_after_start() == "Results"
    real_app.view = "Log"
    assert real_app.view_after_start() == "Results"


@needs_display
def test_connect_is_disabled_when_several_rows_are_selected(real_app):
    # Connecting to several routes at once is not something the client can do, and silently using
    # the first selected row is worse than saying so.
    real_app.starred = [route("A", "a"), route("B", "b")]
    real_app.render_starred()
    real_app.update()
    rows = real_app.starred_tree.get_children()
    real_app.starred_tree.selection_set(rows)

    real_app.row_menu.tk_popup = lambda *a, **k: None
    real_app.row_menu.grab_release = lambda *a, **k: None
    original = real_app.starred_tree.identify_row
    real_app.starred_tree.identify_row = lambda _y, _r=rows[0]: _r
    try:
        real_app.show_row_menu(type("E", (), {"y": 0, "x_root": 0, "y_root": 0})(),
                                real_app.starred_tree)
    finally:
        real_app.starred_tree.identify_row = original

    assert real_app.row_menu.entrycget(0, "state") == "disabled"


@needs_display
def test_connect_stays_available_for_one_selected_row(real_app):
    real_app.starred = [route("A", "a")]
    real_app.render_starred()
    real_app.update()
    rows = real_app.starred_tree.get_children()
    real_app.starred_tree.selection_set(rows[0])

    real_app.row_menu.tk_popup = lambda *a, **k: None
    real_app.row_menu.grab_release = lambda *a, **k: None
    original = real_app.starred_tree.identify_row
    real_app.starred_tree.identify_row = lambda _y, _r=rows[0]: _r
    try:
        real_app.show_row_menu(type("E", (), {"y": 0, "x_root": 0, "y_root": 0})(),
                                real_app.starred_tree)
    finally:
        real_app.starred_tree.identify_row = original

    assert real_app.row_menu.entrycget(0, "state") == "normal"


@needs_display
def test_connect_entry_is_gone_on_a_multi_selection(real_app):
    # Disabling the entry still draws a greyed line, which the user reads as "the option is there".
    # It is emptied instead: connecting to several routes is not a thing the client can do.
    real_app.results = [{"id": i, "city": f"C{i}", "node": f"n{i}", "country": "X", "proto": "ikev2",
                         "port": 500 + i, "status": "SUCCESS", "duration": 1.0, "ping": 90, "loss": 0}
                        for i in range(3)]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    rows = real_app.tree.get_children()
    real_app.tree.selection_set(rows)

    real_app.row_menu.tk_popup = lambda *a, **k: None
    real_app.row_menu.grab_release = lambda *a, **k: None
    original = real_app.tree.identify_row
    real_app.tree.identify_row = lambda _y, _r=rows[0]: _r
    try:
        real_app.show_row_menu(type("E", (), {"y": 0, "x_root": 0, "y_root": 0})(), real_app.tree)
    finally:
        real_app.tree.identify_row = original

    assert real_app.row_menu.entrycget(0, "label") == "", "no connect entry on a multi-selection"
    assert real_app.row_menu.entrycget(0, "state") == "disabled"


@needs_display
def test_connect_entry_returns_for_a_single_row(real_app):
    real_app.results = [{"id": 0, "city": "C0", "node": "n0", "country": "X", "proto": "ikev2",
                         "port": 500, "status": "SUCCESS", "duration": 1.0, "ping": 90, "loss": 0}]
    real_app.render_results()
    real_app.update()
    rows = real_app.tree.get_children()
    real_app.tree.selection_set(rows[0])

    real_app.row_menu.tk_popup = lambda *a, **k: None
    real_app.row_menu.grab_release = lambda *a, **k: None
    original = real_app.tree.identify_row
    real_app.tree.identify_row = lambda _y, _r=rows[0]: _r
    try:
        real_app.show_row_menu(type("E", (), {"y": 0, "x_root": 0, "y_root": 0})(), real_app.tree)
    finally:
        real_app.tree.identify_row = original

    assert real_app.row_menu.entrycget(0, "state") == "normal"
    assert real_app.row_menu.entrycget(0, "label")


@needs_display
def test_starring_a_mixed_selection_goes_one_way(real_app):
    # Toggling row by row flipped every entry: the starred lost their star and the others gained one.
    real_app.results = [{"id": i, "city": c, "node": c.lower(), "country": "X", "proto": "ikev2",
                         "port": 500 + i, "status": "SUCCESS", "duration": 1.0, "ping": 90, "loss": 0}
                        for i, c in enumerate(("A", "B", "C"))]
    real_app.starred = [{"city": "A", "node": "a", "country": "X", "proto": "ikev2", "port": 500,
                         "ping": 90}]
    real_app.render_results()
    real_app.update()
    rows = real_app.tree.get_children()
    real_app.tree.selection_set(rows)

    real_app.star_selected(real_app.tree)
    assert sorted(s["city"] for s in real_app.starred) == ["A", "B", "C"], (
        "a mixed selection must be starred, not flipped")

    real_app.tree.selection_set(rows)
    real_app.star_selected(real_app.tree)
    assert real_app.starred == [], "and once all are starred, the same action clears them"
