"""v1.4.0: the Start button's number, the module split, and accessibility.

The two risky halves are covered here rather than assumed:

- `pending_test_count` must agree with what the run actually executes. It is the number printed on
  the Start button, so being wrong means promising 7,128 tests and doing 40.
- The split moved WindscribeWorker and three widgets out of main.py. Those tests only keep passing
  if the names stay reachable on `main` and if the code reads changed globals through `host`.
"""
import tkinter as tk

import main
import widgets
import worker


# ---------------------------------------------------------------------------
# Skip already tested: the Start button's number
# ---------------------------------------------------------------------------

LOCS = [
    {"city": "A", "location": "a", "country": "X", "continent": "Y", "is_free": False},
    {"city": "B", "location": "b", "country": "Y", "continent": "Z", "is_free": False},
]
PLAN = {"tcp": [443, 80]}


class _Switch:
    def __init__(self, on):
        self._on = on

    def get(self):
        return self._on

    def select(self):
        self._on = True

    def deselect(self):
        self._on = False


class _DB:
    """Only the one method the count needs."""

    def __init__(self, keys):
        self._keys = keys
        self.calls = 0

    def tested_route_keys(self, net_fp=None):
        self.calls += 1
        return self._keys


class Counts:
    def __init__(self, resume, db):
        self.sw_resume = _Switch(resume)
        self.db = db
        self.worker = type("W", (), {"db": None})()
        self._locs = LOCS
        self._plan = PLAN

    def scope_locations(self):
        return self._locs

    def get_plan(self):
        return self._plan

    test_count = main.App.test_count
    pending_test_count = main.App.pending_test_count


def test_pending_count_is_the_whole_scope_when_skip_is_off():
    db = _DB(set())
    app = Counts(resume=False, db=db)
    assert app.pending_test_count() == 4          # 2 servers x 2 routes
    assert db.calls == 0, "the database must not be touched when nothing is being skipped"


def test_pending_count_drops_already_tested_routes():
    tested = {("a", "A", "X", "tcp", 443)}
    app = Counts(resume=True, db=_DB(tested))
    assert app.pending_test_count() == 3


def test_a_cli_stuck_route_is_still_pending(tmp_path):
    """CLI_STUCK says the client was wedged, not that the route is known - so it must still run."""
    db = main.DatabaseManager(db_file=str(tmp_path / "r.db"), reports_dir=str(tmp_path))
    db.record_result("a", "A", "X", "tcp", 443, "SUCCESS", 5, 20, 0, "Manual")
    db.record_result("b", "B", "Y", "tcp", 443, "CLI_STUCK", 0, None, None, "Manual")

    keys = db.tested_route_keys()
    assert ("a", "A", "X", "tcp", 443) in keys
    assert ("b", "B", "Y", "tcp", 443) not in keys, "a stuck CLI must not count as tested"

    app = Counts(resume=True, db=db)
    assert app.pending_test_count() == 3, "one SUCCESS is skipped, the CLI_STUCK route still runs"


def test_tested_route_keys_is_one_query_not_one_per_route(tmp_path):
    """The count runs on every settings change; N queries per tick is what makes it feel slow."""
    db = main.DatabaseManager(db_file=str(tmp_path / "r.db"), reports_dir=str(tmp_path))
    for i in range(200):
        db.record_result(f"n{i}", f"C{i}", "X", "tcp", 443, "SUCCESS", 1, 10, 0, "Manual")

    statements = []
    db.conn.set_trace_callback(statements.append)
    keys = db.tested_route_keys()
    db.conn.set_trace_callback(None)

    assert len(keys) == 200
    selects = [s for s in statements if s.strip().upper().startswith("SELECT")]
    assert len(selects) == 1, f"expected one SELECT for 200 routes, got {len(selects)}"


def test_pending_count_survives_a_stub_without_the_method():
    """Plenty of test doubles and older databases have no tested_route_keys; that must not crash."""
    app = Counts(resume=True, db=object())
    assert app.pending_test_count() == 4


def test_pending_count_is_used_for_the_start_label():
    app = Counts(resume=True, db=_DB({("a", "A", "X", "tcp", 443), ("a", "A", "X", "tcp", 80)}))
    labels = type("L", (), {"configure": lambda _s, **k: setattr(_s, "text", k.get("text"))})()
    app.btn_start = type("B", (), {"configure": lambda _s, **k: setattr(_s, "text", k.get("text"))})()
    app.lbl_scope_tests = labels
    app.lbl_scope_title = labels
    app.lbl_scope_sub = labels
    app.lbl_scope_math = labels
    app.live_card = type("C", (), {"winfo_ismapped": lambda _s: False})()
    app.scope_summary = lambda: ("t", "s")
    app.worker_running = lambda: False
    app.render_header = lambda: None
    app.render_hero = lambda: None
    app.best_result = lambda: None
    app.run = None
    app.update_scope_preview = main.App.update_scope_preview.__get__(app)

    app.update_scope_preview()
    assert "2" in str(app.btn_start.text), app.btn_start.text


# ---------------------------------------------------------------------------
# The module split
# ---------------------------------------------------------------------------

def test_the_split_classes_are_the_ones_main_exposes():
    """The worker is bound with a subclass (it needs main's globals); the widgets are aliases."""
    assert issubclass(main.WindscribeWorker, worker.WindscribeWorker)
    assert main.WindscribeWorker.__module__ == "main"
    assert main.Bar is widgets.Bar
    assert main.Tooltip is widgets.Tooltip
    assert main.LocationPicker is widgets.LocationPicker


def test_the_worker_reads_main_globals_at_call_time():
    """A copied constant would ignore every monkeypatch, and a test would pass while reading the
    user's real data directory."""
    saved = main.DROPPED_REQUEST_GRACE
    try:
        main.DROPPED_REQUEST_GRACE = 999
        assert worker.host.DROPPED_REQUEST_GRACE == 999
    finally:
        main.DROPPED_REQUEST_GRACE = saved


def test_the_picker_still_claims_the_keyboard_before_its_click_handler():
    """The order is the fix for a real focus bug; the split must not have disturbed it."""
    import inspect
    body = inspect.getsource(main.LocationPicker.__init__)
    assert "focus_set" in body
    assert body.index("focus_set") < body.index("_on_click"), \
        "focus_set must be bound before _on_click"


# ---------------------------------------------------------------------------
# Tooltips reachable by keyboard
# ---------------------------------------------------------------------------

def test_the_tooltip_has_a_keyboard_path():
    """A hint that only appears on hover does not exist for anyone using the keyboard."""
    import inspect
    body = inspect.getsource(main.Tooltip.__init__)
    for sequence in ("<Enter>", "<Leave>", "<ButtonPress>", "<FocusIn>", "<FocusOut>", "<Escape>"):
        assert sequence in body, f"{sequence} is not bound"


def test_showing_a_tooltip_for_a_destroyed_widget_does_not_raise():
    """The scheduled callback can outlive the widget: focus moved, or the row was re-rendered."""
    class Dead:
        def winfo_exists(self):
            return False

    tip = main.Tooltip.__new__(main.Tooltip)
    tip.widget, tip.text, tip.delay = Dead(), "hint", 450
    tip.tip = None
    tip.job = None
    tip._show()          # must simply do nothing
    assert tip.tip is None


def test_cancelling_a_job_on_a_dead_widget_does_not_raise():
    class Dead:
        def after_cancel(self, _job):
            raise tk.TclError("application has been destroyed")

    tip = main.Tooltip.__new__(main.Tooltip)
    tip.widget, tip.job = Dead(), "job-id"
    tip._cancel()
    assert tip.job is None


# ---------------------------------------------------------------------------
# High contrast
# ---------------------------------------------------------------------------

def test_high_contrast_is_off_by_default():
    assert main.ConfigManager.default_settings()["high_contrast"] is False


def test_apply_theme_swaps_and_restores_the_palette():
    dark_bg, dark_text, dark_accent = main.BG, main.TEXT, main.ACCENT
    try:
        assert main.apply_theme(True) is True
        assert main.BG == "#000000"
        assert main.TEXT == "#FFFFFF"
        assert main.ACCENT == "#58C4FF"

        assert main.apply_theme(False) is False
        assert main.BG == dark_bg, "the dark theme must come back exactly"
        assert main.TEXT == dark_text
        assert main.ACCENT == dark_accent
    finally:
        main.apply_theme(False)


def test_the_high_contrast_palette_keeps_text_readable_on_black():
    """The point of the theme is contrast; a pretty colour that fails 4.5:1 defeats it."""
    def luminance(hex_color):
        channels = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    def ratio(a, b):
        la, lb = luminance(a), luminance(b)
        return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)

    try:
        main.apply_theme(True)
        assert ratio(main.TEXT, main.BG) >= 7, "body text must be AAA"
        assert ratio(main.TEXT_2, main.CARD) >= 7, "secondary text must be AAA"
        assert ratio(main.ACCENT, main.BG) >= 4.5, "the accent must be readable on black"
        assert ratio(main.GOOD, main.BG) >= 4.5
        assert ratio(main.BAD, main.BG) >= 4.5
    finally:
        main.apply_theme(False)


class _Menu:
    """Stand-in for CTkOptionMenu: the handler only reads the current value and sets it back."""

    def __init__(self, value):
        self._value = value

    def get(self):
        return self._value

    def set(self, value):
        self._value = value


def test_changing_theme_is_refused_while_a_run_is_in_progress():
    """A relaunch would kill the run, so the menu has to bounce back like the language choice."""
    app = object.__new__(main.App)
    app.theme = "dark"
    app.worker = type("W", (), {"running": True})()
    app.theme_menu = _Menu(main.t("theme_light"))
    app.config_data = {}
    app.toasts = []
    app.toast = lambda text, kind=None, **k: app.toasts.append((text, kind))
    app.relaunch = False
    app.on_close = lambda: (_ for _ in ()).throw(AssertionError("must not close while running"))
    app.change_theme = main.App.change_theme.__get__(app)

    app.change_theme(main.t("theme_light"))

    assert app.relaunch is False
    assert app.toasts and app.toasts[0][1] == "warn"
    assert app.theme_menu.get() == main.t("theme_dark"), "the menu must bounce back"
    assert "theme" not in app.config_data

# ---------------------------------------------------------------------------
# live-inspection fixes: the double toggle, the stray row, and the counts
# ---------------------------------------------------------------------------

def _run_make_switch(monkeypatch, text="label", command=None):
    """Runs the real make_switch with the module-level widget helpers substituted.

    frame/label/bind_click/ctk are module-level functions in main, so they are patched there -
    the same seam the rest of the suite uses. Only the Tk widgets are faked.
    """
    bound = []

    class FakeSwitch:
        def __init__(self, *_a, **_k):
            self._on = 0
            self.conf = {}

        def toggle(self, *_a, **_k):
            self._on = 1 - self._on

        def configure(self, **k):
            self.conf.update(k)

        def pack(self, **_k):
            pass

        def get(self):
            return self._on

        def select(self):
            self._on = 1

        def deselect(self):
            self._on = 0

    class W:
        def pack(self, **_k):
            pass

    monkeypatch.setattr(main, "frame", lambda *a, **k: W())
    monkeypatch.setattr(main, "label", lambda *a, **k: W())
    monkeypatch.setattr(main, "start", lambda: "left")
    monkeypatch.setattr(main, "end", lambda: "right")
    monkeypatch.setattr(main, "sans", lambda *a, **k: ("font",))
    monkeypatch.setattr(main, "bind_click", lambda w, fn, *a, **k: bound.append(fn))
    if not hasattr(main.ctk, "CTkSwitch"):
        # In the headless run customtkinter is a stub module without CTkSwitch.
        monkeypatch.setattr(main.ctk, "CTkSwitch", FakeSwitch, raising=False)
    else:
        monkeypatch.setattr(main.ctk, "CTkSwitch", FakeSwitch)
    monkeypatch.setattr(main, "Tooltip", lambda *a, **k: None)

    sw = main.App.make_switch(object(), None, text, command=command)
    return sw, bound


def test_one_click_on_the_label_toggles_once_and_notifies_once(monkeypatch):
    """bind_click adds, so binding sw.toggle AND the wrapper made one click toggle twice.

    Two toggles from a single click leave the switch reading 0 again, which is indistinguishable
    from a control that does nothing.
    """
    fired = []
    sw, bound = _run_make_switch(monkeypatch, command=lambda: fired.append(1))

    assert len(bound) == 1, f"the label must be bound exactly once, got {len(bound)}"

    bound[0]()          # the label click
    assert sw.get() == 1, "one click must leave the switch ON, not toggle twice back to OFF"
    assert len(fired) == 1, f"the command must fire once, fired {len(fired)} times"


def test_a_switch_without_a_command_still_toggles_on_a_label_click(monkeypatch):
    sw, bound = _run_make_switch(monkeypatch)
    assert len(bound) == 1
    bound[0]()
    assert sw.get() == 1


def test_the_theme_picker_is_grid_managed_like_its_siblings():
    """`side` is grid-managed; a picker packed straight into it lands over the header."""
    import inspect
    body = inspect.getsource(main.App.build_sidebar)
    assert "theme_row = frame(side)" in body, "the picker needs its own grid row"
    assert "theme_row.grid(row=3" in body
    assert "CTkOptionMenu(" in body and "theme_row" in body, "the picker must get the row"
    assert "make_switch(side," not in body, "passing `side` put a switch over the header"
    # cli_pill has to stay below it, or the two share a row
    assert 'self.cli_pill.grid(row=4' in body


def test_the_counts_follow_pending_test_count():
    """The header, the idle card and the run total must agree with the Start button."""
    import inspect
    assert "pending_test_count" in inspect.getsource(main.App.render_header)
    assert "pending_test_count" in inspect.getsource(main.App.reset_live_idle)
    assert "pending_test_count" in inspect.getsource(main.App.start_job)


def test_a_finished_run_refreshes_the_scope_preview():
    """Recording a verdict changes how much is left, so the count is stale until it is redrawn."""
    import inspect
    assert "update_scope_preview()" in inspect.getsource(main.App.job_finished)
    assert "update_scope_preview()" in inspect.getsource(main.App.manual_connect_finished)


def test_high_contrast_has_a_top_level_default():
    """It is stored at the top of config_data, so load_config must not drop it."""
    import inspect
    assert '"high_contrast"' in inspect.getsource(main.ConfigManager.load_config)


def test_the_chrome_colours_are_theme_tokens_not_literals():
    """A hardcoded grey stays dark-theme in high contrast, which is exactly the bug."""
    import inspect
    src = inspect.getsource(main)
    for literal in ('fg_color="#141922"', 'border_color="#2A3442"', 'selected_color="#20262F"',
                    'selected_hover_color="#262D37"', 'bg="#16202B"'):
        assert literal not in src, f"{literal} is hardcoded instead of using a theme token"
    # and both palettes must define the tokens
    for token in ("SCOPE_BOX", "SCOPE_LINE", "SEG_SELECTED", "SEG_HOVER", "ICON_BOX",
                  "ICON_LINE", "GOOD_HOVER"):
        assert token in main._HIGH_CONTRAST_THEME, f"{token} missing from the high-contrast palette"
