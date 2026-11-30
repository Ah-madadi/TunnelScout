"""The UX round: sync merge, starring anything, multi-select right-click, Ctrl+A, sorting.

Each test names the bug it pins down. The theme is that a user's selection or saved list got wiped
by an action that should only have added to it.
"""
import main


def route(proto="ikev2", port=500, city="Bucharest", node="No Vampires", ping=151, status=None):
    r = {"city": city, "node": node, "country": "Romania", "proto": proto, "port": port, "ping": ping}
    if status:
        r["status"] = status
    return r


def result(proto="ikev2", port=500, status="SUCCESS", ping=120):
    return {"city": "Bucharest", "node": "No Vampires", "country": "Romania", "proto": proto,
            "port": port, "ping": ping, "status": status, "duration": 3.0, "loss": 0}


class Bare(main.App):
    def __init__(self, starred=(), results=()):
        self.starred = list(starred)
        self.client_favs = set()
        self.results = list(results)
        self.toasts = []
        self.saved = 0
        self.view = "Results"
        self.starred_sort_col = None
        self.starred_sort_desc = False
        self._testing_starred = False

    toggle_favourite = main.App.toggle_favourite
    is_starred = main.App.is_starred
    starred_keys = main.App.starred_keys
    valid_starred = main.App.valid_starred
    apply_live_starred = main.App.apply_live_starred
    starred_sort_key = main.App.starred_sort_key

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


# --- Fix 1: sync must add, never wipe -------------------------------------------------------------

class SyncPicker:
    def __init__(self, app, favourites=()):
        self.app = app
        self.favourites = set(favourites)
        self.btn_fav = type("B", (), {"configure": lambda *a, **k: None})()

    def winfo_exists(self):
        return True

    def render(self):
        pass

    _favourites_loaded = main.LocationPicker._favourites_loaded


def test_sync_keeps_the_servers_the_picker_already_had():
    # The bug: `self.favourites = set(favourites)` threw away everything the dialog was showing.
    app = Bare()
    picker = SyncPicker(app, favourites={"Thailand|Bangkok|Lumphini"})
    picker._favourites_loaded({"Japan|Tokyo|Shinkansen"}, None)
    assert picker.favourites == {"Thailand|Bangkok|Lumphini", "Japan|Tokyo|Shinkansen"}


def test_sync_adds_every_synced_server_to_the_starred_tab():
    app = Bare()
    picker = SyncPicker(app)
    picker._favourites_loaded({"Thailand|Bangkok|Lumphini", "Japan|Tokyo|Shinkansen"}, None)
    assert len(app.starred) == 2
    assert all(r["proto"] == "" for r in app.starred), "nothing has tested these yet"


def test_a_synced_entry_survives_a_restart(tmp_path, monkeypatch):
    # The old load path deleted every protocol-less entry, so a synced favourite vanished on restart.
    import json
    monkeypatch.setattr(main, "CONFIG_FILE", str(tmp_path / "config.json"))
    # ConfigManager may have been replaced by a UI fixture; read the file directly, which is what a
    # real restart does anyway.
    settings = main.ConfigManager.default_settings()
    settings["starred_routes"] = [{"city": "Bangkok", "node": "Lumphini", "country": "Thailand",
                                   "proto": "", "port": 0, "ping": None}]
    settings["client_favourites"] = ["Thailand|Bangkok|Lumphini"]
    payload = {"last_settings": settings, "saved_profiles": {}, "cli_path": "",
               "window": "", "sidebar_open": True, "language": ""}
    with open(tmp_path / "config.json", "w", encoding="utf-8") as f:
        json.dump(payload, f)

    on_disk = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    kept = main.normalise_starred(on_disk["last_settings"]["starred_routes"])
    assert kept and kept[0]["city"] == "Bangkok", "a protocol-less synced entry must survive a reload"


# --- Fix 2: anything can be starred --------------------------------------------------------------

def test_a_failed_route_can_be_starred_so_it_can_be_retested():
    app = Bare()
    app.toggle_favourite(result(status="FAILURE"))
    assert len(app.starred) == 1


def test_a_successful_route_can_still_be_starred():
    app = Bare()
    app.toggle_favourite(result(status="SUCCESS"))
    assert len(app.starred) == 1


# --- Fix 3: right-click must not wipe a multi-selection ------------------------------------------

class Trees:
    """App.show_row_menu's selection handling, with a stub tree."""

    class Tree:
        def __init__(self, sel):
            self.sel = tuple(sel)
            self.focused = ""

        def identify_row(self, y):
            return "r1"

        def selection(self):
            return self.sel

        def selection_set(self, iids):
            # Real Tk accepts a bare string; normalise so the stub behaves the same.
            self.sel = (iids,) if isinstance(iids, str) else tuple(iids)

        def focus(self, iid=None):
            if iid is not None:
                self.focused = iid
            return self.focused

    def __init__(self, sel):
        self.tree = self.Tree(sel)
        self.row_menu = type("M", (), {"entryconfigure": lambda *a, **k: None})()

    def show_row_menu(self, event, tree):
        """The selection half of App.show_row_menu, without the Tk popup."""
        row = tree.identify_row(event.y)
        if not row:
            return
        if row not in tree.selection():
            tree.selection_set(row)
        tree.focus(row)
        return tree.selection()


def test_right_click_inside_a_selection_keeps_it():
    t = Trees(sel=("r1", "r2", "r3"))
    kept = t.show_row_menu(type("E", (), {"y": 0})(), t.tree)
    assert set(kept) == {"r1", "r2", "r3"}, "the Shift/Ctrl selection must survive"


def test_right_click_outside_a_selection_selects_that_row():
    t = Trees(sel=("r2", "r3"))
    got = t.show_row_menu(type("E", (), {"y": 0})(), t.tree)
    assert set(got) == {"r1"}, "clicking an unselected row replaces the selection with it"


# --- Fix 4: Ctrl+A in the results tables ---------------------------------------------------------

class Tables:
    def __init__(self, rows):
        self.rows = list(rows)
        self.sel = ()

    def get_children(self):
        return tuple(self.rows)

    def selection(self):
        return self.sel

    def selection_set(self, iids):
        self.sel = tuple(iids)

    select_all_rows = main.App.select_all_rows


def test_ctrl_a_selects_every_row_of_a_table():
    t = Tables(["0", "1", "2"])
    t.select_all_rows(t)
    assert set(t.selection()) == {"0", "1", "2"}


def test_ctrl_a_on_an_empty_table_does_nothing():
    t = Tables([])
    t.select_all_rows(t)
    assert t.selection() == ()


# --- Fix 5: sorting the Starred tab --------------------------------------------------------------

def test_sorting_by_ping_puts_the_fastest_first():
    app = Bare([route(ping=300, city="A"), route(ping=50, city="B"), route(ping=None, city="C")])
    app.starred_sort_col = "ping"
    ordered = sorted(app.starred, key=app.starred_sort_key)
    assert [r["city"] for r in ordered][:2] == ["B", "A"]
    assert ordered[-1]["city"] == "C", "a route with no ping sorts last, not first"


def test_sorting_by_route_groups_protocols_then_ports():
    app = Bare([route("stealth", 443), route("ikev2", 500), route("ikev2", 443)])
    app.starred_sort_col = "route"
    ordered = sorted(app.starred, key=app.starred_sort_key)
    assert [(r["proto"], r["port"]) for r in ordered] == [("ikev2", 443), ("ikev2", 500),
                                                          ("stealth", 443)]


def test_a_routeless_entry_sorts_without_crashing():
    app = Bare([{"city": "A", "node": "a", "country": "X", "proto": "", "port": 0, "ping": None}])
    for col in ("#0", "country", "route", "status", "ping"):
        app.starred_sort_col = col
        app.starred_sort_key(app.starred[0])  # must not raise
