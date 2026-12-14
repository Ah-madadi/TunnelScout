"""v1.6.0: lazy table rendering and in-place insight rows.

The two optimisations are invisible when they work, so these tests count the work instead of
looking at the result: a hidden table that gets rebuilt anyway is exactly the thing being removed.
"""
import main


class Stub:
    """An App with the tables replaced by counters. No Tk, so this runs on any CI runner."""

    VIEW_RENDERERS = main.App.VIEW_RENDERERS
    _refresh_view = main.App._refresh_view
    render_data = main.App.render_data

    def __init__(self, view="Results"):
        self.view = view
        self._dirty_views = set()
        self.drawn = []
        self.stats = 0
        self.insights = 0

    # the three tables, counted instead of drawn
    def render_results(self):
        self.drawn.append("Results")

    def render_best(self):
        self.drawn.append("Best routes")

    def render_starred(self):
        self.drawn.append("Starred")

    def render_stats(self):
        self.stats += 1

    def render_insights(self):
        self.insights += 1

    def render_hero(self):
        self.heroes = getattr(self, "heroes", 0) + 1

    def worker_running(self):
        return False


def test_only_the_visible_table_is_drawn():
    app = Stub(view="Results")
    app.render_data()
    assert app.drawn == ["Results"], f"hidden tables were rebuilt too: {app.drawn}"


def test_the_other_tables_are_marked_instead():
    app = Stub(view="Results")
    app.render_data()
    assert app._dirty_views == {"Best routes", "Starred"}


def test_a_second_tick_does_not_redraw_a_clean_table():
    app = Stub(view="Results")
    app.render_data()
    app.drawn.clear()
    app.render_data()
    assert app.drawn == ["Results"], "the visible table is redrawn; the hidden ones still are not"


def test_the_shared_panels_stay_up_to_date():
    """Stats and insights are labels, not tables - they are cheap and always live."""
    app = Stub(view="Results")
    app.render_data()
    assert app.stats == 1 and app.insights == 1


def test_switching_to_a_dirty_table_draws_it_once():
    app = Stub(view="Results")
    app.render_data()
    app.drawn.clear()
    app.view = "Best routes"
    app._dirty_views = {"Best routes"}

    # what set_view does with the tab it is opening
    app._refresh_view("Best routes")
    assert app.drawn == ["Best routes"]
    assert "Best routes" not in app._dirty_views, "a drawn table is no longer dirty"


def test_refreshing_the_visible_table_draws_it_even_when_clean():
    """_refresh_view is also what an explicit refresh calls, so the visible table always draws."""
    app = Stub(view="Best routes")
    app._dirty_views = set()
    app._refresh_view("Best routes")
    assert app.drawn == ["Best routes"]


def test_refreshing_a_hidden_table_marks_it():
    app = Stub(view="Results")
    app._refresh_view("Starred")
    assert app.drawn == []
    assert app._dirty_views == {"Starred"}


def test_an_app_without_a_view_does_not_explode():
    """A test double subclassing App has no `view`; plain access would fall into Tk's __getattr__."""
    class Bare:
        _refresh_view = main.App._refresh_view
        _dirty_views = set()

        def render_results(self):
            raise AssertionError("must not draw")

    Bare._refresh_view(Bare(), "Results")      # no exception, no draw


# ---------------------------------------------------------------------------
# render_insights: rows are reused, not rebuilt
# ---------------------------------------------------------------------------

class Row:
    def __init__(self, parent=None, **kw):
        self.parent = parent
        self.conf = dict(kw)
        self.packed = False
        self._slaves = []

    def configure(self, **kw):
        self.conf.update(kw)

    def pack(self, **kw):
        self.packed = True
        if self.parent is not None and self not in self.parent._slaves:
            self.parent._slaves.append(self)

    def pack_forget(self):
        self.packed = False
        if self.parent is not None and self in self.parent._slaves:
            self.parent._slaves.remove(self)

    def pack_slaves(self):
        return list(self._slaves)

    # the eager implementation walks and destroys children; these let that path run so the
    # reuse assertions are what fail, not the stub
    def winfo_children(self):
        return []

    def destroy(self):
        self.pack_forget()


class Bar(Row):
    def __init__(self, *a, **kw):
        Row.__init__(self, **kw)
        self.shown = None

    def show(self, value):
        self.shown = value


class InsightsApp:
    render_insights = main.App.render_insights
    _render_tip = main.App._render_tip

    def __init__(self, monkeypatch):
        self.results = []
        self.created = 0
        self._insight_rows = {}
        self.lbl_tip = Row()
        self.works_pad = object()
        self.works_rows = Row()

        def make_frame(parent=None, *a, **kw):
            return Row(parent=parent, **kw)

        def make_label(parent, text="", *a, **kw):
            self.created += 1
            return Row(parent=parent, text=text, **kw)

        def make_bar(*a, **kw):
            self.created += 1
            return Bar(**kw)

        monkeypatch.setattr(main, "frame", make_frame)
        monkeypatch.setattr(main, "label", make_label)
        monkeypatch.setattr(main, "Bar", make_bar)
        monkeypatch.setattr(main, "rate_color", lambda rate: "#GOOD" if rate >= 0.5 else "#BAD")
        monkeypatch.setattr(main, "PROTO_NAMES", {"tcp": "TCP", "udp": "UDP"})

    def worker_running(self):
        return False


def _results(proto, ok, total):
    return [{"proto": proto, "status": "SUCCESS" if i < ok else "FAILURE"} for i in range(total)]


def test_the_first_render_builds_one_row_per_protocol(monkeypatch):
    app = InsightsApp(monkeypatch)
    app.results = _results("tcp", 2, 4) + _results("udp", 1, 4)
    app.render_insights()
    assert set(app._insight_rows) == {"tcp", "udp"}


def test_a_second_render_reuses_the_rows(monkeypatch):
    app = InsightsApp(monkeypatch)
    app.results = _results("tcp", 2, 4)
    app.render_insights()
    first = app.created
    assert first > 0

    # one more success: the numbers change, the widgets must not
    app.results = _results("tcp", 3, 4)
    app.render_insights()
    assert app.created == first, f"{app.created - first} widgets were recreated for one new number"

    row = app._insight_rows["tcp"]
    assert row["rate"].conf["text"] == "75%"
    assert row["count"].conf["text"] == "3/4"


def test_a_new_protocol_adds_only_its_own_row(monkeypatch):
    app = InsightsApp(monkeypatch)
    app.results = _results("tcp", 1, 2)
    app.render_insights()
    before = app.created

    app.results += _results("udp", 2, 2)
    app.render_insights()
    added = app.created - before
    assert added > 0, "a new protocol needs its row built"
    assert set(app._insight_rows) == {"tcp", "udp"}
    assert app._insight_rows["tcp"]["rate"].conf["text"] == "50%", "the existing row kept its numbers"


def test_a_cleared_run_parks_the_rows_instead_of_forgetting_them(monkeypatch):
    """Re-testing must not rebuild from scratch, so the widgets are kept and hidden."""
    app = InsightsApp(monkeypatch)
    app.results = _results("tcp", 1, 2)
    app.render_insights()
    row = app._insight_rows["tcp"]

    app.results = []
    app.render_insights()
    assert not row["row"].packed, "a protocol with no results should not still be shown"

    app.results = _results("tcp", 2, 2)
    app.render_insights()
    assert row["row"].packed and app._insight_rows["tcp"] is row, "it should come back as itself"


def test_the_bar_follows_the_rate(monkeypatch):
    app = InsightsApp(monkeypatch)
    app.results = _results("tcp", 1, 4)
    app.render_insights()
    assert app._insight_rows["tcp"]["bar"].shown == 0.25

    app.results = _results("tcp", 4, 4)
    app.render_insights()
    assert app._insight_rows["tcp"]["bar"].shown == 1.0


def test_no_results_says_so_once(monkeypatch):
    app = InsightsApp(monkeypatch)
    app.render_insights()
    empty = app._insight_rows[None]
    assert empty.conf["text"] == main.t("works_empty")
    assert empty.packed

    app.render_insights()          # and it is reused, not stacked
    assert app._insight_rows[None] is empty


def test_ranking_order_puts_best_first_and_reorders_without_rebuilding(monkeypatch):
    app = InsightsApp(monkeypatch)
    app.results = _results("tcp", 1, 4) + _results("udp", 3, 4)
    app.render_insights()
    slaves = app.works_rows.pack_slaves()
    assert slaves == [app._insight_rows["udp"]["row"], app._insight_rows["tcp"]["row"]]

    created_before = app.created
    # Now tcp overtakes udp: order must flip in place without recreating widgets.
    app.results = _results("tcp", 4, 4) + _results("udp", 1, 4)
    app.render_insights()
    assert app.created == created_before
    assert app.works_rows.pack_slaves() == [
        app._insight_rows["tcp"]["row"],
        app._insight_rows["udp"]["row"],
    ]


def test_rate_color_separates_viable_routes_from_dead_ones():
    assert main.rate_color(0.0) == main.BAD
    assert main.rate_color(0.04) == main.BAD
    assert main.rate_color(0.13) == main.WARN
    assert main.rate_color(0.35) == main.GOOD


def test_render_insights_updates_bar_fill_color_when_tier_changes(monkeypatch):
    class RealLikeBar(Bar):
        def __init__(self, parent, track, fill, **kw):
            super().__init__(parent=parent, **kw)
            self._track = track
            self._fill = fill
            self.applied_fg = None
            self.applied_progress = None

        def show(self, value):
            self.shown = value
            self.applied_fg = self._track
            self.applied_progress = self._fill

    app = InsightsApp(monkeypatch)
    monkeypatch.setattr(main, "Bar", RealLikeBar)

    app.results = _results("tcp", 0, 2)
    app.render_insights()
    bar = app._insight_rows["tcp"]["bar"]
    assert bar._fill == "#BAD"
    assert bar.applied_progress == "#BAD"
    assert app._insight_rows["tcp"]["rate"].conf["text_color"] == "#BAD"

    app.results = _results("tcp", 2, 2)
    app.render_insights()
    assert bar._fill == "#GOOD"
    assert bar.applied_progress == "#GOOD"
    assert bar.applied_fg == main.BORDER
    assert app._insight_rows["tcp"]["rate"].conf["text_color"] == "#GOOD"

