"""Unit tests for SQLite WAL, zero-permission physical network detection, and ISP advisory client."""

from __future__ import annotations

import json

from tunnelscout.core.database import DatabaseManager
from tunnelscout.core.network import PingRunner, _linux_physical_network, is_vpn_or_virtual_iface
from tunnelscout.core.telemetry import IspAdvisoryClient, match_advisory_for_isp, normalize_isp_key


def test_database_wal_networks_and_advisory_cache(tmp_path):
    db = DatabaseManager(tmp_path / "test.db", tmp_path / "reports")
    try:
        mode = db.cursor.execute("PRAGMA journal_mode").fetchone()[0]
        assert str(mode).lower() == "wal"

        db.upsert_network("v2:aabbcc112233", isp="Irancell", country="Iran", city="Tehran", iface_hint="wlan0")
        db.rename_network("v2:aabbcc112233", "Home Wi-Fi")
        net = db.get_network("v2:aabbcc112233")
        assert net is not None and net["label"] == "Home Wi-Fi"

        db.record_result("Castle", "Frankfurt", "Germany", "stealth", 443, "SUCCESS", 8.2, 120.0, 0.0, "Manual", net_fp="v2:aabbcc112233", speed_mbps=7.5)
        db.record_result("Castle", "Frankfurt", "Germany", "stealth", 443, "FAILURE", 25.0, None, None, "Manual", net_fp="v2:other999999")
        rows = db.fetch_all_results()
        assert len(rows) == 2

        count, csv_path = db.export_to_csv("Home")
        assert count == 2
        assert csv_path.endswith(".csv")

        client = IspAdvisoryClient(
            db,
            fetcher=lambda _u: json.dumps(
                {
                    "ok": True,
                    "generated_at": "2026-12-18T10:00:00Z",
                    "isps": {
                        "irancell": {
                            "display_name": "Irancell",
                            "country": "Iran",
                            "w48h": [{"proto": "stealth", "port": 443, "tried": 40, "ok": 32, "rate": 0.8, "score": 0.71}],
                            "w7d": [],
                        }
                    },
                }
            ).encode("utf-8"),
        )
        client.fetch_sync()
        adv = client.get_for_isp("AS44244 MTN Irancell")
        assert adv is not None
        assert adv.w48h[0].route_str == "stealth:443"
    finally:
        db.close()


def test_linux_proc_network_detection_skips_vpn_tun_interfaces(tmp_path):
    route_file = tmp_path / "route"
    # Little-endian hex for 192.168.1.1 -> 0101A8C0
    route_file.write_text(
        "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\n"
        "tun0\t00000000\t0100000A\t0003\t0\t0\t1\t00000000\n"
        "wlan0\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000\n",
        encoding="utf-8",
    )
    arp_file = tmp_path / "arp"
    arp_file.write_text(
        "IP address\tHW type\tFlags\tHW address\tMask\tDevice\n"
        "192.168.1.1\t0x1\t0x2\taa:bb:cc:dd:ee:ff\t*\twlan0\n",
        encoding="utf-8",
    )
    sys_net = tmp_path / "sys_net"
    (sys_net / "wlan0").mkdir(parents=True)
    (sys_net / "wlan0" / "address").write_text("11:22:33:44:55:66\n", encoding="utf-8")

    gw_ip, gw_mac, local_mac, iface = _linux_physical_network(route_file, arp_file, sys_net)
    assert iface == "wlan0"
    assert gw_mac == "aa:bb:cc:dd:ee:ff"
    assert local_mac == "11:22:33:44:55:66"
    assert is_vpn_or_virtual_iface("Windscribe IKEv2")
    assert not is_vpn_or_virtual_iface("Intel(R) Wi-Fi 6 AX201")


def test_ping_parser_handles_localized_windows_and_linux_output():
    out = (
        "Reply from 1.1.1.1: bytes=32 time=48ms TTL=57\n"
        "Antwort von 1.1.1.1: Bytes=32 Zeit=51ms TTL=57\n"
        "64 bytes from 1.1.1.1: icmp_seq=1 ttl=57 time=49.2 ms\n"
    )
    times = PingRunner.parse(out)
    assert times == [48.0, 51.0, 49.2]


def test_advisory_rejects_unknown_protocols_and_normalizes_isps():
    assert normalize_isp_key("AS197207 Mobile Telecommunication Company of Iran") == "mci"
    assert normalize_isp_key("Mobile Communication Company of Iran") == "mci"
    assert normalize_isp_key("Iran Telecommunication Company PJS") == "mokhaberat"
    assert normalize_isp_key("Shatel Mobile") == "shatel_mobile"
    assert normalize_isp_key("Aria Shatel") == "shatel"
    adv = match_advisory_for_isp(
        {
            "isps": {
                "mci": {
                    "display_name": "MCI",
                    "w48h": [
                        {"proto": "badproto", "port": 443, "tried": 10, "ok": 9, "rate": 0.9, "score": 0.8},
                        {"proto": "wstunnel", "port": 443, "tried": 20, "ok": 15, "rate": 0.75, "score": 0.65},
                    ],
                },
                "shatel": {
                    "display_name": "Shatel",
                    "w48h": [
                        {"proto": "stealth", "port": 443, "tried": 12, "ok": 10, "rate": 0.83, "score": 0.6},
                    ],
                },
            }
        },
        "Hamrah-e Aval",
    )
    assert adv is not None
    assert [(r.proto, r.port) for r in adv.w48h] == [("wstunnel", 443)]
    assert (
        match_advisory_for_isp(
            {"isps": {"shatel": {"display_name": "Shatel", "w48h": []}}},
            "Shatel Mobile",
        )
        is None
    )
