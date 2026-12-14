"""Network and file plumbing for TunnelScout: config, the server list, and ping.

These three were lifted out of main.py unchanged. The one thing that did change is how they find
their files: CONFIG_FILE and LOCATIONS_FILE are read from `paths` at call time rather than captured
when the class was defined. Tests replace those attributes on `main`
(`monkeypatch.setattr(main, "LOCATIONS_FILE", tmp)`), and a value copied at import time would ignore
the replacement and write to the user's real file.

`paths` is set by main.py to its own module object. That is injection rather than `import main`,
which would be circular: main imports this file for its classes, so this file importing main back
would bind a half-built module whose ConfigManager does not exist yet.

For the same reason the methods dispatch through `paths.LocationManager` rather than naming
`LocationManager` directly. main.py exposes subclasses, and the tests patch those
(`monkeypatch.setattr(main.LocationManager, "_fetch_locations", ...)`); a direct self-reference
here would resolve to this module's base class and quietly ignore the patch.
"""
import datetime
import json
import os
import platform
import re
import socket
import subprocess
import time
import urllib.error
import urllib.request
import uuid

paths = None   # set by main.py right after it defines its path constants

IS_WINDOWS = platform.system() == "Windows"


def hidden_process_kwargs():
    """Keeps console windows from flashing up on Windows."""
    if IS_WINDOWS:
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def ping_command(host, count, reply_timeout_ms, system=None):
    """Command line for the system ping. The flag for the reply timeout differs by platform:
    Windows -w and macOS/BSD -W take milliseconds, Linux -W takes whole seconds."""
    system = system or platform.system()
    if system == "Windows":
        return ["ping", "-n", str(count), "-w", str(reply_timeout_ms), host]
    if system == "Darwin":
        return ["ping", "-c", str(count), "-W", str(reply_timeout_ms), host]
    return ["ping", "-c", str(count), "-W", str(max(1, reply_timeout_ms // 1000)), host]


def valid_ping_host(host):
    """False for an empty host, one with whitespace in it, or one that ping would read as an option."""
    return bool(host) and not host.startswith("-") and not any(c.isspace() for c in host)


# Config
# ---------------------------------------------------------------------------
class ConfigManager:
    @staticmethod
    def default_settings():
        settings = {
            "timeout": "25",
            "settle": "1",
            "ping_host": "1.1.1.1",
            "ping_count": "5",
            "resume": False,
            "selected": [],
            "random_cities": True,
            "chaos_mode": False,
            "stop_on_success": False,
            "quality_check": True,
            "minimize_to_tray": False,
            "parallel_workers": 1,
            "watchdog_enabled": False,
            "minimize_windscribe": True,
            "high_contrast": False,
            "show_free": False,
            "show_favourites": False,
            "starred_routes": [],
            "client_favourites": [],
            "filter_free": False,
            "filter_favourites": False,
            "best_per_country": False,
            "priority_order": list(paths.DEFAULT_PROTOCOLS.keys()),
            "protocols": {},
        }
        for proto, ports in paths.DEFAULT_PROTOCOLS.items():
            settings["protocols"][proto] = {"enabled": True, "ports": {str(p): True for p in ports}}
        return settings

    DEFAULTS_VERSION = 2
    _V1_8_RECOMMENDED_SWITCHES = {
        "resume": False,
        "random_cities": True,
        "chaos_mode": False,
        "stop_on_success": False,
        "quality_check": True,
        "minimize_to_tray": False,
        "watchdog_enabled": False,
        "minimize_windscribe": True,
    }

    @staticmethod
    def load_config():
        default_data = {"saved_profiles": {}, "last_settings": paths.ConfigManager.default_settings(),
                        "cli_path": paths.DEFAULT_CLI, "window": "", "sidebar_open": False,
                        "language": "", "theme": "velvet", "high_contrast": False,
                        "welcome_seen": False, "diagnostics_opt_in": True,
                        "diagnostics_prompted": False, "install_id": "",
                        "defaults_version": ConfigManager.DEFAULTS_VERSION}
        if not os.path.exists(paths.CONFIG_FILE):
            default_data["install_id"] = "ts-" + uuid.uuid4().hex[:8]
            return default_data
        try:
            with open(paths.CONFIG_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if "diagnostics_prompted" not in loaded:
                loaded["diagnostics_opt_in"] = True
            was_ver = loaded.get("defaults_version", 0)
            try:
                was_ver = int(was_ver)
            except (TypeError, ValueError):
                was_ver = 0
            if was_ver < ConfigManager.DEFAULTS_VERSION:
                if loaded.get("high_contrast") is True or loaded.get("theme") == "high_contrast":
                    loaded["theme"] = "high_contrast"
                    loaded["high_contrast"] = True
                elif loaded.get("theme") in (None, "", "dark"):
                    loaded["theme"] = "velvet"
                    loaded["high_contrast"] = False
                loaded["sidebar_open"] = False
                last = loaded.setdefault("last_settings", {})
                if isinstance(last, dict):
                    last.update(ConfigManager._V1_8_RECOMMENDED_SWITCHES)
                loaded["defaults_version"] = ConfigManager.DEFAULTS_VERSION
            for key, val in default_data.items():
                loaded.setdefault(key, val)
            if not (loaded.get("install_id") or "").strip():
                loaded["install_id"] = "ts-" + uuid.uuid4().hex[:8]
            for key, val in default_data["last_settings"].items():
                loaded["last_settings"].setdefault(key, val)
            return loaded
        except OSError as e:
            print(f"Config Load Error: {e}")
            return default_data
        except Exception as e:
            # Damaged or unexpected content. The next save would overwrite it with defaults and lose the
            # saved profiles, so move it aside where it can still be recovered by hand.
            print(f"Config Load Error: {e}")
            try:
                os.replace(paths.CONFIG_FILE, paths.CONFIG_FILE + ".bak")
            except OSError as backup_error:
                print(f"Config Backup Error: {backup_error}")
            return default_data

    @staticmethod
    def save_config(data):
        """Writes to a temporary file first, so a crash or a full disk can't leave a half-written config.json."""
        tmp = paths.CONFIG_FILE + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4)
            os.replace(tmp, paths.CONFIG_FILE)
        except Exception as e:
            print(f"Config Save Error: {e}")
            try:
                os.remove(tmp)
            except OSError:
                pass



# Locations (Windscribe's locations.json)
# ---------------------------------------------------------------------------
class LocationManager:
    @staticmethod
    def load_locations():
        """Returns a flat list of dicts: city, location, country, continent, is_free."""
        locations = []
        if not os.path.exists(paths.LOCATIONS_FILE):
            return locations
        try:
            with open(paths.LOCATIONS_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)

            for _, entry in raw.get("data", {}).get("locations", {}).items():
                country = (entry.get("name") or "Unknown").strip()
                country_code = (entry.get("country_code") or "").strip().lower()
                continent = (entry.get("continent") or "Unknown").strip()

                for pop in entry.get("pops", []):
                    if pop.get("status", 1) != 1:
                        continue  # skip offline/disabled nodes
                    pop_name = (pop.get("name") or "").strip()
                    if not pop_name:
                        continue
                    if " - " in pop_name:
                        city, location = pop_name.split(" - ", 1)
                    else:
                        city, location = pop_name, ""

                    locations.append({
                        "city": city.strip(),
                        "location": location.strip(),
                        "country": country,
                        "country_code": country_code,
                        "continent": continent,
                        # is_premium == 0 means the node does not need a paid plan. A missing field is
                        # treated as paid, so an older server list cannot silently mark everything free.
                        "is_free": pop.get("is_premium") == 0,
                    })
        except Exception as e:
            print(f"Locations Load Error: {e}")
        return locations

    @staticmethod
    def _fetch_locations(url):
        """Downloads and validates one server list, returning its raw bytes. Raises on any problem."""
        req = urllib.request.Request(url, headers={
            "User-Agent": f"{paths.APP_NAME}/{paths.APP_VERSION}", "Accept": "application/json",
            # The same placeholder token windscribe.com's own server list page sends.
            "Authorization": "Bearer 1234"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read(paths.LOCATIONS_MAX_BYTES + 1)
        if len(raw) > paths.LOCATIONS_MAX_BYTES:
            raise ValueError("the response is too large to be a server list")
        data = json.loads(raw.decode("utf-8"))
        locations = data.get("data", {}).get("locations")
        if not isinstance(locations, dict) or not locations:
            raise ValueError("the response did not contain a server list")
        if not any(isinstance(v, dict) and v.get("pops") for v in locations.values()):
            raise ValueError("the server list has no servers in it")
        return raw

    @staticmethod
    def _last_modified(url):
        """The Last-Modified header of `url` via HEAD, or None. HEAD avoids downloading the file."""
        try:
            req = urllib.request.Request(url, method="HEAD", headers={
                "User-Agent": f"{paths.APP_NAME}/{paths.APP_VERSION}", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.headers.get("Last-Modified")               # RFC 1123, always GMT
            if raw:
                return datetime.datetime.strptime(raw, "%a, %d %b %Y %H:%M:%S %Z")
        except Exception:
            pass
        return None

    @staticmethod
    def _mirror_source_time():
        """When the mirrored locations.json was last committed, as a naive UTC datetime, or None.

        The GitHub API names the commit that touched the file and is the accurate answer, but it is
        rate limited to 60 requests an hour per IP, so the Last-Modified header is the fallback. That
        header comes from a HEAD request: the point of this call is to avoid transferring a
        megabyte just to read one date, and downloading the body to read a header defeats it.
        """
        try:
            req = urllib.request.Request(paths.LOCATIONS_GITHUB_API, headers={
                "User-Agent": f"{paths.APP_NAME}/{paths.APP_VERSION}", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                payload = json.loads(resp.read(65536).decode("utf-8", "replace"))
            stamp = payload[0]["commit"]["committer"]["date"]          # "2026-12-02T21:05:36Z"
            return datetime.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            pass
        # jsDelivr first: raw.githubusercontent sends no Last-Modified on some CDN paths.
        for url in (paths.LOCATIONS_MIRRORS[1], paths.LOCATIONS_MIRRORS[0]):
            stamp = paths.LocationManager._last_modified(url)
            if stamp is not None:
                return stamp
        return None

    @staticmethod
    def _local_stamp():
        """mtime of locations.json as a naive UTC datetime, or None when there is no file."""
        try:
            return datetime.datetime.fromtimestamp(os.path.getmtime(paths.LOCATIONS_FILE),
                                                   datetime.timezone.utc).replace(tzinfo=None)
        except OSError:
            return None

    @staticmethod
    def _install(raw):
        tmp = paths.LOCATIONS_FILE + ".tmp"
        with open(tmp, "wb") as f:
            f.write(raw)
        os.replace(tmp, paths.LOCATIONS_FILE)

    @staticmethod
    def download():
        """Fetches the current server list and replaces locations.json.

        The API is tried first: it is the only live source. When it fails - which is the normal case
        on a filtered network, the exact situation this app exists for - the mirror is used, but only
        if it is genuinely newer than what is already on disk. Without that check a blocked API would
        silently replace a fresh list with a mirror that lags it by a day, and "Update list" would
        report success while making the data older. Raises with a message the UI can show.
        """
        try:
            paths.LocationManager._install(paths.LocationManager._fetch_locations(paths.LOCATIONS_URL))
            return
        except Exception as api_error:
            primary_error = api_error

        local = paths.LocationManager._local_stamp()
        remote = paths.LocationManager._mirror_source_time()
        if remote is not None and local is not None and local >= remote:
            raise RuntimeError(
                f"windscribe.com is unreachable and the GitHub copy is not newer "
                f"({remote:%Y-%m-%d %H:%M} UTC vs your {local:%Y-%m-%d %H:%M} UTC); keeping your list")

        last_error = primary_error
        for url in paths.LOCATIONS_MIRRORS:
            try:
                paths.LocationManager._install(paths.LocationManager._fetch_locations(url))
                return
            except Exception as e:
                last_error = e
        raise last_error

    @staticmethod
    def last_updated():
        try:
            return datetime.datetime.fromtimestamp(os.path.getmtime(paths.LOCATIONS_FILE))
        except OSError:
            return None



# Ping - uses the system `ping`, nothing else to install
# ---------------------------------------------------------------------------
class PingRunner:
    # Latency of a reply as an explicit word: "time=12.3 ms" (Linux, macOS, English Windows),
    # "time<1ms" for very fast replies.
    TIME_RE = re.compile(r"\btime\s*[=<]\s*(\d+(?:[.,]\d+)?)", re.IGNORECASE)
    # Localized output translates that word ("Zeit=18ms", "время=12.3 мс"), and Windows prints it in the console
    # OEM code page so it arrives as replacement characters. Then the latency is only findable by shape: the one
    # "=<number>" pair on the line that is neither the sequence number nor the ttl value.
    NUM_AT_RE = re.compile(r"[=<]\s*(\d+(?:[.,]\d+)?)")
    SEQ_AT_RE = re.compile(r"(?:icmp_seq|icmp_req|seq)\s*=\s*\d+", re.IGNORECASE)
    TTL_AT_RE = re.compile(r"\bttl\s*=\s*(\d+)", re.IGNORECASE)

    @staticmethod
    def parse(output):
        """Extracts per-reply latencies. Only lines with a TTL are replies, which also
        keeps the 'Minimum/Maximum/Average' summary line on Windows out of the numbers."""
        times = []
        for line in output.splitlines():
            ttl = paths.PingRunner.TTL_AT_RE.search(line)
            if not ttl:
                continue
            m = paths.PingRunner.TIME_RE.search(line)
            if m:
                times.append(float(m.group(1).replace(",", ".")))
                continue
            # Blank out the sequence number and the ttl value, then the last number left is the latency:
            # Windows writes bytes= before the latency, Linux writes the latency after the ttl.
            masked = paths.PingRunner.SEQ_AT_RE.sub(lambda s: " " * len(s.group(0)), line)
            ttl = paths.PingRunner.TTL_AT_RE.search(masked)      # re-locate: the substitution above shifted offsets
            if not ttl:
                continue
            masked = masked[:ttl.start()] + " " * len(ttl.group(0)) + masked[ttl.end():]
            left = [c for c in paths.PingRunner.NUM_AT_RE.finditer(masked)]
            if left:
                times.append(float(left[-1].group(1).replace(",", ".")))
        return times

    def run(self, host, count=5, reply_timeout_ms=2000):
        """Returns ({"avg", "min", "max", "loss"}, None) or (None, error)."""
        if not valid_ping_host(host):
            return None, "invalid ping host"
        cmd = ping_command(host, count, reply_timeout_ms)
        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=count * (reply_timeout_ms / 1000 + 1) + 5, **hidden_process_kwargs())
        except FileNotFoundError:
            return None, "ping command not found"
        except subprocess.TimeoutExpired:
            return None, "ping timed out"
        except Exception as e:
            return None, str(e)

        times = self.parse(result.stdout)
        if not times:
            return None, "no replies"
        return {
            "avg": sum(times) / len(times),
            "min": min(times),
            "max": max(times),
            "loss": max(0.0, (count - len(times)) / count * 100),  # duplicate replies (DUP!) can exceed count
        }, None


def _default_gateway(timeout=1.0):
    """Best-effort local default gateway IP, empty string if unavailable."""
    try:
        sys_name = platform.system()
        if sys_name == "Windows":
            res = subprocess.run(
                ["route", "print", "0.0.0.0"], capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout, **hidden_process_kwargs())
            m = re.search(r"0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)", res.stdout or "")
            return m.group(1) if m else ""
        if sys_name == "Linux":
            res = subprocess.run(
                ["ip", "route", "show", "default"], capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout)
            m = re.search(r"\bvia\s+(\d+\.\d+\.\d+\.\d+)", res.stdout or "")
            return m.group(1) if m else ""
        if sys_name == "Darwin":
            res = subprocess.run(
                ["route", "-n", "get", "default"], capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout)
            m = re.search(r"gateway:\s*(\d+\.\d+\.\d+\.\d+)", res.stdout or "")
            return m.group(1) if m else ""
    except Exception:
        pass
    return ""


def gateway_mac(gateway, timeout=2.0):
    """The hardware address of the first hop, or "" - what makes a hotspot *that* hotspot.

    Gateway and local address cannot do it: every Android hotspot hands out 192.168.43.1 and
    most home routers are .1, so two networks look identical while their boxes differ.
    """
    if not gateway:
        return ""
    for attempt in (0, 1):
        mac = _arp_lookup(gateway, timeout)
        if mac or attempt:
            return mac
        # Freshly connected routes have no ARP entry yet; one packet is enough to create it.
        try:
            subprocess.run(["ping", "-n", "1", "-w", "300", gateway], capture_output=True,
                           timeout=5, **hidden_process_kwargs())
        except Exception:
            return ""
    return ""


def _arp_lookup(gateway, timeout):
    try:
        out = subprocess.run(["arp", "-a", gateway], capture_output=True, text=True,
                             timeout=timeout, **hidden_process_kwargs()).stdout
    except Exception:
        return ""
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == gateway:
            mac = parts[1].replace("-", ":").lower()
            if re.fullmatch(r"[0-9a-f]{2}(?::[0-9a-f]{2}){5}", mac):
                return mac
    return ""


def network_fingerprint():
    """A stable key for the physical network: the first hop's MAC, or the address pair.

    Only used to tell one connection from another when a result needs to say where it came
    from; the checkbox that used to filter on it is gone, because keeping one row per network
    made a list of routes into a list of connections.
    """
    gateway = _default_gateway()
    hop = gateway_mac(gateway)
    if hop:
        return hop, hop
    local_ip = ""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect((gateway or "1.1.1.1", 80))
            local_ip = sock.getsockname()[0]
        finally:
            sock.close()
    except OSError:
        pass
    parts = [p for p in (local_ip, gateway) if p]
    return "|".join(parts), local_ip or gateway


def probe_https(probe_url="https://www.gstatic.com/generate_204", timeout=3.5):
    """Lightweight HTTPS reachability check through the active route (204/2xx/3xx)."""
    headers = {"User-Agent": "TunnelScout/1.8"}
    t1 = time.monotonic()
    try:
        req = urllib.request.Request(probe_url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = getattr(resp, "status", 204)
            ttfb_ms = (time.monotonic() - t1) * 1000.0
            if 200 <= code < 400:
                return {"ok": True, "mbps": None, "ttfb_ms": round(ttfb_ms, 1), "error": ""}
    except Exception as e:
        return {"ok": False, "mbps": None, "ttfb_ms": None, "error": str(e)}
    return {"ok": False, "mbps": None, "ttfb_ms": None, "error": "unexpected HTTP status"}


def measure_tunnel_quality(
    speed_url="https://speed.cloudflare.com/__down?bytes=600000",
    probe_url="https://www.gstatic.com/generate_204",
    timeout=5.5,
):
    """Measure real HTTPS connectivity and download throughput (Mbps) through the active tunnel."""
    headers = {"User-Agent": "TunnelScout/1.8"}
    t0 = time.monotonic()
    total = 0
    t_body = None
    try:
        req = urllib.request.Request(speed_url, headers=headers)
        with urllib.request.urlopen(req, timeout=min(4.5, float(timeout))) as resp:
            t_body = time.monotonic()
            ttfb_ms = (t_body - t0) * 1000.0
            raw = getattr(getattr(resp, "fp", None), "raw", None)
            sock = getattr(raw, "_sock", None)
            if sock is not None and hasattr(sock, "settimeout"):
                sock.settimeout(min(3.0, float(timeout)))
            wall_deadline = time.perf_counter() + min(3.5, max(1.5, float(timeout) - 1.5))
            while total < 700_000:
                chunk = resp.read(32768)
                if not chunk:
                    break
                total += len(chunk)
                if time.perf_counter() >= wall_deadline:
                    break
        # Measure body transfer separately from DNS/TCP/TLS handshake latency (TTFB)
        # so high-RTT tunnels don't artificially fail throughput probes.
        elapsed = max(0.05, time.monotonic() - t_body)
        mbps = (total * 8.0) / (elapsed * 1_000_000.0)
        if total > 0:
            return {"ok": True, "mbps": round(mbps, 2), "ttfb_ms": round(ttfb_ms, 1), "error": ""}
        err_msg = "empty response"
    except Exception as primary_err:
        if total > 0 and t_body is not None:
            elapsed = max(0.05, time.monotonic() - t_body)
            ttfb_ms = (t_body - t0) * 1000.0
            mbps = (total * 8.0) / (elapsed * 1_000_000.0)
            return {"ok": True, "mbps": round(mbps, 2), "ttfb_ms": round(ttfb_ms, 1), "error": ""}
        err_msg = str(primary_err)

    # Fallback lightweight 204 check so a blocked speedtest CDN alone does not condemn a working route.
    fallback = probe_https(probe_url=probe_url, timeout=min(3.0, timeout))
    if fallback["ok"]:
        return fallback
    return {"ok": False, "mbps": None, "ttfb_ms": None, "error": fallback["error"] or err_msg}


def fetch_coarse_isp_info(timeout=3.0):
    """Best-effort pre-VPN lookup of coarse country, city and ISP/ASN name only (never returns raw IP)."""
    headers = {"User-Agent": "TunnelScout/1.8"}
    endpoints = (
        ("http://ip-api.com/json/?fields=status,country,city,isp,as",
         lambda d: (d.get("country", ""), d.get("city", ""), d.get("isp", "") or d.get("as", ""))),
        ("https://ipwho.is/",
         lambda d: (d.get("country", ""), d.get("city", ""),
                    (d.get("connection") or {}).get("isp", "") or (d.get("connection") or {}).get("org", ""))),
    )
    for url, extractor in endpoints:
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read(8192).decode("utf-8", errors="replace"))
            if isinstance(data, dict):
                country, city, isp = extractor(data)
                if country or city or isp:
                    return {
                        "country": str(country or "").strip(),
                        "city": str(city or "").strip(),
                        "isp": str(isp or "").strip(),
                    }
        except Exception:
            continue
    return {"country": "", "city": "", "isp": ""}


