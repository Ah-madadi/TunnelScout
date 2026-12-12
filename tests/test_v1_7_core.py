"""Core tests for v1.7.0: Windscribe 2.25+ CLI parsing, AmneziaWG presets,
network fingerprinting, DB migration, and Quick Find quality gate.
"""
import io
import sqlite3

import db as _db
import diagnostics as diag
import main  # noqa: F401  (binds worker.host)
import network as net
import worker as _worker


REAL_STATUS_225 = """\
spdlog init failed: rotating_file_sink: failed renaming cli.log
Login:       Logged in
Connection:  Connected to Detroit - Coney Dog
Protocol:    UDP:54783
IP:          104.244.210.61 (VPN)
Firewall:    Off
Data usage:  252.35 GB / Unlimited
Internet:    Available
"""

REAL_AWG_OUTPUT = """\
spdlog init failed: rotating_file_sink: permission denied
A - No Junk Russia Primary
H - Iran 6 Nov 2026
I - Iran Legacy
J - Iran Junk Packets
K - UAE

To use a preset, open Preferences > Connection > Anti-Censorship Settings in the app,
set Protocol Tweaks to Enabled, and choose the preset under Amnezia Config.
"""


def test_parse_cli_status_reads_windscribe_225_fields():
    info = diag.parse_cli_status(REAL_STATUS_225)
    assert info["logged_in"] is True
    assert info["connected"] is True
    assert info["server"] == "Detroit - Coney Dog"
    assert info["protocol"] == "UDP:54783"
    assert info["ip"] == "104.244.210.61 (VPN)"
    assert info["firewall"] is False
    assert info["data_usage"] == "252.35 GB / Unlimited"
    assert info["internet"] == "Available"


def test_parse_cli_status_rejects_checking_and_disconnected():
    checking = "Login: Logged in\nConnection: Connected to London - Crumpets (checking the connection)\nFirewall: On\n"
    info_chk = diag.parse_cli_status(checking)
    assert info_chk["connected"] is False
    assert info_chk["firewall"] is True
    assert info_chk["server"] == "London - Crumpets"

    disc = "Login: Not logged in\nConnect state: Disconnected\n"
    info_disc = diag.parse_cli_status(disc)
    assert info_disc["logged_in"] is False
    assert info_disc["connected"] is False
    assert info_disc["server"] == ""


def test_parse_amneziawg_presets_ignores_spdlog_and_help_footer():
    presets = diag.parse_amneziawg_presets(REAL_AWG_OUTPUT)
    assert presets == [
        "A - No Junk Russia Primary",
        "H - Iran 6 Nov 2026",
        "I - Iran Legacy",
        "J - Iran Junk Packets",
        "K - UAE",
    ]


def test_history_ranking_prefers_current_network_fingerprint():
    locs = [
        {"city": "London", "location": "Crumpets", "country": "United Kingdom", "is_free": False},
        {"city": "Frankfurt", "location": "Castle", "country": "Germany", "is_free": True},
    ]
    results = [
        {"city": "London", "node": "Crumpets", "country": "United Kingdom",
         "proto": "wireguard", "port": 443, "status": "SUCCESS", "ping": 80, "loss": 0, "net_fp": "other_isp"},
        {"city": "Frankfurt", "node": "Castle", "country": "Germany",
         "proto": "stealth", "port": 443, "status": "SUCCESS", "ping": 150, "loss": 0, "net_fp": "my_isp"},
    ]
    ranked = diag.rank_history_for_quick_find(results, [], locs, history_limit=2, current_net_fp="my_isp")
    assert ranked[0]["city"] == "Frankfurt"
    assert ranked[1]["city"] == "London"


def test_network_fingerprint_hashes_local_and_gateway(monkeypatch):
    probed_targets = []

    class FakeSock:
        def connect(self, addr):
            probed_targets.append(addr)

        def getsockname(self):
            return ("192.168.1.44", 54321)

        def close(self):
            pass

    monkeypatch.setattr(net.socket, "socket", lambda *a, **kw: FakeSock())
    monkeypatch.setattr(net, "_default_gateway", lambda: "192.168.1.1")
    fp1, lbl1 = net.network_fingerprint(public=False)
    assert fp1.count("|") == 1, f"<mac>|<asn>, got {fp1}"
    assert "192.168.1.44" in lbl1 and "192.168.1.1" in lbl1
    assert probed_targets[-1] == ("192.168.1.1", 80)

    monkeypatch.setattr(net, "_default_gateway", lambda: "10.0.0.1")
    fp2, _ = net.network_fingerprint(public=False)
    assert fp1 != fp2
    assert probed_targets[-1] == ("10.0.0.1", 80)


def test_measure_tunnel_quality_primary_and_fallback(monkeypatch):
    class FakeResp:
        def __init__(self, body, status=200):
            self._stream = io.BytesIO(body)
            self.status = status

        def read(self, n=-1):
            return self._stream.read(n)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(net.urllib.request, "urlopen", lambda req, timeout=5.0: FakeResp(b"x" * 100000))
    res = net.measure_tunnel_quality(timeout=2.0)
    assert res["ok"] is True and res["mbps"] is not None and res["mbps"] > 0

    def cdn_blocked_fallback(req, timeout=5.0):
        if "cloudflare" in req.full_url:
            raise OSError("CDN blocked")
        return FakeResp(b"", status=204)

    monkeypatch.setattr(net.urllib.request, "urlopen", cdn_blocked_fallback)
    res2 = net.measure_tunnel_quality(timeout=2.0)
    assert res2["ok"] is True and res2["mbps"] is None


def test_db_migrates_legacy_table_and_preserves_9tuple_fetch(tmp_path):
    db_file = str(tmp_path / "legacy.db")
    conn = sqlite3.connect(db_file)
    conn.execute("""
        CREATE TABLE tests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            location TEXT, city TEXT, country TEXT, protocol TEXT, port INTEGER,
            status TEXT, duration REAL, ping REAL, packet_loss REAL,
            profile_name TEXT, timestamp TEXT, reason TEXT DEFAULT '',
            UNIQUE(location, city, country, protocol, port)
        )
    """)
    conn.commit()
    conn.close()

    mgr = _db.DatabaseManager(db_file=db_file, reports_dir=str(tmp_path / "reports"))
    cols = {r[1] for r in mgr.cursor.execute("PRAGMA table_info(tests)").fetchall()}
    assert {"net_fp", "speed_mbps"} <= cols

    assert mgr.record_result("Castle", "Frankfurt", "Germany", "stealth", 443,
                             "SUCCESS", 4.5, 110.0, 0.0, "Manual",
                             reason="", net_fp="fp123", speed_mbps=12.4)
    rows = mgr.fetch_results()
    assert len(rows) == 1 and len(rows[0]) == 9
    extras = mgr.fetch_extras()
    assert extras[("Frankfurt", "Castle", "Germany", "stealth", 443)]["net_fp"] == "fp123"
    assert extras[("Frankfurt", "Castle", "Germany", "stealth", 443)]["speed_mbps"] == 12.4
    mgr.conn.close()


def test_worker_cli_225_helpers():
    w = _worker.WindscribeWorker(None, "windscribe-cli")
    calls = []

    def fake_cli(args, timeout=30):
        calls.append(args)
        if args == ["status"]:
            return 0, REAL_STATUS_225
        if args[0] == "firewall":
            return 0, ""
        if args == ["ip", "rotate"]:
            return 2, "Rotation in progress"
        if args == ["amneziawg"]:
            return 0, REAL_AWG_OUTPUT
        return 1, ""

    w.run_cli = fake_cli
    st = w.read_full_status()
    assert st["connected"] is True and st["ip"] == "104.244.210.61 (VPN)"
    assert w.set_firewall(True) == (True, "")
    assert w.rotate_ip() == (False, "Rotation in progress")
    assert "H - Iran 6 Nov 2026" in w.read_amneziawg_presets()
    assert ["firewall", "on"] in calls


def test_worker_quality_gate_rejects_crawling_route_and_keeps_searching(monkeypatch, tmp_path):
    finished = []

    class StubApp:
        def post(self, fn, *args, **kwargs):
            fn(*args, **kwargs)

        def job_finished(self, kept, ok, fail):
            finished.append((kept, ok, fail))

        def __getattr__(self, name):
            return lambda *a, **kw: None

    verdicts = [
        {"ok": True, "mbps": 0.1, "ttfb_ms": 900.0, "error": ""},  # too slow -> reject
        {"ok": True, "mbps": 8.5, "ttfb_ms": 120.0, "error": ""},  # fast -> keep!
    ]
    fake_net = type("NetStub", (), {
        "network_fingerprint": staticmethod(lambda public=True, probe=True: ("fp_abc", "192.168.1.2")),
        "measure_tunnel_quality": staticmethod(lambda: verdicts.pop(0)),
    })
    monkeypatch.setattr(_worker.host, "_net", fake_net, raising=False)
    monkeypatch.setattr(_worker.host.diag, "client_log_offset", lambda: 0)

    class FakeDB:
        def __init__(self):
            self.recorded = []

        def tested_route_keys(self, net_fp=None):
            return set()

        def record_result(self, *args, **kw):
            self.recorded.append((args, kw))

    w = _worker.WindscribeWorker(StubApp(), "windscribe-cli")
    w.db = FakeDB()
    w.pinger = type("P", (), {"run": staticmethod(lambda h, c: ({"avg": 120, "min": 110, "max": 130, "loss": 0}, None))})()
    w.run_cli = lambda args, timeout=30: (0, "Connection: Connected to Frankfurt - Castle\n")
    w.wait_for_connection = lambda start, timeout: (True, 2.0)
    w.status_reads_connected = lambda retries=1: True
    w.is_connected_output = lambda out: True
    w.read_status = lambda retries=1: "Connection: Connected to SlowCity - S1\n"
    w.connected_server = lambda out: ""
    w.ensure_disconnected = lambda: True

    routes = [
        {"city": "SlowCity", "node": "S1", "country": "A", "proto": "tcp", "port": 443, "is_free": True},
        {"city": "FastCity", "node": "F1", "country": "B", "proto": "stealth", "port": 443, "is_free": True},
    ]
    opts = {
        "routes": routes, "keys": set(), "scoped": False, "resume": False,
        "timeout": 10, "settle": 0, "ping_count": 2, "ping_host": "1.1.1.1",
        "random_cities": False, "quick_find": True, "chaos_mode": False,
        "stop_on_success": True, "quality_check": True, "min_speed_mbps": 0.5,
        "profile_name": "Manual",
    }
    w._run({}, opts)
    assert len(w.db.recorded) == 2
    assert w.db.recorded[0][1]["speed_mbps"] == 0.1
    assert w.db.recorded[0][1]["net_fp"] == "fp_abc"
    assert w.db.recorded[1][1]["speed_mbps"] == 8.5
    assert finished and finished[0][0] == "FastCity – F1 · stealth:443"


def test_worker_quality_gate_auto_pauses_on_slow_base_isp(monkeypatch):
    finished = []

    class StubApp:
        def post(self, fn, *args, **kwargs):
            fn(*args, **kwargs)

        def job_finished(self, kept, ok, fail):
            finished.append((kept, ok, fail))

        def __getattr__(self, name):
            return lambda *a, **kw: None

    fake_net = type("NetStub", (), {
        "network_fingerprint": staticmethod(lambda: ("fp_slow", "192.168.1.3")),
        "measure_tunnel_quality": staticmethod(
            lambda: {"ok": True, "mbps": 0.2, "ttfb_ms": 200.0, "error": ""}
        ),
    })
    monkeypatch.setattr(_worker.host, "_net", fake_net, raising=False)
    monkeypatch.setattr(_worker.host.diag, "client_log_offset", lambda: 0)

    class FakeDB:
        def tested_route_keys(self, net_fp=None):
            return set()

        def record_result(self, *args, **kw):
            pass

    w = _worker.WindscribeWorker(StubApp(), "windscribe-cli")
    w.db = FakeDB()
    w.stop_event.wait = lambda _t=None: False
    w.pinger = type("P", (), {"run": staticmethod(lambda h, c: ({"avg": 120, "min": 110, "max": 130, "loss": 0}, None))})()
    w.run_cli = lambda args, timeout=30: (0, "Connection: Connected to C1\n")
    w.wait_for_connection = lambda start, timeout: (True, 1.0)
    w.status_reads_connected = lambda retries=1: True
    w.is_connected_output = lambda out: True
    w.read_status = lambda retries=1: "Connection: Connected to C1\n"
    w.connected_server = lambda out: ""
    w.ensure_disconnected = lambda: True

    routes = [
        {"city": f"C{i}", "node": "", "country": "X", "proto": "tcp", "port": 443, "is_free": True}
        for i in range(4)
    ]
    opts = {
        "routes": routes, "keys": set(), "scoped": False, "resume": False,
        "timeout": 10, "settle": 0, "ping_count": 2, "ping_host": "1.1.1.1",
        "random_cities": False, "quick_find": True, "chaos_mode": False,
        "stop_on_success": True, "quality_check": True, "min_speed_mbps": 0.5,
        "profile_name": "Manual",
    }
    w._run({}, opts)
    # 3 slow rejections auto-disable the speed gate, so route #4 latches cleanly.
    assert finished and finished[0][0] == "C3 · tcp:443" and finished[0][1] == 4


def test_measure_tunnel_quality_separates_ttfb_from_transfer_mbps(monkeypatch):
    import io
    import network as _net

    clock = iter([10.0, 12.0, 12.1])  # t0=10.0, t_body=12.0 (2s TLS TTFB), end=12.1 (0.1s transfer)
    monkeypatch.setattr(_net.time, "monotonic", lambda: next(clock))

    class SlowHandshakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(_net.urllib.request, "urlopen", lambda req, timeout=5: SlowHandshakeResp(b"x" * 200_000))
    res = _net.measure_tunnel_quality()
    assert res["ok"] is True
    assert res["ttfb_ms"] >= 1900.0
    # 200,000 bytes in 0.1s transfer = 16.0 Mbps (would be < 0.8 Mbps if TTFB were included).
    assert res["mbps"] >= 10.0


def test_worker_keeps_recording_speed_after_quality_gate_auto_pauses(monkeypatch):
    recorded = []
    finished = []

    class StubApp:
        def post(self, fn, *args, **kwargs):
            fn(*args, **kwargs)

        def job_finished(self, kept, ok, fail):
            finished.append((kept, ok, fail))

        def __getattr__(self, name):
            return lambda *a, **kw: None

    speeds = iter([
        {"ok": True, "mbps": 0.2, "ttfb_ms": 200.0, "error": ""},
        {"ok": True, "mbps": 0.2, "ttfb_ms": 200.0, "error": ""},
        {"ok": True, "mbps": 0.2, "ttfb_ms": 200.0, "error": ""},
        {"ok": True, "mbps": 0.35, "ttfb_ms": 150.0, "error": ""},
    ])
    fake_net = type("NetStub", (), {
        "network_fingerprint": staticmethod(lambda: ("fp_slow", "192.168.1.3")),
        "measure_tunnel_quality": staticmethod(lambda: next(speeds)),
    })
    monkeypatch.setattr(_worker.host, "_net", fake_net, raising=False)
    monkeypatch.setattr(_worker.host.diag, "client_log_offset", lambda: 0)

    class FakeDB:
        def tested_route_keys(self, net_fp=None):
            return set()

        def record_result(self, *args, **kw):
            recorded.append((args, kw))

    w = _worker.WindscribeWorker(StubApp(), "windscribe-cli")
    w.db = FakeDB()
    w.stop_event.wait = lambda _t=None: False
    w.pinger = type("P", (), {"run": staticmethod(lambda h, c: ({"avg": 120, "min": 110, "max": 130, "loss": 0}, None))})()
    w.run_cli = lambda args, timeout=30: (0, "Connection: Connected to C1\n")
    w.wait_for_connection = lambda start, timeout: (True, 1.0)
    w.status_reads_connected = lambda retries=1: True
    w.is_connected_output = lambda out: True
    w.read_status = lambda retries=1: "Connection: Connected to C1\n"
    w.connected_server = lambda out: ""
    w.ensure_disconnected = lambda: True

    routes = [
        {"city": f"C{i}", "node": "", "country": "X", "proto": "tcp", "port": 443, "is_free": True}
        for i in range(4)
    ]
    opts = {
        "routes": routes, "keys": set(), "scoped": False, "resume": False,
        "timeout": 10, "settle": 0, "ping_count": 2, "ping_host": "1.1.1.1",
        "random_cities": False, "quick_find": True, "chaos_mode": False,
        "stop_on_success": True, "quality_check": True, "min_speed_mbps": 0.5,
        "profile_name": "Manual",
    }
    w._run({}, opts)
    assert finished and finished[0][0] == "C3 · tcp:443"
    assert recorded[-1][1]["speed_mbps"] == 0.35


def test_manual_connect_measures_speed_when_quality_check_is_enabled(monkeypatch):
    phases = []
    finished = []

    class StubApp:
        def post(self, fn, *args, **kwargs):
            fn(*args, **kwargs)

        def set_phase(self, idx, state, *args, **kwargs):
            phases.append((idx, state))

        def manual_connect_finished(self, r, connected, **kw):
            finished.append((r, connected, kw))

        def __getattr__(self, name):
            return lambda *a, **kw: None

    fake_net = type("NetStub", (), {
        "measure_tunnel_quality": staticmethod(
            lambda: {"ok": True, "mbps": 4.25, "ttfb_ms": 180.0, "error": ""}
        ),
    })
    monkeypatch.setattr(_worker.host, "_net", fake_net, raising=False)
    monkeypatch.setattr(_worker.host.diag, "client_log_offset", lambda: 0)

    w = _worker.WindscribeWorker(StubApp(), "windscribe-cli")
    w.stop_event.wait = lambda _t=None: False
    w.ensure_disconnected = lambda: True
    w.run_cli = lambda args, timeout=30: (0, "Connected\n")
    w.wait_for_connection = lambda start, timeout: (True, 5.2)
    w.settle_and_ping = lambda h, c, s, exp: (True, {"avg": 180.0, "min": 170.0, "max": 190.0, "loss": 0.0}, None)

    route = {"city": "Montreal", "node": "Expo 67", "country": "Canada East", "proto": "wstunnel", "port": 443}
    w._connect_one(route, 15, ping_host="1.1.1.1", settle=1, ping_count=3, quality_check=True)
    assert (_worker.WindscribeWorker.SPEED, "done") in phases
    assert finished and finished[0][1] is True
    assert finished[0][2]["speed_mbps"] == 4.25

def test_the_operator_separates_two_sims_on_one_hotspot(monkeypatch):
    """A hotspot keeps gateway and local IP when the SIM changes; the operator does not."""
    class FakeSock:
        def connect(self, addr):
            pass

        def getsockname(self):
            return ("192.168.43.10", 54321)

        def close(self):
            pass

    monkeypatch.setattr(net.socket, "socket", lambda *a, **kw: FakeSock())
    monkeypatch.setattr(net, "_default_gateway", lambda: "192.168.43.1")

    monkeypatch.setattr(net, "carrier_identity", lambda probe=True: "as1-mci")
    mci, _ = net.network_fingerprint()
    monkeypatch.setattr(net, "carrier_identity", lambda probe=True: "as2-irancell")
    irancell, _ = net.network_fingerprint()

    assert mci != irancell, "same hotspot, different carrier, must differ"
    # and the local part alone would have called them the same network
    assert net.network_fingerprint(public=False)[0] == net.network_fingerprint(public=False)[0]

def test_the_operator_is_not_dialled_while_the_tunnel_is_up(monkeypatch):
    """Behind the VPN the dial would answer with the server, so the cache is all we may use."""
    def refuse(*a, **kw):
        raise AssertionError("must not dial the internet while connected")

    monkeypatch.setattr(net.urllib.request, "urlopen", refuse)
    net._CARRIER.update(key="as1-mci", at=0.0)   # stale on purpose

    fp, _ = net.network_fingerprint(probe=False)
    assert net.carrier_identity(probe=False) == "as1-mci"
    assert fp

def test_the_carrier_key_is_the_asn_not_the_address(monkeypatch):
    """Both endpoints answer a different shape; either one identifies the operator."""
    import io

    bodies = [
        '{"ip": "5.5.5.5", "asn": "AS197207", "org": "MCCI"}',
        '{"ip": "5.5.5.5", "connection": {"asn": 44244, "org": "Irancell", "isp": "Irancell"}}',
    ]

    def fake_urlopen(url, timeout=None):
        return io.BytesIO(bodies.pop(0).encode("utf-8"))

    monkeypatch.setattr(net.urllib.request, "urlopen", fake_urlopen)
    net._CARRIER.update(key="", at=0.0)
    assert net.carrier_identity() == "as197207"
    net._CARRIER.update(key="", at=0.0)
    assert net.carrier_identity() == "44244"

def test_the_hop_mac_is_read_from_the_arp_table(monkeypatch):
    class Done:
        stdout = "  10.0.0.1           32-32-85-a7-32-80     dynamic"

    monkeypatch.setattr(net.subprocess, "run", lambda *a, **kw: Done())
    assert net.gateway_mac("10.0.0.1") == "32:32:85:a7:32:80"
    assert net.gateway_mac("") == ""


def test_two_boxes_on_the_same_gateway_address_are_different_networks(monkeypatch):
    """Every Android hotspot is 192.168.43.1 and most routers are .1: the MAC is the only key."""
    monkeypatch.setattr(net, "_default_gateway", lambda: "192.168.43.1")
    monkeypatch.setattr(net, "gateway_mac", lambda *a, **kw: "aa:aa:aa:aa:aa:aa")
    phone_a, _ = net.network_fingerprint(public=False)
    monkeypatch.setattr(net, "gateway_mac", lambda *a, **kw: "bb:bb:bb:bb:bb:bb")
    phone_b, _ = net.network_fingerprint(public=False)
    assert phone_a != phone_b

def test_a_failed_operator_lookup_does_not_invent_a_network(monkeypatch):
    """The lookup is best effort; a blank read used to change the key and split one network."""
    monkeypatch.setattr(net, "carrier_identity", lambda probe=True: "")
    monkeypatch.setattr(net, "gateway_mac", lambda *a, **kw: "aa:aa:aa:aa:aa:aa")
    monkeypatch.setattr(net, "_default_gateway", lambda: "192.168.43.1")
    unknown, _ = net.network_fingerprint()
    assert unknown == "aa:aa:aa:aa:aa:aa|?", unknown
    monkeypatch.setattr(net, "carrier_identity", lambda probe=True: "44244")
    known, _ = net.network_fingerprint()
    assert net.same_network(unknown, known), "the row was taken on this very device"


def test_two_operators_on_one_device_are_two_networks(monkeypatch):
    monkeypatch.setattr(net, "gateway_mac", lambda *a, **kw: "aa:aa:aa:aa:aa:aa")
    assert not net.same_network("aa:aa:aa:aa:aa:aa|44244", "aa:aa:aa:aa:aa:aa|197207")
    assert not net.same_network("aa:aa:aa:aa:aa:aa|44244", "bb:bb:bb:bb:bb:bb|44244")
    assert net.same_network("aa:aa:aa:aa:aa:aa|44244", "aa:aa:aa:aa:aa:aa|44244")
    assert not net.same_network("", "aa:aa:aa:aa:aa:aa|44244")
