"""The two guards behind Ctrl+A / Ctrl+F, and the worker's single-job rule.

Both were found by a flaky test, not by reading the code:

* Ctrl+A in the search box selected table rows whenever the window had lost the OS focus.
  focus_get() is None in exactly that state, so a check that only looked at the focused widget
  fell through. The key's own widget is what has to be asked.
* Two fast clicks on Start put two _run threads on one worker. Both drove the same CLI and the
  first one's cleanup cleared `running` while the second was still testing.
"""
import os
import sys
import threading

import pytest

import main

def _no_real_window():
    """True when a real App cannot be built: no display, or only the stub toolkit.

    conftest replaces tkinter/customtkinter with stub modules when the real ones are missing, and a
    stub module has no __file__. Checking for that is what lets these three skip in the headless run
    instead of erroring inside the fixture (the stub App has no .title()).
    """
    ctk = sys.modules.get("customtkinter")
    if ctk is None or getattr(ctk, "__file__", None) is None:
        return True
    return sys.platform.startswith("linux") and not os.environ.get("DISPLAY")


needs_display = pytest.mark.skipif(_no_real_window(),
                                   reason="building a real Tk window needs a GUI toolkit and a display")


class FakeEvent:
    def __init__(self, widget, keycode=65, state=0x4):
        self.widget, self.keycode, self.state = widget, keycode, state


# --- Ctrl+A / Ctrl+F with no OS focus ----------------------------------------------------------

@needs_display
def test_ctrl_a_leaves_the_search_box_alone_when_the_window_has_no_focus(real_app):
    """The regression: focus_get() is None, and that must not turn into 'select the rows'."""
    real_app.results = [{"id": 0, "city": "C0", "node": "n0", "country": "X", "proto": "ikev2",
                         "port": 500, "status": "SUCCESS", "duration": 1.0, "ping": 90, "loss": 0}]
    real_app.render_results()
    real_app.update()
    real_app.tree.selection_set(())

    real_app.focus_get = lambda: None            # what an unfocused window actually reports
    try:
        result = real_app._on_ctrl_a_table(FakeEvent(real_app.entry_search))
        selected = real_app.tree.selection()
    finally:
        del real_app.focus_get

    assert result is None, "Ctrl+A in the entry must not be swallowed by the table handler"
    assert selected == (), "no row may be selected while the user is typing in the search box"


@needs_display
def test_ctrl_f_also_trusts_the_widget_it_came_from(real_app):
    """Ctrl+F in a text box means the entry's own behaviour, focused window or not."""
    real_app.focus_get = lambda: None
    try:
        result = real_app._on_shortcut(FakeEvent(real_app.entry_search, keycode=70))
    finally:
        del real_app.focus_get
    assert result is None


@needs_display
def test_ctrl_a_still_selects_rows_when_the_table_has_the_key(real_app):
    """The guard must not be so wide that the table loses its own Ctrl+A."""
    real_app.results = [{"id": i, "city": f"C{i}", "node": f"n{i}", "country": "X",
                         "proto": "ikev2", "port": 500 + i, "status": "SUCCESS",
                         "duration": 1.0, "ping": 90, "loss": 0} for i in range(3)]
    real_app.render_results()
    real_app.update()
    real_app.set_view("Results")

    real_app.focus_get = lambda: None
    try:
        result = real_app._on_ctrl_a_table(FakeEvent(real_app.tree))
        selected = real_app.tree.selection()
    finally:
        del real_app.focus_get

    assert result == "break"
    assert len(selected) == 3, f"the table's own Ctrl+A must keep working, got {selected}"


# --- worker: one job at a time ------------------------------------------------------------------

@pytest.fixture
def worker():
    """A worker with its thread launch replaced, so the tests can count launches."""
    w = main.WindscribeWorker(app_instance=None)
    w._launched = []

    def fake_thread(target=None, args=(), daemon=None, **kw):
        w._launched.append(target.__name__)
        return type("T", (), {"start": lambda self: None, "join": lambda self, *a: None,
                              "is_alive": lambda self: False})()

    w._thread_cls = threading.Thread
    main.threading.Thread = fake_thread
    try:
        yield w
    finally:
        main.threading.Thread = w._thread_cls


def test_a_second_start_is_refused_while_a_run_is_in_flight(worker):
    assert worker.start([], {}) is True
    assert worker.start([], {}) is False
    assert worker._launched == ["_run"], f"exactly one _run thread, got {worker._launched}"


def test_connect_to_is_refused_while_busy(worker):
    worker.running = True
    assert worker.connect_to({"city": "C", "node": "n", "country": "X",
                              "proto": "ikev2", "port": 500}, 10) is False
    assert worker._launched == []


def test_disconnect_is_refused_while_busy(worker):
    worker.running = True
    assert worker.disconnect() is False
    assert worker._launched == []


def test_the_guard_survives_two_threads_racing_to_start(worker):
    """The real shape of the bug: two clicks, two threads, no gap between them."""
    results = []
    barrier = threading.Barrier(2)

    def click():
        barrier.wait()
        results.append(worker.start([], {}))

    real_thread = worker._thread_cls
    threads = [real_thread(target=click) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(results) == [False, True], f"one launch wins, one is refused, got {results}"
    assert worker._launched == ["_run"], f"exactly one _run thread, got {worker._launched}"


def test_each_action_still_launches_once_the_previous_finished(worker):
    assert worker.start([], {}) is True
    worker.running = False                        # what _run does in its finally
    assert worker.start([], {}) is True
    assert worker._launched == ["_run", "_run"]
