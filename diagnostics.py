"""Protocol probing, failure diagnosis, route ranking, and support reporting for TunnelScout."""
import collections
import json
import os
import platform
import random
import re
import subprocess
import sys

# Ordered by real-world survival in filtered networks (TLS/443/8443/8080/587 and common UDP ports
# first; uncommon TCP ports such as 21/22/143/3306 last).
PROBE_ORDER = [
    ("wstunnel", 443),
    ("stealth", 443),
    ("stealth", 8443),
    ("tcp", 443),
    ("tcp", 8080),
    ("tcp", 587),
    ("ikev2", 500),
    ("wireguard", 443),
    ("wireguard", 80),
    ("wireguard", 53),
    ("wireguard", 1194),
    ("wireguard", 123),
    ("wireguard", 65142),
    ("udp", 443),
    ("udp", 80),
    ("udp", 53),
    ("udp", 1194),
    ("udp", 54783),
    ("udp", 123),
    ("stealth", 80),
    ("stealth", 587),
    ("stealth", 8080),
    ("stealth", 22),
    ("tcp", 80),
    ("tcp", 1194),
    ("tcp", 54783),
    ("stealth", 21),
    ("stealth", 123),
    ("stealth", 143),
    ("stealth", 3306),
    ("stealth", 54783),
    ("tcp", 21),
    ("tcp", 22),
    ("tcp", 123),
    ("tcp", 143),
    ("tcp", 3306),
]

_PROBE_RANK = {combo: i for i, combo in enumerate(PROBE_ORDER)}

# Quick Find probes this fixed set instead of a slice of PROBE_ORDER. PROBE_ORDER is sorted by
# yield, and a `[:12]` slice of it never reached udp at all - the fastest protocol on many
# filtered networks. One entry per protocol keeps the probe short while covering every family.
# Ordered so the first six attempts test six DIFFERENT families on six different servers.
# Grouping stealth/udp/wireguard consecutively meant a single blocked family burned the opening.
QUICK_PROBE_COMBOS = (
    ("wstunnel", 443),
    ("udp", 53),
    ("wireguard", 1194),
    ("stealth", 443),
    ("ikev2", 500),
    ("tcp", 443),
    ("udp", 1194),
    ("wireguard", 443),
    ("stealth", 8443),
    ("udp", 443),
    ("wireguard", 53),
    ("stealth", 587),
)


def quick_probe_combos(available):
    """QUICK_PROBE_COMBOS filtered to what the client actually offers, in that order."""
    offered = {(str(p), int(port)) for p, port in available}
    return [c for c in QUICK_PROBE_COMBOS if c in offered]


def build_diagonal_quick_routes(scope_locs, all_locs, combos, max_routes=48, rng=None,
                                mix_tiers=False, history_routes=None, history_limit=6):
    """Interleave servers and protocol:port pairs so consecutive attempts vary BOTH.

    Walking one server through every combo tests the network's reaction to a port, not to a
    server. Walking one combo through every server does the reverse. Changing both each step
    finds a working pair in far fewer attempts, which is the whole point of Quick Find.

    `mix_tiers` decides what the first attempts are spent on. False puts free nodes first, which
    is right when the user asked for free servers. True interleaves Pro and Free: on a Pro
    account, walking 25 crowded free nodes before the first Pro node wastes the opening, which
    is exactly the wrong trade for someone who is paying for the fast ones.

    `history_routes` are routes that have actually carried traffic before, best-first, already
    filtered to servers that still exist. They go to the front: on a network you have used
    before, the tunnel that worked yesterday is a far better opening bet than a diagonal guess,
    and every duplicate is dropped so the budget is not spent twice on one pair. They are
    ordinary route dicts, so a Free account still filters out paid entries downstream.
    """
    rng = rng or random
    pool = list(scope_locs or all_locs or [])
    if not pool or not combos:
        return []

    # A narrow selection the user forgot about used to be repeated for the whole budget: two
    # cities, forty-eight attempts, nothing else ever tried. Scoped nodes lead, then everything
    # else fills in, so the search starts where they pointed it without being trapped there.
    rest = []
    if scope_locs and all_locs:
        def _key(l):
            return (l.get("country", ""), l.get("city", ""), l.get("location", ""))
        scoped = {_key(l) for l in scope_locs}
        rest = [l for l in all_locs if _key(l) not in scoped]

    def diverse_first(tier):
        """Shuffled, but one node per country before any country repeats."""
        rng.shuffle(tier)
        seen, first, rest = set(), [], []
        for loc in tier:
            country = loc.get("country", "")
            (rest if country in seen else first).append(loc)
            seen.add(country)
        return first + rest

    # The scoped nodes lead; the rest of the list fills in after them.
    lead = list(pool)
    tail = list(rest)

    if mix_tiers:
        # Diverse-first alone still puts every distinct country ahead of any repeat, so 25 free
        # nodes in 25 countries all beat the first Pro node. Round-robin the two tiers instead,
        # so the opening attempts alternate between free and paid.
        free = diverse_first([l for l in lead if l.get("is_free")])
        paid = diverse_first([l for l in lead if not l.get("is_free")])
        ordered = []
        while free or paid:
            if free:
                ordered.append(free.pop(0))
            if paid:
                ordered.append(paid.pop(0))
    else:
        ordered = (diverse_first([l for l in lead if l.get("is_free")])
                   + diverse_first([l for l in lead if not l.get("is_free")]))

    if tail:
        # Widen once the scope is used up, still spread across countries.
        ordered += (diverse_first([l for l in tail if l.get("is_free")])
                    + diverse_first([l for l in tail if not l.get("is_free")]))

    # Routes that worked before come first, then the diagonal fills the rest of the budget.
    # A history route is never repeated by the diagonal - it is already in the list, and paying
    # for the same pair twice wastes an attempt. The diagonal itself is still allowed to repeat
    # when the pool is smaller than the budget, which is what the cap has always meant: a narrow
    # selection yields fewer distinct pairs than max_routes, and the caller asked for max_routes.
    routes = []
    hist_keys = set()

    def _route(city, node, country, proto, port, is_free):
        return {"city": city, "node": node, "country": country, "proto": proto,
                "port": int(port), "is_free": bool(is_free)}

    for r in (history_routes or [])[:max(0, history_limit)]:
        key = (r.get("city", ""), r.get("node", ""), int(r.get("port") or 0), r.get("proto", ""))
        if key in hist_keys:
            continue
        hist_keys.add(key)
        routes.append(_route(r.get("city", ""), r.get("node", ""), r.get("country", ""),
                             r.get("proto", ""), r.get("port", 0), r.get("is_free", False)))

    combo_list = list(combos)
    # The cap is a budget, not a promise of distinct pairs: a narrow pool (one city, one combo) has
    # always repeated to fill it, and callers rely on getting max_routes attempts back. So a repeat
    # is allowed - except of a pair history already supplied. If the pool is so narrow that every
    # pair is in history, there is nothing left to invent, and repeating the history route is the
    # only way to still hand back a usable plan.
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
            routes.append(_route(loc["city"], loc.get("location", ""), loc["country"],
                                 proto, port, loc.get("is_free")))
            skipped_in_a_row = 0
        step += 1
        if step > max_routes * 4:
            break
    return routes[:max_routes]


_PRO_LOCATION = re.compile(r"\(Pro\)\s*$")


def detect_free_account_from_locations_cli(output):
    """True when this account is Free, False when Pro, None when the output says nothing.

    `windscribe-cli locations` appends "(Pro)" to servers the *current account* cannot use, so the
    marker is already account-relative - it is not "this server is a Pro server", it is "you are
    not entitled to it". Zero markers over a real list therefore means the account is Pro.
    """
    if not output or not output.strip():
        return None
    server_lines = [ln for ln in output.splitlines() if ln.strip()]
    if not server_lines:
        return None
    if any(_PRO_LOCATION.search(ln) for ln in server_lines):
        return True
    # No marker at all is only meaningful over a list that actually looks like one.
    if len(server_lines) >= 10:
        return False
    return None



DEFAULT_CLIENT_LOG = os.path.expandvars(r"%LOCALAPPDATA%\Windscribe\Windscribe2\client.log") \
    if platform.system() == "Windows" else ""

# client.log is one JSON object per line. `wsnet` is the client's own API/HTTP/DNS layer: it emits
# "Timeout while contacting DNS" and "Connection timed out" on ordinary background chatter, with no
# route being tested. Only these modules speak for the tunnel itself.
TUNNEL_MODULES = frozenset({"openvpn", "wireguard", "ikev2", "wstunnel", "stunnel", "connection"})


def _is_tunnel_module(mod):
    """True when a client.log `mod` speaks for the tunnel, not the API layer."""
    return mod in TUNNEL_MODULES or mod.startswith("conn_")

FAILURE_SIGNALS = (
    (re.compile(r"verifyOpenVpnPeer:\s*could not find owner PID", re.I), "engine_error"),
    (re.compile(r"wstunnel process error", re.I), "engine_error"),
    (re.compile(r"Location does not exist|is disabled", re.I), "server_unavailable"),
    (re.compile(r"auth[_ ]failed|authentication failed", re.I), "auth_failed"),
    (re.compile(r"Could not contact DNS servers|Timeout while contacting DNS", re.I), "dns_timeout"),
    (re.compile(r"network interference detected", re.I), "network_interference"),
    (re.compile(r"Handshake did not complete", re.I), "handshake_blocked"),
    (re.compile(r"TLS Error: unknown opcode received|Error on handshake: remote error: tls:", re.I),
     "handshake_blocked"),
    (re.compile(r"Connection reset, restarting", re.I), "tunnel_reset"),
    (re.compile(r"Connection timed out", re.I), "connect_timeout"),
)

_CLIENT_MOD = re.compile(r'"mod"\s*:\s*"([^"]+)"')


def _client_log_message(line):
    """The message a client.log line carries, or None when the line cannot speak for the tunnel.

    Windscribe writes JSON objects; anything that is not JSON (older logs, and the plain strings the
    tests feed in) is treated as a tunnel message and matched raw. A JSON line is only trusted when
    its `mod` is a tunnel module: without that filter, wsnet's background DNS/HTTP timeouts labelled
    every failed route, and on a real log 15 of 22 windows with no route test in them got a reason.
    """
    stripped = line.strip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            mod = obj.get("mod") or ""
            # Windscribe also logs per-connection failures under conn_<id> modules, so those
            # are tunnel evidence too; a filter that only knew protocol names dropped them.
            if mod and not _is_tunnel_module(mod):
                return None
            # No `mod` at all: an older/other format. Trust it rather than dropping evidence.
            for key in ("msg", "message", "text"):
                msg = obj.get(key)
                if isinstance(msg, str):
                    return msg
            return ""
        mod = _CLIENT_MOD.search(line)
        if mod and not _is_tunnel_module(mod.group(1)):
            return None
    return line

_LOG_LINE = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\s+\[(\w+)\]\s+(.*)")
_LOG_HEADER = re.compile(r"\[(\d+)/\d+\]\s+(.*?)\s+via\s+(\S+)")
_LOG_PING = re.compile(r"Ping avg (\d+) ms")


def order_protocol_combos(combos):
    """Sorts (proto, port) pairs so high-yield anti-censorship routes come first."""
    seen = []
    seen_set = set()
    for proto, port in combos:
        item = (str(proto), int(port))
        if item not in seen_set:
            seen_set.add(item)
            seen.append(item)
    return sorted(seen, key=lambda c: (_PROBE_RANK.get(c, len(PROBE_ORDER)), c[0], c[1]))


def discover_client_combos(cli_cmd, protocols, run_fn=None, use_fallback=True):
    """Queries `windscribe-cli ports <proto>` when available, with optional fallback ports."""
    found = []
    argv_base = [cli_cmd] if isinstance(cli_cmd, str) else list(cli_cmd)
    if run_fn is None:
        kwargs = {"creationflags": subprocess.CREATE_NO_WINDOW} if platform.system() == "Windows" else {}

        def _run(args):
            proc = subprocess.run(argv_base + args, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=10, **kwargs)
            return proc.returncode, proc.stdout
        run_fn = _run

    proto_map = protocols if isinstance(protocols, dict) else {p: () for p in protocols}
    for proto, fallback_ports in proto_map.items():
        ports = []
        try:
            res = run_fn(["ports", proto])
            if isinstance(res, tuple):
                code, out = res
            else:
                code, out = 0, str(res or "")
            if code == 0 and out:
                ports = [int(x) for x in re.split(r"[,\s]+", out.strip()) if x.isdigit()]
        except Exception:
            ports = []
        chosen = ports if (ports or not use_fallback) else fallback_ports
        for port in chosen:
            found.append((proto, int(port)))
    return order_protocol_combos(found)


def narrow_plan_from_probe(working_combos, priority_order, all_protocols, preserve_protos=None):
    """Computes updated protocol priority, enabled flags, and port selections from probe winners.

    `preserve_protos` are protocols a single failed server must not veto - a protocol with one
    port cannot survive being disabled, and ikev2:500 working on Las Vegas fifteen minutes ago is
    real evidence that one bad probe server is not. They stay enabled with their ports intact and
    are only demoted below the protocols that won.
    """
    preserve_protos = set(preserve_protos or ())
    by_proto = collections.defaultdict(set)
    first_seen_order = []
    for proto, port in working_combos:
        if proto not in all_protocols:
            continue
        if proto not in by_proto:
            first_seen_order.append(proto)
        by_proto[proto].add(int(port))

    if not by_proto and not preserve_protos:
        return None

    kept = [p for p in priority_order if p in preserve_protos and p not in by_proto]
    new_order = list(first_seen_order) + kept + [
        p for p in priority_order if p not in by_proto and p not in kept]

    enabled_protos = {p: (p in by_proto or p in preserve_protos) for p in all_protocols}
    enabled_ports = {}
    for proto, ports in all_protocols.items():
        if proto in preserve_protos:
            enabled_ports[proto] = {int(port): True for port in ports}   # nothing proven, keep them
        else:
            enabled_ports[proto] = {int(port): (int(port) in by_proto.get(proto, set()))
                                    for port in ports}
    return new_order, enabled_protos, enabled_ports


def pick_probe_locations(scope_locs, all_locs, max_candidates=3):
    """Picks diverse candidate servers for Smart Probe, preferring free nodes over paid-only ones."""
    pool = list(scope_locs or all_locs or [])
    if not pool:
        return []
    free_pool = [l for l in pool if l.get("is_free")]
    paid_pool = [l for l in pool if not l.get("is_free")]

    picked = []
    seen_countries = set()
    for tier in (free_pool, paid_pool):
        # Pass 1 within each tier: distinct countries first.
        for loc in tier:
            country = loc.get("country", "")
            if country not in seen_countries:
                seen_countries.add(country)
                picked.append(loc)
                if len(picked) >= max_candidates:
                    return picked
        # Pass 2 within the tier: remaining nodes before spilling to paid nodes.
        for loc in tier:
            if loc not in picked:
                picked.append(loc)
                if len(picked) >= max_candidates:
                    return picked
    return picked


def client_log_offset(path=None):
    """Current (mtime_ns, size) stamp of Windscribe's client.log, or (0, 0) if unavailable."""
    target = DEFAULT_CLIENT_LOG if path is None else path
    if not target:
        return (0, 0)
    try:
        st = os.stat(target)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, 0)


def read_client_log_since(offset, path=None, max_bytes=262144):
    """Reads bytes appended to client.log since `offset` (int or (mtime_ns, size) stamp)."""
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


def classify_failure(client_log_text="", status="", err_msg=""):
    """Returns the most recent diagnostic reason key for a failed test, or '' when generic.

    Bottom-up: the last thing the tunnel said is the thing that killed this attempt. A specific
    tunnel error always wins over the status fallback, so DROPPED only becomes `tunnel_dropped`
    when the log had nothing more useful to say.
    """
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


def route_health(loss):
    """0 for a route you would actually use, 1 for degraded, 2 for one that barely carries traffic."""
    loss = loss or 0
    return 0 if loss <= 15 else (1 if loss <= 35 else 2)


def route_score(ping, loss, speed_mbps=None):
    """One comparable number: latency + loss penalty + transfer-time penalty from throughput.

    Neither raw ping nor raw loss orders routes correctly on its own: 10 ms per percent makes
    a little loss cheap and a lot of loss decisive. When throughput is measured, adding
    120 / speed_mbps (ms to transfer a 15 KB burst) lets high-speed routes (e.g. 3.2 Mbps at
    270 ms) outrank sluggish ones (e.g. 0.64 Mbps at 248 ms) while tapering naturally at higher
    speeds so noisy spikes never override a large latency or loss advantage.
    """
    bw_pen = (120.0 / max(speed_mbps, 0.25)) if speed_mbps is not None else 0.0
    return (ping or 0) + (loss or 0) * 10 + bw_pen


def rank_history_for_quick_find(results, starred, locations, history_limit=6, current_net_fp=""):
    """Routes proven to work before, best-first, ready for Quick Find.

    "Proven" means status SUCCESS with a recorded route. A starred entry is NOT automatically a good
    opening bet: the Starred tab keeps routes the user wants to retry, including ones that failed
    last time, and spending a Quick Find attempt on a known failure is exactly what history is
    supposed to prevent. Only SUCCESS rows from either source are ranked.

    `results` wins over `starred` for the same route: it is the live measurement, while a starred
    ping can be weeks old. But starred SUCCESS rows are ranked too, not appended - after "Start
    fresh" wipes the results table, the ping saved in config.json is the only ranking evidence
    left, and falling back to insertion order would put the user's slowest route first.

    Only routes whose server still exists in `locations` are kept: the list is refreshed daily and
    a retired city would otherwise be handed to the client as a route it cannot connect to.
    `is_free` comes from that list, not the stored row, so a Free account still filters paid
    entries out downstream.

    When `current_net_fp` is provided, routes proven on that exact network come first (so mobile
    hotspot and home ISP results do not overwrite each other's top pick), while still keeping other
    proven winners as fallback. Country-diverse first, then remaining winners.
    """
    by_key = {}
    for loc in locations or []:
        by_key[(loc.get("city", ""), loc.get("location", ""))] = loc

    def route_key(row):
        return (row.get("city", ""), row.get("node", ""), row.get("proto", ""),
                int(row.get("port") or 0))

    def usable(row):
        return row.get("status") == "SUCCESS" and row.get("proto") and row.get("port")

    # Starred first, then results, so a route present in both keeps the live measurement.
    proven = {}
    for row in starred or []:
        if usable(row):
            proven[route_key(row)] = row
    for row in results or []:
        if usable(row):
            proven[route_key(row)] = row

    def route_from(row, loc):
        return {"city": loc.get("city", ""), "node": loc.get("location", ""),
                "country": loc.get("country", ""), "proto": row.get("proto", ""),
                "port": int(row.get("port") or 0), "is_free": bool(loc.get("is_free"))}

    # One ranking pass over the merged set: ping and health are the only evidence available for a
    # route that has not been tested this session, and rank_best_routes already prefers healthy
    # ticks over fast-but-lossy ones.
    ranked = []
    for row in rank_best_routes(list(proven.values())):
        loc = by_key.get((row.get("city", ""), row.get("node", "")))
        if loc is not None:
            entry = route_from(row, loc)
            entry["_same_net"] = bool(current_net_fp
                                     and _same_network(row.get("net_fp"), current_net_fp))
            ranked.append(entry)

    if current_net_fp:
        ranked.sort(key=lambda r: (not r.get("_same_net", False),))

    diverse, rest, countries = [], [], set()
    for r in ranked:
        r.pop("_same_net", None)
        if r["country"] not in countries:
            countries.add(r["country"])
            diverse.append(r)
        else:
            rest.append(r)
    return (diverse + rest)[:max(0, history_limit)]


def _speed_tier(speed_mbps):
    """Tier 0 = proven fast (>= 0.5 Mbps), 1 = unmeasured (None), 2 = crawling (< 0.5 Mbps)."""
    if speed_mbps is None:
        return 1
    return 2 if speed_mbps < 0.5 else 0


def route_rank_key(r):
    """Canonical Smart Rank key shared by Best routes, Results, Starred, Connect Best, and Switch faster.

    Matches the colour tiers in views.render_best so green/yellow/grey/red rows stay cleanly grouped:
      0. Unusable routes (loss > 35% or speed < 0.5 Mbps — red) always sink below usable ones.
      1. Verified-speed routes (>= 0.5 Mbps) precede unmeasured ones (None — grey).
      2. Clean loss (<= 15%) precedes degraded loss (16-35%) within the same usability tier.
      3. Combined latency + loss + throughput score, then speed, loss, ping, connect duration.
    """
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
        loss or 0,
        ping,
        r.get("duration") or 0,
    )


def rank_best_routes(results, per_country=False):
    """Returns successful routes best-first via the canonical usability, speed, and score ranking."""
    rows = [r for r in results if r.get("status") == "SUCCESS" and r.get("ping") is not None]
    rows.sort(key=route_rank_key)
    if not per_country:
        return rows
    out = []
    seen_countries = set()
    for r in rows:
        country = r.get("country", "")
        if country not in seen_countries:
            seen_countries.add(country)
            out.append(r)
    return out


def summarise_log_text(log_text):
    """Parses TunnelScout log text and returns per-route yield counts sorted by working routes."""
    blocks = []
    cur = None
    for line in log_text.splitlines():
        m = _LOG_LINE.match(line)
        if not m:
            continue
        kind, msg = m.group(1), m.group(2)
        h = _LOG_HEADER.search(msg)
        if h:
            if cur:
                blocks.append(cur)
            cur = {"route": h.group(3), "connected": False, "ping": None, "dropped": False}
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

    agg = collections.defaultdict(lambda: {"tried": 0, "connected": 0, "ok": 0})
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


def sanitize_report_text(text):
    """Scrub local usernames and home-directory paths from logs and support bundles."""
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


def build_support_report(app_name, app_version, log_path, tail_lines=150):
    """Builds a self-contained diagnostic bundle from the app log and environment."""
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
    if agg:
        lines.append("=== Route Yield Summary ===")
        lines.append(f"{'route':18} {'tried':>6} {'conn':>6} {'ok':>5} {'yield':>7}")
        lines.append("-" * 46)
        for route, stats in agg.items():
            pct = (stats["ok"] / stats["tried"] * 100) if stats["tried"] else 0.0
            lines.append(f"{route:18} {stats['tried']:6} {stats['connected']:6} {stats['ok']:5} {pct:6.1f}%")
        lines.append("")
    else:
        lines.append("=== Route Yield Summary ===")
        lines.append("No finished test blocks found in log.")
        lines.append("")

    tail = [sanitize_report_text(line) for line in log_text.splitlines()[-tail_lines:]] if log_text else []
    lines.append(f"=== Recent Log ({len(tail)} lines) ===")
    lines.extend(tail)
    return "\n".join(lines) + "\n"


def build_telemetry_payload(
    app_name,
    app_version,
    log_path,
    event="session",
    isp_info=None,
    extra=None,
    tail_lines=80,
    max_log_chars=8000,
    client_id="",
):
    """Build a stripped JSON payload (no local paths, usernames, or IP addresses) for opt-in telemetry."""
    log_text = ""
    if log_path and os.path.exists(log_path):
        try:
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
        "event": str(event or "session"),
        "os": platform.platform(),
        "country": sanitize_report_text(isp.get("country", "")),
        "city": sanitize_report_text(isp.get("city", "")),
        "isp": sanitize_report_text(isp.get("isp", "")),
        "route_yields": {k: dict(v) for k, v in list((agg or {}).items())[:12]},
        "log_excerpt": excerpt,
        "extra": dict(extra) if isinstance(extra, dict) else {},
    }


def parse_cli_status(out):
    """Parse `windscribe-cli status` output across 2.x releases into structured fields."""
    info = {
        "raw": out or "",
        "logged_in": False,
        "connection": "",
        "connected": False,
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
            # "Status:" is what some client versions print instead of "Connection:". It was the
            # only shape the old word-matching verdict understood, so the parser has to accept it
            # or a connected tunnel reads as disconnected.
            info["connection"] = val
            # The last connection-ish line decides. The flag used to be raised only, so a
            # "Connected" followed by a later "Disconnected" stayed True.
            info["connected"] = False
            if (
                "disconnected" not in vl
                and "connecting" not in vl
                and "checking the connection" not in vl
                and "network interference" not in vl
                and "connected" in vl
            ):
                info["connected"] = True
            if vl.startswith("connected to "):
                srv = val[len("Connected to "):]
                for suffix in (" (checking the connection)", " (network interference detected)"):
                    srv = srv.replace(suffix, "")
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


def _raw_client_log_msg(line):
    """Extract the un-filtered `msg` text from a Windscribe JSON log line (or raw text)."""
    stripped = (line or "").strip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict):
                return str(obj.get("msg") or "")
        except ValueError:
            pass
    return stripped


def parse_amneziawg_presets(out):
    """Extract clean AmneziaWG preset names from `windscribe-cli amneziawg` output."""
    presets = []
    seen = set()
    for raw_line in (out or "").splitlines():
        line = raw_line.strip()
        if not line or line.lower().startswith("spdlog init failed:"):
            continue
        if _AWG_PRESET_LINE.match(line) and line not in seen:
            seen.add(line)
            presets.append(line)
    return presets


def parse_active_amneziawg(log_text):
    """Return {'id': str, 'name': str} for the active AmneziaWG preset seen in client.log."""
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


def read_active_amneziawg(path=None, tail_bytes=262144):
    """Tail Windscribe's client.log and return the active AmneziaWG preset dict."""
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


def saw_manual_disconnect(log_text):
    """Return True if appended Windscribe client.log lines show an explicit user disconnect."""
    if not log_text:
        return False
    lines = log_text.splitlines() if isinstance(log_text, str) else log_text
    for line in lines:
        if "clickdisconnect(" in _raw_client_log_msg(line).lower():
            return True
    return False

def _same_network(a, b):
    """Row key vs the network in use; imported lazily so this stays a pure-logic module."""
    try:
        from network import same_network
        return bool(same_network(a, b))
    except Exception:
        return a == b
