"""Three bugs found in the v1.7.2 audit, each with the failure it was.

Every test here fails on the code before the fix. They are grouped in one file because they share
a cause: work that reached the UI or a shared resource without being serialized, ordered, or
reported anywhere a packaged build can see.
"""
import sys
import threading
import time

import main
import window_ops


# ---------------------------------------------------------------------------
# 1. Two CLI calls at once shared one output file
# ---------------------------------------------------------------------------

class _Result:
    def __init__(self, code=0):
        self.returncode = code


def _worker_with_fake_cli(monkeypatch, delay=0.25):
    """A worker whose CLI writes a tagged line, pauses, then writes a closing line."""
    from worker import WindscribeWorker

    w = WindscribeWorker.__new__(WindscribeWorker)
    w.cli_cmd = "fake-cli"
    w.consecutive_timeouts = 0
    w.log = lambda *a, **k: None
    w._cli_out_path = None
    # __new__ skips __init__, so the lock the fix adds has to be set by hand
    w._cli_lock = threading.Lock()

    def fake_run(cmd, stdout=None, stderr=None, timeout=None, **kw):
        tag = cmd[-1]
        stdout.write("BEGIN-" + tag + "\n")
        stdout.flush()
        time.sleep(delay)
        stdout.write("END-" + tag + "\n")
        stdout.flush()
        return _Result(0)

    monkeypatch.setattr(main, "subprocess", type("S", (), {"run": staticmethod(fake_run),
                                                           "STDOUT": -2,
                                                           "TimeoutExpired": Exception})())
    monkeypatch.setattr(main, "hidden_process_kwargs", lambda: {})
    return w


def test_a_real_worker_owns_the_lock_its_run_cli_takes():
    """The regression that shipped in 1.7.3: run_cli took a lock __init__ never created.

    Both tests below this one build the worker with __new__ and set _cli_lock by hand, so they
    passed while every real worker raised AttributeError on its first status read - which is why
    1.7.3 could not connect or report anything. This one constructs the real object.
    """
    from worker import WindscribeWorker

    class App:
        def post(self, *a, **k):
            pass

        def log_message(self, *a, **k):
            pass

        def __getattr__(self, name):
            return lambda *a, **k: None

    w = WindscribeWorker(App(), sys.executable)
    assert hasattr(w, "_cli_lock"), "__init__ must create the lock run_cli takes"
    code, out = w.run_cli(["-c", "print('cli-ok')"], timeout=30)
    assert code == 0, out
    assert "cli-ok" in out


def test_two_cli_calls_do_not_steal_each_others_output(monkeypatch):
    """A firewall toggle while an IP rotation is in flight read the rotation's output.

    Both calls shared `_cli_out_path`, so one truncated the file the other was reading. The
    firewall handler then parsed the rotate text and could report the wrong state.
    """
    w = _worker_with_fake_cli(monkeypatch)

    results = {}
    threads = [threading.Thread(target=lambda tag=tag: results.__setitem__(tag, w.run_cli([tag])))
               for tag in ("firewall", "rotate")]
    threads[0].start()
    time.sleep(0.03)           # let the first call open the file before the second arrives
    threads[1].start()
    for t in threads:
        t.join(10)

    assert set(results) == {"firewall", "rotate"}
    for tag, (_code, out) in results.items():
        other = "rotate" if tag == "firewall" else "firewall"
        assert "BEGIN-" + tag in out and "END-" + tag in out, \
            f"{tag} lost its own output: {out!r}"
        assert other not in out, f"{tag} returned fragments of {other}: {out!r}"


# ---------------------------------------------------------------------------
# 2. Closing during a run tore the worker down before asking
# ---------------------------------------------------------------------------

class _Pool:
    def __init__(self):
        self.destroyed = False

    def cleanup(self):
        self.destroyed = True


class _TornDownWorker:
    def __init__(self, running=True):
        self.running = running
        self.calls = []
        self._docker_pool = _Pool()
        self.stop_event = type("E", (), {"set": lambda s: self.calls.append("stop_event")})()

    def cleanup(self):
        # mirrors worker.cleanup: it drops the pool and destroys it
        self.calls.append("cleanup")
        pool = getattr(self, "_docker_pool", None)
        if pool is not None:
            self._docker_pool = None
            pool.cleanup()


class _CloseApp:
    on_close = main.App.on_close

    def __init__(self, running=True):
        self.worker = _TornDownWorker(running=running)
        self.sw_tray = None
        self.relaunch = False
        self.config_data = {}
        self._watchdog = None
        self._tray = None

    def _get_tray(self):
        return None

    def _end_quick_find(self):
        pass

    def _disarm_watchdog(self):
        self.config_data["disarmed"] = True

    def state(self):
        return "normal"

    def geometry(self):
        return "1280x800+0+0"

    def save_all_config(self):
        pass

    def log_message(self, *a, **k):
        pass

    def destroy(self):
        self.config_data["destroyed"] = True


def test_declining_the_quit_does_not_destroy_the_running_pool(monkeypatch):
    """cleanup() ran before the question, so answering "No" left a live run with no pool.

    It also cleared `_cli_out_path` mid-call and force-removed any Docker containers the sweep
    was using - all before the user had said whether they wanted to quit.
    """
    app = _CloseApp(running=True)
    monkeypatch.setattr(main, "ask_yes_no", lambda *a, **k: False)

    window_ops.on_close(app, main)

    assert app.worker.calls == [], f"the worker was touched before the user answered: {app.worker.calls}"
    assert app.worker._docker_pool is not None, "the pool must survive a cancelled quit"
    assert app.worker._docker_pool.destroyed is False


def test_confirming_the_quit_still_stops_and_cleans_up(monkeypatch):
    """The fix reorders, it does not remove: saying Yes must still stop and clean up."""
    app = _CloseApp(running=True)
    monkeypatch.setattr(main, "ask_yes_no", lambda *a, **k: True)

    window_ops.on_close(app, main)

    assert "stop_event" in app.worker.calls
    assert "cleanup" in app.worker.calls
    assert app.worker._docker_pool is None


def test_closing_while_idle_still_cleans_up(monkeypatch):
    app = _CloseApp(running=False)
    monkeypatch.setattr(main, "ask_yes_no", lambda *a, **k: True)

    window_ops.on_close(app, main)

    assert "cleanup" in app.worker.calls
    assert "stop_event" not in app.worker.calls


# ---------------------------------------------------------------------------
# 3. In a --noconsole build every error print went to os.devnull
# ---------------------------------------------------------------------------

def test_a_packaged_build_sends_errors_to_the_log_file(monkeypatch, tmp_path):
    """main redirects a missing stdout to os.devnull; the packaged exe has no console at all.

    So `print("Config Save Error: ...")`, the UI queue's "UI error: ..." and Tk's own callback
    tracebacks all went nowhere: a settings save that failed said nothing to anyone.
    """
    log = tmp_path / "tunnelscout.log"
    monkeypatch.setattr(main, "LOG_FILE", str(log))
    monkeypatch.setattr(sys, "frozen", True, raising=False)

    saved_out, saved_err = sys.stdout, sys.stderr
    try:
        assert main.redirect_streams_to_log() is True
        print("a packaged-build error line")
        sys.stderr.write("a packaged-build traceback\n")
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        sys.stdout, sys.stderr = saved_out, saved_err

    assert log.exists(), "nothing was written to the log"
    text = log.read_text(encoding="utf-8", errors="replace")
    assert "a packaged-build error line" in text
    assert "a packaged-build traceback" in text


def test_a_source_run_keeps_its_own_streams(monkeypatch):
    """Running from source has a real console; do not hijack it or pytest's capture."""
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    before = sys.stdout
    assert main.redirect_streams_to_log() is False
    assert sys.stdout is before


def test_the_redirect_is_wired_into_startup():
    """The definition alone proves nothing; the call has to be there too."""
    import inspect
    src = inspect.getsource(main)
    calls = [ln for ln in src.splitlines() if ln.strip() == "redirect_streams_to_log()"]
    assert calls, "the helper is defined but nothing calls it"
    # and it must run after LOG_FILE exists, or it would point at the wrong path
    assert src.index("LOG_FILE = ") < src.index("\nredirect_streams_to_log()")

# ---------------------------------------------------------------------------
# 4. Paid-only servers were dropped without a word
# ---------------------------------------------------------------------------

def test_a_free_account_reports_the_paid_servers_it_dropped():
    """The step counter jumped and nothing explained it: a 48-test batch attempted about half.

    _run skips a paid node once a Free account has proved it cannot use one, and that branch was
    a bare `continue`. The run then reported 48 tests having tried roughly 24, with no line
    accounting for the rest.
    """
    from worker import WindscribeWorker

    lines = []
    w = WindscribeWorker.__new__(WindscribeWorker)
    w.log = lambda msg, tag='INFO': lines.append((tag, msg))

    w.report_paid_skips(0)
    assert lines == [], 'a batch that skipped nothing must stay quiet'

    w.report_paid_skips(7)
    assert len(lines) == 1
    assert lines[0][0] == 'WARN'
    assert '7' in lines[0][1] and 'Free' in lines[0][1]


def test_the_skip_branch_counts_and_reports():
    """The counter and the report have to be wired into the loop, not just exist."""
    import inspect
    src = inspect.getsource(main.WindscribeWorker._run)
    assert 'batch_skipped_paid += 1' in src, 'the skip branch no longer counts'
    assert 'report_paid_skips(batch_skipped_paid)' in src, 'nothing reports the count'
