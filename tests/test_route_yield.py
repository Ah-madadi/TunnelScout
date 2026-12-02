"""route_yield reads a log correctly, including the trap it exists to avoid.

The one that matters: a block that says "Connected in 12.2s" has NOT succeeded. The handshake worked
and the tunnel may still have died - only a ping that came back proves traffic.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "contrib"))

import route_yield  # noqa: E402

LOG = """\
2026-11-27 07:07:05  [HEADER] [71/1836] Santa Clara (US West) via ikev2:500
2026-11-27 07:07:14  [SUCCESS] Connected to Santa Clara (US West) via ikev2:500 in 8.86s
2026-11-27 07:07:29  [INFO] Ping avg 307 ms (min 271 / max 395), loss 0%
2026-11-27 07:07:32  [HEADER] [72/1836] New York (US East) via ikev2:500
2026-11-27 07:07:41  [FAILURE] Timed out on ikev2:500
2026-11-27 07:08:00  [HEADER] [73/1836] Detroit (US East) via stealth:21
2026-11-27 07:08:11  [SUCCESS] Connected in 11.16s
2026-11-27 07:08:26  [INFO] Ping avg 266 ms (min 109 / max 310), loss 27%
2026-11-27 07:08:27  [FAILURE] Tunnel carried no traffic: the connection dropped during the ping
2026-11-27 07:09:00  [HEADER] [74/1836] Miami (US East) via tcp:80
2026-11-27 07:09:31  [FAILURE] Timed out on tcp:80
"""


def parse(tmp_path):
    p = tmp_path / "autoscribe.log"
    p.write_text(LOG, encoding="utf-8")
    return route_yield.parse(str(p))


def test_a_handshake_that_carried_traffic_is_the_only_success(tmp_path):
    blocks = parse(tmp_path)
    assert len(blocks) == 4
    ok = [b for b in blocks if b["ok"]]
    assert len(ok) == 1, f"exactly one route carried traffic, got {[(b['route'], b['ok']) for b in blocks]}"
    assert ok[0]["route"] == "ikev2:500"
    assert ok[0]["ping"] == 307


def test_connected_then_dropped_is_not_a_success(tmp_path):
    # The trap: "Connected in 11.16s" with a 266 ms ping and 27% loss, then the tunnel died. Counting
    # the handshake as success is what made an earlier analysis of this log wrong.
    blocks = parse(tmp_path)
    detroit = next(b for b in blocks if b["route"] == "stealth:21")
    assert detroit["connected"] is True
    assert detroit["dropped"] is True
    assert detroit["ok"] is False


def test_a_timeout_is_neither(tmp_path):
    blocks = parse(tmp_path)
    miami = next(b for b in blocks if b["route"] == "tcp:80")
    assert miami["connected"] is False
    assert miami["ok"] is False


def test_the_summary_counts_per_route(tmp_path):
    agg = route_yield.summarise(parse(tmp_path))
    assert agg["ikev2:500"] == {"tried": 2, "connected": 1, "ok": 1}
    assert agg["stealth:21"] == {"tried": 1, "connected": 1, "ok": 0}
    assert agg["tcp:80"] == {"tried": 1, "connected": 0, "ok": 0}


def test_default_log_walks_the_whole_name_history(tmp_path, monkeypatch):
    # The app has been renamed twice; an older log must still be found, but a newer name always wins.
    contrib_file = tmp_path / "contrib" / "route_yield.py"
    contrib_file.parent.mkdir()
    contrib_file.write_text("", encoding="utf-8")
    monkeypatch.setattr(route_yield, "__file__", str(contrib_file))
    monkeypatch.setattr(route_yield.os.path, "expanduser", lambda p: str(tmp_path / "nonexistent"))

    assert route_yield.default_log() is None
    for name, expected_next in (("autoscribe.log", "windpath.log"),
                                ("windpath.log", "tunnelscout.log"),
                                ("tunnelscout.log", None)):
        (tmp_path / name).write_text("", encoding="utf-8")
        assert route_yield.default_log() == str(tmp_path / name), f"{name} must be picked up"
        if expected_next:
            (tmp_path / expected_next).write_text("", encoding="utf-8")
            assert route_yield.default_log() == str(tmp_path / expected_next), \
                f"{expected_next} must win over {name}"
