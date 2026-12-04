import os
import sys

# PyInstaller --noconsole stream redirect fix
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

import csv  # noqa: F401  (kept on main for test monkeypatching of csv.writer)
import ctypes
import datetime
import json
import platform
import queue
import random
import re
import shutil
import subprocess
import threading
import tempfile
import time
import tkinter as tk
import urllib.request
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

import customtkinter as ctk

import db as _db
import diagnostics as diag
import i18n
from i18n import num, t, vis

APP_NAME = "TunnelScout"
APP_VERSION = "1.2.0"

# ---------------------------------------------------------------------------
# Theme
# ---------------------------------------------------------------------------
ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

BG = "#0B0D10"
SIDEBAR = "#101318"
CARD = "#12151A"
INPUT = "#161A20"
DEEP = "#0E1014"
ROW = "#141820"
ROW_ALT = "#15191F"
BORDER = "#1F242C"
BORDER_2 = "#262C35"
HOVER = "#1C222B"
TEXT = "#E8EAED"
TEXT_2 = "#AEB6C1"
MUTED = "#8E97A3"
DIM = "#5B6470"
ACCENT = "#7CC4FF"
ACCENT_HOVER = "#9BD2FF"
ON_ACCENT = "#0B0D10"
ACCENT_SOFT = "#18212C"
ACCENT_LINE = "#2E3B4C"
CHIP = "#1A2330"
CHIP_TEXT = "#A9D8FF"
SELECTED = "#1E2B3B"
GOOD = "#6EE7A8"
GOOD_SOFT = "#12201B"
GOOD_LINE = "#1E3A2E"
GOOD_TEXT = "#B7F0D2"
WARN = "#FBBF24"
WARN_SOFT = "#2A2312"
WARN_TEXT = "#FCD98A"
BAD = "#F87171"
BAD_SOFT = "#2A1517"
BAD_LINE = "#5A2A2E"
BAD_TEXT = "#FFB4B4"
BAD_HOVER = "#3A1C1F"
REC_BG = "#111A22"
REC_LINE = "#23364A"

IS_WINDOWS = platform.system() == "Windows"

# Resolved in init_fonts() once Tk is running; these are the fallbacks.
SANS = "Segoe UI" if IS_WINDOWS else "Helvetica"
MONO = "Consolas" if IS_WINDOWS else "Courier"
ICON_FONT = None

ICONS = {"globe": "\uE774", "list": "\uE8FD", "sliders": "\uE713", "save": "\uE74E", "delete": "\uE74D",
         "up": "\uE70E", "down": "\uE70D", "menu": "\uE700", "collapse": "\uE76B",
         "refresh": "\uE72C"}
ICON_FALLBACK = {"globe": "◎", "list": "≡", "sliders": "⚙", "save": "S", "delete": "✕",
                 "up": "▲", "down": "▼", "menu": "≡", "collapse": "‹", "refresh": "↻"}

PROTO_NAMES = {"wireguard": "WireGuard", "ikev2": "IKEv2", "udp": "UDP", "tcp": "TCP",
               "stealth": "Stealth", "wstunnel": "WStunnel"}

# A dead VPN engine is recoverable by restarting Windscribe, but only so many times in one run: past
# this point the client is broken in a way a restart does not fix and the queue should not spin.
MAX_STUCK_RECOVERIES = 3

# With the GUI process dead the CLI does not fail, it blocks - every call burns its full timeout. Two
# such calls in a row is the same dead end as the Error-6 status text, so recovery treats them alike
# instead of retrying until the user gives up.
HUNG_TIMEOUT_STREAK = 2

# How long to wait before deciding Windscribe dropped a connect request instead of trying it. The
# client shows "Connecting to <city>" within a second or two when it is really working on it; a modal
# dialog (or a client still starting up) means the request is silently discarded.
DROPPED_REQUEST_GRACE = 6
# When a connection is still being confirmed at the deadline, wait a little longer rather than
# calling it a timeout: a handshake that lands at 24s of a 25s budget is a route that works, and
# three consecutive confirmation polls are the reason it can arrive that late at all.
CONNECT_GRACE_SECONDS = 4

# Windscribe's own tunnel test runs for about 14 seconds after the interface is up, and its outcome is
# the client's verdict on the route. While it is running the user's timeout is not a reason to stop:
# measured on this machine, a route that works ("Cleveland - King James", ikev2:500) needed 53 seconds
# end to end and was being cut off at 30, and a route that fails drops out at ~18. The window is
# counted from the last "checking" reading, so a fresh test extends it.
TUNNEL_TEST_GRACE = 20
# Backstop for one route, whatever the status says. Without it a client that sits in "checking" for
# ever - a stuck service, a wedged GUI - would hold up a run of thousands of tests indefinitely.
MAX_ROUTE_SECONDS = 120

# A bare "Connecting" is Windscribe saying it let go of the server it was told to use. It is not
# instant bad news - a route that works was measured dipping into it for ~2s before resuming its
# tunnel test - but once the word persists the client has nothing left to try and the route is dead.
# Three readings is longer than that dip and far shorter than waiting out a timeout.
DROPPED_SERVER_READS = 3

DEFAULT_PROTOCOLS = {
    "wireguard": [443, 80, 53, 123, 1194, 65142],
    "ikev2": [500],
    "udp": [443, 80, 53, 123, 1194, 54783],
    "tcp": [443, 587, 21, 22, 80, 123, 143, 3306, 8080, 54783, 1194],
    "stealth": [443, 587, 21, 22, 80, 123, 143, 3306, 8080, 54783, 8443],
    "wstunnel": [443],
}

if getattr(sys, "frozen", False):
    APP_PATH = os.path.dirname(sys.executable)
else:
    APP_PATH = os.path.dirname(os.path.abspath(__file__))

DB_FILE = os.path.join(APP_PATH, "windscribe_results.db")
CONFIG_FILE = os.path.join(APP_PATH, "config.json")
LOCATIONS_FILE = os.path.join(APP_PATH, "locations.json")
REPORTS_DIR = os.path.join(APP_PATH, "reports")
LOG_FILE = os.path.join(APP_PATH, "tunnelscout.log")
LOG_MAX_BYTES = 2 * 1024 * 1024   # one rotated copy is kept; a run's log is a few hundred KB

DEFAULT_CLI = r"C:\Program Files\Windscribe\windscribe-cli.exe" if IS_WINDOWS else "windscribe-cli"
# The public server list that windscribe.com/vpn-servers loads; same format as locations.json.
LOCATIONS_URL = "https://api.windscribe.com/WebsiteStatus"
# The mirrors serve the copy the daily updater commits, so they are a real alternative source and not
# just a retry: the API is blocked on exactly the networks this app exists for. They can lag the API by
# up to a day, which is why download() checks their age before replacing a local file.
LOCATIONS_MIRRORS = (
    "https://raw.githubusercontent.com/Ah-madadi/TunnelScout/main/locations.json",
    "https://cdn.jsdelivr.net/gh/Ah-madadi/TunnelScout@main/locations.json",
)
# Last commit that touched locations.json on main: the age of what the mirrors are serving.
LOCATIONS_GITHUB_API = ("https://api.github.com/repos/Ah-madadi/TunnelScout/commits"
                        "?path=locations.json&per_page=1")
LOCATIONS_MAX_BYTES = 10 * 1024 * 1024  # a real list is around 1 MB; anything far larger is not a server list

# Protocols whose transport is TCP. Only these have a meaningful port in the server list; the UDP-based
# ones (WireGuard, IKEv2, UDP) are addressed by the client itself. Kept for reference by the tests.
TCP_PROTOCOLS = ("tcp", "stealth", "wstunnel")

def _font_dir():
    """Where the bundled fonts live, in source and in a frozen build."""
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "assets", "fonts")


def _register_bundled_fonts():
    """Loads Vazirmatn for this process only, so the user's font list is never touched.

    FR_PRIVATE (0x10) is what keeps it local: AddFontResourceEx makes the face visible to this
    process and nothing else, so an uninstall cannot leave a stale family behind.
    """
    folder = _font_dir()
    if not os.path.isdir(folder):
        return []
    loaded = []
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith((".ttf", ".otf")):
            continue
        path = os.path.join(folder, name)
        try:
            if IS_WINDOWS:
                if ctypes.windll.gdi32.AddFontResourceExW(path, 0x10, 0):
                    loaded.append(path)
            else:
                # Tk reads the family by name on other platforms once the file is installed; on
                # Linux/macOS we simply fall back to the system list rather than shelling out.
                loaded.append(path)
        except Exception:
            pass
    return loaded


def init_fonts(root):
    global SANS, MONO, ICON_FONT
    _register_bundled_fonts()
    families = set(tkfont.families(root))
    if i18n.LANG == "fa":
        # Vazirmatn first: it carries every Persian glyph itself, so Tk never has to splice in a
        # fallback font mid-word - which is exactly what reorders RTL text.
        SANS = next((f for f in ("Vazirmatn", "Vazirmatn Medium", "Segoe UI", "Tahoma", "DejaVu Sans")
                     if f in families), SANS)
        MONO = SANS
    else:
        SANS = next((f for f in ("IBM Plex Sans", "Segoe UI", "Helvetica Neue", "DejaVu Sans") if f in families),
                    SANS)
        MONO = next((f for f in ("IBM Plex Mono", "Cascadia Mono", "Consolas", "Menlo", "DejaVu Sans Mono")
                     if f in families), MONO)
    ICON_FONT = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in families), None)


def sans(size, bold=False):
    return (SANS, size, "bold") if bold else (SANS, size)


def mono(size, bold=False):
    return (MONO, size, "bold") if bold else (MONO, size)


def icon(name):
    return ICONS[name] if ICON_FONT else ICON_FALLBACK[name]


def icon_font(size=13):
    return (ICON_FONT or SANS, size)


# Every on/off switch on the Options panel: (widget attribute, settings key).
# gather_config_data and apply_config_to_ui both walk this one list, so a switch cannot be
# drawn in the UI and then silently dropped on save - which is what happened to "Shuffle
# every test" (sw_chaos): it was restored on load but never written, so it always came back off.
SWITCH_SETTINGS = (
    ("sw_resume", "resume"),
    ("sw_random_cities", "random_cities"),
    ("sw_chaos", "chaos_mode"),
    ("sw_stop_success", "stop_on_success"),
)


def hidden_process_kwargs():
    """Keeps console windows from flashing up on Windows."""
    if IS_WINDOWS:
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def resolve_cli(path):
    """Returns a usable path to windscribe-cli, or None."""
    path = (path or "").strip().strip('"')
    if not path:
        return None
    if os.path.isfile(path):
        return path
    return shutil.which(path)


def open_path(path):
    try:
        if IS_WINDOWS:
            os.startfile(path)
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as e:
        print(f"Open Error: {e}")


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


def ping_color(ping):
    if ping is None:
        return MUTED
    return GOOD if ping < 50 else WARN if ping < 100 else BAD


def ping_quality(ping):
    if ping is None:
        return "slow"
    return "fast" if ping < 50 else "medium" if ping < 100 else "slow"


def rate_color(rate):
    return GOOD if rate >= 0.75 else WARN if rate >= 0.45 else BAD


def loc_key(loc):
    return f"{loc['country']}|{loc['city']}|{loc['location']}"


def route_key(route):
    """Identifies a starred route: a server AND the protocol:port that worked on it.

    In a filtered network the winning combination is the route, not the server: the same Bucharest
    pop that answers on ikev2:500 is dead on stealth:443. Starring only the server loses the one
    detail that made it worth remembering.
    """
    return f"{route['country']}|{route['city']}|{route['node']}|{route['proto']}:{route['port']}"


def route_from_result(result):
    """The storable shape of a result row, or None.

    The status rides along: a row starred straight after a test should show that result in the
    Starred tab, not a dash until the next run.
    """
    if not result:
        return None
    try:
        return {"city": result["city"], "node": result["node"], "country": result["country"],
                "proto": result["proto"], "port": int(result["port"]),
                "ping": None if result.get("ping") is None else int(round(result["ping"])),
                "status": result.get("status"),
                # When this route was last tested, so the Starred tab can be sorted by recency. A
                # starred row carries the time of the result it came from.
                "tested_at": result.get("tested_at") or now_iso()}
    except (KeyError, TypeError, ValueError):
        return None


def normalise_starred(raw):
    """Reads stored favourites into a clean list of route dicts, old format included.

    Holds both a new route dict, an old plain loc_key string ("Country|City|Node") and anything
    damaged by hand. A plain string cannot say which route was starred, so it is kept as a route with
    no proto/port; the picker still filters on it while the table cannot connect to it.
    """
    out = []
    for item in raw or []:
        if isinstance(item, dict):
            route = route_from_result(item)
            if route:
                out.append(route)
        elif isinstance(item, str) and item.count("|") == 2:
            country, city, node = item.split("|")
            out.append({"city": city, "node": node, "country": country, "proto": "", "port": 0,
                        "ping": None})
    return out



# `windscribe-cli locations fav` prints one favourite per line as "City - Nickname", the same shape as
# the location list minus the region, and may append "(10 Gbps)". Only city and nickname are used.
FAVOURITE_SUFFIX_RE = re.compile(r"\s*\((?:10 Gbps|Pro|Free|Disabled)\)\s*$")


def parse_favourites(output):
    """Turns `windscribe-cli locations fav` output into (city, nickname) pairs.

    The region is not in this output, so a favourite is matched against the server list by city and
    nickname.

    Only lines shaped like a server are accepted. The CLI also writes diagnostics to stdout - e.g. an
    "spdlog init failed: ... permission denied" line when it cannot rotate its own log - and reading one
    of those as a favourite invents a server that does not exist.
    """
    favourites = []
    for line in output.splitlines():
        name = FAVOURITE_SUFFIX_RE.sub("", line).strip()
        if not name or " - " not in name:
            continue
        city, _, nickname = name.partition(" - ")
        city, nickname = city.strip(), nickname.strip()
        if city and nickname:
            favourites.append((city, nickname))
    return favourites


def favourite_keys(locations, favourites):
    """The loc_key values in `locations` that `favourites` names.

    `favourites` is the parsed (city, nickname) list from parse_favourites, not raw CLI text: the
    worker parses once and both callers share the result.
    """
    wanted = {(city.lower(), nick.lower()) for city, nick in favourites}
    if not wanted:
        return set()
    return {loc_key(loc) for loc in locations
            if (loc["city"].lower(), loc["location"].lower()) in wanted}


def connect_target(loc):
    """The nickname is the only value that picks ONE datacenter.

    `windscribe-cli connect <city>` picks a random datacenter in that city, so a run on
    "Melbourne - Yarra" would silently also test "Melbourne - Port Phillip". Nicknames are
    unique in the server list, so passing the nickname pins the exact server the user selected.
    """
    return loc["location"] or loc["city"]


def is_text_widget(widget):
    """True when the widget is a place the user types, so a shortcut must keep its hands off.

    customtkinter wraps a real Entry, and the widget that reports a key may be either the CTkEntry or
    its inner tkinter.Entry - so a CTkEntry is unwrapped rather than guessed at. tk.Text is here for
    the Log tab: without it Ctrl+A there ran the table handler and selected rows nobody could see.
    """
    # ponytail: an attribute probe, because importing customtkinter here would drag the whole GUI
    # toolkit into the import path of pure-logic modules. Widen it if another wrapper shows up.
    inner = getattr(widget, "_entry", None)
    if inner is not None and isinstance(inner, (tk.Entry, tk.Text, ttk.Entry)):
        return True
    return isinstance(widget, (tk.Entry, tk.Text, ttk.Entry))


def now_iso():
    """The timestamp format the database already uses, so a starred route can carry one too."""
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def loc_name(city, node):
    return f"{city} – {node}" if node else city


def cli_server_name(city, node):
    """How `windscribe-cli status` spells a server: ASCII ' - ', not the en dash used in the UI."""
    return f"{city} - {node}" if node else city


def is_different_server(actual, expected):
    """True when the CLI names a server other than the one that was requested.

    Compared at the granularity both names actually offer: a city mismatch is always a mismatch, a
    nickname mismatch only when both sides name a nickname. That covers all four cases, including
    `expected` being a bare city (connect_target() falls back to the city for entries without a
    nickname) and `actual` being bare (some entries answer with just the city).

    A missing name proves nothing - an unreadable status line is not evidence of a wrong server - so
    empty values are never a mismatch.
    """
    if not actual or not expected:
        return False
    a, e = actual.strip().lower(), expected.strip().lower()
    if a == e:
        return False
    a_city, _, a_nick = a.partition(" - ")
    e_city, _, e_nick = e.partition(" - ")
    if a_city.strip() != e_city.strip():
        return True
    if not a_nick or not e_nick:
        return False      # same city, but one side does not name the datacenter
    return a_nick.strip() != e_nick.strip()


def matches_region(loc, region):
    if region == "All":
        return True
    if region == "USA":
        return loc["country"].startswith("US ")
    return loc["continent"] == region


def trunc(text, n):
    return text if len(text) <= n else text[:n - 1] + "…"


# ---------------------------------------------------------------------------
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
            "random_cities": False,
            "chaos_mode": False,
            "stop_on_success": False,
            "show_free": False,
            "show_favourites": False,
            "starred_routes": [],
            "client_favourites": [],
            "filter_free": False,
            "filter_favourites": False,
            "best_per_country": False,
            "priority_order": list(DEFAULT_PROTOCOLS.keys()),
            "protocols": {},
        }
        for proto, ports in DEFAULT_PROTOCOLS.items():
            settings["protocols"][proto] = {"enabled": True, "ports": {str(p): True for p in ports}}
        return settings

    @staticmethod
    def load_config():
        default_data = {"saved_profiles": {}, "last_settings": ConfigManager.default_settings(),
                        "cli_path": DEFAULT_CLI, "window": "", "sidebar_open": True, "language": ""}
        if not os.path.exists(CONFIG_FILE):
            return default_data
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            for key, val in default_data.items():
                loaded.setdefault(key, val)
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
                os.replace(CONFIG_FILE, CONFIG_FILE + ".bak")
            except OSError as backup_error:
                print(f"Config Backup Error: {backup_error}")
            return default_data

    @staticmethod
    def save_config(data):
        """Writes to a temporary file first, so a crash or a full disk can't leave a half-written config.json."""
        tmp = CONFIG_FILE + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4)
            os.replace(tmp, CONFIG_FILE)
        except Exception as e:
            print(f"Config Save Error: {e}")
            try:
                os.remove(tmp)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Locations (Windscribe's locations.json)
# ---------------------------------------------------------------------------
class LocationManager:
    @staticmethod
    def load_locations():
        """Returns a flat list of dicts: city, location, country, continent, is_free."""
        locations = []
        if not os.path.exists(LOCATIONS_FILE):
            return locations
        try:
            with open(LOCATIONS_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)

            for _, entry in raw.get("data", {}).get("locations", {}).items():
                country = (entry.get("name") or "Unknown").strip()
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
            "User-Agent": f"{APP_NAME}/{APP_VERSION}", "Accept": "application/json",
            # The same placeholder token windscribe.com's own server list page sends.
            "Authorization": "Bearer 1234"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read(LOCATIONS_MAX_BYTES + 1)
        if len(raw) > LOCATIONS_MAX_BYTES:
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
                "User-Agent": f"{APP_NAME}/{APP_VERSION}", "Accept": "application/json"})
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
            req = urllib.request.Request(LOCATIONS_GITHUB_API, headers={
                "User-Agent": f"{APP_NAME}/{APP_VERSION}", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                payload = json.loads(resp.read(65536).decode("utf-8", "replace"))
            stamp = payload[0]["commit"]["committer"]["date"]          # "2026-12-02T21:05:36Z"
            return datetime.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            pass
        # jsDelivr first: raw.githubusercontent sends no Last-Modified on some CDN paths.
        for url in (LOCATIONS_MIRRORS[1], LOCATIONS_MIRRORS[0]):
            stamp = LocationManager._last_modified(url)
            if stamp is not None:
                return stamp
        return None

    @staticmethod
    def _local_stamp():
        """mtime of locations.json as a naive UTC datetime, or None when there is no file."""
        try:
            return datetime.datetime.fromtimestamp(os.path.getmtime(LOCATIONS_FILE),
                                                   datetime.timezone.utc).replace(tzinfo=None)
        except OSError:
            return None

    @staticmethod
    def _install(raw):
        tmp = LOCATIONS_FILE + ".tmp"
        with open(tmp, "wb") as f:
            f.write(raw)
        os.replace(tmp, LOCATIONS_FILE)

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
            LocationManager._install(LocationManager._fetch_locations(LOCATIONS_URL))
            return
        except Exception as api_error:
            primary_error = api_error

        local = LocationManager._local_stamp()
        remote = LocationManager._mirror_source_time()
        if remote is not None and local is not None and local >= remote:
            raise RuntimeError(
                f"windscribe.com is unreachable and the GitHub copy is not newer "
                f"({remote:%Y-%m-%d %H:%M} UTC vs your {local:%Y-%m-%d %H:%M} UTC); keeping your list")

        last_error = primary_error
        for url in LOCATIONS_MIRRORS:
            try:
                LocationManager._install(LocationManager._fetch_locations(url))
                return
            except Exception as e:
                last_error = e
        raise last_error

    @staticmethod
    def last_updated():
        try:
            return datetime.datetime.fromtimestamp(os.path.getmtime(LOCATIONS_FILE))
        except OSError:
            return None


# ---------------------------------------------------------------------------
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
            ttl = PingRunner.TTL_AT_RE.search(line)
            if not ttl:
                continue
            m = PingRunner.TIME_RE.search(line)
            if m:
                times.append(float(m.group(1).replace(",", ".")))
                continue
            # Blank out the sequence number and the ttl value, then the last number left is the latency:
            # Windows writes bytes= before the latency, Linux writes the latency after the ttl.
            masked = PingRunner.SEQ_AT_RE.sub(lambda s: " " * len(s.group(0)), line)
            ttl = PingRunner.TTL_AT_RE.search(masked)      # re-locate: the substitution above shifted offsets
            if not ttl:
                continue
            masked = masked[:ttl.start()] + " " * len(ttl.group(0)) + masked[ttl.end():]
            left = [c for c in PingRunner.NUM_AT_RE.finditer(masked)]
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


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
class DatabaseManager(_db.DatabaseManager):
    """Binds db.DatabaseManager to main's runtime DB_FILE / REPORTS_DIR globals."""

    def __init__(self, app=None, db_file=None, reports_dir=None):
        super().__init__(
            app=app,
            db_file=DB_FILE if db_file is None else db_file,
            reports_dir=REPORTS_DIR if reports_dir is None else reports_dir,
        )


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------
class WindscribeWorker:
    # Steps of one test, as shown in the UI.
    DISCONNECT, CONNECT, SETTLE, PING = range(4)

    def __init__(self, app_instance, cli_cmd=DEFAULT_CLI):
        self.app = app_instance
        self.db = DatabaseManager(app=app_instance)
        self.pinger = PingRunner()
        self.stop_event = threading.Event()
        # Guards running/stop_event and the thread launch. Two fast clicks on Start used to put two
        # _run threads on one worker: both drove the same CLI, and the second one's cleanup cleared
        # running while the first was still testing. ponytail: one lock for the whole job state,
        # split it only if a job ever needs to be started while another is stopping.
        self._state_lock = threading.Lock()
        self.running = False
        self.cli_cmd = cli_cmd
        self.consecutive_timeouts = 0

    # -- helpers (all UI access goes through app.post, never touches widgets directly) --
    def log(self, msg, tag="INFO"):
        """Never let a log line break the thing being logged about.

        wait_for_connection must be able to report a stall from a worker that has no UI attached
        (tests, and the moment a window is being destroyed); raising here turns a slow route into a
        crash.
        """
        app = getattr(self, "app", None)
        if app is None:
            return
        try:
            app.post(app.log_message, msg, tag)
        except Exception:
            pass

    def phase(self, idx, state, secs=None):
        self.app.post(self.app.set_phase, idx, state, secs)

    def run_cli(self, args, timeout=30):
        """Runs the client CLI and returns (code, stdout). Never blocks past `timeout`.

        stdout/stderr go to a FILE, not a pipe. With capture_output=True, subprocess.run() waits
        for the pipe to reach EOF as well as for the CLI to exit, and a child the CLI leaves
        behind inherits that pipe - so the wait lasts as long as that child does. Measured here:
        a 4-second timeout returned after 30 seconds because a surviving child held the handle,
        and the app sat in "Disconnecting" the whole time with no way for Stop to get in.

        One file per worker, reopened and truncated per call. A per-call temp file leaked
        whenever a child still held it, because Windows refuses to delete an open file and the
        cleanup below swallows the error.
        """
        cmd = [self.cli_cmd] + args
        if getattr(self, "_cli_out_path", None) is None:
            fd, self._cli_out_path = tempfile.mkstemp(prefix="ts_cli_", suffix=".log")
            os.close(fd)
        try:
            with open(self._cli_out_path, "w", encoding="utf-8", errors="replace") as out_f:
                result = subprocess.run(cmd, stdout=out_f, stderr=subprocess.STDOUT,
                                        timeout=timeout, **hidden_process_kwargs())
            self.consecutive_timeouts = 0
            with open(self._cli_out_path, encoding="utf-8", errors="replace") as f:
                return result.returncode, f.read()
        except subprocess.TimeoutExpired:
            self.consecutive_timeouts += 1
            self.log(f"CLI did not answer within {timeout}s: {' '.join(args)}", "WARN")
            return -1, ""
        except Exception as e:
            self.consecutive_timeouts = 0
            self.log(f"CLI Error: {e}", "FAILURE")
            return -1, ""

    def engine_is_hung(self):
        """True when the CLI has stopped answering altogether.

        A dead GUI makes windscribe-cli block rather than fail, so the only symptom is a run of
        timeouts with no output. That is a dead end just like the Error-6 status text, and the same
        restart clears it - but nothing else here would notice it.
        """
        return self.consecutive_timeouts >= HUNG_TIMEOUT_STREAK

    @staticmethod
    def is_connected_output(out):
        up = out.upper()
        if "DISCONNECTED" in up or "CONNECTING" in up:
            return False
        # The CLI can append these to a "Connected to ..." line while the tunnel is not usable:
        # "(checking the connection)" means the check has not finished, "(network interference
        # detected)" means the check failed. Neither is a working connection.
        if "CHECKING THE CONNECTION" in up or "NETWORK INTERFERENCE" in up:
            return False
        return "CONNECTED" in up

    @staticmethod
    def connected_server(out):
        """The server Windscribe actually connected to, e.g. 'Melbourne - Yarra'; '' if unknown."""
        for line in out.splitlines():
            if line.strip().lower().startswith("connection:"):
                value = line.split(":", 1)[1].strip()
                if not value.lower().startswith("connected to "):
                    return ""
                name = value[len("Connected to "):]
                for suffix in (" (checking the connection)", " (network interference detected)"):
                    name = name.replace(suffix, "")
                return name.strip()
        return ""

    def wait_for_connection(self, start_time, timeout, stable_reads=3):
        """Windscribe reports 'Connected' while the tunnel is still flapping, so one reading is not
        proof: the same verdict has to hold for `stable_reads` consecutive polls.

        Consequence worth knowing: a connection that arrives less than ~stable_reads seconds before
        the timeout is rejected, and the recorded connect time includes those confirmation polls. Both
        are deliberate - a route that cannot hold for three seconds is not one to recommend.

        A request that Windscribe never picked up is detected early: when the status never shows
        "Connecting to", the client dropped the request (a modal is open, or it is still starting up)
        and waiting out the full timeout records a failure that says nothing about the route.

        `start_time` must come from self.now(), the same clock this method reads.
        """
        seen = 0
        picked_up = False
        ever_connected = False
        checking = False
        bare_connecting = 0                  # consecutive readings of a bare "Connecting"
        give_up_at = start_time + min(timeout, DROPPED_REQUEST_GRACE)
        # The user's timeout is a budget for the handshake to *start*, not a hard cap on a route that
        # is demonstrably in the middle of Windscribe's own tunnel test. Two numbers bound the wait:
        # the user's timeout, and MAX_ROUTE_SECONDS as a backstop so one pathological route cannot
        # stall a 7000-test run.
        grace_until = None
        checking_until = None
        while True:
            now = self.now()
            extra = max(filter(None, (grace_until, checking_until)), default=None)
            if now - start_time >= timeout and (extra is None or now >= extra):
                if ever_connected and grace_until is None:
                    # A fresh window from *now*, not from the deadline. If the tunnel test pushed the
                    # clock past start+timeout, "start + timeout + grace" is already in the past and
                    # the window would open expired - the deadline check above would fall straight
                    # through to the return on the next pass.
                    grace_until = min(now + CONNECT_GRACE_SECONDS,
                                      start_time + MAX_ROUTE_SECONDS)
                    self.log("Still confirming the connection; waiting a moment longer.", "WARN")
                    continue
                return False, 0.0
            _, out = self.run_cli(["status"])
            up = out.upper()
            if "CONNECTING TO" in up or "CONNECTED TO" in up:
                picked_up = True
            # Two different "Connecting" states, and the difference is the city name. "Connecting to
            # Cleveland - King James" means the client is trying that server; a bare "Connecting"
            # means it has let go of the server. A brief dip is a retry - measured here, the working
            # route fell back to bare "Connecting" for about two seconds and then resumed its tunnel
            # test - but it never comes back: after a failed test the status stays on that bare word
            # indefinitely. So the word is the give-up signal only once it persists.
            if picked_up and checking and "CONNECTING TO" not in up and "CONNECTED TO" not in up \
                    and "CONNECTING" in up:
                bare_connecting += 1
                if bare_connecting >= DROPPED_SERVER_READS:
                    self.log("Windscribe dropped this server; the route is not usable.", "FAILURE")
                    return False, 0.0
            else:
                bare_connecting = 0
            if "CHECKING THE CONNECTION" in up:
                checking = True
                # The tunnel test itself is the client's verdict and it is worth waiting for: a route
                # that passes reaches "Connected" a few seconds later, and one that fails drops to
                # Disconnected. While it runs, the user's timeout is not a reason to stop - measured
                # here, a working route needed 53s end to end and was being cut at 30. Counted from
                # the last "checking" reading, so a fresh test extends the window.
                checking_until = min(self.now() + TUNNEL_TEST_GRACE, start_time + MAX_ROUTE_SECONDS)
            # A bare "Connecting" after the tunnel test is Windscribe retrying, not giving up: the
            # measured sequence for a slow-but-working route is connecting, 12s of checking, two
            # seconds back at Connecting, then 26s of checking again before it settles. Treating
            # that dip as a failure - which an earlier rule did - killed exactly the routes worth
            # keeping. The client's only unambiguous verdict is "Disconnected", checked below.
            connected_now = self.is_connected_output(out)
            ever_connected = ever_connected or connected_now
            seen = seen + 1 if connected_now else 0
            if seen >= stable_reads:
                return True, self.now() - start_time
            # "Disconnected" is the client's own verdict, and it arrives well before any timeout we
            # could pick: a route that never got as far as a tunnel test ends here at ~18s, and one
            # that failed the test ends here too. Both used to burn the rest of the budget because
            # only the "checking" pattern was recognised. Waiting past this point tests nothing.
            if picked_up and "DISCONNECTED" in up:
                self.log("Windscribe gave up on this route.", "FAILURE")
                return False, 0.0
            if not picked_up and self.now() >= give_up_at:
                return False, 0.0          # the request went nowhere; do not burn the timeout
            if self.stop_event.wait(1):
                return False, 0.0

    def tunnel_carries_traffic(self, ping_host, ping_count, expected=None):
        """The only honest proof of a connection: a reply that comes back while the tunnel is up.

        Status text alone is not enough - Windscribe shows 'Connected' while the WireGuard handshake
        keeps dying - and a ping alone is not enough either, because as soon as the tunnel drops its
        routes the ping silently goes out over the physical link and succeeds. So the status has to
        read connected both before and after the ping.

        A status read that cannot be read at all is not evidence of a drop: run_cli returns (-1, "")
        when the CLI itself times out, which happens under load. Only a readable, non-connected
        status counts as "the tunnel died", so a CLI hiccup cannot throw away a good ping.

        `expected` is the 'City - Nickname' the caller asked for. When Windscribe lands on a different
        server the test does not describe the route the user picked, so it is not a success either.
        """
        before = self.read_status()
        if not self.is_connected_output(before):
            return False, None, "not connected before the ping"
        if expected:
            actual = self.connected_server(before)
            if is_different_server(actual, expected):
                return False, None, f"connected to {actual} instead of {expected}"
        result, err = self.pinger.run(ping_host, ping_count)
        if not self.status_reads_connected():
            return False, result, "the connection dropped during the ping"
        if result:
            return True, result, None
        return False, None, err

    def read_status(self, retries=1):
        """The text of a status the CLI actually produced, or "" if it never answered.

        One timed-out read says nothing about the tunnel, so it is retried once before giving up.
        The first read in tunnel_carries_traffic needs this as much as the one after the ping.
        """
        for _ in range(retries + 1):
            code, out = self.run_cli(["status"])
            if code == -1 and not out:
                continue
            return out
        return ""

    def engine_is_dead(self, status_out):
        """Either the Error-6 text or a CLI that stopped answering: both end at the same restart."""
        return self.engine_is_stuck(status_out) or self.engine_is_hung()

    def status_reads_connected(self, retries=1):
        """True when a *readable* status says connected. An unreadable read is retried, not judged.

        Returns False only on a status the CLI actually produced and that does not say connected, so
        a timeout cannot be mistaken for a dropped tunnel. read_status() holds the retry loop; an
        empty result means the CLI never answered, which is not a "connected" verdict either.
        """
        return self.is_connected_output(self.read_status(retries))

    @staticmethod
    def is_disconnected_output(out):
        """True when the tunnel is down. An error state also means nothing is connected.

        The CLI can stop answering with 'Disconnected' and say
        'Connection: Error: A required VPN process is not responding' instead, after the OpenVPN
        engine has died. No tunnel exists in that state either, so treating it as "still connected"
        made ensure_disconnected() burn five full retries and then skip every single test.
        """
        up = out.upper()
        return "DISCONNECTED" in up or "CONNECTION:  ERROR" in up or "CONNECTION: ERROR" in up

    @staticmethod
    def engine_is_stuck(out):
        """True when Windscribe's own engine is dead and no amount of retrying will help.

        Seen on this machine after an Error 6: 'disconnect', 'firewall off' and fresh 'connect'
        calls all leave the client at
        'Connection:  Error: A required VPN process is not responding' until the GUI is restarted.
        """
        up = out.upper()
        return "VPN PROCESS IS NOT RESPONDING" in up

    def read_favourites(self):
        """The user's favourited servers, as (city, nickname) pairs.

        `windscribe-cli locations fav` needs the app to be running and signed in, so a failure here is
        reported to the caller instead of being swallowed: an empty list would silently clear the
        filter and look like "you have no favourites".

        A clean exit with no output is NOT a failure - it means the account has no favourites yet.
        Only a CLI that never answered (code -1) or printed an error is reported as one.
        """
        code, out = self.run_cli(["locations", "fav"], timeout=20)
        if code == -1:
            return None, "the CLI did not answer"
        if out.strip().lower().startswith("error"):
            return None, out.strip().splitlines()[0]
        return parse_favourites(out), None

    def refresh_favourites_async(self, app, on_done):
        """Reads the favourites off the UI thread and calls on_done(keys, error) on it.

        The keys are the ones the location list uses, so the picker can compare them directly. A
        favourite whose server is not in the list is dropped rather than kept as a dangling key.
        """
        def work():
            favourites, error = self.read_favourites()
            if error:
                app.post(on_done, None, error)
                return
            keys = favourite_keys(LocationManager.load_locations(), favourites)
            app.post(on_done, keys, None)

        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def windscribe_gui_running():
        """True when Windscribe's GUI process exists, without adding a dependency for it.

        tasklist on Windows, pgrep elsewhere - both ship with the OS.
        """
        if IS_WINDOWS:
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Windscribe.exe", "/NH"],
                                 capture_output=True, text=True, errors="replace",
                                 **hidden_process_kwargs()).stdout
            return "windscribe.exe" in out.lower()
        out = subprocess.run(["pgrep", "-f", "Windscribe"], capture_output=True, text=True).stdout
        return bool(out.strip())

    def wait_until_accepts_connect(self, target, route, attempts=5, probe_seconds=6):
        """True once a connect request actually takes effect after a restart.

        "Disconnected" is NOT a readiness signal: the client answers that while it is still starting up
        and still dropping the connect requests it receives. That produced a 25-second timeout recorded
        as a route failure for a client that was healthy a moment later (the user connected by hand in
        8.4 s).

        So the probe sends a real connect and watches the status for a transition out of the
        disconnected state. On success the connection is torn down - the caller is about to connect
        anyway - and True is returned.
        """
        for _ in range(attempts):
            if self.stop_event.is_set():
                return False
            self.run_cli(["connect", "-n", target, route], timeout=30)
            deadline = self.now() + probe_seconds
            while self.now() < deadline:
                if self.stop_event.wait(1):
                    return False
                _, out = self.run_cli(["status"], timeout=10)
                up = out.upper()
                if "CONNECTING TO" in up or "CONNECTED TO" in up:
                    self.run_cli(["disconnect"])
                    return True
                if self.stop_event.is_set() or self.stop_event.wait(1):
                    return False
            # Still nothing: the request was dropped. Let the client settle and try again.
            self.stop_event.wait(2)
        return False

    @staticmethod
    def now():
        """Indirection so a test can drive the clock instead of sleeping through it."""
        return time.time()

    def recover_engine(self, wait_seconds=60):
        """Restart Windscribe's GUI and wait for the CLI to answer normally again.

        Measured on this machine: killing only the GUI and starting it again restores
        'Connection:  Disconnected' and keeps the account logged in, in about 12 s. The service is
        left alone (it holds the adapters); the GUI is the process that dies after an Error 6.

        The CLI must NOT be called while the GUI is down - it hangs instead of failing (a status
        call sat for over four minutes), so this waits for the process first, and every probe uses
        a short timeout of its own.
        """
        gui = self.cli_cmd.replace("windscribe-cli.exe", "Windscribe.exe")
        if not os.path.exists(gui):
            # A custom install path points at its own cli; fall back to the default layout.
            gui = DEFAULT_CLI.replace("windscribe-cli.exe", "Windscribe.exe")
        if not os.path.exists(gui):
            self.log(f"Cannot restart Windscribe: {gui} not found.", "FAILURE")
            return False

        self.log("Restarting Windscribe to clear the stuck VPN engine...", "WARN")
        if IS_WINDOWS:
            subprocess.run(["taskkill", "/IM", "Windscribe.exe", "/F"],
                           capture_output=True, **hidden_process_kwargs())
        else:
            subprocess.run(["pkill", "-f", "Windscribe"], capture_output=True)

        # Wait for the old process to actually leave before starting the new one.
        gone = time.time() + 15
        while time.time() < gone and self.windscribe_gui_running():
            time.sleep(1)

        try:
            if IS_WINDOWS:
                subprocess.Popen([gui], **hidden_process_kwargs())
            else:
                subprocess.Popen([gui])
        except OSError as e:
            self.log(f"Could not start Windscribe: {e}", "FAILURE")
            return False

        # Do not poke the CLI until the GUI is back: with it dead the call blocks for minutes.
        deadline = time.time() + wait_seconds
        while time.time() < deadline:
            if self.stop_event.wait(3):
                return False
            if not self.windscribe_gui_running():
                continue
            code, out = self.run_cli(["status"], timeout=10)
            if code != -1 and self.is_disconnected_output(out):
                self.log("Windscribe is answering again.", "SUCCESS")
                return True
        self.log("Windscribe did not come back in time.", "FAILURE")
        return False

    def ensure_disconnected(self):
        """True once the client reports it is disconnected - and quick about giving up.

        Two things matter here. Stop is checked BETWEEN calls, not only after them, so a user
        who pressed it is not made to sit through three more timeouts before the worker notices.
        And the timeouts are short: this runs at the top of every test, so a client that is
        merely slow must not turn one route into minutes. Measured on this machine a warm CLI
        answers in about 0.17 s; 10 s is already generous, and five of those plus the waits is a
        hard ceiling of a minute rather than the seven and a half minutes it used to allow.
        """
        started = time.time()
        for attempt in range(3):
            if self.stop_event.is_set():
                self.log("Stop pressed; abandoning the disconnect.", "WARN")
                return False
            _, out = self.run_cli(["status"], timeout=10)
            self.log(f"Disconnect check {attempt + 1}/3: "
                     f"{'disconnected' if self.is_disconnected_output(out) else 'still connected'}"
                     f" ({time.time() - started:.0f}s)", "INFO")
            # A dead engine also reads as "nothing is tunnelled", so there is nothing to disconnect.
            # Recovery is deliberately NOT done here: this runs at the top of every test, and
            # restarting Windscribe from here would bypass MAX_STUCK_RECOVERIES and turn a stuck
            # client into one restart per test. The batch loop owns that decision.
            if self.is_disconnected_output(out):
                return True
            if self.engine_is_hung():
                self.log("CLI stopped answering; leaving the disconnect to the run loop.", "WARN")
                return False
            if self.stop_event.is_set():
                self.log("Stop pressed; abandoning the disconnect.", "WARN")
                return False
            self.run_cli(["firewall", "off"], timeout=10)
            if self.engine_is_hung():
                return False
            if self.stop_event.is_set():
                return False
            self.run_cli(["disconnect"], timeout=10)
            if self.stop_event.wait(2):
                return False
        if self.stop_event.is_set():
            self.log("Stop pressed; abandoning the disconnect.", "WARN")
            return False
        _, out = self.run_cli(["status"], timeout=10)
        done = self.is_disconnected_output(out)
        self.log(f"Disconnect gave up after {time.time() - started:.0f}s: "
                 f"{'clean' if done else 'still connected'}", "WARN" if not done else "INFO")
        return done

    # -- job control --
    def start(self, work_plan, opts):
        """Launch one batch run. False when a job is already in flight.

        Checked under the lock: a second click a millisecond later would otherwise read
        running=False before the first thread set it and start a duplicate.
        """
        with self._state_lock:
            if self.running:
                return False
            self.stop_event.clear()
            self.running = True
            threading.Thread(target=self._run, args=(work_plan, opts), daemon=True).start()
            return True

    def stop(self):
        self.stop_event.set()
        self.log("Stopping after the current step...", "WARN")

    def connect_to(self, result, timeout, ping_host="1.1.1.1", settle=0, ping_count=3):
        """Connects to a single route picked from the results. False when already busy."""
        with self._state_lock:
            if self.running:
                return False
            self.stop_event.clear()
            self.running = True
            threading.Thread(target=self._connect_one,
                             args=(result, timeout, ping_host, settle, ping_count),
                             daemon=True).start()
            return True

    def disconnect(self):
        """Disconnect the client. False when another action is already in flight."""
        with self._state_lock:
            if self.running:
                return False
            self.stop_event.clear()
            self.running = True
            threading.Thread(target=self._disconnect, daemon=True).start()
            return True

    def settle_and_ping(self, ping_host, ping_count, settle, expected):
        """Settle, ping, and log the measurement. One implementation for every entry point.

        Both _run and _connect_one do exactly this, and they had already drifted apart once: a
        single Connect skipped Settle entirely and posted the ping to the UI twice. Returns
        (carried, ping_result, err).
        """
        if settle > 0:
            self.phase(self.SETTLE, "active")
            self.stop_event.wait(settle)
            self.phase(self.SETTLE, "done", settle)
        else:
            self.phase(self.SETTLE, "skip")

        self.phase(self.PING, "active")
        t_ping = time.time()
        carried, result, err = self.tunnel_carries_traffic(ping_host, ping_count, expected=expected)
        self.phase(self.PING, "done" if carried else "fail", time.time() - t_ping)
        self.app.post(self.app.set_ping, result)
        if isinstance(result, dict):
            self.log(f"Ping avg {result['avg']:.0f} ms (min {result['min']:.0f} / "
                     f"max {result['max']:.0f}), loss {result['loss']:.0f}%", "INFO")
        else:
            self.log(f"Ping failed: {err}", "WARN")
        return carried, result, err

    def _connect_one(self, r, timeout, ping_host="1.1.1.1", settle=0, ping_count=3):
        """Connects to one route and proves it carries traffic.

        The phase order deliberately mirrors _run's: Connect finishes the moment the client reports
        connected, then Settle, then Ping. The old version pinged first and finished Connect after,
        so the pills lit out of order and a drop marked Connect failed after Ping had already run.
        """
        connected = False
        attempted = False
        duration = 0.0
        ping_res = None
        status_str = "FAILURE"
        reason = ""
        err = ""
        route = f"{r['proto']}:{r['port']}"
        try:
            self.log(f"Connecting to {r['city']} via {route}", "HEADER")
            self.phase(self.DISCONNECT, "active")
            t0 = time.time()
            if not self.ensure_disconnected():
                self.phase(self.DISCONNECT, "fail")
                self.log("Could not disconnect the current session first.", "FAILURE")
                return
            self.phase(self.DISCONNECT, "done", time.time() - t0)

            self.phase(self.CONNECT, "active")
            start_ts = self.now()
            result_loc = {"city": r["city"], "location": r.get("node", ""), "country": r.get("country", "")}
            client_log_off = diag.client_log_offset()
            attempted = True
            self.run_cli(["connect", "-n", connect_target(result_loc), route], timeout=timeout + 15)
            connected, duration = self.wait_for_connection(start_ts, timeout)
            expected = cli_server_name(r["city"], r.get("node", ""))

            if not connected:
                reason = diag.classify_failure(
                    diag.read_client_log_since(client_log_off), status_str, err or "")
                self.phase(self.CONNECT, "fail", timeout)
                self.log(f"Could not connect to {r['city']} via {route}{failure_suffix(reason)}", "FAILURE")
                # Leave nothing half-connected behind: the next action should not inherit this route.
                self.run_cli(["disconnect"])
                return

            self.phase(self.CONNECT, "done", duration)
            self.log(f"Connected to {r['city']} via {route} in {duration:.2f}s", "SUCCESS")

            carried, ping_res, err = self.settle_and_ping(ping_host, ping_count, settle, expected)

            # "Connected" with no reply is the flapping case: the tunnel is up while the handshake
            # keeps dying. Ping already carries the fail phase, so Connect is not touched again.
            if carried:
                status_str = "SUCCESS"
            else:
                connected = False
                status_str = "DROPPED"
                reason = diag.classify_failure(
                    diag.read_client_log_since(client_log_off), status_str, err or "")
                self.log(f"{r['city']} via {route} reports connected but carries no traffic"
                         f"{failure_suffix(reason)}", "FAILURE")
                self.run_cli(["disconnect"])
        except Exception as e:
            self.log(f"Critical Error: {e}", "FAILURE")
        finally:
            self.running = False
            self.app.post(self.app.manual_connect_finished, r, connected,
                          ping_res=ping_res, duration=duration, status_str=status_str,
                          reason=reason, attempted=attempted)

    def _disconnect(self):
        done = False
        try:
            done = self.ensure_disconnected()
            self.log("Disconnected." if done else "Could not disconnect.", "INFO" if done else "FAILURE")
        finally:
            self.running = False
            self.app.post(self.app.disconnect_finished, done)

    def _build_tasks(self, work_plan, opts):
        # An explicit task list wins outright. "Test Starred" knows exactly which route on which
        # server it wants; rebuilding that as locations x plan would test every protocol on every
        # server, which is a different (and much longer) run.
        explicit = opts.get("routes")
        if explicit is not None:
            locations = []
            tasks = []
            for r in explicit:
                # Carry the tier through: Quick Find decides which servers an account may use
                # from this flag, and dropping it here made a Free account look identical to
                # a Pro one, so the paid servers were walked anyway.
                loc = {"city": r["city"], "location": r.get("node", ""), "country": r["country"],
                       "is_free": bool(r.get("is_free"))}
                if loc_key(loc) not in {loc_key(l) for l in locations}:
                    locations.append(loc)
                tasks.append((loc, r["proto"], int(r["port"])))
            if opts.get("chaos_mode"):
                random.shuffle(tasks)
            return locations, tasks

        keys = opts["keys"]
        # An empty key set has always meant "every server". The app now sends an explicit, possibly
        # empty, set once the sidebar filters are applied (scoped=True): empty then means NO server,
        # and must not fall back to a full sweep.
        everything = not keys and not opts.get("scoped")
        locations = [l for l in LocationManager.load_locations() if everything or loc_key(l) in keys]
        if opts["random_cities"]:
            random.shuffle(locations)
        tasks = [(loc, proto, port) for loc in locations for proto, ports in work_plan.items() for port in ports]
        if opts["chaos_mode"]:
            random.shuffle(tasks)
        return locations, tasks

    def _run(self, work_plan, opts):
        kept_connection = None
        ok = fail = executed = 0
        stuck_recoveries = 0
        try:
            locations, tasks = self._build_tasks(work_plan, opts)
            if not locations:
                self.log(f"No locations match the selection (or locations.json is missing at {LOCATIONS_FILE})",
                         "FAILURE")
                return

            total = len(tasks)
            self.log(f"Queued {len(locations)} locations, {total} tests", "HEADER")

            # Quick Find asks the client which servers this account may use. The marker is
            # account-relative ("you cannot use this"), so it answers the question directly and the
            # 25-free-then-paid walk never happens on a Pro account. Runs here, on the worker thread;
            # run_cli can block, and blocking the UI thread for it would freeze the window.
            skip_paid = False
            # Scope sweeps and Quick Find both test "whatever this account can reach", so both ask
            # the client once. An explicit route list (Test Starred, a selected-row run) is left
            # alone: the user named those routes and means them.
            if opts.get("quick_find") or opts.get("routes") is None:
                try:
                    code, out = self.run_cli(["locations"], timeout=5)
                except Exception:
                    code, out = -1, ""
                free_account = diag.detect_free_account_from_locations_cli(out if code == 0 else "")
                if free_account is True:
                    skip_paid = True
                    self.log("Free Windscribe account detected; testing free servers only.", "WARN")
                elif free_account is False:
                    self.log("Windscribe Pro account detected; testing all regions.", "INFO")

            probe_candidates = opts.get("probe_candidates") or []
            if probe_candidates:
                combos = [(p, int(port)) for _l, p, port in tasks]
                batches = [[(cand, proto, port) for proto, port in combos] for cand in probe_candidates]
            else:
                batches = [tasks]

            for b_idx, batch_tasks in enumerate(batches):
                is_probe = bool(probe_candidates)
                if skip_paid:
                    # Drop paid nodes for this batch and for the run: a Free account cannot use them,
                    # so walking them burns a timeout each just to record INVALID_LOC.
                    kept = [t for t in batch_tasks if t[0].get("is_free")]
                    if kept:
                        batch_tasks = kept
                    else:
                        self.log("No free servers in this batch; using the mixed queue.", "WARN")

                has_next = is_probe and (b_idx + 1 < len(batches))
                cand_ok = 0
                cand_protos = set()      # distinct protocols that carried traffic on this server
                switched_invalid = False
                aborted = False
                total = len(batch_tasks)
                if b_idx > 0 and batch_tasks:
                    cand = batch_tasks[0][0]
                    self.log(f"Smart Probe: trying fallback server {cand['city']} ({cand['country']})", "HEADER")

                for i, (loc, proto, port) in enumerate(batch_tasks, 1):
                    if self.stop_event.is_set():
                        break

                    city, node, country = loc["city"], loc["location"], loc["country"]
                    route = f"{proto}:{port}"

                    if opts["resume"] and self.db.is_tested(node, city, country, proto, port):
                        continue

                    executed += 1
                    self.app.post(self.app.begin_test, i, total, executed, city, node, country, route)
                    self.log(f"[{i}/{total}] {city} ({country}) via {route}", "HEADER")

                    self.phase(self.DISCONNECT, "active")
                    t0 = time.time()
                    if not self.ensure_disconnected():
                        self.phase(self.DISCONNECT, "fail")
                        recovered = False
                        if self.engine_is_hung() and stuck_recoveries < MAX_STUCK_RECOVERIES:
                            # Same dead end as the Error-6 text, same cure. This is the only other place
                            # allowed to restart, so the cap still holds.
                            stuck_recoveries += 1
                            recovered = self.recover_engine()
                            if recovered:
                                self.log("Windscribe stopped answering; restarted it.", "WARN")
                                # Same readiness rule as the Error-6 path: a restarted client answers
                                # "Disconnected" while it still drops connect requests.
                                if not self.wait_until_accepts_connect(connect_target(loc), route):
                                    if self.stop_event.is_set():
                                        break
                                    self.log("Windscribe restarted but would not accept a connection; "
                                             "recording this route and moving on.", "FAILURE")
                                    self.db.record_result(node, city, country, proto, port, "CLI_STUCK", 0,
                                                          None, None, opts["profile_name"])
                                    self.app.post(self.app.add_result_row, city, node, country, proto, port,
                                                  "CLI_STUCK", 0, None, None)
                                    fail += 1
                                    continue
                        if not recovered:
                            if self.stop_event.is_set():
                                break
                            if self.engine_is_hung():
                                # The client is gone and cannot be brought back: every remaining route
                                # would wait out a timeout and record nothing. Stop, like the Error-6 path.
                                self.log(f"Windscribe stopped answering and could not be restarted "
                                         f"({stuck_recoveries}/{MAX_STUCK_RECOVERIES} restarts used). "
                                         f"Close Windscribe, open it again, then restart the run.", "FAILURE")
                                aborted = True
                                break
                            self.log("Could not disconnect, skipping this test.", "FAILURE")
                            continue
                    self.phase(self.DISCONNECT, "done", time.time() - t0)
                    if self.stop_event.is_set():
                        break

                    self.phase(self.CONNECT, "active")
                    start_ts = self.now()
                    target = connect_target(loc)
                    client_log_off = diag.client_log_offset()
                    self.run_cli(["connect", "-n", target, route], timeout=opts["timeout"] + 15)
                    self.stop_event.wait(1)

                    _, status_out = self.run_cli(["status"])
                    if "Location does not exist" in status_out or "is disabled" in status_out:
                        self.phase(self.CONNECT, "fail")
                        self.log(f"{city} is unavailable, skipping.", "FAILURE")
                        self.db.record_result(node, city, country, proto, port, "INVALID_LOC", 0, None, None,
                                              opts["profile_name"])
                        self.app.post(self.app.add_result_row, city, node, country, proto, port,
                                      "INVALID_LOC", 0, None, None)
                        fail += 1
                        # The client refused a paid node, which only a Free account does. The
                        # up-front check may have timed out; this evidence needs no extra call, so
                        # act on it and stop burning a timeout per paid server.
                        if (not loc.get("is_free") and not skip_paid
                                and (opts.get("quick_find") or opts.get("routes") is None)):
                            skip_paid = True
                            self.log("Skipping paid-only servers for this free account.", "WARN")

                        if is_probe and has_next:
                            switched_invalid = True
                            self.log(f"Smart Probe: {city} is unavailable on this account; switching server.", "WARN")
                            break
                        continue

                    connected, duration = self.wait_for_connection(start_ts, opts["timeout"])

                    # The VPN engine can die (an Error 6 abort leaves the client unable to answer for
                    # good). Restart it and retry this route once. If it dies again on the retry, record
                    # the route and move on: Error 6 strikes individual Stealth/WStunnel attempts, so
                    # aborting the whole queue for one bad route is what threw away the rest of a run.
                    _, after = self.run_cli(["status"])
                    if self.engine_is_dead(after):
                        self.phase(self.CONNECT, "fail")
                        restarted = False
                        if stuck_recoveries < MAX_STUCK_RECOVERIES:
                            stuck_recoveries += 1
                            restarted = self.recover_engine()
                        if restarted:
                            self.phase(self.CONNECT, "active")
                            # A restart that answers "Disconnected" is not ready: the client still drops
                            # connect requests for a few seconds. Without this wait the route below burned
                            # a full timeout and was recorded as a failure while the client was fine.
                            if not self.wait_until_accepts_connect(target, route):
                                if self.stop_event.is_set():
                                    # Stop is not a verdict about the route: record nothing and leave.
                                    self.log("Stopped during recovery; this test was not recorded.", "WARN")
                                    aborted = True
                                    break
                                self.log("Windscribe restarted but would not accept a connection; "
                                         "recording this route and moving on.", "FAILURE")
                                self.db.record_result(node, city, country, proto, port, "CLI_STUCK", 0,
                                                      None, None, opts["profile_name"])
                                self.app.post(self.app.add_result_row, city, node, country, proto, port,
                                              "CLI_STUCK", 0, None, None)
                                fail += 1
                                continue
                            self.log("Retrying this route after the restart.", "WARN")
                            start_ts = self.now()
                            self.run_cli(["connect", "-n", target, route], timeout=opts["timeout"] + 15)
                            self.stop_event.wait(1)
                            connected, duration = self.wait_for_connection(start_ts, opts["timeout"])
                            _, after = self.run_cli(["status"])
                            if self.engine_is_dead(after):
                                # The restart worked, so the client is fine; this ROUTE is what keeps
                                # killing it. Record the route and carry on with the queue.
                                self.log("Windscribe broke again; recording this route and moving on.",
                                         "FAILURE")
                                self.db.record_result(node, city, country, proto, port, "CLI_STUCK", 0,
                                                      None, None, opts["profile_name"])
                                self.app.post(self.app.add_result_row, city, node, country, proto, port,
                                              "CLI_STUCK", 0, None, None)
                                fail += 1
                                continue
                        else:
                            # No restart left. This is the opposite case from above: the CLIENT is what
                            # is broken, so every remaining route would fail the same way. Stop.
                            if self.stop_event.is_set():
                                # The user pressed Stop while recovery was waiting. That is not a verdict
                                # about the route, so record nothing and leave cleanly.
                                self.log("Stopped during recovery; this test was not recorded.", "WARN")
                                aborted = True
                                break
                            self.log(f"Windscribe's VPN engine stopped responding and could not be "
                                     f"restarted ({stuck_recoveries}/{MAX_STUCK_RECOVERIES} restarts "
                                     f"used). Close Windscribe, open it again, then restart the run.",
                                     "FAILURE")
                            self.db.record_result(node, city, country, proto, port, "CLI_STUCK", 0,
                                                  None, None, opts["profile_name"])
                            self.app.post(self.app.add_result_row, city, node, country, proto, port,
                                          "CLI_STUCK", 0, None, None)
                            fail += 1
                            aborted = True
                            break

                    # User pressed Stop while we were still connecting: undo and leave, don't record a bogus failure.
                    if self.stop_event.is_set() and not connected:
                        self.run_cli(["disconnect"])
                        self.log("Stopped while connecting; this test was not recorded.", "WARN")
                        aborted = True
                        break

                    ping_avg = loss = None
                    carried = False
                    status_str = "FAILURE"
                    err = ""
                    reason = ""
                    if connected:
                        self.phase(self.CONNECT, "done", duration)
                        # Name the city: without it the log line cannot be tied to a route, and a
                        # reader (or a parser) sees "Connected in 12.2s" with no idea what connected.
                        self.log(f"Connected to {loc_name(city, node)} via {route} in {duration:.2f}s",
                                 "SUCCESS")

                        carried, result, err = self.settle_and_ping(
                            opts["ping_host"], opts["ping_count"], opts["settle"],
                            cli_server_name(city, node))
                        ping_avg, loss = ((result["avg"], result["loss"])
                                          if isinstance(result, dict) else (None, None))

                        # "Connected" with no packet coming back is the flapping case: Windscribe shows the
                        # tunnel up while the handshake keeps dying. Only a real reply counts as a working route.
                        if carried:
                            status_str = "SUCCESS"
                            ok += 1
                            cand_ok += 1
                            cand_protos.add(proto)
                        else:
                            fail += 1
                            # The client said Connected and then the tunnel died. Recording this as
                            # FAILURE put it in the Results table as "Timed out", which is wrong and
                            # hid the fact that 140 routes did connect on this network.
                            status_str = "DROPPED"
                            reason = diag.classify_failure(
                                diag.read_client_log_since(client_log_off), status_str, err or "")
                            self.log(f"Connected but the tunnel dropped: {err}"
                                     f"{failure_suffix(reason)}", "FAILURE")
                    else:
                        fail += 1
                        self.phase(self.CONNECT, "fail", opts["timeout"])
                        reason = diag.classify_failure(
                            diag.read_client_log_since(client_log_off), status_str, err or "")
                        self.log(f"Timed out on {route}{failure_suffix(reason)}", "FAILURE")

                    try:
                        self.db.record_result(node, city, country, proto, port, status_str, duration,
                                              ping_avg, loss, opts["profile_name"], reason=reason)
                    except TypeError:
                        self.db.record_result(node, city, country, proto, port, status_str, duration,
                                              ping_avg, loss, opts["profile_name"])
                    self.app.post(self.app.add_result_row, city, node, country, proto, port, status_str,
                                  duration, ping_avg, loss)
                    if reason and getattr(self.app, "set_result_reason", None):
                        self.app.post(self.app.set_result_reason, city, node, country, proto, port, reason)

                    if carried:
                        # An explicit Stop on a working tunnel means "keep this one", not "throw it
                        # away and leave me disconnected": the user waited for it to come up.
                        if self.stop_event.is_set():
                            kept_connection = f"{loc_name(city, node)} · {route}"
                            self.log(f"Stopped while connected; staying on {kept_connection}.",
                                     "SUCCESS")
                            aborted = True
                            break
                        if opts["stop_on_success"]:
                            # A tunnel that drops 40-80% of its packets is not a working connection,
                            # it is a connection that answers sometimes. Automatic latching still
                            # enforces that, even though a manual Stop does not.
                            loss_ok = diag.route_health(loss) <= 1
                            if not loss_ok:
                                self.log(f"Route {route} had {loss:.0f}% packet loss (>35%); "
                                         f"keeping search going.", "WARN")
                            else:
                                kept_connection = f"{loc_name(city, node)} · {route}"
                                self.log(f"Stop on success: staying connected to {kept_connection}.",
                                         "SUCCESS")
                                aborted = True
                                break

                    self.run_cli(["disconnect"])
                    self.stop_event.wait(2)

                if self.stop_event.is_set() or aborted or kept_connection:
                    break
                if not is_probe or cand_ok > 0:
                    break            # this candidate gave us something; stop walking servers
                if has_next and not switched_invalid and batch_tasks:
                    self.log(f"Smart Probe: 0 working routes on {batch_tasks[0][0]['city']}; "
                             f"retrying on another server.", "WARN")

        except Exception as e:
            self.log(f"Critical Error: {e}", "FAILURE")
        finally:
            self.running = False
            self.app.post(self.app.job_finished, kept_connection, ok, fail)


# ---------------------------------------------------------------------------
# UI helpers
# ---------------------------------------------------------------------------
SCALE = 1.0  # CustomTkinter's window scaling, set once the window exists
_FONT_CACHE = {}


def measure(font, text):
    """Pixel width of text in a CustomTkinter font tuple (CustomTkinter sizes fonts in scaled pixels)."""
    font = tuple(font or (SANS, 13))
    f = _FONT_CACHE.get(font)
    if f is None:
        f = tkfont.Font(family=font[0], size=-round(font[1] * SCALE),
                        weight="bold" if "bold" in font[2:] else "normal")
        _FONT_CACHE[font] = f
    return f.measure(text)


def display_text(text, wraplength=0, font=None, px_width=None):
    """Text as it should be handed to Tk: Farsi is wrapped in reading order, then put in display order."""
    if not i18n.RTL or not isinstance(text, str) or not text:
        return text
    width = px_width or (wraplength * SCALE if wraplength else 0)
    if width:
        text = i18n.wrap(text, lambda s: measure(font, s), width)
    return vis(text)


def _hook_text(cls, keys=("text",)):
    """Runs every text a widget class displays through display_text(), so call sites pass plain strings."""
    original_init, original_configure = cls.__init__, cls.configure

    def __init__(self, *args, **kw):
        wrap_len = kw.get("wraplength", 0)
        if i18n.RTL:
            for key in keys:
                if key in kw:
                    kw[key] = display_text(kw[key], wrap_len, kw.get("font"))
            if wrap_len:
                kw["wraplength"] = 0  # already wrapped; Tk would re-wrap the display-order text from the wrong end
        original_init(self, *args, **kw)
        self._i18n_wrap, self._i18n_font = wrap_len, kw.get("font")

    def configure(self, require_redraw=False, **kw):
        if i18n.RTL:
            if "font" in kw:
                self._i18n_font = kw["font"]
            for key in keys:
                if key in kw:
                    kw[key] = display_text(kw[key], getattr(self, "_i18n_wrap", 0), getattr(self, "_i18n_font", None))
        return original_configure(self, require_redraw=require_redraw, **kw)

    cls.__init__, cls.configure = __init__, configure


_hook_text(ctk.CTkLabel)
_hook_text(ctk.CTkButton)
_hook_text(ctk.CTkEntry, keys=("placeholder_text",))


# Layout direction. Farsi mirrors the whole window, so every "left"/"right" goes through these.
def start():
    return "right" if i18n.RTL else "left"


def end():
    return "left" if i18n.RTL else "right"


def a_start():
    return "e" if i18n.RTL else "w"


def a_end():
    return "w" if i18n.RTL else "e"


def pads(first, second):
    """(start, end) padding, mirrored for RTL."""
    return (second, first) if i18n.RTL else (first, second)


def gcol(i, n):
    return n - 1 - i if i18n.RTL else i


def justify():
    return "right" if i18n.RTL else "left"


def frame(parent, **kw):
    kw.setdefault("fg_color", "transparent")
    return ctk.CTkFrame(parent, corner_radius=kw.pop("corner_radius", 0), **kw)


def card(parent, **kw):
    return ctk.CTkFrame(parent, fg_color=kw.pop("fg_color", CARD), corner_radius=kw.pop("corner_radius", 14),
                        border_width=1, border_color=kw.pop("border_color", BORDER), **kw)


def caps(parent, text, color=MUTED):
    return ctk.CTkLabel(parent, text=text.upper(), font=sans(10, True), text_color=color, anchor=a_start())


def label(parent, text="", size=12, color=TEXT, bold=False, font=None, **kw):
    kw.setdefault("justify", justify())
    return ctk.CTkLabel(parent, text=text, font=font or sans(size, bold), text_color=kw.pop("text_color", color),
                        anchor=kw.pop("anchor", a_start()), **kw)


def divider(parent):
    return ctk.CTkFrame(parent, fg_color=BORDER, height=1, corner_radius=0)


def ghost_button(parent, text, command, width=70, height=32, font=None, **kw):
    return ctk.CTkButton(parent, text=text, command=command, width=width, height=height,
                         corner_radius=kw.pop("corner_radius", 8), fg_color=kw.pop("fg_color", CARD),
                         border_width=1, border_color=kw.pop("border_color", BORDER_2), hover_color=HOVER,
                         text_color=kw.pop("text_color", TEXT), text_color_disabled=DIM,
                         font=font or sans(12), **kw)


def icon_button(parent, name, command, size=32, icon_size=13, **kw):
    return ghost_button(parent, icon(name), command, width=size, height=size, font=icon_font(icon_size), **kw)


def primary_button(parent, text, command, width=140, height=40, **kw):
    return ctk.CTkButton(parent, text=text, command=command, width=width, height=height, corner_radius=9,
                         fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=ON_ACCENT,
                         text_color_disabled="#3B5870", font=sans(13, True), **kw)


def chip(parent, text=""):
    return ctk.CTkLabel(parent, text=f" {text} ", font=mono(11), fg_color=CHIP, text_color=CHIP_TEXT,
                        corner_radius=6, height=22)


def entry(parent, height=34, size=12, rtl_text=True, **kw):
    """Entry box; text the user types in their language is right-aligned in Farsi, paths and numbers are not."""
    return ctk.CTkEntry(parent, height=height, fg_color=kw.pop("fg_color", INPUT), border_color=BORDER_2,
                        font=sans(size), justify="right" if i18n.RTL and rtl_text else "left", **kw)


class Bar(ctk.CTkProgressBar):
    """Progress bar that fills from the right in Farsi (by swapping the fill and track colours)."""

    def __init__(self, parent, track, fill, **kw):
        self._track, self._fill, self._value = track, fill, 0.0
        super().__init__(parent, fg_color=track, progress_color=fill, **kw)
        self.show(0.0, fill)

    def show(self, value, color=None):
        self.stop()
        self.configure(mode="determinate")
        self._fill = color or self._fill
        self._value = value
        if i18n.RTL:
            self.configure(fg_color=self._fill, progress_color=self._track)
            self.set(1.0 - value)
        else:
            self.configure(fg_color=self._track, progress_color=self._fill)
            self.set(value)

    def busy(self, color):
        self.configure(mode="indeterminate", fg_color=self._track, progress_color=color)
        self.start()


def make_dot(color, size=14, radius=4.0):
    img = tk.PhotoImage(width=size, height=size)
    c = (size - 1) / 2
    for y in range(size):
        for x in range(size):
            if (x - c) ** 2 + (y - c) ** 2 <= radius ** 2:
                img.put(color, (x, y))
    return img


def bind_click(widgets, command):
    for w in widgets:
        w.bind("<Button-1>", lambda _e: command(), add="+")


def ask_yes_no(parent, title, message):
    message = display_text(message, px_width=380, font=(SANS, 12)) if i18n.RTL else message
    return messagebox.askyesno(vis(title), message, parent=parent)


class Tooltip:
    """Small hover hint. Works with plain Tk and CustomTkinter widgets."""

    def __init__(self, widget, text, delay=450):
        self.widget, self.text, self.delay = widget, text, delay
        self.tip = None
        self.job = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _=None):
        self._cancel()
        self.job = self.widget.after(self.delay, self._show)

    def _cancel(self):
        if self.job:
            self.widget.after_cancel(self.job)
            self.job = None

    def _show(self):
        if self.tip or not self.text:
            return
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.attributes("-topmost", True)
        self.tip.configure(bg=BORDER_2)
        width = int(280 * SCALE)
        text = display_text(self.text, px_width=width, font=(SANS, 12)) if i18n.RTL else self.text
        tk.Label(self.tip, text=text, bg=INPUT, fg=TEXT, font=sans(9), justify=justify(),
                 wraplength=0 if i18n.RTL else width, padx=9, pady=6).pack(padx=1, pady=1)
        self.tip.update_idletasks()
        x = self.widget.winfo_rootx() + 10
        if i18n.RTL:
            x = self.widget.winfo_rootx() + self.widget.winfo_width() - self.tip.winfo_reqwidth() - 10
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self.tip.wm_geometry(f"+{max(0, x)}+{y}")

    def _hide(self, _=None):
        self._cancel()
        if self.tip:
            self.tip.destroy()
            self.tip = None


def place_dialog(dialog, app, w, h, top=80):
    x = app.winfo_rootx() + max(0, (app.winfo_width() - w) // 2)
    y = app.winfo_rooty() + top
    dialog.geometry(f"{w}x{h}+{x}+{y}")
    dialog.configure(fg_color=BG)
    dialog.transient(app)

    def grab():
        try:
            dialog.focus()
            dialog.grab_set()
        except tk.TclError:
            pass

    dialog.after(150, grab)


def tree_heading(tree, key, text, anchor):
    tree.heading(key, text=vis(text), anchor=anchor)


# ---------------------------------------------------------------------------
# Location picker - search and pick countries, cities and servers
# ---------------------------------------------------------------------------
class LocationPicker(ctk.CTkToplevel):
    def __init__(self, app, locations, selected, on_done):
        super().__init__(app)
        self.app, self.on_done = app, on_done
        self.selected = set(selected)
        self.region = "All"
        self.item_keys = {}
        self.country_items = set()
        # Starred servers live on the app (they outlive this dialog). Only the server part is used here:
        # the picker filters locations, it has no protocol or port to show.
        self.favourites = app.starred_keys() | set(getattr(app, "client_favs", set()))

        self.title(vis(t("choose_locations")))
        place_dialog(self, app, 560, 700, top=40)
        self.minsize(460, 520)

        head = frame(self)
        head.pack(fill="x", padx=22, pady=(18, 0))
        title_row = frame(head)
        title_row.pack(fill="x")
        label(title_row, t("choose_locations"), 18, bold=True).pack(side=start())
        self.btn_update = ghost_button(title_row, t("update_list"), app.update_locations,
                                       width=app.text_width(t("updating"), sans(12)) + 28, height=30)
        self.btn_update.pack(side=end())
        Tooltip(self.btn_update, t("update_tip"))
        label(head, t("picker_hint"), 11, MUTED, wraplength=500).pack(anchor=a_start(), fill="x", pady=(2, 0))

        self.entry = entry(self, height=40, size=13, placeholder_text=t("search_locations"))
        self.entry.pack(fill="x", padx=22, pady=(14, 0))
        self.entry.bind("<KeyRelease>", self._on_search)
        self.entry.bind("<Down>", lambda _e: self._focus_tree())
        self.entry.bind("<Return>", lambda _e: self.done())

        # --- filters: free-only and favourites-only. Both are view filters; they never change the
        # selection, so ticking one and then unticking it brings the full list back untouched.
        filters = frame(self)
        filters.pack(fill="x", padx=22, pady=(8, 0))
        # Free servers are no longer a user-facing filter: the account type is detected from
        # the client and paid servers are skipped only where the account cannot use them.
        self.var_fav = ctk.BooleanVar(value=app.last_settings.get("show_favourites", False))
        for var, text, key in ((self.var_fav, t("filter_favourites"), "show_favourites"),):
            cb = ctk.CTkCheckBox(filters, text=text, variable=var, font=sans(12), checkbox_width=18,
                                 checkbox_height=18, corner_radius=4, border_width=2,
                                 fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=TEXT_2,
                                 command=lambda k=key: self._on_filter(k))
            cb.pack(side=start(), padx=pads(0, 14))
        self.btn_fav = ghost_button(filters, t("refresh_favourites"), self.refresh_favourites,
                                    width=app.text_width(t("refresh_favourites"), sans(12)) + 28, height=28)
        self.btn_fav.pack(side=end())

        self.chips = frame(self)
        self.chips.pack(fill="x", padx=22, pady=(10, 0))
        self.region_buttons = {}

        box = card(self, corner_radius=12)
        box.pack(fill="both", expand=True, padx=22, pady=(6, 0))
        box.grid_columnconfigure(gcol(0, 2), weight=1)
        box.grid_rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(box, columns=("sel",), show="tree", style="Pick.Treeview",
                                 selectmode="extended")
        self.tree.column("#0", width=360, stretch=True, anchor=a_start())
        self.tree.column("sel", width=96, anchor="center", stretch=False)
        self.tree.tag_configure("country", font=sans(10, True))
        self.tree.tag_configure("on", foreground=ACCENT)
        self.tree.tag_configure("empty", foreground=MUTED)
        sb = ctk.CTkScrollbar(box, command=self.tree.yview, button_color=BORDER_2, button_hover_color=HOVER)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=0, column=gcol(0, 2), sticky="nsew", padx=pads(8, 0), pady=8)
        sb.grid(row=0, column=gcol(1, 2), sticky="ns", padx=pads(0, 4), pady=8)
        # focus_set is bound FIRST and _on_click second. Tk stops a binding sequence at the first
        # handler that returns "break", and _on_click always does: with the orders swapped the click
        # never gave the tree the keyboard, so <space> and <Control-a> were dead until a second click.
        self.tree.bind("<Button-1>", lambda _e: self.tree.focus_set())
        self.tree.bind("<Button-1>", self._on_click, add="+")
        self.tree.bind("<Double-1>", lambda _e: "break")
        self.tree.bind("<space>", lambda _e: self._toggle_focused())
        self.tree.bind("<Return>", lambda _e: self.done())
        self.tree.bind("<Control-a>", lambda _e: self.select_all_shown())
        self.tree.bind("<Control-A>", lambda _e: self.select_all_shown())
        # On the dialog too, but it must not steal Ctrl+A from the search box: in an entry the key
        # means "select the text I typed", not "select every server in the list".
        self.bind("<Control-a>", self._on_ctrl_a)
        self.bind("<Control-A>", self._on_ctrl_a)
        self.bind("<KeyPress>", self._on_ctrl_a, add="+")   # layout-independent
        self.tree.bind("<Button-3>", self._on_right_click)
        if platform.system() == "Darwin":
            self.tree.bind("<Button-2>", self._on_right_click)

        self.lbl_count = label(self, "", 12, TEXT_2)
        self.lbl_count.pack(fill="x", padx=24, pady=(10, 0))
        foot = frame(self)
        foot.pack(fill="x", padx=22, pady=(8, 18))
        ghost_button(foot, t("select_shown"), self.select_shown,
                     width=app.text_width(t("select_shown"), sans(12)) + 28, height=36).pack(side=start())
        ghost_button(foot, t("clear"), self.clear, width=70, height=36).pack(side=start(), padx=pads(6, 0))
        primary_button(foot, t("done"), self.done, width=100, height=36).pack(side=end())
        ghost_button(foot, t("cancel"), self.close, width=80, height=36).pack(side=end(), padx=pads(0, 8))

        self.bind("<Escape>", lambda _e: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(200, self.entry.focus_set)
        self.set_locations(locations)

    def set_locations(self, locations):
        """(Re)loads the server list, e.g. after it was downloaded again."""
        self.total = len(locations)
        self.by_country = {}
        for l in sorted(locations, key=lambda l: (l["country"].lower(), l["city"].lower(), l["location"].lower())):
            self.by_country.setdefault(l["country"], []).append(l)
        self.selected &= {loc_key(l) for l in locations}

        for w in self.chips.winfo_children():
            w.destroy()
        self.region_buttons = {}
        regions = ["All"] + sorted({l["continent"] for l in locations})
        if any(l["country"].startswith("US ") for l in locations):
            regions.append("USA")
        line = None
        for i, region in enumerate(regions):
            if i % 5 == 0:
                line = frame(self.chips)
                line.pack(fill="x", pady=(0, 6))
            name = i18n.region_name(region)
            b = ctk.CTkButton(line, text=name, height=28, width=self.app.text_width(name, sans(11)) + 26,
                              corner_radius=14, border_width=1, font=sans(11), hover_color=HOVER,
                              command=lambda r=region: self.set_region(r))
            b.pack(side=start(), padx=pads(0, 6))
            self.region_buttons[region] = b
        self.set_region(self.region if self.region in self.region_buttons else "All")

    # -- data --
    def _matches(self):
        tokens = self.entry.get().lower().split()
        out = []
        for country, locs in self.by_country.items():
            locs = [l for l in locs if matches_region(l, self.region)]
            if self.var_fav.get():
                locs = [l for l in locs if loc_key(l) in self.favourites]
            if not locs:
                continue
            if tokens:
                country_hay = f"{country} {locs[0]['continent']} {i18n.region_name(locs[0]['continent'])}".lower()
                if not all(tok in country_hay for tok in tokens):
                    locs = [l for l in locs if all(
                        tok in f"{country} {l['continent']} {l['city']} {l['location']}".lower() for tok in tokens)]
            if locs:
                out.append((country, locs))
        return out, bool(tokens)

    def _on_filter(self, key):
        """Persist the tick and re-render. The selection is untouched by design."""
        self.app.config_data.setdefault("last_settings", {})[key] = bool(self.var_fav.get())
        self.render()

    def refresh_favourites(self):
        """Re-read the favourites from the client and re-render."""
        self.btn_fav.configure(state="disabled", text=t("updating"))
        self.app.worker.refresh_favourites_async(self.app, self._favourites_loaded)

    def _favourites_loaded(self, favourites, error):
        if not self.winfo_exists():
            return
        self.btn_fav.configure(state="normal", text=t("refresh_favourites"))
        if error:
            self.app.toast(t("favourites_failed", e=error), "warn")
            return
        self.favourites = set(favourites) | set(self.favourites)
        # Synced servers stay visible in the Starred tab as protocol-less entries; Test Starred is
        # what gives them a route. client_favs is the durable copy of the same set.
        # Merge, not replace: the client reports its own favourites, and a server starred from this
        # dialog (star_selected_servers) is not in that reply. Overwriting dropped it from the durable
        # list, so it vanished from the filter on the next start.
        self.app.client_favs = set(getattr(self.app, "client_favs", set())) | set(favourites)
        have = {(r["country"], r["city"], r["node"]) for r in self.app.starred}
        for key in self.favourites:
            # loc_key() is the only producer of these keys and always has three parts, but a stray
            # value must not take the whole sync down with a ValueError: skip it and say so.
            parts = key.split("|")
            if len(parts) != 3:
                continue
            country, city, node = parts
            if (country, city, node) not in have:
                self.app.starred.append({"city": city, "node": node, "country": country,
                                         "proto": "", "port": 0, "ping": None})
        self.app.save_all_config()
        self.render()
        self.app.render_starred()
        self.app.toast(t("favourites_loaded", n=num(len(self.favourites))), "success", ms=2200)

    # -- rendering --
    def render(self):
        self.tree.delete(*self.tree.get_children())
        self.item_keys.clear()
        self.country_items.clear()
        matches, searching = self._matches()
        pad = "" if i18n.RTL else "  "
        for country, locs in matches:
            cid = self.tree.insert("", "end", text=f"{pad}{country}", open=searching or len(matches) == 1,
                                   tags=("country",))
            self.country_items.add(cid)
            self.item_keys[cid] = [loc_key(l) for l in locs]
            for l in locs:
                iid = self.tree.insert(cid, "end", text=f"{pad}{loc_name(l['city'], l['location'])}")
                self.item_keys[iid] = [loc_key(l)]
        if not matches:
            self.tree.insert("", "end", text=f"{pad}{vis(t('no_match_locations'))}", tags=("empty",))
        self.refresh_marks()

    def refresh_marks(self):
        for iid, keys in self.item_keys.items():
            n = sum(k in self.selected for k in keys)
            if iid in self.country_items:
                mark = "☑" if n == len(keys) else "▣" if n else "☐"
                count = f"{n}/{len(keys)}" if n else str(len(keys))
                text = f"{count}   {mark}" if i18n.RTL else f"{mark}   {count}"
                self.tree.item(iid, values=(text,), tags=("country", "on") if n else ("country",))
            else:
                self.tree.item(iid, values=("☑" if n else "☐",), tags=("on",) if n else ())
        n = len(self.selected)
        shown = sum(len(locs) for _, locs in self._matches()[0])
        if self.var_fav.get() or self.entry.get().strip():
            # With a filter active, "199 selected" alone is confusing: say how many of them the
            # filter is actually showing.
            self.lbl_count.configure(text=t("n_shown_selected", shown=num(shown), n=num(n)))
        else:
            self.lbl_count.configure(text=t("n_selected", n=num(n), total=num(self.total)) if n
                                     else t("nothing_selected", total=num(self.total)))

    def set_region(self, region):
        self.region = region
        for name, b in self.region_buttons.items():
            active = name == region
            b.configure(fg_color=ACCENT_SOFT if active else "transparent",
                        border_color=ACCENT_LINE if active else BORDER_2,
                        text_color=TEXT if active else TEXT_2)
        self.render()

    # -- interaction --
    def _on_search(self, event):
        if event.keysym in ("Down", "Return", "Escape"):
            return
        self.render()

    def _focus_tree(self):
        children = self.tree.get_children()
        if children:
            self.tree.focus_set()
            self.tree.focus(children[0])
            self.tree.selection_set(children[0])

    def _on_click(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid or iid not in self.item_keys:
            return None
        if "indicator" in self.tree.identify_element(event.x, event.y):
            return None  # let the tree expand/collapse
        if iid in self.country_items and self.tree.identify_column(event.x) == "#0":
            self.tree.item(iid, open=not self.tree.item(iid, "open"))
        else:
            self.toggle(iid)
        self.tree.focus(iid)
        if event.state & 0x0004:      # Ctrl: add/remove this row from the selection
            sel = set(self.tree.selection())
            self.tree.selection_set(tuple(sel ^ {iid}))
        elif event.state & 0x0001:    # Shift: extend from the anchor
            self.tree.selection_add(iid)
            self.tree.see(iid)
        else:
            self.tree.selection_set(iid)
        return "break"

    def _on_right_click(self, event):
        """Star/unstar menu on the selected server rows."""
        iid = self.tree.identify_row(event.y)
        if iid and iid in self.item_keys and iid not in self.tree.selection():
            self.tree.selection_set(iid)
            self.tree.focus(iid)
        menu = tk.Menu(self, tearoff=0, bg=INPUT, fg=TEXT, activebackground=SELECTED,
                       activeforeground=TEXT, bd=0, font=sans(10))
        menu.add_command(label=vis(t("picker_star")), command=self.star_selected_servers)
        menu.add_command(label=vis(t("picker_unstar")), command=self.unstar_selected_servers)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    VK_A = 65          # the A key on every Windows layout, whatever the layout types for it

    def _on_ctrl_a(self, event):
        """Ctrl+A on the dialog: leave the entry alone, otherwise select every visible server.

        Matched by virtual-key code: under a Persian or Russian keyboard Tk resolves <Control-a>
        against a different character and a keysym binding never fires.
        """
        if event.keycode != self.VK_A or not (event.state & 0x4):
            return None
        # self.entry is a CTkEntry; the widget that reports the key is the inner tkinter.Entry, so
        # an identity check against self.entry never matched and Ctrl+A in the search box selected
        # servers instead of the text.
        if is_text_widget(event.widget):
            return None      # let the entry do its own select-all
        self.select_all_shown()
        return "break"

    def select_all_shown(self):
        """Ctrl+A: select every visible server row (countries are containers, so they are skipped)."""
        rows = [iid for iid in self.tree.get_children("")
                for iid in ([iid] + list(self.tree.get_children(iid)))
                if iid in self.item_keys and iid not in self.country_items]
        if rows:
            self.tree.selection_set(tuple(rows))
        return "break"

    def _toggle_focused(self):
        """Space toggles the test checkbox of every selected row, not just the focused one."""
        rows = [iid for iid in self.tree.selection() if iid in self.item_keys]
        if not rows:
            rows = [self.tree.focus()] if self.tree.focus() in self.item_keys else []
        if rows:
            # One decision for the whole selection: if any is unchecked, check them all, else clear.
            uncheck = all(all(k in self.selected for k in self.item_keys[iid]) for iid in rows)
            for iid in rows:
                keys = self.item_keys[iid]
                if uncheck:
                    self.selected.difference_update(keys)
                else:
                    self.selected.update(keys)
            self.refresh_marks()
        return "break"

    def star_selected_servers(self):
        """Add every selected server as a client favourite (no proto/port: it was never tested here)."""
        keys = set()
        for iid in self.tree.selection():
            keys |= self.item_keys.get(iid, set())
        if not keys:
            return
        self.favourites |= keys
        self.app.client_favs = set(getattr(self.app, "client_favs", set())) | keys
        # The Starred tab reads self.app.starred, not client_favs, so a server starred here has to get
        # its routeless entry too - otherwise it shows up in the filter but not in the list, and the two
        # views disagree about what is starred.
        have = {f"{r['country']}|{r['city']}|{r['node']}" for r in self.app.starred}
        for key in keys - have:
            parts = key.split("|")
            if len(parts) != 3:
                continue
            country, city, node = parts
            self.app.starred.append({"city": city, "node": node, "country": country,
                                     "proto": "", "port": 0, "ping": None})
        self.app.save_all_config()
        self.app.render_starred()
        if not self.app.worker_running():
            self.app.update_scope_preview()
        self.render()
        self.app.toast(t("favourites_loaded", n=num(len(keys))), "success", ms=2200)

    def unstar_selected_servers(self):
        keys = set()
        for iid in self.tree.selection():
            keys |= self.item_keys.get(iid, set())
        if not keys:
            return
        self.favourites -= keys
        self.app.client_favs = set(getattr(self.app, "client_favs", set())) - keys
        # and the matching Starred rows, which is where the same server is actually listed
        self.app.starred = [r for r in self.app.starred
                            if f"{r['country']}|{r['city']}|{r['node']}" not in keys]
        self.app.save_all_config()
        self.app.render_starred()
        if not self.app.worker_running():
            self.app.update_scope_preview()
        self.render()
        self.app.toast(t("favourite_removed", name=num(len(keys))), "info", ms=2200)

    def toggle(self, iid):
        keys = self.item_keys[iid]
        if all(k in self.selected for k in keys):
            self.selected.difference_update(keys)
        else:
            self.selected.update(keys)
        self.refresh_marks()

    def select_shown(self):
        for iid in self.country_items:
            self.selected.update(self.item_keys[iid])
        self.refresh_marks()

    def clear(self):
        self.selected.clear()
        self.refresh_marks()

    def done(self):
        """Close with the chosen servers.

        Refusing an empty selection here, not only in the caller, because closing the dialog and
        then complaining in a toast leaves the user looking at a picker that shut with nothing
        chosen - and an empty set is indistinguishable from "no selection yet" once it is stored.
        """
        if not self.selected:
            self.app.toast(t("picker_needs_one"), "warn", ms=3200)
            return
        self.on_done(set(self.selected))
        self.close()

    def close(self):
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
def failure_suffix(reason):
    """' — Handshake blocked' for a log line, or '' when there is nothing useful to say.

    Lives beside the class rather than inside it because the worker writes these log lines, and it
    must render the reason the same way the old Status column did: one place, one wording.
    """
    if not reason:
        return ""
    key = f"reason_{reason}"
    if key not in i18n.STRINGS:
        return ""
    return f" — {t(key)}"


class App(ctk.CTk):
    # (key, title string, width, numeric)
    RESULT_COLUMNS = [("#0", "col_location", 210, False), ("country", "col_country", 120, False),
                      ("route", "col_route", 118, False), ("status", "col_result", 120, False),
                      ("time", "col_connect", 70, True), ("ping", "col_ping", 70, True),
                      ("loss", "col_loss", 60, True)]
    BEST_COLUMNS = [("#0", "col_location", 260, False), ("country", "col_country", 130, False),
                    ("route", "col_route", 120, False), ("ping", "col_ping", 76, True),
                    ("loss", "col_loss", 64, True), ("time", "col_connect", 80, True)]
    STARRED_COLUMNS = [("#0", "col_location", 200, False), ("country", "col_country", 100, False),
                       ("route", "col_route", 100, False), ("status", "col_result", 100, False),
                       ("ping", "col_ping", 70, True), ("tested", "col_tested", 130, True)]
    SORT_KEYS = {
        "#0": lambda r: (r["city"].lower(), r["node"].lower()),
        "country": lambda r: r["country"].lower(),
        "route": lambda r: (r["proto"], r["port"]),
        "status": lambda r: r["status"],
        "time": lambda r: r["duration"] if r["status"] == "SUCCESS" else float("inf"),
        "ping": lambda r: r["ping"] if r["ping"] is not None else float("inf"),
        "loss": lambda r: r["loss"] if r["loss"] is not None else float("inf"),
    }
    PHASES = ["phase_disconnect", "phase_connect", "phase_settle", "phase_ping"]
    VIEWS = ["Results", "Best routes", "Starred", "Log"]
    VIEW_KEYS = {"Results": "tab_results", "Best routes": "tab_best", "Starred": "tab_starred",
                 "Log": "tab_log"}
    FILTER_KEYS = {"All": "filter_all", "Connected": "filter_connected", "Failed": "filter_failed"}

    def __init__(self):
        global SCALE
        self.config_data = ConfigManager.load_config()
        if not self.config_data.get("language"):
            self.config_data["language"] = i18n.detect_language()
        i18n.set_language(self.config_data["language"])
        _FONT_CACHE.clear()

        super().__init__()
        init_fonts(self)
        try:
            self.scale = ctk.ScalingTracker.get_window_scaling(self)
        except Exception:
            self.scale = 1.0
        SCALE = self.scale
        self.relaunch = False
        self.title(APP_NAME)
        self.geometry("1280x860")
        self.minsize(1100, 720)
        self.configure(fg_color=BG)

        self._ui_queue = queue.Queue()
        self._toast = None
        self._picker = None
        self.protocol_vars = {}
        self.port_vars = {}
        self.port_buttons = {}
        self.results = []
        self.sort_col = None
        self.starred_sort_col = None
        self.starred_sort_desc = False
        self.sort_desc = False
        self.result_filter = "All"
        self.view = "Results"
        self.step = None
        self.run = None
        self.connected_to = None
        self.timing_open = False

        self.last_settings = self.config_data.get("last_settings", {})
        self.saved_profiles = self.config_data.get("saved_profiles", {})
        self.priority_order = self.sanitize_priority(self.last_settings.get("priority_order"))
        self.current_profile_name = "Manual"
        self.locations = LocationManager.load_locations()
        self.all_keys = {loc_key(l) for l in self.locations}
        self.selected_keys = set()
        # Two different things, kept apart on purpose:
        #   self.starred       routes this app proved work (server + proto:port), in the Starred tab
        #   self.client_favs   servers favourited in the Windscribe client itself, which knows no
        #                      protocol or port. They drive the "favourites only" location filter and
        #                      nothing else; they must never appear as testable starred routes.
        self.starred = normalise_starred(self.last_settings.get("starred_routes"))
        self.client_favs = {k for k in (self.last_settings.get("client_favourites") or [])
                            if isinstance(k, str) and k.count("|") == 2}
        # A synced client favourite is kept as a starred entry with no protocol yet, so it is visible
        # in the Starred tab and survives a restart. It is not testable until Test Starred gives it a
        # protocol; valid_starred() is what keeps it out of a run until then.
        for key in self.client_favs:
            country, city, node = key.split("|")
            if not any(r["country"] == country and r["city"] == city and r["node"] == node
                       for r in self.starred):
                self.starred.append({"city": city, "node": node, "country": country,
                                     "proto": "", "port": 0, "ping": None})
        # Sidebar filters narrow the test set itself (unlike the dialog's, which are view-only).
        # Kept as a constant for callers that still ask; the manual toggle is gone.
        self.filter_free = False
        self.filter_favourites = bool(self.last_settings.get("filter_favourites", False))
        self.best_per_country = bool(self.last_settings.get("best_per_country", False))
        self._probing_routes = None
        self.sidebar_open = bool(self.config_data.get("sidebar_open", True))

        size, radius = max(10, int(14 * self.scale)), 4.0 * self.scale
        # DROPPED is a real status: the handshake worked and the tunnel died before a ping came
        # back. Without this key render_results raised KeyError and the table never drew.
        self.dots = {"SUCCESS": make_dot(GOOD, size, radius), "FAILURE": make_dot(BAD, size, radius),
                     "DROPPED": make_dot(WARN, size, radius),
                     "INVALID_LOC": make_dot(WARN, size, radius), "CLI_STUCK": make_dot(BAD, size, radius),
                     "fast": make_dot(GOOD, size, radius),
                     "medium": make_dot(WARN, size, radius), "slow": make_dot(BAD, size, radius)}

        self.init_vars()
        # Opened before setup_ui(): the widgets report their own state while being built, and those
        # lines belong in the file too. Append, not truncate - the app relaunches itself after a
        # language change, and truncating there threw away the evidence of the run just finished.
        # Rotate once past LOG_MAX_BYTES so it cannot grow without bound.
        try:
            if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > LOG_MAX_BYTES:
                os.replace(LOG_FILE, LOG_FILE + ".1")
            self.log_file = open(LOG_FILE, "a", encoding="utf-8")
            self.log_file.write(f"\n=== {datetime.datetime.now():%Y-%m-%d %H:%M:%S} started ===\n")
            self.log_file.flush()
        except OSError:
            self.log_file = None
        self.setup_ui()
        self.worker = WindscribeWorker(self, resolve_cli(self.entry_cli.get()) or DEFAULT_CLI)
        self.apply_config_to_ui(self.last_settings)
        self.reload_results_table()
        self.refresh_cli_status()
        self.refresh_locations_info()
        self.restore_window()
        self.bind_shortcuts()
        self.apply_sidebar_state()

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(60, self._drain_ui_queue)
        self.after(1000, self._tick)

    # ---------------- thread-safe UI bridge ----------------
    def post(self, fn, *args, **kwargs):
        """Called from the worker thread; the callable runs on the Tk main thread."""
        self._ui_queue.put((fn, args, kwargs))

    def _drain_ui_queue(self):
        try:
            while True:
                fn, args, kwargs = self._ui_queue.get_nowait()
                try:
                    fn(*args, **kwargs)
                except Exception as e:
                    print(f"UI error: {e}")
        except queue.Empty:
            pass
        self.after(60, self._drain_ui_queue)

    # ---------------- data ----------------
    @staticmethod
    def sanitize_priority(order):
        order = [p for p in (order or []) if p in DEFAULT_PROTOCOLS]
        return order + [p for p in DEFAULT_PROTOCOLS if p not in order]

    def init_vars(self):
        saved_protocols = self.last_settings.get("protocols", {})
        for proto, ports in DEFAULT_PROTOCOLS.items():
            self.protocol_vars[proto] = ctk.BooleanVar(value=saved_protocols.get(proto, {}).get("enabled", True))
            self.protocol_vars[proto].trace_add("write", lambda *_: self.update_scope_preview(user_change=True))
            self.port_vars[proto] = {}
            saved_ports = saved_protocols.get(proto, {}).get("ports", {})
            for port in ports:
                self.port_vars[proto][port] = ctk.BooleanVar(value=saved_ports.get(str(port), True))

    def text_width(self, text, font):
        """Width in CustomTkinter's unscaled units."""
        return int(measure(font, text) / self.scale)

    def worker_running(self):
        return hasattr(self, "worker") and self.worker.running

    def scope_locations(self):
        if self.selected_keys:
            locs = [l for l in self.locations if loc_key(l) in self.selected_keys]
        else:
            locs = self.locations
        # The sidebar filters live here, the one place the test count and the run both read from, so
        # the header and the queue can never disagree about what is being tested.
        if self.filter_favourites:
            keys = self.starred_keys()
            locs = [l for l in locs if loc_key(l) in keys]
        return locs

    @staticmethod
    def servers_in(n, countries):
        if countries == 1:
            return t("servers_in_one", n=num(n))
        return t("servers_in", n=num(n), c=num(countries))

    def scope_summary(self):
        """(title, subtitle) describing the selected locations."""
        if not self.selected_keys:
            return t("all_servers"), self.servers_in(len(self.locations), len({l["country"] for l in self.locations}))
        chosen = self.scope_locations()
        names, covered = [], set()
        for continent in sorted({l["continent"] for l in self.locations}):
            group = [l for l in self.locations if l["continent"] == continent]
            if all(loc_key(l) in self.selected_keys for l in group):
                names.append(i18n.region_name(continent))
                covered.update(l["country"] for l in group)
        for country in sorted({l["country"] for l in chosen} - covered):
            group = [l for l in self.locations if l["country"] == country]
            if all(loc_key(l) in self.selected_keys for l in group):
                names.append(country)
            else:
                names.extend(sorted({l["city"] for l in chosen if l["country"] == country}))
        sep = "، " if i18n.RTL else ", "
        title = sep.join(names[:2]) + (t("more", n=len(names) - 2) if len(names) > 2 else "")
        return title, self.servers_in(len(chosen), len({l["country"] for l in chosen}))

    # ---------------- layout ----------------
    def setup_ui(self):
        self.grid_columnconfigure(gcol(1, 2), weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.setup_tree_styles()
        self.build_sidebar()
        self.build_rail()
        self.build_main()

    def setup_tree_styles(self):
        style = ttk.Style()
        style.theme_use("clam")
        row_h = int(32 * self.scale)
        for name, bg in (("AS", CARD), ("Pick", CARD)):
            style.configure(f"{name}.Treeview", background=bg, fieldbackground=bg, foreground=TEXT, borderwidth=0,
                            rowheight=row_h, font=sans(10), indent=int(18 * self.scale))
            style.map(f"{name}.Treeview", background=[("selected", SELECTED)], foreground=[("selected", TEXT)])
            style.layout(f"{name}.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.configure("AS.Treeview.Heading", background=CARD, foreground=MUTED, relief="flat", borderwidth=0,
                        font=sans(9, True), padding=(8, 8))
        style.map("AS.Treeview.Heading", background=[("active", HOVER)], foreground=[("active", TEXT)])
        style.configure("Treeitem.indicator", foreground=MUTED)

    def draw_logo(self, parent):
        box = ctk.CTkFrame(parent, width=34, height=34, corner_radius=9, fg_color="#16202B", border_width=1,
                           border_color="#27384A")
        box.grid_propagate(False)
        s = self.scale
        size = int(20 * s)
        c = tk.Canvas(box, width=size, height=size, bg="#16202B", highlightthickness=0, bd=0)
        c.place(relx=0.5, rely=0.5, anchor="center")
        cx, cy = size / 2, size * 0.85
        for r in (4.5, 9, 13.5):
            r *= s
            c.create_arc(cx - r, cy - r, cx + r, cy + r, start=45, extent=90, style="arc", outline=ACCENT,
                         width=max(2, int(2 * s)))
        d = 1.4 * s
        c.create_oval(cx - d, cy - d, cx + d, cy + d, fill=ACCENT, outline=ACCENT)
        return box

    def edge_line(self, panel):
        """1px border on the side of the sidebar that faces the content."""
        ctk.CTkFrame(panel, fg_color=BORDER, width=1, height=1, corner_radius=0).place(
            relx=0.0 if i18n.RTL else 1.0, rely=0, relheight=1, anchor="nw" if i18n.RTL else "ne")

    # ---- sidebar ----
    def build_sidebar(self):
        side = ctk.CTkFrame(self, fg_color=SIDEBAR, corner_radius=0, width=320)
        side.grid(row=0, column=gcol(0, 2), sticky="nsew")
        side.grid_propagate(False)
        side.grid_rowconfigure(1, weight=1)
        side.grid_columnconfigure(0, weight=1)
        self.edge_line(side)
        self.sidebar = side

        head = frame(side)
        head.grid(row=0, column=0, sticky="ew", padx=18, pady=(18, 6))
        head.grid_columnconfigure(gcol(1, 3), weight=1)
        self.draw_logo(head).grid(row=0, column=gcol(0, 3), rowspan=2, padx=pads(0, 10))
        label(head, APP_NAME, 16, bold=True).grid(row=0, column=gcol(1, 3), sticky=a_start())
        label(head, t("tagline", v=APP_VERSION), 10, MUTED).grid(row=1, column=gcol(1, 3), sticky=a_start())
        btn = icon_button(head, "menu" if i18n.RTL else "collapse", self.toggle_sidebar, size=30,
                          fg_color="transparent", border_color=SIDEBAR)
        btn.grid(row=0, column=gcol(2, 3), rowspan=2)
        Tooltip(btn, t("hide_panel_tip"))

        scroll = ctk.CTkScrollableFrame(side, fg_color="transparent", corner_radius=0,
                                        scrollbar_button_color=BORDER_2, scrollbar_button_hover_color=HOVER)
        scroll.grid(row=1, column=0, sticky="nsew", padx=pads(0, 2))
        self.sidebar_scroll = scroll
        px = 16

        # --- Profile ---
        caps(scroll, t("profile")).pack(fill="x", padx=px, pady=(16, 6))
        row = frame(scroll)
        row.pack(fill="x", padx=px)
        self.combo_profiles = ctk.CTkComboBox(
            row, values=list(self.saved_profiles.keys()), command=self.load_profile, height=36, state="readonly",
            fg_color=INPUT, border_color=BORDER_2, button_color=INPUT, button_hover_color=HOVER,
            dropdown_fg_color=INPUT, dropdown_hover_color=HOVER, dropdown_text_color=TEXT, font=sans(12),
            dropdown_font=sans(12), justify=justify())
        self.combo_profiles.pack(side=start(), fill="x", expand=True)
        self.set_profile_placeholder()
        b = icon_button(row, "save", self.ask_profile_name, size=36, fg_color=INPUT)
        b.pack(side=start(), padx=pads(6, 0))
        Tooltip(b, t("save_profile_tip"))
        b = icon_button(row, "delete", self.delete_profile, size=36, fg_color=INPUT)
        b.pack(side=start(), padx=pads(6, 0))
        Tooltip(b, t("delete_profile_tip"))

        # --- Locations ---
        lh = frame(scroll)
        lh.pack(fill="x", padx=px, pady=(20, 6))
        caps(lh, t("locations")).pack(side=start())
        self.btn_update_list = ctk.CTkButton(lh, text=t("update_list"), command=self.update_locations, width=20,
                                             height=20, fg_color="transparent", hover_color=HOVER,
                                             text_color=ACCENT, text_color_disabled=MUTED, font=sans(11))
        self.btn_update_list.pack(side=end())
        self.tip_update_list = Tooltip(self.btn_update_list, "")
        sc = ctk.CTkFrame(scroll, fg_color=INPUT, corner_radius=10, border_width=1, border_color=BORDER_2)
        sc.pack(fill="x", padx=px)
        sc.grid_columnconfigure(gcol(0, 2), weight=1)
        self.lbl_scope_title = label(sc, "", 13, bold=True)
        self.lbl_scope_title.grid(row=0, column=gcol(0, 2), sticky=a_start(), padx=pads(12, 6), pady=(10, 0))
        self.lbl_scope_sub = label(sc, "", 11, MUTED)
        self.lbl_scope_sub.grid(row=1, column=gcol(0, 2), sticky=a_start(), padx=pads(12, 6), pady=(0, 10))
        change = ctk.CTkLabel(sc, text=t("change"), font=sans(12, True), text_color=ACCENT, cursor="hand2")
        change.grid(row=0, column=gcol(1, 2), rowspan=2, padx=pads(0, 12))
        bind_click([sc, self.lbl_scope_title, self.lbl_scope_sub, change], self.open_location_picker)
        Tooltip(change, t("change_tip"))

        # Two compact filters that narrow the test set itself, so the count below follows immediately.
        filters = frame(scroll)
        filters.pack(fill="x", padx=px, pady=(6, 0))
        self.sw_sidebar_fav = ctk.CTkSwitch(filters, text=t("sidebar_favourites"), font=sans(12),
                                            text_color=TEXT_2, switch_width=34, switch_height=18, width=34,
                                            progress_color=ACCENT, button_color=TEXT,
                                            button_hover_color="#FFFFFF", fg_color=BORDER_2,
                                            command=lambda: self.set_sidebar_filters())
        self.sw_sidebar_fav.pack(side=start(), padx=pads(14, 0))
        if self.filter_favourites:
            self.sw_sidebar_fav.select()

        tests = ctk.CTkFrame(scroll, fg_color="#141922", corner_radius=8, border_width=1, border_color="#2A3442")
        tests.pack(fill="x", padx=px, pady=(8, 0))
        self.lbl_scope_math = label(tests, "", 12, TEXT_2)
        self.lbl_scope_math.pack(side=start(), padx=11, pady=8)
        self.lbl_scope_tests = label(tests, "", font=mono(12, True))
        self.lbl_scope_tests.pack(side=end(), padx=11, pady=8)
        self.lbl_no_locations = label(scroll, t("no_list_hint"), 11, WARN, wraplength=270)
        self.locations_hint_anchor = tests

        # --- Protocols ---
        ph = frame(scroll)
        ph.pack(fill="x", padx=px, pady=(20, 6))
        caps(ph, t("protocols")).pack(side=start())
        self.btn_smart_probe = ctk.CTkButton(
            ph, text=t("smart_probe"), width=10, height=22, fg_color="transparent", hover_color=HOVER,
            text_color=ACCENT, text_color_disabled=MUTED, font=sans(11), command=self.start_smart_probe)
        self.btn_smart_probe.pack(side=end())
        Tooltip(self.btn_smart_probe, t("smart_probe_tip"))
        label(ph, t("top_first"), 10, MUTED).pack(side=end(), padx=pads(0, 8))
        self.protocol_container = ctk.CTkFrame(scroll, fg_color=BORDER, corner_radius=10)
        self.protocol_container.pack(fill="x", padx=px)
        self.refresh_protocol_list()

        # --- Options ---
        caps(scroll, t("options")).pack(fill="x", padx=px, pady=(20, 4))
        self.sw_resume = self.make_switch(scroll, t("opt_resume"), t("opt_resume_tip"))
        self.sw_random_cities = self.make_switch(scroll, t("opt_shuffle"), t("opt_shuffle_tip"))
        self.sw_chaos = self.make_switch(scroll, t("opt_chaos"), t("opt_chaos_tip"))
        self.sw_stop_success = self.make_switch(scroll, t("opt_stop"), t("opt_stop_tip"))

        self.btn_timing = ctk.CTkButton(scroll, text="", anchor=a_start(), height=30, fg_color="transparent",
                                        hover_color=HOVER, text_color=TEXT_2, font=sans(12),
                                        command=self.toggle_timing)
        self.btn_timing.pack(fill="x", padx=px - 6, pady=(8, 0))
        self.timing_frame = frame(scroll)
        grid = frame(self.timing_frame)
        grid.pack(fill="x", padx=px)
        grid.grid_columnconfigure((0, 1), weight=1, uniform="t")
        self.entry_ping_host = self.make_grid_entry(grid, t("ping_host"), 0, 0, colspan=2,
                                                    tip=t("ping_host_tip"), rtl_text=False)
        self.entry_ping_count = self.make_grid_entry(grid, t("pings_per_test"), 2, 0, tip="1 – 20")
        self.entry_timeout = self.make_grid_entry(grid, t("connect_timeout"), 2, 1, tip=t("connect_timeout_tip"))
        self.entry_settle = self.make_grid_entry(grid, t("settle_delay"), 4, 0, tip=t("settle_delay_tip"))
        label(grid, t("windscribe_cli"), 11, MUTED).grid(row=6, column=0, columnspan=2, sticky=a_start(),
                                                         pady=(10, 3))
        cli_row = frame(grid)
        cli_row.grid(row=7, column=0, columnspan=2, sticky="ew")
        self.entry_cli = entry(cli_row, size=11, rtl_text=False)
        self.entry_cli.pack(side=start(), fill="x", expand=True)
        self.entry_cli.insert(0, self.config_data.get("cli_path") or DEFAULT_CLI)
        self.entry_cli.bind("<FocusOut>", lambda _e: self.refresh_cli_status())
        self.entry_cli.bind("<Return>", lambda _e: self.refresh_cli_status())
        ghost_button(cli_row, t("browse"), self.browse_cli, width=64, height=34, fg_color=INPUT).pack(
            side=start(), padx=pads(6, 0))
        for e in (self.entry_ping_host, self.entry_ping_count, self.entry_timeout):
            e.bind("<KeyRelease>", lambda _e: self.update_timing_summary(), add="+")
        frame(scroll, height=16).pack()

        # --- Language + CLI status ---
        lang_row = frame(side)
        lang_row.grid(row=2, column=0, sticky="ew", padx=16, pady=(8, 0))
        codes = list(i18n.LANGUAGES)
        names = [i18n.LANGUAGES[c] for c in (codes[::-1] if i18n.RTL else codes)]
        self.seg_lang = ctk.CTkSegmentedButton(
            lang_row, values=names, command=self.change_language, height=30, font=sans(12),
            fg_color=DEEP, selected_color="#20262F", selected_hover_color="#262D37", unselected_color=DEEP,
            unselected_hover_color=HOVER, text_color=TEXT, corner_radius=8)
        self.seg_lang.set(i18n.LANGUAGES[i18n.LANG])
        self.seg_lang.pack(fill="x")

        self.cli_pill = ctk.CTkFrame(side, corner_radius=10, border_width=1, height=40)
        self.cli_pill.grid(row=3, column=0, sticky="ew", padx=16, pady=(8, 16))
        self.cli_dot = ctk.CTkLabel(self.cli_pill, text="●", font=sans(10))
        self.cli_dot.pack(side=start(), padx=pads(12, 6), pady=8)
        self.cli_text = label(self.cli_pill, "", 12)
        self.cli_text.pack(side=start(), pady=8)
        bind_click([self.cli_pill, self.cli_dot, self.cli_text], self.focus_cli_entry)

    def build_rail(self):
        rail = ctk.CTkFrame(self, fg_color=SIDEBAR, corner_radius=0, width=64)
        rail.grid(row=0, column=gcol(0, 2), sticky="nsew")
        rail.grid_propagate(False)
        self.edge_line(rail)
        self.rail = rail
        inner = frame(rail)
        inner.pack(fill="y", expand=True, pady=18)
        self.draw_logo(inner).pack(pady=(0, 18))
        for name, tip, cmd in (("menu", t("show_panel_tip"), self.toggle_sidebar),
                               ("globe", t("locations_tip"), lambda: (self.toggle_sidebar(),
                                                                     self.open_location_picker())),
                               ("list", t("protocols"), self.toggle_sidebar),
                               ("sliders", t("ping_timing"), lambda: (self.toggle_sidebar(),
                                                                     self.toggle_timing(True)))):
            b = icon_button(inner, name, cmd, size=44, icon_size=16, fg_color="transparent", border_color=SIDEBAR,
                            text_color=TEXT_2)
            b.pack(pady=3)
            Tooltip(b, tip)
        self.rail_dot = ctk.CTkLabel(rail, text="●", font=sans(12), cursor="hand2")
        self.rail_dot.pack(side="bottom", pady=18)
        bind_click([self.rail_dot], lambda: (self.toggle_sidebar(), self.focus_cli_entry()))
        rail.grid_remove()

    def make_switch(self, parent, text, tip=None):
        row = frame(parent)
        row.pack(fill="x", padx=16, pady=2)
        lbl = label(row, text, 12, TEXT_2)
        lbl.pack(side=start(), pady=4)
        sw = ctk.CTkSwitch(row, text="", width=40, switch_width=36, switch_height=20, progress_color=ACCENT,
                           button_color=TEXT, button_hover_color="#FFFFFF", fg_color=BORDER_2)
        sw.pack(side=end())
        bind_click([lbl], sw.toggle)
        if tip:
            Tooltip(lbl, tip)
        return sw

    def make_grid_entry(self, parent, text, row, col, colspan=1, tip=None, rtl_text=True):
        c = gcol(col, 2) if colspan == 1 else 0
        label(parent, text, 11, MUTED).grid(row=row, column=c, columnspan=colspan, sticky=a_start(), pady=(8, 3))
        e = entry(parent, rtl_text=rtl_text)
        e.grid(row=row + 1, column=c, columnspan=colspan, sticky="ew",
               padx=(0, 0) if colspan > 1 else pads(0, 6) if col == 0 else (0, 0))
        e.bind("<Key>", lambda _e: e.configure(border_color=BORDER_2), add="+")
        if tip:
            Tooltip(e, tip)
        return e

    # ---- main area ----
    def build_main(self):
        main = frame(self)
        main.grid(row=0, column=gcol(1, 2), sticky="nsew", padx=24, pady=(18, 22))
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(3, weight=1)

        self.build_header(main)
        self.live_card = self.build_live_card(main)
        self.live_card.grid(row=1, column=0, sticky="ew", pady=(16, 0))
        self.rec_card = self.build_rec_card(main)
        self.rec_card.grid(row=1, column=0, sticky="ew", pady=(16, 0))
        self.rec_card.grid_remove()
        self.build_stats(main).grid(row=2, column=0, sticky="ew", pady=(16, 0))

        bottom = frame(main)
        bottom.grid(row=3, column=0, sticky="nsew", pady=(16, 0))
        bottom.grid_columnconfigure(gcol(0, 2), weight=1)
        bottom.grid_rowconfigure(0, weight=1)
        self.build_results_card(bottom).grid(row=0, column=gcol(0, 2), sticky="nsew")
        side = frame(bottom, width=290)
        side.grid(row=0, column=gcol(1, 2), sticky="ns", padx=pads(16, 0))
        side.pack_propagate(False)
        self.build_insights(side)

    def build_header(self, parent):
        h = frame(parent)
        h.grid(row=0, column=0, sticky="ew")
        n = 6
        h.grid_columnconfigure(gcol(0, n), weight=1)
        left = frame(h)
        left.grid(row=0, column=gcol(0, n), sticky=a_start())
        tr = frame(left)
        tr.pack(anchor=a_start())
        self.lbl_title = label(tr, t("ready"), 20, bold=True)
        self.lbl_title.pack(side=start())
        self.lbl_badge = ctk.CTkLabel(tr, text="", font=sans(11), corner_radius=10, height=22)
        self.lbl_sub = label(left, "", 12, MUTED)
        self.lbl_sub.pack(anchor=a_start())

        self.lbl_conn = ctk.CTkLabel(h, text="", font=sans(11), fg_color=GOOD_SOFT, text_color=GOOD_TEXT,
                                     corner_radius=14, height=30)
        self.lbl_conn.grid(row=0, column=gcol(1, n), padx=pads(8, 0))
        self.lbl_conn.grid_remove()

        def width_for(*keys, minimum=108, font=sans(12)):
            return max([minimum] + [self.text_width(t(k), font) + 36 for k in keys])

        self.btn_export = ghost_button(h, t("export_csv"), self.export_csv, width=width_for("export_csv"),
                                       height=40, corner_radius=9)
        self.btn_export.grid(row=0, column=gcol(2, n), padx=pads(10, 0))
        Tooltip(self.btn_export, t("export_tip"))
        self.btn_disconnect = ghost_button(h, t("disconnect"), self.disconnect_vpn, width=width_for("disconnect"),
                                           height=40, corner_radius=9)
        self.btn_disconnect.grid(row=0, column=gcol(3, n), padx=pads(8, 0))
        Tooltip(self.btn_disconnect, t("disconnect_tip"))
        main_width = max(176, self.text_width(t("start_n", n="0,000"), sans(13, True)) + 40)
        self.btn_start = primary_button(h, t("start"), self.start_job, width=main_width, height=40)
        self.btn_start.grid(row=0, column=gcol(4, n), padx=pads(8, 0))
        Tooltip(self.btn_start, t("start_tip"))
        self.btn_stop = ctk.CTkButton(h, text=t("stop"), command=self.stop_job, width=main_width, height=40,
                                      corner_radius=9, fg_color=BAD_SOFT, hover_color=BAD_HOVER, border_width=1,
                                      border_color=BAD_LINE, text_color=BAD_TEXT, text_color_disabled="#8A5A5A",
                                      font=sans(13, True))
        self.btn_stop.grid(row=0, column=gcol(4, n), padx=pads(8, 0))
        self.btn_stop.grid_remove()
        # Green, not ghost: Quick Find is the action a non-technical user should reach for, and a
        # ghost button at the end of the row reads as the least important thing in the header.
        self.btn_quick = ctk.CTkButton(h, text=t("quick_find"), command=self.start_quick_find,
                                       width=width_for("quick_find", minimum=124), height=40,
                                       corner_radius=9, fg_color=GOOD_SOFT, hover_color="#17372B",
                                       border_width=1, border_color=GOOD, text_color=GOOD_TEXT,
                                       font=sans(13, True))
        self.btn_quick.grid(row=0, column=gcol(5, n), padx=pads(8, 0))
        Tooltip(self.btn_quick, t("quick_find_tip"))

    def build_live_card(self, parent):
        c = card(parent)
        c.grid_columnconfigure(0, weight=1)
        top = frame(c)
        top.grid(row=0, column=0, sticky="ew", padx=22, pady=(18, 0))
        top.grid_columnconfigure(gcol(0, 2), weight=1)
        info = frame(top)
        info.grid(row=0, column=gcol(0, 2), sticky=a_start())
        self.lbl_caption = caps(info, "")
        self.lbl_caption.pack(anchor=a_start())
        self.lbl_target = label(info, "", 24, bold=True)
        self.lbl_target.pack(anchor=a_start(), pady=(2, 0))
        sub = frame(info)
        sub.pack(anchor=a_start(), pady=(2, 0))
        self.lbl_target_sub = label(sub, "", 12, TEXT_2)
        self.lbl_target_sub.pack(side=start())
        self.lbl_route = chip(sub)

        ping_box = frame(top)
        ping_box.grid(row=0, column=gcol(1, 2), sticky="n" + a_end())
        pr = frame(ping_box)
        pr.pack(anchor=a_end())
        # Numbers read left to right in every language, so the value/unit pair keeps its order.
        self.lbl_ping = label(pr, "–", font=mono(40, True))
        self.lbl_ping.pack(side="left")
        label(pr, t("ms"), 13, MUTED).pack(side="left", padx=(4, 0), pady=(16, 0))
        self.lbl_ping_detail = label(ping_box, " ", font=mono(11), text_color=MUTED)
        self.lbl_ping_detail.pack(anchor=a_end())

        steps = frame(c)
        steps.grid(row=1, column=0, sticky="ew", padx=22, pady=(16, 0))
        steps.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="steps")
        self.phase_widgets = []
        for i, key in enumerate(self.PHASES):
            f = frame(steps)
            f.grid(row=0, column=gcol(i, 4), sticky="ew", padx=pads(0 if i == 0 else 8, 0))
            bar = Bar(f, BORDER_2, BORDER_2, height=4, corner_radius=2)
            bar.pack(fill="x")
            row = frame(f)
            row.pack(fill="x", pady=(6, 0))
            name_lbl = label(row, t(key), 12, MUTED)
            name_lbl.pack(side=start())
            time_lbl = label(row, "", font=mono(11), text_color=MUTED)
            time_lbl.pack(side=end())
            self.phase_widgets.append((bar, name_lbl, time_lbl))

        divider(c).grid(row=2, column=0, sticky="ew", padx=22, pady=(16, 14))
        self.progress_bar = Bar(c, BORDER, ACCENT, height=8, corner_radius=4)
        self.progress_bar.grid(row=3, column=0, sticky="ew", padx=22)
        pr = frame(c)
        pr.grid(row=4, column=0, sticky="ew", padx=22, pady=(8, 16))
        self.lbl_prog_left = label(pr, "", 12, MUTED)
        self.lbl_prog_left.pack(side=start())
        self.lbl_prog_right = label(pr, "", 12, MUTED)
        self.lbl_prog_right.pack(side=end())
        return c

    def build_rec_card(self, parent):
        c = card(parent, fg_color=REC_BG, border_color=REC_LINE, corner_radius=16)
        c.grid_columnconfigure(gcol(0, 3), weight=1)
        c.grid_columnconfigure(gcol(3, 4), weight=0)
        info = frame(c, fg_color=REC_BG)
        info.grid(row=0, column=gcol(0, 3), sticky=a_start(), padx=24, pady=22)
        caps(info, t("best_route_caption"), ACCENT).pack(anchor=a_start())
        self.lbl_rec_name = label(info, "", 26, bold=True)
        self.lbl_rec_name.pack(anchor=a_start(), pady=(4, 0))
        sub = frame(info, fg_color=REC_BG)
        sub.pack(anchor=a_start(), pady=(4, 0))
        self.lbl_rec_country = label(sub, "", 12, TEXT_2)
        self.lbl_rec_country.pack(side=start())
        self.lbl_rec_route = chip(sub)
        self.lbl_rec_route.pack(side=start(), padx=pads(8, 0))
        stats = frame(c, fg_color=REC_BG)
        stats.grid(row=0, column=gcol(1, 3), padx=pads(0, 28))
        self.rec_stats = {}
        for i, (key, text) in enumerate((("ping", "ping"), ("loss", "loss"), ("time", "connect_time"))):
            f = frame(stats, fg_color=REC_BG)
            f.grid(row=0, column=gcol(i, 3), padx=pads(0 if i == 0 else 28, 0))
            label(f, t(text), 11, MUTED).pack(anchor=a_start())
            v = label(f, "", font=mono(22, True))
            v.pack(anchor=a_start())
            self.rec_stats[key] = v
        self.btn_rec_connect = primary_button(c, t("connect_btn"), lambda: self.connect_result(self.best_result()),
                                              width=max(130, self.text_width(t("connect_btn"), sans(13, True)) + 40),
                                              height=46)
        self.btn_rec_connect.grid(row=0, column=gcol(2, 3), padx=pads(0, 24))
        self.btn_rec_star = ctk.CTkButton(c, text=t("star_btn"), command=lambda: self.toggle_favourite(self.best_result()),
                                          height=46, width=max(150, self.text_width(t("starred_btn"), sans(12, True)) + 44),
                                          corner_radius=9, border_width=1, font=sans(12, True))
        self.btn_rec_star.grid(row=0, column=gcol(3, 4), padx=pads(0, 24))
        self.style_star_button(False)
        return c

    def style_star_button(self, starred):
        """Ghost while unstarred, amber once starred.

        Matches the Connect button's height and corner radius; only the tint changes, so the pair reads
        as one control group instead of a flat dark box next to a polished blue one.
        """
        self.btn_rec_star.configure(
            text=t("starred_btn") if starred else t("star_btn"),
            fg_color=WARN_SOFT if starred else "transparent",
            border_color=WARN if starred else BORDER_2,
            text_color=WARN_TEXT if starred else TEXT_2,
            hover_color="#332B15" if starred else HOVER)

    def build_stats(self, parent):
        c = card(parent)
        self.stat_labels = {}
        items = [("ok", "stat_connected", GOOD), ("fail", "stat_failed", BAD), ("rate", "stat_rate", TEXT),
                 ("best", "stat_best", GOOD), ("avg", "stat_avg", TEXT)]
        n = len(items) * 2 - 1
        for i, (key, text, color) in enumerate(items):
            col = gcol(i * 2, n)
            c.grid_columnconfigure(col, weight=1, uniform="stat")
            f = frame(c, fg_color=CARD)
            f.grid(row=0, column=col, sticky="ew", padx=18, pady=12)
            label(f, t(text), 11, MUTED).pack(anchor=a_start())
            v = label(f, "–", font=mono(20, True), text_color=color)
            v.pack(anchor=a_start())
            self.stat_labels[key] = v
            if i < len(items) - 1:
                ctk.CTkFrame(c, fg_color=BORDER, width=1, height=1, corner_radius=0).grid(
                    row=0, column=gcol(i * 2 + 1, n), sticky="ns", pady=1)
        return c

    def build_results_card(self, parent):
        c = card(parent)
        c.grid_columnconfigure(0, weight=1)
        c.grid_rowconfigure(2, weight=1)

        tb = frame(c, fg_color=CARD)
        tb.grid(row=0, column=0, sticky="ew", padx=12, pady=10)
        tabs = [t(self.VIEW_KEYS[v]) for v in self.VIEWS]
        self.seg_view = ctk.CTkSegmentedButton(
            tb, values=tabs[::-1] if i18n.RTL else tabs, command=self.on_view_clicked, height=30, font=sans(12),
            fg_color=DEEP, selected_color="#20262F", selected_hover_color="#262D37", unselected_color=DEEP,
            unselected_hover_color=HOVER, text_color=TEXT, corner_radius=8)
        self.seg_view.pack(side=start())
        self.results_tools = frame(tb, fg_color=CARD)
        self.entry_search = entry(self.results_tools, height=30, width=90, fg_color=DEEP,
                                  placeholder_text=t("search_results"))
        self.entry_search.pack(side=start(), fill="x", expand=True)
        self.entry_search.bind("<KeyRelease>", lambda _e: self.render_results())
        Tooltip(self.entry_search, t("search_tip"))
        self.filter_buttons = {}
        for name, key in self.FILTER_KEYS.items():
            b = ctk.CTkButton(self.results_tools, text=t(key), height=28, corner_radius=14, border_width=1,
                              width=self.text_width(f"{t(key)}  0000", sans(11)) + 22,
                              font=sans(11), hover_color=HOVER, command=lambda n=name: self.set_result_filter(n))
            b.pack(side=start(), padx=pads(6, 0))
            self.filter_buttons[name] = b
        self.log_tools = frame(tb, fg_color=CARD)
        ghost_button(self.log_tools, t("copy"), self.copy_log, width=self.text_width(t("copy"), sans(12)) + 28,
                     height=28).pack(side=end())
        ghost_button(self.log_tools, t("clear"), self.clear_logs, width=self.text_width(t("clear"), sans(12)) + 28,
                     height=28).pack(side=end(), padx=pads(0, 6))
        ghost_button(self.log_tools, t("support_report"), self.export_support_report,
                     width=self.text_width(t("support_report"), sans(12)) + 28,
                     height=28).pack(side=start())

        self.best_tools = frame(tb, fg_color=CARD)
        self.sw_best_country = ctk.CTkSwitch(
            self.best_tools, text=t("best_per_country"), font=sans(12), text_color=TEXT_2,
            switch_width=34, switch_height=18, width=34, progress_color=ACCENT,
            button_color=TEXT, button_hover_color="#FFFFFF", fg_color=BORDER_2,
            command=self.toggle_best_per_country)
        self.sw_best_country.pack(side=start())
        if self.best_per_country:
            self.sw_best_country.select()

        # Starred tab toolbar: re-test the saved routes, or move them between machines.
        self.starred_tools = frame(tb, fg_color=CARD)
        ghost_button(self.starred_tools, t("test_starred"), self.test_starred_routes,
                     width=self.text_width(t("test_starred"), sans(12)) + 30, height=28).pack(side=start())
        ghost_button(self.starred_tools, t("export_starred"), self.export_starred,
                     width=self.text_width(t("export_starred"), sans(12)) + 28,
                     height=28).pack(side=end(), padx=pads(0, 6))
        ghost_button(self.starred_tools, t("import_starred"), self.import_starred,
                     width=self.text_width(t("import_starred"), sans(12)) + 28,
                     height=28).pack(side=end())

        divider(c).grid(row=1, column=0, sticky="ew")
        body = frame(c, fg_color=CARD)
        body.grid(row=2, column=0, sticky="nsew", padx=pads(6, 4), pady=(2, 8))
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)

        self.views = {}
        rf = frame(body, fg_color=CARD)
        self.tree = self.make_tree(rf, self.RESULT_COLUMNS)
        for key, *_ in self.RESULT_COLUMNS:
            self.tree.heading(self.tree_key(key), command=lambda k=key: self.on_sort(k))
        self.lbl_empty = ctk.CTkLabel(rf, text="", font=sans(13), text_color=MUTED, fg_color=CARD, justify="center")
        self.views["Results"] = rf

        bf = frame(body, fg_color=CARD)
        self.best_tree = self.make_tree(bf, self.BEST_COLUMNS)
        self.views["Best routes"] = bf

        sf = frame(body, fg_color=CARD)
        self.starred_tree = self.make_tree(sf, self.STARRED_COLUMNS)
        for key, *_ in self.STARRED_COLUMNS:
            self.starred_tree.heading(self.tree_key(key), command=lambda k=key: self.on_starred_sort(k))
        # No re-grid here: make_tree already placed this at gcol(0, 2). Gridding column 0
        # again put the table on top of the scrollbar in Persian and left its own column empty.
        # Same widget the Results tab uses for "nothing here": placed over the table, not above it,
        # so an empty view costs no height and the table always fills the tab.
        self.lbl_starred_empty = ctk.CTkLabel(sf, text="", font=sans(13), text_color=MUTED, fg_color=CARD,
                                              justify="center", wraplength=420)
        self.views["Starred"] = sf

        lf = frame(body, fg_color=CARD)
        self.log_box = tk.Text(lf, bg=CARD, fg=TEXT_2, font=mono(10), relief="flat", borderwidth=0,
                               state="disabled", padx=10, pady=8, selectbackground=SELECTED,
                               insertbackground=TEXT, highlightthickness=0)
        self.log_box.pack(fill="both", expand=True)
        for tag, color in (("SUCCESS", GOOD), ("FAILURE", BAD), ("WARN", WARN), ("INFO", TEXT_2), ("TS", DIM)):
            self.log_box.tag_config(tag, foreground=color)
        self.log_box.tag_config("HEADER", foreground=ACCENT, font=mono(10, True))
        self.views["Log"] = lf

        for tree in (self.tree, self.best_tree, self.starred_tree):
            tree.bind("<Double-1>", lambda _e, tr=tree: self.connect_selected(tr))
            tree.bind("<Button-3>", lambda e, tr=tree: self.show_row_menu(e, tr))
            if platform.system() == "Darwin":
                tree.bind("<Button-2>", lambda e, tr=tree: self.show_row_menu(e, tr))
        self.starred_tree.bind("<Delete>", lambda _e: self.unstar_selected(self.starred_tree))
        # Ctrl+A, bound on all three paths on purpose: the per-tree bindings cover the case where the
        # table has the keyboard, the window binding covers the rest of the dialog, and bind_all
        # covers a widget neither of those is an ancestor of. Any one of them firing is enough; the
        # handler is idempotent (selecting all rows twice selects the same rows).
        for tree in (self.tree, self.best_tree, self.starred_tree):
            tree.bind("<Control-a>", lambda _e, tr=tree: self.select_all_rows(tr))
            tree.bind("<Control-A>", lambda _e, tr=tree: self.select_all_rows(tr))
        self.bind("<Control-a>", self._on_ctrl_a_table)
        self.bind("<Control-A>", self._on_ctrl_a_table)
        self.bind_all("<Control-a>", self._on_ctrl_a_table, add="+")
        self.bind_all("<Control-A>", self._on_ctrl_a_table, add="+")
        # <Control-a> only matches when the layout produces the Latin "a" keysym, so the shortcut is
        # dead for anyone typing in Persian or Russian - a real complaint, not a corner case. The
        # virtual key code for the A key is 65 on every Windows layout, so this watches the raw key
        # instead of the character it would have typed.
        self.bind_all("<KeyPress>", self._on_ctrl_a_table, add="+")   # layout-independent

        # One menu is kept and rebuilt per open. Windows Tk accepts entryconfigure(hide=...) and then
        # draws the entry anyway - the same class of bug as the missing -disabledforeground - so an
        # entry can only be absent by never being added. delete() would do, but it renumbers the
        # entries below it; rebuilding keeps the indices fixed for every caller including the tests.
        self.row_menu = tk.Menu(self, tearoff=0, bg=INPUT, fg=TEXT, activebackground=SELECTED,
                                activeforeground=TEXT, bd=0, font=sans(10))
        self._menu_tree = self.tree

        self.set_view("Results")
        self.set_result_filter("All")
        return c

    @staticmethod
    def tree_key(key):
        # Farsi tables are mirrored; the tree column (#0) is pinned to the left, so the location becomes a data column.
        return "loc" if i18n.RTL and key == "#0" else key

    def make_tree(self, parent, columns):
        parent.grid_columnconfigure(gcol(0, 2), weight=1)
        parent.grid_rowconfigure(0, weight=1)
        keys = [self.tree_key(c[0]) for c in columns]
        data_keys = [k for k in keys if k != "#0"]
        tree = ttk.Treeview(parent, columns=data_keys, show="headings" if i18n.RTL else "tree headings",
                            style="AS.Treeview", selectmode="extended")
        if i18n.RTL:
            tree["displaycolumns"] = data_keys[::-1]
        for (key, text, width, numeric), tkey in zip(columns, keys):
            anchor = ("w" if i18n.RTL else "e") if numeric else a_start()
            tree_heading(tree, tkey, t(text), anchor)
            tree.column(tkey, width=int(width * self.scale), minwidth=40, anchor=anchor, stretch=False)
        specs = [(k, c[2] * self.scale) for k, c in zip(keys, columns)]
        total = sum(w for _, w in specs)

        def fit(event):
            # Every column always fits: the location column takes any spare room, and when space is short
            # all columns shrink together (Tk would otherwise push the last ones out of view).
            available = event.width - 2
            if available >= total:
                for k, w in specs[1:]:
                    tree.column(k, width=int(w))
                tree.column(specs[0][0], width=int(available - (total - specs[0][1])))
            else:
                for k, w in specs:
                    tree.column(k, width=max(30, int(w * available / total)))

        tree.bind("<Configure>", fit, add="+")
        # tree.focus(iid) moves the row cursor; only focus_set() gives the widget the keyboard, and
        # without it <Control-a> and <space> never reach the tree's bindings. Bound directly rather
        # than with add="+", so a handler that returns "break" cannot swallow it.
        tree.bind("<Button-1>", lambda _e, tr=tree: tr.focus_set())
        tree.tag_configure("odd", background=ROW_ALT)
        tree.tag_configure("muted", foreground=MUTED)
        sb = ctk.CTkScrollbar(parent, command=tree.yview, button_color=BORDER_2, button_hover_color=HOVER)
        tree.configure(yscrollcommand=sb.set)
        tree.grid(row=0, column=gcol(0, 2), sticky="nsew")
        sb.grid(row=0, column=gcol(1, 2), sticky="ns")
        return tree

    def tree_insert(self, tree, iid, name, image, values, tags):
        # Tk's insert rejects image=None with "unknown option" instead of ignoring it, and some rows
        # (the Starred view) have no status dot to show.
        image = image or ""
        if i18n.RTL:
            tree.insert("", "end", iid=iid, values=tuple(vis(v) for v in (name,) + tuple(values)), tags=tags)
        else:
            tree.insert("", "end", iid=iid, text=f"  {name}", image=image, values=values, tags=tags)

    def build_insights(self, parent):
        works = card(parent)
        works.pack(fill="x")
        label(works, t("works_title"), 14, bold=True).pack(anchor=a_start(), fill="x", padx=16, pady=(14, 0))
        label(works, t("works_sub"), 11, MUTED).pack(anchor=a_start(), fill="x", padx=16)
        self.works_rows = frame(works, fg_color=CARD)
        self.works_rows.pack(fill="x", padx=16, pady=(12, 0))
        self.lbl_tip = label(works, "", 11, TEXT_2, wraplength=250)
        self.works_pad = frame(works, height=12, fg_color=CARD)
        self.works_pad.pack()

    # ---------------- views ----------------
    def on_view_clicked(self, shown):
        for v in self.VIEWS:
            if t(self.VIEW_KEYS[v]) == shown:
                self.set_view(v)

    def set_view(self, name):
        self.view = name
        self.seg_view.set(t(self.VIEW_KEYS[name]))
        for key, f in self.views.items():
            if key == name:
                f.grid(row=0, column=0, sticky="nsew")
            else:
                f.grid_remove()
        self.results_tools.pack_forget()
        self.best_tools.pack_forget()
        self.log_tools.pack_forget()
        self.starred_tools.pack_forget()
        if name == "Results":
            self.results_tools.pack(side=start(), fill="x", expand=True, padx=pads(10, 0))
        elif name == "Best routes":
            self.best_tools.pack(side=start(), fill="x", expand=True, padx=pads(10, 0))
        elif name == "Log":
            self.log_tools.pack(side=start(), fill="x", expand=True, padx=pads(10, 0))
        elif name == "Starred":
            self.starred_tools.pack(side=start(), fill="x", expand=True, padx=pads(10, 0))
            self.render_starred()

    def set_result_filter(self, name):
        self.result_filter = name
        self.render_results()

    def show_hero(self, which):
        if which == "rec":
            self.live_card.grid_remove()
            self.rec_card.grid()
        else:
            self.rec_card.grid_remove()
            self.live_card.grid()

    # ---------------- toasts ----------------
    def toast(self, msg, kind="info", action=None, action_text=None, ms=4000):
        if self._toast is not None:
            try:
                self._toast.destroy()
            except tk.TclError:
                pass
        color = {"info": ACCENT, "success": GOOD, "error": BAD, "warn": WARN}.get(kind, ACCENT)
        toast = ctk.CTkFrame(self, fg_color=INPUT, corner_radius=10, border_width=1, border_color=BORDER_2)
        ctk.CTkFrame(toast, fg_color=color, width=4, height=1, corner_radius=2).pack(
            side=start(), fill="y", padx=pads(10, 0), pady=10)
        label(toast, msg, 12, wraplength=360).pack(side=start(), padx=12, pady=10)

        def close():
            try:
                toast.destroy()
            except tk.TclError:
                pass

        if action:
            ghost_button(toast, action_text, lambda: (action(), close()),
                         width=max(90, self.text_width(action_text, sans(12)) + 28), height=28,
                         fg_color=INPUT).pack(side=start(), padx=pads(0, 10))
        if i18n.RTL:
            toast.place(relx=0.0, rely=1.0, x=24, y=-24, anchor="sw")
        else:
            toast.place(relx=1.0, rely=1.0, x=-24, y=-24, anchor="se")
        toast.lift()
        toast.bind("<Button-1>", lambda _e: close())
        self._toast = toast
        self.after(ms, close)

    # ---------------- header / hero ----------------
    def render_header(self):
        run = self.run
        badge = None
        if self.worker_running() and run and run["kind"] == "job":
            title = t("testing", scope=run["scope"])
            sub = t("started", t=run["started"].strftime("%H:%M"))
            if run["profile"] != "Manual":
                sub += t("with_profile", p=run["profile"])
        elif run and run.get("finished"):
            took = i18n.duration((run["finished"] - run["started"]).total_seconds())
            sub = t("finished_sub", scope=run["scope"], t=run["finished"].strftime("%H:%M"), d=took)
            if run.get("kept"):
                title, badge = t("found_route"), (t("stopped_first"), GOOD_SOFT, GOOD_TEXT)
            elif run["stopped"]:
                title = t("run_stopped")
                badge = (t("n_of_tests", a=num(run.get("current", 0)), b=num(run.get("total", 0))),
                         WARN_SOFT, WARN_TEXT)
            else:
                title = t("run_complete")
                total = run.get("total", 0)
                badge = (t("n_of_tests", a=num(total), b=num(total)), GOOD_SOFT, GOOD_TEXT) if total else None
        else:
            scope_title, _ = self.scope_summary()
            title, sub = t("ready"), t("ready_sub", scope=scope_title, n=num(self.test_count()))
        self.lbl_title.configure(text=title)
        self.lbl_sub.configure(text=sub)
        if badge:
            self.lbl_badge.configure(text=f"  {badge[0]}  ", fg_color=badge[1], text_color=badge[2])
            self.lbl_badge.pack(side=start(), padx=pads(12, 0))
        else:
            self.lbl_badge.pack_forget()

    def render_hero(self):
        if self.worker_running():
            self.show_hero("live")
            return
        best = self.best_result()
        if best:
            self.lbl_rec_name.configure(text=loc_name(best["city"], best["node"]))
            self.lbl_rec_country.configure(text=best["country"])
            self.lbl_rec_route.configure(text=f" {best['proto']}:{best['port']} ")
            self.rec_stats["ping"].configure(text=f"{best['ping']:.0f} {t('ms')}", text_color=ping_color(best["ping"]))
            self.rec_stats["loss"].configure(text=f"{best['loss']:.0f}%" if best["loss"] is not None else "–")
            self.rec_stats["time"].configure(text=t("secs", v=f"{best['duration']:.1f}"))
            self.style_star_button(self.is_starred(best))
            self.show_hero("rec")
        else:
            self.reset_live_idle()
            self.show_hero("live")

    def reset_live_idle(self):
        title, sub = self.scope_summary()
        self.lbl_caption.configure(text=t("cap_ready").upper(), text_color=MUTED)
        self.lbl_target.configure(text=title)
        self.lbl_target_sub.configure(text=sub)
        self.lbl_route.pack_forget()
        self.lbl_ping.configure(text="–", text_color=TEXT)
        self.lbl_ping_detail.configure(text=" ")
        self.reset_phases()
        self.progress_bar.show(0)
        self.lbl_prog_left.configure(text=t("tests_queued", n=num(self.test_count())))
        self.lbl_prog_right.configure(text=t("press_start"))

    def set_target(self, caption_key, city, node, country, route):
        self.lbl_caption.configure(text=t(caption_key).upper(), text_color=ACCENT)
        self.lbl_target.configure(text=loc_name(city, node))
        self.lbl_target_sub.configure(text=country)
        self.lbl_route.configure(text=f" {route} ")
        self.lbl_route.pack(side=start(), padx=pads(8, 0))
        self.lbl_ping.configure(text="–", text_color=TEXT)
        self.lbl_ping_detail.configure(text=" ")
        self.reset_phases()

    def reset_phases(self):
        for bar, name_lbl, time_lbl in self.phase_widgets:
            bar.show(0, BORDER_2)
            name_lbl.configure(text_color=MUTED, font=sans(12))
            time_lbl.configure(text="")

    def set_phase(self, idx, state, secs=None):
        bar, name_lbl, time_lbl = self.phase_widgets[idx]
        if state == "active":
            bar.busy(ACCENT)
            name_lbl.configure(text_color=TEXT, font=sans(12, True))
            time_lbl.configure(text="…", text_color=ACCENT)
            return
        bar.show(1, {"done": GOOD, "fail": BAD}.get(state, BORDER_2))
        name_lbl.configure(text_color=TEXT_2, font=sans(12))
        if state == "skip":
            time_lbl.configure(text=t("skipped"), text_color=MUTED)
        elif state == "fail" and secs is None:
            time_lbl.configure(text=t("failed_lc"), text_color=BAD)
        else:
            time_lbl.configure(text=t("secs", v=f"{secs:.1f}") if secs is not None else "",
                               text_color=BAD if state == "fail" else MUTED)

    def begin_test(self, i, total, executed, city, node, country, route):
        self.step = (i, total, executed, time.time())
        if self.run:
            self.run.update(current=i, total=total)
        self.set_target("cap_testing", city, node, country, route)
        self.progress_bar.show((i - 1) / total)
        self.lbl_prog_left.configure(text=t("test_progress", i=num(i), total=num(total),
                                            pct=int((i - 1) / total * 100)))
        self.title(f"{APP_NAME}  ·  {i}/{total}")

    def set_ping(self, result):
        if result:
            self.lbl_ping.configure(text=f"{result['avg']:.0f}", text_color=ping_color(result["avg"]))
            self.lbl_ping_detail.configure(text=t("ping_detail", a=f"{result['min']:.0f}", b=f"{result['max']:.0f}",
                                                  c=f"{result['loss']:.0f}"))
        else:
            self.lbl_ping.configure(text="–", text_color=BAD)
            self.lbl_ping_detail.configure(text=t("no_reply"))

    def set_connected(self, text):
        self.connected_to = text
        if text:
            self.lbl_conn.configure(text=f"   ●  {t('connected_chip', x=text)}   ")
            self.lbl_conn.grid()
        else:
            self.lbl_conn.grid_remove()

    def _tick(self):
        run = self.run
        if self.worker_running() and run and run["kind"] == "job" and not run.get("finished"):
            now = time.time()
            elapsed = t("elapsed", t=i18n.duration(now - run["started_ts"]))
            text = elapsed
            if self.step:
                i, total, executed, step_ts = self.step
                if executed > 1:
                    avg = (step_ts - run["started_ts"]) / (executed - 1)
                    left = max(avg * (total - i + 1) - (now - step_ts), avg * (total - i))
                    text = t("time_left", left=i18n.duration(left), elapsed=elapsed)
                else:
                    text = t("estimating", elapsed=elapsed)
            self.lbl_prog_right.configure(text=text)
        self.after(1000, self._tick)

    # ---------------- results ----------------
    def add_result_row(self, city, node, country, proto, port, status, duration, ping, loss, reason=""):
        """Records a finished test, replacing the earlier row for the same route.

        The database already keys on (location, city, country, protocol, port) and uses INSERT OR
        REPLACE, but the in-memory list did not: re-testing a starred route left the old row beside
        the new one, so Results showed the same route twice with two different verdicts.
        """
        node = node or ""
        fresh = {"city": city, "node": node, "country": country, "proto": proto, "port": port,
                 "status": status, "duration": duration or 0, "ping": ping, "loss": loss,
                 "reason": reason or ""}
        for i, r in enumerate(self.results):
            if (r["city"] == city and r["node"] == node and r["country"] == country
                    and r["proto"] == proto and r["port"] == port):
                self.results[i] = dict(fresh, id=r["id"])
                break
        else:
            self.results.append(dict(fresh, id=len(self.results)))
        self.render_data()
        self.apply_live_starred(city, node, country, proto, port, status, ping)

    def set_result_reason(self, city, node, country, proto, port, reason):
        """Attaches a failure reason key to a recorded row and refreshes Results."""
        node = node or ""
        for r in self.results:
            if (r["city"] == city and r["node"] == node and r["country"] == country
                    and r["proto"] == proto and r["port"] == port):
                r["reason"] = reason or ""
                self.render_results()
                return

    def apply_live_starred(self, city, node, country, proto, port, status, ping):
        """Updates a starred route the moment its test returns, so the Starred tab shows progress.

        A failure clears the ping: showing "179 ms" next to "Timed out" is a contradiction the user
        reads as a bug. The old ping is history, and history is not what the row is for.
        """
        if not self.starred:
            return
        key = f"{country}|{city}|{node or ''}|{proto}:{port}"
        for entry in self.starred:
            if route_key(entry) == key:
                entry["status"] = status
                entry["ping"] = int(round(ping)) if (status == "SUCCESS" and ping is not None) else None
                entry["tested_at"] = now_iso()
                self._starred_dirty = True
                if self.view == "Starred":
                    self.render_starred()
                return

    def reload_results_table(self):
        self.results = []
        reasons = self.worker.db.fetch_reasons() if hasattr(self.worker.db, "fetch_reasons") else {}
        for city, node, country, proto, port, status, duration, ping, loss in self.worker.db.fetch_results():
            node_s = node or ""
            self.results.append({"id": len(self.results), "city": city, "node": node_s, "country": country,
                                 "proto": proto, "port": port, "status": status, "duration": duration or 0,
                                 "ping": ping, "loss": loss,
                                 "reason": reasons.get((city, node_s, country, proto, port), "")})
        self.render_data()

    def render_data(self):
        self.render_results()
        self.render_best()
        self.render_starred()
        self.render_stats()
        self.render_insights()
        if not self.worker_running():
            self.render_hero()

    def best_routes(self):
        return diag.rank_best_routes(self.results, per_country=self.__dict__.get("best_per_country", False))

    def toggle_best_per_country(self):
        self.best_per_country = bool(self.sw_best_country.get())
        self.save_all_config()
        self.render_best()

    def best_result(self):
        rows = diag.rank_best_routes(self.results, per_country=False)
        return rows[0] if rows else None

    @staticmethod
    def status_label(status):
        key = f"status_{status}"
        return t(key) if key in i18n.STRINGS else status

    @classmethod
    def status_text(cls, r):
        """The Status column: one clean word, nothing else.

        The failure reason used to be appended here ("Timed out · Handshake blocked"), which made
        the widest column in the table wrap and pushed the ping and loss columns out of view. The
        reason is still diagnosed and stored - it goes to the log, the database, the CSV and the
        support report - but the table shows the verdict only.
        """
        return cls.status_label(r["status"])

    def result_values(self, r):
        return (r["country"], f"{r['proto']}:{r['port']}", self.status_text(r),
                t("secs", v=f"{r['duration']:.1f}") if r["status"] == "SUCCESS" else "–",
                f"{r['ping']:.0f} {t('ms')}" if r["ping"] is not None else "–",
                f"{r['loss']:.0f}%" if r["loss"] is not None else "–")

    def render_results(self):
        if not hasattr(self, "tree"):
            return
        query = self.entry_search.get().strip().lower()
        ok = sum(1 for r in self.results if r["status"] == "SUCCESS")
        counts = {"All": len(self.results), "Connected": ok, "Failed": len(self.results) - ok}
        for name, b in self.filter_buttons.items():
            active = name == self.result_filter
            b.configure(text=f"{t(self.FILTER_KEYS[name])}  {num(counts[name])}",
                        fg_color=ACCENT_SOFT if active else "transparent",
                        border_color=ACCENT_LINE if active else BORDER_2, text_color=TEXT if active else TEXT_2)

        rows = []
        for r in self.results:
            if self.result_filter == "Connected" and r["status"] != "SUCCESS":
                continue
            if self.result_filter == "Failed" and r["status"] == "SUCCESS":
                continue
            if query:
                hay = f"{loc_name(r['city'], r['node'])} {r['country']} {r['proto']}:{r['port']} " \
                      f"{self.status_text(r)}".lower()
                if not all(tok in hay for tok in query.split()):
                    continue
            rows.append(r)
        if self.sort_col:
            rows.sort(key=self.SORT_KEYS[self.sort_col], reverse=self.sort_desc)
        else:
            rows.reverse()  # newest first

        self.tree.delete(*self.tree.get_children())
        # One key set for the whole render. is_starred() rebuilds the row key and scans every
        # starred entry per call, so a full table was rows x stars key builds on every render -
        # including each keystroke in the search box. Measured 6.6 ms against 0.4 ms on 1091 rows.
        starred_keys = {route_key(s) for s in self.starred}
        for n, r in enumerate(rows):
            tags = ["odd" if n % 2 else "even"]
            if r["status"] != "SUCCESS":
                tags.append("muted")
            name = loc_name(r["city"], r["node"])
            row_route = route_from_result(r)
            if row_route and route_key(row_route) in starred_keys:
                name = f"★  {name}"
            # get(), not []: one unexpected status must not take the whole table down.
            self.tree_insert(self.tree, str(r["id"]), name,
                             self.dots.get(r["status"], self.dots["FAILURE"]),
                             self.result_values(r), tags)

        if not self.results:
            self.lbl_empty.configure(text=t("empty_results"))
            self.lbl_empty.place(relx=0.5, rely=0.5, anchor="center")
        elif not rows:
            self.lbl_empty.configure(text=t("empty_filter"))
            self.lbl_empty.place(relx=0.5, rely=0.5, anchor="center")
        else:
            self.lbl_empty.place_forget()

    def render_starred(self):
        """Fills the Starred view: server, country, the route, its last result, and the ping."""
        if not hasattr(self, "starred_tree"):
            return
        self.starred_tree.delete(*self.starred_tree.get_children())
        if not self.starred:
            self.lbl_starred_empty.configure(text=t("starred_empty"))
            self.lbl_starred_empty.place(relx=0.5, rely=0.5, anchor="center")
            return
        self.lbl_starred_empty.place_forget()
        entries = list(self.starred)
        if self.starred_sort_col == "tested":
            # Two passes so the never-tested rows stay at the bottom whichever direction is asked for:
            # reverse=True on a (bool, stamp) key would put them on top.
            tested = [r for r in entries if r.get("tested_at")]
            untested = [r for r in entries if not r.get("tested_at")]
            tested.sort(key=lambda r: r["tested_at"], reverse=self.starred_sort_desc)
            entries = tested + untested
        elif self.starred_sort_col:
            entries.sort(key=self.starred_sort_key, reverse=self.starred_sort_desc)
        # Sorted order is not the list order, and equal dicts are indistinguishable by value.
        true_index = {id(r): i for i, r in enumerate(self.starred)}
        for n, r in enumerate(entries):
            route = f"{r['proto']}:{r['port']}" if r["proto"] else "–"
            ping = f"{r['ping']} {t('ms')}" if r.get("ping") is not None else "–"
            status = self.status_label(r["status"]) if r.get("status") else "–"
            # A star icon, not a quality dot: a starred route can be old or have no recorded ping,
            # and a red dot would read as "this route is bad" instead of "this is your saved route".
            # "never" rather than a dash: a dash next to a column of times reads like a value.
            tested = r.get("tested_at") or t("never_tested")
            # The iid must be the row itself. list.index(r) returns the FIRST dict equal to r, so
            # two starred routes with the same fields produced the same iid and one row vanished.
            self.tree_insert(self.starred_tree, str(true_index.get(id(r), 0)),
                             f"★  {loc_name(r['city'], r['node'])}",
                             None, (r["country"], route, status, ping, tested),
                             ("odd" if n % 2 else "even",))

    def starred_sort_key(self, r):
        col = self.starred_sort_col
        if col == "#0":
            return (r["city"].lower(), r["node"].lower())
        if col == "country":
            return r["country"].lower()
        if col == "route":
            return (r["proto"] or "", int(r["port"] or 0))
        if col == "status":
            return r.get("status") or ""
        return r["ping"] if r.get("ping") is not None else float("inf")

    def on_starred_sort(self, col):
        """Same three-state cycle as the Results table: ascending, descending, newest first."""
        if self.starred_sort_col == col:
            if self.starred_sort_desc:
                self.starred_sort_col, self.starred_sort_desc = None, False
            else:
                self.starred_sort_desc = True
        else:
            self.starred_sort_col, self.starred_sort_desc = col, False
        for key, text, _, _ in self.STARRED_COLUMNS:
            arrow = ("  ↓" if self.starred_sort_desc else "  ↑") if key == self.starred_sort_col else ""
            title = vis(t(text))
            self.starred_tree.heading(self.tree_key(key),
                                      text=(arrow.strip() + "  " + title) if arrow and i18n.RTL
                                      else title + arrow)
        self.render_starred()

    def render_best(self):
        rows = self.best_routes()
        self.best_tree.delete(*self.best_tree.get_children())
        for n, r in enumerate(rows[:100], 1):
            self.tree_insert(self.best_tree, str(r["id"]), f"{n}.  {loc_name(r['city'], r['node'])}",
                             self.dots[ping_quality(r["ping"])],
                             (r["country"], f"{r['proto']}:{r['port']}", f"{r['ping']:.0f} {t('ms')}",
                              f"{r['loss']:.0f}%" if r["loss"] is not None else "–",
                              t("secs", v=f"{r['duration']:.1f}")),
                             ("odd" if n % 2 == 0 else "even",))

    def render_stats(self):
        total = len(self.results)
        ok_rows = [r for r in self.results if r["status"] == "SUCCESS"]
        s = self.stat_labels
        s["ok"].configure(text=num(len(ok_rows)))
        s["fail"].configure(text=num(total - len(ok_rows)))
        s["rate"].configure(text=f"{len(ok_rows) / total:.0%}" if total else "–")
        best = self.best_result()
        s["best"].configure(text=f"{best['ping']:.0f} {t('ms')}" if best else "–",
                            text_color=ping_color(best["ping"]) if best else TEXT)
        s["avg"].configure(text=t("secs", v=f"{sum(r['duration'] for r in ok_rows) / len(ok_rows):.1f}")
                           if ok_rows else "–")

    def render_insights(self):
        for w in self.works_rows.winfo_children():
            w.destroy()
        stats = {}
        for r in self.results:
            s = stats.setdefault(r["proto"], [0, 0])
            s[1] += 1
            if r["status"] == "SUCCESS":
                s[0] += 1
        if not stats:
            label(self.works_rows, t("works_empty"), 11, MUTED, wraplength=250).pack(anchor=a_start(), fill="x")
        for proto, (ok, total) in sorted(stats.items(), key=lambda kv: -kv[1][0] / kv[1][1]):
            rate = ok / total
            row = frame(self.works_rows, fg_color=CARD)
            row.pack(fill="x", pady=(0, 10))
            top = frame(row, fg_color=CARD)
            top.pack(fill="x")
            label(top, PROTO_NAMES.get(proto, proto), 12).pack(side=start())
            label(top, f"{rate:.0%}", font=mono(11)).pack(side=end())
            label(top, f"{ok}/{total}", font=mono(11), text_color=MUTED).pack(side=end(), padx=pads(0, 10))
            bar = Bar(row, BORDER, rate_color(rate), height=6, corner_radius=3)
            bar.show(rate)
            bar.pack(fill="x", pady=(4, 0))

        weak = [p for p, (ok, total) in stats.items() if total >= 4 and ok / total < 0.4]
        if weak and len(weak) < len(stats) and not self.worker_running():
            names = t("and").join(PROTO_NAMES.get(p, p) for p in weak)
            self.lbl_tip.configure(text=t("tip_one" if len(weak) == 1 else "tip_many", names=names))
            self.lbl_tip.pack(fill="x", padx=16, pady=(2, 0), before=self.works_pad)
        else:
            self.lbl_tip.pack_forget()

    def on_sort(self, col):
        if self.sort_col == col:
            if self.sort_desc:
                self.sort_col, self.sort_desc = None, False  # third click: back to newest first
            else:
                self.sort_desc = True
        else:
            self.sort_col, self.sort_desc = col, False
        for key, text, _, _ in self.RESULT_COLUMNS:
            arrow = ("  ↓" if self.sort_desc else "  ↑") if key == self.sort_col else ""
            title = vis(t(text))
            self.tree.heading(self.tree_key(key), text=(arrow.strip() + "  " + title) if arrow and i18n.RTL
                              else title + arrow)
        self.render_results()

    def result_at(self, tree, iid):
        """The result a tree item id points at, or None.

        Item ids are the index into self.results / self.starred, but they are not in display order,
        so nothing may infer a row from its position in the widget.
        """
        if not iid or not str(iid).isdigit():
            return None
        idx = int(iid)
        if tree is getattr(self, "starred_tree", None):
            return self.starred[idx] if 0 <= idx < len(self.starred) else None
        return self.results[idx] if 0 <= idx < len(self.results) else None

    def selected_result(self, tree):
        sel = tree.selection()
        if not sel:
            return None
        # The row the user right-clicked is the one they mean, and it is the focus row. Treeview keeps
        # `sel[0]` in click order, so on a multi-selection it is whichever row was clicked first - not
        # the one under the cursor.
        return self.result_at(tree, tree.focus() or sel[0])

    VK_A = 65          # Windows virtual-key code for the A key, the same on every keyboard layout

    def _on_ctrl_a_table(self, event):
        """Ctrl+A for the tables of the main window.

        Three things make this less obvious than it looks.

        The key is matched by virtual-key code, not by character: Tk resolves <Control-a> against the
        layout, so under a Persian or Russian keyboard the key arrives as a different keysym and the
        shortcut quietly does nothing. Key code 65 is the A key on every Windows layout.

        `bind_all` is what makes the shortcut reach a widget that neither a per-tree nor a per-window
        binding covers, but it also fires while a dialog is open - and then it would select rows in
        the window behind the dialog. The owner of the key is checked, not the widget, because a
        widget inside a dialog still reports the dialog's toplevel.

        In the search box the key must still mean "select my text", so an entry with the focus is
        left alone.
        """
        if event.keycode != self.VK_A or not (event.state & 0x4):     # 0x4 = Ctrl
            return None
        try:
            owner = event.widget.winfo_toplevel()
        except AttributeError:
            owner = None
        if owner is not None and owner is not self:
            return None                      # a dialog owns the key; its own bindings handle it
        # The widget the key came from is authoritative. focus_get() returns None whenever the
        # window has not got the keyboard focus (another app in front, a freshly opened window),
        # and then Ctrl+A in the search box fell through and selected table rows, not the text.
        focused = self.focus_get()
        # ttk.Entry and tk.Entry are unrelated classes; both mean "the user is typing".
        if is_text_widget(event.widget) or is_text_widget(focused):
            return None                      # let the entry do its own select-all
        trees = (self.tree, self.best_tree, self.starred_tree)
        for tree in trees:
            if (focused is tree or (focused is not None and str(focused).startswith(str(tree)))) \
                    and tree.winfo_ismapped():
                self.select_all_rows(tree)
                return "break"
        # No table has the focus. Use the tab the user is actually looking at: after switching tabs
        # the keyboard focus stays on whichever table was clicked last, which may now be hidden.
        if self.view == "Starred":
            self.select_all_rows(self.starred_tree)
        elif self.view == "Best routes":
            self.select_all_rows(self.best_tree)
        else:
            self.select_all_rows(self.tree)
        return "break"

    def select_all_rows(self, tree):
        """Ctrl+A in a results table: select every row currently listed."""
        rows = tree.get_children()
        if rows:
            tree.selection_set(tuple(rows))
        return "break"

    def forget_client_favourites(self):
        """Drop from client_favs any server with no starred route left.

        client_favs is what the favourites filter reads and what survives a restart, so a server that
        lost its last starred route must leave it too. Without this the server stayed in the filter and
        came back as a protocol-less entry on the next start - a favourite the user had already removed,
        with no way to tell it apart from one added in the client.
        """
        still = {f"{s['country']}|{s['city']}|{s['node']}" for s in self.starred
                 if s.get("country") and s.get("node")}
        self.client_favs = {k for k in self.client_favs if k in still}

    def star_selected(self, tree):
        """Star every selected row, or unstar all of them if they are already starred.

        This used to toggle row by row, so a mixed selection (some starred, some not) flipped every
        entry: the starred ones lost their star and the others gained one. One action, one direction:
        if any row is unstarred the whole selection is starred, otherwise it is cleared.
        """
        sel = tree.selection()
        if tree is getattr(self, "starred_tree", None):
            picked = [self.starred[int(i)] for i in sel if i.isdigit() and int(i) < len(self.starred)]
        else:
            picked = [self.results[int(i)] for i in sel if i.isdigit() and int(i) < len(self.results)]
        if not picked:
            return
        routes = [route_from_result(r) for r in picked]
        routes = [r for r in routes if r]     # a row that names no route has no key to compare
        if not routes:
            return
        keys = {route_key(r) for r in routes}
        all_starred = all(any(route_key(s) == k for s in self.starred) for k in keys)
        for r in picked:
            route = route_from_result(r)
            if not route:
                continue
            key = route_key(route)
            is_on = any(route_key(s) == key for s in self.starred)
            if all_starred and is_on:
                self.starred = [s for s in self.starred if route_key(s) != key]
            elif not all_starred and not is_on:
                self.starred.append(route)
        self.forget_client_favourites()
        self.save_all_config()
        if not self.worker_running():
            self.update_scope_preview()
        self.render_hero()
        self.render_results()
        self.render_starred()

    def unstar_selected(self, tree):
        """Unstars every selected row (Delete in the Starred tab, or the row menu)."""
        if tree is getattr(self, "starred_tree", None):
            picked = [self.starred[int(iid)] for iid in tree.selection()
                      if iid.isdigit() and int(iid) < len(self.starred)]
        else:
            picked = []
            for iid in tree.selection():
                r = self.results[int(iid)] if iid.isdigit() and int(iid) < len(self.results) else None
                route = route_from_result(r) if r else None
                if route:
                    key = route_key(route)
                    picked.extend(s for s in self.starred if route_key(s) == key)
        if not picked:
            return
        gone = {route_key(r) for r in picked}
        self.starred = [s for s in self.starred if route_key(s) not in gone]
        self.forget_client_favourites()
        self.save_all_config()
        if not self.worker_running():
            self.update_scope_preview()
        self.render_hero()
        self.render_results()
        self.render_starred()

    def build_row_menu(self, connect_label, connect_ok, test_label, star_label):
        """Rebuild the row menu so it contains exactly the entries that apply to this selection.

        Windows Tk accepts entryconfigure(hide=True) and then draws the entry anyway, so "absent" can
        only be achieved by not adding it. Rebuilding rather than delete()-ing an entry keeps the
        indices stable - Connect is always 0, Star is 2 with a Test entry between them and 1 without,
        and tests that address entries by index have a fixed thing to assert.
        """
        menu = self.row_menu
        menu.delete(0, "end")
        menu.add_command(label=connect_label,
                         state="normal" if connect_ok else "disabled",
                         command=lambda: self.connect_selected(self._menu_tree))
        if test_label:
            menu.add_command(label=test_label,
                             command=lambda: self.test_selected_routes(self._menu_tree))
        menu.add_command(label=star_label, command=lambda: self.star_selected(self._menu_tree))
        menu.add_separator()
        menu.add_command(label=vis(t("menu_copy_route")),
                         command=lambda: self.copy_selected("route"))
        menu.add_command(label=vis(t("menu_copy_row")),
                         command=lambda: self.copy_selected("row"))

    def show_row_menu(self, event, tree):
        row = tree.identify_row(event.y)
        if not row:
            return
        # Right-clicking a row that is already part of a selection must keep that selection: Shift or
        # Ctrl built it, and a plain selection_set() would throw it away and act on one row.
        if row not in tree.selection():
            tree.selection_set(row)
        tree.focus(row)
        self._menu_tree = tree
        picked = len(tree.selection())
        # The entry always names the server a click will use - the one under the cursor. On a single
        # row that confirms the target; with five rows selected it is the only thing that says which
        # of them the click means, and Tk on Windows cannot grey a menu entry to say "disabled", so
        # the wording has to carry it. While a run is going the same wording stays and the click is
        # refused in connect_result, which already reports that a run is in progress.
        under = self.result_at(tree, row)
        place = loc_name(under["city"], under.get("node", "")) if under else t("this_route")
        # The label must describe what the click will do: star unless every selected row is starred.
        if tree is getattr(self, "starred_tree", None):
            picked_rows = [self.starred[int(i)] for i in tree.selection()
                           if i.isdigit() and int(i) < len(self.starred)]
        else:
            picked_rows = [self.results[int(i)] for i in tree.selection()
                           if i.isdigit() and int(i) < len(self.results)]
        # "Test" runs the selected routes, so it is a scope action: on one row it is a slower synonym
        # for Connect and is left out entirely. Routeless favourites (a synced server with no protocol
        # yet) cannot be tested, so only the rows that name a route count.
        runnable = sum(1 for r in picked_rows if r.get("proto") and r.get("port"))
        # A routeless favourite has no route_key, so it cannot answer "is every row starred?". Drop the
        # empty ones instead of passing {}: route_key({}) raises KeyError and opening the menu on such a
        # row closed the whole app.
        keys = {route_key(route) for route in (route_from_result(r) for r in picked_rows) if route}
        all_starred = bool(keys) and all(
            any(route_key(s) == k for s in self.starred) for k in keys)
        star_key = ("menu_unstar_n" if all_starred else "menu_star_n") if picked > 1 \
            else ("menu_unstar" if all_starred else "menu_star")
        self.build_row_menu(
            connect_label=vis(t("menu_connect", place=place)),
            connect_ok=not self.worker.running,
            test_label=vis(t("menu_test_n", n=num(runnable))) if runnable > 1 else None,
            star_label=vis(t(star_key, n=num(picked))))
        try:
            self.row_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.row_menu.grab_release()

    def copy_selected(self, what):
        """Copies one row, or every selected row when several are picked."""
        tree = self._menu_tree
        sel = tree.selection()
        if tree is getattr(self, "starred_tree", None):
            rows = [self.starred[int(i)] for i in sel if i.isdigit() and int(i) < len(self.starred)]
        else:
            rows = [self.results[int(i)] for i in sel if i.isdigit() and int(i) < len(self.results)]
        if not rows:
            return
        if what == "route":
            # One route per line: this is what the user pastes into a message or a note.
            text = "\n".join(
                f"{r['city']}  {r['proto']}:{r['port']}" if r.get("proto")
                else f"{r['city']}  (no route)" for r in rows)
        else:
            lines = []
            for r in rows:
                if tree is getattr(self, "starred_tree", None):
                    route = f"{r['proto']}:{r['port']}" if r.get("proto") else "–"
                    ping = f"{r['ping']} {t('ms')}" if r.get("ping") is not None else "–"
                    lines.append("\t".join((loc_name(r["city"], r["node"]), r["country"], route,
                                            self.status_label(r["status"]) if r.get("status") else "–",
                                            ping)))
                else:
                    lines.append("\t".join((loc_name(r["city"], r["node"]),) + self.result_values(r)))
            text = "\n".join(lines)
        self.clipboard_clear()
        self.clipboard_append(text)
        self.toast(t("copied"), "success", ms=1800)

    # ---------------- log (kept in English: it is technical output, handy for bug reports) ----------------
    def log_message(self, msg, tag="INFO"):
        ts = datetime.datetime.now().strftime("%H:%M:%S  ")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", ts, "TS")
        self.log_box.insert("end", msg + "\n", tag)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
        # Also keep it on disk: the widget is the only copy otherwise, and it is lost whenever the
        # window is rebuilt (language change restarts the app) - which loses the evidence for a run.
        if self.log_file is not None:
            try:
                self.log_file.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  [{tag}] {msg}\n")
                self.log_file.flush()
            except (OSError, ValueError):
                self.log_file = None

    def clear_logs(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    def copy_log(self):
        self.clipboard_clear()
        self.clipboard_append(self.log_box.get("1.0", "end-1c"))
        self.toast(t("log_copied"), "success", ms=1800)

    def export_support_report(self):
        """Writes a single diagnostic bundle (route yield summary + recent log) to disk."""
        path = filedialog.asksaveasfilename(
            parent=self, title=t("support_report"), defaultextension=".txt",
            initialfile="tunnelscout-support.txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if not path:
            return
        try:
            report = diag.build_support_report(APP_NAME, APP_VERSION, LOG_FILE)
            with open(path, "w", encoding="utf-8") as f:
                f.write(report)
        except OSError as e:
            self.toast(t("support_failed", e=str(e)), "error", ms=3600)
            return
        self.toast(t("support_saved", f=os.path.basename(path)), "success", ms=3000)

    # ---------------- language ----------------
    def change_language(self, shown):
        code = next((c for c, name in i18n.LANGUAGES.items() if name == shown), "en")
        if code == i18n.LANG:
            return
        if self.worker.running:
            self.seg_lang.set(i18n.LANGUAGES[i18n.LANG])
            self.toast(t("lang_busy"), "warn")
            return
        self.config_data["language"] = code
        self.relaunch = True
        self.on_close()

    # ---------------- scope ----------------
    def open_location_picker(self):
        if self._picker is not None and self._picker.winfo_exists():
            self._picker.focus()
            return
        if not self.locations:
            self.toast(t("no_list_toast"), "warn", action=self.update_locations, action_text=t("download"), ms=7000)
            return
        self._picker = LocationPicker(self, self.locations, self.selected_keys, self.on_locations_chosen)

    def refresh_locations_info(self):
        """The missing-list hint and the 'last updated' tooltip in the sidebar."""
        updated = LocationManager.last_updated()
        self.tip_update_list.text = t("update_tip") + "\n" + (
            t("current_list", d=updated.strftime("%Y-%m-%d %H:%M")) if updated else t("no_list_yet"))
        if self.locations:
            self.lbl_no_locations.pack_forget()
        else:
            self.lbl_no_locations.pack(fill="x", padx=16, pady=(6, 0), after=self.locations_hint_anchor)

    def update_locations(self):
        if getattr(self, "_updating_locations", False):
            return
        self._updating_locations = True
        buttons = [self.btn_update_list]
        if self._picker is not None and self._picker.winfo_exists():
            buttons.append(self._picker.btn_update)
        for b in buttons:
            b.configure(state="disabled", text=t("updating"))

        def work():
            try:
                LocationManager.download()
                self.post(self.locations_updated, None)
            except Exception as e:
                self.post(self.locations_updated, str(e) or e.__class__.__name__)

        threading.Thread(target=work, daemon=True).start()

    def locations_updated(self, error):
        self._updating_locations = False
        self.btn_update_list.configure(state="normal", text=t("update_list"))
        picker = self._picker if self._picker is not None and self._picker.winfo_exists() else None
        if picker:
            picker.btn_update.configure(state="normal", text=t("update_list"))
        if error:
            self.log_message(f"Server list update failed: {error}", "FAILURE")
            self.toast(t("update_failed", e=error), "error", ms=7000)
            return

        old_keys = self.all_keys
        self.locations = LocationManager.load_locations()
        self.all_keys = {loc_key(l) for l in self.locations}
        added, removed = len(self.all_keys - old_keys), len(old_keys - self.all_keys)
        had_selection = bool(self.selected_keys)
        self.selected_keys &= self.all_keys
        if picker:
            picker.set_locations(self.locations)
        self.refresh_locations_info()
        self.update_scope_preview(user_change=True)
        self.save_all_config()

        countries = len({l["country"] for l in self.locations})
        msg = t("list_updated", n=num(len(self.locations)), c=num(countries))
        changes = [x for x in (t("changes_new", n=added) if added else "",
                               t("changes_removed", n=removed) if removed else "") if x]
        sep = "، " if i18n.RTL else ", "
        msg += f" ({sep.join(changes)})." if changes and old_keys else "."
        if had_selection and not self.selected_keys:
            msg += t("selection_gone")
        self.log_message(f"Server list updated: {len(self.locations)} servers, {added} new, {removed} removed.",
                         "SUCCESS")
        self.toast(msg, "success", ms=6000)

    def on_locations_chosen(self, keys):
        # An empty set from the picker means the user unticked everything, and turning that into a
        # 199-server sweep is the opposite of what they asked for. Checked before the intersect,
        # because a set of keys that all fail to match would otherwise arrive here as empty too.
        if not keys or not (set(keys) & self.all_keys):
            self.toast(t("picker_needs_one"), "warn", ms=3200)
            return
        keys = set(keys) & self.all_keys
        self.selected_keys = set() if keys == self.all_keys else keys
        self.update_scope_preview(user_change=True)
        self.save_all_config()

    def test_count(self):
        return len(self.scope_locations()) * sum(len(p) for p in self.get_plan().values())

    def set_sidebar_filters(self):
        """Applies the two sidebar switches to the test scope and saves them."""
        self.filter_favourites = bool(self.sw_sidebar_fav.get())
        if self.filter_favourites and not self.starred:
            # Turning it on with nothing starred hides every server and the count reads zero with no
            # explanation. Say where the favourites come from instead.
            self.toast(t("favourites_empty_tip"), "warn", ms=3200)
        self.update_scope_preview(user_change=True)
        self.save_all_config()

    def toggle_favourite(self, result):
        """Stars or unstars a route (server + proto:port) and saves it.

        Any route can be starred, including one that failed this time: the user may want to keep it
        and re-test it later with Test Starred.
        """
        route = route_from_result(result)
        if not route:
            return
        key = route_key(route)
        starred_now = any(route_key(r) == key for r in self.starred)
        name = f"{loc_name(route['city'], route['node'])} · {route['proto']}:{route['port']}"
        if starred_now:
            self.starred = [r for r in self.starred if route_key(r) != key]
            self.toast(t("favourite_removed", name=name), "info", ms=2400)
        else:
            self.starred.append(route)
            self.toast(t("favourite_added", name=name), "success", ms=2400)
        self.forget_client_favourites()
        self.save_all_config()
        # A run in progress keeps its queue; the filter only affects the next build.
        if not self.worker_running():
            self.update_scope_preview()
        self.render_hero()
        self.render_results()
        self.render_starred()

    def is_starred(self, result):
        route = route_from_result(result)
        return bool(route) and any(route_key(r) == route_key(route) for r in self.starred)

    def test_selected_routes(self, tree):
        """Run exactly the routes the user selected in Results or Starred.

        The picker is not the only place a scope comes from: a Shift-click on five rows is the user
        saying "these five", and until now the only actions on those rows were Connect, Star and Copy.
        The routes go straight to start_job, which already accepts an explicit list and refuses to
        re-expand it into locations x plan.
        """
        rows = []
        for iid in tree.selection():
            row = self.result_at(tree, iid)
            # A synced client favourite has no protocol yet, so it names a server but not a route -
            # exactly what the starred-run path refuses with a message of its own.
            if row and row.get("proto") and row.get("port"):
                rows.append(row)
        if not rows:
            self.toast(t("nothing_to_test"), "warn", ms=3600)
            return
        if self.worker.running:
            self.toast(t("wait_run"), "warn")
            return
        self.start_job(routes=[{"city": r["city"], "node": r.get("node", ""), "country": r["country"],
                                "proto": r["proto"], "port": int(r["port"])} for r in rows])

    def test_starred_routes(self):
        """Quick health check: test only the saved routes, and refresh their pings from the results."""
        # Give every routeless entry a route first, not only when nothing else is testable. A synced
        # client favourite has no protocol until we give it one, and gating this on `not routes` meant
        # that as soon as one starred route existed the newly synced favourites were silently skipped.
        plan = self.get_plan()
        routeless = [r for r in self.starred if not (r.get("proto") and r.get("port"))]
        if routeless and plan:
            proto = next(iter(plan))
            port = plan[proto][0]
            for r in routeless:
                r["proto"], r["port"] = proto, port
            self.save_all_config()
        routes = self.valid_starred()
        if not routes:
            self.toast(t("nothing_to_test"), "warn", ms=3600)
            return
        self.reload_results_table()
        # start_job also sets this when the run covers a starred route, but it is set here too because
        # this method is the one place that knows the whole list is starred: the flag has to be true
        # even when start_job is stubbed out or a route list came pre-filled.
        self._testing_starred = True
        self.start_job(routes=routes)
        # Only claim a starred run is in progress if the run actually started: start_job returns early
        # for a missing CLI or a bad timeout, and a flag left set would make the end of some later run
        # save the starred list for no reason.
        self._testing_starred = self.worker.running

    def sync_starred_pings(self):
        """Persists any Starred updates recorded during a sweep or single route connection."""
        testing = self.__dict__.get("_testing_starred", False)
        dirty = self.__dict__.get("_starred_dirty", False)
        if not (testing or dirty):
            return
        self._testing_starred = False
        self._starred_dirty = False
        if self.starred:
            self.save_all_config()
            self.render_starred()

    def export_starred(self):
        """Writes the starred routes to a JSON file the user picks."""
        if not self.starred:
            self.toast(t("nothing_to_test"), "warn", ms=3000)
            return
        path = filedialog.asksaveasfilename(
            parent=self, title=t("export_starred"), defaultextension=".json",
            initialfile="starred-routes.json", filetypes=[("JSON", "*.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"starred_routes": self.starred}, f, ensure_ascii=False, indent=2)
        except OSError as e:
            self.toast(t("import_failed", e=str(e)), "error", ms=3600)
            return
        self.toast(t("starred_exported", n=num(len(self.starred)), f=os.path.basename(path)),
                   "success", ms=3000)

    def import_starred(self):
        """Adds routes from a JSON file, ignoring ones already starred."""
        path = filedialog.askopenfilename(
            parent=self, title=t("import_starred"),
            filetypes=[("JSON", "*.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError) as e:
            self.toast(t("import_failed", e=str(e)), "error", ms=3600)
            return
        if isinstance(raw, dict):
            raw = raw.get("starred_routes") or []
        incoming = normalise_starred(raw)
        have = {route_key(r) for r in self.starred}
        added = [r for r in incoming if route_key(r) not in have]
        if added:
            self.starred.extend(added)
            self.save_all_config()
            self.update_scope_preview()
            self.render_starred()
            self.render_results()
        self.toast(t("starred_imported", n=num(len(added))), "success", ms=3000)

    def starred_keys(self):
        """The loc_keys the "favourites only" filter accepts: client favourites AND starred routes.

        A starred route proves the server works, so it belongs in the location filter too; the client
        favourites are servers the user marked without this app ever testing them.
        """
        keys = set(self.client_favs)
        keys |= {f"{r['country']}|{r['city']}|{r['node']}" for r in self.starred}
        return keys

    def valid_starred(self):
        """The starred entries that can actually be tested: a server and a protocol:port."""
        return [r for r in self.starred if r.get("proto") and r.get("port")]

    def update_scope_preview(self, user_change=False):
        if not hasattr(self, "btn_start") or not hasattr(self, "lbl_scope_tests"):
            return
        title, sub = self.scope_summary()
        servers = len(self.scope_locations())
        routes = sum(len(p) for p in self.get_plan().values())
        tests = servers * routes
        self.lbl_scope_title.configure(text=trunc(title, 30))
        self.lbl_scope_sub.configure(text=sub)
        self.lbl_scope_math.configure(text=t("scope_math", s=num(servers), r=num(routes)))
        self.lbl_scope_tests.configure(text=t("tests_n", n=num(tests)))
        if self.worker_running():
            return
        if user_change:
            self.run = None
        self.btn_start.configure(text=t("start_n", n=num(tests)) if tests else t("start"))
        self.render_header()
        if self.live_card.winfo_ismapped() or not self.best_result():
            self.render_hero()

    # ---------------- protocols / priority ----------------
    def refresh_protocol_list(self):
        for w in self.protocol_container.winfo_children():
            w.destroy()
        self.port_buttons = {}
        last = len(self.priority_order) - 1
        for i, proto in enumerate(self.priority_order):
            row = ctk.CTkFrame(self.protocol_container, fg_color=ROW, corner_radius=9 if i in (0, last) else 0)
            row.pack(fill="x", padx=1, pady=(1 if i == 0 else 0, 1))
            ctk.CTkCheckBox(row, text=PROTO_NAMES[proto], variable=self.protocol_vars[proto], font=sans(12, True),
                            text_color=TEXT, checkbox_width=17, checkbox_height=17, border_width=2, corner_radius=4,
                            fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=DIM,
                            checkmark_color=ON_ACCENT, width=100).pack(side=start(), padx=pads(10, 4), pady=8)
            down = icon_button(row, "down", lambda p=proto: self.move(p, 1), size=24, icon_size=10,
                               fg_color="transparent", border_color=ROW, text_color=MUTED,
                               state="normal" if i < last else "disabled")
            down.pack(side=end(), padx=pads(0, 6))
            up = icon_button(row, "up", lambda p=proto: self.move(p, -1), size=24, icon_size=10,
                             fg_color="transparent", border_color=ROW, text_color=MUTED,
                             state="normal" if i > 0 else "disabled")
            up.pack(side=end())
            btn = ghost_button(row, "", lambda p=proto: self.open_port_dialog(p), width=60, height=24,
                               font=mono(10), fg_color="transparent", corner_radius=6)
            btn.pack(side=end(), padx=pads(0, 4))
            Tooltip(btn, t("ports_tip"))
            self.port_buttons[proto] = btn
            self.update_summary(proto)
        self.update_scope_preview()

    def move(self, proto, delta):
        idx = self.priority_order.index(proto)
        new = idx + delta
        if 0 <= new < len(self.priority_order):
            self.priority_order[idx], self.priority_order[new] = self.priority_order[new], self.priority_order[idx]
            self.refresh_protocol_list()

    def open_port_dialog(self, proto):
        dialog = ctk.CTkToplevel(self)
        dialog.title(vis(t("ports_title", p=PROTO_NAMES[proto])))
        place_dialog(dialog, self, 320, 480, top=120)
        dialog.resizable(False, True)

        def set_all(value):
            for v in self.port_vars[proto].values():
                v.set(value)

        label(dialog, t("ports_title", p=PROTO_NAMES[proto]), 16, bold=True).pack(fill="x", padx=18, pady=(16, 0))
        label(dialog, t("ports_hint"), 11, MUTED, wraplength=280).pack(fill="x", padx=18)
        top = frame(dialog)
        top.pack(fill="x", padx=18, pady=(10, 0))
        ghost_button(top, t("select_all"), lambda: set_all(True),
                     width=self.text_width(t("select_all"), sans(12)) + 28, height=28).pack(side=start())
        ghost_button(top, t("select_none"), lambda: set_all(False),
                     width=self.text_width(t("select_none"), sans(12)) + 28, height=28).pack(side=start(), padx=6)

        scroll = ctk.CTkScrollableFrame(dialog, fg_color=CARD, corner_radius=10, border_width=1, border_color=BORDER)
        scroll.pack(fill="both", expand=True, padx=18, pady=10)
        for port, var in self.port_vars[proto].items():
            ctk.CTkCheckBox(scroll, text=str(port), variable=var, font=mono(12), checkbox_width=18,
                            checkbox_height=18, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=DIM,
                            checkmark_color=ON_ACCENT, border_width=2, corner_radius=4).pack(anchor=a_start(),
                                                                                            pady=5, padx=10)

        def done():
            self.update_summary(proto)
            self.update_scope_preview(user_change=True)
            dialog.grab_release()
            dialog.destroy()

        dialog.protocol("WM_DELETE_WINDOW", done)
        dialog.bind("<Escape>", lambda _e: done())
        dialog.bind("<Return>", lambda _e: done())
        primary_button(dialog, t("done"), done, height=36).pack(fill="x", padx=18, pady=(0, 16))

    def update_summary(self, proto):
        active = [p for p, v in self.port_vars[proto].items() if v.get()]
        total = len(self.port_vars[proto])
        if not active:
            txt = t("ports_none")
        elif len(active) == total and total > 2:
            txt = t("ports_all", n=total)
        elif len(active) <= 2:
            txt = ", ".join(str(p) for p in active)
        else:
            txt = t("ports_some", a=len(active), b=total)
        btn = self.port_buttons.get(proto)
        if btn is not None:
            btn.configure(text=txt, text_color=TEXT_2 if active else WARN)

    # ---------------- sidebar ----------------
    def toggle_sidebar(self):
        self.sidebar_open = not self.sidebar_open
        self.apply_sidebar_state()

    def apply_sidebar_state(self):
        if self.sidebar_open:
            self.rail.grid_remove()
            self.sidebar.grid()
        else:
            self.sidebar.grid_remove()
            self.rail.grid()

    def toggle_timing(self, force_open=None):
        self.timing_open = (not self.timing_open) if force_open is None else force_open
        if self.timing_open:
            self.timing_frame.pack(fill="x", after=self.btn_timing)
        else:
            self.timing_frame.pack_forget()
        self.update_timing_summary()

    def update_timing_summary(self):
        arrow = "▾" if self.timing_open else ("◂" if i18n.RTL else "▸")
        summary = t("timing_summary", host=self.entry_ping_host.get().strip() or "?",
                    count=self.entry_ping_count.get().strip(), timeout=self.entry_timeout.get().strip())
        self.btn_timing.configure(text=f"{arrow}   {summary}")

    # ---------------- CLI ----------------
    def refresh_cli_status(self):
        path = resolve_cli(self.entry_cli.get())
        if path:
            self.cli_pill.configure(fg_color=GOOD_SOFT, border_color=GOOD_LINE)
            self.cli_dot.configure(text_color=GOOD)
            self.cli_text.configure(text=t("cli_ready"), text_color=GOOD_TEXT)
            self.rail_dot.configure(text_color=GOOD)
            if hasattr(self, "worker") and not self.worker.running:
                self.worker.cli_cmd = path
        else:
            self.cli_pill.configure(fg_color=BAD_SOFT, border_color=BAD_LINE)
            self.cli_dot.configure(text_color=BAD)
            self.cli_text.configure(text=t("cli_missing"), text_color=BAD_TEXT)
            self.rail_dot.configure(text_color=BAD)
        return path

    def focus_cli_entry(self):
        if resolve_cli(self.entry_cli.get()):
            return
        if not self.sidebar_open:
            self.toggle_sidebar()
        self.toggle_timing(True)
        try:
            self.sidebar_scroll._parent_canvas.yview_moveto(1.0)
        except Exception:
            pass
        self.entry_cli.focus_set()
        self.entry_cli.configure(border_color=BAD)
        self.toast(t("set_cli_path"), "warn")

    def browse_cli(self):
        types = [("windscribe-cli", "windscribe-cli.exe"), (vis(t("all_files")), "*.*")] if IS_WINDOWS \
            else [(vis(t("all_files")), "*")]
        path = filedialog.askopenfilename(title=vis(t("locate_cli")), filetypes=types)
        if path:
            self.set_entry(self.entry_cli, os.path.normpath(path))
            self.entry_cli.configure(border_color=BORDER_2)
            if self.refresh_cli_status():
                self.toast(t("cli_found"), "success", ms=2200)

    # ---------------- config / profiles ----------------
    @staticmethod
    def set_entry(widget, value):
        widget.delete(0, "end")
        widget.insert(0, str(value))

    def set_profile_placeholder(self):
        self.combo_profiles.set(vis(t("choose_profile") if self.saved_profiles else t("no_profiles")))

    def apply_config_to_ui(self, s):
        # The picker reads the saved filters out of last_settings, so keep it in step with whatever
        # settings were just applied (startup, or a loaded profile).
        self.last_settings = s
        self.set_entry(self.entry_timeout, s.get("timeout", "25"))
        self.set_entry(self.entry_settle, s.get("settle", "2"))
        self.set_entry(self.entry_ping_host, s.get("ping_host", "1.1.1.1"))
        self.set_entry(self.entry_ping_count, s.get("ping_count", "5"))
        self.update_timing_summary()

        for attr, key in SWITCH_SETTINGS:
            sw = getattr(self, attr)
            sw.select() if s.get(key, False) else sw.deselect()

        keys = set(s.get("selected") or [])
        if not keys:
            # Settings from older versions stored a Region / City / Node filter instead.
            region, city, node = (s.get("filter_continent", "All"), s.get("filter_city", "All"),
                                  s.get("filter_location", "All"))
            if (region, city, node) != ("All", "All", "All"):
                keys = {loc_key(l) for l in self.locations if matches_region(l, region)
                        and city in ("All", l["city"]) and node in ("All", l["location"])}
        keys &= self.all_keys
        self.selected_keys = set() if keys == self.all_keys else keys

        for proto, settings in s.get("protocols", {}).items():
            if proto in self.protocol_vars:
                self.protocol_vars[proto].set(settings.get("enabled", True))
                for port, enabled in settings.get("ports", {}).items():
                    try:
                        port_int = int(port)
                    except ValueError:
                        continue
                    if port_int in self.port_vars[proto]:
                        self.port_vars[proto][port_int].set(enabled)

        self.priority_order = self.sanitize_priority(s.get("priority_order"))
        self.best_per_country = bool(s.get("best_per_country", False))
        if hasattr(self, "sw_best_country"):
            self.sw_best_country.select() if self.best_per_country else self.sw_best_country.deselect()
        self.refresh_protocol_list()

    def gather_config_data(self):
        data = {
            "timeout": self.entry_timeout.get().strip(),
            "settle": self.entry_settle.get().strip(),
            "ping_host": self.entry_ping_host.get().strip(),
            "ping_count": self.entry_ping_count.get().strip(),
            "selected": sorted(self.selected_keys),
            # These two are owned by the location picker; read from the live filters when it is open.
            "show_favourites": self._picker_flag("show_favourites"),
            "starred_routes": self.starred,
            "client_favourites": sorted(self.client_favs),
            "filter_favourites": self.filter_favourites,
            "best_per_country": self.__dict__.get("best_per_country", False),
            "priority_order": list(self.priority_order),
            "protocols": {},
        }
        for proto, p_var in self.protocol_vars.items():
            data["protocols"][proto] = {
                "enabled": bool(p_var.get()),
                "ports": {str(p): bool(v.get()) for p, v in self.port_vars[proto].items()},
            }
        for attr, key in SWITCH_SETTINGS:
            data[key] = bool(getattr(self, attr).get())
        return data

    def _picker_flag(self, key):
        """A filter tick owned by the location picker, or the saved value when it is closed."""
        picker = self._picker
        if picker is not None and picker.winfo_exists():
            return bool(picker.var_fav.get())
        return bool(self.last_settings.get(key, False))

    def save_all_config(self):
        self.config_data["last_settings"] = self.gather_config_data()
        # last_settings is what the location picker reads its filters and favourites back from, so it
        # has to follow the save. Without this the dialog reopened with an empty favourites list and
        # the user had to re-sync from the client after every close.
        self.last_settings = self.config_data["last_settings"]
        self.config_data["cli_path"] = self.entry_cli.get().strip()
        self.config_data["sidebar_open"] = self.sidebar_open
        ConfigManager.save_config(self.config_data)

    def ask_profile_name(self):
        d = ctk.CTkToplevel(self)
        d.title(vis(t("save_profile")))
        place_dialog(d, self, 380, 210, top=140)
        d.resizable(False, False)
        label(d, t("save_profile"), 16, bold=True).pack(fill="x", padx=18, pady=(16, 0))
        label(d, t("save_profile_hint"), 11, MUTED, wraplength=340).pack(fill="x", padx=18)
        e = entry(d, height=38, size=13, placeholder_text=t("profile_name"))
        e.pack(fill="x", padx=18, pady=(12, 0))
        if self.current_profile_name != "Manual":
            e.insert(0, self.current_profile_name)

        def ok():
            name = e.get().strip()
            if not name:
                e.configure(border_color=BAD)
                return
            d.grab_release()
            d.destroy()
            self.save_profile(name)

        row = frame(d)
        row.pack(fill="x", padx=18, pady=14)
        primary_button(row, t("save"), ok, width=max(90, self.text_width(t("save"), sans(13, True)) + 32),
                       height=34).pack(side=end())
        ghost_button(row, t("cancel"), d.destroy, width=max(80, self.text_width(t("cancel"), sans(12)) + 28),
                     height=34).pack(side=end(), padx=pads(0, 8))
        e.bind("<Return>", lambda _e: ok())
        d.bind("<Escape>", lambda _e: d.destroy())
        d.after(200, e.focus_set)

    def save_profile(self, name):
        self.saved_profiles[name] = self.gather_config_data()
        self.config_data["saved_profiles"] = self.saved_profiles
        self.save_all_config()
        self.combo_profiles.configure(values=list(self.saved_profiles.keys()))
        self.combo_profiles.set(name)
        self.current_profile_name = name
        self.log_message(f"Saved profile: {name}", "INFO")
        self.toast(t("profile_saved", n=name), "success")

    def load_profile(self, choice=None):
        name = choice or self.combo_profiles.get()
        if name in self.saved_profiles:
            self.apply_config_to_ui(self.saved_profiles[name])
            self.current_profile_name = name
            self.log_message(f"Loaded profile: {name}", "INFO")
            self.toast(t("profile_loaded", n=name), "info", ms=2200)

    def delete_profile(self):
        name = self.combo_profiles.get()
        if name not in self.saved_profiles:
            self.toast(t("choose_to_delete"), "warn")
            return
        if not ask_yes_no(self, t("delete_profile"), t("delete_profile_q", n=name)):
            return
        del self.saved_profiles[name]
        self.config_data["saved_profiles"] = self.saved_profiles
        ConfigManager.save_config(self.config_data)
        self.combo_profiles.configure(values=list(self.saved_profiles.keys()))
        self.set_profile_placeholder()
        self.current_profile_name = "Manual"
        self.log_message(f"Deleted profile: {name}", "WARN")
        self.toast(t("profile_deleted", n=name), "info")

    # ---------------- job control ----------------
    def get_plan(self):
        plan = {}
        for proto in self.priority_order:
            if self.protocol_vars[proto].get():
                ports = [p for p, v in self.port_vars[proto].items() if v.get()]
                if ports:
                    plan[proto] = ports
        return plan

    def read_run_settings(self):
        """timeout / settle / ping_count from the sidebar, clamped, or None when a field is invalid.

        One reader for every run entry point: start_job and connect_result each carried their own
        copies of these three reads, with different fallbacks for the same field.
        """
        timeout = self.read_number(self.entry_timeout, "name_timeout", 3, 300)
        if timeout is None:
            return None
        settle = self.read_number(self.entry_settle, "name_settle", 0, 60)
        if settle is None:
            return None
        ping_count = self.read_number(self.entry_ping_count, "name_pings", 1, 20)
        if ping_count is None:
            return None
        return timeout, settle, ping_count

    def read_number(self, widget, name_key, minimum, maximum):
        try:
            value = int(widget.get().strip())
            if not minimum <= value <= maximum:
                raise ValueError
            return value
        except ValueError:
            self.flag_invalid(widget, t("must_be_number", name=t(name_key), a=minimum, b=maximum))
            return None

    def flag_invalid(self, widget, msg):
        if not self.sidebar_open:
            self.toggle_sidebar()
        self.toggle_timing(True)
        widget.configure(border_color=BAD)
        widget.focus_set()
        self.toast(msg, "error")

    def set_running_ui(self, running, stoppable=True):
        if running:
            self.btn_start.grid_remove()
            self.btn_stop.grid()
            self.btn_stop.configure(state="normal" if stoppable else "disabled", text=t("stop"))
        else:
            self.btn_stop.grid_remove()
            self.btn_start.grid()
            self.update_scope_preview()
        self.btn_disconnect.configure(state="disabled" if running else "normal")
        if hasattr(self, "btn_smart_probe"):
            self.btn_smart_probe.configure(state="disabled" if running else "normal")
        if hasattr(self, "btn_quick"):
            self.btn_quick.configure(state="disabled" if running else "normal")

    # ---------------- Quick Find (v1.2) ----------------
    def _end_quick_find(self):
        """Kept for the manual-run cancellation paths; the diagonal search holds no state."""
        self._quick_find = None

    def start_quick_find(self):
        """One click: try changing server AND protocol together, keep the first good tunnel.

        One phase on purpose. The old version probed one server through every port, then swept
        servers with the survivors - two long passes that both re-learned what the diagonal
        finds in a few attempts. It also never touched the user's protocol plan, and this one
        does not either: no _probing_routes, so apply_probe_results never runs.
        """
        if self.worker.running:
            return
        cli = self.refresh_cli_status()
        if not cli:
            self.focus_cli_entry()
            return
        available = diag.discover_client_combos(cli, DEFAULT_PROTOCOLS)
        combos = diag.quick_probe_combos(available) or available[:12]
        if not combos:
            self.toast(t("nothing_to_test"), "warn", ms=3600)
            return
        # The whole pool, not the sidebar scope: Quick Find is the rescue button, and someone
        # pressing it wants a working server anywhere. Start is the one that honours the exact
        # selection and the filters. mix_tiers keeps Pro and Free alternating in the opening.
        routes = diag.build_diagonal_quick_routes(self.locations, self.locations, combos,
                                                 mix_tiers=True)
        if not routes:
            self.toast(t("nothing_to_test"), "warn", ms=3600)
            return
        self._probing_routes = None
        self._quick_find = {"routes": routes}
        self.start_job(
            routes=routes,
            force_stop_on_success=True,
            overrides={"timeout": 15, "settle": 1, "ping_count": 4, "chaos_mode": False,
                       "keep_quick_find": True, "quick_find": True},
        )

    def start_smart_probe(self):
        """Probes client protocol:port combinations on up to 3 free/fallback servers."""
        if self.worker.running:
            return
        self._end_quick_find()
        cli = self.refresh_cli_status()
        if not cli:
            self.focus_cli_entry()
            return
        candidates = diag.pick_probe_locations(self.scope_locations(), self.locations, max_candidates=3)
        if not candidates:
            self.toast(t("nothing_to_test"), "warn", ms=3600)
            return
        combos = diag.discover_client_combos(cli, DEFAULT_PROTOCOLS)
        all_routes = [
            {"city": loc["city"], "node": loc.get("location", ""), "country": loc["country"],
             "proto": proto, "port": int(port)}
            for loc in candidates for proto, port in combos
        ]
        initial_routes = [
            {"city": candidates[0]["city"], "node": candidates[0].get("location", ""),
             "country": candidates[0]["country"], "proto": proto, "port": int(port)}
            for proto, port in combos
        ]
        self._probing_routes = all_routes
        self.start_job(
            routes=initial_routes,
            force_stop_on_success=False,
            timeout_override=12,
            ping_count_override=4,
            settle_override=0,
            probe_candidates=candidates,
        )
        if not self.worker.running:
            self._probing_routes = None

    def apply_probe_results(self, probe_routes, stopped=False):
        """Narrows enabled protocols and ports to the combinations that actually carried traffic."""
        if not probe_routes:
            return
        probed_keys = {
            (r["city"], r.get("node", ""), r["country"], r["proto"], int(r["port"]))
            for r in probe_routes
        }
        winning_rows = [
            r for r in self.results
            if r.get("status") == "SUCCESS"
            and (r["city"], r.get("node", ""), r["country"], r["proto"], int(r["port"])) in probed_keys
        ]
        # Order the survivors by measured quality, not by the order the probe happened to reach them.
        # narrow_plan_from_probe keeps the order it is given, so this decides which protocol the next
        # run tries first. A winner with no ping reading still counts - it carried traffic, which is
        # all that was asked - so those follow the ranked ones.
        ranked_rows = diag.rank_best_routes(winning_rows)
        winners = []
        seen_winners = set()
        for r in ranked_rows + winning_rows:
            pair = (r["proto"], int(r["port"]))
            if pair not in seen_winners:
                seen_winners.add(pair)
                winners.append(pair)
        if stopped:
            # Stop is not a verdict about the network. Narrowing from a half-finished probe would
            # disable the protocols it never got to test, and silently rewrite the user's settings
            # on a run they just cancelled. The rows already recorded stay in Results/DB.
            self.toast(t("probe_stopped"), "info", ms=5000)
            return
        if not winners:
            # Nothing worked, so there is nothing to prefer. Narrowing here would switch off every
            # protocol on the strength of one server, which is the mistake this whole path exists
            # to avoid - leaving the settings alone is the only honest outcome.
            self.toast(t("probe_none"), "warn", ms=5000)
            return
        # A protocol with one port cannot survive being switched off because one probe server failed
        # it; ikev2:500 working elsewhere ten minutes ago is proof the protocol itself is fine.
        single_port = {p for p, ports in DEFAULT_PROTOCOLS.items() if len(ports) <= 1}
        narrowed = diag.narrow_plan_from_probe(winners, self.priority_order, DEFAULT_PROTOCOLS,
                                               preserve_protos=single_port)
        if not narrowed:
            self.toast(t("probe_none"), "warn", ms=5000)
            return
        new_order, enabled_protos, enabled_ports = narrowed
        self.priority_order = new_order
        for proto, on in enabled_protos.items():
            if proto in self.protocol_vars:
                self.protocol_vars[proto].set(on)
            for port, p_on in enabled_ports.get(proto, {}).items():
                if proto in self.port_vars and port in self.port_vars[proto]:
                    self.port_vars[proto][port].set(p_on)
        self.refresh_protocol_list()
        self.save_all_config()
        self.toast(t("probe_done", n=num(len(winners))), "success", ms=6000)

    def start_job(self, routes=None, force_stop_on_success=None, timeout_override=None,
                  probe_candidates=None, ping_count_override=None, settle_override=None,
                  overrides=None):
        """Starts a run over the current scope, or over `routes` when given (the Starred tab).

        One code path for both: a starred run is the same pipeline with a pre-built work plan and a
        fixed server set, so timeout/settle/ping/stop-on-success behave identically.

        The three `*_override` arguments cap what the entries say for this run only; they never
        touch the user's saved settings. Smart Probe uses them because a probe route that already
        carried traffic does not need twenty pings to prove it again.
        """
        if self.worker.running:
            return
        # A manual run always wins: pressing Start (or picking a route to connect) abandons any
        # Quick Find in flight. Quick Find passes keep_quick_find so its own start_job call does
        # not cancel the run it is in the middle of setting up.
        if not (overrides or {}).get("keep_quick_find"):
            self._end_quick_find()
        if probe_candidates is None:
            self._probing_routes = None
        starred_run = routes is not None
        if starred_run:
            # Fill in a protocol for entries that came from the client (they have none), using the
            # protocols the user has enabled. That is the only sensible reading of "test this server".
            active = self.get_plan()
            for r in routes:
                if not r.get("proto") and active:
                    proto = next(iter(active))
                    r["proto"], r["port"] = proto, active[proto][0]
            routes = [r for r in routes if r.get("proto") and r.get("port")]
            plan = {}
            for r in routes:
                plan.setdefault(r["proto"], set()).add(int(r["port"]))
            plan = {proto: sorted(ports) for proto, ports in plan.items()}
            if not routes:
                self.toast(t("nothing_to_test"), "warn", ms=3600)
                return
            # A run that covers a starred route must persist the fresh pings, whichever entry point
            # started it: Test Starred, Test selected on rows in the Starred tab, or a mixed selection
            # in Results. Setting it only in test_starred_routes() meant those other paths measured the
            # routes and then threw the numbers away.
            starred_now = {route_key(r) for r in getattr(self, "starred", [])}
            self._testing_starred = any(route_key(r) in starred_now for r in routes)
        else:
            plan = self.get_plan()
            if not plan:
                self.toast(t("need_protocol"), "warn")
                return
        cli = self.refresh_cli_status()
        if not cli:
            self.focus_cli_entry()
            return
        settings = self.read_run_settings()
        if settings is None:
            return
        timeout, settle, ping_count = settings
        if timeout_override is not None:
            timeout = min(timeout, int(timeout_override))
        # Per-run caps, never written back to the config: a probe route already proved it carries
        # traffic, so it does not need the user's full settle and ping budget to prove it again.
        if ping_count_override is not None:
            ping_count = max(1, min(ping_count, int(ping_count_override)))
        if settle_override is not None:
            settle = min(settle, int(settle_override))
        # A grouped form of the same idea, for a caller that sets several at once (Quick Find).
        # Same rule: it caps this run and is never written back to config.json.
        o = overrides or {}
        if "timeout" in o:
            timeout = min(timeout, int(o["timeout"]))
        if "settle" in o:
            settle = min(settle, int(o["settle"]))
        if "ping_count" in o:
            ping_count = max(1, min(ping_count, int(o["ping_count"])))
        host = self.entry_ping_host.get().strip()
        if not valid_ping_host(host):
            self.flag_invalid(self.entry_ping_host, t("bad_host"))
            return

        if not routes and not self.scope_locations():
            # Before the "start fresh" prompt and clear_db(): a zero-server scope must not erase results.
            self.toast(t("nothing_to_test"), "warn", ms=3600)
            return

        resume = False if starred_run else bool(self.sw_resume.get())
        stored = self.worker.db.get_row_count()
        unreadable = stored is None
        if unreadable:
            # The count could not be read. Keep whatever is in the table: skipping the "start fresh?"
            # prompt and the clear_db() below is the only safe move, because a failed read and an empty
            # database look the same from here and one of them destroys a sweep.
            self.log_message("Could not read the results count; not clearing the database.", "WARN")
        skip_prompt = bool(o.get("skip_fresh_prompt"))
        if (not skip_prompt and not starred_run and not unreadable and not resume and stored
                and not ask_yes_no(self, t("start_fresh"),
                                    t("start_fresh_q", n=num(stored)))):
            return

        self.save_all_config()
        if not skip_prompt and not starred_run and not resume and not unreadable:
            self.worker.db.clear_db()
        # A starred run never clears the database: it is a health check, and the rows it writes replace
        # the old ones for the same route. Asking "start fresh?" or wiping results would destroy a
        # full sweep just because the user wanted a quick re-test.
        if not starred_run:
            self.reload_results_table()

        profile_name = self.current_profile_name or "Manual"
        scope_title, _ = self.scope_summary()
        self.run = {"kind": "job", "scope": scope_title, "profile": profile_name,
                    "started": datetime.datetime.now(), "started_ts": time.time(), "stopped": False,
                    "current": 0,
                    "total": len(routes) if starred_run else self.test_count()}
        self.step = None
        self.set_connected(None)
        opts = {
            # An explicit route list is handed to the worker as-is: it must not be re-expanded into
            # locations x plan, or the run tests routes nobody asked for.
            "routes": [{"city": r["city"], "node": r.get("node", ""), "country": r["country"],
                        "proto": r["proto"], "port": int(r["port"])} for r in routes] if starred_run else None,
            "keys": (set() if starred_run else {loc_key(l) for l in self.scope_locations()}),
            "scoped": True,
            "resume": resume, "timeout": timeout, "settle": settle,
            "ping_count": ping_count, "ping_host": host,
            "random_cities": (bool(o["random_cities"]) if "random_cities" in o
                             else bool(self.sw_random_cities.get())),
            "quick_find": bool(o.get("quick_find")),
            "chaos_mode": (bool(o["chaos_mode"]) if "chaos_mode" in o
                           else bool(self.sw_chaos.get())),
            # The switch is honoured for a starred run too. It was forced off with the argument that a
            # health check has to test every route, but that is the caller's decision, not this
            # function's: someone who ticks "stop on first success" wants the first one that works.
            "stop_on_success": (bool(self.sw_stop_success.get())
                                if force_stop_on_success is None else bool(force_stop_on_success)),
            "probe_candidates": ([
                {"city": loc["city"], "location": loc.get("location", ""), "country": loc["country"]}
                for loc in probe_candidates
            ] if probe_candidates else None),
            "profile_name": profile_name,
        }
        self.worker.cli_cmd = cli
        if not self.worker.start(plan, opts):
            return False                # a job is already in flight; do not paint a second one
        self.set_running_ui(True)
        self.show_hero("live")
        self.lbl_caption.configure(text=t("cap_starting").upper(), text_color=ACCENT)
        self.lbl_prog_left.configure(text=t("preparing"))
        self.lbl_prog_right.configure(text="")
        self.progress_bar.show(0)
        self.render_header()
        self.render_insights()
        # Stay on the Starred tab when the user started the run from there, so the pings update live
        # in front of them instead of jumping to Results.
        self.set_view(self.view_after_start())
        return True

    def view_after_start(self):
        """The tab to show when a run begins: the Starred tab if the user is watching it."""
        return "Starred" if self.view == "Starred" else "Results"

    def stop_job(self):
        if not self.worker.running:
            return
        self.worker.stop()
        self.btn_stop.configure(state="disabled", text=t("stopping"))
        self.lbl_caption.configure(text=t("cap_stopping").upper(), text_color=WARN)

    def job_finished(self, kept_connection, ok, fail):
        stopped = self.worker.stop_event.is_set()
        if self.run:
            self.run.update(finished=datetime.datetime.now(), stopped=stopped, kept=kept_connection)
        self.title(APP_NAME)
        self.set_running_ui(False)
        self.render_header()
        self.render_data()
        # Persist any fresh Starred pings from Test Starred, sweeps, or right-click sweeps.
        self.sync_starred_pings()
        probed = self.__dict__.get("_probing_routes")
        self._probing_routes = None
        if self.__dict__.get("_quick_find") is not None:
            # Quick Find finished (it has no chain): report the free-account case, then drop it.
            invalid = sum(1 for r in self.results if r.get("status") == "INVALID_LOC")
            connected = sum(1 for r in self.results if r.get("status") == "SUCCESS")
            if invalid >= 3 and not connected:
                # Reading this as "the network blocks everything" is the wrong conclusion: the
                # account simply cannot use these servers. Say the real reason.
                self.toast(t("quick_free_hint"), "warn", ms=8000)
            self._end_quick_find()
        if probed:
            self.apply_probe_results(probed, stopped=stopped)
        if kept_connection:
            self.set_connected(kept_connection)
            self.log_message("Job finished (connection kept).", "HEADER")
            self.toast(t("connected_to", x=kept_connection), "success")
            self.refresh_locations_quietly()   # a live tunnel is the only reliable moment to fetch
        else:
            self.log_message("Job finished.", "HEADER")
            if not stopped and self.results:
                self.toast(t("finished_toast", ok=num(ok), fail=num(fail)), "success",
                           action=lambda: self.set_view("Best routes"), action_text=t("tab_best"), ms=7000)
        self.bell()

    def connect_selected(self, tree):
        """Connect to the row the user right-clicked.

        The entry reads "Connect (one route at a time)" when several rows are selected, so that is
        what it has to do: connect to the one under the cursor, not refuse and not pick a row at
        random. selected_result() resolves the focus row, which right-click and double-click both
        set. Double-click comes through here too, so the behaviour is the same either way.
        """
        self.connect_result(self.selected_result(tree))

    def connect_result(self, r):
        if not r:
            return
        if not r.get("proto") or not r.get("port"):
            # An old plain-location favourite: it names a server but not the route that worked.
            self.toast(t("favourite_no_route"), "warn", ms=3200)
            return
        if self.worker.running:
            self.toast(t("wait_run"), "warn")
            return
        # A deliberate single-route Connect ends any Quick Find chain: the user has taken over.
        self._end_quick_find()
        cli = self.refresh_cli_status()
        if not cli:
            self.focus_cli_entry()
            return
        settings = self.read_run_settings()
        if settings is None:
            return                       # the bad field is already flagged in the sidebar
        timeout, settle, ping_count = settings
        host = self.entry_ping_host.get().strip() or "1.1.1.1"
        if not self.worker.connect_to(r, timeout, host, settle, ping_count):
            return                       # already testing something; keep the current state
        self.set_connected(None)
        self.set_running_ui(True)
        self.show_hero("live")
        self.set_target("cap_connecting", r["city"], r["node"], r["country"], f"{r['proto']}:{r['port']}")
        self.progress_bar.show(0)
        self.lbl_prog_left.configure(text=t("manual_connection"))
        self.lbl_prog_right.configure(text="")

    def manual_connect_finished(self, r, connected, ping_res=None, duration=0.0,
                                status_str=None, reason="", attempted=True):
        self.set_running_ui(False)
        route = f"{r['proto']}:{r['port']}"
        where = loc_name(r["city"], r["node"])
        if attempted and "results" in self.__dict__:
            status_val = status_str or ("SUCCESS" if connected else "FAILURE")
            ping_avg = ping_res["avg"] if isinstance(ping_res, dict) else (
                ping_res if isinstance(ping_res, (int, float)) else None)
            loss = ping_res.get("loss") if isinstance(ping_res, dict) else None
            db = getattr(self.__dict__.get("worker"), "db", None)
            if db is not None:
                profile = self.__dict__.get("current_profile_name") or "Manual"
                try:
                    db.record_result(r.get("node", ""), r["city"], r["country"], r["proto"], int(r["port"]),
                                     status_val, duration, ping_avg, loss, profile, reason=reason)
                except TypeError:
                    db.record_result(r.get("node", ""), r["city"], r["country"], r["proto"], int(r["port"]),
                                     status_val, duration, ping_avg, loss, profile)
            self.add_result_row(r["city"], r.get("node", ""), r["country"], r["proto"], int(r["port"]),
                                status_val, duration, ping_avg, loss)
            if reason and getattr(self, "set_result_reason", None):
                self.set_result_reason(r["city"], r.get("node", ""), r["country"], r["proto"],
                                       int(r["port"]), reason)
            if self.__dict__.get("_starred_dirty"):
                self.sync_starred_pings()
        if connected:
            self.set_connected(f"{where} · {route}")
            self.toast(t("connected_via", w=where, r=route), "success")
            self.refresh_locations_quietly()
        else:
            self.toast(t("could_not_connect", w=where, r=route), "error")
        self.render_hero()

    def disconnect_vpn(self):
        if self.worker.running:
            return
        cli = self.refresh_cli_status()
        if not cli:
            self.focus_cli_entry()
            return
        self.worker.cli_cmd = cli
        if not self.worker.disconnect():
            return
        self.set_running_ui(True, stoppable=False)
        self.btn_stop.configure(text=t("disconnecting"))

    def disconnect_finished(self, done):
        self.set_running_ui(False)
        if done:
            self.set_connected(None)
        self.toast(t("disconnected") if done else t("could_not_disconnect"), "info" if done else "error", ms=2200)

    def refresh_locations_quietly(self):
        """Re-downloads the server list in the background, only when it is missing or a day old.

        The list is normally fetched while the user is online but the VPN is not, which is exactly the
        state where api.windscribe.com is blocked. A tunnel that is up is the one moment the download
        reliably works, so the refresh rides on it. Failures are swallowed on purpose: this is
        housekeeping, and an error toast over a working connection would be noise.
        """
        stamp = LocationManager.last_updated()
        if stamp is not None and (datetime.datetime.now() - stamp) < datetime.timedelta(days=1):
            return

        def work():
            try:
                LocationManager.download()
            except Exception:
                return
            self.post(self.reload_locations)

        threading.Thread(target=work, daemon=True).start()

    def reload_locations(self):
        """Re-reads locations.json after a background download. Runs on the Tk thread."""
        try:
            fresh = LocationManager.load_locations()
        except Exception:
            return
        if not fresh:
            return
        self.locations = fresh
        self.render_header()
        self.log_message(t("locations_refreshed", n=num(len(fresh))), "INFO")

    def export_csv(self):
        count, path = self.worker.db.export_to_csv(self.current_profile_name)
        if count == -1:
            self.toast(t("csv_failed", e=path), "error", ms=6000)
        else:
            self.toast(t("exported", n=num(count), f=os.path.basename(path)), "success",
                       action=lambda: open_path(REPORTS_DIR), action_text=t("open_folder"), ms=7000)

    # ---------------- window ----------------
    # Virtual-key codes, not characters. Tk resolves <Control-e> against the active layout, so every
    # one of these was dead for a user typing in Persian or Russian - the same bug Ctrl+A had.
    SHORTCUT_KEYS = {69: "export", 83: "save", 76: "locations", 66: "sidebar", 70: "find"}

    def bind_shortcuts(self):
        self.bind("<Control-Return>", lambda _e: self.start_job())
        self.bind("<F5>", lambda _e: self.start_job())
        self.bind("<Escape>", lambda _e: self.stop_job())
        # Ctrl+E/S/L/B/F are not bound as characters at all: the key-code dispatch below covers both
        # a Latin layout and a Persian one, and binding the character too would run the action twice.
        self.bind_all("<KeyPress>", self._on_shortcut, add="+")

    def _on_shortcut(self, event):
        """The Ctrl+letter shortcuts, matched by key code so the keyboard layout cannot disable them."""
        if not (event.state & 0x4):         # 0x4 = Ctrl
            return None
        action = self.SHORTCUT_KEYS.get(event.keycode)
        if action is None:
            return None
        try:
            if event.widget.winfo_toplevel() is not self:
                return None                 # a dialog owns the key
        except AttributeError:
            pass
        focused = self.focus_get()
        # event.widget matters for the same reason as in _on_ctrl_a_table: focus_get() is None
        # when the window has lost the OS focus, and Ctrl+F in a text box must still stay put.
        if action == "find" and (is_text_widget(event.widget) or is_text_widget(focused)):
            return None                     # Ctrl+F in a text box means the entry's own behaviour
        {"export": self.export_csv, "save": self.ask_profile_name,
         "locations": self.open_location_picker, "sidebar": self.toggle_sidebar,
         "find": lambda: (self.set_view("Results"), self.entry_search.focus_set())}[action]()
        return "break"

    def restore_window(self):
        geo = self.config_data.get("window") or ""
        if re.fullmatch(r"\d+x\d+[+-]-?\d+[+-]-?\d+", geo):
            try:
                self.geometry(geo)
            except tk.TclError:
                pass

    def on_close(self):
        self._end_quick_find()
        if self.worker.running:
            if not ask_yes_no(self, t("quit"), t("quit_q")):
                return
            self.worker.stop_event.set()
        try:
            if self.state() == "normal":
                self.config_data["window"] = self.geometry()
            self.save_all_config()
        except Exception as e:
            print(f"Close Error: {e}")
        self.destroy()


def restart():
    """Starts a fresh copy of the app (used after changing the language)."""
    env = os.environ.copy()
    if getattr(sys, "frozen", False):
        cmd = [sys.executable] + sys.argv[1:]
        # A one-file build unpacks itself to a temporary folder that is deleted when this process exits.
        # Without this the new process would reuse that folder (and its Tcl/Tk paths) and fail to start.
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        for var in ("TCL_LIBRARY", "TK_LIBRARY", "_MEIPASS2", "_PYI_APPLICATION_HOME_DIR", "_PYI_ARCHIVE_FILE",
                    "_PYI_PARENT_PROCESS_LEVEL"):
            env.pop(var, None)
    else:
        cmd = [sys.executable, os.path.abspath(sys.argv[0])] + sys.argv[1:]
    subprocess.Popen(cmd, cwd=APP_PATH, env=env)


def main():
    app = App()
    app.mainloop()
    if app.relaunch:
        # The new language changes the whole layout direction, so the window is rebuilt from scratch.
        restart()


if __name__ == "__main__":
    main()
