"""Test Starred, export/import, and multi-selection.

Everything here calls the real method it describes. A test that re-implements the logic it is meant
to check keeps passing after the real code changes - which is how a suite rots.
"""
import json

import main


def route(proto="ikev2", port=500, city="Bucharest", node="No Vampires", ping=151):
    return {"city": city, "node": node, "country": "Romania", "proto": proto, "port": port, "ping": ping}


class Bare(main.App):
    """The App methods under test, on a bare object with the widgets replaced."""

    def __init__(self, starred=(), results=()):
        self.starred = list(starred)
        self.client_favs = set()
        self.results = list(results)
        self.toasts = []
        self.saved = 0
        self.filter_free = False
        self.filter_favourites = False
        self._testing_starred = False

    valid_starred = main.App.valid_starred
    starred_keys = main.App.starred_keys
    import_starred = main.App.import_starred
    export_starred = main.App.export_starred
    sync_starred_pings = main.App.sync_starred_pings
    best_routes = main.App.best_routes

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


# --- Feature 1: which routes are testable ---------------------------------------------------------

def test_only_routes_with_a_protocol_are_testable():
    app = Bare([route(), {"city": "A", "node": "a", "country": "X", "proto": "", "port": 0, "ping": None}])
    assert [r["city"] for r in app.valid_starred()] == ["Bucharest"]


def test_an_empty_starred_list_has_nothing_to_test():
    assert Bare([]).valid_starred() == []


def test_a_finished_test_writes_its_ping_into_the_starred_entry_immediately():
    # Live feedback: the ping lands in the Starred entry as each result arrives, not at the end.
    starred = [route("ikev2", 500, ping=151)]
    app = Bare(starred)
    app.apply_live_starred = main.App.apply_live_starred.__get__(app)
    app.view = "Results"
    app.apply_live_starred("Bucharest", "No Vampires", "Romania", "ikev2", 500, "SUCCESS", 42)
    assert app.starred[0]["ping"] == 42, "the ping must come from the test that just ran"
    assert app.starred[0]["status"] == "SUCCESS"


def test_a_live_failure_is_recorded_without_wiping_the_last_good_ping():
    starred = [route("ikev2", 500, ping=151)]
    app = Bare(starred)
    app.view = "Results"
    app.apply_live_starred = main.App.apply_live_starred.__get__(app)
    app.apply_live_starred("Bucharest", "No Vampires", "Romania", "ikev2", 500, "FAILURE", None)
    assert app.starred[0]["status"] == "FAILURE"
    assert app.starred[0]["ping"] is None, "a timed-out route must not still show a ping"


def test_a_different_route_on_the_same_server_is_not_touched():
    starred = [route("ikev2", 500, ping=151)]
    app = Bare(starred)
    app.view = "Results"
    app.apply_live_starred = main.App.apply_live_starred.__get__(app)
    app.apply_live_starred("Bucharest", "No Vampires", "Romania", "stealth", 443, "SUCCESS", 42)
    assert app.starred[0]["ping"] == 151 and "status" not in app.starred[0]


def test_a_normal_run_does_not_touch_the_starred_pings():
    starred = [route("ikev2", 500, ping=151)]
    app = Bare(starred)
    app.sync_starred_pings()  # not a Test Starred run
    assert app.starred[0]["ping"] == 151


def test_the_end_of_a_starred_run_saves_the_live_pings():
    app = Bare([route()])
    app._testing_starred = True
    app.sync_starred_pings()
    assert app.saved == 1


# --- Feature 2: export / import -------------------------------------------------------------------

def test_export_writes_the_starred_routes(tmp_path, monkeypatch):
    path = tmp_path / "routes.json"
    monkeypatch.setattr(main.filedialog, "asksaveasfilename", lambda **k: str(path))
    app = Bare([route("ikev2", 500), route("stealth", 443)])
    app.export_starred()

    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data["starred_routes"]) == 2
    assert {r["proto"] for r in data["starred_routes"]} == {"ikev2", "stealth"}


def test_export_with_nothing_starred_writes_no_file(tmp_path, monkeypatch):
    path = tmp_path / "routes.json"
    monkeypatch.setattr(main.filedialog, "asksaveasfilename", lambda **k: str(path))
    app = Bare([])
    app.export_starred()
    assert not path.exists(), "an empty export is noise, not a file"
    assert app.toasts, "and the user is told why"


def test_export_is_cancelled_cleanly(monkeypatch):
    monkeypatch.setattr(main.filedialog, "asksaveasfilename", lambda **k: "")
    app = Bare([route()])
    app.export_starred()
    assert app.toasts == [], "cancelling the dialog is not an event worth a toast"


def test_import_adds_new_routes_and_skips_duplicates(tmp_path, monkeypatch):
    path = tmp_path / "routes.json"
    path.write_text(json.dumps({"starred_routes": [route("ikev2", 500), route("stealth", 443)]}),
                    encoding="utf-8")
    monkeypatch.setattr(main.filedialog, "askopenfilename", lambda **k: str(path))
    app = Bare([route("ikev2", 500)])
    app.import_starred()
    assert len(app.starred) == 2, "the duplicate must not be added twice"
    assert app.saved == 1


def test_import_accepts_a_bare_list(tmp_path, monkeypatch):
    # A hand-written file is likely just an array, not the wrapper the export writes.
    path = tmp_path / "list.json"
    path.write_text(json.dumps([route()]), encoding="utf-8")
    monkeypatch.setattr(main.filedialog, "askopenfilename", lambda **k: str(path))
    app = Bare([])
    app.import_starred()
    assert len(app.starred) == 1


def test_import_of_a_broken_file_reports_and_changes_nothing(tmp_path, monkeypatch):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(main.filedialog, "askopenfilename", lambda **k: str(path))
    app = Bare([route()])
    app.import_starred()
    assert len(app.starred) == 1
    assert app.saved == 0
    assert app.toasts, "a failed import must say so"


def test_import_of_a_missing_file_reports_and_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(main.filedialog, "askopenfilename", lambda **k: str(tmp_path / "nope.json"))
    app = Bare([])
    app.import_starred()
    assert app.starred == [] and app.toasts


def test_import_skips_damaged_entries(tmp_path, monkeypatch):
    path = tmp_path / "mixed.json"
    path.write_text(json.dumps({"starred_routes": [route(), None, {}, "junk"]}), encoding="utf-8")
    monkeypatch.setattr(main.filedialog, "askopenfilename", lambda **k: str(path))
    app = Bare([])
    app.import_starred()
    assert len(app.starred) == 1


def test_import_is_cancelled_cleanly(monkeypatch):
    monkeypatch.setattr(main.filedialog, "askopenfilename", lambda **k: "")
    app = Bare([route()])
    app.import_starred()
    assert len(app.starred) == 1 and app.toasts == []


# --- Feature 3: multi-selection -------------------------------------------------------------------

class Pickable(main.LocationPicker):
    """The picker's selection helpers, with the tree replaced by a stub."""

    class Tree:
        def __init__(self):
            self.sel = ()
            self.focused = ""

        def selection(self):
            return self.sel

        def selection_set(self, iids):
            self.sel = tuple(iids)

        def selection_add(self, iid):
            self.sel = tuple(set(self.sel) | {iid})

        def focus(self, iid=None):
            if iid is not None:
                self.focused = iid
            return self.focused

        def get_children(self, parent=""):
            return ("s1", "s2", "c1") if parent == "" else ()

    def __init__(self, item_keys, selected=None, country_items=()):
        self.tree = self.Tree()
        self.item_keys = item_keys
        self.country_items = set(country_items)
        self.selected = set(selected or ())
        self.rendered = 0

    def refresh_marks(self):
        self.rendered += 1

    _toggle_focused = main.LocationPicker._toggle_focused
    select_all_shown = main.LocationPicker.select_all_shown


def test_space_checks_every_selected_row():
    p = Pickable({"s1": {"A"}, "s2": {"B"}})
    p.tree.selection_set(("s1", "s2"))
    p._toggle_focused()
    assert p.selected == {"A", "B"}


def test_space_clears_when_all_selected_rows_are_already_checked():
    p = Pickable({"s1": {"A"}, "s2": {"B"}}, selected={"A", "B"})
    p.tree.selection_set(("s1", "s2"))
    p._toggle_focused()
    assert p.selected == set()


def test_space_checks_all_when_only_some_are_checked():
    # One unchecked row means the whole selection gets checked, never a partial toggle.
    p = Pickable({"s1": {"A"}, "s2": {"B"}}, selected={"A"})
    p.tree.selection_set(("s1", "s2"))
    p._toggle_focused()
    assert p.selected == {"A", "B"}


def test_ctrl_a_selects_only_server_rows():
    p = Pickable({"s1": {"A"}, "s2": {"B"}, "c1": {"A", "B"}}, country_items={"c1"})
    p.select_all_shown()
    assert set(p.tree.selection()) == {"s1", "s2"}, "the country container must not be selected"


def test_a_country_row_selects_every_server_it_holds():
    p = Pickable({"c1": {"A", "B"}})
    p.tree.selection_set(("c1",))
    p._toggle_focused()
    assert p.selected == {"A", "B"}
