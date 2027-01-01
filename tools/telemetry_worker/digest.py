#!/usr/bin/env python3
"""Read TunnelScout telemetry back out of the Worker and turn it into a report.

The bot cannot read its own Telegram messages, so the Worker keeps every accepted payload in KV
for 90 days (see worker.mjs). This script is the read side:

    python digest.py weekly [--days 7]     one markdown digest, appended to .growth/LOG_DIGEST.md
    python digest.py alerts                only new feedback / tk_error events since the last run

Both print nothing when there is nothing to say (cron treats empty stdout as silence).

The read token lives OUTSIDE the repository:  %LOCALAPPDATA%\\hermes\\secrets\\tunnelscout-digest.env
(DIGEST_TOKEN=..., TELEMETRY_BASE=...). Stdlib only, Python 3.9+.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DATA_HOME = Path(
    os.environ.get("LOCALAPPDATA")
    or os.environ.get("XDG_CONFIG_HOME")
    or (Path.home() / ".config")
)
ENV_PATH = (
    Path(os.environ["TUNNELSCOUT_DIGEST_ENV"]).expanduser()
    if os.environ.get("TUNNELSCOUT_DIGEST_ENV")
    else (_DATA_HOME / "hermes" / "secrets" / "tunnelscout-digest.env")
)
DIGEST_PATH = (
    Path(os.environ["TUNNELSCOUT_DIGEST_PATH"]).expanduser()
    if os.environ.get("TUNNELSCOUT_DIGEST_PATH")
    else (_REPO_ROOT / ".growth" / "LOG_DIGEST.md")
)
STATE_PATH = (
    Path(os.environ["TUNNELSCOUT_DIGEST_STATE"]).expanduser()
    if os.environ.get("TUNNELSCOUT_DIGEST_STATE")
    else (_DATA_HOME / "hermes" / "scripts" / "tunnelscout_alerts_state.json")
)
UA = "TunnelScoutDigest/1.0 (+https://github.com/Ah-madadi/TunnelScout)"
TEST_CLIENTS = ("ts-livetest",)  # smoke-test rows written by hand; never counted
URGENT = ("feedback", "tk_error")
TEHRAN = dt.timezone(dt.timedelta(hours=3, minutes=30))


def load_env(env_path: Path | None = None) -> tuple[str, str]:
    path = env_path or ENV_PATH
    if not path.exists():
        raise SystemExit(f"missing {path}")
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    if not values.get("DIGEST_TOKEN") or not values.get("TELEMETRY_BASE"):
        raise SystemExit(f"{path} needs DIGEST_TOKEN and TELEMETRY_BASE")
    return values["DIGEST_TOKEN"], values["TELEMETRY_BASE"].rstrip("/")


def fetch_events(days: int, event: str = "", env_path: Path | None = None) -> list[dict]:
    token, base = load_env(env_path)
    query = {"days": str(days)}
    if event:
        query["event"] = event
    request = urllib.request.Request(
        f"{base}/events?{urllib.parse.urlencode(query)}",
        headers={"authorization": f"Bearer {token}", "user-agent": UA},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"worker said {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}")
    events = data.get("events") or []
    return [e for e in events if not str(e.get("client", "")).startswith(TEST_CLIENTS)]


def parse_ts(value: str) -> dt.datetime:
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception:
        return dt.datetime.now(dt.timezone.utc)


def local_time(value: str) -> str:
    return parse_ts(value).astimezone(TEHRAN).strftime("%Y-%m-%d %H:%M")


def os_family(name: str) -> str:
    name = (name or "").lower()
    if name.startswith("windows"):
        return "Windows"
    if name.startswith("linux"):
        return "Linux"
    if name.startswith("darwin") or name.startswith("mac"):
        return "macOS"
    return "other"


def aggregate(events: list[dict]) -> dict:
    clients = Counter()
    versions = Counter()
    systems = Counter()
    errors = Counter()
    feedback = []
    per_isp: dict[str, dict[str, dict[str, int]]] = defaultdict(lambda: defaultdict(lambda: {"tried": 0, "connected": 0, "ok": 0}))
    operators: Counter = Counter()

    for event in events:
        clients[event.get("client") or "(none)"] += 1
        versions[event.get("version") or "?"] += 1
        systems[os_family(event.get("os", ""))] += 1
        isp = (event.get("isp") or "").strip() or "(unknown)"
        if event.get("isp"):
            operators[isp] += 1
        if event.get("event") == "tk_error":
            errors[(event.get("extra") or {}).get("error") or "(no message)"] += 1
        for row in event.get("routes") or []:
            protocol = str(row.get("route", "")).split(":")[0].lower()
            if not protocol:
                continue
            slot = per_isp[isp][protocol]
            for key in ("tried", "connected", "ok"):
                slot[key] += int(row.get(key) or 0)
        if event.get("event") == "feedback":
            extra = event.get("extra") or {}
            feedback.append(
                {
                    "ts": event.get("ts", ""),
                    "client": event.get("client") or "(none)",
                    "version": event.get("version") or "?",
                    "where": " / ".join(x for x in (event.get("country"), event.get("isp")) if x),
                    "message": extra.get("message") or "",
                    "contact": extra.get("contact") or "",
                }
            )

    return {
        "total": len(events),
        "clients": clients,
        "versions": versions,
        "systems": systems,
        "errors": errors,
        "per_isp": per_isp,
        "operators": operators,
        "feedback": sorted(feedback, key=lambda f: f["ts"], reverse=True),
    }


def pct(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)}%" if whole else "-"


def render(events: list[dict], now: dt.datetime) -> str:
    agg = aggregate(events)
    since = (now - dt.timedelta(days=7)).strftime("%Y-%m-%d")
    today = now.strftime("%Y-%m-%d")
    lines = [
        f"### {today} — weekly telemetry digest (Hermes)",
        "",
        f"- Window: {since} → {today} · events: {agg['total']} · unique clients: {len(agg['clients'])}",
        "- Versions: " + (" · ".join(f"{k}: {v}" for k, v in agg["versions"].most_common()) or "none"),
        "- OS: " + (" · ".join(f"{k}: {v}" for k, v in agg["systems"].most_common()) or "none"),
        "",
        "**Top errors / crashes**",
    ]
    if agg["errors"]:
        lines += [f"- {text}: {count}" for text, count in agg["errors"].most_common(8)]
    else:
        lines.append("- none")

    lines += ["", "**Protocol success by ISP (ok / tried)**"]
    if agg["per_isp"]:
        for isp, protocols in sorted(agg["per_isp"].items(), key=lambda kv: -sum(p["tried"] for p in kv[1].values())):
            rows = []
            for proto, s in sorted(protocols.items(), key=lambda kv: -kv[1]["tried"]):
                rows.append(f"{proto} {s['ok']}/{s['tried']} ({pct(s['ok'], s['tried'])})")
            lines.append(f"- {isp}: " + " · ".join(rows))
    else:
        lines.append("- none")

    lines += ["", "**User feedback**"]
    if agg["feedback"]:
        for item in agg["feedback"][:20]:
            contact = f" [contact: {item['contact']}]" if item["contact"] else ""
            text = " ".join(item["message"].split())
            lines.append(f"- {local_time(item['ts'])} · {item['client']} · {item['version']} · {item['where'] or '-'}: {text}{contact}")
    else:
        lines.append("- none")

    lines += ["", "**Feedback coverage (ISPs seen)**", "- " + (", ".join(f"{k} ({v})" for k, v in agg["operators"].most_common()) or "none"), ""]
    return "\n".join(lines)


def write_digest(section: str, digest_path: Path | None = None) -> None:
    path = digest_path or DIGEST_PATH
    if not path.parent.exists():
        raise SystemExit(f"missing {path.parent}")
    header = "" if path.exists() else (
        "# TunnelScout — Telemetry & Feedback Digest\n\n"
        "> Shared with the Antigravity development session. Written by Hermes from the Cloudflare\n"
        "> Worker's KV store (`GET /events`, 90-day retention). Local only — `.growth/` is gitignored.\n\n"
    )
    with path.open("a", encoding="utf-8", newline="") as handle:
        handle.write(header + section + "\n")


def cmd_weekly(days: int, env_path: Path | None = None, digest_path: Path | None = None) -> int:
    events = fetch_events(days, env_path=env_path)
    now = dt.datetime.now(TEHRAN)
    if not events:
        # Nothing this week: one line to Telegram, nothing added to the shared file.
        print(f"TunnelScout weekly telemetry: no events in the last {days} days ({now:%Y-%m-%d}).")
        return 0
    section = render(events, now)
    write_digest(section, digest_path=digest_path)
    print(section)
    return 0


def load_state(state_path: Path | None = None) -> str:
    path = state_path or STATE_PATH
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("last_seen", "")
    except Exception:
        return ""


def save_state(value: str, state_path: Path | None = None) -> None:
    path = state_path or STATE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"last_seen": value}), encoding="utf-8")


def cmd_alerts(env_path: Path | None = None, state_path: Path | None = None) -> int:
    last_seen = load_state(state_path)
    events = [e for e in fetch_events(2, env_path=env_path) if e.get("event") in URGENT]
    events.sort(key=lambda e: e.get("ts", ""))
    fresh = [e for e in events if e.get("ts", "") > last_seen]
    if not fresh:
        return 0
    out = [f"TunnelScout telemetry alert · {len(fresh)} new"]
    for event in fresh:
        extra = event.get("extra") or {}
        where = " / ".join(x for x in (event.get("country"), event.get("isp")) if x) or "-"
        out.append("")
        out.append(f"[{event.get('event')}] {local_time(event.get('ts', ''))} · {event.get('client') or '(no client)'} · v{event.get('version') or '?'} · {where}")
        if extra.get("error"):
            out.append(f"  error: {' '.join(str(extra['error']).split())[:300]}")
        if extra.get("message"):
            out.append(f"  message: {' '.join(str(extra['message']).split())[:500]}")
        if extra.get("contact"):
            out.append(f"  contact: {extra['contact']}")
    print("\n".join(out))
    save_state(max(e.get("ts", "") for e in fresh), state_path)
    return 0


def compute_active(events: list[dict], now: dt.datetime, exclude: set[str] | None = None) -> dict:
    """Compute DAU/WAU/MAU and per-client breakdowns from KV events."""
    excluded = set(exclude or ())
    now_utc = now.astimezone(dt.timezone.utc)
    by_client: dict[str, list[dict]] = defaultdict(list)
    for ev in events:
        cid = str(ev.get("client") or "").strip()
        if not cid or cid.startswith(TEST_CLIENTS) or cid in excluded:
            continue
        by_client[cid].append(ev)

    dau: set[str] = set()
    wau: set[str] = set()
    mau: set[str] = set()
    tested: set[str] = set()
    latest_version: Counter = Counter()
    os_counts: Counter = Counter()
    isp_counts: Counter = Counter()
    for cid, rows in by_client.items():
        rows_sorted = sorted(rows, key=lambda r: r.get("ts", ""), reverse=True)
        newest = rows_sorted[0]
        newest_ts = parse_ts(newest.get("ts", "")).astimezone(dt.timezone.utc)
        age_days = (now_utc - newest_ts).total_seconds() / 86400.0
        if age_days <= 1.0:
            dau.add(cid)
        if age_days <= 7.0:
            wau.add(cid)
        if age_days <= 30.0:
            mau.add(cid)
        if any(r.get("event") in ("run_finished", "quick_find") for r in rows_sorted):
            tested.add(cid)
        latest_version[str(newest.get("version") or "?")] += 1
        os_counts[os_family(str(newest.get("os") or ""))] += 1
        isp = next((str(r.get("isp") or "").strip() for r in rows_sorted if str(r.get("isp") or "").strip()), "")
        if isp:
            isp_counts[isp] += 1

    return {
        "dau": len(dau),
        "wau": len(wau),
        "mau": len(mau),
        "total_clients": len(by_client),
        "tested_clients": len(tested),
        "session_only_clients": len(by_client) - len(tested),
        "latest_version": latest_version,
        "systems": os_counts,
        "isps": isp_counts,
    }


def render_active(stats: dict, now: dt.datetime, days: int) -> str:
    lines = [
        f"### TunnelScout Active Users ({now.astimezone(TEHRAN):%Y-%m-%d %H:%M} Tehran · last {days}d)",
        "",
        f"- **DAU (24h):** {stats['dau']} · **WAU (7d):** {stats['wau']} · **MAU (30d):** {stats['mau']}",
        f"- **Tested vs session-only:** {stats['tested_clients']} tested / {stats['session_only_clients']} session-only",
        "- **Latest version per user:** " + (" · ".join(f"{k}: {v}" for k, v in stats["latest_version"].most_common()) or "none"),
        "- **OS:** " + (" · ".join(f"{k}: {v}" for k, v in stats["systems"].most_common()) or "none"),
        "- **ISPs seen:** " + (" · ".join(f"{k}: {v}" for k, v in stats["isps"].most_common(12)) or "none"),
    ]
    return "\n".join(lines)


def cmd_active(days: int, exclude_raw: str = "", env_path: Path | None = None) -> int:
    exclude = {x.strip() for x in (exclude_raw or "").split(",") if x.strip()}
    events = fetch_events(days, env_path=env_path)
    now = dt.datetime.now(TEHRAN)
    print(render_active(compute_active(events, now, exclude=exclude), now, days))
    return 0


def cmd_selftest() -> int:
    """Tiny runnable check: no network, no token — aggregation and rendering on fixed events."""
    sample = [
        {
            "ts": "2026-12-17T10:00:00.000Z", "event": "run_finished", "version": "1.8.0",
            "os": "Windows-11-10.0.22631-SP0", "country": "IR", "isp": "Irancell", "client": "ts-aaaa1111",
            "routes": [{"route": "stealth:443", "tried": 10, "connected": 8, "ok": 6},
                       {"route": "wireguard:51820", "tried": 5, "connected": 2, "ok": 1}],
            "extra": {"ok": 7, "fail": 1, "kept": True},
        },
        {
            "ts": "2026-12-17T11:00:00.000Z", "event": "feedback", "version": "1.8.1",
            "os": "Linux-6.8", "country": "IR", "isp": "Irancell", "client": "ts-aaaa1111",
            "routes": [], "extra": {"message": "works great\non MCI too", "contact": "@x"},
        },
        {
            "ts": "2026-12-17T12:00:00.000Z", "event": "tk_error", "version": "1.8.1",
            "os": "Windows-11", "country": "IR", "isp": "MCI", "client": "ts-bbbb2222",
            "routes": [], "extra": {"error": "TclError: bad window path"},
        },
    ]
    agg = aggregate(sample)
    assert agg["total"] == 3
    assert len(agg["clients"]) == 2, "unique clients counted by client_id"
    assert dict(agg["systems"]) == {"Windows": 2, "Linux": 1}
    cell = agg["per_isp"]["Irancell"]["stealth"]
    assert cell == {"tried": 10, "connected": 8, "ok": 6}, cell
    assert agg["per_isp"]["Irancell"]["wireguard"]["ok"] == 1
    assert agg["errors"]["TclError: bad window path"] == 1
    assert agg["feedback"][0]["contact"] == "@x"
    assert pct(6, 10) == "60%" and pct(1, 0) == "-"
    text = render(sample, dt.datetime(2026, 12, 17, tzinfo=TEHRAN))
    assert "stealth 6/10 (60%)" in text and "wireguard 1/5 (20%)" in text
    assert "TclError: bad window path" in text
    assert "works great on MCI too" in text, "line breaks in a message are flattened for the report"
    assert "unique clients: 2" in text
    act_now = dt.datetime(2026, 12, 17, 13, 0, tzinfo=dt.timezone.utc)
    act = compute_active(sample, act_now, exclude={"ts-bbbb2222"})
    assert act["dau"] == 1 and act["wau"] == 1 and act["mau"] == 1, act
    assert act["tested_clients"] == 1 and act["session_only_clients"] == 0, act
    assert dict(act["latest_version"]) == {"1.8.1": 1}, act
    act_txt = render_active(act, act_now, 30)
    assert "**DAU (24h):** 1" in act_txt and "1.8.1: 1" in act_txt
    print("selftest ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TunnelScout telemetry digest")
    parser.add_argument("--env-file", type=Path, default=None, help="Path to tunnelscout-digest.env")
    sub = parser.add_subparsers(dest="command", required=True)
    weekly = sub.add_parser("weekly")
    weekly.add_argument("--days", type=int, default=7)
    weekly.add_argument("--digest-path", type=Path, default=None, help="Path to markdown digest output")
    alerts = sub.add_parser("alerts")
    alerts.add_argument("--state-path", type=Path, default=None, help="Path to alert cursor JSON")
    active = sub.add_parser("active")
    active.add_argument("--days", type=int, default=30)
    active.add_argument("--exclude", default="", help="Comma-separated client IDs to exclude (e.g. dev IDs)")
    sub.add_parser("selftest")
    args = parser.parse_args(argv)
    if args.command == "weekly":
        return cmd_weekly(args.days, env_path=args.env_file, digest_path=args.digest_path)
    if args.command == "active":
        return cmd_active(args.days, exclude_raw=args.exclude, env_path=args.env_file)
    if args.command == "selftest":
        return cmd_selftest()
    return cmd_alerts(env_path=args.env_file, state_path=args.state_path)


if __name__ == "__main__":
    sys.exit(main())
