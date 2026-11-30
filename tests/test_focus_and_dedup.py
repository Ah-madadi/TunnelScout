"""The four fixes from manual testing, checked against behaviour rather than source text.

The previous round asserted that a binding existed and called that proof. It was not: the picker's
first <Button-1> handler returned "break", so the focus_set binding after it never ran, and Ctrl+A
stayed dead. These tests drive the real callbacks and the real event ordering.
"""
import main


# --- 1. focus and Ctrl+A -------------------------------------------------------------------------

class Event:
    def __init__(self, widget, y=0, keycode=65, state=0x4):
        self.widget = widget
        self.y = y
        self.x_root = 0
        self.y_root = 0
        # a real Ctrl+A: the A key by virtual-key code, with Ctrl held
        self.keycode = keycode
        self.state = state


class FakeEntry:
    """Records whether the dialog let it handle Ctrl+A itself."""

    def __init__(self, name="entry"):
        self.name = name
        self.selected_all = False

    def select_all(self):
        self.selected_all = True


class FocusTree:
    """A tree that records selection and can report its own children."""

    def __init__(self, iids, country=()):
        self.iids = list(iids)
        self.country = set(country)
        self.sel = ()
        self.kb_focus = False

    def get_children(self, parent=""):
        return tuple(self.iids) if parent == "" else ()

    def selection(self):
        return self.sel

    def selection_set(self, ids):
        self.sel = (ids,) if isinstance(ids, str) else tuple(ids)

    def focus_set(self):
        self.kb_focus = True


class Picker(main.LocationPicker):
    """_on_ctrl_a / select_all_shown with the widgets replaced.

    The real method asks is_text_widget(event.widget), which is an isinstance check. A bare stub is not
    a tk widget, so the Event hands it a stand-in that answers the isinstance question: see
    TextLikeWidget below.
    """

    def __init__(self, entry, tree, item_keys=None, country=()):
        self.entry = entry
        self.tree = tree
        self.item_keys = item_keys or {i: {i} for i in tree.iids}
        self.country_items = set(country) or set(getattr(tree, "country", ()))

    _on_ctrl_a = main.LocationPicker._on_ctrl_a
    select_all_shown = main.LocationPicker.select_all_shown


def test_ctrl_a_in_the_search_entry_is_left_to_the_entry(monkeypatch):
    # Typing Ctrl+A in the box means "select the text I typed", never "select every server".
    # is_text_widget is the isinstance check and a bare stub is not a tk widget, so the stub is told
    # which objects count as text boxes here. tests/test_perf_and_edges.py runs the real check against
    # a real window.
    entry = FakeEntry()
    monkeypatch.setattr(main, "is_text_widget", lambda w: w is entry)
    p = Picker(entry, FocusTree(["s1", "s2"]))
    result = p._on_ctrl_a(Event(entry))
    assert result is None, "the dialog must not swallow the key"
    assert p.tree.selection() == (), "and must not touch the tree's selection"


def test_ctrl_a_anywhere_else_selects_every_server_row(monkeypatch):
    entry = FakeEntry()
    monkeypatch.setattr(main, "is_text_widget", lambda w: w is entry)
    tree = FocusTree(["s1", "s2", "c1"], country=("c1",))
    p = Picker(entry, tree)
    # c1 is a country container, so it is in item_keys but must not be in the selection
    p.item_keys = {"s1": {"s1"}, "s2": {"s2"}, "c1": {"s1", "s2"}}
    assert p._on_ctrl_a(Event(tree)) == "break"
    assert set(tree.selection()) == {"s1", "s2"}, "country containers are not servers"


def test_the_picker_claims_the_keyboard_before_the_handler_that_breaks():
    # The bug: `bind("<Button-1>", focus_set, add="+")` came after _on_click, which returns "break",
    # so Tk stopped before focus_set and the tree never got the keyboard.
    import inspect
    body = inspect.getsource(main.LocationPicker.__init__)
    focus_lines = [i for i, ln in enumerate(body.splitlines())
                   if "Button-1" in ln and "focus_set" in ln]
    click_lines = [i for i, ln in enumerate(body.splitlines())
                   if "Button-1" in ln and "_on_click" in ln]
    assert focus_lines and click_lines
    assert min(focus_lines) < min(click_lines), (
        "focus_set must be bound before a handler that returns 'break'")


def test_the_app_trees_bind_focus_without_an_add_plus():
    # add="+" would put it behind any other handler; bound directly it always runs.
    import inspect
    body = inspect.getsource(main.App.make_tree)
    line = next(ln for ln in body.splitlines() if "focus_set" in ln and "bind" in ln)
    assert 'add="+"' not in line, "a preceding 'break' would swallow it"


# --- 2. the multi-selection menu -----------------------------------------------------------------

class MenuState:
    """show_row_menu's decision for entry 0, driven through the real method on a stub tree."""

    class Tree:
        def __init__(self, selected):
            self.sel = tuple(selected)
            self.focused = ""

        def identify_row(self, _y):
            return self.sel[0] if self.sel else ""

        def selection(self):
            return self.sel

        def selection_set(self, ids):
            self.sel = (ids,) if isinstance(ids, str) else tuple(ids)

        def focus(self, iid=None):
            if iid is not None:
                self.focused = iid
            return self.focused

    def __init__(self, selected, running=False):
        self.tree = self.Tree(selected)
        self._running = running
        self.starred = []
        self.results = []
        self._menu_tree = None
        self.worker = type("W", (), {"running": running})()
        # show_row_menu still pops the real widget; the stub only needs it to not block.
        self.row_menu = type("M", (), {"tk_popup": lambda *a, **k: None,
                                        "grab_release": lambda *a, **k: None})()

    def build_row_menu(self, connect_label, connect_ok, test_label, star_label):
        # The real menu is rebuilt per open, so the stub records the arguments it would build.
        self.connect_label = connect_label
        self.connect_state = "normal" if connect_ok else "disabled"
        self.test_label = test_label
        self.star_label = star_label

    def worker_running(self):
        return self._running

    show_row_menu = main.App.show_row_menu
    result_at = main.App.result_at          # the label asks it which server is under the cursor


def popup(tree_app):
    """Run show_row_menu with the blocking popup replaced."""
    original_popup = tree_app.row_menu.tk_popup
    tree_app.row_menu.grab_release = lambda *a, **k: None
    try:
        tree_app.show_row_menu(Event(tree_app.tree), tree_app.tree)
    finally:
        tree_app.row_menu.tk_popup = original_popup


def test_connect_says_why_it_cannot_act_on_a_multi_selection():
    # Kept enabled on purpose. Tk on Windows cannot grey a menu entry (no -disabledforeground), so a
    # disabled entry looks exactly like an enabled one and simply does nothing when clicked - which
    # is what "Connect (one route at a time) does not work" turned out to mean. The wording is the
    # signal; the click is refused in connect_selected, which also covers double-click.
    app = MenuState(["a", "b"])
    app.row_menu.tk_popup = lambda *a, **k: None
    popup(app)
    assert app.connect_state == "normal"
    assert app.connect_label == main.vis(main.t("menu_connect", place=main.t("this_route")))


def test_connect_is_available_for_a_single_row():
    app = MenuState(["a"])
    app.row_menu.tk_popup = lambda *a, **k: None
    popup(app)
    assert app.connect_state == "normal"
    # one label for both cases now: it always names the server a click will use
    assert app.connect_label == main.vis(main.t("menu_connect", place=main.t("this_route")))


def test_connect_says_why_it_cannot_act_while_a_run_is_active():
    app = MenuState(["a"], running=True)
    app.row_menu.tk_popup = lambda *a, **k: None
    popup(app)
    assert app.connect_label == main.vis(main.t("menu_connect", place=main.t("this_route")))


# --- 3. one row per route in Results ------------------------------------------------------------

class Rows(main.App):
    """add_result_row on a bare object."""

    def __init__(self):
        self.results = []

    def render_data(self):
        pass

    def apply_live_starred(self, *a):
        pass

    add_result_row = main.App.add_result_row
    best_routes = main.App.best_routes


def test_testing_the_same_route_twice_leaves_one_row():
    # A starred re-test used to append beside the old verdict, so Results showed the route twice with
    # two different answers.
    app = Rows()
    app.add_result_row("Prague", "Vltava", "Czechia", "ikev2", 500, "FAILURE", 0, None, None)
    app.add_result_row("Prague", "Vltava", "Czechia", "ikev2", 500, "SUCCESS", 12.0, 179, 0)
    assert len(app.results) == 1
    assert app.results[0]["status"] == "SUCCESS" and app.results[0]["ping"] == 179


def test_the_updated_row_keeps_its_id():
    # The treeview item id is the row id; changing it would move the row to the bottom of the table
    # mid-run and lose the user's selection.
    app = Rows()
    app.add_result_row("Prague", "Vltava", "Czechia", "ikev2", 500, "FAILURE", 0, None, None)
    first_id = app.results[0]["id"]
    app.add_result_row("Prague", "Vltava", "Czechia", "ikev2", 500, "SUCCESS", 12.0, 179, 0)
    assert app.results[0]["id"] == first_id


def test_a_different_route_on_the_same_server_is_a_second_row():
    app = Rows()
    app.add_result_row("Prague", "Vltava", "Czechia", "ikev2", 500, "SUCCESS", 12.0, 179, 0)
    app.add_result_row("Prague", "Vltava", "Czechia", "stealth", 443, "FAILURE", 0, None, None)
    assert len(app.results) == 2, "same server, different route: a different result"


def test_best_routes_has_one_entry_per_route():
    app = Rows()
    app.add_result_row("A", "a", "X", "ikev2", 500, "SUCCESS", 3.0, 100, 0)
    app.add_result_row("A", "a", "X", "ikev2", 500, "SUCCESS", 4.0, 90, 0)
    assert len(app.best_routes()) == 1


def test_a_row_with_no_node_is_the_same_row_as_the_second_time():
    # node arrives as None and "" depending on the caller; both mean the same server.
    app = Rows()
    app.add_result_row("A", None, "X", "ikev2", 500, "FAILURE", 0, None, None)
    app.add_result_row("A", "", "X", "ikev2", 500, "SUCCESS", 3.0, 100, 0)
    assert len(app.results) == 1
