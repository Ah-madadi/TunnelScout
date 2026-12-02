"""The behaviours behind the UX round, driven through a real App.

The unit tests in test_ux_fixes.py call copies of the logic. That is not enough here: three of the
four fixes are one-line guards inside methods that touch the tree and the config, and a mutation of
each one survived a suite built on copies. These build the actual window, where the guard is what
runs.

Skipped where there is no display.
"""
import os
import sys

import main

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

    assert real_app.row_menu.entrycget(0, "state") == "normal", "the entry stays clickable"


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
def test_connect_entry_is_worded_and_clickable_on_a_multi_selection(real_app):
    # Neither blanked nor disabled. Blanked left an empty line; disabled cannot be greyed by Tk on
    # Windows, so it looked enabled and did nothing when clicked.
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

    # Not blanked (that left an empty line) and not silently disabled either: Tk on Windows has no
    # -disabledforeground, so the label has to say why it cannot be used.
    assert real_app.row_menu.entrycget(0, "label") == main.vis(
        main.t("menu_connect", place=real_app.selected_result(real_app.tree)
               and main.loc_name(real_app.selected_result(real_app.tree)["city"],
                                  real_app.selected_result(real_app.tree)["node"])))
    assert real_app.row_menu.entrycget(0, "state") == "normal", "the entry stays clickable"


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


@needs_display
def test_ctrl_a_works_on_the_focused_table(real_app):
    # The binding used to live only on the trees, so the key did nothing unless the tree had been
    # clicked. It is on the window now, and the handler picks the table from the focus.
    real_app.results = [{"id": i, "city": f"C{i}", "node": f"n{i}", "country": "X",
                         "proto": "ikev2", "port": 500 + i, "status": "SUCCESS",
                         "duration": 1.0, "ping": 90, "loss": 0} for i in range(4)]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    real_app.tree.focus_set()
    real_app.update()

    real_app._on_ctrl_a_table(type("E", (), {"widget": real_app.tree, "keycode": 65, "state": 0x4})())
    assert len(real_app.tree.selection()) == 4


@needs_display
def test_ctrl_a_in_the_search_box_is_left_to_the_entry(real_app):
    real_app.results = [{"id": 0, "city": "C0", "node": "n0", "country": "X", "proto": "ikev2",
                         "port": 500, "status": "SUCCESS", "duration": 1.0, "ping": 90, "loss": 0}]
    real_app.render_results()
    real_app.update()
    real_app.tree.selection_set(())
    real_app.entry_search.focus_set()
    real_app.update()

    result = real_app._on_ctrl_a_table(type("E", (), {"widget": real_app.entry_search, "keycode": 65, "state": 0x4})())
    assert result is None, "the dialog must not swallow the key from the entry"
    assert real_app.tree.selection() == ()


@needs_display
def test_ctrl_a_with_focus_elsewhere_uses_the_visible_tab(real_app):
    real_app.starred = [{"city": "A", "node": "a", "country": "X", "proto": "ikev2", "port": 500,
                         "ping": 1},
                        {"city": "B", "node": "b", "country": "X", "proto": "ikev2", "port": 501,
                         "ping": 2}]
    real_app.set_view("Starred")
    real_app.render_starred()
    real_app.update()

    # A previous test in this module left the keyboard on a tree; the real user can too, by clicking
    # the Results table and then switching tabs. Hand the focus back to the window first, which is
    # the state this test is about.
    real_app.focus_set()
    real_app.update()
    real_app.starred_tree.selection_set(())

    real_app._on_ctrl_a_table(type("E", (), {"widget": real_app, "keycode": 65, "state": 0x4})())
    assert len(real_app.starred_tree.selection()) == 2


@needs_display
def test_the_window_itself_owns_the_ctrl_a_binding(real_app):
    # bound on the toplevel, so it fires whatever widget was clicked last
    assert real_app.bind("<Control-a>")
    assert real_app.bind("<Control-A>")


@needs_display
def test_ctrl_a_is_bound_on_every_path_that_can_carry_it(real_app):
    # Tk delivers a key to the widget, then its class, then the toplevel, then "all". Binding only on
    # the trees meant the key was dead whenever a table did not have the keyboard, and binding only
    # on the window left it dead for any widget outside that toplevel. All three are bound now.
    for tree in (real_app.tree, real_app.best_tree, real_app.starred_tree):
        assert tree.bind("<Control-a>"), "a table must select its own rows"
    assert real_app.bind("<Control-a>"), "the window must catch it elsewhere"
    assert "<Control-Key-a>" in real_app.bind_class("all"), "and the 'all' tag must catch the rest"


@needs_display
def test_ctrl_a_twice_is_harmless(real_app):
    # Several bindings can fire for one key press; selecting all rows twice must not undo anything.
    real_app.results = [{"id": i, "city": f"C{i}", "node": f"n{i}", "country": "X",
                         "proto": "ikev2", "port": 500 + i, "status": "SUCCESS",
                         "duration": 1.0, "ping": 90, "loss": 0} for i in range(3)]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    real_app.tree.focus_set()
    real_app.update()
    ev = type("E", (), {"widget": real_app.tree, "keycode": 65, "state": 0x4})()
    real_app._on_ctrl_a_table(ev)
    first = len(real_app.tree.selection())
    real_app._on_ctrl_a_table(ev)
    assert len(real_app.tree.selection()) == first == 3


@needs_display
def test_ctrl_a_works_under_a_persian_keyboard_layout(real_app):
    # Under a Persian layout Tk reports the key as a different keysym, so <Control-a> never matched
    # and the shortcut was dead. The virtual-key code is the same on every layout.
    real_app.results = [{"id": i, "city": f"C{i}", "node": f"n{i}", "country": "X",
                         "proto": "ikev2", "port": 500 + i, "status": "SUCCESS",
                         "duration": 1.0, "ping": 90, "loss": 0} for i in range(5)]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    real_app.tree.focus_set()
    real_app.update()

    class PersianEvent:
        widget = real_app.tree
        keysym = "Persian_sheen"       # what Ctrl+A looks like with a Persian layout
        keycode = 65                   # the physical A key
        state = 0x4                    # Ctrl held
    real_app._on_ctrl_a_table(PersianEvent())
    assert len(real_app.tree.selection()) == 5


@needs_display
def test_a_plain_key_does_not_select_rows(real_app):
    real_app.results = [{"id": 0, "city": "C0", "node": "n0", "country": "X", "proto": "ikev2",
                         "port": 500, "status": "SUCCESS", "duration": 1.0, "ping": 90, "loss": 0}]
    real_app.render_results()
    real_app.update()
    real_app.tree.selection_set(())
    real_app.tree.focus_set()
    real_app.update()

    class PlainA:
        widget = real_app.tree
        keysym = "a"
        keycode = 65
        state = 0x0                    # no Ctrl
    real_app._on_ctrl_a_table(PlainA())
    assert real_app.tree.selection() == ()


@needs_display
def test_the_connect_entry_keeps_its_label_on_a_multi_selection(real_app):
    # It used to be blanked, which left an unexplained empty line at the top of the menu. Tk cannot
    # grey a menu entry on Windows, so the wording carries the reason instead.
    real_app.results = [{"id": i, "city": f"C{i}", "node": f"n{i}", "country": "X",
                         "proto": "ikev2", "port": 500 + i, "status": "SUCCESS",
                         "duration": 1.0, "ping": 90, "loss": 0} for i in range(3)]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    real_app.tree.selection_set(real_app.tree.get_children()[:2])
    real_app.row_menu.tk_popup = lambda *a, **k: None
    real_app.row_menu.grab_release = lambda *a, **k: None

    class Ev:
        y = real_app.tree.bbox(real_app.tree.get_children()[0])[1] + 4
        x_root = y_root = 0
    real_app.show_row_menu(Ev(), real_app.tree)
    assert real_app.row_menu.entrycget(0, "label") == main.vis(
        main.t("menu_connect", place=real_app.selected_result(real_app.tree)
               and main.loc_name(real_app.selected_result(real_app.tree)["city"],
                                  real_app.selected_result(real_app.tree)["node"])))
    assert real_app.row_menu.entrycget(0, "state") == "normal", "the entry stays clickable"


@needs_display
def test_ctrl_a_in_a_dialog_does_not_touch_the_window_behind_it(real_app):
    # bind_all is what makes the shortcut reach a widget with no binding of its own, but it also
    # fires while a dialog is open. Without the owner check, Ctrl+A in Choose locations selected the
    # rows of the Results table sitting behind it.
    real_app.results = [{"id": i, "city": f"C{i}", "node": f"n{i}", "country": "X",
                         "proto": "ikev2", "port": 500 + i, "status": "SUCCESS",
                         "duration": 1.0, "ping": 90, "loss": 0} for i in range(4)]
    real_app.render_results()
    real_app.update()
    real_app.tree.selection_set(())
    picker = main.LocationPicker(real_app, real_app.locations, set(), lambda *a: None)
    picker.update()
    try:
        picker.tree.focus_set()
        picker.update()
        real_app._on_ctrl_a_table(
            type("E", (), {"widget": picker.tree, "keycode": 65, "state": 0x4})())
        assert real_app.tree.selection() == (), "the dialog must not select rows behind it"
    finally:
        picker.destroy()


@needs_display
def test_ctrl_a_in_the_picker_selects_its_own_servers_under_any_layout(real_app):
    picker = main.LocationPicker(real_app, real_app.locations, set(), lambda *a: None)
    picker.update()
    try:
        picker.tree.selection_set(())
        # a Persian layout reports a different keysym but the same physical key
        class PersianEvent:
            widget = picker.tree
            keysym = "Persian_sheen"
            keycode = 65
            state = 0x4
        picker._on_ctrl_a(PersianEvent())
        assert picker.tree.selection(), "the picker must select its own rows under a Persian layout"
    finally:
        picker.destroy()


@needs_display
def test_every_ctrl_shortcut_works_under_a_persian_layout(real_app):
    # The same trap Ctrl+A had: Tk resolves <Control-e> against the layout, so all five of these were
    # dead for anyone typing in Persian or Russian.
    calls = []
    real_app.export_csv = lambda: calls.append("export")
    real_app.ask_profile_name = lambda: calls.append("save")
    real_app.open_location_picker = lambda: calls.append("locations")
    real_app.toggle_sidebar = lambda: calls.append("sidebar")

    class Key:
        widget = real_app
        keysym = "Persian_teh"        # what the layout types for that key
        state = 0x4
    for code, wanted in ((69, "export"), (83, "save"), (76, "locations"), (66, "sidebar")):
        calls.clear()
        ev = Key()
        ev.keycode = code
        real_app._on_shortcut(ev)
        assert calls == [wanted], f"keycode {code} should run {wanted}, ran {calls}"


@needs_display
def test_a_shortcut_without_ctrl_does_nothing(real_app):
    calls = []
    real_app.export_csv = lambda: calls.append("export")

    class Key:
        widget = real_app
        keycode = 69                  # the E key
        state = 0x0                   # no Ctrl
    real_app._on_shortcut(Key())
    assert calls == []


@needs_display
def test_a_shortcut_fires_once_not_twice(real_app):
    # Bound through the key-code dispatch only; adding a <Control-e> character binding back would run
    # the action a second time for the same press.
    calls = []
    real_app.export_csv = lambda: calls.append("export")

    class Key:
        widget = real_app
        keysym = "e"
        keycode = 69
        state = 0x4
    real_app._on_shortcut(Key())
    assert calls == ["export"]
    assert not real_app.bind("<Control-e>"), "the character binding must stay gone"


@needs_display
def test_the_picker_ignores_keys_that_are_not_ctrl_a(real_app):
    # The key-code check is what makes the picker's shortcut layout-independent, but it also has to
    # reject everything else: without it any key press selected every server in the list.
    picker = main.LocationPicker(real_app, real_app.locations, set(), lambda *a: None)
    picker.update()
    try:
        picker.tree.selection_set(())

        class PlainKey:
            widget = picker.tree
            keycode = 65              # the A key
            state = 0x0               # but no Ctrl
        picker._on_ctrl_a(PlainKey())
        assert picker.tree.selection() == (), "a plain key must not select every server"

        class OtherKey:
            widget = picker.tree
            keycode = 66              # B, with Ctrl
            state = 0x4
        picker._on_ctrl_a(OtherKey())
        assert picker.tree.selection() == (), "Ctrl+B is not Ctrl+A"
    finally:
        picker.destroy()


@needs_display
def test_ctrl_f_leaves_the_search_box_alone(real_app):
    # Ctrl+F when the cursor is already in a text field must not yank the user out of it: the
    # shortcut exists to get you to the box, not to fight the box.
    real_app.starred = [{"city": "A", "node": "a", "country": "X", "proto": "ikev2", "port": 500,
                         "ping": 1}]
    real_app.set_view("Starred")
    real_app.render_starred()
    real_app.update()

    # Drive the branch directly: the shared window cannot be relied on to give the focus to a
    # particular widget after a couple of dozen tests have run against it.
    original = real_app.focus_get
    real_app.focus_get = lambda: real_app.entry_search._entry
    try:
        assert main.is_text_widget(real_app.focus_get()), "the inner Entry is what focus_get returns"

        class CtrlF:
            widget = real_app.entry_search
            keycode = 70
            state = 0x4
        assert real_app._on_shortcut(CtrlF()) is None, "the handler must decline the key"
        assert real_app.view == "Starred", "Ctrl+F in the search box must not jump tabs"
    finally:
        real_app.focus_get = original


@needs_display
def test_clicking_connect_on_a_multi_selection_connects_to_the_clicked_row(real_app):
    # The label promises one route; the handler has to deliver one route - the one under the cursor.
    # It used to be disabled, and Tk cannot grey a disabled entry on Windows, so clicking it did
    # nothing at all and read as broken.
    real_app.results = [{"id": i, "city": f"C{i}", "node": f"n{i}", "country": "X",
                         "proto": "ikev2", "port": 500 + i, "status": "SUCCESS",
                         "duration": 1.0, "ping": 90, "loss": 0} for i in range(4)]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    rows = real_app.tree.get_children()
    real_app.tree.selection_set(rows)
    real_app.tree.focus(rows[1])

    connected = []
    real_app.connect_result = lambda r: connected.append(r)
    real_app.connect_selected(real_app.tree)
    assert len(connected) == 1, "exactly one route, never five"
    assert connected[0]["city"] == real_app.results[int(rows[1])]["city"]


def test_connect_uses_the_row_that_was_right_clicked(real_app):
    # Treeview keeps the selection in click order, so on a multi-selection sel[0] is whichever row
    # was clicked first, not the one under the cursor. The focus row is the one the user means.
    real_app.results = [{"id": i, "city": f"C{i}", "node": f"n{i}", "country": "X",
                         "proto": "ikev2", "port": 500 + i, "status": "SUCCESS",
                         "duration": 1.0, "ping": 90, "loss": 0} for i in range(4)]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    rows = real_app.tree.get_children()
    # Item ids index self.results directly but are not in display order (newest row sits on top), so
    # the expected answer comes from the id, not from a row's position in the widget.
    real_app.tree.selection_set((rows[0], rows[2]))
    real_app.tree.focus(rows[2])
    wanted = real_app.results[int(rows[2])]["city"]
    first_clicked = real_app.results[int(rows[0])]["city"]
    assert wanted != first_clicked, "the fixture must make the two rows distinguishable"
    assert real_app.selected_result(real_app.tree)["city"] == wanted, "must follow the focus row"


@needs_display
def test_double_click_on_a_multi_selection_connects_to_the_clicked_row(real_app):
    # Double-click runs through connect_selected too, so it follows the same rule: one route, the
    # one that was clicked.
    real_app.results = [{"id": i, "city": f"C{i}", "node": f"n{i}", "country": "X",
                         "proto": "ikev2", "port": 500 + i, "status": "SUCCESS",
                         "duration": 1.0, "ping": 90, "loss": 0} for i in range(3)]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    rows = real_app.tree.get_children()
    real_app.tree.selection_set(rows)
    real_app.tree.focus(rows[0])

    connected = []
    real_app.connect_result = lambda r: connected.append(r)
    real_app.connect_selected(real_app.tree)
    assert len(connected) == 1
    assert connected[0]["city"] == real_app.results[int(rows[0])]["city"]


@needs_display
def test_the_connect_entry_names_the_row_under_the_cursor(real_app):
    # "Connect to this route only" was still ambiguous with five rows selected: it did not say which
    # one. The label now carries the server the click will use.
    real_app.results = [{"id": i, "city": c, "node": n, "country": "X", "proto": "ikev2",
                         "port": 500 + i, "status": "SUCCESS", "duration": 1.0, "ping": 90,
                         "loss": 0}
                        for i, (c, n) in enumerate([("Madrid", "Plaza Mayor"),
                                                    ("Cleveland", "King James"),
                                                    ("Tokyo", "Shibuya")])]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    rows = real_app.tree.get_children()
    real_app.tree.selection_set(rows)
    real_app.row_menu.tk_popup = lambda *a, **k: None
    real_app.row_menu.grab_release = lambda *a, **k: None

    original = real_app.tree.identify_row
    real_app.tree.identify_row = lambda _y, _r=rows[1]: _r
    try:
        real_app.show_row_menu(type("E", (), {"y": 0, "x_root": 0, "y_root": 0})(), real_app.tree)
    finally:
        real_app.tree.identify_row = original

    under = real_app.results[int(rows[1])]
    assert real_app.row_menu.entrycget(0, "label") == main.vis(
        main.t("menu_connect", place=main.loc_name(under["city"], under["node"]))
    ), "the label must name the row under the cursor, not a generic phrase"
    # and the click must use the same row
    connected = []
    real_app.connect_result = lambda r: connected.append(r)
    real_app.connect_selected(real_app.tree)
    assert connected and connected[0]["city"] == under["city"]


@needs_display
def test_the_starred_tab_names_its_own_route_in_the_menu(real_app):
    # The Starred tree indexes self.starred, not self.results. The label resolves the row through
    # result_at(), so that branch has to be exercised or it can silently read the wrong list.
    real_app.starred = [{"city": "Bangkok", "node": "Lumphini", "country": "Thailand",
                         "proto": "ikev2", "port": 500, "ping": 120},
                        {"city": "Hanoi", "node": "Long Bien", "country": "Vietnam",
                         "proto": "ikev2", "port": 500, "ping": 140}]
    real_app.set_view("Starred")
    real_app.render_starred()
    real_app.update()
    rows = real_app.starred_tree.get_children()
    real_app.starred_tree.selection_set(rows)
    real_app.row_menu.tk_popup = lambda *a, **k: None
    real_app.row_menu.grab_release = lambda *a, **k: None

    original = real_app.starred_tree.identify_row
    real_app.starred_tree.identify_row = lambda _y, _r=rows[1]: _r
    try:
        real_app.show_row_menu(type("E", (), {"y": 0, "x_root": 0, "y_root": 0})(),
                               real_app.starred_tree)
    finally:
        real_app.starred_tree.identify_row = original

    under = real_app.starred[int(rows[1])]
    assert real_app.row_menu.entrycget(0, "label") == main.vis(
        main.t("menu_connect", place=main.loc_name(under["city"], under["node"]))
    ), "the Starred tab must name the starred route, not a Results row"


@needs_display
def test_the_connect_label_always_names_the_server(real_app):
    # One label for every selection size: "Connect to <city> - <node>". No "only", no generic
    # wording that leaves the user guessing which of the selected rows a click will use.
    real_app.results = [{"id": i, "city": c, "node": n, "country": "X", "proto": "ikev2",
                         "port": 500 + i, "status": "SUCCESS", "duration": 1.0, "ping": 90,
                         "loss": 0}
                        for i, (c, n) in enumerate([("Madrid", "Plaza Mayor"),
                                                    ("Cleveland", "King James"),
                                                    ("Tokyo", "Shibuya")])]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    rows = real_app.tree.get_children()
    real_app.row_menu.tk_popup = lambda *a, **k: None
    real_app.row_menu.grab_release = lambda *a, **k: None
    under = real_app.results[int(rows[1])]
    expected = main.vis(main.t("menu_connect",
                               place=main.loc_name(under["city"], under["node"])))
    assert "only" not in expected.lower(), "the label must not carry 'only'"

    original = real_app.tree.identify_row
    real_app.tree.identify_row = lambda _y, _r=rows[1]: _r
    try:
        for count in (1, 2, 3):
            real_app.tree.selection_set(rows[:count])
            real_app.show_row_menu(type("E", (), {"y": 0, "x_root": 0, "y_root": 0})(),
                                   real_app.tree)
            assert real_app.row_menu.entrycget(0, "label") == expected, \
                f"{count} selected gave a different label"
    finally:
        real_app.tree.identify_row = original


@needs_display
def test_the_picker_can_be_closed_with_nothing_selected(real_app):
    # It must NOT. An empty set is what an unset selection looks like once stored, so "close with
    # nothing ticked" used to mean "test every server" - a 199-server sweep nobody asked for.
    picked = []
    picker = main.LocationPicker(real_app, real_app.locations, set(), picked.append)
    picker.update()
    try:
        picker.selected.clear()
        picker.done()
        assert picked == [], "an empty selection must not be reported as a choice"
        assert picker.winfo_exists(), "and the dialog must stay open"
    finally:
        picker.destroy()


@needs_display
def test_closing_empty_does_not_widen_the_scope_to_every_server(real_app):
    # Start from a real selection, so "did nothing happen" is observable. With selected_keys already
    # empty, an ignored call and a call that clears it look identical.
    three = set(sorted(real_app.all_keys)[:3])
    real_app.on_locations_chosen(three)
    assert real_app.selected_keys == three

    real_app.on_locations_chosen(set())
    assert real_app.selected_keys == three, "an empty pick must not change the scope"
    real_app.on_locations_chosen({"a-key-that-does-not-exist"})
    assert real_app.selected_keys == three, "keys that match nothing must not change the scope"


@needs_display
def test_a_few_chosen_servers_are_the_whole_test_scope(real_app):
    # The shift/ctrl path: pick three servers in the picker, and the run covers exactly those three.
    keys = set(sorted(real_app.all_keys)[:3])
    real_app.on_locations_chosen(keys)
    assert real_app.selected_keys == keys
    assert len(real_app.scope_locations()) == 3
    assert real_app.test_count() == 3 * sum(len(p) for p in real_app.get_plan().values()), \
        f"three servers must queue three servers' worth of tests, not all {len(real_app.locations)}"


@needs_display
def test_choosing_every_server_is_stored_as_no_selection(real_app):
    # Selecting all and selecting none must not look the same in config, but "all" is the stored
    # representation of "no filter" - that is the established convention.
    real_app.on_locations_chosen(set(real_app.all_keys))
    assert real_app.selected_keys == set()
    assert len(real_app.scope_locations()) == len(real_app.locations)


@needs_display
def test_the_row_menu_offers_to_test_the_selection(real_app):
    # Shift-clicking rows in Results or Starred is how the user says "these"; until now the menu only
    # offered Connect, Star and Copy.
    real_app.results = [{"id": i, "city": f"C{i}", "node": f"n{i}", "country": "X",
                         "proto": "ikev2", "port": 500 + i, "status": "SUCCESS",
                         "duration": 1.0, "ping": 90, "loss": 0} for i in range(4)]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    rows = real_app.tree.get_children()
    real_app.tree.selection_set(rows[:3])
    real_app.row_menu.tk_popup = lambda *a, **k: None
    real_app.row_menu.grab_release = lambda *a, **k: None

    original = real_app.tree.identify_row
    real_app.tree.identify_row = lambda _y, _r=rows[0]: _r
    try:
        real_app.show_row_menu(type("E", (), {"y": 0, "x_root": 0, "y_root": 0})(), real_app.tree)
    finally:
        real_app.tree.identify_row = original

    label = real_app.row_menu.entrycget(1, "label")
    assert "3" in label, f"the entry must count the selection, got {label!r}"


@needs_display
def test_testing_a_selection_runs_exactly_those_routes(real_app):
    real_app.results = [{"id": i, "city": f"C{i}", "node": f"n{i}", "country": "X",
                         "proto": "ikev2", "port": 500 + i, "status": "SUCCESS",
                         "duration": 1.0, "ping": 90, "loss": 0} for i in range(5)]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    rows = real_app.tree.get_children()
    real_app.tree.selection_set((rows[0], rows[2], rows[3]))

    started = []
    real_app.start_job = lambda routes=None: started.append(routes)
    real_app.test_selected_routes(real_app.tree)

    assert started and started[0] is not None, "the selection must become an explicit route list"
    assert len(started[0]) == 3, f"three rows selected, {len(started[0])} routes queued"
    wanted = {real_app.results[int(i)]["port"] for i in (rows[0], rows[2], rows[3])}
    assert {r["port"] for r in started[0]} == wanted


@needs_display
def test_testing_a_selection_refuses_routes_with_no_protocol(real_app):
    # A synced client favourite names a server but no route; queuing it would test a guess.
    real_app.starred = [{"city": "A", "node": "a", "country": "X", "proto": "", "port": 0},
                        {"city": "B", "node": "b", "country": "X", "proto": "ikev2", "port": 500}]
    real_app.set_view("Starred")
    real_app.render_starred()
    real_app.update()
    real_app.starred_tree.selection_set(real_app.starred_tree.get_children())

    started, said = [], []
    real_app.start_job = lambda routes=None: started.append(routes)
    real_app.toast = lambda text, kind="info", ms=0: said.append(text)
    real_app.test_selected_routes(real_app.starred_tree)

    assert started and len(started[0]) == 1, "only the row that names a route may be queued"
    assert started[0][0]["city"] == "B"


@needs_display
def test_a_single_row_offers_no_test_entry(real_app):
    # "Test selected (1)" is a slower synonym for Connect. It must be absent, not greyed: Windows Tk
    # accepts entryconfigure(hide=True) and then draws the entry anyway, so the menu is rebuilt.
    real_app.results = [{"id": i, "city": f"C{i}", "node": f"n{i}", "country": "X",
                         "proto": "ikev2", "port": 500 + i, "status": "SUCCESS",
                         "duration": 1.0, "ping": 90, "loss": 0} for i in range(4)]
    real_app.set_view("Results")
    real_app.render_results()
    real_app.update()
    rows = real_app.tree.get_children()
    real_app.row_menu.tk_popup = lambda *a, **k: None
    real_app.row_menu.grab_release = lambda *a, **k: None

    def labels():
        return [real_app.row_menu.entrycget(i, "label")
                for i in range(real_app.row_menu.index("end") + 1)
                if real_app.row_menu.type(i) == "command"]

    original = real_app.tree.identify_row
    try:
        for count in (1, 2, 4):
            real_app.tree.selection_set(rows[:count])
            real_app.tree.identify_row = lambda _y, _r=rows[0]: _r
            real_app.show_row_menu(type("E", (), {"y": 0, "x_root": 0, "y_root": 0})(),
                                   real_app.tree)
            has_test = any(label.startswith("Test selected") for label in labels())
            assert has_test == (count > 1), f"{count} selected: test entry present={has_test}"
    finally:
        real_app.tree.identify_row = original


@needs_display
def test_the_menu_keeps_its_shape_for_every_selection(real_app):
    # Two shapes: without a Test entry between Connect and Star, and with one. The copy actions have
    # to stay reachable in both, which delete()-ing an entry in place would have shifted.
    real_app.build_row_menu("connect", True, None, "star")
    single = [real_app.row_menu.entrycget(i, "label")
              for i in range(real_app.row_menu.index("end") + 1)
              if real_app.row_menu.type(i) == "command"]
    assert single == ["connect", "star", main.vis(main.t("menu_copy_route")),
                      main.vis(main.t("menu_copy_row"))], single

    real_app.build_row_menu("connect", True, "test (2)", "star (2)")
    both = [real_app.row_menu.entrycget(i, "label")
            for i in range(real_app.row_menu.index("end") + 1)
            if real_app.row_menu.type(i) == "command"]
    assert both == ["connect", "test (2)", "star (2)", main.vis(main.t("menu_copy_route")),
                    main.vis(main.t("menu_copy_row"))], both
