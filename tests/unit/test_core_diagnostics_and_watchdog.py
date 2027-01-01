"""Unit tests for Smart Rank, Quick Find with ISP advisory, Smart Probe, and 4-stage Watchdog."""

from __future__ import annotations

import random

from tunnelscout.core import diagnostics as diag
from tunnelscout.core.watchdog import TunnelWatchdog


def test_smart_rank_prefers_fast_healthy_over_crawly_or_unmeasured():
    rows = [
        {"city": "Crawly", "node": "a", "country": "DE", "proto": "tcp", "port": 443, "status": "SUCCESS", "ping": 90, "loss": 0, "speed_mbps": 0.2},
        {"city": "Untested", "node": "b", "country": "DE", "proto": "udp", "port": 53, "status": "SUCCESS", "ping": 100, "loss": 0, "speed_mbps": None},
        {"city": "Healthy", "node": "c", "country": "NL", "proto": "stealth", "port": 443, "status": "SUCCESS", "ping": 180, "loss": 0, "speed_mbps": 6.5},
    ]
    ranked = diag.rank_best_routes(rows)
    assert [r["city"] for r in ranked] == ["Healthy", "Untested", "Crawly"]


def test_quick_probe_combos_boosts_advisory_combos_without_dropping_client_offered():
    offered = [("wireguard", 443), ("stealth", 443), ("udp", 53), ("wstunnel", 443), ("tcp", 443)]
    advised = [("stealth", 443), ("wireguard", 9999)]  # 9999 not offered by client
    combos = diag.quick_probe_combos(offered, advisory_combos=advised)
    assert combos[0] == ("stealth", 443)
    assert ("wireguard", 9999) not in combos
    assert ("wstunnel", 443) in combos


def test_build_diagonal_quick_routes_uses_history_first():
    locs = [
        {"city": "Frankfurt", "location": "Castle", "country": "Germany", "is_free": True},
        {"city": "Miami", "location": "Vice", "country": "US East", "is_free": False},
    ]
    hist = [{"city": "Miami", "node": "Vice", "country": "US East", "proto": "stealth", "port": 443, "is_free": False}]
    routes = diag.build_diagonal_quick_routes(
        locs, locs, [("udp", 53), ("stealth", 443)], max_routes=6, rng=random.Random(1), mix_tiers=True, history_routes=hist
    )
    assert routes[0]["city"] == "Miami" and routes[0]["proto"] == "stealth"
    assert len(routes) == 6


def test_watchdog_4_stage_ladder_and_manual_disconnect():
    clock_now = [100.0]
    switched = []
    events = []
    status_mode = ["ok"]
    net_up = [True]

    candidates = [
        {"city": "Detroit", "node": "Coney", "country": "US East", "proto": "udp", "port": 54783, "ping": 150, "loss": 0, "speed_mbps": 5.0},
        {"city": "Detroit", "node": "Coney", "country": "US East", "proto": "stealth", "port": 443, "ping": 210, "loss": 0, "speed_mbps": 4.0},
        {"city": "Phoenix", "node": "Cactus", "country": "US West", "proto": "wireguard", "port": 443, "ping": 220, "loss": 0, "speed_mbps": 6.0},
        {"city": "Frankfurt", "node": "Castle", "country": "Germany", "proto": "wireguard", "port": 443, "ping": 90, "loss": 0, "speed_mbps": 12.0},
    ]

    wd = TunnelWatchdog(
        check_fn=lambda: False,
        candidates_fn=lambda: candidates,
        on_failover=lambda r: switched.append((r["city"], r["proto"], r["port"])),
        on_event=lambda k, _p: events.append(k),
        status_fn=lambda: status_mode[0],
        net_check_fn=lambda: net_up[0],
        max_failures=2,
        cooldown_sec=20.0,
        allow_country_switch=False,
        clock=lambda: clock_now[0],
    )
    wd.set_current_route(candidates[0])

    # Stage 0: grace
    status_mode[0] = "grace"
    assert wd.run_once() == "grace"
    status_mode[0] = "ok"

    # Stage 1: ISP outage pauses without blacklisting
    net_up[0] = False
    assert wd.run_once() == "degraded"
    assert wd.run_once() == "waiting_for_net"
    net_up[0] = True
    assert wd.run_once() == "failover"

    # Stage 2: retry same route once
    clock_now[0] = 150.0
    assert wd.run_once() == "degraded"
    assert wd.run_once() == "reconnect_same"
    assert switched[-1] == ("Detroit", "udp", 54783)

    # Stage 3: same server other proto -> same nation (US West), never Germany
    clock_now[0] = 200.0
    assert wd.run_once() == "degraded"
    assert wd.run_once() == "failover"
    assert switched[-1] == ("Detroit", "stealth", 443)

    clock_now[0] = 250.0
    assert wd.run_once() == "degraded"
    assert wd.run_once() == "reconnect_same"
    clock_now[0] = 300.0
    assert wd.run_once() == "degraded"
    assert wd.run_once() == "failover"
    assert switched[-1] == ("Phoenix", "wireguard", 443)
    assert all(c != "Frankfurt" for c, *_ in switched)

    # Manual disconnect stops watchdog immediately
    status_mode[0] = "manual_disconnect"
    assert wd.run_once() == "manual_disconnect"
    assert "manual_disconnect" in events


def test_quick_probe_combos_reflect_real_iran_field_data():
    for proven in (("wireguard", 80), ("tcp", 123), ("stealth", 123), ("stealth", 8080)):
        assert proven in diag.QUICK_PROBE_COMBOS
    for dead in (("wireguard", 1194), ("udp", 1194)):
        assert dead not in diag.QUICK_PROBE_COMBOS


def test_pick_probe_locations_prefers_europe_over_north_america():
    locs = [
        {"city": "Montreal", "location": "Expo 67", "country": "Canada East", "continent": "North America", "is_free": True},
        {"city": "Vancouver", "location": "Vansterdam", "country": "Canada West", "continent": "North America", "is_free": True},
        {"city": "Zurich", "location": "Alphorn", "country": "Switzerland", "continent": "Europe", "is_free": True},
        {"city": "Frankfurt", "location": "Castle", "country": "Germany", "continent": "Europe", "is_free": True},
        {"city": "London", "location": "Crumpets", "country": "United Kingdom", "continent": "Europe", "is_free": True},
    ]
    picked = diag.pick_probe_locations(locs, locs, max_candidates=3)
    assert [loc["country"] for loc in picked] == ["Germany", "United Kingdom", "Switzerland"]

    import random as _rnd

    picked_rand = diag.pick_probe_locations(locs, locs, max_candidates=3, randomize=True, rng=_rnd.Random(42))
    assert len(picked_rand) == 3
    assert len({loc["country"] for loc in picked_rand}) == 3
    assert {loc["country"] for loc in picked_rand} == {"Germany", "United Kingdom", "Switzerland"}


def test_telemetry_payload_skips_session_logs_and_slices_offsets(tmp_path):
    log_file = tmp_path / "tunnelscout.log"
    old_chunk = (
        "2026-12-25 05:37:01 [HEADER] [1/5] Los Angeles (US West) via ikev2:500\n"
        "2026-12-25 05:37:04 [SUCCESS] Connected to Los Angeles via ikev2:500 in 3.00s\n"
        "2026-12-25 05:37:06 [INFO] Ping avg 260 ms (min 240 / max 280), loss 0%\n"
    )
    log_file.write_text(old_chunk, encoding="utf-8")
    start_off = log_file.stat().st_size

    # Session ping must never re-upload stale runs from disk
    sess = diag.build_telemetry_payload(
        "TunnelScout",
        "2.0.5",
        log_file,
        event="session",
        isp_info={"country": "Iran", "city": "Tehran", "isp": "TCI", "asn": "AS58224"},
    )
    assert sess["route_yields"] == {}
    assert sess["log_excerpt"] == ""

    # Single-connect block appended after start_off is captured exclusively
    new_chunk = (
        "2026-12-25 20:30:01 [HEADER] Connecting to Vienna — Hofburg (Austria) via wireguard:80\n"
        "2026-12-25 20:30:05 [SUCCESS] Connected to Vienna — Hofburg (Austria) via wireguard:80 in 4.00s\n"
        "2026-12-25 20:30:07 [INFO] Ping avg 145 ms (min 140 / max 150), loss 0%\n"
    )
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(new_chunk)

    run_p = diag.build_telemetry_payload(
        "TunnelScout",
        "2.0.5",
        log_file,
        event="quick_find",
        isp_info={"country": "Iran", "city": "Tehran", "isp": "MCI", "asn": "AS197207"},
        log_start_offset=start_off,
    )
    assert list(run_p["route_yields"].keys()) == ["wireguard:80"]
    assert run_p["route_yields"]["wireguard:80"] == {"tried": 1, "connected": 1, "ok": 1}
    assert "Los Angeles" not in run_p["log_excerpt"]
    assert "Vienna — Hofburg" in run_p["log_excerpt"]

    # If file rotated smaller than offset, fall back cleanly to reading from start
    rot_p = diag.build_telemetry_payload(
        "TunnelScout",
        "2.0.5",
        log_file,
        event="run_finished",
        log_start_offset=start_off + 999999,
    )
    assert "ikev2:500" in rot_p["route_yields"]
    assert "wireguard:80" in rot_p["route_yields"]
