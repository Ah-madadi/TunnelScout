"""Zero-permission network identification (no CMD flash), ping runner, HTTPS quality probe, and coarse ISP lookup."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import platform
import re
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from tunnelscout import APP_NAME, APP_VERSION
from tunnelscout.core.models import NetworkInfo

IS_WINDOWS = platform.system() == "Windows"
IS_LINUX = platform.system() == "Linux"
IS_MACOS = platform.system() == "Darwin"

_VPN_ADAPTER_TOKENS = (
    "windscribe",
    "wireguard",
    "wintun",
    "tap-windows",
    "openvpn",
    "tun",
    "utun",
    "wg",
    "nordlynx",
    "mullvad",
    "proton",
    "tailscale",
    "zerotier",
    "loopback",
    "virtualbox",
    "vmware",
    "hyper-v",
)


def hidden_process_kwargs() -> dict[str, Any]:
    if IS_WINDOWS:
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def is_vpn_or_virtual_iface(name: str) -> bool:
    low = (name or "").strip().lower()
    if not low:
        return False
    return any(tok in low for tok in _VPN_ADAPTER_TOKENS)


# ---------------------------------------------------------------------------
# Zero-CMD-window, zero-location-permission physical network identification
# ---------------------------------------------------------------------------

def _windows_physical_network() -> tuple[str, str, str, str]:
    """Return `(gateway_ip, gateway_mac, local_mac, iface_name)` via iphlpapi.dll (zero subprocesses)."""
    import ctypes.wintypes as wt

    iphlp = ctypes.windll.iphlpapi

    class MIB_IPFORWARDROW(ctypes.Structure):
        _fields_ = [
            ("dwForwardDest", wt.DWORD),
            ("dwForwardMask", wt.DWORD),
            ("dwForwardPolicy", wt.DWORD),
            ("dwForwardNextHop", wt.DWORD),
            ("dwForwardIfIndex", wt.DWORD),
            ("dwForwardType", wt.DWORD),
            ("dwForwardProto", wt.DWORD),
            ("dwForwardAge", wt.DWORD),
            ("dwForwardNextHopAS", wt.DWORD),
            ("dwForwardMetric1", wt.DWORD),
            ("dwForwardMetric2", wt.DWORD),
            ("dwForwardMetric3", wt.DWORD),
            ("dwForwardMetric4", wt.DWORD),
            ("dwForwardMetric5", wt.DWORD),
        ]

    class MIB_IFROW(ctypes.Structure):
        _fields_ = [
            ("wszName", wt.WCHAR * 256),
            ("dwIndex", wt.DWORD),
            ("dwType", wt.DWORD),
            ("dwMtu", wt.DWORD),
            ("dwSpeed", wt.DWORD),
            ("dwPhysAddrLen", wt.DWORD),
            ("bPhysAddr", ctypes.c_ubyte * 8),
            ("dwAdminStatus", wt.DWORD),
            ("dwOperStatus", wt.DWORD),
            ("dwLastChange", wt.DWORD),
            ("dwInOctets", wt.DWORD),
            ("dwInUcastPkts", wt.DWORD),
            ("dwInNUcastPkts", wt.DWORD),
            ("dwInDiscards", wt.DWORD),
            ("dwInErrors", wt.DWORD),
            ("dwInUnknownProtos", wt.DWORD),
            ("dwOutOctets", wt.DWORD),
            ("dwOutUcastPkts", wt.DWORD),
            ("dwOutNUcastPkts", wt.DWORD),
            ("dwOutDiscards", wt.DWORD),
            ("dwOutErrors", wt.DWORD),
            ("dwOutQLen", wt.DWORD),
            ("dwDescrLen", wt.DWORD),
            ("bDescr", ctypes.c_ubyte * 256),
        ]

    sz = wt.ULONG(0)
    iphlp.GetIpForwardTable(None, ctypes.byref(sz), True)
    if sz.value == 0:
        return "", "", "", ""
    buf = (ctypes.c_ubyte * sz.value)()
    if iphlp.GetIpForwardTable(buf, ctypes.byref(sz), True) != 0:
        return "", "", "", ""

    row_size = ctypes.sizeof(MIB_IPFORWARDROW)
    num_entries = struct.unpack_from("<I", bytes(buf), 0)[0]
    candidates: list[tuple[int, int, str]] = []
    for i in range(num_entries):
        off = 4 + i * row_size
        if off + row_size > sz.value:
            break
        row = MIB_IPFORWARDROW.from_buffer_copy(buf, off)
        if row.dwForwardDest == 0 and row.dwForwardMask == 0 and row.dwForwardNextHop != 0:
            gw_ip = socket.inet_ntoa(struct.pack("<I", row.dwForwardNextHop))
            candidates.append((int(row.dwForwardMetric1), int(row.dwForwardIfIndex), gw_ip))

    candidates.sort(key=lambda x: x[0])
    for _, if_idx, gw_ip in candidates:
        if_row = MIB_IFROW()
        if_row.dwIndex = if_idx
        if iphlp.GetIfEntry(ctypes.byref(if_row)) != 0:
            continue
        descr_len = min(int(if_row.dwDescrLen), 256)
        descr = bytes(if_row.bDescr[:descr_len]).decode("utf-8", "replace").rstrip("\x00").strip()
        # Skip tunnel/virtual interfaces (dwType 23=PPP, 131=Tunnel) and VPN adapters by name
        if if_row.dwType in (23, 131, 24) or is_vpn_or_virtual_iface(descr):
            continue
        phys_len = min(int(if_row.dwPhysAddrLen), 8)
        local_mac = ":".join(f"{b:02x}" for b in bytes(if_row.bPhysAddr[:phys_len])) if phys_len else ""
        gw_mac = ""
        try:
            dest_ip = struct.unpack("<I", socket.inet_aton(gw_ip))[0]
            arp_buf = (ctypes.c_ubyte * 8)()
            arp_len = wt.ULONG(8)
            if iphlp.SendARP(dest_ip, 0, arp_buf, ctypes.byref(arp_len)) == 0 and arp_len.value > 0:
                gw_mac = ":".join(f"{b:02x}" for b in bytes(arp_buf[: arp_len.value]))
        except Exception:
            gw_mac = ""
        return gw_ip, gw_mac, local_mac, descr

    return "", "", "", ""


def _linux_physical_network(
    proc_route: Path = Path("/proc/net/route"),
    proc_arp: Path = Path("/proc/net/arp"),
    sys_net: Path = Path("/sys/class/net"),
) -> tuple[str, str, str, str]:
    """Read Linux physical default route & ARP directly from /proc and /sys (zero subprocesses)."""
    if not proc_route.is_file():
        return "", "", "", ""
    candidates: list[tuple[int, str, str]] = []
    for line in proc_route.read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
        cols = line.split()
        if len(cols) < 8:
            continue
        iface, dest, gw_hex, flags_hex, _, _, metric_s, mask = cols[:8]
        if dest != "00000000" or mask != "00000000" or is_vpn_or_virtual_iface(iface):
            continue
        try:
            if not (int(flags_hex, 16) & 0x2):  # RTF_GATEWAY
                continue
            metric = int(metric_s)
            raw_gw = bytes.fromhex(gw_hex)
            gw_ip = socket.inet_ntoa(raw_gw[::-1]) if sys.byteorder == "little" else socket.inet_ntoa(raw_gw)
        except Exception:
            continue
        candidates.append((metric, iface, gw_ip))

    if not candidates:
        return "", "", "", ""
    candidates.sort(key=lambda x: x[0])
    _, iface, gw_ip = candidates[0]

    local_mac = ""
    mac_file = sys_net / iface / "address"
    if mac_file.is_file():
        local_mac = mac_file.read_text(encoding="utf-8", errors="replace").strip().lower()

    gw_mac = ""
    if proc_arp.is_file():
        for line in proc_arp.read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 6 and parts[0] == gw_ip and parts[5] == iface:
                cand = parts[3].lower()
                if cand != "00:00:00:00:00:00":
                    gw_mac = cand
                break
    return gw_ip, gw_mac, local_mac, iface


def _macos_physical_network() -> tuple[str, str, str, str]:
    """Read macOS default non-VPN route without CoreWLAN/Location permission."""
    try:
        res = subprocess.run(
            ["route", "-n", "get", "default"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=1.5,
        )
        out = res.stdout or ""
        gw_m = re.search(r"gateway:\s*(\d+\.\d+\.\d+\.\d+)", out)
        if_m = re.search(r"interface:\s*(\S+)", out)
        gw_ip = gw_m.group(1) if gw_m else ""
        iface = if_m.group(1) if if_m else ""
        if is_vpn_or_virtual_iface(iface):
            return "", "", "", ""
        gw_mac = ""
        if gw_ip:
            arp_out = subprocess.run(
                ["arp", "-n", gw_ip],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=1.5,
            ).stdout
            m = re.search(r"\bat\s+([0-9a-f:]+)\b", arp_out or "", re.I)
            if m and m.group(1) != "(incomplete)":
                gw_mac = m.group(1).lower()
        return gw_ip, gw_mac, "", iface
    except Exception:
        return "", "", "", ""


def detect_physical_network() -> NetworkInfo:
    """Identify the active physical network without Location Permission or CMD popups."""
    gw_ip = gw_mac = local_mac = iface = ""
    try:
        if IS_WINDOWS:
            gw_ip, gw_mac, local_mac, iface = _windows_physical_network()
        elif IS_LINUX:
            gw_ip, gw_mac, local_mac, iface = _linux_physical_network()
        elif IS_MACOS:
            gw_ip, gw_mac, local_mac, iface = _macos_physical_network()
    except Exception:
        pass

    if gw_mac:
        raw_sig = f"gwmac|{gw_mac}"
    elif gw_ip or local_mac or iface:
        raw_sig = f"link|{iface}|{local_mac}|{gw_ip}"
    else:
        return NetworkInfo(net_fp="", iface_hint="", gateway_ip="")

    digest = hashlib.sha256(raw_sig.encode("utf-8")).hexdigest()[:12]
    net_fp = f"v2:{digest}"
    return NetworkInfo(
        net_fp=net_fp,
        iface_hint=iface,
        gateway_ip=gw_ip,
    )


def same_network(a: str | None, b: str | None) -> bool:
    return bool(a and b and a == b)


# ---------------------------------------------------------------------------
# System Ping & HTTPS Quality Probes
# ---------------------------------------------------------------------------

def ping_command(host: str, count: int, reply_timeout_ms: int, system: str | None = None) -> list[str]:
    sys_name = system or platform.system()
    if sys_name == "Windows":
        return ["ping", "-n", str(count), "-w", str(reply_timeout_ms), host]
    if sys_name == "Darwin":
        return ["ping", "-c", str(count), "-W", str(reply_timeout_ms), host]
    return ["ping", "-c", str(count), "-W", str(max(1, reply_timeout_ms // 1000)), host]


def valid_ping_host(host: str) -> bool:
    return bool(host) and not host.startswith("-") and not any(c.isspace() for c in host)


class PingRunner:
    TIME_RE = re.compile(r"\btime\s*[=<]\s*(\d+(?:[.,]\d+)?)", re.IGNORECASE)
    NUM_AT_RE = re.compile(r"[=<]\s*(\d+(?:[.,]\d+)?)")
    SEQ_AT_RE = re.compile(r"(?:icmp_seq|icmp_req|seq)\s*=\s*\d+", re.IGNORECASE)
    TTL_AT_RE = re.compile(r"\bttl\s*=\s*(\d+)", re.IGNORECASE)

    @classmethod
    def parse(cls, output: str) -> list[float]:
        times: list[float] = []
        for line in output.splitlines():
            ttl = cls.TTL_AT_RE.search(line)
            if not ttl:
                continue
            m = cls.TIME_RE.search(line)
            if m:
                times.append(float(m.group(1).replace(",", ".")))
                continue
            masked = cls.SEQ_AT_RE.sub(lambda s: " " * len(s.group(0)), line)
            ttl = cls.TTL_AT_RE.search(masked)
            if not ttl:
                continue
            masked = masked[: ttl.start()] + " " * len(ttl.group(0)) + masked[ttl.end() :]
            left = list(cls.NUM_AT_RE.finditer(masked))
            if left:
                times.append(float(left[-1].group(1).replace(",", ".")))
        return times

    def run(
        self,
        host: str,
        count: int = 5,
        reply_timeout_ms: int = 2000,
        stop_check: Callable[[], bool] | None = None,
    ) -> tuple[dict[str, float] | None, str | None]:
        if not valid_ping_host(host):
            return None, "invalid ping host"
        if stop_check is not None and stop_check():
            return None, "stopped"
        cmd = ping_command(host, count, reply_timeout_ms)
        total_timeout = count * (reply_timeout_ms / 1000 + 1) + 5
        stdout = ""
        if stop_check is not None:
            out_path = ""
            try:
                fd, out_path = tempfile.mkstemp(prefix="ts_ping_", suffix=".log")
                os.close(fd)
                deadline = time.monotonic() + total_timeout
                with open(out_path, "w", encoding="utf-8", errors="replace") as out_f:
                    proc = subprocess.Popen(
                        cmd,
                        stdout=out_f,
                        stderr=subprocess.STDOUT,
                        **hidden_process_kwargs(),
                    )
                    while proc.poll() is None:
                        if stop_check():
                            try:
                                proc.kill()
                                proc.wait(timeout=2)
                            except Exception:
                                pass
                            return None, "stopped"
                        if time.monotonic() >= deadline:
                            try:
                                proc.kill()
                                proc.wait(timeout=2)
                            except Exception:
                                pass
                            return None, "ping timed out"
                        time.sleep(0.15)
                stdout = Path(out_path).read_text(encoding="utf-8", errors="replace")
            except FileNotFoundError:
                return None, "ping command not found"
            except Exception as exc:
                return None, str(exc)
            finally:
                if out_path:
                    try:
                        os.remove(out_path)
                    except OSError:
                        pass
        else:
            try:
                result = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=total_timeout,
                    **hidden_process_kwargs(),
                )
                stdout = result.stdout
            except FileNotFoundError:
                return None, "ping command not found"
            except subprocess.TimeoutExpired:
                return None, "ping timed out"
            except Exception as exc:
                return None, str(exc)

        times = self.parse(stdout)
        if not times:
            return None, "no replies"
        return {
            "avg": sum(times) / len(times),
            "min": min(times),
            "max": max(times),
            "loss": max(0.0, (count - len(times)) / count * 100.0),
        }, None


def build_ssl_context() -> ssl.SSLContext:
    """Return an SSLContext that finds Linux system CA bundles in frozen builds."""
    ctx = ssl.create_default_context()
    if IS_LINUX and not os.environ.get("SSL_CERT_FILE"):
        for ca in (
            "/etc/ssl/certs/ca-certificates.crt",
            "/etc/pki/tls/certs/ca-bundle.crt",
            "/etc/ssl/ca-bundle.pem",
            "/etc/pki/tls/cert.pem",
            "/etc/ssl/cert.pem",
        ):
            if os.path.isfile(ca):
                try:
                    ctx = ssl.create_default_context(cafile=ca)
                except Exception:
                    pass
                break
    return ctx


def _is_dns_error(err: Any) -> bool:
    text = str(err or "").lower()
    return any(
        needle in text
        for needle in (
            "getaddrinfo failed",
            "errno 11001",
            "name or service not known",
            "temporary failure in name resolution",
            "nodename nor servname",
            "dns lookup failed",
        )
    )


def _is_ssl_error(err: Any) -> bool:
    text = str(err or "").lower()
    return any(
        needle in text
        for needle in (
            "certificate_verify_failed",
            "certificate verify failed",
            "unable to get local issuer certificate",
            "ssl certificate error",
            "ssl:",
        )
    )


def probe_https(
    probe_url: str = "https://www.gstatic.com/generate_204",
    timeout: float = 3.5,
) -> dict[str, Any]:
    headers = {"User-Agent": f"{APP_NAME}/{APP_VERSION}"}
    t1 = time.monotonic()
    try:
        req = urllib.request.Request(probe_url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout, context=build_ssl_context()) as resp:
            code = getattr(resp, "status", 204)
            ttfb_ms = (time.monotonic() - t1) * 1000.0
            if 200 <= code < 400:
                return {"ok": True, "mbps": None, "ttfb_ms": round(ttfb_ms, 1), "error": ""}
    except Exception as exc:
        if _is_dns_error(exc):
            return {"ok": False, "mbps": None, "ttfb_ms": None, "error": "DNS lookup failed", "dns_error": True}
        if _is_ssl_error(exc):
            return {"ok": False, "mbps": None, "ttfb_ms": None, "error": "SSL certificate error", "ssl_error": True}
        return {"ok": False, "mbps": None, "ttfb_ms": None, "error": str(exc)}
    return {"ok": False, "mbps": None, "ttfb_ms": None, "error": "unexpected HTTP status"}


def measure_tunnel_quality(
    speed_url: str = "https://speed.cloudflare.com/__down?bytes=600000",
    probe_url: str = "https://www.gstatic.com/generate_204",
    timeout: float = 5.5,
    stop_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    if stop_check is not None and stop_check():
        return {"ok": False, "mbps": None, "ttfb_ms": None, "error": "stopped"}
    headers = {"User-Agent": f"{APP_NAME}/{APP_VERSION}"}
    t0 = time.monotonic()
    total = 0
    t_body: float | None = None
    try:
        req = urllib.request.Request(speed_url, headers=headers)
        with urllib.request.urlopen(req, timeout=min(4.5, float(timeout)), context=build_ssl_context()) as resp:
            t_body = time.monotonic()
            ttfb_ms = (t_body - t0) * 1000.0
            raw = getattr(getattr(resp, "fp", None), "raw", None)
            sock = getattr(raw, "_sock", None)
            if sock is not None and hasattr(sock, "settimeout"):
                sock.settimeout(min(3.0, float(timeout)))
            wall_deadline = time.perf_counter() + min(3.5, max(1.5, float(timeout) - 1.5))
            while total < 700_000:
                if stop_check is not None and stop_check():
                    return {"ok": False, "mbps": None, "ttfb_ms": None, "error": "stopped"}
                chunk = resp.read(32768)
                if not chunk:
                    break
                total += len(chunk)
                if time.perf_counter() >= wall_deadline:
                    break
        elapsed = max(0.05, time.monotonic() - t_body)
        mbps = (total * 8.0) / (elapsed * 1_000_000.0)
        if total > 0:
            return {"ok": True, "mbps": round(mbps, 2), "ttfb_ms": round(ttfb_ms, 1), "error": ""}
        err_msg = "empty response"
    except Exception as primary_err:
        if stop_check is not None and stop_check():
            return {"ok": False, "mbps": None, "ttfb_ms": None, "error": "stopped"}
        if total > 0 and t_body is not None:
            elapsed = max(0.05, time.monotonic() - t_body)
            ttfb_ms = (t_body - t0) * 1000.0
            mbps = (total * 8.0) / (elapsed * 1_000_000.0)
            return {"ok": True, "mbps": round(mbps, 2), "ttfb_ms": round(ttfb_ms, 1), "error": ""}
        err_msg = str(primary_err)

    if stop_check is not None and stop_check():
        return {"ok": False, "mbps": None, "ttfb_ms": None, "error": "stopped"}
    fallback = probe_https(probe_url=probe_url, timeout=min(3.0, timeout))
    if fallback["ok"]:
        return fallback
    # Windscribe DNS can settle slightly after ICMP ping passes; retry once before marking DNS unknown.
    if fallback.get("dns_error") or _is_dns_error(err_msg):
        if stop_check is not None and stop_check():
            return {"ok": False, "mbps": None, "ttfb_ms": None, "error": "stopped"}
        time.sleep(0.8)
        if stop_check is not None and stop_check():
            return {"ok": False, "mbps": None, "ttfb_ms": None, "error": "stopped"}
        retry_probe = probe_https(probe_url=probe_url, timeout=min(3.0, timeout))
        if retry_probe["ok"]:
            return retry_probe
        if retry_probe.get("dns_error"):
            return {"ok": False, "mbps": None, "ttfb_ms": None, "error": "DNS lookup failed", "dns_error": True}
        return retry_probe
    if fallback.get("ssl_error") or _is_ssl_error(err_msg):
        return {"ok": False, "mbps": None, "ttfb_ms": None, "error": "SSL certificate error", "ssl_error": True}
    return {"ok": False, "mbps": None, "ttfb_ms": None, "error": fallback["error"] or err_msg}


def _format_asn(raw: Any) -> str:
    val = str(raw or "").strip()
    if not val:
        return ""
    if val.isdigit():
        return f"AS{val}"
    m = re.match(r"^(AS\d+)\b", val, re.I)
    return m.group(1).upper() if m else val


def is_vpn_active_or_transitioning(status_raw: str) -> bool:
    """Return True unless Windscribe CLI explicitly reports a clean Disconnected state."""
    from tunnelscout.core import diagnostics as diag

    raw = (status_raw or "").strip()
    if not raw:
        return True
    parsed = diag.parse_cli_status(raw)
    if parsed.get("connected") or parsed.get("transient"):
        return True
    return not bool(parsed.get("explicit_disconnected"))


def fetch_coarse_isp_info(timeout: float = 3.0) -> dict[str, str]:
    """Best-effort pre-VPN lookup of coarse country, city, ISP and ASN only (never raw IP)."""
    headers = {"User-Agent": f"{APP_NAME}/{APP_VERSION}"}
    endpoints = (
        (
            "https://ipwho.is/",
            lambda d: (
                d.get("country", ""),
                d.get("city", ""),
                (d.get("connection") or {}).get("isp", "") or (d.get("connection") or {}).get("org", ""),
                _format_asn((d.get("connection") or {}).get("asn", "")),
            ),
        ),
        (
            "http://ip-api.com/json/?fields=status,country,city,isp,as",
            lambda d: (
                d.get("country", ""),
                d.get("city", ""),
                d.get("isp", "") or d.get("as", ""),
                _format_asn(d.get("as", "")),
            ),
        ),
    )
    for url, extractor in endpoints:
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout, context=build_ssl_context()) as resp:
                data = json.loads(resp.read(8192).decode("utf-8", errors="replace"))
            if isinstance(data, dict):
                country, city, isp, asn = extractor(data)
                if country or city or isp:
                    return {
                        "country": str(country or "").strip(),
                        "city": str(city or "").strip(),
                        "isp": str(isp or "").strip(),
                        "asn": str(asn or "").strip(),
                    }
        except Exception:
            continue
    return {"country": "", "city": "", "isp": "", "asn": ""}


def fetch_isp_if_vpn_disconnected(
    probe_status_fn: Callable[[], str],
    *,
    is_busy_fn: Callable[[], bool] | None = None,
    fetch_fn: Callable[[float], dict[str, str]] | None = None,
    timeout: float = 3.0,
) -> dict[str, str] | None:
    """Query coarse real ISP only when VPN explicitly reports Disconnected before AND after."""
    if is_busy_fn is not None and is_busy_fn():
        return None
    if is_vpn_active_or_transitioning(probe_status_fn()):
        return None
    fetcher = fetch_fn or fetch_coarse_isp_info
    info = fetcher(timeout)
    if is_busy_fn is not None and is_busy_fn():
        return None
    if is_vpn_active_or_transitioning(probe_status_fn()):
        return None
    if not (info and (info.get("isp") or info.get("country") or info.get("city"))):
        return None
    return {
        "country": str(info.get("country") or "").strip(),
        "city": str(info.get("city") or "").strip(),
        "isp": str(info.get("isp") or "").strip(),
        "asn": str(info.get("asn") or "").strip(),
    }
