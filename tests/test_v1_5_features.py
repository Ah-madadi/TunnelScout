"""v1.5.0: the updater, and the three bugs it shipped with.

The updater is the first thing in this app that downloads and then *replaces* an executable, so its
tests are deliberately paranoid: a corrupt archive, an archive that tries to escape the extraction
directory, an update staged while a run is in progress. None of them execute the swap script - they
check what it would do.
"""
import json
import os
import subprocess
import sys
import zipfile

import pytest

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


def test_a_source_run_never_offers_to_replace_itself(monkeypatch, tmp_path):
    """python main.py has no binary to swap; frozen builds self-update on Windows and writable POSIX."""
    monkeypatch.setattr(updater.sys, "frozen", False, raising=False)
    assert updater.can_self_update("Windows") is False
    assert updater.can_self_update("Linux", app_dir=str(tmp_path)) is False
    monkeypatch.setattr(updater.sys, "frozen", True, raising=False)
    assert updater.can_self_update("Windows") is True
    assert updater.can_self_update("Linux", app_dir=str(tmp_path)) is True
    assert updater.can_self_update("Darwin", app_dir=str(tmp_path)) is True


# ---------------------------------------------------------------------------
# the UI half: quiet vs manual, and the busy guard
# ---------------------------------------------------------------------------

class Updatey:
    def __init__(self, running=False):
        self.toasts = []
        self.worker = type("W", (), {"running": running})()
        self.posts = []
        self.checks = []
        self.pill = None
        self.downloads = []

    toast = main.App.toast
    _update_checked = main.App._update_checked
    on_tunnel_connected = main.App.on_tunnel_connected
    restart_to_update = main.App.restart_to_update
    worker_running = main.App.worker_running
    _set_version_indicator = main.App._set_version_indicator
    on_update_pill = main.App.on_update_pill
    _update_staged = main.App._update_staged

    def _check_updates(self, **k):
        self.checks.append(k)
    def show_update_pill(self, text, state="ready"):
        # Mirrors the real one, including the attribute on_update_pill reads.
        self._update_pill_state = state
        self.pill = (text, state)

    def hide_update_pill(self):
        self.pill = None

    def download_update(self, quiet=False):
        self.downloads.append(quiet)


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


def test_a_new_release_starts_staging_itself_and_shows_the_pill(monkeypatch):
    """The download is not the decision point - the restart is, so it should not need a click.

    A toast here would interrupt a test run to announce a byte count, which is why the pill exists.
    """
    app = Updatey()
    seen = {}
    monkeypatch.setattr(app, "toast", lambda m, k="info", **kw: seen.update(msg=m, kw=kw))
    monkeypatch.setattr(updater, "can_self_update", lambda *a, **k: True)

    _checked(app, {"tag_name": "v1.5.0"}, "newer", manual=False)

    assert app._pending_release["tag_name"] == "v1.5.0"
    assert app.downloads == [True], f"it must stage quietly, by itself, got {app.downloads}"
    assert app.pill is not None and "v1.5.0" in app.pill[0], app.pill
    assert not seen, "no toast: the pill is the notice"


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

# ---------------------------------------------------------------------------
# v1.5.1: streaming, stale-file cleanup, and the moved UI chrome
# ---------------------------------------------------------------------------

class _Resp:
    """A urlopen() stand-in that hands back its body in chunks."""
    def __init__(self, chunks):
        self.chunks, self.i = list(chunks), 0

    def read(self, _n):
        if self.i >= len(self.chunks):
            return b""
        c = self.chunks[self.i]
        self.i += 1
        return c

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def test_the_download_streams_instead_of_buffering(monkeypatch, tmp_path):
    """14 MB in RAM on a machine already running a VPN client is the thing being avoided."""

    def fake(req, timeout=None):
        return _Resp([b"a" * 100, b"b" * 100, b"c" * 50])

    monkeypatch.setattr(updater.urllib.request, "urlopen", fake)
    target = tmp_path / "out.zip"
    assert updater.download_asset("https://example.com/x.zip", str(target)) is True
    assert target.stat().st_size == 250
    assert not (tmp_path / "out.zip.part").exists()


def test_an_oversized_download_stops_before_it_finishes(monkeypatch, tmp_path):
    """The guard has to fire mid-stream: a body read in one go has already paid for the whole
    download by the time the size is known. Measured by how many chunks were pulled.
    """
    reads = []

    class Counting(_Resp):
        def read(self, n):
            reads.append(n)
            return _Resp.read(self, n)

    monkeypatch.setattr(updater.urllib.request, "urlopen",
                        lambda req, timeout=None: Counting([b"a" * 100] * 5))
    target = tmp_path / "big.zip"
    assert updater.download_asset("https://example.com/x.zip", str(target), limit=200) is False
    assert not target.exists()
    assert not (tmp_path / "big.zip.part").exists(), "a refused download must leave nothing"

    # five 100-byte chunks against a 200-byte limit: it must give up on the third, not the fifth
    assert len(reads) == 3, f"read {len(reads)} chunks of a body it had already refused"


def test_a_stream_that_dies_midway_leaves_no_partial_file(monkeypatch, tmp_path):
    class Boom:
        def __init__(self):
            self.n = 0

        def read(self, _n):
            self.n += 1
            if self.n > 1:
                raise OSError("connection reset")
            return b"x" * 10

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    monkeypatch.setattr(updater.urllib.request, "urlopen", lambda req, timeout=None: Boom())
    target = tmp_path / "dead.zip"
    assert updater.download_asset("https://example.com/x.zip", str(target)) is False
    assert not target.exists() and not (tmp_path / "dead.zip.part").exists()


def test_stale_update_files_are_cleared_and_user_data_is_not(tmp_path):
    """Only what an interrupted update wrote. config/db/log/locations are the user's."""
    for name in ("config.json", "windscribe_results.db", "tunnelscout.log", "locations.json"):
        (tmp_path / name).write_text("user", encoding="utf-8")
    # The staged name follows the platform: TunnelScout.exe on Windows, TunnelScout elsewhere.
    # Hardcoding the exe name made this test pass here and fail on the Linux CI runners.
    staged = updater.binary_name() + ".new"
    (tmp_path / staged).write_text("staged", encoding="utf-8")
    (tmp_path / "tunnelscout_update_12345.cmd").write_text("script", encoding="utf-8")
    mine = "tunnelscout_update_{}.cmd".format(os.getpid())
    (tmp_path / mine).write_text("in use", encoding="utf-8")

    removed = updater.cleanup_stale_files(app_dir=str(tmp_path), temp_dir=str(tmp_path))

    names = [os.path.basename(p) for p in removed]
    assert staged in names, names
    assert "tunnelscout_update_12345.cmd" in names, names
    for name in ("config.json", "windscribe_results.db", "tunnelscout.log", "locations.json"):
        assert (tmp_path / name).exists(), f"cleanup removed the user's {name}"
    assert (tmp_path / mine).exists(), "a script this process may still be using"


def test_cleanup_never_raises_on_a_hopeless_directory():
    assert updater.cleanup_stale_files(app_dir="/nope/never", temp_dir="/nope/never") == []


def test_the_ui_chrome_is_reachable_on_main():
    """Every test that builds a widget patches these on main; they have to be there."""
    moved = ("frame", "card", "label", "caps", "divider", "chip", "entry", "make_dot",
             "ghost_button", "icon_button", "primary_button", "bind_click", "ask_yes_no",
             "place_dialog", "tree_heading", "measure", "display_text", "start", "end",
             "a_start", "a_end", "pads", "gcol", "justify")
    for name in moved:
        assert hasattr(main._widgets, name), f"{name} is not actually in widgets.py"
        assert hasattr(main, name), f"{name} is not re-exported on main"

    # The font helpers stay in main: they own SANS/MONO, and test_fonts.py writes main.SANS and
    # asserts on it, so main has to be the module that holds the resolved name.
    for name in ("sans", "mono", "icon", "icon_font", "init_fonts", "SANS", "MONO"):
        assert hasattr(main, name), name


def test_the_label_default_colour_follows_the_palette():
    """`color=TEXT` in a def bound once at import, so high contrast could never reach it."""
    import inspect
    for fn in (main.label, main.caps):
        assert "color is None" in inspect.getsource(fn), f"{fn.__name__} still captures its colour"


def test_the_palette_reaches_the_widgets_module():
    try:
        main.apply_theme(True)
        assert main._widgets.host.BG == main.BG == "#000000"
        main.apply_theme(False)
        assert main._widgets.host.BG == main.BG == "#0B0D10"
    finally:
        main.apply_theme(False)

def test_measurements_follow_the_scale_the_window_actually_has():
    """App.__init__ writes main.SCALE; widgets.measure read its own 1.0 and ignored DPI entirely."""
    made = []

    class FakeFont:
        def __init__(self, family=None, size=None, weight=None):
            made.append(size)

        def measure(self, _text):
            return 10

    real = main._widgets.host.tkfont
    saved_scale = main.SCALE
    saved_cache = dict(main._widgets._FONT_CACHE)
    try:
        main._widgets.host.tkfont = type("T", (), {"Font": FakeFont})
        main.SCALE = 1.0
        main._widgets._FONT_CACHE.clear()
        main.measure(("Segoe UI", 12), "hello")
        assert made == [-12], f"unscaled: expected -12, got {made}"

        main.SCALE = 1.5
        made.clear()
        main.measure(("Segoe UI", 12), "hello")
        assert made == [-18], f"at 1.5 the font must be 18 px, got {made}"

        # the cache key includes the scale: asking again at 1.5 must be a cache HIT of the 1.5
        # font, not the 1.0 one it would otherwise still be holding
        made.clear()
        main.measure(("Segoe UI", 12), "hello")
        assert made == [], "same scale, same font: this must be cached"

        main.SCALE = 2.0
        made.clear()
        main.measure(("Segoe UI", 12), "hello")
        assert made == [-24], f"a new scale is a new Font, got {made}"
    finally:
        main._widgets.host.tkfont = real
        main.SCALE = saved_scale
        main._widgets._FONT_CACHE.clear()
        main._widgets._FONT_CACHE.update(saved_cache)


def test_wrapped_text_uses_the_scale_too():
    """display_text multiplies wraplength by the scale; that multiplication was using 1.0."""
    seen = []
    saved = main.SCALE
    saved_rtl = main.i18n.RTL
    try:
        main.i18n.RTL = True      # display_text is a mirroring no-op in Latin layouts
        main.SCALE = 2.0
        monkey = main._widgets.host.i18n.wrap
        main._widgets.host.i18n.wrap = lambda text, w, width: seen.append(width) or text
        try:
            main.display_text("x" * 40, wraplength=100)
        finally:
            main._widgets.host.i18n.wrap = monkey
        assert seen == [200.0], f"100 px at scale 2 is 200, got {seen}"
    finally:
        main.SCALE = saved
        main.i18n.RTL = saved_rtl

# ---------------------------------------------------------------------------
# v1.5.2: the pill is the notice
# ---------------------------------------------------------------------------

def test_a_staged_update_turns_the_pill_into_a_restart(monkeypatch):
    calls = []
    app = Updatey()
    app.restart_to_update = lambda: calls.append(1)
    app._set_version_indicator = lambda *a, **k: None
    app.toast = lambda *a, **k: None          # the persistent toast is covered elsewhere
    monkeypatch.setattr(updater, "can_self_update", lambda *a, **k: True)

    app._update_staged(True, {"tag_name": "v1.6.0"}, quiet=True)

    assert app.pill is not None and app.pill[1] == "ready"
    assert "Restart" in app.pill[0], app.pill

    app.on_update_pill()
    assert calls == [1], "the pill must be wired to the restart"


def test_a_failed_quiet_download_becomes_a_silent_retry(monkeypatch):
    """Automatic staging that fails says nothing - the pill changes into the retry instead."""
    app = Updatey()
    monkeypatch.setattr(app, "toast", lambda *a, **k: app.toasts.append(a))

    app._update_staged(False, {"tag_name": "v1.6.0"}, quiet=True)

    assert app.toasts == [], "an unsolicited error toast for a download nobody asked for"
    assert app.pill is not None and app.pill[1] == "retry", app.pill


def test_a_failed_manual_download_does_explain_itself(monkeypatch):
    app = Updatey()
    monkeypatch.setattr(app, "toast", lambda *a, **k: app.toasts.append(a))

    app._update_staged(False, {"tag_name": "v1.6.0"}, quiet=False)

    assert app.toasts, "the user clicked and deserves the reason"


def test_a_source_run_is_offered_the_page_not_a_binary(monkeypatch):
    app = Updatey()
    app.downloads = []
    monkeypatch.setattr(updater, "can_self_update", lambda *a, **k: False)
    monkeypatch.setattr(app, "toast", lambda *a, **k: app.toasts.append(a))

    app._update_checked({"tag_name": "v1.6.0"}, "newer", manual=False, retry_after_connect=True)

    assert app.downloads == [], "python main.py has no exe to swap, so do not download one"
    assert app.pill is not None and app.pill[1] == "release", app.pill


def test_nothing_to_offer_hides_the_pill(monkeypatch):
    """It is collapsed by default: reserving that row for nothing costs the table height."""
    app = Updatey()
    monkeypatch.setattr(app, "toast", lambda *a, **k: None)
    app.pill = ("something", "ready")

    app._update_checked(None, "same", manual=False, retry_after_connect=False)
    assert app.pill is None


def test_the_update_tokens_exist_in_both_palettes():
    for name in ("UPDATE_BG", "UPDATE_HOVER", "UPDATE_TEXT"):
        assert name in main._DARK_THEME, f"{name} missing from the dark palette"
        assert name in main._HIGH_CONTRAST_THEME, f"{name} missing from the high-contrast palette"


def test_the_pill_text_stays_readable_in_both_themes():
    """Text on the update pill must clear AA/AAA against the theme's accent background."""
    def luminance(hex_color):
        ch = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in ch]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    def ratio(a, b):
        la, lb = luminance(a), luminance(b)
        return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)

    try:
        for high_contrast, floor in ((False, 4.5), (True, 7.0)):
            main.apply_theme(high_contrast)
            got = ratio(main.UPDATE_TEXT, main.UPDATE_BG)
            assert got >= floor, f"{'high contrast' if high_contrast else 'dark'}: {got:.1f}:1"
    finally:
        main.apply_theme(False)

# ---------------------------------------------------------------------------
# the swap script, as Windows actually runs it
# ---------------------------------------------------------------------------

def test_the_swap_script_does_not_use_timeout_as_a_sleep(tmp_path):
    """Windows `timeout` refuses to run when stdin is redirected - and it always is here.

    The app launches the script with stdin=DEVNULL, so `timeout /t 1` exited in 40 ms with
    "Input redirection is not supported" and the wait loop span at full speed.
    """
    staged = tmp_path / "TunnelScout.exe.new"
    staged.write_bytes(b"new")
    script = updater.stage_windows_swap(str(staged), app_dir=str(tmp_path), pid=999999)
    body = open(script, encoding="utf-8").read()

    sleeps = [ln for ln in body.splitlines()
              if ln.strip().lower().startswith("timeout /t")]
    assert sleeps == [], f"the script sleeps with timeout, which cannot run here: {sleeps}"
    assert "PING.EXE -n 2 127.0.0.1" in body, "ping is the sleep that works under DEVNULL stdin"


def test_the_swap_script_asks_for_windows_tools_by_absolute_path(tmp_path):
    """Git for Windows puts an MSYS `find` on PATH; cmd needs its own."""
    staged = tmp_path / "TunnelScout.exe.new"
    staged.write_bytes(b"new")
    script = updater.stage_windows_swap(str(staged), app_dir=str(tmp_path), pid=999999)
    body = open(script, encoding="utf-8").read()

    assert "%SystemRoot%\\System32\\tasklist.exe" in body
    assert "%SystemRoot%\\System32\\find.exe" in body
    assert not any(ln.strip().startswith("tasklist ") for ln in body.splitlines()), \
        "a bare tasklist can resolve to another platform's binary"

    # A missing comma glues statements together, and the whole block silently becomes a comment:
    # `rem exit code 0 ...%SystemRoot%\System32\tasklist.exe ... >nul exit /b %errorlevel%`.
    # Nothing executes, and the script still *looks* fine when skimmed.
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped.lower().startswith("rem"):
            continue
        assert "%SystemRoot%" not in stripped and "tasklist" not in stripped, \
            f"a rem line swallowed real code: {stripped[:100]}"
        assert "exit /b" not in stripped, f"a rem line swallowed a return: {stripped[:100]}"


def test_launching_the_swap_does_not_detach_the_console(monkeypatch, tmp_path):
    """DETACHED_PROCESS left cmd.exe with no console: a window appeared and find hung in it."""
    script = tmp_path / "swap.cmd"
    script.write_text("@echo off", encoding="utf-8")
    seen = {}

    def fake_popen(args, **kw):
        seen.update(kw)
        return object()

    monkeypatch.setattr(updater.subprocess, "Popen", fake_popen)
    assert updater.launch_swap(str(script)) is True

    flags = seen["creationflags"]
    if sys.platform != "win32":
        # Both constants are 0 on anything else, and `0 & 0` fails an assert that is really
        # asserting a Windows behaviour. The Linux CI runner caught exactly that.
        assert flags == 0
        return

    assert flags & subprocess.CREATE_NO_WINDOW, \
        "the child needs a console, just an invisible one"
    assert not (flags & getattr(subprocess, "DETACHED_PROCESS", 0)), \
        "detached removes the console entirely, and then every console tool misbehaves"


def _wait_until(predicate, seconds=12.0):
    import time
    end = time.time() + seconds
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.1)
    return False


@pytest.mark.skipif(sys.platform != "win32", reason="the swap script is Windows-only")
def test_the_swap_waits_for_a_live_pid_and_then_replaces_it(tmp_path):
    """The reported bug, end to end: it must NOT swap while the app is still running.

    `call :is_running ||` had the sense of the exit code backwards, so a live PID fell straight
    through to the swap and a dead one looped for ever. This watches both halves.
    """
    target = tmp_path / "TunnelScout.exe"
    target.write_bytes(b"OLD BUILD")
    staged = tmp_path / "TunnelScout.exe.new"
    staged.write_bytes(b"NEW BUILD")

    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.2)"],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        script = updater.stage_windows_swap(str(staged), app_dir=str(tmp_path),
                                            pid=child.pid, relaunch=False)
        assert script and os.path.exists(script)
        assert updater.launch_swap(script) is True

        # while it lives, the script must be waiting - the exe is still the old one
        import time
        time.sleep(0.6)
        assert child.poll() is None, "the child exited too early for this test to mean anything"
        assert target.read_bytes() == b"OLD BUILD", \
            "it swapped while the app was still running"

        # and once it is gone, the swap happens
        child.wait(timeout=10)
        assert _wait_until(lambda: target.read_bytes() == b"NEW BUILD"), \
            "the exe was never replaced after the app exited"
        assert not staged.exists(), "the staged file should have been moved"
        assert _wait_until(lambda: not os.path.exists(script)), \
            "the helper script left itself behind"
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


@pytest.mark.skipif(sys.platform != "win32", reason="the swap script is Windows-only")
def test_the_swap_does_not_wait_for_a_pid_that_is_already_gone(tmp_path):
    """The other half: `||` made a dead PID loop for ever instead of swapping at once."""
    target = tmp_path / "TunnelScout.exe"
    target.write_bytes(b"OLD BUILD")
    staged = tmp_path / "TunnelScout.exe.new"
    staged.write_bytes(b"NEW BUILD")

    script = updater.stage_windows_swap(str(staged), app_dir=str(tmp_path),
                                        pid=999999, relaunch=False)
    assert script and os.path.exists(script)
    assert updater.launch_swap(script) is True

    import time
    t0 = time.time()
    assert _wait_until(lambda: target.read_bytes() == b"NEW BUILD", seconds=8), \
        "a PID that does not exist should be swapped immediately, not waited on"
    assert time.time() - t0 < 6, "it waited far longer than one sleep tick"
    assert _wait_until(lambda: not os.path.exists(script)), \
        "the helper script left itself behind"

@pytest.mark.skipif(sys.platform != "win32", reason="the swap script is Windows-only")
def test_the_cleanup_can_name_the_script_that_is_still_looping(tmp_path):
    """The reported window that kept coming back: a script looping on a PID that is long gone.

    Deleting the .cmd does stop cmd on its own - it re-reads its script from disk each line - so a
    test that only watches the process die would pass with the kill removed. What is asserted
    here is the part a delete cannot do: recognising *which* shell is running that script, and
    killing it through `kill_script_for` without needing the file. That is what a script which
    is not currently in its read window, or is blocked inside a child, actually needs.
    """
    script = tmp_path / "tunnelscout_update_777777.cmd"
    script.write_text("@echo off\r\n:wait\r\nping -n 2 127.0.0.1 >nul\r\ngoto wait\r\n",
                      encoding="utf-8", newline="")

    child = subprocess.Popen(["cmd", "/c", str(script)],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    try:
        import time
        time.sleep(1.2)
        assert child.poll() is None, "the fixture did not start looping"

        # it can name it, which is what lets the cleanup act on a script whose file is gone
        found = updater._script_pids(777777)
        assert found, "a looping swap script was not found, so it can never be stopped"
        assert child.pid in found, f"found {found}, expected the fixture's {child.pid}"

        # and it can kill it directly, with no help from the file
        assert updater.kill_script_for(777777) >= 1
        assert _wait_until(lambda: child.poll() is not None, seconds=10), \
            "kill_script_for did not stop it"
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


@pytest.mark.skipif(sys.platform != "win32", reason="the swap script is Windows-only")
def test_the_cleanup_still_removes_the_file(tmp_path):
    "Both halves: the shell is stopped and the leftover is gone."
    script = tmp_path / "tunnelscout_update_888888.cmd"
    script.write_text("@echo off\r\n:wait\r\nping -n 2 127.0.0.1 >nul\r\ngoto wait\r\n",
                      encoding="utf-8", newline="")

    child = subprocess.Popen(["cmd", "/c", str(script)],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    try:
        import time
        time.sleep(1.2)
        removed = updater.cleanup_stale_files(app_dir=str(tmp_path), temp_dir=str(tmp_path))
        assert any("888888" in os.path.basename(x) for x in removed), removed
        assert not script.exists()
        assert _wait_until(lambda: child.poll() is not None, seconds=10)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


def test_the_cleanup_never_raises_on_a_hopeless_directory():
    assert updater.cleanup_stale_files(app_dir="/nope/never", temp_dir="/nope/never") == []

def test_clicking_the_pill_while_downloading_does_nothing():
    """A download is already in flight; a second one would be ignored or duplicate 14 MB."""
    calls = []
    app = Updatey()
    app.restart_to_update = lambda: calls.append("restart")
    app.download_update = lambda quiet=False: calls.append("download")
    app.on_update_pill = main.App.on_update_pill.__get__(app)

    app._update_pill_state = "downloading"
    app.on_update_pill()
    assert calls == [], f"a click during a download should be inert, got {calls}"

    # and the states around it still work
    app._update_pill_state = "ready"
    app.on_update_pill()
    assert calls == ["restart"]
    app._update_pill_state = "retry"
    app.on_update_pill()
    assert calls == ["restart", "download"]


def test_a_new_download_is_advertised_as_downloading():
    """`retry` while downloading made the pill claim the download had already failed."""
    app = Updatey()
    app.toasts = []
    app.toast = lambda *a, **k: None
    app.download_update = lambda quiet=False: None
    import unittest.mock as _m
    with _m.patch.object(updater, "can_self_update", lambda *a, **k: True):
        app._update_checked({"tag_name": "v9.9.9"}, "newer", manual=False, retry_after_connect=True)

    assert app.pill is not None and app.pill[1] == "downloading", app.pill


def test_the_pill_arrows_point_the_right_way_in_both_languages():
    """The Farsi label led with a stray RLM and a trailing arrow; its sibling leads instead."""
    import i18n
    for key in ("restart_to_update_pill", "update_pill_version"):
        fa = i18n.STRINGS[key]["fa"]
        assert "\u200f" not in fa, f"{key} carries a stray right-to-left mark"
        assert fa.count("→") == 0, f"{key} keeps a trailing arrow in Farsi: {fa!r}"
        assert fa.startswith("←"), f"{key} should lead with the arrow in Farsi: {fa!r}"

# ---------------------------------------------------------------------------
# v1.5.4: the entrypoint namespace
# ---------------------------------------------------------------------------

_HOST_STACK = []


def _remember_hosts():
    """Record where each host pointer should point, so a test can put it back.

    Executing the module body as __main__ re-points theme/worker/widgets/views at a throwaway
    namespace. Left that way, every later test patches `main` while these modules read the dead
    entry module - which shows up as an unrelated failure a file later.
    """
    module = sys.modules.get("main")
    if module is None:
        return
    snap = {(n, "host"): getattr(getattr(module, n), "host", None)
            for n in ("_theme", "_worker", "_widgets", "_views",
                      "_dialogs", "_probe") if hasattr(module, n)}
    if hasattr(module, "_net"):
        snap[("_net", "paths")] = getattr(module._net, "paths", None)
    _HOST_STACK.append(snap)


@pytest.fixture(autouse=True)
def _restore_hosts_after_each_test():
    yield
    if not _HOST_STACK:
        return
    module = sys.modules.get("main")
    if module is not None:
        for (name, attr), host in _HOST_STACK.pop().items():
            if host is not None:
                setattr(getattr(module, name), attr, host)

def _run_as_main(tmp_path):
    """Executes main.py in a namespace named __main__, without opening a window.

    Not runpy.run_path: that re-executes the file and then calls main(), which builds a real Tk
    window. The point here is the module body - what the entrypoint namespace ends up holding -
    so main() is stubbed at the source level and the body is executed directly.
    """
    import types
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "main.py"), encoding="utf-8", newline="").read()
    marker = 'if __name__ == "__main__":'
    patched = src[:src.rindex(marker)] + marker + '\n    pass  # stub for this test\n'
    probe = tmp_path / "main_as_entry.py"
    # open() rather than Path.write_text(newline=...): that keyword is 3.10+ and CI still runs
    # 3.9, where it is a TypeError rather than a version check.
    with open(probe, "w", encoding="utf-8", newline="") as handle:
        handle.write(patched)

    entry = types.ModuleType("__main__")
    entry.__file__ = str(probe)
    _remember_hosts()
    sys.modules["__main__"] = entry
    exec(compile(probe.read_text(encoding="utf-8"), str(probe), "exec"), entry.__dict__)
    return entry


def test_the_entrypoint_namespace_can_see_the_whole_palette(tmp_path, monkeypatch):
    """`python main.py` and the frozen exe import the file as __main__, not as `main`.

    theme.apply_theme only synced the module called `main`, so under the exe the swap went to a
    namespace nothing reads - high contrast did nothing in a build - and widgets.chip() raised
    AttributeError: module 'main' has no attribute 'CHIP' on startup.
    """
    if sys.modules.get("customtkinter") is None or not hasattr(sys.modules.get("customtkinter"), "CTk"):
        pytest.skip("this test imports the module body, which needs the customtkinter stub")

    entry = _run_as_main(tmp_path)
    theme_module = entry._theme

    assert theme_module.host is entry, "theme.host points at the wrong namespace"

    missing = [k for k in theme_module._DARK_THEME if not hasattr(entry, k)]
    assert missing == [], f"the palette is not visible from the entrypoint: {missing}"

    # the two that were actually missing, named so the failure is readable
    for key in ("CHIP", "CHIP_TEXT", "UPDATE_BG"):
        assert hasattr(entry, key), key


def test_high_contrast_reaches_the_entrypoint_namespace(tmp_path):
    if sys.modules.get("customtkinter") is None or not hasattr(sys.modules.get("customtkinter"), "CTk"):
        pytest.skip("this test imports the module body, which needs the customtkinter stub")
    entry = _run_as_main(tmp_path)
    theme_module = entry._theme
    try:
        theme_module.apply_theme(True)
        assert entry.BG == "#000000", f"high contrast did not reach __main__: {entry.BG}"
        assert entry.UPDATE_BG == "#58C4FF"
        theme_module.apply_theme(False)
        assert entry.BG == "#0B0D10"
    finally:
        theme_module.apply_theme(False)


def test_the_widgets_can_see_the_palette_through_their_host(tmp_path):
    """widgets.chip() reads host.CHIP; before the fix that host had no CHIP at all."""
    if sys.modules.get("customtkinter") is None or not hasattr(sys.modules.get("customtkinter"), "CTk"):
        pytest.skip("this test imports the module body, which needs the customtkinter stub")
    entry = _run_as_main(tmp_path)
    assert hasattr(entry._widgets.host, "CHIP")
    assert hasattr(entry._widgets.host, "CHIP_TEXT")


def test_the_update_pill_lives_under_the_sidebar_logo_with_theme_accent(real_app):
    """The pill belongs under the logo/version in the sidebar, using the app's accent palette."""
    import inspect
    assert "self.build_update_bar(head)" in inspect.getsource(main.App.build_sidebar)
    assert "build_update_bar" not in inspect.getsource(main.App.build_main)
    assert main._DARK_THEME["UPDATE_BG"] == main._DARK_THEME["ACCENT"]
    assert main._DARK_THEME["UPDATE_TEXT"] == main._DARK_THEME["ON_ACCENT"]
    # The shared window, not a second App(): Tk cannot survive its root being rebuilt in one
    # process, and a fresh App() here failed roughly one run in five with
    # "Can't find a usable tk.tcl" depending on what the earlier tests had left behind.
    app = real_app
    app.update_idletasks()
    # btn_update -> update_bar -> head -> sidebar
    assert app.update_bar.master.master is app.sidebar
    app.show_update_pill("Restart to Update →", "ready")
    app.update_idletasks()
    assert app.btn_update.cget("fg_color") == main.UPDATE_BG == main.ACCENT