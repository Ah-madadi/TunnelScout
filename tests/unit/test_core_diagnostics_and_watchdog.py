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
