"""Which routes are worth testing on this network, from the app's own log.

Run it after a big sweep:

    .venv\\Scripts\\python.exe tools\\route_yield.py
    .venv\\Scripts\\python.exe tools\\route_yield.py path\\to\\tunnelscout.log

It groups every finished test by protocol:port and prints how many were tried, how many reached
"Connected", and how many survived the ping. That last number is the only one worth acting on: a
route that connects and then drops is not a route to spend nine hours on.

A block counts as a success only when the ping came back AND the tunnel did not drop. Reading
"Connected in 12.2s" as a success is a mistake this script exists to avoid - the log line says the
handshake worked, not that traffic did.
"""
import collections
import os
import re
import sys

LINE = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s+\[(\w+)\]\s+(.*)")
HEADER = re.compile(r"\[(\d+)/\d+\]\s+(.*?)\s+via\s+(\S+)")
PING = re.compile(r"Ping avg (\d+) ms")


def default_log():
    """The log to read when no path was given: repo copy, then OS v2 data dir, then legacy path."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates = [
        os.path.join(here, "tunnelscout.log"),
        os.path.expandvars(r"%LOCALAPPDATA%\TunnelScout\tunnelscout.log"),
        os.path.expanduser("~/.local/share/tunnelscout/tunnelscout.log"),
        os.path.expanduser("~/Library/Application Support/TunnelScout/tunnelscout.log"),
        os.path.expanduser("~/Desktop/TunnelScout-win64/tunnelscout.log"),
    ]
    for candidate in candidates:
        if candidate and os.path.exists(candidate):
            return candidate
    return None


def parse(path):
    """Every test block in the log, oldest first."""
    blocks, cur = [], None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = LINE.match(line)
            if not m:
                continue
            kind, msg = m.group(2), m.group(3)
            h = HEADER.search(msg)
            if h:
                if cur:
                    blocks.append(cur)
                cur = {"n": int(h.group(1)), "city": h.group(2), "route": h.group(3),
                       "connected": False, "ping": None, "dropped": False}
                continue
            if not cur:
                continue
            if "Connected in" in msg or (kind == "SUCCESS" and "Connected to" in msg):
                cur["connected"] = True
            p = PING.search(msg)
            if p:
                cur["ping"] = int(p.group(1))
            if "Tunnel carried no traffic" in msg or "tunnel dropped" in msg:
                cur["dropped"] = True
    if cur:
        blocks.append(cur)

    for b in blocks:
        # A real success needs a reply through the tunnel, not just a handshake.
        b["ok"] = bool(b["connected"] and b["ping"] is not None and not b["dropped"])
    return blocks


def summarise(blocks):
    agg = collections.defaultdict(lambda: {"tried": 0, "connected": 0, "ok": 0})
    for b in blocks:
        a = agg[b["route"]]
        a["tried"] += 1
        a["connected"] += 1 if b["connected"] else 0
        a["ok"] += 1 if b["ok"] else 0
    return agg


def main(argv):
    path = argv[1] if len(argv) > 1 else default_log()
    if not path or not os.path.exists(path):
        print("no log found; pass one explicitly", file=sys.stderr)
        return 2

    blocks = parse(path)
    if not blocks:
        print(f"{path}: no finished tests", file=sys.stderr)
        return 1

    agg = summarise(blocks)
    done = sum(1 for b in blocks if b["connected"] or b["ping"] is not None or b["dropped"])
    total_ok = sum(a["ok"] for a in agg.values())
    print(f"{path}")
    print(f"  {len(blocks)} blocks, {done} reached a verdict, {total_ok} carried traffic")
    print()
    print(f"  {'route':18} {'tried':>6} {'conn':>6} {'ok':>5} {'yield':>7}")
    print("  " + "-" * 46)
    for route, a in sorted(agg.items(), key=lambda kv: (-kv[1]["ok"], -kv[1]["tried"])):
        yield_pct = a["ok"] / a["tried"] * 100 if a["tried"] else 0
        print(f"  {route:18} {a['tried']:6} {a['connected']:6} {a['ok']:5} {yield_pct:6.1f}%")

    dead = [r for r, a in agg.items() if a["tried"] >= 10 and a["ok"] == 0]
    if dead:
        wasted = sum(agg[r]["tried"] for r in dead)
        print()
        print(f"  {len(dead)} routes never carried traffic in {wasted} tests "
              f"({wasted / len(blocks) * 100:.0f}% of the log): {', '.join(sorted(dead))}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
