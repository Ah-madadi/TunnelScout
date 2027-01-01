"""Protocol probing, failure diagnosis, Smart Rank, and sanitized reporting for TunnelScout v2."""

from __future__ import annotations

import collections
import json
import os
import platform
import random
import re
import sys
from typing import Any

from tunnelscout.constants import DEFAULT_CLIENT_LOG

PROBE_ORDER: list[tuple[str, int]] = [
    ("wstunnel", 443),
    ("wireguard", 80),
    ("ikev2", 500),
    ("stealth", 443),
    ("stealth", 8443),
    ("tcp", 123),
    ("wireguard", 123),
    ("stealth", 123),
    ("stealth", 8080),
    ("stealth", 80),
    ("udp", 53),
    ("tcp", 443),
    ("wireguard", 443),
    ("udp", 80),
    ("udp", 123),
    ("udp", 443),
    ("stealth", 587),
    ("stealth", 3306),
    ("stealth", 22),
    ("stealth", 143),
    ("stealth", 21),
    ("stealth", 54783),
    ("wireguard", 53),
    ("wireguard", 65142),
    ("tcp", 587),
    ("tcp", 8080),
    ("tcp", 80),
    ("udp", 54783),
    ("tcp", 54783),
    ("tcp", 21),
    ("tcp", 22),
    ("tcp", 143),
    ("tcp", 3306),
    ("wireguard", 1194),
    ("udp", 1194),
    ("tcp", 1194),
]

_PROBE_RANK = {combo: i for i, combo in enumerate(PROBE_ORDER)}

QUICK_PROBE_COMBOS: tuple[tuple[str, int], ...] = (
    ("wstunnel", 443),
    ("wireguard", 80),
    ("ikev2", 500),
    ("stealth", 443),
    ("tcp", 123),
    ("stealth", 8443),
    ("udp", 53),
    ("wireguard", 123),
    ("stealth", 123),
    ("tcp", 443),
    ("stealth", 8080),
    ("udp", 80),
    ("wireguard", 443),
    ("stealth", 80),
    ("udp", 443),
    ("stealth", 587),
)


def quick_probe_combos(
    available: list[tuple[str, int]],
    advisory_combos: list[tuple[str, int]] | None = None,
) -> list[tuple[str, int]]:
    """Return quick-probe combos offered by the client, boosted by ISP advisory order if present."""
    offered = {(str(p), int(port)) for p, port in available}
    base = [c for c in QUICK_PROBE_COMBOS if c in offered]
    if not advisory_combos:
        return base
    # Lead with proven ISP advisory combos that are offered, then fill with diverse base combos.
    seen: set[tuple[str, int]] = set()
    ordered: list[tuple[str, int]] = []
    for proto, port in advisory_combos:
        pair = (str(proto).lower(), int(port))
        if pair in offered and pair not in seen:
            seen.add(pair)
            ordered.append(pair)
    for pair in base:
        if pair not in seen:
            seen.add(pair)
            ordered.append(pair)
    return ordered


def order_protocol_combos(combos: list[tuple[str, int]]) -> list[tuple[str, int]]:
    seen: list[tuple[str, int]] = []
    seen_set: set[tuple[str, int]] = set()
    for proto, port in combos:
        item = (str(proto), int(port))
        if item not in seen_set:
            seen_set.add(item)
            seen.append(item)
    return sorted(seen, key=lambda c: (_PROBE_RANK.get(c, len(PROBE_ORDER)), c[0], c[1]))


def build_diagonal_quick_routes(
    scope_locs: list[dict[str, Any]],
    all_locs: list[dict[str, Any]],
    combos: list[tuple[str, int]],
    max_routes: int = 48,
    rng: random.Random | None = None,
    mix_tiers: bool = False,
    history_routes: list[dict[str, Any]] | None = None,
    history_limit: int = 6,
) -> list[dict[str, Any]]:
    """Interleave servers and protocol:port pairs so consecutive attempts vary BOTH."""
    rng_obj = rng or random
    pool = list(scope_locs or all_locs or [])
    if not pool or not combos:
        return []

    rest: list[dict[str, Any]] = []
    if scope_locs and all_locs:
        def _key(loc: dict[str, Any]) -> tuple[str, str, str]:
            return (loc.get("country", ""), loc.get("city", ""), loc.get("location", ""))

        scoped = {_key(loc) for loc in scope_locs}
        rest = [loc for loc in all_locs if _key(loc) not in scoped]

    def diverse_first(tier: list[dict[str, Any]]) -> list[dict[str, Any]]:
        rng_obj.shuffle(tier)
        seen: set[str] = set()
        first: list[dict[str, Any]] = []
        remainder: list[dict[str, Any]] = []
        for loc in tier:
            country = loc.get("country", "")
            (remainder if country in seen else first).append(loc)
            seen.add(country)
        return first + remainder

    lead = list(pool)
    if mix_tiers:
        free = diverse_first([loc for loc in lead if loc.get("is_free")])
        paid = diverse_first([loc for loc in lead if not loc.get("is_free")])
        ordered: list[dict[str, Any]] = []
        while free or paid:
            if free:
                ordered.append(free.pop(0))
            if paid:
                ordered.append(paid.pop(0))
    else:
        ordered = (
            diverse_first([loc for loc in lead if loc.get("is_free")])
            + diverse_first([loc for loc in lead if not loc.get("is_free")])
        )

    if rest:
        ordered += (
            diverse_first([loc for loc in rest if loc.get("is_free")])
            + diverse_first([loc for loc in rest if not loc.get("is_free")])
        )

    routes: list[dict[str, Any]] = []
    hist_keys: set[tuple[str, str, int, str]] = set()

    def _route(city: str, node: str, country: str, proto: str, port: int, is_free: bool) -> dict[str, Any]:
        return {
            "city": city,
            "node": node,
            "country": country,
            "proto": proto,
            "port": int(port),
            "is_free": bool(is_free),
        }

    for r in (history_routes or [])[: max(0, history_limit)]:
        key = (r.get("city", ""), r.get("node", ""), int(r.get("port") or 0), r.get("proto", ""))
        if key in hist_keys:
            continue
        hist_keys.add(key)
        routes.append(
            _route(
                r.get("city", ""),
                r.get("node", ""),
                r.get("country", ""),
                r.get("proto", ""),
                int(r.get("port") or 0),
                bool(r.get("is_free", False)),
            )
        )

    combo_list = list(combos)
    cycle = max(1, len(ordered) * len(combo_list))
    step = 0
    skipped_in_a_row = 0
    while len(routes) < max_routes and combo_list:
        loc = ordered[step % len(ordered)]
        proto, port = combo_list[step % len(combo_list)]
        key = (loc["city"], loc.get("location", ""), int(port), proto)
        if key in hist_keys and skipped_in_a_row < cycle:
            skipped_in_a_row += 1
        else:
            routes.append(
                _route(
                    loc["city"],
                    loc.get("location", ""),
                    loc["country"],
                    proto,
                    port,
                    bool(loc.get("is_free")),
                )
            )
            skipped_in_a_row = 0
        step += 1
        if step > max_routes * 4:
            break
    return routes[:max_routes]


_PRO_LOCATION = re.compile(r"\(Pro\)\s*$")


def detect_free_account_from_locations_cli(output: str) -> bool | None:
    """True when Free, False when Pro, None when the output says nothing."""
    if not output or not output.strip():
        return None
    server_lines = [ln for ln in output.splitlines() if ln.strip()]
    if not server_lines:
        return None
    if any(_PRO_LOCATION.search(ln) for ln in server_lines):
        return True
    if len(server_lines) >= 10:
        return False
    return None


TUNNEL_MODULES = frozenset({"openvpn", "wireguard", "ikev2", "wstunnel", "stunnel", "connection"})


def _is_tunnel_module(mod: str) -> bool:
    return mod in TUNNEL_MODULES or mod.startswith("conn_")


FAILURE_SIGNALS = (
    (re.compile(r"verifyOpenVpnPeer:\s*could not find owner PID", re.I), "engine_error"),
    (re.compile(r"wstunnel process error", re.I), "engine_error"),
    (re.compile(r"Location does not exist|is disabled", re.I), "server_unavailable"),
    (re.compile(r"auth[_ ]failed|authentication failed", re.I), "auth_failed"),
    (re.compile(r"Could not contact DNS servers|Timeout while contacting DNS", re.I), "dns_timeout"),
    (re.compile(r"network interference detected", re.I), "network_interference"),
    (re.compile(r"Handshake did not complete", re.I), "handshake_blocked"),
    (
        re.compile(r"TLS Error: unknown opcode received|Error on handshake: remote error: tls:", re.I),
        "handshake_blocked",
    ),
    (re.compile(r"Connection reset, restarting", re.I), "tunnel_reset"),
    (re.compile(r"Connection timed out", re.I), "connect_timeout"),
)

_CLIENT_MOD = re.compile(r'"mod"\s*:\s*"([^"]+)"')


def _client_log_message(line: str) -> str | None:
    stripped = line.strip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            mod = obj.get("mod") or ""
            if mod and not _is_tunnel_module(mod):
                return None
            for key in ("msg", "message", "text"):
                msg = obj.get(key)
                if isinstance(msg, str):
                    return msg
            return ""
        mod_match = _CLIENT_MOD.search(line)
        if mod_match and not _is_tunnel_module(mod_match.group(1)):
            return None
    return line


_LOG_LINE = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\s+\[(\w+)\]\s+(.*)")
_LOG_HEADER = re.compile(r"\[(\d+)/\d+\]\s+(.*?)\s+via\s+(\S+)")
_LOG_CONNECT_HEADER = re.compile(r"^Connecting to\s+(.+?)\s+via\s+(\S+)\s*$")
_LOG_PING = re.compile(r"Ping avg (\d+) ms")


def narrow_plan_from_probe(
    working_combos: list[tuple[str, int]],
    priority_order: list[str],
    all_protocols: dict[str, list[int]],
    preserve_protos: set[str] | frozenset[str] | None = None,
) -> tuple[list[str], dict[str, bool], dict[str, dict[int, bool]]] | None:
    """Compute updated protocol priority, enabled flags, and port selections from probe winners."""
    preserved = set(preserve_protos or ())
    by_proto: dict[str, set[int]] = collections.defaultdict(set)
    first_seen_order: list[str] = []
    for proto, port in working_combos:
        if proto not in all_protocols:
            continue
        if proto not in by_proto:
            first_seen_order.append(proto)
        by_proto[proto].add(int(port))

    if not by_proto and not preserved:
        return None

    kept = [p for p in priority_order if p in preserved and p not in by_proto]
    new_order = list(first_seen_order) + kept + [p for p in priority_order if p not in by_proto and p not in kept]

    enabled_protos = {p: (p in by_proto or p in preserved) for p in all_protocols}
    enabled_ports: dict[str, dict[int, bool]] = {}
    for proto, ports in all_protocols.items():
        if proto in preserved:
            enabled_ports[proto] = {int(port): True for port in ports}
        else:
            enabled_ports[proto] = {int(port): (int(port) in by_proto.get(proto, set())) for port in ports}
    return new_order, enabled_protos, enabled_ports


_PREFERRED_PROBE_COUNTRIES: tuple[str, ...] = (
    "Germany",
    "United Kingdom",
    "Switzerland",
    "Netherlands",
    "Austria",
    "Turkey",
    "France",
    "Romania",
    "Norway",
    "Sweden",
    "Poland",
    "Italy",
    "Spain",
    "US East",
    "Canada East",
    "US Central",
)
_PREFERRED_PROBE_RANK = {name: i for i, name in enumerate(_PREFERRED_PROBE_COUNTRIES)}


def _probe_loc_sort_key(loc: dict[str, Any]) -> tuple[int, int]:
    country = str(loc.get("country", ""))
    if country in _PREFERRED_PROBE_RANK:
        return (0, _PREFERRED_PROBE_RANK[country])
    cont = str(loc.get("continent", ""))
    if cont == "Europe":
        cont_rank = 0
    elif cont in ("Asia", "Middle East"):
        cont_rank = 1
    elif cont == "North America" and "West" not in country:
        cont_rank = 2
    else:
        cont_rank = 3
    return (1, cont_rank)


def pick_probe_locations(
    scope_locs: list[dict[str, Any]],
    all_locs: list[dict[str, Any]],
    max_candidates: int = 3,
    *,
    randomize: bool = False,
    rng: random.Random | None = None,
) -> list[dict[str, Any]]:
    pool = list(scope_locs or all_locs or [])
    if not pool:
        return []
    free_pool = sorted((loc for loc in pool if loc.get("is_free")), key=_probe_loc_sort_key)
    paid_pool = sorted((loc for loc in pool if not loc.get("is_free")), key=_probe_loc_sort_key)

    if randomize:
        rng_obj = rng or random
        # Shuffle within each tier's top European/preferred hubs so users don't all hammer Frankfurt first.
        def _shuffle_preferred(tier: list[dict[str, Any]]) -> list[dict[str, Any]]:
            top = [loc for loc in tier if _probe_loc_sort_key(loc) < (0, 10)]
            rest = [loc for loc in tier if _probe_loc_sort_key(loc) >= (0, 10)]
            rng_obj.shuffle(top)
            return top + rest

        free_pool = _shuffle_preferred(free_pool)
        paid_pool = _shuffle_preferred(paid_pool)

    picked: list[dict[str, Any]] = []
    seen_countries: set[str] = set()
    for tier in (free_pool, paid_pool):
        for loc in tier:
            country = loc.get("country", "")
            if country not in seen_countries:
                seen_countries.add(country)
                picked.append(loc)
                if len(picked) >= max_candidates:
                    return picked
        for loc in tier:
            if loc not in picked:
                picked.append(loc)
                if len(picked) >= max_candidates:
                    return picked
    return picked


def client_log_offset(path: str | None = None) -> tuple[int, int]:
    target = DEFAULT_CLIENT_LOG if path is None else path
    if not target:
        return (0, 0)
    try:
        st = os.stat(target)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, 0)


def read_client_log_since(offset: tuple[int, int] | int, path: str | None = None, max_bytes: int = 262144) -> str:
    target = DEFAULT_CLIENT_LOG if path is None else path
    if not target:
        return ""
    try:
        st = os.stat(target)
        size = st.st_size
    except OSError:
        return ""
    prev_size = offset[1] if isinstance(offset, tuple) else int(offset or 0)
    prev_mtime = offset[0] if isinstance(offset, tuple) else None
    if size == prev_size and (prev_mtime is None or st.st_mtime_ns == prev_mtime):
        return ""
    rotated = size < prev_size or (prev_mtime is not None and size == prev_size and st.st_mtime_ns != prev_mtime)
    start = 0 if rotated else prev_size
    if size - start > max_bytes:
        start = size - max_bytes
    try:
        with open(target, "rb") as f:
            f.seek(start)
            return f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def classify_failure(client_log_text: str = "", status: str = "", err_msg: str = "") -> str:
    if err_msg and "instead of" in err_msg.lower():
        return "wrong_server"
    if client_log_text:
        for line in reversed(client_log_text.splitlines()):
            msg = _client_log_message(line)
            if msg is None:
                continue
            for pattern, reason in FAILURE_SIGNALS:
                if pattern.search(msg):
                    return reason
    if status == "DROPPED":
        return "tunnel_dropped"
    if status == "CLI_STUCK":
        return "engine_error"
    if status == "INVALID_LOC":
        return "server_unavailable"
    return ""


def route_health(loss: float | None) -> int:
    val = loss or 0.0
    return 0 if val <= 15 else (1 if val <= 35 else 2)


def route_score(ping: float | None, loss: float | None, speed_mbps: float | None = None) -> float:
    bw_pen = (120.0 / max(speed_mbps, 0.25)) if speed_mbps is not None else 0.0
    return (ping or 0.0) + (loss or 0.0) * 10.0 + bw_pen


def _speed_tier(speed_mbps: float | None) -> int:
    """Tier 0 = proven fast (>= 0.5 Mbps), 1 = unmeasured (None), 2 = crawling (< 0.5 Mbps)."""
    if speed_mbps is None:
        return 1
    return 2 if speed_mbps < 0.5 else 0


def route_rank_key(r: dict[str, Any]) -> tuple[Any, ...]:
    """Canonical Smart Rank key shared by Best routes, Results, Starred, Connect Best, and Switch faster."""
    loss = r.get("loss")
    ping = r.get("ping")
    spd = r.get("speed_mbps")
    health = route_health(loss)
    speed_tier = _speed_tier(spd)
    unusable = 1 if (health > 1 or speed_tier == 2) else 0
    return (
        unusable,
        speed_tier,
        health,
        route_score(ping, loss, speed_mbps=spd),
        -(spd or 0.0),
        loss or 0.0,
        ping if ping is not None else float("inf"),
        r.get("duration") or 0.0,
    )


def smart_rank_results(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order Results rows by Smart Rank on successes with ping, then no-ping successes, then DROPPED/FAILURE newest-first."""
    ok_ping = [r for r in rows if r.get("status") == "SUCCESS" and r.get("ping") is not None]
    ok_noping = [r for r in rows if r.get("status") == "SUCCESS" and r.get("ping") is None]
    other = [r for r in rows if r.get("status") != "SUCCESS"]
    ok_ping.sort(key=lambda r: (route_rank_key(r), str(r.get("city", "")).lower(), str(r.get("node", "")).lower()))
    ok_noping.sort(key=lambda r: (float(r.get("duration") or 0.0), str(r.get("city", "")).lower()))
    other.reverse()
    other.sort(key=lambda r: 0 if r.get("status") == "DROPPED" else 1)
    return ok_ping + ok_noping + other


def cycle_multi_sort(specs: list[tuple[str, bool]], col_key: str, shift: bool = False) -> list[tuple[str, bool]]:
    """Update ordered `(col_key, desc)` sort specs.

    Plain click replaces with a 3-state single-column cycle (`Speed` opens desc, others asc, 3rd click resets).
    Shift+Click appends a tie-breaker or toggles/removes an existing tie-breaker cleanly.
    """
    cur = list(specs or ())
    default_desc = col_key == "speed"
    if not shift:
        if len(cur) > 1 or not cur or cur[0][0] != col_key:
            return [(col_key, default_desc)]
        if cur[0][1] == default_desc:
            return [(col_key, not default_desc)]
        return []
    for idx, (k, desc) in enumerate(cur):
        if k == col_key:
            if desc == default_desc:
                cur[idx] = (k, not default_desc)
            else:
                cur.pop(idx)
            return cur
    cur.append((col_key, default_desc))
    return cur


def apply_multi_sort(
    rows: list[dict[str, Any]],
    specs: list[tuple[str, bool]],
    has_val_fn,
    key_fn,
) -> list[dict[str, Any]]:
    """Apply stable multi-column Python Timsort keeping missing values strictly at the bottom."""
    out = list(rows)
    for col, desc in reversed(specs):
        present = [r for r in out if has_val_fn(col, r)]
        missing = [r for r in out if not has_val_fn(col, r)]
        present.sort(key=lambda r, c=col: key_fn(c, r), reverse=desc)
        out = present + missing
    return out


def smart_rank_starred(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order Starred rows by Smart Rank on tested successes, keeping no-ping, failed, and untested below."""
    ok_ping = [r for r in rows if r.get("status") == "SUCCESS" and r.get("ping") is not None]
    ok_noping = [r for r in rows if r.get("status") == "SUCCESS" and r.get("ping") is None]
    failed = [r for r in rows if r.get("status") and r.get("status") != "SUCCESS"]
    untested = [r for r in rows if not r.get("status")]
    ok_ping.sort(key=lambda r: (route_rank_key(r), str(r.get("city", "")).lower(), str(r.get("node", "")).lower()))
    return ok_ping + ok_noping + failed + untested


def rank_best_routes(results: list[dict[str, Any]], per_country: bool = False) -> list[dict[str, Any]]:
    rows = [r for r in results if r.get("status") == "SUCCESS" and r.get("ping") is not None]
    rows.sort(key=route_rank_key)
    if not per_country:
        return rows
    out: list[dict[str, Any]] = []
    seen_countries: set[str] = set()
    for r in rows:
        country = r.get("country", "")
        if country not in seen_countries:
            seen_countries.add(country)
            out.append(r)
    return out


def rank_history_for_quick_find(
    results: list[dict[str, Any]],
    starred: list[dict[str, Any]],
    locations: list[dict[str, Any]],
    history_limit: int = 6,
    current_net_fp: str = "",
) -> list[dict[str, Any]]:
    by_key = {(loc.get("city", ""), loc.get("location", "")): loc for loc in locations or []}

    def r_key(row: dict[str, Any]) -> tuple[str, str, str, int]:
        return (row.get("city", ""), row.get("node", ""), row.get("proto", ""), int(row.get("port") or 0))

    def usable(row: dict[str, Any]) -> bool:
        return row.get("status") == "SUCCESS" and bool(row.get("proto")) and bool(row.get("port"))

    proven: dict[tuple[str, str, str, int], dict[str, Any]] = {}
    for row in starred or []:
        if usable(row):
            proven[r_key(row)] = row
    for row in results or []:
        if usable(row):
            proven[r_key(row)] = row

    ranked: list[dict[str, Any]] = []
    for row in rank_best_routes(list(proven.values())):
        loc = by_key.get((row.get("city", ""), row.get("node", "")))
        if loc is not None:
            ranked.append(
                {
                    "city": loc.get("city", ""),
                    "node": loc.get("location", ""),
                    "country": loc.get("country", ""),
                    "proto": row.get("proto", ""),
                    "port": int(row.get("port") or 0),
                    "is_free": bool(loc.get("is_free")),
                    "_same_net": bool(current_net_fp and row.get("net_fp") == current_net_fp),
                }
            )

    if current_net_fp:
        ranked.sort(key=lambda r: (not r.get("_same_net", False),))

    diverse: list[dict[str, Any]] = []
    rest: list[dict[str, Any]] = []
    countries: set[str] = set()
    for r in ranked:
        r.pop("_same_net", None)
        if r["country"] not in countries:
            countries.add(r["country"])
            diverse.append(r)
        else:
            rest.append(r)
    return (diverse + rest)[: max(0, history_limit)]


def summarise_log_text(log_text: str) -> dict[str, dict[str, int]]:
    blocks: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for line in log_text.splitlines():
        m = _LOG_LINE.match(line)
        if not m:
            continue
        kind, msg = m.group(1), m.group(2)
        h = _LOG_HEADER.search(msg)
        hc = _LOG_CONNECT_HEADER.search(msg) if (not h and kind == "HEADER") else None
        if h or hc:
            if cur:
                blocks.append(cur)
            route = h.group(3) if h else hc.group(2)
            cur = {"route": route, "connected": False, "ping": None, "dropped": False}
            continue
        if not cur:
            continue
        if "Connected in" in msg or (kind == "SUCCESS" and "Connected to" in msg):
            cur["connected"] = True
        p = _LOG_PING.search(msg)
        if p:
            cur["ping"] = int(p.group(1))
        if "Tunnel carried no traffic" in msg or "tunnel dropped" in msg:
            cur["dropped"] = True
    if cur:
        blocks.append(cur)

    agg: dict[str, dict[str, int]] = collections.defaultdict(lambda: {"tried": 0, "connected": 0, "ok": 0})
    for b in blocks:
        ok = bool(b["connected"] and b["ping"] is not None and not b["dropped"])
        entry = agg[b["route"]]
        entry["tried"] += 1
        entry["connected"] += 1 if b["connected"] else 0
        entry["ok"] += 1 if ok else 0
    return dict(sorted(agg.items(), key=lambda kv: (-kv[1]["ok"], -kv[1]["tried"], kv[0])))


_WIN_USER_PATH_RE = re.compile(r"([A-Za-z]:\\Users\\)[^\\\r\n/:*?\"<>|]+")
_WIN_USER_SLASH_RE = re.compile(r"([A-Za-z]:/Users/)[^/\r\n/:*?\"<>|]+")
_POSIX_USER_PATH_RE = re.compile(r"(/(?:Users|home)/)[^/\r\n\s]+")


def sanitize_report_text(text: Any) -> str:
    if not text:
        return ""
    cleaned = str(text)
    home = os.path.expanduser("~")
    if home and len(home) > 3:
        for variant in (home, home.replace("\\", "/"), home.replace("/", "\\")):
            if variant:
                cleaned = re.sub(re.escape(variant), "<home>", cleaned, flags=re.IGNORECASE)
    cleaned = _WIN_USER_PATH_RE.sub(r"\1<user>", cleaned)
    cleaned = _WIN_USER_SLASH_RE.sub(r"\1<user>", cleaned)
    cleaned = _POSIX_USER_PATH_RE.sub(r"\1<user>", cleaned)
    return cleaned


def build_support_report(app_name: str, app_version: str, log_path: str | os.PathLike[str] | None, tail_lines: int = 150) -> str:
    safe_log_name = sanitize_report_text(os.path.basename(str(log_path).replace("\\", "/"))) if log_path else ""
    lines = [
        f"{app_name} {app_version} Support Report",
        f"OS: {platform.platform()}",
        f"Python: {sys.version.split()[0]}",
        f"Log file: <app>/{safe_log_name}" if safe_log_name else "Log file: (none)",
    ]
    awg = read_active_amneziawg()
    awg_active = awg.get("name") or awg.get("id")
    if awg_active:
        lines.append(f"Active AmneziaWG: {awg_active}")
    lines.append("")

    log_text = ""
    if log_path and os.path.exists(log_path):
        try:
            with open(log_path, encoding="utf-8", errors="replace") as f:
                log_text = f.read()
        except OSError as e:
            lines.append(f"Could not read log file: {sanitize_report_text(e)}")

    agg = summarise_log_text(log_text)
    lines.append("=== Route Yield Summary ===")
    if agg:
        lines.append(f"{'route':18} {'tried':>6} {'conn':>6} {'ok':>5} {'yield':>7}")
        lines.append("-" * 46)
        for route, stats in agg.items():
            pct = (stats["ok"] / stats["tried"] * 100) if stats["tried"] else 0.0
            lines.append(f"{route:18} {stats['tried']:6} {stats['connected']:6} {stats['ok']:5} {pct:6.1f}%")
    else:
        lines.append("No finished test blocks found in log.")
    lines.append("")

    tail = [sanitize_report_text(line) for line in log_text.splitlines()[-tail_lines:]] if log_text else []
    lines.append(f"=== Recent Log ({len(tail)} lines) ===")
    lines.extend(tail)
    return "\n".join(lines) + "\n"


def build_telemetry_payload(
    app_name: str,
    app_version: str,
    log_path: str | os.PathLike[str] | None,
    event: str = "session",
    isp_info: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
    tail_lines: int = 80,
    max_log_chars: int = 8000,
    client_id: str = "",
    log_start_offset: int | None = None,
) -> dict[str, Any]:
    """Build a stripped JSON payload (no local paths, usernames, server names, or raw IP) for telemetry."""
    ev_name = str(event or "session")
    log_text = ""
    if ev_name != "session" and log_path and os.path.exists(log_path):
        try:
            if log_start_offset is not None and log_start_offset > 0:
                size = os.path.getsize(log_path)
                start = log_start_offset if 0 < log_start_offset <= size else 0
                with open(log_path, "rb") as f:
                    f.seek(start)
                    log_text = f.read().decode("utf-8", errors="replace")
            else:
                with open(log_path, encoding="utf-8", errors="replace") as f:
                    log_text = f.read()
        except OSError:
            log_text = ""
    agg = summarise_log_text(log_text)
    tail = [sanitize_report_text(line) for line in log_text.splitlines()[-tail_lines:]] if log_text else []
    excerpt = "\n".join(tail)
    if len(excerpt) > max_log_chars:
        excerpt = excerpt[-max_log_chars:]
    isp = dict(isp_info) if isinstance(isp_info, dict) else {}
    return {
        "app": str(app_name),
        "version": str(app_version),
        "client_id": str(client_id or "").strip(),
        "event": ev_name,
        "os": platform.platform(),
        "country": sanitize_report_text(isp.get("country", "")),
        "city": sanitize_report_text(isp.get("city", "")),
        "isp": sanitize_report_text(isp.get("isp", "")),
        "asn": sanitize_report_text(isp.get("asn", "")),
        "route_yields": {k: dict(v) for k, v in list((agg or {}).items())[:12]},
        "log_excerpt": excerpt,
        "extra": dict(extra) if isinstance(extra, dict) else {},
    }


def parse_cli_status(out: str) -> dict[str, Any]:
    info: dict[str, Any] = {
        "raw": out or "",
        "logged_in": False,
        "connection": "",
        "connected": False,
        "transient": True,
        "disconnecting": False,
        "explicit_disconnected": False,
        "connection_error": False,
        "server": "",
        "protocol": "",
        "ip": "",
        "firewall": None,
        "data_usage": "",
        "internet": "",
    }
    for raw_line in (out or "").splitlines():
        line = raw_line.strip()
        if not line or line.lower().startswith("spdlog init failed:"):
            continue
        if ":" not in line:
            continue
        key, val = [part.strip() for part in line.split(":", 1)]
        kl = key.lower()
        vl = val.lower()
        if kl == "login":
            info["logged_in"] = ("logged in" in vl) and ("not logged in" not in vl)
        elif kl in ("connection", "connect state", "status"):
            info["connection"] = val
            info["connected"] = False
            is_disc = "disconnected" in vl
            is_disconnecting = "disconnecting" in vl
            is_err = vl == "error" or vl.startswith("error ")
            is_trans = (
                "connecting" in vl
                or "checking the connection" in vl
                or "reconnecting" in vl
            )
            info["disconnecting"] = is_disconnecting
            info["connection_error"] = is_err
            info["explicit_disconnected"] = is_disc and not is_trans
            info["transient"] = is_trans
            if (
                not is_disc
                and not is_trans
                and "network interference" not in vl
                and "connected" in vl
            ):
                info["connected"] = True
            if vl.startswith("connected to "):
                srv = val[len("Connected to ") :]
                for suffix in (" (checking the connection)", " (network interference detected)"):
                    srv = srv.replace(suffix, "")
                info["server"] = srv.strip()
            elif vl.startswith("connecting to ") and not info["server"]:
                srv = val[len("Connecting to ") :]
                info["server"] = srv.strip()
        elif kl == "protocol":
            info["protocol"] = val
        elif kl == "ip":
            info["ip"] = val
        elif kl == "firewall":
            if vl == "on":
                info["firewall"] = True
            elif vl == "off":
                info["firewall"] = False
        elif kl in ("data usage", "data"):
            info["data_usage"] = val
        elif kl == "internet":
            info["internet"] = val
    return info


_AWG_PRESET_LINE = re.compile(r"^[A-Z0-9]+\s+-\s+.+$")
_AWG_CONFIG_ID = re.compile(r"amneziawg_config_id\s+updated\s+to\s*([A-Za-z0-9_-]*)", re.IGNORECASE)
_AWG_SERVICE_START = re.compile(r'Starting\s+Amnezia\s+WireGuardService\s+with\s+config:\s*"([^"]+)"', re.IGNORECASE)


def _raw_client_log_msg(line: str) -> str:
    stripped = (line or "").strip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict):
                return str(obj.get("msg") or "")
        except ValueError:
            pass
    return stripped


def parse_amneziawg_presets(out: str) -> list[str]:
    presets: list[str] = []
    seen: set[str] = set()
    for raw_line in (out or "").splitlines():
        line = raw_line.strip()
        if not line or line.lower().startswith("spdlog init failed:"):
            continue
        if _AWG_PRESET_LINE.match(line) and line not in seen:
            seen.add(line)
            presets.append(line)
    return presets


def parse_active_amneziawg(log_text: str) -> dict[str, str]:
    preset_id = ""
    preset_name = ""
    for line in (log_text or "").splitlines():
        msg = _raw_client_log_msg(line)
        if not msg:
            continue
        m_id = _AWG_CONFIG_ID.search(msg)
        if m_id:
            preset_id = m_id.group(1).strip()
            if not preset_id:
                preset_name = ""
            elif preset_name and not preset_name.upper().startswith(f"{preset_id.upper()} "):
                preset_name = ""
            continue
        m_srv = _AWG_SERVICE_START.search(msg)
        if m_srv:
            preset_name = m_srv.group(1).strip()
            if " - " in preset_name:
                preset_id = preset_name.split(" - ", 1)[0].strip()
    if preset_id and preset_name and not preset_name.upper().startswith(f"{preset_id.upper()} "):
        preset_name = ""
    return {"id": preset_id, "name": preset_name}


def read_active_amneziawg(path: str | None = None, tail_bytes: int = 262144) -> dict[str, str]:
    target = DEFAULT_CLIENT_LOG if path is None else path
    if not target or not os.path.exists(target):
        return {"id": "", "name": ""}
    try:
        size = os.path.getsize(target)
        start = max(0, size - tail_bytes)
        with open(target, "rb") as f:
            f.seek(start)
            text = f.read().decode("utf-8", errors="replace")
    except OSError:
        return {"id": "", "name": ""}
    return parse_active_amneziawg(text)


def saw_manual_disconnect(log_text: str | list[str]) -> bool:
    if not log_text:
        return False
    lines = log_text.splitlines() if isinstance(log_text, str) else log_text
    return any("clickdisconnect(" in _raw_client_log_msg(line).lower() for line in lines)
