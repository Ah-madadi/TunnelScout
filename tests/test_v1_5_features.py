"""v1.5.0: the updater, and the three bugs it shipped with.

The updater is the first thing in this app that downloads and then *replaces* an executable, so its
tests are deliberately paranoid: a corrupt archive, an archive that tries to escape the extraction
directory, an update staged while a run is in progress. None of them execute the swap script - they
check what it would do.
"""
import json
import os
import zipfile

import main
import theme
import updater


# ---------------------------------------------------------------------------
# version parsing and comparison
# ---------------------------------------------------------------------------

def test_versions_parse_with_and_without_the_v_prefix():
    assert updater.parse_version("v1.5.0") == (1, 5, 0)
    assert updater.parse_version("1.5.0") == (1, 5, 0)
    assert updater.parse_version(" v1.4.10 ") == (1, 4, 10), "ten is newer than nine, not a string"


def test_a_tag_that_is_not_a_release_is_not_an_update():
    for tag in ("v1.5", "1.5.0-rc1", "nightly", "", None, 1.5):
        assert updater.parse_version(tag) is None, tag
        assert updater.is_newer(tag, "1.4.0") is False, tag


def test_is_newer_is_strict():
    assert updater.is_newer("v1.5.0", "1.4.0") is True
    assert updater.is_newer("v1.4.0", "1.4.0") is False, "the running version is not an update"
    assert updater.is_newer("v1.3.9", "1.4.0") is False
    assert updater.is_newer("v1.4.1", "1.4.0") is True


# ---------------------------------------------------------------------------
# asset selection
# ---------------------------------------------------------------------------

def test_each_build_target_picks_its_own_artifact():
    cases = {
        ("Windows", "AMD64"): "TunnelScout-windows-x64.zip",
        ("Linux", "x86_64"): "TunnelScout-linux-x64.zip",
        ("Linux", "aarch64"): "TunnelScout-linux-arm64.zip",
        ("Darwin", "x86_64"): "TunnelScout-macos-x64.zip",
        ("Darwin", "arm64"): "TunnelScout-macos-arm64.zip",
    }
    for (system, machine), want in cases.items():
        assert updater.asset_name(system, machine) == want, (system, machine)


def test_a_platform_we_do_not_build_for_gets_no_asset():
    assert updater.asset_name("FreeBSD", "x86_64") is None


def test_the_executable_name_follows_the_platform():
    assert updater.binary_name("Windows") == "TunnelScout.exe"
    assert updater.binary_name("Linux") == "TunnelScout"
    assert updater.binary_name("Darwin") == "TunnelScout"


# ---------------------------------------------------------------------------
# checking for a release
# ---------------------------------------------------------------------------

def _fetcher(payload):
    def fetch(url, timeout):
        return json.dumps(payload).encode() if isinstance(payload, dict) else payload
    return fetch


def test_a_newer_release_is_reported_as_newer():
    data = {"tag_name": "v1.5.0", "body": "notes", "assets": []}
    release, reason = updater.check("1.4.0", fetcher=_fetcher(data))
    assert reason == "newer"
    assert release == data and reason == "newer"
    assert release["tag_name"] == "v1.5.0"


def test_the_same_version_is_not_offered():
    release, reason = updater.check("1.5.0", fetcher=_fetcher({"tag_name": "v1.5.0"}))
    assert release is None and reason == "same"


def test_an_unreachable_github_is_an_ordinary_answer_not_an_error():
    """On a filtered network this is the expected result, so it must not raise."""
    def boom(url, timeout):
        raise OSError("api.github.com is blocked")

    release, reason = updater.check("1.4.0", fetcher=boom)
    assert release is None and reason == "unreachable"

    release, reason = updater.check("1.4.0", fetcher=_fetcher(b"<html>captive portal</html>"))
    assert release is None and reason == "unreachable"


def test_release_notes_are_bounded():
    long = {"body": "x" * 5000}
    notes = updater.release_notes(long, limit=100)
    assert len(notes) <= 103 and notes.endswith("...")


# ---------------------------------------------------------------------------
# the archive is not trusted
# ---------------------------------------------------------------------------

def _zip(tmp_path, members, name="a.zip"):
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as zf:
        for member, data in members.items():
            zf.writestr(member, data)
    return str(path)


def test_a_good_archive_yields_the_binary(tmp_path):
    src = _zip(tmp_path, {"TunnelScout.exe": b"binary", "locations.json": b"{}"})
    dest = str(tmp_path / "TunnelScout.exe.new")
    ok, got = updater.extract_binary(src, dest, system="Windows")
    assert ok and "TunnelScout.exe" in got
    assert open(dest, "rb").read() == b"binary"


def test_an_archive_that_climbs_out_of_the_directory_is_refused(tmp_path):
    """Zip slip: one '..' member is enough to write anywhere the process can."""
    src = _zip(tmp_path, {"TunnelScout.exe": b"binary", "../../evil.dll": b"payload"})
    dest = str(tmp_path / "TunnelScout.exe.new")
    ok, got = updater.extract_binary(src, dest, system="Windows")
    assert ok is False and got == []
    assert not os.path.exists(dest), "a refused archive must leave nothing behind"


def test_an_absolute_member_is_refused(tmp_path):
    src = _zip(tmp_path, {"TunnelScout.exe": b"binary", "C:/Windows/evil.dll": b"x"})
    ok, _ = updater.extract_binary(str(src), str(tmp_path / "o.new"), system="Windows")
    assert ok is False


def test_a_corrupt_archive_is_refused(tmp_path):
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"this is not a zip file")
    ok, got = updater.extract_binary(str(bad), str(tmp_path / "o.new"), system="Windows")
    assert ok is False and got == [], "a wrong download must not be extracted"


def test_an_archive_without_our_binary_is_refused(tmp_path):
    src = _zip(tmp_path, {"other.exe": b"x", "readme.txt": b"y"})
    ok, _ = updater.extract_binary(str(src), str(tmp_path / "o.new"), system="Windows")
    assert ok is False


def test_an_oversized_download_is_refused(tmp_path):
    """A wrong URL returning something enormous is not a release archive."""
    dest = str(tmp_path / "x.zip")
    ok = updater.download_asset("u", dest, fetcher=lambda u, t: b"x" * 5000, limit=1000)
    assert ok is False
    assert not os.path.exists(dest)


def test_a_download_lands_atomically(tmp_path):
    dest = tmp_path / "x.zip"
    ok = updater.download_asset("u", str(dest), fetcher=lambda u, t: b"PK\x03\x04data")
    assert ok and dest.read_bytes() == b"PK\x03\x04data"
    assert not (tmp_path / "x.zip.part").exists(), "the partial file must not survive"


# ---------------------------------------------------------------------------
# the Windows swap
# ---------------------------------------------------------------------------

def test_the_swap_script_waits_for_this_process_then_replaces_the_exe(tmp_path):
    staged = tmp_path / "TunnelScout.exe.new"
    staged.write_bytes(b"new build")
    app_dir = tmp_path / "app"
    app_dir.mkdir()

    script = updater.stage_windows_swap(str(staged), app_dir=str(app_dir), pid=4321)
    assert script and os.path.exists(script)
    body = open(script, encoding="utf-8").read()

    assert "4321" in body, "it has to know which PID to wait for"
    assert "tasklist" in body and "goto wait" in body, "it must wait, not race the running exe"
    assert str(app_dir / "TunnelScout.exe") in body
    assert str(staged) in body
    assert 'del "%~f0"' in body, "the helper is a temp file and has to clean itself up"

    # stage_windows_swap must not touch the real files; it only writes the script
    assert staged.read_bytes() == b"new build"
    assert not (app_dir / "TunnelScout.exe").exists()


def test_a_swap_without_a_staged_binary_is_refused(tmp_path):
    script = updater.stage_windows_swap(str(tmp_path / "missing.exe.new"), app_dir=str(tmp_path))
    assert script is None


def test_a_source_run_never_offers_to_replace_itself(monkeypatch):
    """python main.py has no exe to swap; overwriting main.py's folder is not the button's job."""
    monkeypatch.setattr(updater.sys, "frozen", False, raising=False)
    assert updater.can_self_update("Windows") is False
    monkeypatch.setattr(updater.sys, "frozen", True, raising=False)
    assert updater.can_self_update("Windows") is True
    assert updater.can_self_update("Linux") is False, "the swap script is Windows-only"


# ---------------------------------------------------------------------------
# the UI half: quiet vs manual, and the busy guard
# ---------------------------------------------------------------------------

class Updatey:
    def __init__(self, running=False):
        self.toasts = []
        self.worker = type("W", (), {"running": running})()
        self.posts = []
        self.checks = []

    toast = main.App.toast
    _update_checked = main.App._update_checked
    on_tunnel_connected = main.App.on_tunnel_connected
    restart_to_update = main.App.restart_to_update
    worker_running = main.App.worker_running
    _set_version_indicator = main.App._set_version_indicator
    download_update = main.App.download_update

    def _check_updates(self, **k):
        self.checks.append(k)

    def post(self, fn, *a, **k):
        self.posts.append((fn, a, k))

    def _toast(self, msg, kind="info", **k):
        self.toasts.append((msg, kind))


def _checked(app, release, reason, manual, retry=True):
    app._update_checked(release, reason, manual, retry)


def test_a_failed_quiet_check_says_nothing_and_arms_a_retry(monkeypatch):
    app = Updatey()
    monkeypatch.setattr(app, "toast", lambda m, k="info", **kw: app.toasts.append((m, k)))

    _checked(app, None, "unreachable", manual=False)

    assert app.toasts == [], "a quiet check that fails is not news"
    assert app._update_retry_pending is True, "it has to be retried once a tunnel is up"


def test_a_failed_manual_check_does_say_so(monkeypatch):
    app = Updatey()
    monkeypatch.setattr(app, "toast", lambda m, k="info", **kw: app.toasts.append((m, k)))

    _checked(app, None, "unreachable", manual=True)

    assert app.toasts, "the user clicked and deserves an answer"
    assert app.toasts[0][1] == "warn"


def test_an_up_to_date_manual_check_reports_the_version(monkeypatch):
    app = Updatey()
    monkeypatch.setattr(app, "toast", lambda m, k="info", **kw: app.toasts.append((m, k)))

    _checked(app, None, "same", manual=True)

    assert app.toasts and app.toasts[0][1] == "success"
    assert main.APP_VERSION in app.toasts[0][0]


def test_a_new_release_offers_an_update_action(monkeypatch):
    app = Updatey()
    seen = {}
    monkeypatch.setattr(app, "toast", lambda m, k="info", **kw: seen.update(msg=m, kw=kw))

    _checked(app, {"tag_name": "v1.5.0"}, "newer", manual=False)

    assert "v1.5.0" in seen["msg"]
    assert seen["kw"].get("action") is not None, "the toast has to carry the Update button"
    assert app._pending_release["tag_name"] == "v1.5.0"


def test_the_retry_after_connect_only_fires_when_armed(monkeypatch):
    app = Updatey()
    fired = app.checks

    app.on_tunnel_connected()
    assert fired == [], "nothing to retry yet"

    app._update_retry_pending = True
    app.on_tunnel_connected()
    assert len(fired) == 1 and fired[0]["retry_after_connect"] is False


def test_restart_to_update_refuses_while_a_run_is_in_progress(monkeypatch):
    app = Updatey(running=True)
    app._staged_update = "/tmp/TunnelScout.exe.new"
    monkeypatch.setattr(app, "toast", lambda m, k="info", **kw: app.toasts.append((m, k)))
    app.on_close = lambda: (_ for _ in ()).throw(AssertionError("must not close mid-run"))

    app.restart_to_update()

    assert app.toasts and app.toasts[0][1] == "warn"
    assert app._staged_update, "the staged build is kept so the click is not lost"


# ---------------------------------------------------------------------------
# the three bugs
# ---------------------------------------------------------------------------

class Reloady:
    def __init__(self):
        self.all_keys = {"old"}
        self.selected_keys = {"old", "gone"}
        self.locations = []
        self.rendered = self.refreshed = self.previewed = self.saved = 0

    def render_header(self):
        self.rendered += 1

    def refresh_locations_info(self):
        self.refreshed += 1

    def update_scope_preview(self, user_change=False):
        self.previewed += 1

    def save_all_config(self):
        self.saved += 1

    def log_message(self, *a, **k):
        pass
    reload_locations = main.App.reload_locations


def test_a_refreshed_server_list_updates_the_keys_and_the_selection(monkeypatch):
    fresh = [{"city": "A", "location": "a", "country": "X", "is_free": True},
             {"city": "B", "location": "b", "country": "Y", "is_free": False}]
    monkeypatch.setattr(main.LocationManager, "load_locations", staticmethod(lambda: fresh))
    monkeypatch.setattr(main, "loc_key", lambda l: f"{l['city']}/{l['location']}")

    app = Reloady()
    app.reload_locations()

    assert app.all_keys == {"A/a", "B/b"}, "a server added by the download must be selectable"
    assert app.selected_keys == set(), "and a removed one must leave the selection"
    assert app.refreshed and app.previewed, "the panel's counts describe the old list otherwise"
    assert app.saved, "the new key set is part of the saved config"


def test_a_failed_reload_leaves_everything_alone(monkeypatch):
    monkeypatch.setattr(main.LocationManager, "load_locations", staticmethod(lambda: []))
    app = Reloady()
    app.reload_locations()
    assert app.all_keys == {"old"} and not app.rendered


class Connecty:
    """One _connect_one, with the client and the worker's own helpers stubbed."""

    def __init__(self, stop_after):
        self.stop_after = stop_after
        self.logs = []
        self.finished = None
        self.worker = type("W", (), {"running": True})()
        self.stop_event = type("S", (), {"is_set": lambda _s: self.stop_after == "always"})()

    def log(self, msg, tag="INFO"):
        self.logs.append((msg, tag))

    def phase(self, *a, **k):
        pass

    def ensure_disconnected(self):
        return True

    def run_cli(self, *a, **k):
        return 0, "Disconnected"

    def now(self):
        return 0.0

    def wait_for_connection(self, *a, **k):
        # Stop arrives *during* the handshake, which is exactly the reported case
        self.stop_after = "always"
        return False, 0.0

    def settle_and_ping(self, *a, **k):
        return False, None, ""

    def app_post(self, fn, *a, **k):
        self.finished = (fn, a, k)


def test_stop_during_a_single_connect_records_nothing(monkeypatch):
    """The user left; there is no verdict. A FAILURE row and a red toast are both wrong."""
    app = Connecty(stop_after="never")

    class W(main.WindscribeWorker):
        def __init__(self):
            pass

        log = app.log
        phase = app.phase
        ensure_disconnected = app.ensure_disconnected
        run_cli = app.run_cli
        now = app.now
        wait_for_connection = app.wait_for_connection
        settle_and_ping = app.settle_and_ping

        @property
        def running(self):
            return True

        @running.setter
        def running(self, _v):
            pass

    w = W()
    w.app = type("A", (), {"post": lambda _s, fn, *a, **k: app.app_post(fn, *a, **k),
                            "manual_connect_finished": None})()
    w.stop_event = type("S", (), {"is_set": lambda _s: True})()

    monkeypatch.setattr(main, "cli_server_name", lambda *a: "x")
    monkeypatch.setattr(main, "connect_target", lambda l: "x")

    main.WindscribeWorker._connect_one(w, {"city": "A", "node": "a", "country": "X",
                                          "proto": "tcp", "port": 443}, 5)

    messages = [m for m, _t in app.logs]
    assert any("Stopped while connecting; this test was not recorded." in m for m in messages), messages
    assert not any("Could not connect" in m for m in messages), "Stop is not a failed connection"
    fn, args, kwargs = app.finished
    assert kwargs["attempted"] is False, "the app must not record a row for this"
    assert kwargs["status_str"] != "FAILURE" or kwargs["attempted"] is False


# ---------------------------------------------------------------------------
# the Connected pill has to stay honest
# ---------------------------------------------------------------------------

class Pilly:
    CONNECTION_CHECK_SECONDS = 15
    def __init__(self, connected="Berlin", running=False):
        self.connected_to = connected
        self.worker = type("W", (), {"running": running,
                                    "run_cli": staticmethod(lambda a, **k: (0, "Connection:  Disconnected"))})()
        self.cleared = 0

    def set_connected(self, text):
        if text is None:
            self.cleared += 1
        self.connected_to = text

    def log_message(self, *a, **k):
        pass

    def post(self, fn, *a, **k):
        fn(*a, **k)          # run it inline; the queue itself is tested elsewhere

    worker_running = main.App.worker_running
    _maybe_verify_connection = main.App._maybe_verify_connection
    _connection_check_done = main.App._connection_check_done


def test_a_dropped_tunnel_clears_the_connected_pill():
    app = Pilly()
    app._conn_check_at = 0
    app._maybe_verify_connection()          # probes on a thread, then posts the result
    import time
    for _ in range(50):
        if app.cleared:
            break
        time.sleep(0.02)
    assert app.cleared == 1, "the pill stayed up after the client said Disconnected"
    assert app.connected_to is None


def test_the_tick_actually_calls_the_probe():
    """The method working is not the same as it being wired up - a dead call site proves nothing."""
    import inspect
    assert "_maybe_verify_connection()" in inspect.getsource(main.App._tick), \
        "the probe exists but nothing runs it"


def test_the_probe_is_skipped_while_a_run_is_in_progress():
    app = Pilly(running=True)
    app._conn_check_at = 0
    app._maybe_verify_connection()
    assert app.cleared == 0, "a status call during a run fights the worker for the client"


def test_the_probe_is_skipped_when_nothing_claims_to_be_connected():
    app = Pilly(connected=None)
    app._conn_check_at = 0
    app._maybe_verify_connection()
    assert app.cleared == 0 and not app.__dict__.get("_conn_check_busy")


def test_an_unanswered_probe_is_not_evidence_of_a_drop():
    app = Pilly()
    app._connection_check_done("")     # timeout: the CLI said nothing
    assert app.cleared == 0


# ---------------------------------------------------------------------------
# the theme module
# ---------------------------------------------------------------------------

def test_the_palette_stays_live_in_both_modules():
    """main.BG and theme.BG are read by different code; one drifting means a half-applied theme."""
    try:
        main.apply_theme(True)
        assert main.BG == theme.BG == "#000000"
        main.apply_theme(False)
        assert main.BG == theme.BG == "#0B0D10"
    finally:
        main.apply_theme(False)


def test_main_still_exposes_what_it_always_did():
    for name in ("apply_theme", "_DARK_THEME", "_HIGH_CONTRAST_THEME", "BG", "TEXT", "SCOPE_BOX"):
        assert hasattr(main, name), name
    assert main.apply_theme is theme.apply_theme

# ---------------------------------------------------------------------------
# runtime fixes found by reading the code, not by running it
# ---------------------------------------------------------------------------

def test_a_toast_with_ms_zero_stays_up(monkeypatch):
    """ms=0 means "until replaced or clicked". after(0, close) undrew it in the same frame."""
    scheduled = []

    class Toast:
        def pack(self, **_k):
            pass

        def place(self, **_k):
            pass

        def lift(self):
            pass

        def bind(self, *_a, **_k):
            pass

        def destroy(self):
            pass

    class Host:
        _toast = None
        toast = main.App.toast

        def after(self, ms, fn=None):
            scheduled.append(ms)

    monkeypatch.setattr(main.ctk, "CTkFrame", lambda *a, **k: Toast())
    monkeypatch.setattr(main, "label", lambda *a, **k: Toast())
    monkeypatch.setattr(main, "start", lambda: "left")
    monkeypatch.setattr(main, "pads", lambda *a: (0, 0))

    Host().toast("persistent", ms=0)
    assert scheduled == [], f"ms=0 must not schedule a close, got {scheduled}"

    Host().toast("transient", ms=4000)
    assert scheduled == [4000]


def test_the_version_label_is_where_the_next_step_is_advertised():
    """A toast is transient; a download that finishes later would be invisible."""
    app = Updatey()
    app.toast = lambda *a, **k: None          # the toast itself is covered above
    painted = {}
    app.lbl_version = type("L", (), {"configure": lambda _s, **k: painted.update(k)})()
    app._version_text = "TunnelScout v1.5.0"
    app._set_version_indicator = main.App._set_version_indicator.__get__(app)

    app._update_checked({"tag_name": "v1.6.0"}, "newer", manual=False, retry_after_connect=True)
    assert "v1.6.0" in painted["text"]
    assert painted["text_color"] == main.ACCENT


def test_a_manual_click_does_the_next_useful_thing():
    """Check, download, restart - the button must never re-check what it already knows."""
    calls = []
    app = Updatey()
    app.restart_to_update = lambda: calls.append("restart")
    app.download_update = lambda: calls.append("download")
    app._check_updates = lambda **k: calls.append("check")
    app.check_updates_manual = main.App.check_updates_manual.__get__(app)

    app.check_updates_manual()
    assert calls == ["check"], "nothing known yet"

    app._pending_release = {"tag_name": "v1.6.0"}
    app.check_updates_manual()
    assert calls[-1] == "download", "a known release needs downloading, not re-checking"

    app._staged_update = "/tmp/TunnelScout.exe.new"
    app.check_updates_manual()
    assert calls[-1] == "restart", "a staged build only needs the restart"


def test_the_swap_script_retries_and_quotes_its_paths(tmp_path):
    """--onefile leaves the exe briefly locked; and an unquoted path with spaces breaks set."""
    staged = tmp_path / "TunnelScout.exe.new"
    staged.write_bytes(b"new")
    app_dir = tmp_path / "app"
    app_dir.mkdir()

    script = updater.stage_windows_swap(str(staged), app_dir=str(app_dir), pid=99)
    body = open(script, encoding="utf-8").read()

    assert 'set "TARGET=' in body, "set with a quoted value survives a path with spaces"
    assert 'set "STAGED=' in body and 'set "PID=' in body
    assert "chcp 65001" in body, "a non-ASCII install path needs UTF-8"
    assert ":swaploop" in body and "goto swaploop" in body, "the move has to be retried"
    assert "15" in body, "after a bounded number of tries, not for ever"


def test_launching_the_swap_resets_the_one_file_environment(monkeypatch, tmp_path):
    """A child that inherits _MEIPASS2 looks for Tcl/Tk in a folder that no longer exists."""
    script = tmp_path / "swap.cmd"
    script.write_text("@echo off", encoding="utf-8")
    seen = {}

    def fake_popen(args, **kwargs):
        seen.update(kwargs)
        return object()

    monkeypatch.setattr(updater.subprocess, "Popen", fake_popen)
    monkeypatch.setenv("_MEIPASS2", "/tmp/_MEI123")
    monkeypatch.setenv("TCL_LIBRARY", "/tmp/_MEI123/tcl")
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", "/tmp/_MEI123")

    assert updater.launch_swap(str(script)) is True
    env = seen["env"]
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    for var in ("_MEIPASS2", "TCL_LIBRARY", "_PYI_APPLICATION_HOME_DIR"):
        assert var not in env, f"{var} would point the new build at a deleted folder"


def test_the_status_probe_leaves_the_worker_untouched(monkeypatch):
    """run_cli shares the output file and the hang counter; a poll must not touch either."""
    w = main.WindscribeWorker(app_instance=None)
    w.consecutive_timeouts = 7
    w._cli_out_path = "C:/tmp/keep.log"

    class Result:
        stdout = "Connection:  Disconnected"

    monkeypatch.setattr(main.subprocess, "run", lambda *a, **k: Result())
    out = w.probe_status(timeout=3)

    assert out == "Connection:  Disconnected"
    assert w.consecutive_timeouts == 7, "a background poll must not move the hang counter"
    assert w._cli_out_path == "C:/tmp/keep.log", "and must not reuse the run's output file"


def test_the_status_probe_never_raises(monkeypatch):
    w = main.WindscribeWorker(app_instance=None)

    def boom(*a, **k):
        raise OSError("windscribe-cli is gone")

    monkeypatch.setattr(main.subprocess, "run", boom)
    assert w.probe_status(timeout=1) == ""


def test_a_late_probe_answer_is_ignored_once_a_run_started():
    """It describes the world before the run, so acting on it would be wrong."""
    app = Pilly(running=True)
    app.connected_to = "Berlin"
    app._conn_check_busy = True
    app._connection_check_done("Connection:  Disconnected")
    assert app.cleared == 0, "a run owns the client and the pill now"
    assert app._conn_check_busy is False, "the flag still has to be released"