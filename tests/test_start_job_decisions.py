"""The two behaviours the mutation round found untested: resume on a starred run, and the menu.

Both are in start_job and show_row_menu, which build a lot of widgets. The methods are exercised on a
bare object with only the attributes they read, so a mutation of those two lines fails here.
"""
import main


def route(proto="ikev2", port=500, city="A", node="a", country="X"):
    return {"city": city, "node": node, "country": country, "proto": proto, "port": port, "ping": 1}


class Decide:
    """start_job's decisions, without the widgets it would touch afterwards."""

    def __init__(self, resume_switch=True, stored=99, answer=True):
        self._resume = resume_switch
        self._stored = stored
        self._answer = answer
        self.toasts = []
        self.cleared = 0
        self.reloaded = 0
        self.started = None
        self.sw_resume = type("S", (), {"get": lambda _s: self._resume})()
        self.worker = type("W", (), {
            "running": False,
            "db": type("D", (), {
                "get_row_count": lambda _d: self._stored,
                "clear_db": self._clear,
            })(),
            "start": self._start,
        })()

    def _clear(self):
        self.cleared += 1

    def _start(self, plan, opts):
        self.started = (plan, opts)

    def toast(self, text, kind=None, ms=None):
        self.toasts.append(text)

    # the pieces start_job uses besides the Tk widgets
    def get_plan(self):
        return {"ikev2": [500]}

    def scope_locations(self):
        return [{"city": "A", "location": "a", "country": "X", "continent": "Y", "is_free": False}]

    def test_count(self):
        return 1

    def scope_summary(self):
        return "scope", "sub"

    def save_all_config(self):
        pass

    def set_connected(self, _v):
        pass

    def set_running_ui(self, *a, **k):
        pass

    def show_hero(self, *a, **k):
        pass

    def render_header(self):
        pass

    def render_insights(self):
        pass

    def view_after_start(self):
        return "Results"

    def set_view(self, _name):
        pass

    def reload_results_table(self):
        self.reloaded += 1

    def refresh_cli_status(self):
        return "cli"

    def read_number(self, entry, key, lo, hi):
        return 25

    def valid_ping_host(self, host):
        return True

    def flag_invalid(self, *a):
        pass

    def focus_cli_entry(self):
        pass

    entry_timeout = type("E", (), {"get": lambda _s: "25"})()
    entry_settle = type("E", (), {"get": lambda _s: "2"})()
    entry_ping_count = type("E", (), {"get": lambda _s: "5"})()
    entry_ping_host = type("E", (), {"get": lambda _s: "1.1.1.1"})()
    sw_random_cities = type("S", (), {"get": lambda _s: False})()
    sw_chaos = type("S", (), {"get": lambda _s: False})()
    sw_stop_success = type("S", (), {"get": lambda _s: False})()
    current_profile_name = "Manual"
    runner = None

    # widgets start_job touches after the decision is made
    lbl_caption = type("L", (), {"configure": lambda *a, **k: None})()
    lbl_prog_left = type("L", (), {"configure": lambda *a, **k: None})()
    lbl_prog_right = type("L", (), {"configure": lambda *a, **k: None})()
    progress_bar = type("P", (), {"show": lambda *a, **k: None})()
    step = None
    run = None

    start_job = main.App.start_job
    read_run_settings = main.App.read_run_settings
    pending_test_count = main.App.pending_test_count
    _end_quick_find = main.App._end_quick_find


def ask(monkeypatch, answer):
    asked = []

    def fake_ask(*a, **k):
        asked.append(1)
        return answer

    monkeypatch.setattr(main, "ask_yes_no", fake_ask)
    return asked


def test_a_starred_run_ignores_the_resume_switch(monkeypatch):
    # A health check must re-test the saved routes. Honouring "skip already tested" would silently
    # test nothing, which is the opposite of what the button promises.
    app = Decide(resume_switch=True)
    ask(monkeypatch, True)
    app.start_job(routes=[route()])
    _, opts = app.started
    assert opts["resume"] is False


def test_a_starred_run_never_clears_the_database(monkeypatch):
    app = Decide(resume_switch=True, stored=500)
    asked = ask(monkeypatch, True)
    app.start_job(routes=[route()])
    assert app.cleared == 0, "a health check must not erase a full sweep"
    assert asked == [], "and it must not ask to start fresh"
    assert app.reloaded == 0


def test_a_normal_run_still_honours_the_resume_switch(monkeypatch):
    app = Decide(resume_switch=True)
    ask(monkeypatch, True)
    app.start_job()
    _, opts = app.started
    assert opts["resume"] is True


def test_a_normal_run_still_asks_and_clears(monkeypatch):
    app = Decide(resume_switch=False, stored=500)
    asked = ask(monkeypatch, True)
    app.start_job()
    assert asked, "the full-sweep path keeps its warning"
    assert app.cleared == 1


# --- the multi-selection menu is asserted in tests/test_ux_fixes_ui.py, on a real App ----------


def test_a_starred_run_honours_stop_on_success(monkeypatch):
    # It used to be forced off here, on the argument that a health check must test every route. That
    # is the user's call, not this function's: someone who ticks the switch wants the first route
    # that works. Reported as "stop on first success does not work for starred routes".
    app = Decide(resume_switch=False)
    app.sw_stop_success = type("S", (), {"get": lambda _s: True})()
    ask(monkeypatch, True)
    app.start_job(routes=[route()])
    _, opts = app.started
    assert opts["stop_on_success"] is True


def test_a_starred_run_respects_the_switch_when_it_is_off(monkeypatch):
    # And the switch still means what it says in both directions.
    app = Decide(resume_switch=False)
    app.sw_stop_success = type("S", (), {"get": lambda _s: False})()
    ask(monkeypatch, True)
    app.start_job(routes=[route()])
    _, opts = app.started
    assert opts["stop_on_success"] is False


def test_a_normal_run_still_honours_stop_on_success(monkeypatch):
    app = Decide(resume_switch=False)
    app.sw_stop_success = type("S", (), {"get": lambda _s: True})()
    ask(monkeypatch, True)
    app.start_job()
    _, opts = app.started
    assert opts["stop_on_success"] is True

class Starter(Decide):
    """test_starred_routes on a bare object: it records whether a run began."""

    def __init__(self):
        super().__init__(resume_switch=False)
        self.starred = [route()]
        self.runs = 0

    def valid_starred(self):
        return list(self.starred)

    def reload_results_table(self):
        pass

    def start_job(self, routes=None):
        self.runs += 1
        self.worker.running = True

    test_starred_routes = main.App.test_starred_routes


def test_test_starred_marks_the_run_only_when_it_started():
    app = Starter()
    app.test_starred_routes()
    assert app.runs == 1
    assert app._testing_starred is True


def test_test_starred_does_not_mark_anything_when_it_bails():
    # No routes to test: the method returns before starting, and must leave no flag behind.
    app = Starter()
    app.starred = []
    app.get_plan = lambda: {}
    app.test_starred_routes()
    assert app.runs == 0
    assert getattr(app, "_testing_starred", False) is False

def test_a_starred_run_that_start_job_refuses_leaves_no_flag():
    # Routes exist, but start_job bails (no CLI). The flag must not be left set: the end of a later
    # normal run would then save the starred list for a run that never happened.
    class Refuses(Starter):
        def start_job(self, routes=None):
            self.runs += 1
            self.worker.running = False      # started and bailed

    app = Refuses()
    app.test_starred_routes()
    assert app.runs == 1
    assert getattr(app, "_testing_starred", False) is False


def test_a_run_over_a_starred_route_remembers_to_save_the_pings():
    """Test selected on a row that is also starred must persist the fresh ping.

    The flag used to be set only by test_starred_routes(), so a run started from a Shift-select in
    Results measured the route, showed the number, and threw it away on exit.

    This drives main.App.start_job itself, not the stub on Starter(): the stub never runs the real
    body, so a mutation in it would go unnoticed.
    """
    class Runner(Starter):
        start_job = main.App.start_job
        read_run_settings = main.App.read_run_settings
        _end_quick_find = main.App._end_quick_find

    app = Runner()
    app.worker.running = False
    app.get_plan = lambda: {"udp": [443]}
    app.scope_locations = lambda: []
    app.starred = [{"country": "Peru", "city": "Lima", "node": "Miraflores",
                    "proto": "udp", "port": 443, "ping": 90}]
    app._testing_starred = False
    app.start_job(routes=[{"country": "Peru", "city": "Lima", "node": "Miraflores",
                           "proto": "udp", "port": 443}])
    assert app._testing_starred is True, "a run that covers a starred route must save its pings"


def test_a_run_over_unstarred_routes_leaves_the_flag_alone():
    class Runner(Starter):
        start_job = main.App.start_job
        read_run_settings = main.App.read_run_settings
        _end_quick_find = main.App._end_quick_find

    app = Runner()
    app.worker.running = False
    app.get_plan = lambda: {"tcp": [443]}
    app.scope_locations = lambda: []
    app.starred = [{"country": "Peru", "city": "Lima", "node": "Miraflores",
                    "proto": "udp", "port": 443, "ping": 90}]
    app._testing_starred = False
    app.start_job(routes=[{"country": "Chile", "city": "Santiago", "node": "Costanera",
                           "proto": "tcp", "port": 443}])
    assert app._testing_starred is False, "an unstarred route must not touch the starred list"
