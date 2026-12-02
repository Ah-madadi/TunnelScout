"""The Starred view, on a real App.

Everything else in the suite exercises logic on bare objects. This one builds the actual window so the
tab, the tree and the star marker are proven to be wired up - a render method that is never called
looks identical to a working one in a unit test.

Skipped where there is no display: the CI runners have no X server, and the App cannot exist without
one. The autouse fixture in conftest.py already points CONFIG_FILE/DB_FILE at a temp dir, so this
cannot touch the user's own settings.
"""
import os
import sys

import pytest

import main

needs_display = pytest.mark.skipif(
    sys.platform.startswith("linux") and not os.environ.get("DISPLAY"),
    reason="building a real Tk window needs a display",
)


def route(proto="ikev2", port=500, ping=151):
    return {"country": "Romania", "city": "Bucharest", "node": "No Vampires", "proto": proto,
            "port": port, "ping": ping, "status": "SUCCESS", "duration": 3.0, "loss": 0}


@pytest.fixture(autouse=True)
def empty_stars(real_app):
    """Each test starts with no stars and no results."""
    real_app.starred = []
    real_app.results = []


@needs_display
def test_the_starred_tab_exists(real_app):
    assert "Starred" in real_app.views
    assert hasattr(real_app, "starred_tree")


@needs_display
def test_the_starred_view_shows_the_route(real_app):
    real_app.toggle_favourite(route("ikev2", 500))
    real_app.toggle_favourite(route("stealth", 443, ping=None))
    rows = real_app.starred_tree.get_children()
    assert len(rows) == 2
    values = [real_app.starred_tree.item(iid, "values") for iid in rows]
    # country, route, status, ping — the status column was added so a run shows progress here, and
    # a route starred straight after a test carries that test's status rather than a dash.
    assert any(v[:4] == ("Romania", "ikev2:500", "Connected", "151 ms") for v in values)
    assert any(v[:4] == ("Romania", "stealth:443", "Connected", "–") for v in values), \
        "a route with no ping still renders"


@needs_display
def test_the_starred_view_says_so_when_empty(real_app):
    real_app.render_starred()
    assert "No starred" in real_app.lbl_starred_empty.cget("text")


@needs_display
def test_the_starred_table_fills_the_tab(real_app):
    # The hint line used to be a real grid row above the table: 200px of the tab's 431, with rows
    # present. Reproduced here rather than measured on the empty state, which never showed it.
    real_app.update()
    real_app.set_view("Starred")
    real_app.starred = [{"country": "Romania", "city": "Bucharest", "node": "No Vampires",
                    "proto": "ikev2", "port": 500, "ping": 151}]
    real_app.render_starred()
    real_app.update()

    tab = real_app.views["Starred"]
    table_h = real_app.starred_tree.winfo_height()
    tab_h = tab.winfo_height()
    assert table_h >= tab_h - 2, f"the table must fill the tab ({table_h} of {tab_h})"
    assert not real_app.lbl_starred_empty.winfo_ismapped(), "no hint row while routes exist"

    # and it still holds with the list empty
    real_app.starred = []
    real_app.render_starred()
    real_app.update()
    assert real_app.starred_tree.winfo_height() >= tab_h - 2, "the empty state must not steal height either"


@needs_display
def test_the_star_button_is_a_ghost_button_until_starred(real_app):
    # It once shipped as a plain dark box next to the blue Connect button. The styling is the fix,
    # so the styling is what gets asserted.
    real_app.style_star_button(False)
    b = real_app.btn_rec_star
    assert b.cget("fg_color") == "transparent", "unstarred must be a ghost button, not a filled box"
    assert b.cget("border_width") == 1 and b.cget("border_color") == main.BORDER_2
    assert b.cget("text_color") == main.TEXT_2

    # and it sits in the same control group as Connect
    assert b.winfo_reqheight() == real_app.btn_rec_connect.winfo_reqheight()
    assert b.cget("corner_radius") == real_app.btn_rec_connect.cget("corner_radius")


@needs_display
def test_the_star_button_turns_amber_when_starred(real_app):
    real_app.style_star_button(False)
    assert real_app.btn_rec_star.cget("fg_color") == "transparent"
    real_app.style_star_button(True)
    assert real_app.btn_rec_star.cget("fg_color") == main.WARN_SOFT
    assert real_app.btn_rec_star.cget("border_color") == main.WARN
    assert real_app.btn_rec_star.cget("text_color") == main.WARN_TEXT


@needs_display
def test_the_row_menu_has_no_emoji(real_app):
    # Colored icons in a context menu read as noise next to "Connect to this route". Checked on the
    # strings rather than by opening the menu: tk_popup blocks until dismissed.
    import i18n
    for key in ("menu_connect", "menu_star", "menu_unstar", "menu_copy_route", "menu_copy_row"):
        label = i18n.t(key)
        assert not any(ch in label for ch in "⭐❌✖★☆"), f"emoji in {key}: {label!r}"
    # and the live entries agree. Their index depends on the selection, so find the star entry by
    # its label instead of assuming a position.
    real_app.build_row_menu("c", True, "t", i18n.t("menu_star"))
    labels = [real_app.row_menu.entrycget(i, "label")
              for i in range(real_app.row_menu.index("end") + 1)
              if real_app.row_menu.type(i) == "command"]
    assert i18n.t("menu_star") in labels


@needs_display
def test_a_starred_row_marks_the_results_table(real_app):
    real_app.results = [dict(route("ikev2", 500), id=0, duration=3.0, loss=0)]
    real_app.toggle_favourite(real_app.results[0])
    real_app.render_results()
    names = [real_app.tree.item(iid, "text") for iid in real_app.tree.get_children()]
    assert any("★" in n for n in names), "a starred row must be marked"


@needs_display
def test_deleting_from_the_starred_view_unstars_it(real_app):
    # The Delete key path, not just toggle_favourite.
    real_app.toggle_favourite(route("ikev2", 500))
    real_app.starred_tree.selection_set("0")
    real_app.unstar_selected(real_app.starred_tree)
    assert real_app.starred == []
    assert real_app.starred_tree.get_children() == ()


@needs_display
def test_a_live_test_result_stamps_the_time_on_the_starred_route(real_app):
    # The Starred tab can be sorted by when each route was last tested, so a run has to record the
    # time as it goes - not only when the route is first starred.
    real_app.starred = [{"city": "Bangkok", "node": "Lumphini", "country": "Thailand",
                         "proto": "ikev2", "port": 500, "ping": 120, "status": "SUCCESS",
                         "tested_at": "2026-01-01 00:00:00"}]
    real_app.set_view("Starred")
    real_app.render_starred()
    real_app.update()
    before = real_app.starred[0]["tested_at"]

    real_app.apply_live_starred("Bangkok", "Lumphini", "Thailand", "ikev2", 500, "SUCCESS", 90)
    after = real_app.starred[0]["tested_at"]
    assert after != before, "a completed test must update when the route was last tested"
    assert after > before, "the stamp must move forward"


@needs_display
def test_the_starred_view_can_be_sorted_by_when_each_route_was_tested(real_app):
    real_app.starred = [
        {"city": "Old", "node": "a", "country": "X", "proto": "ikev2", "port": 500, "ping": 1,
         "tested_at": "2026-11-01 10:00:00"},
        {"city": "Never", "node": "b", "country": "X", "proto": "ikev2", "port": 501, "ping": 1},
        {"city": "New", "node": "c", "country": "X", "proto": "ikev2", "port": 502, "ping": 1,
         "tested_at": "2026-11-27 10:00:00"},
    ]
    real_app.set_view("Starred")
    real_app.render_starred()
    real_app.update()

    real_app.on_starred_sort("tested")
    order = [real_app.starred[int(i)]["city"] for i in real_app.starred_tree.get_children()]
    assert order == ["Old", "New", "Never"], f"oldest first, never-tested last; got {order}"

    real_app.on_starred_sort("tested")
    order = [real_app.starred[int(i)]["city"] for i in real_app.starred_tree.get_children()]
    assert order == ["New", "Old", "Never"], f"newest first; got {order}"
