"""Regression tests for bug-fix and security-hardening audit."""

from __future__ import annotations

import os
import subprocess
import time
from types import SimpleNamespace

import pytest

from tunnelscout.backends import windscribe_cli as ws_mod
from tunnelscout.backends.docker_pool import ParallelDockerPool, build_probe_command
from tunnelscout.backends.windscribe_cli import WindscribeCliBackend
from tunnelscout.core.database import DatabaseManager


# ---------------------------------------------------------------------------
# Phase 1 — High-Priority Bugs
# ---------------------------------------------------------------------------


def test_docker_pool_uses_node_target_and_validates_ping_host(tmp_path):
    db = DatabaseManager(tmp_path / "dp.db", tmp_path / "rep")
    seen_cmds: list[list[str]] = []

    def fake_run(cmd, **_kw):
        seen_cmds.append(list(cmd))
        return SimpleNamespace(returncode=0, stdout="STATUS=SUCCESS\nPING=42.0\nLOSS=0.0\nDURATION=2.5\n", stderr="")

    try:
        pool = ParallelDockerPool(db, runner=fake_run, workers=1)
        tasks = [
            ({"city": "Frankfurt", "location": "Castle", "country": "Germany"}, "stealth", 443),
            ({"city": "Zurich", "location": "", "country": "Switzerland"}, "udp", 53),
        ]
        summary = pool.run(tasks, {"timeout": 10, "ping_host": "1.1.1.1", "profile_name": "Manual"})
        assert summary == {"ok": 2, "fail": 0, "ran": 2}
        assert "TS_TARGET=Castle" in seen_cmds[0]
        assert "TS_TARGET=Zurich" in seen_cmds[1]

        with pytest.raises(ValueError, match="invalid ping host"):
            pool.run(tasks[:1], {"timeout": 10, "ping_host": "-c 1 1.1.1.1"})
        with pytest.raises(ValueError, match="invalid ping host"):
            build_probe_command("c", "img", "Castle", "stealth", 443, ping_host="-w 1")
    finally:
        db.close()


def test_recover_engine_non_windows_resolves_gui_and_uses_exact_pkill(tmp_path, monkeypatch):
    cli_dir = tmp_path / "windscribe"
    cli_dir.mkdir()
    cli = cli_dir / "windscribe-cli"
    gui = cli_dir / "Windscribe"
    cli.write_text("", encoding="utf-8")
    gui.write_text("", encoding="utf-8")

    monkeypatch.setattr(ws_mod, "IS_WINDOWS", False)
    monkeypatch.setattr(ws_mod, "DEFAULT_CLI", "windscribe-cli")

    ran_cmds: list[list[str]] = []
    spawned_cmds: list[list[str]] = []

    def fake_run(cmd, **_kw):
        ran_cmds.append(list(cmd))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def fake_popen(cmd, **_kw):
        spawned_cmds.append(list(cmd))
        return SimpleNamespace(pid=1234)

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    backend = WindscribeCliBackend(cli_cmd=str(cli))
    running_states = iter([False, True])
    monkeypatch.setattr(backend, "windscribe_gui_running", lambda: next(running_states, True))
    monkeypatch.setattr(backend, "run_cli", lambda _args, timeout=10: (0, "Connection: Disconnected"))

    assert backend.recover_engine(stop_check=lambda: False, wait_seconds=10) is True
    assert ["pkill", "-x", "Windscribe"] in ran_cmds
    assert not any(cmd[:2] == ["pkill", "-f"] for cmd in ran_cmds)
    assert spawned_cmds == [[str(gui)]]

    # Also verify bare windscribe_gui_running uses exact pgrep -x on non-Windows
    ran_cmds.clear()
    monkeypatch.undo()
    monkeypatch.setattr(ws_mod, "IS_WINDOWS", False)
    monkeypatch.setattr(subprocess, "run", fake_run)
    WindscribeCliBackend.windscribe_gui_running()
    assert ran_cmds == [["pgrep", "-x", "Windscribe"]]


# ---------------------------------------------------------------------------
# Phase 2 — Security & Privacy Hardening
# ---------------------------------------------------------------------------


def test_safe_extract_zip_rejects_sibling_prefix_traversal(tmp_path, monkeypatch):
    import io
    import zipfile

    from tunnelscout.core import updater

    dest = tmp_path / "dest"
    sibling = tmp_path / "dest_evil" / "pwn.txt"

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("sub/ok.txt", "safe")
    zpath = tmp_path / "ok.zip"
    zpath.write_bytes(buf.getvalue())

    # Simulate a member resolving into a sibling directory sharing dest's string prefix
    orig_resolve = type(dest).resolve

    def fake_resolve(self, strict=False):
        if str(self).endswith("ok.txt"):
            return sibling
        return orig_resolve(self, strict=strict)

    monkeypatch.setattr(type(dest), "resolve", fake_resolve)
    assert updater.safe_extract_zip(zpath, dest) is False
    assert not sibling.exists()


def test_safe_extract_zip_valid_archive_extracts(tmp_path):
    import io
    import zipfile

    from tunnelscout.core.updater import safe_extract_zip

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("TunnelScout/TunnelScout.exe", b"mz")
    zpath = tmp_path / "good.zip"
    zpath.write_bytes(buf.getvalue())
    dest = tmp_path / "out"
    assert safe_extract_zip(zpath, dest) is True
    assert (dest / "TunnelScout" / "TunnelScout.exe").read_bytes() == b"mz"


def test_write_macos_dmg_swap_script_shell_quotes_paths(tmp_path):
    import shlex
    from pathlib import PurePosixPath

    from tunnelscout.core.updater import _write_macos_dmg_swap_script

    dmg = PurePosixPath("/tmp/My App $(id); 'x'.dmg")
    bundle = PurePosixPath('/Applications/Tunnel Scout "$(whoami)".app')
    script = _write_macos_dmg_swap_script(dmg, bundle, relaunch=True)  # type: ignore[arg-type]
    try:
        text = script.read_text(encoding="utf-8")
        assert shlex.quote(str(dmg)) in text
        assert shlex.quote(str(bundle)) in text
        assert shlex.quote(f"{bundle}.old") in text
        assert f'"{dmg}"' not in text
        assert f'"{bundle}"' not in text
    finally:
        script.unlink(missing_ok=True)


def test_write_windows_dir_swap_script_cleans_stage_parent(tmp_path):
    from tunnelscout.core.updater import _write_windows_dir_swap_script

    stage = tmp_path / "ts_stage_abc"
    payload = stage / "TunnelScout"
    app_dir = tmp_path / "app"
    script = _write_windows_dir_swap_script(payload, app_dir, relaunch=False, cleanup_dir=stage)
    assert script is not None
    try:
        text = script.read_text(encoding="utf-8")
        assert f'rmdir /S /Q "{stage}" >nul 2>&1' in text
    finally:
        script.unlink(missing_ok=True)

    # Flat payload (payload_dir == stage_dir) should not duplicate rmdir
    script2 = _write_windows_dir_swap_script(stage, app_dir, relaunch=False, cleanup_dir=stage)
    assert script2 is not None
    try:
        text2 = script2.read_text(encoding="utf-8")
        assert f'rmdir /S /Q "{stage}" >nul 2>&1' not in text2
    finally:
        script2.unlink(missing_ok=True)


def test_instance_uses_compare_digest_and_posix_0600_mode(tmp_path, monkeypatch):
    import hmac
    import json
    import socket

    from tunnelscout import instance

    called: list[tuple[bytes, bytes]] = []
    real_cmp = hmac.compare_digest

    def spy_cmp(a, b):
        called.append((a, b))
        return real_cmp(a, b)

    monkeypatch.setattr(instance.hmac, "compare_digest", spy_cmp)

    guard = instance.SingleInstanceGuard(tmp_path, on_show=lambda: None)
    assert guard.start() is True
    try:
        # Wrong token & non-ASCII token must be rejected without raising
        assert instance.notify_existing_instance(tmp_path, "SHOW") is True
        meta = json.loads(instance.instance_file(tmp_path).read_text(encoding="utf-8"))
        with socket.create_connection(("127.0.0.1", meta["port"]), timeout=1.0) as sock:
            sock.sendall("SHOW bad\u00e9token\n".encode("utf-8"))
            resp = sock.recv(32)
            assert resp == b"ERR\n"
        assert len(called) >= 2
    finally:
        guard.stop()

    # Verify POSIX branch opens and chmods .instance.json.tmp with 0o600
    modes: list[int] = []
    real_open = os.open

    def fake_open(path, flags, mode=0o777, *args, **kwargs):
        modes.append(mode)
        return real_open(path, flags, mode, *args, **kwargs)

    chmods: list[int] = []
    monkeypatch.setattr(instance.os, "open", fake_open)
    monkeypatch.setattr(instance.os, "chmod", lambda _p, m: chmods.append(m))
    target = tmp_path / "posix_case" / ".instance.json"
    target.parent.mkdir(parents=True)
    instance._write_private_text(target, '{"pid": 1, "port": 2, "token": "t"}', is_posix=True)
    assert modes == [0o600]
    assert chmods == [0o600]
    assert target.exists()


def test_locations_sends_auth_header_only_to_windscribe_api(tmp_path, monkeypatch):
    import io
    import json
    import urllib.request

    from tunnelscout.constants import LOCATIONS_MIRRORS, LOCATIONS_URL
    from tunnelscout.core.locations import LocationManager

    seen_headers: list[tuple[str, dict[str, str]]] = []
    payload = json.dumps(
        {"data": {"locations": {"de": {"name": "Germany", "pops": [{"name": "Frankfurt - Castle", "status": 1}]}}}}
    ).encode("utf-8")

    def fake_urlopen(req, timeout=20, context=None):
        hdrs = {k.lower(): v for k, v in req.header_items()}
        seen_headers.append((req.full_url, hdrs))
        resp = io.BytesIO(payload)
        resp.__enter__ = lambda s: s  # type: ignore[attr-defined]
        resp.__exit__ = lambda *_a: False  # type: ignore[attr-defined]
        return resp

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    mgr = LocationManager(tmp_path / "locations.json")
    mgr._fetch_locations(LOCATIONS_URL)
    for mirror in LOCATIONS_MIRRORS:
        mgr._fetch_locations(mirror)

    assert seen_headers[0][1].get("authorization") == "Bearer 1234"
    for _url, hdrs in seen_headers[1:]:
        assert "authorization" not in hdrs


def test_network_prefers_https_ipwho_before_http_ip_api(monkeypatch):
    import io
    import json
    import urllib.request

    from tunnelscout.core.network import fetch_coarse_isp_info

    seen_urls: list[str] = []

    def fake_urlopen(req, timeout=3.0, context=None):
        seen_urls.append(req.full_url)
        body = json.dumps(
            {"country": "Germany", "city": "Berlin", "connection": {"isp": "TestISP", "asn": 12345}}
        ).encode("utf-8")
        resp = io.BytesIO(body)
        resp.__enter__ = lambda s: s  # type: ignore[attr-defined]
        resp.__exit__ = lambda *_a: False  # type: ignore[attr-defined]
        return resp

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    info = fetch_coarse_isp_info()
    assert seen_urls == ["https://ipwho.is/"]
    assert info == {"country": "Germany", "city": "Berlin", "isp": "TestISP", "asn": "AS12345"}


def test_probe_entrypoint_and_digest_hardening():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    entrypoint = (root / "packaging" / "docker" / "probe_entrypoint.sh").read_text(encoding="utf-8")
    assert "expect -c '" in entrypoint
    assert "$env(WINDSCRIBE_USERNAME)" in entrypoint
    assert "$env(WINDSCRIBE_PASSWORD)" in entrypoint
    assert 'ping -c 4 -W 2 -- "$PING_HOST"' in entrypoint
    assert "${WINDSCRIBE_PASSWORD}" not in entrypoint.split("expect -c '", 1)[1].split("'", 1)[0]

    digest = (root / "tools" / "telemetry_worker" / "digest.py").read_text(encoding="utf-8")
    assert "AmirHossein" not in digest
    assert "D:\\Programs\\Agents" not in digest


# ---------------------------------------------------------------------------
# Phase 3 — Maintainability & Edge Cases
# ---------------------------------------------------------------------------


def test_database_busy_timeout_and_coalesce_net_fp_migration(tmp_path):
    import sqlite3

    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE tests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            location TEXT, city TEXT, country TEXT, protocol TEXT, port INTEGER,
            status TEXT, duration REAL, ping REAL, packet_loss REAL,
            profile_name TEXT, timestamp TEXT, reason TEXT DEFAULT '',
            net_fp TEXT DEFAULT NULL, speed_mbps REAL,
            UNIQUE(location, city, country, protocol, port)
        )
        """
    )
    conn.execute(
        "INSERT INTO tests (location, city, country, protocol, port, status, duration, net_fp) "
        "VALUES ('Castle', 'Frankfurt', 'Germany', 'stealth', 443, 'SUCCESS', 2.0, NULL)"
    )
    conn.commit()
    conn.close()

    db = DatabaseManager(db_path, tmp_path / "reports")
    try:
        busy_ms = db.cursor.execute("PRAGMA busy_timeout").fetchone()[0]
        assert int(busy_ms) == 5000
        rows = db.fetch_all_results()
        assert len(rows) == 1
        raw_fp = db.cursor.execute("SELECT net_fp FROM tests").fetchone()[0]
        assert raw_fp == ""
    finally:
        db.close()


def test_installer_art_license():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    art_src = (root / "tools" / "gen_installer_art.py").read_text(encoding="utf-8")
    assert "MIT License" not in art_src
    assert "AGPL-3.0-or-later" in art_src


def test_download_and_verify_release_asset_fail_closed(tmp_path, monkeypatch):
    import hashlib
    import tempfile

    from tunnelscout.core.updater import download_and_verify_release_asset

    payload = b"tunnelscout-release-binary"
    good_sha = hashlib.sha256(payload).hexdigest()
    bad_sha = "0" * 64
    created_dirs: list[str] = []
    real_mkdtemp = tempfile.mkdtemp

    def spy_mkdtemp(prefix="tmp"):
        d = real_mkdtemp(prefix=prefix, dir=str(tmp_path))
        created_dirs.append(d)
        return d

    monkeypatch.setattr(tempfile, "mkdtemp", spy_mkdtemp)

    # 1. Missing sums_url fails closed before creating temp dir or downloading
    called = []
    ok, dest, reason = download_and_verify_release_asset(
        "TunnelScout.exe",
        "https://example/TunnelScout.exe",
        None,
        fetcher=lambda u, _t: (called.append(u), payload)[1],
    )
    assert (ok, dest, reason) == (False, None, "missing checksums")
    assert called == []
    assert created_dirs == []

    # 2. Failed SHA256SUMS download fails closed and cleans up temp dir
    def fetch_sums_fail(url, _t):
        if "SHA256SUMS" in url:
            raise OSError("network down")
        return payload

    ok, dest, reason = download_and_verify_release_asset(
        "TunnelScout.exe",
        "https://example/TunnelScout.exe",
        "https://example/SHA256SUMS.txt",
        fetcher=fetch_sums_fail,
    )
    assert (ok, dest, reason) == (False, None, "checksums download failed")
    assert not os.path.exists(created_dirs[-1])

    # 3. Missing asset entry in SHA256SUMS fails closed and cleans up temp dir
    def fetch_sums_missing_entry(url, _t):
        if "SHA256SUMS" in url:
            return f"{good_sha}  OtherFile.exe\n".encode("utf-8")
        return payload

    ok, dest, reason = download_and_verify_release_asset(
        "TunnelScout.exe",
        "https://example/TunnelScout.exe",
        "https://example/SHA256SUMS.txt",
        fetcher=fetch_sums_missing_entry,
    )
    assert (ok, dest, reason) == (False, None, "missing checksum entry")
    assert not os.path.exists(created_dirs[-1])

    # 4. Checksum mismatch fails closed and cleans up temp dir
    def fetch_sums_bad(url, _t):
        if "SHA256SUMS" in url:
            return f"{bad_sha}  TunnelScout.exe\n".encode("utf-8")
        return payload

    ok, dest, reason = download_and_verify_release_asset(
        "TunnelScout.exe",
        "https://example/TunnelScout.exe",
        "https://example/SHA256SUMS.txt",
        fetcher=fetch_sums_bad,
    )
    assert (ok, dest, reason) == (False, None, "checksum mismatch")
    assert not os.path.exists(created_dirs[-1])

    # 5. Valid checksum succeeds, sanitizes basename, removes SHA256SUMS.txt
    verifying_seen = []

    def fetch_ok(url, _t):
        if "SHA256SUMS" in url:
            return f"{good_sha}  TunnelScout.exe\n".encode("utf-8")
        return payload

    ok, dest, reason = download_and_verify_release_asset(
        "../../TunnelScout.exe",
        "https://example/TunnelScout.exe",
        "https://example/SHA256SUMS.txt",
        on_verifying=lambda: verifying_seen.append(True),
        fetcher=fetch_ok,
    )
    assert ok is True and reason == "" and dest is not None
    assert dest.name == "TunnelScout.exe"
    assert dest.parent == tmp_path / os.path.basename(created_dirs[-1])
    assert dest.read_bytes() == payload
    assert not (dest.parent / "SHA256SUMS.txt").exists()
    assert verifying_seen == [True]


def test_fetch_isp_if_vpn_disconnected_before_and_after_guards():
    from tunnelscout.core.network import fetch_isp_if_vpn_disconnected, is_vpn_active_or_transitioning

    assert is_vpn_active_or_transitioning("") is True
    assert is_vpn_active_or_transitioning("Connection: Connected to Paris - Seine") is True
    assert is_vpn_active_or_transitioning("Connection: Connecting to Paris - Seine") is True
    assert is_vpn_active_or_transitioning("Connection: Disconnecting") is True
    assert is_vpn_active_or_transitioning("Connection: Connected to Paris - Seine (checking the connection)") is True
    assert is_vpn_active_or_transitioning("Connection: Disconnected") is False

    # 1. Before-check: VPN already active -> never queries HTTP
    fetch_calls = []
    res = fetch_isp_if_vpn_disconnected(
        lambda: "Connection: Connected to Paris - Seine",
        fetch_fn=lambda _t: (fetch_calls.append(True), {"country": "France", "city": "Paris", "isp": "VPN", "asn": "AS1"})[1],
    )
    assert res is None
    assert fetch_calls == []

    # 2. Before-check: runner busy -> never queries HTTP
    res_busy = fetch_isp_if_vpn_disconnected(
        lambda: "Connection: Disconnected",
        is_busy_fn=lambda: True,
        fetch_fn=lambda _t: (fetch_calls.append(True), {"country": "France", "city": "Paris", "isp": "VPN", "asn": "AS1"})[1],
    )
    assert res_busy is None
    assert fetch_calls == []

    # 3. After-check race: starts Disconnected, transitions to Connecting during fetch -> discarded
    statuses = iter(["Connection: Disconnected", "Connection: Connecting to Paris - Seine"])
    res_race = fetch_isp_if_vpn_disconnected(
        lambda: next(statuses),
        fetch_fn=lambda _t: {"country": "France", "city": "Paris", "isp": "FakeVPN", "asn": "AS999"},
    )
    assert res_race is None

    # 4. Clean Disconnected before AND after -> accepted with ASN
    statuses_ok = iter(["Connection: Disconnected", "Connection: Disconnected"])
    res_ok = fetch_isp_if_vpn_disconnected(
        lambda: next(statuses_ok),
        fetch_fn=lambda _t: {"country": "Iran", "city": "Tehran", "isp": "Irancell", "asn": "AS44244"},
    )
    assert res_ok == {"country": "Iran", "city": "Tehran", "isp": "Irancell", "asn": "AS44244"}




