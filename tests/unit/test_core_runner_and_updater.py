"""Unit tests for WindscribeCliBackend, TestRunner, and cross-platform SHA256 UpdateManager."""

from __future__ import annotations

import hashlib
import io
import zipfile

from tunnelscout.backends.base import BackendCapabilities, BackendStatus, ConnectResult, VpnBackend
from tunnelscout.backends.windscribe_cli import cli_server_name, connect_target_for, parse_favourites
from tunnelscout.constants import resolve_app_paths
from tunnelscout.core import diagnostics as diag
from tunnelscout.core.database import DatabaseManager
from tunnelscout.core.locations import LocationManager
from tunnelscout.core.runner import RunnerEvents, TestRunner
from tunnelscout.core.updater import (
    InstallKind,
    detect_install_kind,
    parse_sha256sums,
    safe_extract_zip,
    select_release_asset,
    verify_sha256,
)


class _StubBackend(VpnBackend):
    name = "stub"
    capabilities = BackendCapabilities()

    def __init__(self) -> None:
        self.connected = False
        self.disconnected_calls = 0

    def is_available(self):
        return True, "stub"

    def discover_combos(self, default_protocols):
        return [("stealth", 443)]

    def probe_status_raw(self, timeout=6.0):
        return "Connection: Connected to Frankfurt - Castle" if self.connected else "Connection: Disconnected"

    def read_status(self, retries=1):
        return BackendStatus(connected=self.connected, server="Frankfurt - Castle" if self.connected else "")

    def ensure_disconnected(self, stop_check):
        self.connected = False
        self.disconnected_calls += 1
        return True

    def connect_and_wait(self, target, proto, port, timeout, stop_check):
        self.connected = True
        return ConnectResult(connected=True, duration=3.2)

    def disconnect_now(self):
        self.connected = False
        return 0, "Disconnected"

    def detect_free_account(self):
        return False

    def read_favourites(self):
        return [], None

    def set_firewall(self, on):
        return True, ""

    def rotate_ip(self):
        return True, ""

    def read_amneziawg_presets(self):
        return []

    def read_client_log_offset(self):
        return (0, 0)

    def read_client_log_since(self, offset):
        return ""

    def saw_manual_disconnect(self, log_text):
        return False

    def engine_is_hung(self):
        return False

    def recover_engine(self, stop_check, wait_seconds=60):
        return False

    def wait_until_accepts_connect(self, target, proto, port, stop_check):
        return True


class _CaptureEvents(RunnerEvents):
    def __init__(self) -> None:
        self.results = []
        self.logs = []
        self.finished = None

    def on_log(self, msg, tag="INFO"): self.logs.append((msg, tag))
    def on_phase(self, idx, state, secs=None, label=None): pass
    def on_begin_test(self, idx, total, executed, city, node, country, route): pass
    def on_ping(self, result): pass
    def on_result(self, row): self.results.append(row)
    def on_toast(self, msg, kind="info", ms=4000): pass
    def on_job_finished(self, kept_connection, kept_route, ok, fail):
        self.finished = (kept_connection, kept_route, ok, fail)
    def on_connect_finished(self, route, connected, **kw): pass
    def on_disconnect_finished(self, ok): pass


class _StubPinger:
    def run(self, host, count=5, reply_timeout_ms=2000):
        return {"avg": 110.0, "min": 100.0, "max": 120.0, "loss": 0.0}, None


def test_runner_stop_on_success_keeps_fast_healthy_tunnel(tmp_path):
    db = DatabaseManager(tmp_path / "r.db", tmp_path / "rep")
    loc_mgr = LocationManager(tmp_path / "loc.json")
    events = _CaptureEvents()
    backend = _StubBackend()
    runner = TestRunner(
        backend,
        db,
        loc_mgr,
        events,
        pinger=_StubPinger(),
        quality_fn=lambda: {"ok": True, "mbps": 4.2, "ttfb_ms": 220.0, "error": ""},
    )
    opts = {
        "routes": [{"city": "Frankfurt", "node": "Castle", "country": "Germany", "proto": "stealth", "port": 443, "is_free": True}],
        "keys": set(),
        "scoped": False,
        "resume": False,
        "timeout": 10,
        "settle": 0,
        "ping_host": "1.1.1.1",
        "ping_count": 3,
        "random_cities": False,
        "chaos_mode": False,
        "stop_on_success": True,
        "quality_check": True,
        "min_speed_mbps": 0.5,
        "minimize_windscribe": False,
        "parallel_workers": 1,
        "profile_name": "Manual",
        "net_fp": "v2:test",
    }
    runner._run({"stealth": [443]}, opts)
    db.close()
    assert len(events.results) == 1
    assert events.results[0]["status"] == "SUCCESS"
    assert events.results[0]["speed_mbps"] == 4.2
    assert events.finished is not None and events.finished[0] is not None
    assert backend.connected is True


def test_updater_detects_install_kinds_and_verifies_sha256(tmp_path):
    assert detect_install_kind(frozen=False) == InstallKind.SOURCE
    assert detect_install_kind(frozen=True, system="Linux", env={"APPIMAGE": "/tmp/TS.AppImage"}) == InstallKind.LINUX_APPIMAGE
    assert detect_install_kind(frozen=True, system="Linux", exe_path="/opt/tunnelscout/TunnelScout", env={}) == InstallKind.LINUX_DEB
    assert detect_install_kind(frozen=True, system="Darwin", exe_path="/Applications/TunnelScout.app/Contents/MacOS/TunnelScout") == InstallKind.MACOS_APP

    inno_dir = tmp_path / "inno"
    inno_dir.mkdir()
    (inno_dir / "unins000.exe").write_bytes(b"x")
    assert detect_install_kind(frozen=True, system="Windows", exe_path=str(inno_dir / "TunnelScout.exe")) == InstallKind.WINDOWS_INNO

    rel = {
        "assets": [
            {"name": "TunnelScout-linux-x64.AppImage", "browser_download_url": "https://ex/a.AppImage"},
            {"name": "TunnelScout-macos-arm64.dmg", "browser_download_url": "https://ex/m.dmg"},
        ]
    }
    assert select_release_asset(rel, InstallKind.LINUX_APPIMAGE, "Linux", "x86_64")[0] == "TunnelScout-linux-x64.AppImage"
    assert select_release_asset(rel, InstallKind.MACOS_APP, "Darwin", "arm64")[0] == "TunnelScout-macos-arm64.dmg"

    payload = tmp_path / "artifact.bin"
    payload.write_bytes(b"tunnelscout-v2")
    digest = hashlib.sha256(b"tunnelscout-v2").hexdigest()
    sums = parse_sha256sums(f"{digest}  artifact.bin\n")
    assert verify_sha256(payload, sums["artifact.bin"])
    assert not verify_sha256(payload, "0" * 64)

    # Zip-slip protection
    bad_zip = tmp_path / "bad.zip"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../../evil.txt", "nope")
    bad_zip.write_bytes(buf.getvalue())
    assert safe_extract_zip(bad_zip, tmp_path / "extract") is False


def test_cli_status_and_favourites_parsing():
    st = diag.parse_cli_status(
        "Login: Logged in\nConnection: Connected to Zurich - Alphorn\nProtocol: Stealth\nIP: 10.2.3.4\nFirewall: On\n"
    )
    assert st["logged_in"] is True
    assert st["connected"] is True
    assert st["server"] == "Zurich - Alphorn"
    assert st["firewall"] is True
    assert parse_favourites("Vienna - Couch of Freud (Pro)\nFrankfurt - Castle") == [
        ("Vienna", "Couch of Freud"),
        ("Frankfurt", "Castle"),
    ]


def test_connect_target_uses_nickname_while_status_uses_city_hyphen_node():
    assert connect_target_for("Frankfurt", "Castle") == "Castle"
    assert connect_target_for("Frankfurt", "") == "Frankfurt"
    assert cli_server_name("Frankfurt", "Castle") == "Frankfurt - Castle"
    assert cli_server_name("Frankfurt", "") == "Frankfurt"


def test_pro_account_does_not_skip_paid_on_single_invalid_location(tmp_path):
    class _ProInvalidFirstBackend(_StubBackend):
        def __init__(self) -> None:
            super().__init__()
            self.targets: list[str] = []

        def connect_and_wait(self, target, proto, port, timeout, stop_check):
            self.targets.append(target)
            if target == "DeadNode":
                return ConnectResult(connected=False, invalid_location=True)
            self.connected = True
            return ConnectResult(connected=True, duration=2.0)

    class _LogCapture(_CaptureEvents):
        def __init__(self) -> None:
            super().__init__()
            self.logs: list[str] = []

        def on_log(self, msg, tag="INFO"):
            self.logs.append(msg)

    db = DatabaseManager(tmp_path / "r.db", tmp_path / "rep")
    loc_mgr = LocationManager(tmp_path / "loc.json")
    events = _LogCapture()
    backend = _ProInvalidFirstBackend()
    runner = TestRunner(backend, db, loc_mgr, events, pinger=_StubPinger())
    opts = {
        "routes": [
            {"city": "Paris", "node": "DeadNode", "country": "France", "proto": "stealth", "port": 443, "is_free": False},
            {"city": "London", "node": "Crumpets", "country": "UK", "proto": "stealth", "port": 443, "is_free": False},
        ],
        "keys": set(),
        "scoped": False,
        "resume": False,
        "timeout": 10,
        "settle": 0,
        "ping_host": "1.1.1.1",
        "ping_count": 3,
        "random_cities": False,
        "chaos_mode": False,
        "stop_on_success": True,
        "quality_check": False,
        "minimize_windscribe": False,
        "parallel_workers": 1,
        "profile_name": "Manual",
        "net_fp": "v2:test",
        "quick_find": True,
    }
    runner._run({"stealth": [443]}, opts)
    # Also verify idle runner.stop() does not spam "Stopping after the current step..."
    before_logs = len(events.logs)
    runner.stop()
    db.close()
    assert backend.targets == ["DeadNode", "Crumpets"]
    assert len(events.logs) == before_logs


def test_resolve_app_paths_override_stays_isolated_from_workspace_db(tmp_path):
    paths = resolve_app_paths(data_dir_override=tmp_path)
    assert paths.data_dir == tmp_path.resolve()
    assert not paths.db_file.exists()
    assert not paths.config_file.exists()


def test_db_count_and_clear_results_scoped_by_network(tmp_path):
    db = DatabaseManager(tmp_path / "r.db", tmp_path / "rep")
    db.record_result("Castle", "Frankfurt", "Germany", "stealth", 443, "SUCCESS", 3.1, 110.0, 0.0, "Manual", net_fp="net_a")
    db.record_result("Tulip", "Amsterdam", "Netherlands", "udp", 53, "FAILURE", 10.0, None, None, "Manual", net_fp="net_b")
    assert db.count_results() == 2
    assert db.count_results("net_a") == 1
    assert db.count_results("net_b") == 1
    db.clear_results("net_a")
    assert db.count_results("net_a") == 0
    assert db.count_results("net_b") == 1
    db.clear_results()
    assert db.count_results() == 0
    db.close()


def test_parse_cli_status_transient_and_explicit_disconnect_flags():
    empty = diag.parse_cli_status("")
    assert empty["connected"] is False
    assert empty["transient"] is True
    assert empty["explicit_disconnected"] is False

    checking = diag.parse_cli_status("Connection: Connected to Frankfurt - Castle (checking the connection)")
    assert checking["connected"] is False
    assert checking["transient"] is True
    assert checking["explicit_disconnected"] is False
    assert checking["server"] == "Frankfurt - Castle"

    connecting = diag.parse_cli_status("Connection: Connecting to London - Crumpets")
    assert connecting["connected"] is False
    assert connecting["transient"] is True
    assert connecting["explicit_disconnected"] is False
    assert connecting["server"] == "London - Crumpets"

    disc = diag.parse_cli_status("Connection: Disconnected\nFirewall: off")
    assert disc["connected"] is False
    assert disc["transient"] is False
    assert disc["explicit_disconnected"] is True
    assert disc["firewall"] is False

    conn = diag.parse_cli_status("Connection: Connected to Zurich - Alphorn\nProtocol: Stealth\nFirewall: on")
    assert conn["connected"] is True
    assert conn["transient"] is False
    assert conn["explicit_disconnected"] is False
    assert conn["server"] == "Zurich - Alphorn"
    assert conn["firewall"] is True

    disconn = diag.parse_cli_status("Connection: Disconnecting...")
    assert disconn["connected"] is False
    assert disconn["transient"] is True
    assert disconn["disconnecting"] is True
    assert disconn["explicit_disconnected"] is False

    err = diag.parse_cli_status("Connection: Error")
    assert err["connected"] is False
    assert err["connection_error"] is True
    assert err["explicit_disconnected"] is False


def test_probe_status_raw_uses_file_output_and_retries_already_running(monkeypatch):
    import subprocess

    from tunnelscout.backends.windscribe_cli import WindscribeCliBackend

    backend = WindscribeCliBackend(cli_cmd="windscribe-cli")
    backend.consecutive_timeouts = 2
    responses = ["Windscribe CLI is already running\n", "Connection: Disconnected\n"]
    seen_stdin = []

    class _FakeProc:
        def __init__(self, args, stdin=None, stdout=None, stderr=None, **_kw):
            seen_stdin.append(stdin)
            stdout.write(responses.pop(0))
            stdout.flush()

        def wait(self, timeout=None):
            return 0

        def kill(self):
            pass

    monkeypatch.setattr(subprocess, "Popen", _FakeProc)
    out = backend.probe_status_raw(timeout=4.0)
    assert out.strip() == "Connection: Disconnected"
    assert seen_stdin == [subprocess.DEVNULL, subprocess.DEVNULL]
    assert backend.consecutive_timeouts == 2


def test_smart_rank_results_and_starred_default_ordering():
    rows = [
        {"city": "FailOld", "node": "1", "status": "FAILURE", "ping": None, "loss": None, "speed_mbps": None, "duration": 25.0},
        {"city": "Dropped", "node": "2", "status": "DROPPED", "ping": None, "loss": None, "speed_mbps": None, "duration": 10.0},
        {"city": "Slow", "node": "3", "status": "SUCCESS", "ping": 260.0, "loss": 10.0, "speed_mbps": 1.2, "duration": 9.0},
        {"city": "NoPing", "node": "4", "status": "SUCCESS", "ping": None, "loss": None, "speed_mbps": None, "duration": 5.0},
        {"city": "Best", "node": "5", "status": "SUCCESS", "ping": 95.0, "loss": 0.0, "speed_mbps": 24.0, "duration": 4.0},
        {"city": "FailNew", "node": "6", "status": "FAILURE", "ping": None, "loss": None, "speed_mbps": None, "duration": 20.0},
    ]
    ranked = diag.smart_rank_results(rows)
    assert [r["city"] for r in ranked] == ["Best", "Slow", "NoPing", "Dropped", "FailNew", "FailOld"]

    starred = [
        {"city": "Untested", "node": "a", "status": "", "ping": None},
        {"city": "Failed", "node": "b", "status": "FAILURE", "ping": None},
        {"city": "Slow", "node": "c", "status": "SUCCESS", "ping": 280.0, "loss": 0.0, "speed_mbps": 2.0},
        {"city": "Fast", "node": "d", "status": "SUCCESS", "ping": 80.0, "loss": 0.0, "speed_mbps": 30.0},
    ]
    ranked_st = diag.smart_rank_starred(starred)
    assert [r["city"] for r in ranked_st] == ["Fast", "Slow", "Failed", "Untested"]


def test_resolve_app_paths_inno_install_migrates_v18_data_instead_of_portable_trap(tmp_path, monkeypatch):
    import sys

    from tunnelscout import constants

    app_dir = tmp_path / "Programs" / "TunnelScout"
    local_data = tmp_path / "LocalData"
    app_dir.mkdir(parents=True)
    local_data.mkdir(parents=True)
    (app_dir / "unins000.exe").write_bytes(b"mz")
    (app_dir / "config.json").write_text('{"language":"fa"}', encoding="utf-8")
    (app_dir / "windscribe_results.db").write_bytes(b"sqlite-test")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(app_dir / "TunnelScout.exe"))
    monkeypatch.setattr(constants, "IS_WINDOWS", True)
    monkeypatch.setenv("TUNNELSCOUT_DATA_DIR", str(local_data))

    paths = resolve_app_paths()
    assert paths.portable is False
    assert paths.data_dir == local_data
    assert (local_data / "config.json").read_text(encoding="utf-8") == '{"language":"fa"}'
    assert (local_data / "windscribe_results.db").read_bytes() == b"sqlite-test"


def test_download_asset_progress_and_multi_sort_helpers(tmp_path):
    from tunnelscout.core.diagnostics import apply_multi_sort, cycle_multi_sort
    from tunnelscout.core.updater import download_asset

    seen: list[tuple[int, int]] = []
    dest = tmp_path / "pkg.bin"
    ok = download_asset(
        "https://example.com/pkg.bin",
        dest,
        fetcher=lambda _u, _t: b"hello world",
        on_progress=lambda d, t: seen.append((d, t)),
    )
    assert ok is True
    assert seen == [(11, 11)]

    # Single-column 3-state cycle: Speed starts desc -> asc -> reset
    specs = cycle_multi_sort([], "speed", shift=False)
    assert specs == [("speed", True)]
    specs = cycle_multi_sort(specs, "speed", shift=False)
    assert specs == [("speed", False)]
    specs = cycle_multi_sort(specs, "speed", shift=False)
    assert specs == []

    # Shift+Click multi-column sort appends tie-breaker, toggles it, then removes it
    specs = cycle_multi_sort([], "country", shift=False)
    specs = cycle_multi_sort(specs, "connect", shift=True)
    assert specs == [("country", False), ("connect", False)]
    specs = cycle_multi_sort(specs, "connect", shift=True)
    assert specs == [("country", False), ("connect", True)]
    specs = cycle_multi_sort(specs, "connect", shift=True)
    assert specs == [("country", False)]

    rows = [
        {"city": "B", "country": "DE", "connect": 12.0},
        {"city": "A", "country": "DE", "connect": 5.0},
        {"city": "M", "country": "DE", "connect": None},
        {"city": "C", "country": "AT", "connect": 9.0},
    ]
    sorted_rows = apply_multi_sort(
        rows,
        [("country", False), ("connect", False)],
        lambda c, r: r.get(c) is not None,
        lambda c, r: r.get(c) or "",
    )
    assert [r["city"] for r in sorted_rows] == ["C", "A", "B", "M"]


def test_single_instance_ipc_explicit_resume_and_instant_ping_stop(tmp_path):
    import time

    from tunnelscout.core.network import PingRunner
    from tunnelscout.instance import SingleInstanceGuard, instance_file, notify_existing_instance

    # 1. SingleInstanceGuard SHOW & QUIT + stale metadata cleanup (pure stdlib callbacks, zero Qt)
    seen_cmds: list[str] = []
    guard = SingleInstanceGuard(
        tmp_path,
        on_show=lambda: seen_cmds.append("SHOW"),
        on_quit=lambda: seen_cmds.append("QUIT"),
    )
    assert guard.start() is True
    assert notify_existing_instance(tmp_path, "SHOW") is True
    assert notify_existing_instance(tmp_path, "QUIT") is True
    time.sleep(0.05)
    assert "SHOW" in seen_cmds
    assert "QUIT" in seen_cmds
    guard.stop()

    stale = instance_file(tmp_path)
    stale.write_text('{"pid": 999999, "port": 1, "token": "dead"}', encoding="utf-8")
    assert notify_existing_instance(tmp_path, "SHOW", timeout=0.2) is False
    assert not stale.exists()

    # 2. Explicit routes (Test selected / Test Starred) ignore resume=True; full runs still skip
    db = DatabaseManager(tmp_path / "r2.db", tmp_path / "rep2")
    loc_mgr = LocationManager(tmp_path / "loc2.json")
    import json

    (tmp_path / "loc2.json").write_text(
        json.dumps({
            "data": {
                "locations": {
                    "de": {
                        "name": "Germany",
                        "country_code": "DE",
                        "continent": "Europe",
                        "pops": [
                            {"name": "Frankfurt - Castle", "is_premium": 0, "status": 1},
                            {"name": "Berlin - Wall", "is_premium": 0, "status": 1},
                        ],
                    }
                }
            }
        }),
        encoding="utf-8",
    )
    db.record_result("Castle", "Frankfurt", "Germany", "stealth", 443, "SUCCESS", 3.0, 100.0, 0.0, "Manual", net_fp="n1")
    events = _CaptureEvents()
    backend = _StubBackend()
    runner = TestRunner(backend, db, loc_mgr, events, pinger=_StubPinger())

    base_opts = {
        "keys": set(),
        "scoped": False,
        "resume": True,
        "timeout": 10,
        "settle": 0,
        "ping_host": "1.1.1.1",
        "ping_count": 3,
        "random_cities": False,
        "chaos_mode": False,
        "stop_on_success": False,
        "quality_check": False,
        "minimize_windscribe": False,
        "parallel_workers": 1,
        "profile_name": "Manual",
        "net_fp": "n1",
    }
    # Full sweep with resume=True skips pre-seeded Frankfurt and only tests Berlin
    runner._run({"stealth": [443]}, {**base_opts, "routes": None})
    assert len(events.results) == 1
    assert events.results[0]["city"] == "Berlin"

    # Explicit routes (Test selected / Test Starred) ignore resume=True and test ALL selected routes
    events.results.clear()
    explicit = [
        {"city": "Frankfurt", "node": "Castle", "country": "Germany", "proto": "stealth", "port": 443, "is_free": True},
        {"city": "Berlin", "node": "Wall", "country": "Germany", "proto": "stealth", "port": 443, "is_free": True},
    ]
    runner._run({"stealth": [443]}, {**base_opts, "routes": explicit})
    assert len(events.results) == 2
    db.close()

    # 3. PingRunner aborts immediately when stop_check returns True (even with count=20)
    t0 = time.monotonic()
    res, err = PingRunner().run("1.1.1.1", count=20, stop_check=lambda: True)
    assert res is None
    assert err == "stopped"
    assert (time.monotonic() - t0) < 0.5


def test_release_notes_preserves_github_compare_url_and_inno_relaunch_flag(tmp_path, monkeypatch):
    import subprocess

    from tunnelscout.core.updater import apply_downloaded_update, format_release_markdown, release_notes

    body = "**Full Changelog**: https://github.com/Ah-madadi/TunnelScout/compare/v2.0.1...v2.0.2"
    rendered = release_notes({"body": body})
    assert "[v2.0.1...v2.0.2](https://github.com/Ah-madadi/TunnelScout/compare/v2.0.1...v2.0.2)" in rendered

    # Existing explicit Markdown links and angle-bracketed URLs are not double-wrapped
    already = "See [docs](https://example.com/a...b) and <https://example.com/c...d> plus https://example.com/e...f."
    fmt = format_release_markdown(already)
    assert "[docs](https://example.com/a...b)" in fmt
    assert "<https://example.com/c...d>" in fmt
    assert "<https://example.com/e...f>." in fmt

    # Long release notes preserve trailing compare link instead of slicing it
    long_body = ("Release item details. " * 200) + "\n\n" + body
    truncated = release_notes({"body": long_body}, limit=400)
    assert "https://github.com/Ah-madadi/TunnelScout/compare/v2.0.1...v2.0.2" in truncated

    # Inno silent self-update passes /LAUNCHAFTERUPDATE only when relaunch=True
    installer = tmp_path / "TunnelScout-Setup.exe"
    installer.write_bytes(b"mz")
    calls: list[list[str]] = []
    monkeypatch.setattr(subprocess, "Popen", lambda args, **_kw: calls.append(list(args)))
    ok1, mode1 = apply_downloaded_update(installer, kind=InstallKind.WINDOWS_INNO, relaunch=True)
    ok2, mode2 = apply_downloaded_update(installer, kind=InstallKind.WINDOWS_INNO, relaunch=False)
    assert (ok1, mode1) == (True, "inno_launched")
    assert (ok2, mode2) == (True, "inno_launched")
    assert "/LAUNCHAFTERUPDATE" in calls[0]
    assert "/SUPPRESSMSGBOXES" in calls[0]
    assert "/LAUNCHAFTERUPDATE" not in calls[1]


def test_runner_smart_probe_caps_free_account_to_quick_probe_combos(tmp_path):
    class _FreeProbeBackend(_StubBackend):
        def __init__(self) -> None:
            super().__init__()
            self.attempts: list[tuple[str, str, int]] = []

        def detect_free_account(self):
            return True

        def connect_and_wait(self, target, proto, port, timeout, stop_check):
            self.attempts.append((target, proto, int(port)))
            return ConnectResult(connected=False, duration=0.1)

    db = DatabaseManager(tmp_path / "fp.db", tmp_path / "rep")
    loc_mgr = LocationManager(tmp_path / "loc.json")
    events = _CaptureEvents()
    backend = _FreeProbeBackend()
    runner = TestRunner(backend, db, loc_mgr, events, pinger=_StubPinger())
    runner.stop_event.wait = lambda *_a, **_kw: False  # avoid real 2s inter-test delay

    all_combos = list(diag.PROBE_ORDER)
    free_cand = {"city": "Frankfurt", "location": "Castle", "country": "Germany", "is_free": True}
    paid_cand = {"city": "Athens", "location": "Odeon", "country": "Greece", "is_free": False}
    opts = {
        "routes": [
            {
                "city": free_cand["city"],
                "node": free_cand["location"],
                "country": free_cand["country"],
                "proto": proto,
                "port": port,
                "is_free": True,
            }
            for proto, port in all_combos
        ],
        "probe_candidates": [paid_cand, free_cand],
        "keys": set(),
        "scoped": False,
        "resume": False,
        "timeout": 1,
        "settle": 0,
        "ping_host": "1.1.1.1",
        "ping_count": 1,
        "random_cities": False,
        "chaos_mode": False,
        "stop_on_success": False,
        "quality_check": False,
        "min_speed_mbps": 0.5,
        "minimize_windscribe": False,
        "parallel_workers": 1,
        "profile_name": "Manual",
        "net_fp": "v2:free",
        "advisory_combos": [],
    }
    runner._run({}, opts)
    db.close()

    assert runner.last_detected_free is True
    assert len(backend.attempts) == len(diag.QUICK_PROBE_COMBOS)
    assert all(target == "Castle" for target, _p, _port in backend.attempts)
    assert [(p, port) for _t, p, port in backend.attempts] == list(diag.QUICK_PROBE_COMBOS)


def test_runner_aborts_after_consecutive_disconnect_failures(tmp_path):
    class _StuckDisconnectBackend(_StubBackend):
        def __init__(self) -> None:
            super().__init__()
            self.recover_calls = 0

        def ensure_disconnected(self, stop_check):
            self.disconnected_calls += 1
            return False

        def engine_is_hung(self):
            return False

        def recover_engine(self, stop_check, wait_seconds=60):
            self.recover_calls += 1
            return False

    db = DatabaseManager(tmp_path / "sd.db", tmp_path / "rep")
    loc_mgr = LocationManager(tmp_path / "loc.json")
    events = _CaptureEvents()
    backend = _StuckDisconnectBackend()
    runner = TestRunner(backend, db, loc_mgr, events, pinger=_StubPinger())
    runner.stop_event.wait = lambda *_a, **_kw: False

    routes = [
        {"city": f"City{i}", "node": f"Node{i}", "country": "Test", "proto": "wireguard", "port": 443, "is_free": True}
        for i in range(10)
    ]
    opts = {
        "routes": routes,
        "probe_candidates": None,
        "keys": set(),
        "scoped": False,
        "resume": False,
        "timeout": 1,
        "settle": 0,
        "ping_host": "1.1.1.1",
        "ping_count": 1,
        "random_cities": False,
        "chaos_mode": False,
        "stop_on_success": False,
        "quality_check": False,
        "min_speed_mbps": 0.5,
        "minimize_windscribe": False,
        "parallel_workers": 1,
        "profile_name": "Manual",
        "net_fp": "v2:sd",
    }
    runner._run({}, opts)
    db.close()

    assert backend.disconnected_calls == 3
    assert backend.recover_calls == 1
    assert events.finished is not None
    _kept, _row, ok, fail = events.finished
    assert ok == 0 and fail == 3
    assert runner.last_stop_reason == "disconnect_failed"
    assert runner.last_skipped_disconnect == 3
    assert any("aborting run" in msg.lower() for msg, _tag in events.logs)


def test_runner_smart_probe_free_keeps_first_healthy_route(tmp_path):
    class _FallbackWinBackend(_StubBackend):
        def __init__(self) -> None:
            super().__init__()
            self.attempts: list[tuple[str, str, int]] = []

        def detect_free_account(self):
            return True

        def connect_and_wait(self, target, proto, port, timeout, stop_check):
            self.attempts.append((target, proto, int(port)))
            if target == "Biscuits" and proto == "wstunnel" and int(port) == 443:
                self.connected = True
                return ConnectResult(connected=True, duration=1.5)
            return ConnectResult(connected=False, duration=0.1)

        def read_status(self, retries=1):
            return BackendStatus(connected=self.connected, server="London - Biscuits" if self.connected else "")

    db = DatabaseManager(tmp_path / "sw.db", tmp_path / "rep")
    loc_mgr = LocationManager(tmp_path / "loc.json")
    events = _CaptureEvents()
    backend = _FallbackWinBackend()
    runner = TestRunner(backend, db, loc_mgr, events, pinger=_StubPinger())
    runner.stop_event.wait = lambda *_a, **_kw: False

    c1 = {"city": "Frankfurt", "location": "Castle", "country": "Germany", "is_free": True}
    c2 = {"city": "London", "location": "Biscuits", "country": "United Kingdom", "is_free": True}
    opts = {
        "routes": [
            {
                "city": c1["city"],
                "node": c1["location"],
                "country": c1["country"],
                "proto": proto,
                "port": port,
                "is_free": True,
            }
            for proto, port in diag.QUICK_PROBE_COMBOS
        ],
        "probe_candidates": [c1, c2],
        "keys": set(),
        "scoped": False,
        "resume": False,
        "timeout": 1,
        "settle": 0,
        "ping_host": "1.1.1.1",
        "ping_count": 1,
        "random_cities": False,
        "chaos_mode": False,
        "stop_on_success": False,
        "quality_check": False,
        "min_speed_mbps": 0.5,
        "minimize_windscribe": False,
        "parallel_workers": 1,
        "profile_name": "Manual",
        "net_fp": "v2:free-win",
        "advisory_combos": [],
    }
    runner._run({}, opts)
    db.close()

    # Frankfurt exhausts 16 combos; London succeeds on first combo (wstunnel:443) and stops immediately.
    assert len(backend.attempts) == len(diag.QUICK_PROBE_COMBOS) + 1, (events.logs, backend.attempts)
    assert backend.attempts[-1] == ("Biscuits", "wstunnel", 443)
    assert events.finished is not None
    kept_conn, kept_route, ok, fail = events.finished
    assert kept_conn is not None and "Biscuits" in kept_conn and "wstunnel:443" in kept_conn
    assert kept_route is not None and kept_route["status"] == "SUCCESS"
    assert ok == 1 and fail == len(diag.QUICK_PROBE_COMBOS)
    assert runner.last_stop_reason == "done"
    assert runner.last_skipped_disconnect == 0


def test_quality_dns_error_retries_and_runner_keeps_ping_healthy_route(tmp_path, monkeypatch):
    import urllib.error
    from tunnelscout.core import network

    calls = [0]

    def fake_urlopen(req, timeout=3.0, context=None):
        calls[0] += 1
        raise urllib.error.URLError("[Errno 11001] getaddrinfo failed")

    monkeypatch.setattr("tunnelscout.core.network.urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("tunnelscout.core.network.time.sleep", lambda _s: None)
    q = network.measure_tunnel_quality(timeout=2.0)
    assert q["ok"] is False and q.get("dns_error") is True
    assert q["error"] == "DNS lookup failed"
    assert calls[0] == 3  # speed URL + probe URL + 1 DNS retry

    # Runner keeps a ping-verified working route instead of rejecting on DNS lookup failure.
    db = DatabaseManager(tmp_path / "dns.db", tmp_path / "rep")
    loc_mgr = LocationManager(tmp_path / "loc.json")
    events = _CaptureEvents()
    backend = _StubBackend()
    runner = TestRunner(
        backend,
        db,
        loc_mgr,
        events,
        pinger=_StubPinger(),
        quality_fn=lambda stop_check=None: q,
    )
    opts = {
        "routes": [{"city": "Frankfurt", "node": "Castle", "country": "Germany", "proto": "ikev2", "port": 500, "is_free": True}],
        "keys": set(),
        "scoped": False,
        "resume": False,
        "timeout": 5,
        "settle": 0,
        "ping_host": "1.1.1.1",
        "ping_count": 2,
        "random_cities": False,
        "chaos_mode": False,
        "stop_on_success": True,
        "quality_check": True,
        "min_speed_mbps": 0.5,
        "minimize_windscribe": False,
        "parallel_workers": 1,
        "profile_name": "Manual",
        "net_fp": "v2:dns",
    }
    runner._run({}, opts)
    db.close()

    assert events.finished is not None
    kept_conn, kept_route, ok, fail = events.finished
    assert kept_conn is not None and "ikev2:500" in kept_conn
    assert kept_route is not None and kept_route["status"] == "SUCCESS"
    assert ok == 1 and fail == 0
    assert runner.last_qc_errors == {"dns": 1}
    assert runner.last_scope == {"loc": 1, "tests": 1}
    assert any("DNS not ready" in m or "DNS lookup failed" in m for m, _t in events.logs)


def test_runner_records_kept_ttfb_and_filters_free_queued_log(tmp_path):
    class _MixedFreeBackend(_StubBackend):
        def detect_free_account(self):
            return True

    db = DatabaseManager(tmp_path / "qt.db", tmp_path / "rep")
    loc_mgr = LocationManager(tmp_path / "loc.json")
    events = _CaptureEvents()
    backend = _MixedFreeBackend()
    runner = TestRunner(
        backend,
        db,
        loc_mgr,
        events,
        pinger=_StubPinger(),
        quality_fn=lambda stop_check=None: {"ok": True, "mbps": 3.5, "ttfb_ms": 184.2, "error": ""},
    )
    opts = {
        "routes": [
            {"city": "Athens", "node": "Odeon", "country": "Greece", "proto": "stealth", "port": 443, "is_free": False},
            {"city": "Frankfurt", "node": "Castle", "country": "Germany", "proto": "stealth", "port": 443, "is_free": True},
        ],
        "keys": set(),
        "scoped": False,
        "resume": False,
        "timeout": 5,
        "settle": 0,
        "ping_host": "1.1.1.1",
        "ping_count": 2,
        "random_cities": False,
        "chaos_mode": False,
        "stop_on_success": True,
        "quality_check": True,
        "min_speed_mbps": 0.5,
        "minimize_windscribe": False,
        "parallel_workers": 1,
        "profile_name": "Manual",
        "quick_find": True,
        "net_fp": "v2:qt",
    }
    runner._run({}, opts)
    db.close()

    assert runner.last_scope == {"loc": 2, "tests": 2}
    assert runner.last_kept_ttfb_ms == 184.2
    assert any("Queued 1 free locations, 1 tests (filtered from 2 locations, 2 tests)" in m for m, _t in events.logs)


def test_telemetry_client_allows_zero_run_stop_reason(tmp_path):
    from tunnelscout.core.telemetry import TelemetryClient

    client = TelemetryClient(tmp_path / "t.log", telemetry_url="https://example.invalid/telemetry")
    # Regular ok=0, fail=0 run is skipped; explicit stop_reason="free_no_servers" is allowed (blocked by PYTEST guard).
    assert client.send_async(event="run_finished", extra={"ok": 0, "fail": 0, "stop_reason": "done"}) is False
    assert client.sent_session_with_isp is False
    assert client.sent_late_geo is False


def test_normalize_isp_key_uses_word_boundaries():
    from tunnelscout.core.telemetry import normalize_isp_key

    assert normalize_isp_key("Tose'h Fanavari Ertebabat Pasargad Arian Co. PJS") != "fanava"
    assert normalize_isp_key("Fanava Group") == "fanava"
    assert normalize_isp_key("Iran Cell Service and Communication Company") == "irancell"
    assert normalize_isp_key("Shatel Mobile") == "shatel_mobile"
    assert normalize_isp_key("Aria Shatel PJSC") == "shatel"


def test_quality_ssl_error_does_not_reject_ping_healthy_route(tmp_path, monkeypatch):
    import urllib.error
    from tunnelscout.core import network

    def fake_urlopen(req, timeout=3.0, context=None):
        assert context is not None, "urlopen must pass explicit SSL context"
        raise urllib.error.URLError(
            "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate"
        )

    monkeypatch.setattr("tunnelscout.core.network.urllib.request.urlopen", fake_urlopen)
    q = network.measure_tunnel_quality(timeout=2.0)
    assert q["ok"] is False and q.get("ssl_error") is True
    assert q["error"] == "SSL certificate error"

    db = DatabaseManager(tmp_path / "ssl.db", tmp_path / "rep")
    loc_mgr = LocationManager(tmp_path / "loc.json")
    events = _CaptureEvents()
    backend = _StubBackend()
    runner = TestRunner(
        backend,
        db,
        loc_mgr,
        events,
        pinger=_StubPinger(),
        quality_fn=lambda stop_check=None: q,
    )
    opts = {
        "routes": [{"city": "Frankfurt", "node": "Castle", "country": "Germany", "proto": "udp", "port": 53, "is_free": False}],
        "keys": set(),
        "scoped": False,
        "resume": False,
        "timeout": 5,
        "settle": 0,
        "ping_host": "1.1.1.1",
        "ping_count": 2,
        "random_cities": False,
        "chaos_mode": False,
        "stop_on_success": True,
        "quality_check": True,
        "min_speed_mbps": 0.5,
        "minimize_windscribe": False,
        "parallel_workers": 1,
        "profile_name": "Manual",
        "net_fp": "v2:ssl",
    }
    runner._run({}, opts)
    db.close()

    kept_conn, kept_route, ok, fail = events.finished
    assert kept_conn is not None and "udp:53" in kept_conn
    assert kept_route is not None and kept_route["status"] == "SUCCESS"
    assert ok == 1 and fail == 0
    assert runner.last_qc_errors == {"ssl": 1}


def test_ensure_disconnected_skips_firewall_off_and_polls_fast(monkeypatch):
    from tunnelscout.backends.windscribe_cli import WindscribeCliBackend

    clock_now = [0.0]
    calls: list[list[str]] = []
    statuses = [
        "Connection: Connected to Dallas - BBQ\nFirewall: Off\n",
        "Connection: Disconnected\nFirewall: Off\n",
    ]
    sleeps: list[float] = []

    def fake_run_cli(args, timeout=30.0, stop_check=None):
        calls.append(list(args))
        if args == ["status"]:
            return 0, statuses.pop(0)
        return 0, "ok"

    backend = WindscribeCliBackend(cli_cmd="windscribe-cli", clock=lambda: clock_now[0])
    monkeypatch.setattr(backend, "run_cli", fake_run_cli)
    monkeypatch.setattr("tunnelscout.backends.windscribe_cli.time.sleep", lambda s: (sleeps.append(s), clock_now.__setitem__(0, clock_now[0] + s)))

    assert backend.ensure_disconnected(lambda: False) is True
    assert calls == [["status"], ["disconnect"], ["status"]]
    assert sleeps == [0.3]

    # Disconnecting state waits without hammering firewall off or disconnect again
    calls.clear()
    sleeps.clear()
    statuses[:] = [
        "Connection: Disconnecting...\nFirewall: On\n",
        "Connection: Disconnected\nFirewall: Off\n",
    ]
    assert backend.ensure_disconnected(lambda: False) is True
    assert calls == [["status"], ["status"]]
    assert sleeps == [0.3]


def test_connect_and_wait_reuses_initial_status_and_skips_redundant_checks(monkeypatch):
    from tunnelscout.backends.windscribe_cli import WindscribeCliBackend

    clock_now = [10.0]
    calls: list[list[str]] = []
    statuses = [
        "Connection: Connected to Dallas - BBQ\n",
        "Connection: Connected to Dallas - BBQ\n",
    ]

    def fake_run_cli(args, timeout=30.0, stop_check=None):
        calls.append(list(args))
        if args == ["status"]:
            return 0, statuses.pop(0)
        return 0, "Connecting"

    backend = WindscribeCliBackend(cli_cmd="windscribe-cli", clock=lambda: clock_now[0])
    monkeypatch.setattr(backend, "run_cli", fake_run_cli)
    monkeypatch.setattr("tunnelscout.backends.windscribe_cli.time.sleep", lambda s: clock_now.__setitem__(0, clock_now[0] + s))

    res = backend.connect_and_wait("BBQ", "udp", 53, timeout=10, stop_check=lambda: False)
    assert res.connected is True
    # Only 1 connect + 2 status reads (initial reused, stable_reads=2, no redundant 3rd/4th status!)
    assert calls == [["connect", "-n", "BBQ", "udp:53"], ["status"], ["status"]]
