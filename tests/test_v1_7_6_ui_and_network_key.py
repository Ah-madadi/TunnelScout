"""The 1.7.6 round: lock controls mid-run, a Tested column, a This network button in Best routes,
and one row per route *per network*.

The last one is the only change that touches stored data, so its tests drive a real SQLite file
rather than a stub.
"""
import inspect
import sqlite3

import main
import db as _db
import job_ops
import results_ops
import views


# ---------------------------------------------------------------------------
# 1. Options are frozen while a run is going
# ---------------------------------------------------------------------------

class Sw:
    def __init__(self):
        self.state = "normal"
        self.on_screen = None
        self.caption = None

    def grid(self):
        self.on_screen = True

    def grid_remove(self):
        self.on_screen = False

    def configure(self, **kw):
        if "state" in kw:
            self.state = kw["state"]
        if "text_color" in kw:
            self.text_color = kw["text_color"]

    def get(self):
        return False


class LockedApp:
    set_settings_locked = main.App.set_settings_locked
    set_running_ui = main.App.set_running_ui

    def __init__(self):
        for name in job_ops.LOCKED_SWITCHES:
            sw = Sw()
            sw.caption = Sw()
            setattr(self, name, sw)
        self.sw_tray = Sw()
        self.sw_watchdog = Sw()
        self.port_buttons = {"ikev2": Sw(), "tcp": Sw()}
        self.proto_checks = {"ikev2": Sw(), "tcp": Sw()}
        for name in ("btn_start", "btn_stop", "btn_disconnect", "btn_smart_probe", "btn_quick",
                     "btn_connect_best", "btn_next_faster"):
            setattr(self, name, Sw())
        self.previews = 0

    def update_scope_preview(self, user_change=False):
        self.previews += 1


def test_the_lock_covers_the_options_ports_and_protocols():
    app = LockedApp()
    app.set_settings_locked(True)
    for name in job_ops.LOCKED_SWITCHES:
        assert getattr(app, name).state == "disabled", name
    assert all(b.state == "disabled" for b in app.port_buttons.values())
    assert all(c.state == "disabled" for c in app.proto_checks.values())
    assert app.sw_quality_check.caption.text_color == main.MUTED, \
        "a frozen option must look frozen"


def test_the_lock_leaves_the_live_options_alone():
    """Tray and the watchdog act immediately, so freezing them would be a lie."""
    app = LockedApp()
    app.set_settings_locked(True)
    assert app.sw_tray.state == "normal"
    assert app.sw_watchdog.state == "normal"
    assert "sw_tray" not in job_ops.LOCKED_SWITCHES
    assert "sw_watchdog" not in job_ops.LOCKED_SWITCHES


def test_finishing_a_run_hands_the_controls_back():
    app = LockedApp()
    app.set_running_ui(True)
    assert app.sw_quality_check.state == "disabled"
    app.set_running_ui(False)
    assert app.sw_quality_check.state == "normal"
    assert app.port_buttons["tcp"].state == "normal"
    assert app.proto_checks["tcp"].state == "normal"
    assert app.sw_quality_check.caption.text_color == main.TEXT_2, "the label comes back with it"


def test_a_stub_without_every_widget_still_runs():
    class Bare:
        set_settings_locked = main.App.set_settings_locked

    Bare().set_settings_locked(True)      # no widgets at all: must not raise


# ---------------------------------------------------------------------------
# 2. A Tested column in Results
# ---------------------------------------------------------------------------

def test_results_carry_a_tested_column():
    keys = [c[0] for c in main.App.RESULT_COLUMNS]
    assert "tested" in keys
    assert "tested" in main.App.SORT_KEYS
    # it sits after speed, which is what the cell tuple has to match
    assert keys.index("tested") == keys.index("speed") + 1


def test_the_tested_cell_holds_a_readable_time():
    class App:
        result_values = main.App.result_values
        status_text = main.App.status_text
        status_label = main.App.status_label

    row = {"country": "Romania", "city": "Bucharest", "node": "No Vampires", "proto": "ikev2",
           "port": 500, "status": "SUCCESS", "duration": 3.0, "ping": 120, "loss": 0,
           "speed_mbps": 6.4, "tested_at": "2026-12-12T09:15:00"}
    values = App().result_values(row)
    # #0 is the tree column (the location name), so it is not part of the value tuple
    assert len(values) == len(main.App.RESULT_COLUMNS) - 1
    assert values[-2] == views._format_tested_display("2026-12-12T09:15:00")


def test_a_row_with_no_timestamp_says_never():
    class App:
        result_values = main.App.result_values
        status_text = main.App.status_text
        status_label = main.App.status_label

    row = {"country": "X", "city": "Y", "node": "Z", "proto": "tcp", "port": 443,
           "status": "FAILURE", "duration": 1.0, "ping": None, "loss": None, "speed_mbps": None}
    assert App().result_values(row)[-2] == main.t("never_tested")


def test_sorting_by_tested_keeps_the_untested_rows_at_the_bottom():
    assert views._has_sort_value("tested", {"tested_at": "2026-12-12T09:00"}) is True
    assert views._has_sort_value("tested", {}) is False


# ---------------------------------------------------------------------------
# 3. This network is visible from Best routes too
# ---------------------------------------------------------------------------

class Btn:
    def __init__(self):
        self.painted = {}

    def configure(self, **kw):
        self.painted.update(kw)


class NetApp:
    paint = staticmethod(results_ops.paint_network_buttons)

    def __init__(self, on=True):
        self.network_only = on
        self.btn_net_filter = Btn()
        self.btn_net_best = Btn()


def test_both_network_buttons_show_the_same_state():
    on = NetApp(on=True)
    results_ops.paint_network_buttons(on, main)
    assert on.btn_net_filter.painted["fg_color"] == main.ACCENT_SOFT
    assert on.btn_net_best.painted["fg_color"] == main.ACCENT_SOFT

    off = NetApp(on=False)
    results_ops.paint_network_buttons(off, main)
    assert off.btn_net_best.painted["fg_color"] == "transparent"


def test_the_best_toolbar_builds_the_button():
    src = inspect.getsource(main.App.build_results_card)
    assert "btn_net_best" in src, "Best routes has no This network control"
    assert src.index("self.best_tools") < src.index("btn_net_best")


def test_missing_buttons_do_not_break_the_painter():
    class Bare:
        network_only = True

    results_ops.paint_network_buttons(Bare(), main)


# ---------------------------------------------------------------------------
# 4. One row per route per network
# ---------------------------------------------------------------------------

def _fresh(tmp_path):
    manager = _db.DatabaseManager(db_file=str(tmp_path / "r.db"))
    manager.create_table()
    return manager


def _index_columns(path):
    c = sqlite3.connect(path)
    for row in c.execute("PRAGMA index_list(tests)").fetchall():
        if row[2]:
            return [x[2] for x in c.execute("PRAGMA index_info('%s')" % row[1])]
    return []


def test_the_unique_key_includes_the_network(tmp_path):
    _fresh(tmp_path)
    assert "net_fp" in _index_columns(str(tmp_path / "r.db"))


def test_two_networks_keep_two_rows_for_one_route(tmp_path):
    """Re-testing on another connection used to replace the row, net_fp and all."""
    manager = _fresh(tmp_path)
    args = ("Castle", "Berlin", "Germany", "tcp", 443)
    manager.record_result(*args, "SUCCESS", 3.0, 90, 0, "p", net_fp="HOME")
    manager.record_result(*args, "FAILURE", 9.0, None, None, "p", net_fp="OFFICE")

    rows = sqlite3.connect(str(tmp_path / "r.db")).execute(
        "SELECT status, net_fp FROM tests WHERE location='Castle' ORDER BY net_fp").fetchall()
    assert rows == [("SUCCESS", "HOME"), ("FAILURE", "OFFICE")]


def test_is_tested_is_scoped_to_the_network(tmp_path):
    manager = _fresh(tmp_path)
    args = ("Castle", "Berlin", "Germany", "tcp", 443)
    manager.record_result(*args, "SUCCESS", 3.0, 90, 0, "p", net_fp="HOME")

    assert manager.is_tested(*args, net_fp="HOME") is True
    assert manager.is_tested(*args, net_fp="OFFICE") is False
    assert manager.is_tested(*args) is True, "with no fingerprint, any verdict counts"


def test_the_tested_key_set_can_be_scoped(tmp_path):
    manager = _fresh(tmp_path)
    manager.record_result("Castle", "Berlin", "Germany", "tcp", 443, "SUCCESS", 3.0, 90, 0,
                          "p", net_fp="HOME")
    manager.record_result("Tower", "Paris", "France", "udp", 53, "SUCCESS", 3.0, 80, 0,
                          "p", net_fp="OFFICE")

    assert len(manager.tested_route_keys()) == 2
    assert len(manager.tested_route_keys(net_fp="HOME")) == 1


def test_an_old_table_is_rebuilt_and_keeps_its_rows(tmp_path):
    """The shipped DB has the route-only key; opening it must not lose a single row."""
    path = str(tmp_path / "old.db")
    c = sqlite3.connect(path)
    c.execute("""CREATE TABLE tests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, location TEXT, city TEXT, country TEXT,
        protocol TEXT, port INTEGER, status TEXT, duration REAL, ping REAL, packet_loss REAL,
        profile_name TEXT, timestamp TEXT, reason TEXT DEFAULT '', net_fp TEXT DEFAULT '',
        speed_mbps REAL, UNIQUE(location, city, country, protocol, port))""")
    for i in range(5):
        c.execute("INSERT INTO tests (location, city, country, protocol, port, status, net_fp)"
                  " VALUES (?,?,?,?,?,?,?)", ("L%d" % i, "C", "X", "tcp", 443 + i, "SUCCESS", "OLD"))
    c.commit()
    c.close()
    assert "net_fp" not in _index_columns(path)

    manager = _db.DatabaseManager(db_file=path)
    manager.create_table()

    assert "net_fp" in _index_columns(path)
    assert sqlite3.connect(path).execute("SELECT COUNT(*) FROM tests").fetchone()[0] == 5
    assert manager.tested_route_keys(net_fp="OLD") == {
        ("L%d" % i, "C", "X", "tcp", 443 + i) for i in range(5)}
    assert (tmp_path / "old.db.pre-netfp.bak").exists(), "a migration must leave a way back"


def test_the_migration_runs_once(tmp_path):
    manager = _fresh(tmp_path)
    before = _index_columns(str(tmp_path / "r.db"))
    manager.create_table()
    manager.create_table()
    assert _index_columns(str(tmp_path / "r.db")) == before

def test_a_finished_row_carries_the_time_it_finished():
    """The live row had no timestamp, so Results read \"never\" until the app reloaded from disk."""
    class App:
        add_result_row = main.App.add_result_row

        def __init__(self):
            self.results = []
            self._result_index = {}
            self._result_index_len = 0
            self._current_net_fp = "FP"

        def schedule_render(self):
            pass

        def render_results(self):
            pass

        def apply_live_starred(self, *a):
            pass

    app = App()
    app.add_result_row("C", "N", "X", "tcp", 443, "SUCCESS", 3.0, 90, 0)
    assert app.results[0]["tested_at"], "a finished row must know when it finished"
