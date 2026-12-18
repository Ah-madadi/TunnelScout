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
import json  # noqa: F401  (kept on main for test monkeypatching of json.dump)
import platform

# worker.py reads these two through `host`, so they have to stay importable from here.
import random  # noqa: F401
import queue
import re
import shutil
import ssl
import subprocess
import threading
import tempfile  # noqa: F401
import time
import tkinter as tk
# network.py does the fetching now, but the tests redirect it through main.urllib.request,
# so the name has to stay importable from here.
import urllib.request  # noqa: F401
from tkinter import filedialog, messagebox, ttk  # noqa: F401  (stay on main for host & patches)
from tkinter import font as tkfont

import customtkinter as ctk

import db as _db
import diagnostics as diag  # noqa: F401  (read by worker, views, and ops modules through host)
import network as _net
import worker as _worker
import views as _views
import dialogs as _dialogs
import probe as _probe
import protocol_ops as _protocol_ops
import scope_ops as _scope_ops
import job_ops as _job_ops
import docker_pool
import theme as _theme
# ACCENT_LINE / ACCENT_SOFT moved to views.py, which reads them through `host` (this module).
# They stay imported here for the same reason CHIP does: the name has to exist on the host.
from theme import (ACCENT, ACCENT_HOVER, ACCENT_LINE, ACCENT_SOFT,  # noqa: F401
                    BAD, BAD_DOT, BAD_HOVER, BAD_LINE,
                    # CHIP / CHIP_TEXT are not used in this file: widgets.py reads them through
                    # host, and that host is this module. Without the import the entrypoint
                    # namespace never has them: AttributeError on 'CHIP' at startup.
                    BAD_SOFT, BAD_TEXT, BG, BORDER, BORDER_2, CARD, CHIP, CHIP_TEXT,  # noqa: F401
                    CONN_BG, CONN_LINE, DEEP, DIM,
                    GOOD, GOOD_HOVER, GOOD_LINE, GOOD_SOFT, GOOD_TEXT, HOVER, ICON_BOX,
                    ICON_LINE, INPUT, MUTED, ON_ACCENT, REC_BG, REC_LINE, ROW, ROW_ALT,
                    SCOPE_BOX, SCOPE_LINE, SEG_HOVER, SEG_SELECTED, SELECTED, SIDEBAR, TEXT,
                    TEXT_2, UPDATE_BG, UPDATE_HOVER, UPDATE_TEXT, WARN, WARN_DOT, WARN_SOFT,
                    WARN_TEXT, apply_theme)
import updater as _updater
import update_ops as _update_ops
import starred_ops as _starred_ops
import config_ops as _config_ops
import connection_ops as _connection_ops
import live_ops as _live_ops
import results_ops as _results_ops
import window_ops as _window_ops
import widgets as _widgets
import i18n
from i18n import num, t, vis

# The palettes are exposed here because the tests and the high-contrast switch read them.
_DARK_THEME = _theme._DARK_THEME
_HIGH_CONTRAST_THEME = _theme._HIGH_CONTRAST_THEME

APP_NAME = "TunnelScout"
APP_VERSION = "1.8.2"

# ---------------------------------------------------------------------------
# Theme
# ---------------------------------------------------------------------------
ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

# The palette and apply_theme() live in theme.py. Bound before the widget helpers below, which
# read them from this namespace - and apply_theme() writes back here, so main.BG stays live.
IS_WINDOWS = platform.system() == "Windows"
IS_LINUX = platform.system() == "Linux"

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


def redirect_streams_to_log():
    """Sends stdout/stderr to the log file in a packaged build, and leaves them alone otherwise.

    A --noconsole build has no streams at all, so the import-time guard above points them at
    os.devnull. Everything that reports through print() then went nowhere: the UI queue's
    "UI error:", ConfigManager's load/save/backup failures, and Tk's own callback tracebacks.
    In a packaged build the log file is the only place a user can look, so that is where they
    belong. Running from source keeps the console it already has.

    Returns True when the streams were repointed.
    """
    if not getattr(sys, "frozen", False):
        return False
    try:
        stream = open(LOG_FILE, "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        return False          # no writable log; devnull is no worse than raising here
    sys.stdout = stream
    sys.stderr = stream
    return True


redirect_streams_to_log()

_views.host = sys.modules[__name__]
_dialogs.host = sys.modules[__name__]
_probe.host = sys.modules[__name__]
_worker.host = sys.modules[__name__]
_widgets.host = sys.modules[__name__]
_theme.host = sys.modules[__name__]

# Every text a CustomTkinter widget displays goes through display_text(); installing it here
# rather than inside widgets.py keeps that module importable before `host` exists.
_widgets._hook_text(ctk.CTkLabel)
_widgets._hook_text(ctk.CTkButton)
_widgets._hook_text(ctk.CTkEntry, keys=("placeholder_text",))

# The widgets theme themselves through `host`, so the classes are re-exported rather than
# aliased: `main.LocationPicker` has to be the exact object the tests read the source of.
Bar = _widgets.Bar
Tooltip = _widgets.Tooltip
LocationPicker = _widgets.LocationPicker
# network.py reads CONFIG_FILE / LOCATIONS_FILE through this, at call time, so a test
# monkeypatching main.CONFIG_FILE still redirects the file it touches.
_net.paths = sys.modules[__name__]

DEFAULT_CLI = r"C:\Program Files\Windscribe\windscribe-cli.exe" if IS_WINDOWS else "windscribe-cli"
REPO_URL = "https://github.com/Ah-madadi/TunnelScout"
WINDSCRIBE_REFERRAL_URL = "https://windscribe.com/yo/dblis5jh"
SUPPORT_URL = ""
# Cloudflare Worker endpoint for optional opt-in diagnostics (set once deployed).
TELEMETRY_URL = "https://tunnelscout-telemetry.aleoh1381.workers.dev/telemetry"


def tint_titlebar(window, bg_hex=None, text_hex=None):
    """Best-effort Windows 11 DWM titlebar tinting and icon syncing matching the active palette."""
    if not IS_WINDOWS or window is None or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        try:
            window._deactivate_windows_window_header_manipulation = True
            window._windows_set_titlebar_icon = lambda *a: None
        except Exception:
            pass
        ico = _icon_path("tunnelscout.ico")
        png = _icon_path("tunnelscout.png")

        def _apply_icons():
            try:
                if hasattr(window, "winfo_exists") and not window.winfo_exists():
                    return
            except Exception:
                pass
            if os.path.isfile(ico) and hasattr(window, "iconbitmap"):
                try:
                    window.iconbitmap(ico)
                except Exception:
                    pass
            if os.path.isfile(png) and hasattr(window, "wm_iconphoto"):
                try:
                    photo = getattr(window, "_dialog_icon_photo", None)
                    if photo is None:
                        photo = tk.PhotoImage(master=window, file=png)
                        window._dialog_icon_photo = photo
                    window.wm_iconphoto(False, photo)
                except Exception:
                    pass

        _apply_icons()
        if hasattr(window, "after"):
            try:
                # Re-apply after CTkToplevel's hardcoded 200ms default CustomTkinter cube icon timer.
                window.after(260, _apply_icons)
            except Exception:
                pass
        import ctypes
        from ctypes import wintypes
        hwnd = wintypes.HWND(window.winfo_id())
        parent = ctypes.windll.user32.GetParent(hwnd)
        if parent:
            hwnd = wintypes.HWND(parent)
        bg = (bg_hex or BG or "").strip()
        tx = (text_hex or TEXT or "").strip()
        if len(bg) != 7 or len(tx) != 7 or not bg.startswith("#") or not tx.startswith("#"):
            return
        r, g, b = int(bg[1:3], 16), int(bg[3:5], 16), int(bg[5:7], 16)
        dark_mode = 1 if (0.299 * r + 0.587 * g + 0.114 * b) < 128 else 0
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 20, ctypes.byref(ctypes.c_int(dark_mode)), ctypes.sizeof(ctypes.c_int)
        )
        cap_ref = (b << 16) | (g << 8) | r
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 35, ctypes.byref(ctypes.c_int(cap_ref)), ctypes.sizeof(ctypes.c_int)
        )
        tr, tg, tb_ = int(tx[1:3], 16), int(tx[3:5], 16), int(tx[5:7], 16)
        txt_ref = (tb_ << 16) | (tg << 8) | tr
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 36, ctypes.byref(ctypes.c_int(txt_ref)), ctypes.sizeof(ctypes.c_int)
        )
    except Exception:
        pass
_COUNTRY_ISO = {
    "albania": "al", "argentina": "ar", "australia": "au", "austria": "at", "belgium": "be",
    "bosnia": "ba", "brazil": "br", "bulgaria": "bg", "canada east": "ca", "canada west": "ca",
    "canada": "ca", "chile": "cl", "colombia": "co", "croatia": "hr", "cyprus": "cy",
    "czech republic": "cz", "czechia": "cz", "denmark": "dk", "ecuador": "ec", "el salvador": "sv",
    "estonia": "ee", "fake antarctica": "aq", "antarctica": "aq", "finland": "fi", "france": "fr",
    "georgia": "ge", "germany": "de", "greece": "gr", "guatemala": "gt", "hong kong": "hk",
    "hungary": "hu", "iceland": "is", "india": "in", "indonesia": "id", "ireland": "ie",
    "israel": "il", "italy": "it", "japan": "jp", "kenya": "ke", "latvia": "lv",
    "lithuania": "lt", "luxembourg": "lu", "malaysia": "my", "mexico": "mx", "moldova": "md",
    "netherlands": "nl", "new zealand": "nz", "nigeria": "ng", "north macedonia": "mk",
    "norway": "no", "panama": "pa", "paraguay": "py", "peru": "pe", "philippines": "ph",
    "poland": "pl", "portugal": "pt", "romania": "ro", "russia": "ru", "serbia": "rs",
    "singapore": "sg", "slovakia": "sk", "slovenia": "si", "south africa": "za", "south korea": "kr",
    "spain": "es", "sweden": "se", "switzerland": "ch", "taiwan": "tw", "thailand": "th",
    "turkey": "tr", "turkiye": "tr", "ukraine": "ua", "united arab emirates": "ae", "uae": "ae",
    "united kingdom": "gb", "uk": "gb", "uruguay": "uy", "us central": "us", "us east": "us",
    "us west": "us", "usa": "us", "united states": "us", "vietnam": "vn",
}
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

def _set_data_dir(folder):
    """Redirect mutable app paths into *folder* so smoke tests never touch user files."""
    global APP_PATH, DB_FILE, CONFIG_FILE, LOCATIONS_FILE, REPORTS_DIR, LOG_FILE
    APP_PATH = folder
    DB_FILE = os.path.join(folder, "windscribe_results.db")
    CONFIG_FILE = os.path.join(folder, "config.json")
    LOCATIONS_FILE = os.path.join(folder, "locations.json")
    REPORTS_DIR = os.path.join(folder, "reports")
    LOG_FILE = os.path.join(folder, "tunnelscout.log")


def _asset_dir(subfolder):
    """Where bundled assets live, in source and in a frozen build."""
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "assets", subfolder)


def _font_dir():
    """Where the bundled fonts live, in source and in a frozen build."""
    return _asset_dir("fonts")


def _icon_dir():
    """Where the bundled application icons live, in source and in a frozen build."""
    return _asset_dir("icons")


def _icon_path(name):
    """Return the full path to a bundled icon file by filename."""
    return os.path.join(_icon_dir(), name)


def _flag_dir():
    """Where the bundled country flag assets live, in source and in a frozen build."""
    return _asset_dir("flags")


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
    ("sw_quality_check", "quality_check"),
    ("sw_tray", "minimize_to_tray"),
    ("sw_watchdog", "watchdog_enabled"),
    ("sw_min_windscribe", "minimize_windscribe"),
)


def clamp_workers(value):
    """The parallel worker count, forced into the 1-4 the picker offers.

    Both the save and the load path go through here: a config file edited by hand, or an older
    one, must not hand the pool a shard count it was never designed for.
    """
    try:
        return max(1, min(4, int(value)))
    except (TypeError, ValueError):
        return 1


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


def open_release_page():
    """The releases page, for a source run that will not overwrite itself."""
    open_path(_updater.RELEASES_PAGE)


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
    return GOOD if ping < 250 else WARN if ping < 450 else BAD


def ping_quality(ping):
    if ping is None:
        return "slow"
    return "fast" if ping < 250 else "medium" if ping < 450 else "slow"


def speed_color(mbps):
    if mbps is None:
        return MUTED
    return GOOD if mbps >= 2.0 else WARN if mbps >= 0.5 else BAD


def rate_color(rate):
    return GOOD if rate >= 0.35 else WARN if rate >= 0.10 else BAD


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
        entry = {"city": result["city"], "node": result["node"], "country": result["country"],
                 "proto": result["proto"], "port": int(result["port"]),
                 "ping": None if result.get("ping") is None else int(round(result["ping"])),
                 "status": result.get("status"),
                 # When this route was last tested, so the Starred tab can be sorted by recency. A
                 # starred row carries the time of the result it came from.
                 "tested_at": result.get("tested_at") or now_iso()}
        if result.get("speed_mbps") is not None:
            entry["speed_mbps"] = result["speed_mbps"]
        return entry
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
# Config, Locations, Ping - implemented in network.py, bound to this module's paths
# ---------------------------------------------------------------------------
# These are thin subclasses rather than plain re-exports, for the same reason DatabaseManager is:
# the implementation reads CONFIG_FILE / LOCATIONS_FILE through `main` at call time, so a test that
# monkeypatches main.LOCATIONS_FILE still redirects it. A `from network import LocationManager`
# would carry the unpatched lookup and quietly write to the user's real data directory.
class ConfigManager(_net.ConfigManager):
    """Binds network.ConfigManager to main's runtime CONFIG_FILE."""


class LocationManager(_net.LocationManager):
    """Binds network.LocationManager to main's runtime LOCATIONS_FILE."""


class PingRunner(_net.PingRunner):
    """Binds network.PingRunner to main's ping helpers."""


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
# Worker - implemented in worker.py, reading main's globals through `host`
# ---------------------------------------------------------------------------
# Re-exported under the same name: every test subclasses main.WindscribeWorker, and anything
# that replaces it on main must stay the one the tests see.
class WindscribeWorker(_worker.WindscribeWorker):
    """Binds worker.WindscribeWorker to main.py's globals."""

# ---------------------------------------------------------------------------
# UI helpers
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# UI helpers - implemented in widgets.py, re-exported under these names
# ---------------------------------------------------------------------------
# Re-exported rather than imported at each call site, for two reasons: the whole test suite
# patches main.frame / main.label / main.bind_click to substitute Tk widgets, and the RTL text
# hooks are installed against the Tk classes from here.
_hook_text = _widgets._hook_text
SCALE = 1.0   # CustomTkinter's window scaling; App.__init__ replaces it once the window exists
_FONT_CACHE = _widgets._FONT_CACHE
measure = _widgets.measure
display_text = _widgets.display_text
start = _widgets.start
end = _widgets.end
a_start = _widgets.a_start
a_end = _widgets.a_end
pads = _widgets.pads
gcol = _widgets.gcol
justify = _widgets.justify
frame = _widgets.frame
card = _widgets.card
caps = _widgets.caps
label = _widgets.label
divider = _widgets.divider
ghost_button = _widgets.ghost_button
icon_button = _widgets.icon_button
primary_button = _widgets.primary_button
chip = _widgets.chip
entry = _widgets.entry
make_dot = _widgets.make_dot
bind_click = _widgets.bind_click
ask_yes_no = _widgets.ask_yes_no
place_dialog = _widgets.place_dialog
tree_heading = _widgets.tree_heading
ModernSelect = _widgets.ModernSelect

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
    RESULT_COLUMNS = [("#0", "col_location", 174, False), ("country", "col_country", 115, False),
                      ("route", "col_route", 112, False), ("status", "col_result", 110, False),
                      ("time", "col_connect", 86, True), ("ping", "col_ping", 68, True),
                      ("loss", "col_loss", 64, True), ("speed", "col_speed", 76, True),
                      ("tested", "col_tested", 96, True)]
    BEST_COLUMNS = [("#0", "col_location", 220, False), ("country", "col_country", 120, False),
                    ("route", "col_route", 114, False), ("ping", "col_ping", 72, True),
                    ("loss", "col_loss", 66, True), ("time", "col_connect", 88, True),
                    ("speed", "col_speed", 76, True)]
    STARRED_COLUMNS = [("#0", "col_location", 192, False), ("country", "col_country", 100, False),
                       ("route", "col_route", 114, False), ("status", "col_result", 100, False),
                       ("ping", "col_ping", 68, True), ("loss", "col_loss", 64, True),
                       ("speed", "col_speed", 72, True), ("tested", "col_tested", 104, True)]
    SORT_KEYS = {
        "#0": lambda r: (r["city"].lower(), r["node"].lower()),
        "country": lambda r: r["country"].lower(),
        "route": lambda r: (r["proto"], r["port"]),
        "status": lambda r: r["status"],
        "time": lambda r: r["duration"] if r["status"] == "SUCCESS" else float("inf"),
        "ping": lambda r: r["ping"] if r["ping"] is not None else float("inf"),
        "loss": lambda r: r["loss"] if r["loss"] is not None else float("inf"),
        "speed": lambda r: r["speed_mbps"] if r.get("speed_mbps") is not None else -1.0,
        "tested": lambda r: r.get("tested_at") or "",
    }
    PHASES = ["phase_disconnect", "phase_connect", "phase_settle", "phase_ping", "phase_speed"]
    VIEWS = ["Results", "Best routes", "Starred", "Log"]
    VIEW_KEYS = {"Results": "tab_results", "Best routes": "tab_best", "Starred": "tab_starred",
                 "Log": "tab_log"}
    FILTER_KEYS = {"All": "filter_all", "Connected": "filter_connected", "Failed": "filter_failed"}

    def __init__(self):
        global SCALE
        self.config_data = ConfigManager.load_config()
        # Before any widget exists: the palette is read when each one is built. `theme` is the
        # current key; `high_contrast` is the old boolean and still decides for configs written
        # before themes existed.
        saved_theme = self.config_data.get("theme") or self.config_data.get("high_contrast", False)
        self.theme = _theme.resolve_theme(saved_theme)
        apply_theme(self.theme)
        ctk.set_appearance_mode("Light" if self.theme == "light" else "Dark")
        if not self.config_data.get("language"):
            self.config_data["language"] = i18n.detect_language()
        i18n.set_language(self.config_data["language"])
        _FONT_CACHE.clear()

        super().__init__(className=APP_NAME)
        self._deactivate_windows_window_header_manipulation = True
        self._startup_welcome = (
            not self.config_data.get("welcome_seen")
            and not os.environ.get("PYTEST_CURRENT_TEST")
            and "--smoke-test" not in sys.argv
        )
        if not os.environ.get("PYTEST_CURRENT_TEST") and "--smoke-test" not in sys.argv:
            self.withdraw()
        init_fonts(self)
        try:
            self.scale = ctk.ScalingTracker.get_window_scaling(self)
        except Exception:
            self.scale = 1.0
        SCALE = self.scale
        self.relaunch = False
        self.title(APP_NAME)
        self.apply_window_icon()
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
        self.sort_desc = False
        self.sort_specs = []
        self.best_sort_col = None
        self.best_sort_desc = False
        self.best_sort_specs = []
        self.starred_sort_col = None
        self.starred_sort_desc = False
        self.starred_sort_specs = []
        self.result_filter = "All"
        self.view = "Results"
        # Tables that were changed while hidden. Rebuilding a Treeview nobody is looking at costs
        # the same as rebuilding one they are, and during a 7,000-route sweep that is most of the
        # work: only the visible table is redrawn, the rest are marked and drawn on the way in.
        self._dirty_views = set()
        self._search_after = None   # pending debounced search redraw
        self._ws_refreshing = False   # a status read is in flight
        self._firewall_on = None      # None = the CLI has not told us yet
        self.parallel_workers = 1     # 1 = run locally, as before Docker existed
        self._docker_probing = False
        self._watchdog = None
        self._active_route = None
        self._last_ws_state = None
        self._log_history = []
        self._log_line_count = 0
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
        self.dots = {"SUCCESS": make_dot(GOOD, size, radius), "FAILURE": make_dot(BAD_DOT, size, radius),
                     "DROPPED": make_dot(WARN_DOT, size, radius),
                     "INVALID_LOC": make_dot(WARN_DOT, size, radius), "CLI_STUCK": make_dot(BAD_DOT, size, radius),
                     "UNTESTED": make_dot(DIM, size, radius),
                     "fast": make_dot(GOOD, size, radius),
                     "medium": make_dot(WARN_DOT, size, radius), "slow": make_dot(BAD_DOT, size, radius)}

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
        self._started_at = time.monotonic()
        self._last_focus_sync = 0.0
        self._coarse_isp = None
        # Short delay so first paint lands cleanly; retries twice if cold CLI returns empty output.
        self.refresh_windscribe_state(delay_ms=250, retries=2)
        self.probe_docker_async()
        self.refresh_locations_info()
        self.restore_window()
        self.bind_shortcuts()
        self.bind("<FocusIn>", lambda _e: self._on_app_focus_in(), add="+")
        self.apply_sidebar_state()

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(60, self._drain_ui_queue)
        self.after(1000, self._tick)
        self._welcome_after = None
        self._tint_self = lambda: tint_titlebar(self)
        if not os.environ.get("PYTEST_CURRENT_TEST") and "--smoke-test" not in sys.argv:
            self.update_idletasks()
            self.deiconify()
        tint_titlebar(self)
        self.after(240, lambda: tint_titlebar(self))
        if not os.environ.get("PYTEST_CURRENT_TEST") and "--smoke-test" not in sys.argv:
            self.after(900, self._maybe_minimize_windscribe)
        if self._startup_welcome:
            self.open_welcome_dialog(startup=True)

    # ---------------- Windscribe state (never on the Tk thread) ----------------
    def _on_app_focus_in(self):
        """Refreshes Windscribe connection state when returning to the window from outside."""
        if os.environ.get("PYTEST_CURRENT_TEST") or self.worker_running():
            return
        now = time.monotonic()
        if now - self.__dict__.get("_started_at", now) < 3.0:
            return
        if now - self.__dict__.get("_last_focus_sync", 0.0) < 5.0:
            return
        self._last_focus_sync = now
        self.refresh_windscribe_state(delay_ms=100)

    def refresh_windscribe_state(self, delay_ms=0, retries=0):
        """Reads status on a daemon thread and paints whatever came back.

        Every CLI call here is seconds of blocking on a cold engine. Doing it inline is what made
        the window stop responding on startup, so this never touches the CLI from the Tk thread:
        the read happens on a thread and the result is handed back through post(), which drains
        on the main loop.
        """
        if self.worker.running:
            return
        if self.__dict__.get("_ws_refreshing"):
            return                      # one read in flight is enough
        self._ws_refreshing = True
        if retries > 0:
            self._ws_retry_left = retries

        def work():
            try:
                state = self.worker.read_full_status()
            except Exception:
                state = {}
            self.post(self._apply_windscribe_state, state)

        def start():
            if self.worker.running:
                self._ws_refreshing = False
                return
            threading.Thread(target=work, daemon=True).start()

        if delay_ms:
            self.after(delay_ms, start)
        else:
            start()

    def _apply_windscribe_state(self, state):
        """Paints a parsed status dict. Runs on the Tk thread."""
        self._ws_refreshing = False
        if not hasattr(self, "btn_firewall"):
            return
        conn_str = (state.get("connection") or "").strip()
        conn_low = conn_str.lower()
        unreadable = ("raw" in state and (not (state.get("raw") or "").strip() or not conn_str))
        if unreadable:
            left = self.__dict__.get("_ws_retry_left", 0)
            if left > 0:
                self._ws_retry_left = left - 1
                self.refresh_windscribe_state(delay_ms=2000)
                return
        else:
            self._ws_retry_left = 0

        connected = bool(state.get("connected"))
        self._last_ws_state = dict(state)
        transient_checking = (
            not connected
            and ("checking the connection" in conn_low or "reconnecting" in conn_low)
        )
        firewall = state.get("firewall")

        if firewall is None:
            self.btn_firewall.configure(text=t("firewall_off"), text_color=TEXT_2)
        else:
            self.btn_firewall.configure(
                text=t("firewall_on") if firewall else t("firewall_off"),
                text_color=GOOD if firewall else TEXT_2)
        self._firewall_on = firewall

        if not unreadable:
            self.btn_rotate_ip.configure(state="normal" if connected else "disabled")

        parts = []
        if state.get("ip"):
            parts.append(t("vpn_ip", ip=state["ip"]))
        if state.get("data_usage"):
            parts.append(t("data_used", v=state["data_usage"]))
        if parts or not unreadable:
            self.lbl_ws_state.configure(text="   ".join(parts) if parts else t("status_unknown"))

        # Sync the header connected pill when no test run owns the client, so opening the app
        # while already connected shows immediately in the top bar without triggering recursion.
        # Unreadable/incomplete CLI output or brief checking/reconnecting states must not clear Hero.
        if not unreadable:
            self._last_idle_sync = time.monotonic()
        if not unreadable and not self.worker_running() and hasattr(self, "lbl_conn"):
            prev_conn = self.__dict__.get("connected_to")
            was_hero_conn = bool(self.__dict__.get("_hero_connected"))
            if connected:
                srv = (state.get("server") or "").strip()
                proto = (state.get("protocol") or "").strip()
                conn_text = f"{srv} · {proto}" if srv and proto else (srv or proto or state.get("ip") or t("connected_short"))
                self.connected_to = conn_text
                self.lbl_conn.configure(text=f"   ●  {t('connected_chip', x=conn_text)}   ")
                self.lbl_conn.grid()
                if "header_frame" in self.__dict__:
                    self._layout_header()
                if hasattr(self, "_update_tray_tooltip"):
                    self._update_tray_tooltip(conn_text)
            elif not transient_checking:
                self.connected_to = None
                self.lbl_conn.grid_remove()
                if hasattr(self, "_update_tray_tooltip"):
                    self._update_tray_tooltip(None)
                if not unreadable and "connecting" not in conn_low and callable(getattr(self, "refresh_coarse_isp_async", None)):
                    self.refresh_coarse_isp_async()
            effective_conn = bool(connected or (transient_checking and self.__dict__.get("connected_to")))
            if "rec_card" in self.__dict__ and (
                prev_conn != self.__dict__.get("connected_to") or was_hero_conn != effective_conn
            ):
                self.render_hero()
            if "connecting" in conn_low or "checking the connection" in conn_low:
                self.refresh_windscribe_state(delay_ms=2500)

    def toggle_firewall(self):
        """Flips the firewall in a thread; the button only reports what came back."""
        if self.worker.running:
            return
        wanted = not bool(self.__dict__.get("_firewall_on"))
        self.btn_firewall.configure(state="disabled")

        def work():
            try:
                ok, _out = self.worker.set_firewall(wanted)
            except Exception:
                ok = False
            self.post(self._firewall_done, ok, wanted)

        threading.Thread(target=work, daemon=True).start()

    def _firewall_done(self, ok, wanted):
        self.btn_firewall.configure(state="normal")
        if not ok:
            self.toast(t("firewall_failed"), "error", ms=3600)
            return
        self._firewall_on = wanted
        self.btn_firewall.configure(
            text=t("firewall_on") if wanted else t("firewall_off"),
            text_color=GOOD if wanted else TEXT_2)

    def rotate_vpn_ip(self):
        """Asks for a new IP on the current server, off the UI thread."""
        if self.worker.running:
            return
        self.btn_rotate_ip.configure(state="disabled")

        def work():
            try:
                ok, msg = self.worker.rotate_ip()
            except Exception:
                ok, msg = False, ""
            self.post(self._rotate_done, ok, msg)

        threading.Thread(target=work, daemon=True).start()

    def _rotate_done(self, ok, msg):
        self.btn_rotate_ip.configure(state="normal")
        if not ok:
            self.toast(t("rotate_ip_failed"), "error", ms=3600)
            return
        self.toast(t("rotate_ip_done"), "success", ms=3000)
        # The IP in the sidebar is now stale, so re-read it rather than guessing.
        self.after(1500, self.refresh_windscribe_state)

    # ---------------- Docker workers (probed off the UI thread) ----------------
    def on_workers_changed(self, value):
        """A new worker count is just a setting; it is read when the next run starts."""
        self.parallel_workers = clamp_workers(value)

    def probe_docker_async(self):
        """Asks docker_pool whether Docker is usable, on a thread, then paints the answer.

        `docker info` blocks for seconds when the daemon is down or the CLI is missing, and on
        startup that landed squarely on the Tk thread - a frozen window before the first paint.
        """
        if self.__dict__.get("_docker_probing"):
            return
        self._docker_probing = True

        def work():
            try:
                ok, detail = docker_pool.docker_available()
            except Exception as exc:
                ok, detail = False, str(exc)
            self.post(self._apply_docker_state, ok, detail)

        threading.Thread(target=work, daemon=True).start()

    def _apply_docker_state(self, ok, detail):
        """Runs on the Tk thread. Pins the picker to 1 when Docker cannot be used."""
        self._docker_probing = False
        self.docker_ready = bool(ok)
        seg = getattr(self, "seg_workers", None)
        lbl = getattr(self, "lbl_docker_status", None)
        if ok:
            if lbl is not None:
                lbl.configure(text=t("docker_status_ready", v=detail), text_color=GOOD)
            if seg is not None:
                seg.configure(state="normal")
            return
        # Nothing to shard across, so do not let the number imply otherwise.
        self.parallel_workers = 1
        if seg is not None:
            seg.set("1")
            seg.configure(state="disabled")
            if not getattr(seg, "_missing_tip_bound", False):
                seg._missing_tip_bound = True
                Tooltip(seg, t("docker_status_missing"))
        if lbl is not None:
            lbl.configure(text=t("docker_status_missing"), text_color=BAD)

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
        worker = self.__dict__.get("worker")
        return bool(worker and worker.running)

    def scope_locations(self):
        return _scope_ops.scope_locations(self, sys.modules[__name__])

    @staticmethod
    def servers_in(n, countries):
        return _scope_ops.servers_in(sys.modules[__name__], n, countries)

    def scope_summary(self):
        return _scope_ops.scope_summary(self, sys.modules[__name__])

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
            h_px = int(36 * self.scale) if name == "Pick" else row_h
            style.configure(f"{name}.Treeview", background=bg, fieldbackground=bg, foreground=TEXT, borderwidth=0,
                            rowheight=h_px, font=sans(10), indent=int(18 * self.scale))
            style.map(f"{name}.Treeview", background=[("selected", SELECTED)], foreground=[("selected", TEXT)])
            style.layout(f"{name}.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.configure("AS.Treeview.Heading", background=CARD, foreground=MUTED, relief="flat", borderwidth=0,
                        font=sans(9, True), padding=(8, 8))
        style.map("AS.Treeview.Heading", background=[("active", HOVER)], foreground=[("active", TEXT)])
        style.configure("Treeitem.indicator", foreground=MUTED)

        # Crisp vector-style chevrons for LocationPicker instead of clam's jagged 1990s triangle.
        try:
            imgs = self.__dict__.get("_pick_ind_imgs")
            if imgs is None:
                im_empty = tk.PhotoImage(master=self, width=14, height=14)
                im_closed = tk.PhotoImage(master=self, width=14, height=14)
                im_open = tk.PhotoImage(master=self, width=14, height=14)
                imgs = (im_empty, im_closed, im_open)
                self._pick_ind_imgs = imgs
            else:
                im_empty, im_closed, im_open = imgs
            im_closed.blank()
            im_open.blank()
            # 2px-thick 14x14 chevrons (`>` / `<` collapsed, `v` expanded).
            for d in range(4):
                x = (8 - d) if i18n.RTL else (5 + d)
                for ox in (0, 1):
                    px = max(0, min(13, x + (-ox if i18n.RTL else ox)))
                    im_closed.put(MUTED, to=(px, 3 + d))
                    im_closed.put(MUTED, to=(px, 10 - d))
            for d in range(4):
                for oy in (0, 1):
                    im_open.put(ACCENT, to=(3 + d, 5 + d + oy))
                    im_open.put(ACCENT, to=(10 - d, 5 + d + oy))
            if "Pick.indicator" not in style.element_names():
                style.element_create("Pick.indicator", "image", im_closed, ("user2", im_empty), ("user1", im_open), sticky="")
            ind_side = "right" if i18n.RTL else "left"
            txt_side = "right" if i18n.RTL else "left"
            style.layout("Pick.Treeview.Item", [
                ("Treeitem.padding", {"sticky": "nswe", "children": [
                    ("Pick.indicator", {"side": ind_side, "sticky": ""}),
                    ("Treeitem.image", {"side": txt_side, "sticky": ""}),
                    ("Treeitem.focus", {"side": txt_side, "sticky": "", "children": [
                        ("Treeitem.text", {"side": txt_side, "sticky": ""}),
                    ]}),
                ]}),
            ])
        except Exception:
            pass

    def apply_window_icon(self):
        """Apply the bundled TunnelScout icon to the window titlebar and taskbar."""
        self._icon_applied = False
        if IS_WINDOWS:
            try:
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AhMadadi.TunnelScout")
            except Exception:
                pass
            ico = _icon_path("tunnelscout.ico")
            if os.path.isfile(ico):
                try:
                    self.iconbitmap(ico)
                    self._icon_applied = True
                except Exception:
                    pass
        png = _icon_path("tunnelscout.png")
        if os.path.isfile(png):
            try:
                photo = tk.PhotoImage(master=self, file=png)
                self._icon_photo = photo
                self.wm_iconphoto(True, photo)
                self._icon_applied = True
            except Exception:
                pass

    def _sidebar_logo_path(self):
        target = round(36 * getattr(self, "scale", 1.0))
        best = min((34, 44, 52, 68), key=lambda sz: abs(sz - target))
        return _icon_path(f"logo_{best}.png")

    def draw_logo(self, parent):
        logo_path = self._sidebar_logo_path()
        if os.path.isfile(logo_path):
            try:
                box = ctk.CTkFrame(parent, width=36, height=36, corner_radius=9, fg_color=SIDEBAR, border_width=0)
                box.grid_propagate(False)
                photo = tk.PhotoImage(master=box, file=logo_path)
                self.__dict__.setdefault("_logo_photos", []).append(photo)
                lbl = tk.Label(box, image=photo, bg=SIDEBAR, bd=0, highlightthickness=0)
                lbl._photo = photo
                box._photo = photo
                lbl.place(relx=0.5, rely=0.5, anchor="center")
                return box
            except Exception:
                pass
        box = ctk.CTkFrame(parent, width=34, height=34, corner_radius=9, fg_color=ICON_BOX, border_width=1,
                           border_color=ICON_LINE)
        box.grid_propagate(False)
        s = self.scale
        size = int(22 * s)
        c = tk.Canvas(box, width=size, height=size, bg=ICON_BOX, highlightthickness=0, bd=0)
        c.place(relx=0.5, rely=0.5, anchor="center")
        cx, cy = size * 0.50, size * 0.45
        arch_stroke = max(1, round(1.5 * s))
        for r, leg_bottom, color in (
            (size * 0.40, size * 0.84, TEXT_2),
            (size * 0.24, size * 0.76, ICON_LINE),
        ):
            c.create_arc(cx - r, cy - r, cx + r, cy + r, start=0, extent=180,
                         style="arc", outline=color, width=arch_stroke)
            c.create_line(cx - r, cy, cx - r, leg_bottom, fill=color, width=arch_stroke, capstyle="round")
            c.create_line(cx + r, cy, cx + r, leg_bottom, fill=color, width=arch_stroke, capstyle="round")
        d = 1.7 * s
        dot_y = size * 0.43
        c.create_oval(cx - d, dot_y - d, cx + d, dot_y + d, fill=GOOD, outline=GOOD)
        c.create_polygon(
            size * 0.24, size * 0.87,
            size * 0.50, size * 0.57,
            size * 0.76, size * 0.87,
            size * 0.50, size * 0.74,
            fill=ACCENT, outline=ACCENT,
        )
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
        # Clickable, and the only visible affordance: a whole button for something you use
        # once a release would be clutter next to the controls that get used every day.
        ver_row = frame(head)
        ver_row.grid(row=1, column=gcol(1, 3), sticky=a_start())
        self.lbl_version = label(ver_row, t("tagline", v=APP_VERSION), 10, MUTED, cursor="hand2")
        self.lbl_version.pack(side=start())
        self._version_text = t("tagline", v=APP_VERSION)
        bind_click([self.lbl_version], self.check_updates_manual)
        Tooltip(self.lbl_version, t("check_updates_tip"))
        head_actions = frame(head)
        head_actions.grid(row=0, column=gcol(2, 3), sticky=a_end())
        self.btn_feedback = ctk.CTkButton(
            head_actions, text="💬", width=28, height=28, corner_radius=7, font=sans(12),
            fg_color="transparent", hover_color=HOVER, border_width=0,
            text_color=TEXT_2, command=self.open_feedback_dialog,
        )
        self.btn_feedback.pack(side=start(), padx=pads(0, 2))
        Tooltip(self.btn_feedback, t("feedback_tip"))
        self.btn_welcome = ctk.CTkButton(
            head_actions, text="★", width=28, height=28, corner_radius=7, font=sans(12, True),
            fg_color="transparent", hover_color=HOVER, border_width=0,
            text_color=ACCENT, command=lambda: self.open_welcome_dialog(startup=False),
        )
        self.btn_welcome.pack(side=start(), padx=pads(0, 4))
        Tooltip(self.btn_welcome, t("welcome_open_tip"))
        btn = icon_button(head_actions, "menu" if i18n.RTL else "collapse", self.toggle_sidebar, size=28,
                          fg_color="transparent", border_color=SIDEBAR)
        btn.pack(side=start())
        Tooltip(btn, t("hide_panel_tip"))
        self.build_update_bar(head)

        scroll = ctk.CTkScrollableFrame(side, fg_color="transparent", corner_radius=0,
                                        scrollbar_button_color=BORDER_2, scrollbar_button_hover_color=HOVER)
        scroll.grid(row=1, column=0, sticky="nsew", padx=pads(0, 2))
        self.sidebar_scroll = scroll
        px = 16

        # --- Profile ---
        ph = frame(scroll)
        ph.pack(fill="x", padx=px, pady=(16, 6))
        caps(ph, t("profile")).pack(side=start())
        b_ex = ctk.CTkButton(ph, text=t("share_preset"), command=self.export_profile, width=20,
                             height=20, fg_color="transparent", hover_color=HOVER,
                             text_color=ACCENT, font=sans(11))
        b_ex.pack(side=end())
        Tooltip(b_ex, t("export_profile_tip"))
        b_im = ctk.CTkButton(ph, text=t("load_preset"), command=self.import_profile, width=20,
                             height=20, fg_color="transparent", hover_color=HOVER,
                             text_color=ACCENT, font=sans(11))
        b_im.pack(side=end(), padx=pads(0, 4))
        Tooltip(b_im, t("import_profile_tip"))
        row = frame(scroll)
        row.pack(fill="x", padx=px)
        self.combo_profiles = ModernSelect(
            row, values=list(self.saved_profiles.keys()), command=self.load_profile,
            height=36, corner_radius=8, fg_color=INPUT, hover_color=HOVER,
            border_width=1, border_color=BORDER_2, text_color=TEXT,
            font=sans(12), dropdown_font=sans(12), empty_text=t("no_profiles"),
            popup_min_width=210, prefer_up=False)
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

        tests = ctk.CTkFrame(scroll, fg_color=SCOPE_BOX, corner_radius=8, border_width=1, border_color=SCOPE_LINE)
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
        self.proto_header = ph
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
        self.sw_resume = self.make_switch(scroll, t("opt_resume"), t("opt_resume_tip"),
                                         command=self.on_resume_toggle)
        self.sw_random_cities = self.make_switch(scroll, t("opt_shuffle"), t("opt_shuffle_tip"))
        self.sw_chaos = self.make_switch(scroll, t("opt_chaos"), t("opt_chaos_tip"))
        self.sw_stop_success = self.make_switch(scroll, t("opt_stop"), t("opt_stop_tip"))
        self.sw_quality_check = self.make_switch(scroll, t("opt_quality"), t("opt_quality_tip"),
                                                 command=self.on_quality_toggle)
        self.sw_tray = self.make_switch(scroll, t("opt_tray"), t("opt_tray_tip"))
        self.sw_watchdog = self.make_switch(scroll, t("opt_watchdog"), t("opt_watchdog_tip"),
                                            command=self.on_watchdog_toggle)
        self.sw_min_windscribe = self.make_switch(scroll, t("opt_min_windscribe"), t("opt_min_windscribe_tip"),
                                                 command=self.on_min_windscribe_toggle)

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

        # Tucked inside the collapsible advanced drawer so the default sidebar stays uncluttered.
        pw = frame(self.timing_frame)
        pw.pack(fill="x", padx=px, pady=(12, 0))
        lbl_pw = label(pw, t("opt_parallel_workers"), 11, TEXT_2)
        lbl_pw.pack(side=start(), pady=2)
        self.seg_workers = ctk.CTkSegmentedButton(
            pw, values=["1", "2", "3", "4"], command=self.on_workers_changed,
            height=24, width=112, font=sans(11), fg_color=DEEP, selected_color=SEG_SELECTED,
            selected_hover_color=SEG_HOVER, unselected_color=DEEP,
            unselected_hover_color=HOVER, text_color=TEXT, corner_radius=8)
        self.seg_workers.set("1")
        self.seg_workers.pack(side=end())
        Tooltip(lbl_pw, t("opt_parallel_tip"))

        self.lbl_docker_status = label(self.timing_frame, "", 10, BAD)
        self.lbl_docker_status.pack(anchor=a_start(), padx=px, pady=(2, 0))
        frame(scroll, height=16).pack()

        # --- Language + CLI status ---
        lang_row = frame(side)
        lang_row.grid(row=2, column=0, sticky="ew", padx=16, pady=(8, 0))
        codes = list(i18n.LANGUAGES)
        names = [i18n.LANGUAGES[c] for c in (codes[::-1] if i18n.RTL else codes)]
        self.seg_lang = ctk.CTkSegmentedButton(
            lang_row, values=names, command=self.change_language, height=30, font=sans(12),
            fg_color=DEEP, selected_color=SEG_SELECTED, selected_hover_color=SEG_HOVER, unselected_color=DEEP,
            unselected_hover_color=HOVER, text_color=TEXT, corner_radius=8)
        self.seg_lang.set(i18n.LANGUAGES[i18n.LANG])
        self.seg_lang.pack(fill="x")

        # Theme sits next to the language as a compact single-line bar with a live swatch dot and
        # RTL-safe packing, saving vertical space so Windscribe status and IP/Data stay visible.
        theme_row = frame(side)
        theme_row.configure(fg_color=DEEP, border_width=1, border_color=BORDER_2,
                            corner_radius=8, height=34)
        theme_row.grid(row=3, column=0, sticky="ew", padx=16, pady=(6, 0))
        theme_row.pack_propagate(False)
        swatches = {
            t("theme_" + n): (
                _theme.THEMES[n]["BG"] if n != "light" else "#FFFFFF",
                _theme.THEMES[n]["WARN"] if n == "high_contrast" else (
                    _theme.THEMES[n]["MUTED"] if n == "light" else _theme.THEMES[n]["ACCENT"]
                ),
            )
            for n in _theme.THEME_ORDER
        }
        cur_fill, cur_ring = swatches[t("theme_" + self.theme)]
        ctk.CTkFrame(theme_row, width=12, height=12, corner_radius=6, border_width=2,
                     fg_color=cur_fill, border_color=cur_ring).pack(side=start(), padx=pads(10, 6))
        label(theme_row, t("opt_theme"), 11, TEXT_2).pack(side=start(), padx=pads(0, 6))
        self.theme_menu = ModernSelect(
            theme_row, values=[t("theme_" + n) for n in _theme.THEME_ORDER],
            command=self.change_theme, width=124, height=26, corner_radius=6,
            fg_color=INPUT, hover_color=SEG_HOVER, border_width=0, text_color=TEXT,
            font=sans(11), dropdown_font=sans(12), swatches=swatches,
            popup_min_width=176, prefer_up=True)
        self.theme_menu.set(t("theme_" + self.theme))
        self.theme_menu.pack(side=end(), padx=pads(0, 4), pady=3)

        self.cli_pill = ctk.CTkFrame(side, corner_radius=10, border_width=1, height=34)
        self.cli_pill.grid(row=4, column=0, sticky="ew", padx=16, pady=(6, 8))
        self.cli_dot = ctk.CTkLabel(self.cli_pill, text="●", font=sans(10))
        self.cli_dot.pack(side=start(), padx=pads(12, 6), pady=6)
        self.cli_text = label(self.cli_pill, "", 12)
        self.cli_text.pack(side=start(), pady=6)
        bind_click([self.cli_pill, self.cli_dot, self.cli_text], self.focus_cli_entry)

        # --- Windscribe control: firewall, IP rotation, and the two readings that answer
        # "is this actually working". Compact and packed, so the sidebar layout is unchanged. ---
        ctl = frame(side)
        ctl.grid(row=5, column=0, sticky="ew", padx=16, pady=(0, 5))
        self.btn_firewall = ctk.CTkButton(
            ctl, text=t("firewall_off"), height=28, corner_radius=8, font=sans(12),
            fg_color=DEEP, hover_color=HOVER, border_width=1, border_color=BORDER_2,
            text_color=TEXT_2, command=self.toggle_firewall)
        self.btn_firewall.pack(side=start(), fill="x", expand=True)
        Tooltip(self.btn_firewall, t("firewall_tip"))
        self.btn_rotate_ip = ctk.CTkButton(
            ctl, text=t("rotate_ip"), height=28, corner_radius=8, font=sans(12), width=84,
            fg_color=DEEP, hover_color=HOVER, border_width=1, border_color=BORDER_2,
            text_color=TEXT_2, command=self.rotate_vpn_ip)
        self.btn_rotate_ip.pack(side=end(), padx=pads(6, 0))
        Tooltip(self.btn_rotate_ip, t("rotate_ip_tip"))
        self.btn_rotate_ip.configure(state="disabled")

        self.lbl_ws_state = label(side, "", 11, MUTED)
        self.lbl_ws_state.grid(row=6, column=0, sticky=a_start(), padx=18, pady=(0, 8))
        self._bind_linux_scroll(self.sidebar_scroll, self.sidebar_scroll)

    def _bind_linux_scroll(self, widget, scrollable):
        """Enable mouse-wheel scrolling on X11 Linux where CTkScrollableFrame misses Button-4/5."""
        if not IS_LINUX:
            return
        canvas = getattr(scrollable, "_parent_canvas", None)
        if canvas is None:
            return

        def _up(_e):
            canvas.yview_scroll(-3, "units")

        def _down(_e):
            canvas.yview_scroll(3, "units")

        stack = [canvas, widget]
        while stack:
            w = stack.pop()
            try:
                w.bind("<Button-4>", _up, add="+")
                w.bind("<Button-5>", _down, add="+")
                stack.extend(w.winfo_children())
            except Exception:
                pass


    def build_rail(self):
        rail = ctk.CTkFrame(self, fg_color=SIDEBAR, corner_radius=0, width=64)
        rail.grid(row=0, column=gcol(0, 2), sticky="nsew")
        rail.grid_propagate(False)
        self.edge_line(rail)
        self.rail = rail
        inner = frame(rail)
        inner.pack(fill="y", expand=True, pady=18)
        self.draw_logo(inner).pack(pady=(0, 18))
        self.rail_buttons = {}
        for name, tip, cmd in (("menu", t("show_panel_tip"), lambda: self.toggle_sidebar()),
                               ("globe", t("locations_tip"), lambda: self.open_location_picker()),
                               ("list", t("protocols"), lambda: self.open_sidebar_section("protocols")),
                               ("sliders", t("ping_timing"), lambda: self.open_sidebar_section("timing"))):
            b = icon_button(inner, name, cmd, size=44, icon_size=16, fg_color="transparent", border_color=SIDEBAR,
                            text_color=TEXT_2)
            b.pack(pady=3)
            Tooltip(b, tip)
            self.rail_buttons[name] = b
        self.rail_dot = ctk.CTkLabel(rail, text="●", font=sans(12), cursor="hand2")
        self.rail_dot.pack(side="bottom", pady=(2, 14))
        bind_click([self.rail_dot], lambda: (self.open_sidebar_section(), self.focus_cli_entry()))
        self.btn_rail_feedback = ctk.CTkButton(
            rail, text="💬", width=44, height=34, corner_radius=8, font=sans(13),
            fg_color="transparent", hover_color=HOVER, border_width=0,
            text_color=TEXT_2, command=self.open_feedback_dialog,
        )
        self.btn_rail_feedback.pack(side="bottom", pady=(0, 4))
        Tooltip(self.btn_rail_feedback, t("feedback_tip"))
        rail.grid_remove()

    def open_sidebar_section(self, target=None):
        """Expands the sidebar drawer (if collapsed) and scrolls cleanly to a named section."""
        mapped = bool(getattr(self, "winfo_ismapped", lambda: False)())
        if mapped:
            self._set_redraw(False)
        try:
            if not self.sidebar_open:
                self.toggle_sidebar()
            if target == "timing":
                self.toggle_timing(True)
                self.update_idletasks()
                canvas = getattr(getattr(self, "sidebar_scroll", None), "_parent_canvas", None)
                if canvas is not None:
                    canvas.yview_moveto(1.0)
            elif target == "protocols":
                self.update_idletasks()
                canvas = getattr(getattr(self, "sidebar_scroll", None), "_parent_canvas", None)
                widget = getattr(self, "proto_header", None)
                if canvas is not None and widget is not None:
                    bbox = canvas.bbox("all")
                    total = max(1, bbox[3] - bbox[1]) if bbox else 1
                    canvas.yview_moveto(min(1.0, max(0, widget.winfo_y() - 10) / total))
            if mapped:
                self.update_idletasks()
        finally:
            if mapped:
                self._set_redraw(True)

    def make_switch(self, parent, text, tip=None, command=None):
        row = frame(parent)
        row.pack(fill="x", padx=16, pady=2)
        lbl = label(row, text, 12, TEXT_2)
        lbl.pack(side=start(), pady=4)
        sw = ctk.CTkSwitch(row, text="", width=40, switch_width=36, switch_height=20, progress_color=ACCENT,
                           button_color=TEXT, button_hover_color="#FFFFFF", fg_color=BORDER_2)
        sw.pack(side=end())
        # The caption is a separate label, so greying the switch left it at full brightness.
        # The run lock dims this one, which is the part the user actually reads.
        sw.caption = lbl
        if command is None:
            bind_click([lbl], sw.toggle)
        else:
            # ONE binding, not two: bind_click adds, so binding sw.toggle as well made a single
            # click on the label toggle twice and land back where it started (0 -> 0).
            sw.configure(command=command)
            _inner_toggle = sw.toggle

            def _toggle_and_notify(*a, **k):
                _inner_toggle(*a, **k)
                command()
            bind_click([lbl], _toggle_and_notify)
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

    def build_update_bar(self, parent):
        """Compact update pill tucked under the logo/version in the sidebar header.

        Collapsed by default so normal runs spend zero space; expands right beneath the
        version label when an update is downloading, failed, or ready to restart.
        """
        bar = frame(parent)
        bar.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        bar.grid_columnconfigure(0, weight=1)
        self.update_bar = bar
        self.btn_update = ctk.CTkButton(
            bar, text="", command=self.on_update_pill,
            corner_radius=13, height=26, width=150, fg_color=UPDATE_BG, hover_color=UPDATE_HOVER,
            text_color=UPDATE_TEXT, font=sans(11, True))
        self.btn_update.grid(row=0, column=0, sticky=a_start())
        bar.grid_remove()

    def show_update_pill(self, text, state="ready"):
        """Puts the pill up with a label. `state` only decides what a click does."""
        self._update_pill_state = state
        try:
            self.btn_update.configure(text=text, width=max(150, self.text_width(text, sans(11, True)) + 28))
            self.update_bar.grid()
        except (tk.TclError, AttributeError):
            pass        # a stub app without the widgets

    def hide_update_pill(self):
        self._update_pill_state = None
        try:
            self.update_bar.grid_remove()
        except (tk.TclError, AttributeError):
            pass

    def on_update_pill(self):
        """One button, and it always does the next step rather than explaining itself."""
        state = self.__dict__.get("_update_pill_state")
        if state == "ready":
            self.restart_to_update()
        elif state == "release":
            open_release_page()
        elif state == "downloading":
            # Nothing to do: a download is already in flight, and starting a second one would
            # either be ignored or duplicate 14 MB of traffic. The pill says so itself.
            return
        else:
            self.download_update(quiet=False)      # a retry the user asked for

    def build_header(self, parent):
        h = frame(parent)
        h.grid(row=0, column=0, sticky="ew")
        self.header_frame = h
        n = 6
        h.grid_columnconfigure(gcol(0, n), weight=1, minsize=185)
        left = frame(h)
        left.grid(row=0, column=gcol(0, n), sticky=a_start())
        self.header_left = left
        tr = frame(left)
        tr.pack(anchor=a_start())
        self.lbl_title = label(tr, t("ready"), 20, bold=True)
        self.lbl_title.pack(side=start())
        self.lbl_badge = ctk.CTkLabel(tr, text="", font=sans(11), corner_radius=10, height=22)
        self.lbl_sub = label(left, "", 12, MUTED)
        self.lbl_sub.pack(anchor=a_start())

        self.lbl_conn = ctk.CTkLabel(h, text="", font=sans(11), fg_color=GOOD_SOFT, text_color=GOOD_TEXT,
                                     corner_radius=14, height=30)
        self.lbl_conn.grid(row=0, column=gcol(1, n), padx=pads(6, 0))
        self.lbl_conn.grid_remove()

        def width_for(*keys, minimum=94, font=sans(12)):
            return max([minimum] + [self.text_width(t(k), font) + 28 for k in keys])

        self.btn_export = ghost_button(h, t("export_csv"), self.export_csv, width=width_for("export_csv"),
                                       height=40, corner_radius=9)
        self.btn_export.grid(row=0, column=gcol(2, n), padx=pads(8, 0))
        Tooltip(self.btn_export, t("export_tip"))
        self.btn_disconnect = ghost_button(h, t("disconnect"), self.disconnect_vpn, width=width_for("disconnect"),
                                           height=40, corner_radius=9)
        self.btn_disconnect.grid(row=0, column=gcol(3, n), padx=pads(6, 0))
        Tooltip(self.btn_disconnect, t("disconnect_tip"))
        main_width = max(154, self.text_width(t("start_n", n="0,000"), sans(13, True)) + 28)
        self.btn_start = primary_button(h, t("start"), self.start_job, width=main_width, height=40)
        self.btn_start.grid(row=0, column=gcol(4, n), padx=pads(6, 0))
        Tooltip(self.btn_start, t("start_tip"))
        self.btn_stop = ctk.CTkButton(h, text=t("stop"), command=self.stop_job, width=main_width, height=40,
                                      corner_radius=9, fg_color=BAD_SOFT, hover_color=BAD_HOVER, border_width=1,
                                      border_color=BAD_LINE, text_color=BAD_TEXT, text_color_disabled="#8A5A5A",
                                      font=sans(13, True))
        self.btn_stop.grid(row=0, column=gcol(4, n), padx=pads(6, 0))
        self.btn_stop.grid_remove()
        # Green, not ghost: Quick Find is the action a non-technical user should reach for, and a
        # ghost button at the end of the row reads as the least important thing in the header.
        self.btn_quick = ctk.CTkButton(h, text=t("quick_find"), command=self.start_quick_find,
                                       width=width_for("quick_find", minimum=106), height=40,
                                       corner_radius=9, fg_color=GOOD_SOFT, hover_color=GOOD_HOVER,
                                       border_width=1, border_color=GOOD, text_color=GOOD_TEXT,
                                       font=sans(13, True))
        self.btn_quick.grid(row=0, column=gcol(5, n), padx=pads(6, 0))
        Tooltip(self.btn_quick, t("quick_find_tip"))
        h.bind("<Configure>", lambda _e: self._layout_header(), add="+")

    def _layout_header(self):
        """Moves the Connected pill to a second header row on narrow windows so Quick Find never clips."""
        h = self.__dict__.get("header_frame")
        conn = self.__dict__.get("lbl_conn")
        if h is None or conn is None or not self.__dict__.get("connected_to"):
            return
        try:
            hw = h.winfo_width()
            if hw < 120:
                return
            btns_w = sum(
                w.winfo_reqwidth() + 10
                for k in ("btn_export", "btn_disconnect", "btn_start", "btn_quick")
                if (w := self.__dict__.get(k)) is not None
            )
            left_w = max(self.header_left.winfo_reqwidth(), 195)
            conn_w = conn.winfo_reqwidth() + 18
            wrap = hw < (left_w + conn_w + btns_w + 48)
            target_row = 1 if wrap else 0
            cur_row = int(conn.grid_info().get("row", 0))
            if cur_row == target_row and conn.winfo_manager() == "grid":
                return
            if wrap:
                conn.grid(row=1, column=0, columnspan=6, sticky=a_start(), padx=0, pady=(6, 0))
            else:
                conn.grid(row=0, column=gcol(1, 6), columnspan=1, sticky="", padx=pads(6, 0), pady=0)
        except tk.TclError:
            pass

    def build_live_card(self, parent):
        c = card(parent)
        c.grid_columnconfigure(0, weight=1)
        top = frame(c)
        pad_corner_live = max(14, int(round(12 * getattr(self, "scale", 1.0))) + 2)
        top.grid(row=0, column=0, sticky="ew", padx=pad_corner_live, pady=(8, 0))
        top.grid_columnconfigure(0, weight=1)
        self.live_top = top
        self.live_canvas = tk.Canvas(top, bg=CARD, height=96, bd=0, highlightthickness=0)
        self.live_canvas.grid(row=0, column=0, sticky="ew")
        if hasattr(top, "_canvas"):
            tk.Misc.lift(self.live_canvas, top._canvas)
        self.live_canvas.bind("<Configure>", lambda _e: self._redraw_live_top(), add="+")

        self._live_state = {
            "caption": ("", MUTED),
            "target": "",
            "sub": "",
            "route": "",
            "route_visible": False,
            "ping": ("–", TEXT),
            "ping_detail": " ",
            "flag_wide": None,
            "flag_small": None,
        }
        app_ref = self

        class _LiveProxy:
            def __init__(self, key, is_pair=False, pack_tracks=False):
                self._key = key
                self._is_pair = is_pair
                self._pack_tracks = pack_tracks

            def configure(self, **kw):
                st = app_ref._live_state
                if self._is_pair:
                    txt, col = st[self._key]
                    st[self._key] = (kw.get("text", txt), kw.get("text_color", col))
                elif "image" in kw:
                    st[self._key] = kw["image"]
                elif "text" in kw:
                    st[self._key] = kw["text"]
                app_ref._redraw_live_top()

            def pack(self, *_a, **_kw):
                if self._pack_tracks:
                    app_ref._live_state["route_visible"] = True
                    app_ref._redraw_live_top()

            def pack_forget(self):
                if self._pack_tracks:
                    app_ref._live_state["route_visible"] = False
                    app_ref._redraw_live_top()

            def cget(self, opt):
                st = app_ref._live_state
                if self._is_pair:
                    val = st[self._key]
                    return val[0] if opt == "text" else (val[1] if opt == "text_color" else "")
                if opt == "image":
                    return st.get(self._key) or ""
                if opt == "text":
                    return st.get(self._key, "")
                return ""

            def winfo_manager(self):
                return "canvas" if app_ref._live_state.get(self._key) is not None else ""

        self.lbl_target_flag_bg = _LiveProxy("flag_wide")
        self.lbl_target_flag = _LiveProxy("flag_small")
        self.lbl_caption = _LiveProxy("caption", is_pair=True)
        self.lbl_target = _LiveProxy("target")
        self.lbl_target_sub = _LiveProxy("sub")
        self.lbl_route = _LiveProxy("route", pack_tracks=True)
        self.lbl_ping = _LiveProxy("ping", is_pair=True)
        self.lbl_ping_detail = _LiveProxy("ping_detail")

        steps = frame(c)
        steps.grid(row=1, column=0, sticky="ew", padx=22, pady=(16, 0))
        n_steps = len(self.PHASES)
        steps.grid_columnconfigure(tuple(range(n_steps)), weight=1, uniform="steps")
        self.live_steps_grid = steps
        self.phase_frames = []
        self.phase_widgets = []
        for i, key in enumerate(self.PHASES):
            f = frame(steps)
            f.grid(row=0, column=gcol(i, n_steps), sticky="ew", padx=pads(0 if i == 0 else 8, 0))
            bar = Bar(f, BORDER_2, BORDER_2, height=4, corner_radius=2)
            bar.pack(fill="x")
            row = frame(f)
            row.pack(fill="x", pady=(6, 0))
            name_lbl = label(row, t(key), 12, MUTED)
            name_lbl.pack(side=start())
            time_lbl = label(row, "", font=mono(11), text_color=MUTED)
            time_lbl.pack(side=end())
            self.phase_frames.append(f)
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
        c.grid_columnconfigure(gcol(0, 4), weight=1)
        c.grid_columnconfigure(gcol(1, 4), weight=0)
        c.grid_columnconfigure(gcol(2, 4), weight=0)
        c.grid_columnconfigure(gcol(3, 4), weight=0)
        c.grid_rowconfigure(0, weight=1)

        self._hero_route = None
        self._hero_connected = False
        self._hero_state = {
            "connected": False,
            "name": "",
            "country": "",
            "route": "",
            "flag_wide": None,
            "flag_small": None,
            "stats": {k: ("–", TEXT) for k in ("ping", "loss", "time", "speed")},
        }

        self.rec_canvas = tk.Canvas(c, bg=REC_BG, bd=0, highlightthickness=0, height=114)
        pad_corner_rec = max(18, int(round(16 * getattr(self, "scale", 1.0))) + 2)
        self.rec_canvas.grid(row=0, column=0, columnspan=4, sticky="nsew", padx=pad_corner_rec, pady=3)
        if hasattr(c, "_canvas"):
            # Must stay ABOVE CTkFrame's internal rounded _canvas (never tk.Misc.lower!)
            # while remaining below the Connect and Star buttons.
            tk.Misc.lift(self.rec_canvas, c._canvas)
        self.rec_canvas.bind("<Configure>", lambda _e: self._redraw_rec_hero(), add="+")

        app_ref = self

        class _HeroTextProxy:
            def __init__(self, key, default_color):
                self._key = key
                self._color = default_color

            def configure(self, **kw):
                if "text" in kw:
                    if self._key in app_ref._hero_state["stats"]:
                        val, col = app_ref._hero_state["stats"][self._key]
                        app_ref._hero_state["stats"][self._key] = (
                            kw["text"], kw.get("text_color", col),
                        )
                    else:
                        app_ref._hero_state[self._key] = kw["text"]
                elif "text_color" in kw and self._key in app_ref._hero_state["stats"]:
                    val, _ = app_ref._hero_state["stats"][self._key]
                    app_ref._hero_state["stats"][self._key] = (val, kw["text_color"])
                app_ref._redraw_rec_hero()

            def cget(self, opt):
                if opt == "text":
                    if self._key in app_ref._hero_state["stats"]:
                        return app_ref._hero_state["stats"][self._key][0]
                    return app_ref._hero_state.get(self._key, "")
                if opt == "text_color":
                    if self._key in app_ref._hero_state["stats"]:
                        return app_ref._hero_state["stats"][self._key][1]
                    return self._color
                return ""

        class _HeroImageProxy:
            def __init__(self, field):
                self._field = field

            def configure(self, **kw):
                if "image" in kw:
                    app_ref._hero_state[self._field] = kw["image"]
                    app_ref._redraw_rec_hero()

            def cget(self, opt):
                if opt == "image":
                    return app_ref._hero_state.get(self._field) or ""
                return ""

            def winfo_manager(self):
                return "canvas" if app_ref._hero_state.get(self._field) is not None else ""

        self.lbl_rec_name = _HeroTextProxy("name", TEXT)
        self.lbl_rec_country = _HeroTextProxy("country", TEXT_2)
        self.lbl_rec_route = _HeroTextProxy("route", CHIP_TEXT)
        self.lbl_rec_flag = _HeroImageProxy("flag_small")
        self.lbl_rec_flag_bg = _HeroImageProxy("flag_wide")
        self.rec_stats = {
            k: _HeroTextProxy(k, TEXT) for k in ("ping", "loss", "time", "speed")
        }

        btn_w = max(
            112,
            self.text_width(t("connect_btn"), sans(12, True)) + 28,
            self.text_width(t("disconnect"), sans(12, True)) + 28,
        )
        self.btn_rec_connect = primary_button(
            c, t("connect_btn"), self._on_hero_primary_action, width=btn_w, height=44
        )
        self.btn_rec_connect.grid(row=0, column=gcol(2, 4), padx=pads(0, 8), pady=35)
        self.btn_rec_star = ctk.CTkButton(
            c, text=t("star_btn"),
            command=lambda: self.toggle_favourite(self.__dict__.get("_hero_route") or self.best_result()),
            height=44, width=max(122, self.text_width(t("starred_btn"), sans(12, True)) + 28),
            corner_radius=9, border_width=1, font=sans(12, True),
        )
        self.btn_rec_star.grid(row=0, column=gcol(3, 4), padx=pads(0, 16), pady=35)
        self.btn_rec_connect.bind("<Configure>", lambda _e: self._redraw_rec_hero(), add="+")
        tk.Misc.lift(self.btn_rec_connect)
        tk.Misc.lift(self.btn_rec_star)
        self.style_star_button(False)
        return c

    def _on_hero_primary_action(self):
        if self.__dict__.get("_hero_connected"):
            self.disconnect_vpn()
        else:
            self.connect_result(self.__dict__.get("_hero_route") or self.best_result())

    def set_hero_mode(self, connected):
        """Switches Hero card between Windscribe-style blue connected mode and best-route mode."""
        connected = bool(connected)
        self._hero_connected = connected
        if "_hero_state" in self.__dict__:
            self._hero_state["connected"] = connected
        bg = CONN_BG if connected else REC_BG
        border = CONN_LINE if connected else REC_LINE
        if "rec_card" in self.__dict__:
            try:
                self.rec_card.configure(fg_color=bg, border_color=border)
            except (tk.TclError, AttributeError):
                pass
        if "btn_rec_connect" in self.__dict__:
            try:
                if connected:
                    self.btn_rec_connect.configure(
                        text=t("disconnect"),
                        fg_color=ACCENT_SOFT, hover_color=HOVER, bg_color=bg,
                        border_width=1, border_color=CONN_LINE, text_color=TEXT,
                    )
                else:
                    self.btn_rec_connect.configure(
                        text=t("connect_btn"),
                        fg_color=ACCENT, hover_color=ACCENT_HOVER, bg_color=bg,
                        border_width=0, text_color=ON_ACCENT,
                    )
            except (tk.TclError, AttributeError):
                pass
        if "btn_rec_star" in self.__dict__:
            try:
                self.btn_rec_star.configure(bg_color=bg)
            except (tk.TclError, AttributeError):
                pass
        self._redraw_rec_hero()

    def _redraw_live_top(self):
        """Paints the live test/connect header canvas seamlessly over the wide background flag."""
        canvas = self.__dict__.get("live_canvas")
        st = self.__dict__.get("_live_state")
        if canvas is None or st is None:
            return
        try:
            w = canvas.winfo_width()
            h = canvas.winfo_height()
        except tk.TclError:
            return
        if w < 100:
            w = 900
        if h < 60:
            h = 98
        try:
            canvas.configure(bg=CARD)
            canvas.delete("all")
        except tk.TclError:
            return

        rtl = bool(i18n.RTL)
        wide = st.get("flag_wide")
        if wide is not None:
            try:
                if rtl:
                    # Anchor it to the panel edge, not 150 px past it: the image already fades to
                    # nothing on both sides, so the RTL layout is the LTR one mirrored instead of
                    # a flag clipped by the card boundary.
                    canvas.create_image(w, h // 2, image=wide, anchor="e")
                else:
                    canvas.create_image(0, h // 2, image=wide, anchor="w")
            except tk.TclError:
                pass

        pad_x = 12
        anchor = "e" if rtl else "w"
        x_start = (w - pad_x) if rtl else pad_x
        cap_txt, cap_col = st["caption"]
        canvas.create_text(x_start, 16, text=vis(cap_txt), anchor=anchor, fill=cap_col, font=sans(10, True))
        canvas.create_text(x_start, 46, text=vis(st.get("target", "")), anchor=anchor, fill=TEXT, font=sans(22, True))

        sub_y = 78
        cur_x = x_start
        badge = st.get("flag_small")
        if badge is not None:
            try:
                img_id = canvas.create_image(cur_x, sub_y, image=badge, anchor=anchor)
                bx1, _, bx2, _ = canvas.bbox(img_id) or (cur_x, 0, cur_x + 20, 0)
                cur_x = (bx1 - 8) if rtl else (bx2 + 8)
            except tk.TclError:
                pass
        sub_txt = vis(st.get("sub", ""))
        if sub_txt:
            st_id = canvas.create_text(cur_x, sub_y, text=sub_txt, anchor=anchor, fill=TEXT_2, font=sans(12))
            sx1, _, sx2, _ = canvas.bbox(st_id) or (cur_x, 0, cur_x + 60, 0)
            cur_x = (sx1 - 10) if rtl else (sx2 + 10)
        route_txt = (st.get("route") or "").strip()
        if st.get("route_visible") and route_txt:
            pt_id = canvas.create_text(0, -200, text=f" {route_txt} ", anchor="center", fill=CHIP_TEXT, font=mono(11))
            tx1, ty1, tx2, ty2 = canvas.bbox(pt_id) or (0, 0, 70, 16)
            rw, rh = (tx2 - tx1) + 12, max(22, (ty2 - ty1) + 6)
            px0, px1 = (cur_x - rw, cur_x) if rtl else (cur_x, cur_x + rw)
            rect_id = canvas.create_rectangle(px0, sub_y - rh // 2, px1, sub_y + rh // 2, fill=CHIP, outline="")
            canvas.coords(pt_id, (px0 + px1) // 2, sub_y)
            canvas.tag_raise(pt_id, rect_id)

        ping_txt, ping_col = st["ping"]
        rx = pad_x if rtl else (w - pad_x)
        ms_id = canvas.create_text(rx, 46, text=t("ms"), anchor="e", fill=MUTED, font=sans(13))
        mx1, _, mx2, _ = canvas.bbox(ms_id) or (rx - 24, 0, rx, 0)
        pv_x = (mx1 - 6)
        if rtl:
            # In RTL, ping sits at the left end while number+ms still reads left-to-right.
            pv_id = canvas.create_text(pad_x, 38, text=ping_txt, anchor="w", fill=ping_col, font=mono(36, True))
            px1, _, px2, _ = canvas.bbox(pv_id) or (pad_x, 0, pad_x + 40, 0)
            canvas.coords(ms_id, px2 + 6, 48)
            canvas.itemconfigure(ms_id, anchor="w")
        else:
            canvas.create_text(pv_x, 38, text=ping_txt, anchor="e", fill=ping_col, font=mono(36, True))
        det_txt = (st.get("ping_detail") or "").strip()
        if det_txt:
            canvas.create_text(rx, 78, text=det_txt, anchor="w" if rtl else "e", fill=MUTED, font=mono(11))

    @staticmethod
    def _paint_top_aura(canvas, w, span_h, top_hex, base_hex, strength, rtl=False):
        """Paints a band-free horizontal glow from the start edge into *base_hex*."""
        if span_h <= 4 or strength <= 0:
            return
        try:
            r1, g1, b1 = int(top_hex[1:3], 16), int(top_hex[3:5], 16), int(top_hex[5:7], 16)
            r0, g0, b0 = int(base_hex[1:3], 16), int(base_hex[3:5], 16), int(base_hex[5:7], 16)
        except (ValueError, IndexError, TypeError):
            return
        # Soften intensity on light cards so blue/pink borders never darken into visible stripes.
        if (0.299 * r0 + 0.587 * g0 + 0.114 * b0) > 128:
            strength *= 0.45
        steps = 64
        glow_w = max(80, int(w * 0.78))
        for ix in range(steps):
            dx0 = (glow_w * ix) // steps
            dx1 = (glow_w * (ix + 1)) // steps
            if dx1 <= dx0:
                continue
            th = 1.0 - (ix / steps)
            eased = (th * th) * strength
            col = (
                f"#{int(round(r0 + (r1 - r0) * eased)):02X}"
                f"{int(round(g0 + (g1 - g0) * eased)):02X}"
                f"{int(round(b0 + (b1 - b0) * eased)):02X}"
            )
            x0, x1 = (w - dx1, w - dx0) if rtl else (dx0, dx1)
            canvas.create_rectangle(x0, 0, x1, span_h, fill=col, outline="")

    def _redraw_rec_hero(self):
        """Paints the Hero background flag, Windscribe connected accent, title, and stats cleanly."""
        canvas = self.__dict__.get("rec_canvas")
        state = self.__dict__.get("_hero_state")
        if canvas is None or state is None:
            return
        try:
            w = canvas.winfo_width()
            h = canvas.winfo_height()
        except tk.TclError:
            return
        if w < 100:
            w = 900
        if h < 80:
            h = 118

        connected = bool(state.get("connected"))
        bg = CONN_BG if connected else REC_BG
        try:
            canvas.configure(bg=bg)
            canvas.delete("all")
        except tk.TclError:
            return
        rtl = bool(i18n.RTL)
        if connected:
            self._paint_top_aura(canvas, w, h, CONN_LINE, CONN_BG, 0.24, rtl=rtl)
        else:
            self._paint_top_aura(canvas, w, h, REC_LINE, REC_BG, 0.12, rtl=rtl)
        if connected:
            # Windscribe-inspired blue glow bar and subtle header highlight when connected.
            bar_x0, bar_x1 = (w - 4, w) if rtl else (0, 4)
            canvas.create_rectangle(bar_x0, 10, bar_x1, h - 10, fill=CONN_LINE, outline="")

        wide = state.get("flag_wide")
        if wide is not None:
            try:
                if rtl:
                    # Anchor it to the panel edge, not 150 px past it: the image already fades to
                    # nothing on both sides, so the RTL layout is the LTR one mirrored instead of
                    # a flag clipped by the card boundary.
                    canvas.create_image(w, h // 2, image=wide, anchor="e")
                else:
                    canvas.create_image(0, h // 2, image=wide, anchor="w")
            except tk.TclError:
                pass

        pad_x = 10
        anchor = "e" if rtl else "w"
        x_start = (w - pad_x) if rtl else pad_x
        cap_key = "connected_route_caption" if connected else "best_route_caption"
        cap_color = GOOD if connected else ACCENT
        cap_id = canvas.create_text(
            x_start, 18, text=vis(t(cap_key).upper()), anchor=anchor,
            fill=cap_color, font=sans(10, True),
        )
        name_raw = state.get("name", "")
        name_id = canvas.create_text(
            x_start, 50, text=vis(name_raw), anchor=anchor,
            fill=TEXT, font=sans(22, True),
        )

        # Inline mini flag + country + route chip on the bottom sub-line (exact bbox spacing).
        sub_y = 92
        cur_x = x_start
        sub_items = [cap_id]
        badge = state.get("flag_small")
        if badge is not None:
            try:
                img_id = canvas.create_image(cur_x, sub_y, image=badge, anchor=anchor)
                bx1, _, bx2, _ = canvas.bbox(img_id) or (cur_x, 0, cur_x + 20, 0)
                cur_x = (bx1 - 8) if rtl else (bx2 + 8)
                sub_items.append(img_id)
            except tk.TclError:
                pass
        country_txt = vis(state.get("country", ""))
        if country_txt:
            ct_id = canvas.create_text(cur_x, sub_y, text=country_txt, anchor=anchor, fill=TEXT_2, font=sans(12))
            cx1, _, cx2, _ = canvas.bbox(ct_id) or (cur_x, 0, cur_x + 60, 0)
            cur_x = (cx1 - 10) if rtl else (cx2 + 10)
            sub_items.append(ct_id)
        route_txt = (state.get("route") or "").strip()
        if route_txt:
            pill_txt = f" {route_txt} "
            pt_id = canvas.create_text(0, -200, text=pill_txt, anchor="center", fill=CHIP_TEXT, font=mono(11))
            tx1, ty1, tx2, ty2 = canvas.bbox(pt_id) or (0, 0, 70, 16)
            rw = (tx2 - tx1) + 12
            rh = max(22, (ty2 - ty1) + 6)
            px0, px1 = (cur_x - rw, cur_x) if rtl else (cur_x, cur_x + rw)
            rect_id = canvas.create_rectangle(px0, sub_y - rh // 2, px1, sub_y + rh // 2, fill=CHIP, outline="")
            canvas.coords(pt_id, (px0 + px1) // 2, sub_y)
            canvas.tag_raise(pt_id, rect_id)
            sub_items.append(rect_id)

        def _edge_of(item_ids):
            boxes = [canvas.bbox(i) for i in item_ids]
            boxes = [b for b in boxes if b]
            if not boxes:
                return x_start
            return min(b[0] for b in boxes) if rtl else max(b[2] for b in boxes)

        sub_edge = _edge_of(sub_items)
        full_info_edge = _edge_of(sub_items + [name_id])

        # Determine exact laid-out button boundary so telemetry stats never collide with buttons.
        reserve = int(280 * getattr(self, "scale", 1.0))
        if rtl:
            stats_bound = reserve
            if "btn_rec_connect" in self.__dict__:
                try:
                    bw = self.btn_rec_connect.winfo_width()
                    bx = self.btn_rec_connect.winfo_x()
                    if bw > 20 and w - (bx + bw) < w - 100:
                        stats_bound = max(18, (bx + bw) - canvas.winfo_x() + 20)
                except tk.TclError:
                    pass
        else:
            stats_bound = max(440, w - reserve)
            if "btn_rec_connect" in self.__dict__:
                try:
                    bx = self.btn_rec_connect.winfo_x()
                    bw = self.btn_rec_connect.winfo_width()
                    if bw > 20 and bx > 100:
                        stats_bound = min(w - 18, (bx - canvas.winfo_x()) - 20)
                except tk.TclError:
                    pass

        sw_q = self.__dict__.get("sw_quality_check")
        show_speed = bool(sw_q.get()) if sw_q is not None else True
        cols = [("ping", "ping"), ("loss", "loss"), ("time", "connect_time")]
        if show_speed:
            cols.append(("speed", "col_speed"))
        chosen = None
        for val_sz, lbl_sz, gap in ((18, 11, 22), (16, 10, 16), (14, 10, 12), (12, 9, 8)):
            measured = []
            for key, title_key in cols:
                lbl_txt = vis(t(title_key))
                val_txt, val_col = state["stats"].get(key, ("–", TEXT))
                lid = canvas.create_text(0, -200, text=lbl_txt, anchor="w", fill=MUTED, font=sans(lbl_sz))
                vid = canvas.create_text(0, -240, text=val_txt, anchor="w", fill=val_col, font=mono(val_sz, True))
                lb = canvas.bbox(lid) or (0, 0, 36, 14)
                vb = canvas.bbox(vid) or (0, 0, 54, 20)
                measured.append((lid, vid, max(lb[2] - lb[0], vb[2] - vb[0])))
            total_w = sum(cw for _, _, cw in measured) + gap * (len(measured) - 1)
            room = (sub_edge - 16 - stats_bound) if rtl else (stats_bound - (full_info_edge + 16))
            if total_w <= room:
                chosen = (measured, gap, total_w)
                break
            for lid, vid, _ in measured:
                canvas.delete(lid)
                canvas.delete(vid)

        if chosen is None:
            # Narrow window / extra-long route name fallback: keep stats clear of buttons and trim title cleanly.
            val_sz, lbl_sz, gap = (12, 9, 6)
            measured = []
            for key, title_key in cols:
                lbl_txt = vis(t(title_key))
                val_txt, val_col = state["stats"].get(key, ("–", TEXT))
                lid = canvas.create_text(0, -200, text=lbl_txt, anchor="w", fill=MUTED, font=sans(lbl_sz))
                vid = canvas.create_text(0, -240, text=val_txt, anchor="w", fill=val_col, font=mono(val_sz, True))
                lb = canvas.bbox(lid) or (0, 0, 36, 14)
                vb = canvas.bbox(vid) or (0, 0, 54, 20)
                measured.append((lid, vid, max(lb[2] - lb[0], vb[2] - vb[0])))
            total_w = sum(cw for _, _, cw in measured) + gap * (len(measured) - 1)
            chosen = (measured, gap, total_w)

        measured, gap, total_stats_w = chosen
        if rtl:
            cur = stats_bound + total_stats_w
            stats_near_edge = cur
            for lid, vid, cw in measured:
                canvas.coords(lid, cur, 38)
                canvas.coords(vid, cur, 64)
                canvas.itemconfigure(lid, anchor="e")
                canvas.itemconfigure(vid, anchor="e")
                cur -= cw + gap
            # Truncate title only if its left edge reaches stats_near_edge
            nb = canvas.bbox(name_id)
            while nb and nb[0] < stats_near_edge + 14 and len(name_raw) > 8:
                name_raw = name_raw[:-2] + "…"
                canvas.itemconfigure(name_id, text=vis(name_raw))
                nb = canvas.bbox(name_id)
        else:
            cur = stats_bound - total_stats_w
            nb = canvas.bbox(name_id)
            while nb and nb[2] > cur - 14 and len(name_raw) > 8:
                name_raw = name_raw[:-2] + "…"
                canvas.itemconfigure(name_id, text=vis(name_raw))
                nb = canvas.bbox(name_id)
            for lid, vid, cw in measured:
                canvas.coords(lid, cur, 38)
                canvas.coords(vid, cur, 64)
                cur += cw + gap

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
        c.grid_rowconfigure(3, weight=1)

        tb = frame(c, fg_color=CARD)
        self.results_tab_bar = tb
        tb.grid(row=0, column=0, sticky="ew", padx=12, pady=10)
        tb.bind("<Configure>", lambda _e: self._on_tab_bar_resize())
        tabs = [t(self.VIEW_KEYS[v]) for v in self.VIEWS]
        self.seg_view = ctk.CTkSegmentedButton(
            tb, values=tabs[::-1] if i18n.RTL else tabs, command=self.on_view_clicked, height=30, font=sans(12),
            fg_color=DEEP, selected_color=SEG_SELECTED, selected_hover_color=SEG_HOVER, unselected_color=DEEP,
            unselected_hover_color=HOVER, text_color=TEXT, corner_radius=8)
        self.seg_view.pack(side=start())
        self.results_tools = frame(c, fg_color=CARD)
        self.entry_search = entry(self.results_tools, height=30, width=90, fg_color=DEEP,
                                  placeholder_text=t("search_results"))
        self.entry_search.pack(side=start(), fill="x", expand=True)
        self.entry_search.bind("<KeyRelease>", lambda _e: self.schedule_search())
        Tooltip(self.entry_search, t("search_tip"))
        self.filter_buttons = {}
        res_req_w = 110
        for name, key in self.FILTER_KEYS.items():
            bw = self.text_width(f"{t(key)}  0000", sans(11)) + 22
            res_req_w += bw + 6
            b = ctk.CTkButton(self.results_tools, text=t(key), height=28, corner_radius=14, border_width=1,
                              width=bw, font=sans(11), hover_color=HOVER, command=lambda n=name: self.set_result_filter(n))
            b.pack(side=start(), padx=pads(6, 0))
            self.filter_buttons[name] = b

        w_copy = self.text_width(t("copy"), sans(12)) + 28
        w_clear = self.text_width(t("clear"), sans(12)) + 28
        w_sr = self.text_width(t("support_report"), sans(12)) + 28
        w_fb = self.text_width(t("feedback_btn"), sans(12)) + 28
        self.log_tools = frame(c, fg_color=CARD)
        ghost_button(self.log_tools, t("copy"), self.copy_log, width=w_copy,
                     height=30).pack(side=end())
        ghost_button(self.log_tools, t("clear"), self.clear_logs, width=w_clear,
                     height=30).pack(side=end(), padx=pads(0, 6))
        ghost_button(self.log_tools, t("support_report"), self.export_support_report,
                     width=w_sr, height=30).pack(side=start())
        ghost_button(self.log_tools, t("feedback_btn"), self.open_feedback_dialog,
                     width=w_fb, height=30).pack(side=start(), padx=pads(6, 0))

        self.best_tools = frame(c, fg_color=CARD)
        self.sw_best_country = ctk.CTkSwitch(
            self.best_tools, text=t("best_per_country"), font=sans(12), text_color=TEXT_2,
            switch_width=34, switch_height=18, width=34, progress_color=ACCENT,
            button_color=TEXT, button_hover_color="#FFFFFF", fg_color=BORDER_2,
            command=self.toggle_best_per_country)
        self.sw_best_country.pack(side=start())
        if self.best_per_country:
            self.sw_best_country.select()

        w_nf = self.text_width(t("next_faster"), sans(12)) + 30
        self.btn_next_faster = ctk.CTkButton(
            self.best_tools, text=t("next_faster"), command=self.switch_faster_route,
            width=w_nf, height=30,
            corner_radius=8, fg_color=ACCENT_SOFT, hover_color=HOVER, border_width=1,
            border_color=ACCENT_LINE, text_color=TEXT, font=sans(12, True))
        self.btn_next_faster.pack(side=start(), padx=pads(6, 0))
        Tooltip(self.btn_next_faster, t("next_faster_tip"))

        w_ts = self.text_width(t("test_starred"), sans(12)) + 28
        w_cb = self.text_width(t("connect_best"), sans(12)) + 28
        w_ex = self.text_width(t("export_starred"), sans(12)) + 26
        w_im = self.text_width(t("import_starred"), sans(12)) + 26
        self.starred_tools = frame(c, fg_color=CARD)
        ghost_button(self.starred_tools, t("test_starred"), self.test_starred_routes,
                     width=w_ts, height=30).pack(side=start())
        # Connect to the best proven starred route rather than testing the whole list: the same
        # "just get me online" job Quick Find does, aimed at what this user already trusts.
        self.btn_connect_best = ctk.CTkButton(
            self.starred_tools, text=t("connect_best"), command=self.connect_best_starred,
            width=w_cb, height=30,
            corner_radius=8, fg_color=GOOD_SOFT, hover_color=GOOD_HOVER, border_width=1,
            border_color=GOOD, text_color=GOOD_TEXT, font=sans(12, True))
        self.btn_connect_best.pack(side=start(), padx=pads(8, 0))
        Tooltip(self.btn_connect_best, t("connect_best_tip"))
        self.entry_starred_search = entry(self.starred_tools, height=30, width=90, fg_color=DEEP,
                                          placeholder_text=t("search_results"))
        self.entry_starred_search.pack(side=start(), fill="x", expand=True, padx=pads(8, 8))
        self.entry_starred_search.bind("<KeyRelease>", lambda _e: self.schedule_starred_search())
        Tooltip(self.entry_starred_search, t("search_tip"))
        ghost_button(self.starred_tools, t("export_starred"), self.export_starred,
                     width=w_ex, height=30).pack(side=end())
        ghost_button(self.starred_tools, t("import_starred"), self.import_starred,
                     width=w_im, height=30).pack(side=end(), padx=pads(0, 6))

        self._view_toolbars = {
            "Results": (self.results_tools, res_req_w),
            "Best routes": (self.best_tools, self.text_width(t("best_per_country"), sans(12)) + 52 + w_nf + 16),
            "Starred": (self.starred_tools, w_ts + w_cb + 110 + w_ex + w_im + 36),
            "Log": (self.log_tools, w_copy + w_clear + w_sr + w_fb + 34),
        }
        for _bar, _w in self._view_toolbars.values():
            _bar.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))
            _bar.grid_remove()

        divider(c).grid(row=2, column=0, sticky="ew")
        body = frame(c, fg_color=CARD)
        body.grid(row=3, column=0, sticky="nsew", padx=pads(6, 4), pady=(2, 8))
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
        for key, *_ in self.BEST_COLUMNS:
            self.best_tree.heading(self.tree_key(key), command=lambda k=key: self.on_best_sort(k))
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

        for tree, sort_fn in ((self.tree, self.on_sort), (self.best_tree, self.on_best_sort),
                              (self.starred_tree, self.on_starred_sort)):
            # Plain single/double/triple clicks on headings sort immediately on press (matching
            # Shift+Click) so rapid clicks never get swallowed by Treeview's DoubleClick binding.
            for seq in ("<Button-1>", "<Triple-Button-1>"):
                tree.bind(seq, lambda e, tr=tree, cb=sort_fn: self._on_heading_click(e, tr, cb), add="+")
            for seq in ("<Shift-Button-1>", "<Shift-Double-Button-1>", "<Shift-Triple-Button-1>"):
                tree.bind(seq, lambda e, tr=tree, cb=sort_fn: self._on_heading_click(e, tr, cb, add=True))
            tree.bind("<Double-1>", lambda e, tr=tree, cb=sort_fn: self._on_heading_click(e, tr, cb)
                      if tr.identify_region(e.x, e.y) == "heading" else self.connect_selected(tr))
            if IS_LINUX:
                # Delay posting row_menu until button release on X11 so release never fires item 0.
                tree.bind("<Button-3>", lambda _e: "break")
                tree.bind("<ButtonRelease-3>", lambda e, tr=tree: self.show_row_menu(e, tr))
            else:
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
        self.works_card = works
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
        self._layout_view_toolbar(name)

        # Draw the table being opened if something changed while it was hidden. Starred also
        # redraws on every switch: its rows carry live pings, and the tab is small.
        dirty = self.__dict__.setdefault("_dirty_views", set())
        # Only when there is something to redraw. Starred is included because its rows carry live
        # pings, and that tab is small; the other two are pure tables and are skipped when clean.
        if name in self.VIEW_RENDERERS and (name in dirty or name == "Starred"):
            getattr(self, self.VIEW_RENDERERS[name])()
            dirty.discard(name)

    def _on_tab_bar_resize(self):
        view = self.__dict__.get("view")
        if view in self.__dict__.get("_view_toolbars", ()):
            self._layout_view_toolbar(view)

    def _layout_view_toolbar(self, name=None):
        tb = self.__dict__.get("results_tab_bar")
        seg = self.__dict__.get("seg_view")
        toolbars = self.__dict__.get("_view_toolbars")
        if tb is None or seg is None or not toolbars:
            return
        name = name or self.__dict__.get("view")
        for key, (bar, _w) in toolbars.items():
            if key != name:
                bar.pack_forget()
                bar.grid_remove()
        spec = toolbars.get(name)
        if spec is None:
            return
        bar, req_w = spec
        avail = tb.winfo_width()
        if avail <= 1:
            avail = max(0, tb.master.winfo_width() - 24)
        seg_w = max(0, seg.winfo_reqwidth(), seg.winfo_width())
        want_inline = True if avail <= 1 else (avail >= seg_w + req_w + 12)
        state = (name, want_inline)
        if self.__dict__.get("_toolbar_layout_state") == state and bar.winfo_manager():
            return
        self._toolbar_layout_state = state
        if want_inline:
            bar.grid_remove()
            bar.pack(in_=tb, side=start(), fill="x", expand=True, padx=pads(10, 0))
        else:
            bar.pack_forget()
            bar.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))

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
        _window_ops.toast(self, sys.modules[__name__], msg, kind=kind, action=action, action_text=action_text, ms=ms)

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
            title, sub = t("ready"), t("ready_sub", scope=scope_title,
                                    n=num(self.pending_test_count()))
        self.lbl_title.configure(text=title)
        self.lbl_sub.configure(text=sub)
        if badge:
            self.lbl_badge.configure(text=f"  {badge[0]}  ", fg_color=badge[1], text_color=badge[2])
            self.lbl_badge.pack(side=start(), padx=pads(12, 0))
        else:
            self.lbl_badge.pack_forget()

    def country_iso(self, country):
        """Resolves a Windscribe country/region label to its 2-letter lowercase ISO code."""
        if not country:
            return ""
        key = country.strip().lower()
        for loc in self.__dict__.get("locations") or ():
            if (loc.get("country") or "").strip().lower() == key and loc.get("country_code"):
                return str(loc["country_code"]).strip().lower()
        return _COUNTRY_ISO.get(key, "")

    def get_flag_image(self, country, small=False):
        """Loads and caches a Tk PhotoImage country flag (wide faded backdrop or small badge)."""
        iso = self.country_iso(country)
        if not iso:
            return None
        cache = self.__dict__.setdefault("_flag_cache", {})
        ckey = (iso, bool(small))
        if ckey in cache:
            return cache[ckey]
        path = os.path.join(_flag_dir(), f"{iso}_s.png" if small else f"{iso}.png")
        img = None
        if os.path.isfile(path):
            try:
                img = tk.PhotoImage(master=self, file=path)
            except tk.TclError:
                img = None
        if img is not None:
            cache[ckey] = img
        return img

    def set_hero_flag(self, kind, country=None):
        """Applies or clears the subtle Hero background flag and inline badge for *kind* ('rec'|'live')."""
        d = self.__dict__
        wide = self.get_flag_image(country, small=False) if country else None
        badge = self.get_flag_image(country, small=True) if country else None
        if kind == "rec":
            if "_hero_state" in d:
                d["_hero_state"]["flag_wide"] = wide
                d["_hero_state"]["flag_small"] = badge
                self._redraw_rec_hero()
            return
        if "_live_state" in d:
            d["_live_state"]["flag_wide"] = wide
            d["_live_state"]["flag_small"] = badge
            self._redraw_live_top()

    def render_hero(self):
        _live_ops.render_hero(self, sys.modules[__name__])

    def reset_live_idle(self):
        title, sub = self.scope_summary()
        self.lbl_caption.configure(text=t("cap_ready").upper(), text_color=MUTED)
        self.lbl_target.configure(text=title)
        self.lbl_target_sub.configure(text=sub)
        self.lbl_route.pack_forget()
        self.set_hero_flag("live", None)
        self.lbl_ping.configure(text="–", text_color=TEXT)
        self.lbl_ping_detail.configure(text=" ")
        self.reset_phases()
        self.progress_bar.show(0)
        # What this run will actually do, not the size of the selection.
        self.lbl_prog_left.configure(text=t("tests_queued", n=num(self.pending_test_count())))
        self.lbl_prog_right.configure(text=t("press_start"))

    def set_target(self, caption_key, city, node, country, route):
        _live_ops.set_target(self, sys.modules[__name__], caption_key, city, node, country, route)

    def reset_phases(self):
        _live_ops.reset_phases(self, sys.modules[__name__])

    def set_phase(self, idx, state, secs=None, label_text=None):
        _live_ops.set_phase(self, sys.modules[__name__], idx, state, secs=secs, label_text=label_text)

    def begin_test(self, i, total, executed, city, node, country, route):
        _live_ops.begin_test(self, sys.modules[__name__], i, total, executed, city, node, country, route)

    def set_ping(self, result):
        _live_ops.set_ping(self, sys.modules[__name__], result)

    def set_connected(self, text):
        _live_ops.set_connected(self, sys.modules[__name__], text)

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
        self._maybe_verify_connection()
        hidden = False
        try:
            hidden = self.state() in ("withdrawn", "iconic")
        except Exception:
            pass
        if (
            not self.worker_running()
            and not hidden
            and not os.environ.get("PYTEST_CURRENT_TEST")
            and (time.monotonic() - self.__dict__.get("_last_idle_sync", 0.0)) >= 8.0
        ):
            self._last_idle_sync = time.monotonic()
            self.refresh_windscribe_state(delay_ms=0)

        cadence_ms = 3000 if (hidden and not self.worker_running()) else 1000
        self.after(cadence_ms, self._tick)

    CONNECTION_CHECK_SECONDS = 15

    def _maybe_verify_connection(self):
        _live_ops.maybe_verify_connection(self, sys.modules[__name__])

    def _connection_check_done(self, out):
        _live_ops.connection_check_done(self, sys.modules[__name__], out)

    # ---------------- updates ----------------
    UPDATE_CHECK_DELAY = 3000          # ms after launch; the window comes first

    def schedule_update_check(self):
        """Quiet check, a few seconds after the window is up.

        Delayed on purpose: this is a network call at the exact moment the app is drawing itself,
        and on a filtered network the first attempt is expected to fail anyway.
        """
        self.after(self.UPDATE_CHECK_DELAY, lambda: self._check_updates(manual=False))

    def _set_version_indicator(self, text=None, color=None):
        """The persistent half of the update UI: the label itself says where things stand.

        A toast is transient by design, so a download that finishes a minute after the user looked
        away would be invisible. The version label never goes away.
        """
        if not hasattr(self, "lbl_version"):
            return
        try:
            self.lbl_version.configure(text=text or self._version_text, text_color=color or MUTED)
        except tk.TclError:
            pass

    def check_updates_manual(self):
        """The click on the version label: it does the next thing that is actually useful."""
        if self.__dict__.get("_staged_update"):
            self.restart_to_update()          # already downloaded; restarting is the only step left
        elif self.__dict__.get("_pending_release"):
            self.download_update()           # known to be newer, not downloaded yet
        else:
            self._check_updates(manual=True)

    def _check_updates(self, manual=False, retry_after_connect=True):
        _update_ops.check_updates(self, sys.modules[__name__], manual=manual,
                                  retry_after_connect=retry_after_connect)

    def _update_checked(self, release, reason, manual, retry_after_connect):
        _update_ops.update_checked(self, sys.modules[__name__], release, reason,
                                   manual, retry_after_connect)

    def on_tunnel_connected(self):
        """Retry quiet update checks and pending telemetry once a VPN tunnel is up."""
        if self.__dict__.get("_update_retry_pending"):
            self.__dict__["_update_retry_pending"] = False
            self._check_updates(manual=False, retry_after_connect=False)
        if self.__dict__.get("_telemetry_retry_pending") and not self.__dict__.get("_telemetry_sent_session"):
            self.__dict__["_telemetry_retry_pending"] = False
            self.send_telemetry_async("session")

    def download_update(self, quiet=False):
        _update_ops.download_update(self, sys.modules[__name__], quiet=quiet)

    def _stage_release(self, release):
        return _update_ops.stage_release(self, sys.modules[__name__], release)

    def _update_staged(self, ok, release, quiet=False):
        _update_ops.update_staged(self, sys.modules[__name__], ok, release, quiet=quiet)

    def restart_to_update(self):
        _update_ops.restart_to_update(self, sys.modules[__name__])

    # ---------------- results ----------------
    @staticmethod
    def _lookup_result_index(app, city, node, country, proto, port):
        return _results_ops.lookup_result_index(app, city, node, country, proto, port)

    @staticmethod
    def _schedule_or_render(app):
        _results_ops.schedule_or_render(app)

    def add_result_row(self, city, node, country, proto, port, status, duration, ping, loss, reason="", speed_mbps=None):
        _results_ops.add_result_row(self, sys.modules[__name__], city, node, country, proto, port,
                                    status, duration, ping, loss, reason=reason, speed_mbps=speed_mbps)

    def set_result_reason(self, city, node, country, proto, port, reason):
        _results_ops.set_result_reason(self, city, node, country, proto, port, reason)

    def set_result_speed(self, city, node, country, proto, port, speed_mbps):
        _results_ops.set_result_speed(self, sys.modules[__name__], city, node, country, proto, port, speed_mbps)

    def apply_live_starred(self, city, node, country, proto, port, status, ping, speed_mbps=None, loss=None):
        _results_ops.apply_live_starred(self, sys.modules[__name__], city, node, country, proto, port,
                                        status, ping, speed_mbps=speed_mbps, loss=loss)

    def reload_results_table(self):
        _results_ops.reload_results_table(self)

    VIEW_RENDERERS = {
        "Results": "render_results",
        "Best routes": "render_best",
        "Starred": "render_starred",
    }

    def _refresh_view(self, name):
        _results_ops.refresh_view(self, name)

    RENDER_COALESCE_MS = 180

    def schedule_render(self):
        _results_ops.schedule_render(self, sys.modules[__name__])

    def _flush_render(self):
        _results_ops.flush_render(self)

    def render_data(self):
        _results_ops.render_data(self)

    def star_selected(self, tree):
        _results_ops.star_selected(self, sys.modules[__name__], tree)

    def unstar_selected(self, tree):
        _results_ops.unstar_selected(self, sys.modules[__name__], tree)

    def forget_client_favourites(self):
        _results_ops.forget_client_favourites(self)

    SEARCH_DELAY_MS = 120    # long enough to swallow a burst of keys, short enough to feel live

    def schedule_search(self):
        _results_ops.schedule_search(self)

    def _run_scheduled_search(self):
        _results_ops.run_scheduled_search(self)

    def schedule_starred_search(self):
        _results_ops.schedule_search(self, which="starred")

    def _run_scheduled_starred_search(self):
        _results_ops.run_scheduled_starred_search(self)

    def visible_results(self):
        return _results_ops.visible_results(self)

    def toggle_network_filter(self):
        _results_ops.toggle_network_filter(self, sys.modules[__name__])

    def best_routes(self):
        return _results_ops.best_routes(self, sys.modules[__name__])

    def toggle_best_per_country(self):
        _results_ops.toggle_best_per_country(self)

    def best_result(self):
        return _results_ops.best_result(self, sys.modules[__name__])

    @staticmethod
    def status_label(status):
        return _results_ops.status_label(sys.modules[__name__], status)

    @classmethod
    def status_text(cls, r):
        return _results_ops.status_text(cls, r)

    def result_values(self, r):
        return _results_ops.result_values(self, sys.modules[__name__], r)

    # ---------------- tables and the row menu: implemented in views.py ----------------
    # Thin forwarders on purpose. Tests bind these onto stubs (`show_row_menu = main.App.show_row_menu`),
    # inspect the class for them, and drive them directly, so the names and signatures live here
    # while the widgets they build live in views.py.

    def render_results(self):
        _views.render_results(self)

    def render_starred(self):
        _views.render_starred(self)

    def starred_sort_key(self, r):
        """The sort key for one Starred column; views owns the branch table."""
        return _views.starred_sort_key(self.starred_sort_col, r)

    def _on_heading_click(self, event, tree, sort_fn, add=False):
        """Triggers heading sort immediately on click press regardless of click speed."""
        if tree.identify_region(event.x, event.y) != "heading":
            return None
        col_id = tree.identify_column(event.x)
        if not col_id:
            return "break"
        col = "#0" if col_id == "#0" else tree.column(col_id, "id")
        if col:
            shift_held = bool(add or (getattr(event, "state", 0) & 0x1))
            sort_fn(col, add=shift_held)
        return "break"

    def _on_heading_shift_click(self, event, tree, sort_fn):
        """Appends or toggles a secondary sort column in one Shift+Left-Click on any header."""
        return self._on_heading_click(event, tree, sort_fn, add=True)

    def on_starred_sort(self, col, add=False):
        _views.on_starred_sort(self, col, add=bool(add))

    def on_best_sort(self, col, add=False):
        _views.on_best_sort(self, col, add=bool(add))

    def render_best(self):
        _views.render_best(self)

    def render_stats(self):
        _views.render_stats(self)

    def render_insights(self):
        _views.render_insights(self)

    def _render_tip(self, stats):
        _views._render_tip(self, stats)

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

    def on_sort(self, col, add=False):
        _views.on_sort(self, col, add=bool(add))

    def build_row_menu(self, connect_label, connect_ok, test_label, star_label):
        _views.build_row_menu(self, connect_label, connect_ok, test_label, star_label)

    def show_row_menu(self, event, tree):
        _views.show_row_menu(self, event, tree)

    def copy_selected(self, what):
        _views.copy_selected(self, what)

    # ---------------- log (kept in English: it is technical output, handy for bug reports) ----------------
    MAX_LOG_LINES = 2000
    LOG_TRIM_BATCH = 200

    def log_message(self, msg, tag="INFO"):
        ts = datetime.datetime.now().strftime("%H:%M:%S  ")
        lines_added = max(1, str(msg).count("\n") + 1)
        count = self.__dict__.get("_log_line_count", 0) + lines_added
        self.log_box.configure(state="normal")
        self.log_box.insert("end", ts, "TS")
        self.log_box.insert("end", msg + "\n", tag)
        if count > self.MAX_LOG_LINES + self.LOG_TRIM_BATCH:
            trim = min(count - self.MAX_LOG_LINES, self.LOG_TRIM_BATCH)
            self.log_box.delete("1.0", f"{trim + 1}.0")
            count -= trim
        self._log_line_count = count
        hist = self.__dict__.setdefault("_log_history", [])
        hist.append((ts, str(msg), tag))
        if len(hist) > self.MAX_LOG_LINES:
            del hist[:-self.MAX_LOG_LINES]
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
        # Also keep full history on disk: the widget is bounded for weak-PC memory, while the log
        # file preserves every line of a multi-thousand-route sweep.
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
        self._log_line_count = 0
        self._log_history = []

    def copy_log(self):
        self.clipboard_clear()
        self.clipboard_append(self.log_box.get("1.0", "end-1c"))
        self.toast(t("log_copied"), "success", ms=1800)

    def export_support_report(self):
        _dialogs.export_support_report(self)

    def open_feedback_dialog(self):
        _dialogs.open_feedback_dialog(self)

    def _set_redraw(self, enabled):
        """Suspends/resumes Win32 HWND painting so live UI rebuilds and drawer toggles flip atomically."""
        if not IS_WINDOWS or not hasattr(ctypes, "windll"):
            return
        try:
            hwnd = int(self.winfo_id())
            if not hwnd:
                return
            user32 = ctypes.windll.user32
            if not enabled:
                depth = self.__dict__.get("_redraw_depth", 0)
                self.__dict__["_redraw_depth"] = depth + 1
                if depth == 0:
                    user32.SendMessageW(hwnd, 0x000B, 0, 0)
                return
            depth = max(0, self.__dict__.get("_redraw_depth", 1) - 1)
            self.__dict__["_redraw_depth"] = depth
            if depth == 0:
                user32.SendMessageW(hwnd, 0x000B, 1, 0)
                # RDW_INVALIDATE | RDW_ALLCHILDREN | RDW_UPDATENOW (never erase outer frame!)
                user32.RedrawWindow(hwnd, None, None, 0x0001 | 0x0080 | 0x0100)
        except Exception:
            pass

    def _rebuild_ui(self):
        """Rebuilds window widgets in-place on theme or language changes without relaunching."""
        if "sidebar" not in self.__dict__ or not hasattr(self, "winfo_children"):
            return
        self._end_quick_find()
        for attr in ("_render_after", "_search_after"):
            aid = self.__dict__.get(attr)
            if aid is not None:
                try:
                    self.after_cancel(aid)
                except (tk.TclError, AttributeError):
                    pass
                self.__dict__[attr] = None
        reopen_welcome = self.__dict__.pop("_reopen_welcome", None)
        old_welcome = self.__dict__.get("_welcome_dialog") if isinstance(reopen_welcome, dict) else None
        keep_overlay = self.__dict__.get("_welcome_overlay") if isinstance(reopen_welcome, dict) else None
        for dlg_attr in ("_picker", "_welcome_dialog", "_welcome_overlay", "_tour_dialog"):
            if isinstance(reopen_welcome, dict) and dlg_attr in ("_welcome_dialog", "_welcome_overlay"):
                continue
            dlg = self.__dict__.get(dlg_attr)
            if dlg is not None:
                try:
                    ub = getattr(dlg, "_unbind_parent", None)
                    if callable(ub):
                        ub()
                    dlg.destroy()
                except Exception:
                    pass
                self.__dict__[dlg_attr] = None

        saved_settings = self.gather_config_data() if "entry_timeout" in self.__dict__ else dict(self.last_settings)
        if "entry_cli" in self.__dict__:
            self.config_data["cli_path"] = self.entry_cli.get().strip()
        self.config_data["last_settings"] = saved_settings
        self.config_data["sidebar_open"] = self.sidebar_open
        self.config_data["theme"] = self.theme
        self.config_data["high_contrast"] = self.theme == "high_contrast"
        self.config_data["language"] = i18n.LANG
        ConfigManager.save_config(self.config_data)

        prev_view = self.__dict__.get("view", "Results")
        prev_search = self.entry_search.get() if "entry_search" in self.__dict__ else ""
        prev_profile = self.__dict__.get("current_profile_name", "Manual")
        prev_conn = self.__dict__.get("connected_to")
        prev_ws = self.__dict__.get("_last_ws_state")
        prev_timing = bool(self.__dict__.get("timing_open", False))
        prev_docker_ok = self.__dict__.get("docker_ready")
        log_hist = list(self.__dict__.get("_log_history", ()))

        apply_theme(self.theme)
        self._set_redraw(False)
        try:
            _FONT_CACHE.clear()
            init_fonts(self)
            self.configure(fg_color=BG)

            self._toast = None
            self._insight_rows = {}
            self._dirty_views = set()
            self._last_filter_sig = None
            self._logo_photos = []
            self._flag_cache = {}
            self.protocol_vars = {}
            self.port_vars = {}
            self.port_buttons = {}
            self.proto_checks = {}

            for child in list(self.winfo_children()):
                if child is old_welcome or child is keep_overlay:
                    continue
                try:
                    child.destroy()
                except Exception:
                    pass
            # Flip Light/Dark appearance only after old widgets are gone so CustomTkinter's
            # tracker never repaints 150 dying widgets mid-transition.
            ctk.set_appearance_mode("Light" if self.theme == "light" else "Dark")

            size, radius = max(10, int(14 * self.scale)), 4.0 * self.scale
            self.dots = {
                "SUCCESS": make_dot(GOOD, size, radius), "FAILURE": make_dot(BAD_DOT, size, radius),
                "DROPPED": make_dot(WARN_DOT, size, radius), "INVALID_LOC": make_dot(WARN_DOT, size, radius),
                "CLI_STUCK": make_dot(BAD_DOT, size, radius), "UNTESTED": make_dot(DIM, size, radius),
                "fast": make_dot(GOOD, size, radius), "medium": make_dot(WARN_DOT, size, radius),
                "slow": make_dot(BAD_DOT, size, radius),
            }
            for col in (0, 1):
                self.grid_columnconfigure(col, minsize=0, weight=0)
            for attr in ("btn_start", "btn_stop", "lbl_scope_tests", "lbl_scope_title", "lbl_scope_sub",
                         "lbl_scope_math", "live_card", "live_canvas", "rec_card", "rec_canvas",
                         "lbl_conn", "tree", "best_tree", "starred_tree", "log_box", "sidebar", "rail"):
                self.__dict__.pop(attr, None)

            self.init_vars()
            self.setup_ui()
            self.apply_config_to_ui(saved_settings)
            self.current_profile_name = prev_profile
            if prev_profile and prev_profile != "Manual" and prev_profile in self.saved_profiles:
                self.combo_profiles.set(prev_profile)
            if prev_timing:
                self.toggle_timing(True)
            if prev_search:
                self.entry_search.insert(0, prev_search)
            if log_hist:
                self.log_box.configure(state="normal")
                for ts, msg, tag in log_hist:
                    self.log_box.insert("end", ts, "TS")
                    self.log_box.insert("end", msg + "\n", tag)
                self._log_line_count = len(log_hist)
                self.log_box.see("end")
                self.log_box.configure(state="disabled")
            self.set_view(prev_view)
            self.render_data()
            self.refresh_cli_status()
            if prev_ws:
                self._apply_windscribe_state(prev_ws)
            if prev_conn is not None:
                self.set_connected(prev_conn)
            if prev_docker_ok is not None:
                self._apply_docker_state(bool(prev_docker_ok), "")
            self.refresh_locations_info()
            self.apply_sidebar_state()
            self.reset_live_idle()
            self.update_idletasks()
            tint_titlebar(self)
            self.after(240, lambda: tint_titlebar(self))
        finally:
            self._set_redraw(True)
        if isinstance(reopen_welcome, dict):
            self._welcome_dialog = None
            nd = self.open_welcome_dialog(
                startup=bool(reopen_welcome.get("startup", False)),
                _reuse_overlay=keep_overlay,
            )
            if nd is not None:
                nd._dont_show_var.set(bool(reopen_welcome.get("dont_show", False)))
                nd._show_slide(int(reopen_welcome.get("slide", 0)))
                try:
                    nd.update_idletasks()
                    nd.lift()
                except Exception:
                    pass
            if old_welcome is not None and old_welcome is not nd:
                try:
                    old_welcome.destroy()
                except Exception:
                    pass

    def change_language(self, shown):
        code = next((c for c, name in i18n.LANGUAGES.items() if name == shown), "en")
        if code == i18n.LANG:
            return
        if self.worker.running:
            self.seg_lang.set(i18n.LANGUAGES[i18n.LANG])
            self.toast(t("lang_busy"), "warn")
            return
        self.config_data["language"] = code
        i18n.set_language(code)
        self._rebuild_ui()

    def change_theme(self, shown):
        """Apply the chosen palette immediately in-place, refusing only mid-run."""
        name = next((n for n in _theme.THEME_ORDER if t("theme_" + n) == shown), "dark")
        if name == self.theme:
            return
        if self.worker.running:
            self.theme_menu.set(t("theme_" + self.theme))
            self.toast(t("lang_busy"), "warn")
            return
        self.config_data["theme"] = name
        # Kept in step for anything still written by an older build, and for the config the
        # tests read.
        self.config_data["high_contrast"] = name == "high_contrast"
        self.theme = name
        apply_theme(name)
        self._rebuild_ui()

    # ---------------- scope ----------------
    def open_location_picker(self):
        _dialogs.open_location_picker(self)

    def refresh_locations_info(self):
        return _scope_ops.refresh_locations_info(self, sys.modules[__name__])

    def update_locations(self):
        _starred_ops.update_locations(self, sys.modules[__name__])

    def locations_updated(self, error):
        _starred_ops.locations_updated(self, sys.modules[__name__], error)

    def on_locations_chosen(self, keys):
        return _scope_ops.on_locations_chosen(self, sys.modules[__name__], keys)

    def test_count(self):
        return _scope_ops.test_count(self)

    def pending_test_count(self):
        return _scope_ops.pending_test_count(self)

    def on_resume_toggle(self):
        return _scope_ops.on_resume_toggle(self)

    def set_sidebar_filters(self):
        return _scope_ops.set_sidebar_filters(self, sys.modules[__name__])

    def toggle_favourite(self, result):
        _starred_ops.toggle_favourite(self, sys.modules[__name__], result)

    def is_starred(self, result):
        return _scope_ops.is_starred(self, sys.modules[__name__], result)

    def test_selected_routes(self, tree):
        _starred_ops.test_selected_routes(self, sys.modules[__name__], tree)

    def test_starred_routes(self):
        _starred_ops.test_starred_routes(self, sys.modules[__name__])

    def connect_best_starred(self):
        _starred_ops.connect_best_starred(self, sys.modules[__name__])

    def sync_starred_pings(self):
        return _scope_ops.sync_starred_pings(self)

    def export_starred(self):
        _starred_ops.export_starred(self, sys.modules[__name__])

    def import_starred(self):
        _starred_ops.import_starred(self, sys.modules[__name__])

    def starred_keys(self):
        return _scope_ops.starred_keys(self)

    def valid_starred(self):
        return _scope_ops.valid_starred(self)

    def update_scope_preview(self, user_change=False):
        return _scope_ops.update_scope_preview(self, sys.modules[__name__], user_change)

    # ---------------- protocols / priority ----------------
    def refresh_protocol_list(self):
        _protocol_ops.refresh_protocol_list(self, sys.modules[__name__])

    def move(self, proto, delta):
        _protocol_ops.move(self, proto, delta)

    def open_port_dialog(self, proto):
        _dialogs.open_port_dialog(self, proto)

    def update_summary(self, proto):
        _protocol_ops.update_summary(self, sys.modules[__name__], proto)

    def toggle_sidebar(self):
        _protocol_ops.toggle_sidebar(self)

    def apply_sidebar_state(self):
        _protocol_ops.apply_sidebar_state(self)

    def toggle_timing(self, force_open=None):
        _protocol_ops.toggle_timing(self, force_open)

    def update_timing_summary(self):
        _protocol_ops.update_timing_summary(self, sys.modules[__name__])

    def refresh_cli_status(self):
        return _config_ops.refresh_cli_status(self, sys.modules[__name__])

    def focus_cli_entry(self):
        _config_ops.focus_cli_entry(self, sys.modules[__name__])

    def browse_cli(self):
        _config_ops.browse_cli(self, sys.modules[__name__])

    # ---------------- config / profiles ----------------
    @staticmethod
    def set_entry(widget, value):
        widget.delete(0, "end")
        widget.insert(0, str(value))

    def set_profile_placeholder(self):
        self.combo_profiles.set(t("choose_profile") if self.saved_profiles else t("no_profiles"))

    def apply_config_to_ui(self, s):
        # The picker reads the saved filters out of last_settings, so keep it in step with whatever
        # settings were just applied (startup, or a loaded profile).
        self.last_settings = s
        self.set_entry(self.entry_timeout, s.get("timeout", "25"))
        self.set_entry(self.entry_settle, s.get("settle", "1"))
        self.set_entry(self.entry_ping_host, s.get("ping_host", "1.1.1.1"))
        self.set_entry(self.entry_ping_count, s.get("ping_count", "5"))
        self.update_timing_summary()

        for attr, key in SWITCH_SETTINGS:
            sw = getattr(self, attr)
            sw.select() if s.get(key, False) else sw.deselect()
        # The worker count is a segmented picker, not a switch, so it is restored by hand.
        self.parallel_workers = clamp_workers(s.get("parallel_workers", 1))
        # __dict__, not hasattr: on a Tk subclass a missing attribute falls through to
        # Widget.__getattr__ and recurses until the stack runs out.
        seg = self.__dict__.get("seg_workers")
        if seg is not None:
            seg.set(str(self.parallel_workers))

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
        if callable(getattr(type(self), "_sync_quality_ui", None)):
            self._sync_quality_ui()

    def gather_config_data(self):
        return _config_ops.gather_config_data(self, sys.modules[__name__])

    def _picker_flag(self, key):
        return _config_ops.picker_flag(self, key)

    def save_all_config(self):
        _config_ops.save_all_config(self, sys.modules[__name__])

    def ask_profile_name(self):
        _dialogs.ask_profile_name(self)

    def open_welcome_dialog(self, startup=False, _reuse_overlay=None):
        return _dialogs.open_welcome_dialog(self, startup=startup, _reuse_overlay=_reuse_overlay)

    def start_interactive_tour(self):
        return _dialogs.start_interactive_tour(self)

    def refresh_coarse_isp_async(self):
        """Cache coarse pre-VPN country & ISP once obtained while confirmed disconnected."""
        ws = self.__dict__.get("_last_ws_state")
        cached = self.__dict__.get("_coarse_isp")
        now = time.monotonic()
        if (
            not isinstance(ws, dict)
            or ws.get("connected")
            or (isinstance(cached, dict) and any(cached.values()))
            or (now - self.__dict__.get("_coarse_isp_at", -1e9)) < 30.0
            or not self.config_data.get("diagnostics_opt_in")
            or os.environ.get("PYTEST_CURRENT_TEST")
        ):
            return
        self._coarse_isp_at = now

        def work():
            try:
                info = _net.fetch_coarse_isp_info(timeout=3.0)
                if not isinstance(info, dict) or not any(info.values()):
                    return
                if not isinstance(self.__dict__.get("_last_ws_state"), dict) or not self._last_ws_state.get("connected"):
                    self.post(lambda i=info: setattr(self, "_coarse_isp", i))
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _telemetry_ssl_context():
        """Build a default HTTPS SSL context, falling back to standard Linux CA bundle paths."""
        ctx = ssl.create_default_context()
        if IS_LINUX and not os.environ.get("SSL_CERT_FILE"):
            for ca in (
                "/etc/ssl/certs/ca-certificates.crt",
                "/etc/pki/tls/certs/ca-bundle.crt",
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

    def send_telemetry_async(self, event="session", extra=None, force=False, on_done=None):
        """Post stripped telemetry JSON to TELEMETRY_URL when opted in (or forced by explicit feedback)."""
        url = (TELEMETRY_URL or "").strip()
        if (
            not url
            or (not force and not self.config_data.get("diagnostics_opt_in"))
            or os.environ.get("PYTEST_CURRENT_TEST")
        ):
            return False
        if (
            event == "run_finished"
            and isinstance(extra, dict)
            and extra.get("ok", 0) == 0
            and extra.get("fail", 0) == 0
        ):
            return False
        isp = self.__dict__.get("_coarse_isp") or {}
        payload = diag.build_telemetry_payload(
            APP_NAME,
            APP_VERSION,
            LOG_FILE,
            event=event,
            isp_info=isp,
            extra=extra,
            client_id=self.config_data.get("install_id", ""),
        )

        def work():
            ok = False
            err = ""
            try:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=body,
                    headers={"Content-Type": "application/json", "User-Agent": f"{APP_NAME}/{APP_VERSION}"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=10, context=self._telemetry_ssl_context()):
                    ok = True
                self.__dict__["_telemetry_sent_session"] = True
                self.__dict__["_telemetry_retry_pending"] = False
            except Exception as e:
                err = f"{type(e).__name__}: {e}"
                if not force:
                    self.__dict__["_telemetry_retry_pending"] = True
                self.post(lambda m=f"Telemetry {event} skipped ({type(e).__name__})": self.log_message(m, "WARN"))
            if callable(on_done):
                self.post(lambda: on_done(ok, err))

        threading.Thread(target=work, daemon=True).start()
        return True

    def report_callback_exception(self, exc, val, tb):
        if issubclass(exc, tk.TclError) and "bad window path name" in str(val):
            return
        super().report_callback_exception(exc, val, tb)
        try:
            if callable(self.__dict__.get("send_telemetry_async")) or hasattr(type(self), "send_telemetry_async"):
                self.send_telemetry_async("tk_error", extra={"error": diag.sanitize_report_text(f"{exc.__name__}: {val}")})
        except Exception:
            pass

    def save_profile(self, name):
        _config_ops.save_profile(self, sys.modules[__name__], name)

    def load_profile(self, choice=None):
        _config_ops.load_profile(self, sys.modules[__name__], choice=choice)

    def delete_profile(self):
        _config_ops.delete_profile(self, sys.modules[__name__])

    def export_profile(self):
        _config_ops.export_profile(self, sys.modules[__name__])

    def import_profile(self):
        _config_ops.import_profile(self, sys.modules[__name__])

    # ---------------- job control ----------------
    def get_plan(self):
        return _job_ops.get_plan(self)

    def read_run_settings(self):
        return _job_ops.read_run_settings(self)

    def read_number(self, widget, name_key, minimum, maximum):
        return _job_ops.read_number(self, sys.modules[__name__], widget, name_key, minimum, maximum)

    def flag_invalid(self, widget, msg):
        return _job_ops.flag_invalid(self, sys.modules[__name__], widget, msg)

    def set_running_ui(self, running, stoppable=True):
        return _job_ops.set_running_ui(self, sys.modules[__name__], running, stoppable)

    # ---------------- Quick Find (v1.2) ----------------
    def _end_quick_find(self):
        _probe.end_quick_find(self)

    def start_quick_find(self):
        _probe.start_quick_find(self)

    def start_smart_probe(self):
        _probe.start_smart_probe(self)

    def apply_probe_results(self, probe_routes, stopped=False):
        _probe.apply_probe_results(self, probe_routes, stopped)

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
        disarm = getattr(type(self), "_disarm_watchdog", None)
        if disarm is not None:
            disarm(self)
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
        min_ws = getattr(type(self), "_maybe_minimize_windscribe", None)
        if callable(min_ws):
            min_ws(self)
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
                    "total": (len(routes) if starred_run
                              else self.pending_test_count() if resume else self.test_count())}
        self.step = None
        self.set_connected(None)
        opts = {
            # An explicit route list is handed to the worker as-is: it must not be re-expanded into
            # locations x plan, or the run tests routes nobody asked for.
            # is_free has to survive this rebuild. Without it every route arrived as paid, so the
            # worker's Free-account filter dropped the whole batch and fell back to "mixed queue" -
            # right after logging that it would test free servers only.
            "routes": [{"city": r["city"], "node": r.get("node", ""), "country": r["country"],
                        "proto": r["proto"], "port": int(r["port"]),
                        "is_free": bool(r.get("is_free"))} for r in routes] if starred_run else None,
            "keys": (set() if starred_run else {loc_key(l) for l in self.scope_locations()}),
            "scoped": True,
            "resume": resume, "timeout": timeout, "settle": settle,
            "ping_count": ping_count, "ping_host": host,
            "random_cities": (bool(o["random_cities"]) if "random_cities" in o
                             else bool(self.sw_random_cities.get())),
            "quick_find": bool(o.get("quick_find")),
            "quality_check": (bool(o["quality_check"]) if "quality_check" in o
                              else bool(getattr(self, "sw_quality_check", None) and self.sw_quality_check.get())),
            "min_speed_mbps": float(o.get("min_speed_mbps", 0.5)),
            "parallel_workers": int(o.get("parallel_workers", getattr(self, "last_settings", {}).get("parallel_workers", 1))),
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
        return _job_ops.view_after_start(self)

    def set_settings_locked(self, locked):
        return _job_ops.set_settings_locked(self, sys.modules[__name__], locked)

    def stop_job(self):
        return _job_ops.stop_job(self, sys.modules[__name__])

    def job_finished(self, kept_connection, ok, fail):
        stopped = self.worker.stop_event.is_set()
        if ok:
            # Whatever blocked GitHub is likely gone now that a tunnel works.
            self.on_tunnel_connected()
        if self.run:
            self.run.update(finished=datetime.datetime.now(), stopped=stopped, kept=kept_connection)
        self.title(APP_NAME)
        self.set_running_ui(False)
        pending_render = self.__dict__.pop("_render_after", None)
        if pending_render is not None:
            try:
                self.after_cancel(pending_render)
            except Exception:
                pass
        self.render_header()
        self.render_data()
        # These routes have verdicts now, so with "Skip already tested" on there is less to do.
        self.update_scope_preview()
        # Persist any fresh Starred pings from Test Starred, sweeps, or right-click sweeps.
        self.sync_starred_pings()
        probed = self.__dict__.get("_probing_routes")
        self._probing_routes = None
        was_quick_find = self.__dict__.get("_quick_find") is not None
        if was_quick_find:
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
            matched_route = None
            for r in reversed(self.results):
                if r.get("status") == "SUCCESS" and f"{loc_name(r['city'], r['node'])} · {r['proto']}:{r['port']}" == kept_connection:
                    matched_route = dict(r)
                    break
            if matched_route is not None:
                self._active_route = matched_route
            self.set_connected(kept_connection)
            if matched_route is not None:
                arm = getattr(type(self), "_arm_watchdog", None)
                if arm is not None:
                    arm(self, matched_route)
            self.log_message("Job finished (connection kept).", "HEADER")
            self.toast(t("connected_to", x=kept_connection), "success")
            self.refresh_locations_quietly()   # a live tunnel is the only reliable moment to fetch
            refresh_ws = getattr(type(self), "refresh_windscribe_state", None) or self.__dict__.get("refresh_windscribe_state")
            if callable(refresh_ws):
                self.refresh_windscribe_state(delay_ms=400)
            min_ws = getattr(type(self), "_maybe_minimize_windscribe", None)
            if callable(min_ws):
                min_ws(self)
        else:
            self.log_message("Job finished.", "HEADER")
            if not stopped and self.results:
                self.toast(t("finished_toast", ok=num(ok), fail=num(fail)), "success",
                           action=lambda: self.set_view("Best routes"), action_text=t("tab_best"), ms=7000)
        self.bell()
        send_tel = getattr(type(self), "send_telemetry_async", None)
        if callable(send_tel):
            send_tel(
                self,
                "quick_find" if was_quick_find else "run_finished",
                extra={"ok": int(ok or 0), "fail": int(fail or 0), "kept": bool(kept_connection)},
            )

    def connect_selected(self, tree):
        _connection_ops.connect_selected(self, tree)

    def switch_faster_route(self):
        _connection_ops.switch_faster_route(self, sys.modules[__name__])

    def connect_result(self, r):
        _connection_ops.connect_result(self, sys.modules[__name__], r)

    def manual_connect_finished(self, r, connected, ping_res=None, duration=0.0,
                                status_str=None, reason="", attempted=True, speed_mbps=None):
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
                                     status_val, duration, ping_avg, loss, profile, reason=reason,
                                     speed_mbps=speed_mbps)
                except TypeError:
                    try:
                        db.record_result(r.get("node", ""), r["city"], r["country"], r["proto"], int(r["port"]),
                                         status_val, duration, ping_avg, loss, profile, reason=reason,
                                         speed_mbps=speed_mbps)
                    except TypeError:
                        try:
                            db.record_result(r.get("node", ""), r["city"], r["country"], r["proto"], int(r["port"]),
                                             status_val, duration, ping_avg, loss, profile, reason=reason)
                        except TypeError:
                            db.record_result(r.get("node", ""), r["city"], r["country"], r["proto"], int(r["port"]),
                                             status_val, duration, ping_avg, loss, profile)
            self.add_result_row(r["city"], r.get("node", ""), r["country"], r["proto"], int(r["port"]),
                                status_val, duration, ping_avg, loss, speed_mbps=speed_mbps)
            if reason and getattr(self, "set_result_reason", None):
                self.set_result_reason(r["city"], r.get("node", ""), r["country"], r["proto"],
                                       int(r["port"]), reason)
            if speed_mbps is not None and getattr(self, "set_result_speed", None):
                self.set_result_speed(r["city"], r.get("node", ""), r["country"], r["proto"],
                                      int(r["port"]), speed_mbps)
            if self.__dict__.get("_starred_dirty"):
                self.sync_starred_pings()
            # That route now has a verdict, so the Start button's count is stale by one.
            self.update_scope_preview()
        if connected:
            active_data = dict(r)
            if speed_mbps is not None:
                active_data["speed_mbps"] = speed_mbps
            self._active_route = active_data
            self.set_connected(f"{where} · {route}")
            self.on_tunnel_connected()
            arm = getattr(type(self), "_arm_watchdog", None)
            if arm is not None:
                arm(self, active_data)
            self.toast(t("connected_via", w=where, r=route), "success")
            self.refresh_locations_quietly()
            refresh_ws = getattr(type(self), "refresh_windscribe_state", None) or self.__dict__.get("refresh_windscribe_state")
            if callable(refresh_ws):
                self.refresh_windscribe_state(delay_ms=400)
            min_ws = getattr(type(self), "_maybe_minimize_windscribe", None)
            if callable(min_ws):
                min_ws(self)
        else:
            self.toast(t("could_not_connect", w=where, r=route), "error")
            resume_wd = getattr(type(self), "_resume_watchdog_after_failed_failover", None)
            if callable(resume_wd):
                cancelled = bool(status_str == "CANCELLED" or getattr(self.__dict__.get("worker"), "stop_requested", False))
                resume_wd(self, r, cancelled=cancelled)
        self.render_hero()

    def on_watchdog_toggle(self):
        _connection_ops.on_watchdog_toggle(self)

    def on_min_windscribe_toggle(self):
        self._maybe_minimize_windscribe()

    def _maybe_minimize_windscribe(self):
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        sw = self.__dict__.get("sw_min_windscribe")
        if sw is None or not sw.get():
            return
        w = self.__dict__.get("worker")
        fn = getattr(w, "minimize_windscribe_gui", None)
        if callable(fn):
            threading.Thread(target=fn, daemon=True).start()

    def _sync_quality_ui(self):
        """Shows or hides Speed telemetry in both Hero and live phase bars to match Quality check."""
        sw_q = self.__dict__.get("sw_quality_check")
        show_speed = bool(sw_q.get()) if sw_q is not None else True
        steps = self.__dict__.get("live_steps_grid")
        frames = self.__dict__.get("phase_frames")
        if steps is not None and frames and len(frames) >= 5:
            col = gcol(4, len(self.PHASES))
            try:
                if show_speed:
                    steps.grid_columnconfigure(col, weight=1, uniform="steps")
                    frames[4].grid()
                else:
                    frames[4].grid_remove()
                    steps.grid_columnconfigure(col, weight=0, uniform="")
            except tk.TclError:
                pass
        if "rec_card" in self.__dict__:
            self._redraw_rec_hero()

    def on_quality_toggle(self):
        """Updates Hero and live phase columns immediately when Quality check is toggled."""
        self._sync_quality_ui()

    def _arm_watchdog(self, route):
        _connection_ops.arm_watchdog(self, sys.modules[__name__], route)

    def _resume_watchdog_after_failed_failover(self, failed_route, cancelled=False):
        return _connection_ops.resume_watchdog_after_failed_failover(
            self, sys.modules[__name__], failed_route, cancelled=cancelled
        )

    def _disarm_watchdog(self):
        _connection_ops.disarm_watchdog(self)

    def disconnect_vpn(self):
        _connection_ops.disconnect_vpn(self, sys.modules[__name__])

    def disconnect_finished(self, done):
        _connection_ops.disconnect_finished(self, sys.modules[__name__], done)

    def refresh_locations_quietly(self):
        _connection_ops.refresh_locations_quietly(self, sys.modules[__name__])

    def reload_locations(self):
        _connection_ops.reload_locations(self, sys.modules[__name__])

    def export_csv(self):
        _connection_ops.export_csv(self, sys.modules[__name__])

    # ---------------- window ----------------
    SHORTCUT_KEYS = {69: "export", 83: "save", 76: "locations", 66: "sidebar", 70: "find"}

    def bind_shortcuts(self):
        _window_ops.bind_shortcuts(self)

    def _on_shortcut(self, event):
        return _window_ops.on_shortcut(self, sys.modules[__name__], event)

    def restore_window(self):
        _window_ops.restore_window(self)

    def _get_tray(self):
        return _window_ops.get_tray(self, sys.modules[__name__])

    def _update_tray_tooltip(self, conn_text):
        _window_ops.update_tray_tooltip(self, sys.modules[__name__], conn_text)

    def show_from_tray(self):
        _window_ops.show_from_tray(self)

    def _tray_quick_find(self):
        _window_ops.tray_quick_find(self)

    def quit_from_tray(self):
        _window_ops.quit_from_tray(self)

    def on_close(self, force=False):
        _window_ops.on_close(self, sys.modules[__name__], force=force)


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


def _restore_data_paths(paths):
    """Restore mutable data path globals saved before temporary redirection."""
    global APP_PATH, DB_FILE, CONFIG_FILE, LOCATIONS_FILE, REPORTS_DIR, LOG_FILE
    APP_PATH, DB_FILE, CONFIG_FILE, LOCATIONS_FILE, REPORTS_DIR, LOG_FILE = paths


def _run_smoke_test():
    """Boot App cleanly inside an isolated temporary directory and exit 0 on success."""
    prev_paths = (APP_PATH, DB_FILE, CONFIG_FILE, LOCATIONS_FILE, REPORTS_DIR, LOG_FILE)
    with tempfile.TemporaryDirectory(prefix="tunnelscout_smoke_") as tmp:
        _set_data_dir(tmp)
        app = None
        try:
            app = App()
            app.update_idletasks()
            app.update()
            if hasattr(app, "title") and callable(app.title) and app.title() != APP_NAME:
                raise RuntimeError(f"Unexpected window title: {app.title()!r}")
            if getattr(sys, "frozen", False) and not getattr(app, "_icon_applied", False):
                raise RuntimeError("Bundled window icon failed to apply")
        finally:
            if app is not None:
                log_handle = getattr(app, "log_file", None)
                if log_handle is not None:
                    try:
                        log_handle.close()
                    except Exception:
                        pass
                worker = getattr(app, "worker", None)
                db_mgr = getattr(worker, "db", None) or getattr(app, "db", None)
                conn = getattr(db_mgr, "conn", None)
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
                try:
                    app.destroy()
                except Exception:
                    pass
            _restore_data_paths(prev_paths)
    return 0


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if "--smoke-test" in args:
        return _run_smoke_test()
    instance_lock = _window_ops.acquire_single_instance()
    if instance_lock is None:
        _window_ops.signal_existing_instance()
        return 0
    try:
        swap_locked = bool(_updater.consume_swap_lock_warning())
    except Exception:
        swap_locked = False
    # Before the window exists: a previous update that was interrupted leaves a .new binary and a
    # swap script behind, and this is the only moment nothing is using them.
    try:
        _updater.cleanup_stale_files()
    except Exception:
        pass            # tidying must never be the reason the app fails to start
    app = App()
    wakeup_srv = _window_ops.start_instance_wakeup_listener(app)
    app.schedule_update_check()
    if swap_locked:
        app.after(600, lambda: app.toast(t("update_swap_locked"), "warn", ms=9000))
    relaunch = False
    try:
        app.mainloop()
        relaunch = bool(app.relaunch)
    finally:
        # Release the mutex and wakeup socket before relaunching so the new process acquires both cleanly.
        _window_ops.stop_instance_wakeup_listener(wakeup_srv)
        _window_ops.release_single_instance(instance_lock)
    if relaunch:
        # The new language changes the whole layout direction, so the window is rebuilt from scratch.
        restart()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
