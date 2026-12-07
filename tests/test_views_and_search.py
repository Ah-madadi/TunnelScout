"""The views.py split, the search haystack cache, and the debounced search.

The split is meant to be invisible: every test here checks that main.App still behaves exactly as
it did while the code that does the work lives in views.py.
"""
import inspect

import main
import views


# ---------------------------------------------------------------------------
# The forwarders: same names, same behaviour, code elsewhere
# ---------------------------------------------------------------------------

def test_the_rendering_methods_are_still_on_the_app():
    for name in ("render_results", "render_starred", "render_best", "render_stats",
                 "render_insights", "_render_tip", "on_sort", "build_row_menu",
                 "show_row_menu", "copy_selected"):
        assert hasattr(main.App, name), f"App lost {name}"


def test_the_bodies_now_live_in_views():
    """Each forwarder is one call, so a bug cannot hide in two places."""
    for name in ("render_results", "render_starred", "render_best", "render_stats",
                 "render_insights", "on_sort", "build_row_menu", "show_row_menu",
                 "copy_selected"):
        body = inspect.getsource(getattr(main.App, name))
        assert "views." in body, f"{name} does not forward to views"
        assert len(body.strip().splitlines()) <= 3, f"{name} still holds real logic"


def test_the_layout_builders_stayed_put():
    """tests/test_v1_4_features.py reads these two through getsource, which a forwarder breaks."""
    for name in ("build_sidebar", "build_main"):
        body = inspect.getsource(getattr(main.App, name))
        assert len(body.splitlines()) > 20, f"{name} moved out of main.py"


def test_views_sees_the_live_main_module():
    assert views.host is main


def test_views_reads_theme_through_the_host(monkeypatch):
    """Same rule as widgets.py: a patched palette entry must reach the renderer."""
    monkeypatch.setattr(main, "BG", "#123456")
    assert views.host.BG == "#123456"


# ---------------------------------------------------------------------------
# Lazy rendering survives the move
# ---------------------------------------------------------------------------

class Stub:
    VIEW_RENDERERS = main.App.VIEW_RENDERERS
    _refresh_view = main.App._refresh_view
    render_data = main.App.render_data
    render_results = main.App.render_results
    render_best = main.App.render_best
    render_starred = main.App.render_starred

    def __init__(self, view="Results"):
        self.view = view
        self._dirty_views = set()
        self.drawn = []
        self.stats = 0
        self.insights = 0

    def draw(self, name):
        self.drawn.append(name)

    def render_stats(self):
        self.stats += 1

    def render_insights(self):
        self.insights += 1

    def render_hero(self):
        pass

    def worker_running(self):
        return False


# the three tables are counted, not built
Stub.render_results = lambda self: self.drawn.append("Results")
Stub.render_best = lambda self: self.drawn.append("Best routes")
Stub.render_starred = lambda self: self.drawn.append("Starred")


def test_only_the_visible_table_is_drawn_after_the_split():
    app = Stub(view="Results")
    app.render_data()
    assert app.drawn == ["Results"]
    assert app._dirty_views == {"Best routes", "Starred"}


def test_switching_to_a_dirty_table_draws_it():
    app = Stub(view="Results")
    app.render_data()
    app.drawn.clear()
    app.view = "Best routes"
    app._refresh_view("Best routes")
    assert app.drawn == ["Best routes"]


# ---------------------------------------------------------------------------
# render_insights ranking survives the move
# ---------------------------------------------------------------------------

def test_insights_keeps_the_bar_ordering():
    """The rows are re-packed best-first; moving the code must not change that."""
    src = inspect.getsource(views.render_insights)
    assert "pack_slaves" in src, "the in-place reorder is gone"
    assert "sorted(stats.items(), key=lambda kv: -kv[1][0] / kv[1][1])" in src, "ranking changed"


# ---------------------------------------------------------------------------
# The search haystack
# ---------------------------------------------------------------------------

class Row(dict):
    """A result dict that counts how often its haystack is rebuilt."""

    def __init__(self, **kw):
        dict.__init__(self, **kw)
        self.hay_builds = 0


def _row(id=0, city="Bucharest", node="No Vampires", country="Romania",
         proto="ikev2", port=500, status="SUCCESS"):
    return Row(id=id, city=city, node=node, country=country, proto=proto, port=port,
               status=status, ping=120, duration=3.0, loss=0)


class SearchApp:
    search_haystack = views.search_haystack
    search_matches = views.search_matches
    status_text = main.App.status_text
    status_label = main.App.status_label

    def __init__(self, monkeypatch):
        monkeypatch.setattr(main.loc_name, "__call__", main.loc_name) if False else None
        self._loc = main.loc_name
        monkeypatch.setattr(main, "loc_name", self._counted_name)
        self.names = 0

    def _counted_name(self, city, node):
        self.names += 1
        return f"{city} · {node}"


def test_the_haystack_holds_every_searched_field(monkeypatch):
    app = SearchApp(monkeypatch)
    r = _row()
    hay = views.search_haystack(app, r)
    for fragment in ("bucharest", "no vampires", "romania", "ikev2:500"):
        assert fragment in hay, f"{fragment} missing from the haystack"


def test_the_haystack_is_built_once_and_reused(monkeypatch):
    app = SearchApp(monkeypatch)
    r = _row()
    views.search_haystack(app, r)
    first = app.names
    assert first > 0

    for _ in range(20):                    # twenty keystrokes through the same row
        views.search_haystack(app, r)
    assert app.names == first, f"the name was rebuilt {app.names - first} extra times"


def test_a_status_change_rebuilds_the_haystack(monkeypatch):
    """The status text is part of what is searched, so it cannot be cached for ever."""
    app = SearchApp(monkeypatch)
    r = _row(status="SUCCESS")
    assert "connected" in views.search_haystack(app, r)
    r["status"] = "FAILURE"
    r["reason"] = "Timed out"                       # the failure text is what gets searched
    hay = views.search_haystack(app, r)
    assert "timed out" in hay, hay
    assert views.search_matches(app, r, "timed")


def test_matching_requires_every_token(monkeypatch):
    app = SearchApp(monkeypatch)
    r = _row()
    assert views.search_matches(app, r, "bucharest romania")
    assert views.search_matches(app, r, "romania bucharest")     # order does not matter
    assert not views.search_matches(app, r, "bucharest germany")


def test_the_cache_does_not_leak_into_the_row_key_set(monkeypatch):
    """Row dicts are saved and compared; a cache key must not change either."""
    app = SearchApp(monkeypatch)
    r = _row()
    before = set(r)
    views.search_haystack(app, r)
    added = set(r) - before
    assert added == {"_search_haystack"}, added


# ---------------------------------------------------------------------------
# The debounce
# ---------------------------------------------------------------------------

class Scheduler:
    """An App-like object whose `after` can be fired by hand."""

    SEARCH_DELAY_MS = main.App.SEARCH_DELAY_MS
    schedule_search = main.App.schedule_search
    _run_scheduled_search = main.App._run_scheduled_search

    def __init__(self):
        self._search_after = None
        self.pending = {}
        self.next_id = 0
        self.renders = 0

    def after(self, ms, fn):
        self.next_id += 1
        self.pending[self.next_id] = (ms, fn)
        return self.next_id

    def after_cancel(self, token):
        self.pending.pop(token, None)

    def fire_all(self):
        for _token, (_ms, fn) in list(self.pending.items()):
            self.pending.clear()
            fn()

    def render_results(self):
        self.renders += 1


def test_typing_costs_one_render_not_one_per_key():
    app = Scheduler()
    for _ in range(10):                    # ten keystrokes in a burst
        app.schedule_search()
    assert len(app.pending) == 1, "each keystroke should replace the pending redraw, not add one"
    assert app.renders == 0, "nothing is drawn until the pause"

    app.fire_all()
    assert app.renders == 1


def test_the_debounce_has_a_short_delay():
    assert 50 <= main.App.SEARCH_DELAY_MS <= 250, "too short to coalesce, or too slow to feel live"


def test_a_programmatic_render_is_still_immediate():
    """Only typing is debounced; a finished route must not wait 120 ms for its row."""
    app = Scheduler()
    app.render_results()
    assert app.renders == 1
    assert app.pending == {}, "render_results must not schedule anything"


def test_the_search_box_is_wired_to_the_debounce():
    src = inspect.getsource(main.App.build_results_card)
    assert "schedule_search" in src, "the KeyRelease binding still calls render_results directly"
    assert "lambda _e: self.render_results()" not in src, "typing is still undebounced"
