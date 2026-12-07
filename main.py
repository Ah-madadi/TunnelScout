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

# worker.py reads these two through `host`, so they have to stay importable from here.
import random  # noqa: F401
import queue
import re
import shutil
import subprocess
import threading
import tempfile  # noqa: F401
import time
import tkinter as tk
# network.py does the fetching now, but the tests redirect it through main.urllib.request,
# so the name has to stay importable from here.
import urllib.request  # noqa: F401
from tkinter import filedialog, ttk
from tkinter import font as tkfont

import customtkinter as ctk

import db as _db
import diagnostics as diag
import network as _net
import worker as _worker
import theme as _theme
from theme import (ACCENT, ACCENT_HOVER, ACCENT_LINE, ACCENT_SOFT, BAD, BAD_HOVER, BAD_LINE,
                    # CHIP / CHIP_TEXT are not used in this file: widgets.py reads them through
                    # host, and that host is this module. Without the import the entrypoint
                    # namespace never has them: AttributeError on 'CHIP' at startup.
                    BAD_SOFT, BAD_TEXT, BG, BORDER, BORDER_2, CARD, CHIP, CHIP_TEXT,  # noqa: F401
                    DEEP,                    DIM,
                    GOOD, GOOD_HOVER, GOOD_LINE, GOOD_SOFT, GOOD_TEXT, HOVER, ICON_BOX,
                    ICON_LINE, INPUT, MUTED, ON_ACCENT, REC_BG, REC_LINE, ROW, ROW_ALT,
                    SCOPE_BOX, SCOPE_LINE, SEG_HOVER, SEG_SELECTED, SELECTED, SIDEBAR, TEXT,
                    TEXT_2, UPDATE_BG, UPDATE_HOVER, UPDATE_TEXT, WARN, WARN_SOFT,
                    WARN_TEXT, apply_theme)
import updater as _updater
import widgets as _widgets
import i18n
from i18n import num, t, vis

# The palettes are exposed here because the tests and the high-contrast switch read them.
_DARK_THEME = _theme._DARK_THEME
_HIGH_CONTRAST_THEME = _theme._HIGH_CONTRAST_THEME

APP_NAME = "TunnelScout"
APP_VERSION = "1.6.3"

# ---------------------------------------------------------------------------
# Theme
# ---------------------------------------------------------------------------
ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

# The palette and apply_theme() live in theme.py. Bound before the widget helpers below, which
# read them from this namespace - and apply_theme() writes back here, so main.BG stays live.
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
SCALE = _widgets.SCALE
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
        # Before any widget exists: the palette is read when each one is built.
        self.high_contrast = bool(self.config_data.get("high_contrast"))
        apply_theme(self.high_contrast)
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
        self.starred_sort_col = None
        self.starred_sort_desc = False
        self.sort_desc = False
        self.result_filter = "All"
        self.view = "Results"
        # Tables that were changed while hidden. Rebuilding a Treeview nobody is looking at costs
        # the same as rebuilding one they are, and during a 7,000-route sweep that is most of the
        # work: only the visible table is redrawn, the rest are marked and drawn on the way in.
        self._dirty_views = set()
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
        self.lbl_version = label(head, t("tagline", v=APP_VERSION), 10, MUTED, cursor="hand2")
        self.lbl_version.grid(row=1, column=gcol(1, 3), sticky=a_start())
        self._version_text = t("tagline", v=APP_VERSION)
        bind_click([self.lbl_version], self.check_updates_manual)
        Tooltip(self.lbl_version, t("check_updates_tip"))
        btn = icon_button(head, "menu" if i18n.RTL else "collapse", self.toggle_sidebar, size=30,
                          fg_color="transparent", border_color=SIDEBAR)
        btn.grid(row=0, column=gcol(2, 3), rowspan=2)
        Tooltip(btn, t("hide_panel_tip"))
        self.build_update_bar(head)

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
            fg_color=DEEP, selected_color=SEG_SELECTED, selected_hover_color=SEG_HOVER, unselected_color=DEEP,
            unselected_hover_color=HOVER, text_color=TEXT, corner_radius=8)
        self.seg_lang.set(i18n.LANGUAGES[i18n.LANG])
        self.seg_lang.pack(fill="x")

        # High contrast sits next to the language because it is the same kind of choice: a
        # whole-window preference, applied by relaunching rather than recolouring live widgets.
        # Its own row, because `side` is grid-managed: make_switch packs into its parent, so
        # handing it `side` directly dropped the switch at (16, 2) on top of the header.
        contrast_row = frame(side)
        contrast_row.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        self.sw_contrast = self.make_switch(contrast_row, t("opt_contrast"), t("opt_contrast_tip"),
                                            command=self.toggle_high_contrast)
        if self.high_contrast:
            self.sw_contrast.select()

        self.cli_pill = ctk.CTkFrame(side, corner_radius=10, border_width=1, height=40)
        self.cli_pill.grid(row=4, column=0, sticky="ew", padx=16, pady=(8, 16))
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

    def make_switch(self, parent, text, tip=None, command=None):
        row = frame(parent)
        row.pack(fill="x", padx=16, pady=2)
        lbl = label(row, text, 12, TEXT_2)
        lbl.pack(side=start(), pady=4)
        sw = ctk.CTkSwitch(row, text="", width=40, switch_width=36, switch_height=20, progress_color=ACCENT,
                           button_color=TEXT, button_hover_color="#FFFFFF", fg_color=BORDER_2)
        sw.pack(side=end())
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
                                       corner_radius=9, fg_color=GOOD_SOFT, hover_color=GOOD_HOVER,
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
            fg_color=DEEP, selected_color=SEG_SELECTED, selected_hover_color=SEG_HOVER, unselected_color=DEEP,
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
        # Connect to the best proven starred route rather than testing the whole list: the same
        # "just get me online" job Quick Find does, aimed at what this user already trusts.
        self.btn_connect_best = ctk.CTkButton(
            self.starred_tools, text=t("connect_best"), command=self.connect_best_starred,
            width=self.text_width(t("connect_best"), sans(12)) + 30, height=28,
            corner_radius=8, fg_color=GOOD_SOFT, hover_color=GOOD_HOVER, border_width=1,
            border_color=GOOD, text_color=GOOD_TEXT, font=sans(12, True))
        self.btn_connect_best.pack(side=start(), padx=pads(8, 0))
        Tooltip(self.btn_connect_best, t("connect_best_tip"))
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

        # Draw the table being opened if something changed while it was hidden. Starred also
        # redraws on every switch: its rows carry live pings, and the tab is small.
        dirty = self.__dict__.setdefault("_dirty_views", set())
        # Only when there is something to redraw. Starred is included because its rows carry live
        # pings, and that tab is small; the other two are pure tables and are skipped when clean.
        if name in self.VIEW_RENDERERS and (name in dirty or name == "Starred"):
            getattr(self, self.VIEW_RENDERERS[name])()
            dirty.discard(name)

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
        # ms=0 (or None) means 'stay until replaced or clicked', which is what a persistent
        # update banner needs. after(0, ...) would close it before it was ever drawn.
        if ms:
            self.after(int(ms), close)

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
        # What this run will actually do, not the size of the selection.
        self.lbl_prog_left.configure(text=t("tests_queued", n=num(self.pending_test_count())))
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
        self._maybe_verify_connection()
        self.after(1000, self._tick)

    CONNECTION_CHECK_SECONDS = 15

    def _maybe_verify_connection(self):
        """Clears the Connected pill when Windscribe has dropped the tunnel behind our back.

        The pill used to be set once and believed for ever: a tunnel killed by the client, the
        network or a laptop sleep still showed Connected hours later. This asks the CLI on a slow
        timer, on a daemon thread, and only while nothing else is using the client - a status
        call during a run would fight the worker for it.
        """
        if not self.connected_to or self.worker_running():
            return
        if self.__dict__.get("_conn_check_busy"):
            return                      # the previous probe has not answered yet
        now = time.time()
        last = self.__dict__.get("_conn_check_at", 0)
        if now - last < self.CONNECTION_CHECK_SECONDS:
            return
        self._conn_check_at = now
        self._conn_check_busy = True

        def probe():
            # probe_status, not run_cli: the latter shares the worker's output file and its
            # hang counter, so a slow poll would both corrupt a run's log and count towards
            # HUNG_TIMEOUT_STREAK. A stub without it falls back to the old call.
            probe_fn = getattr(self.worker, "probe_status", None)
            if probe_fn is not None:
                out = probe_fn(timeout=6)
            else:
                out = ""
                try:
                    _, out = self.worker.run_cli(["status"], timeout=8)
                except Exception:
                    out = ""
            self.post(self._connection_check_done, out)

        threading.Thread(target=probe, daemon=True).start()

    def _connection_check_done(self, out):
        """The CLI answered (or did not). Runs on the Tk thread."""
        self._conn_check_busy = False
        if self.worker_running():
            # A run started while the probe was in flight. Its answer describes the state before
            # that run and would now be wrong - the run owns the client and the pill.
            return
        if not out or not self.connected_to:
            return                      # no answer is not evidence of a drop
        if WindscribeWorker.is_disconnected_output(out):
            self.set_connected(None)
            self.log_message("Windscribe reports the tunnel is down; clearing the indicator.", "WARN")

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
        """Asks GitHub for the newest release. Silent unless `manual`.

        `retry_after_connect` exists because of this app's own audience: on a censored network
        api.github.com is unreachable until the VPN is up, so a failed quiet check is not an
        error - it just has to be tried again once a tunnel works.
        """
        if self.__dict__.get("_update_check_busy"):
            return
        self._update_check_busy = True
        if manual:
            self.toast(t("update_checking"), "info", ms=2500)

        def work():
            release, reason = _updater.check(APP_VERSION)
            self.post(self._update_checked, release, reason, manual, retry_after_connect)

        threading.Thread(target=work, daemon=True).start()

    def _update_checked(self, release, reason, manual, retry_after_connect):
        """Runs on the Tk thread."""
        self._update_check_busy = False
        if release is None:
            # A quiet check that fails is not news; it will be retried after a connection.
            if reason == "unreachable" and retry_after_connect:
                self.__dict__["_update_retry_pending"] = True
            self._set_version_indicator()          # nothing to offer: restore the plain version
            self.hide_update_pill()
            if manual:
                self.toast(t("update_uptodate", v=APP_VERSION) if reason in ("same", "older")
                           else t("update_unreachable"),
                           "success" if reason in ("same", "older") else "warn", ms=4200)
            return
        self.__dict__["_update_retry_pending"] = False
        self._pending_release = release
        version = release.get("tag_name", "")
        self._set_version_indicator(f"v{APP_VERSION} → {version}", ACCENT)

        if not _updater.can_self_update():
            # A source run cannot replace itself; offer the page instead of downloading 14 MB
            # the user would then have to unpack by hand.
            self.show_update_pill(t("update_pill_version", v=version), "release")
            return

        # Start it without being asked. The user's decision point is the restart, not the
        # download - and a toast here would interrupt a test run to announce a byte count.
        self.show_update_pill(t("update_pill_downloading", v=version), "downloading")
        self.download_update(quiet=True)

    def on_tunnel_connected(self):
        """A quiet check that could not reach GitHub gets one more try once a VPN is up."""
        if not self.__dict__.get("_update_retry_pending"):
            return
        self.__dict__["_update_retry_pending"] = False
        self._check_updates(manual=False, retry_after_connect=False)

    def download_update(self, quiet=False):
        """Stages the archive in the background; the pill becomes "restart to update".

        `quiet` is the automatic pass: it says nothing on success and nothing on failure, because
        the pill already shows where things stand. A user who clicked is owed an explanation, so
        quiet=False keeps the toasts.
        """
        release = self.__dict__.get("_pending_release")
        if not release:
            return
        if self.__dict__.get("_update_downloading"):
            return
        self._update_downloading = True
        if not quiet:
            self.toast(t("update_downloading"), "info", ms=4000)

        def work():
            ok = self._stage_release(release)
            self.post(self._update_staged, ok, release, quiet)

        threading.Thread(target=work, daemon=True).start()

    def _stage_release(self, release):
        """Downloads and unpacks on a worker thread. Never touches user data."""
        name = _updater.asset_name()
        if not name:
            return False
        asset = next((a for a in release.get("assets") or [] if a.get("name") == name), None)
        if not asset:
            return False
        blob_url = asset.get("browser_download_url")
        if not blob_url:
            return False
        fd, path = tempfile.mkstemp(prefix="ts_release_", suffix=".zip")
        os.close(fd)
        try:
            if not _updater.download_asset(blob_url, path):
                return False
            staged, got = _updater.stage(zip_path=path)
            self.__dict__["_staged_update"] = staged
            self.__dict__["_staged_names"] = got
            return bool(staged)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    def _update_staged(self, ok, release, quiet=False):
        """Runs on the Tk thread once staging has finished."""
        self._update_downloading = False
        version = release.get("tag_name", "")
        if not ok:
            # The pill is the retry: one click asks again, and that click is not quiet.
            self.show_update_pill(t("update_pill_version", v=version), "retry")
            if not quiet:
                self.toast(t("update_download_failed"), "error", ms=6000)
            return
        if not _updater.can_self_update():
            # Running from source: replacing main.py's folder is not this button's business.
            self.show_update_pill(t("update_pill_version", v=version), "release")
            return
        self._set_version_indicator(f"v{APP_VERSION} → {version}", GOOD)
        self.show_update_pill(t("restart_to_update_pill"), "ready")
        self.toast(t("update_ready", v=version), "success",
                   action=self.restart_to_update, action_text=t("restart_to_update"), ms=0)

    def restart_to_update(self):
        """Saves settings and hands over to the detached swap script."""
        staged = self.__dict__.get("_staged_update")
        if not staged:
            return
        if self.worker_running():
            # The script waits for this PID; killing a run to install an update is not a trade the
            # user asked for, and the banner stays up so the click is not lost.
            self.toast(t("update_busy"), "warn", ms=5000)
            return
        try:
            _updater.close_other_instances()
        except Exception:
            pass
        script = _updater.stage_windows_swap(staged)
        if not script or not _updater.launch_swap(script):
            self.toast(t("update_download_failed"), "error", ms=6000)
            return
        self._updating = True
        self.on_close()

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
                self._refresh_view("Results")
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

    #: view name -> the method that draws it. Only tables are lazy; stats and insights are a
    #: handful of labels and stay up to date regardless of which tab is open.
    VIEW_RENDERERS = {
        "Results": "render_results",
        "Best routes": "render_best",
        "Starred": "render_starred",
    }

    def _refresh_view(self, name):
        """Draws `name` if it is on screen, otherwise marks it for the next visit.

        `view` is read through __dict__ on purpose: a test stub subclassing App without building a
        window has no `view`, and plain attribute access would fall through to Tk's __getattr__,
        which recurses on a widget that was never initialised.
        """
        view = self.__dict__.get("view")
        if name == view:
            getattr(self, self.VIEW_RENDERERS[name])()
            self.__dict__.setdefault("_dirty_views", set()).discard(name)
        else:
            self.__dict__.setdefault("_dirty_views", set()).add(name)

    def render_data(self):
        """Refreshes the shared panels and whichever table is actually visible.

        The hidden tables are marked dirty instead of rebuilt. `set_view` draws a dirty table when
        the user switches to it, so the cost lands on the switch rather than on every finished
        route - and a route finishing never pays for three Treeviews nobody can see.
        """
        view = self.__dict__.get("view")
        dirty = self.__dict__.setdefault("_dirty_views", set())
        for name, method in self.VIEW_RENDERERS.items():
            if name == view:
                getattr(self, method)()
                dirty.discard(name)
            else:
                dirty.add(name)
        self.render_stats()
        self.render_insights()
        if not self.worker_running():
            self.render_hero()

    def best_routes(self):
        return diag.rank_best_routes(self.results, per_country=self.__dict__.get("best_per_country", False))

    def toggle_best_per_country(self):
        self.best_per_country = bool(self.sw_best_country.get())
        self.save_all_config()
        # The switch lives on this tab, so the table is redrawn now: the user is watching it.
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
        """Per-protocol success rates, updating the rows in place.

        This used to destroy and recreate every row on each finished test. During a sweep that is
        thousands of widget creations, all to change one percentage - so the rows are built once per
        protocol and only their text, colour and bar width move afterwards.
        """
        stats = {}
        for r in self.results:
            s = stats.setdefault(r["proto"], [0, 0])
            s[1] += 1
            if r["status"] == "SUCCESS":
                s[0] += 1

        rows = self.__dict__.setdefault("_insight_rows", {})
        empty = rows.get(None)

        if not stats:
            for key, widgets in list(rows.items()):
                if key is not None:
                    widgets["row"].pack_forget()
            if empty is None:
                empty = label(self.works_rows, t("works_empty"), 11, MUTED, wraplength=250)
                rows[None] = empty
            empty.pack(anchor=a_start(), fill="x")
            self._render_tip(stats)
            return

        if empty is not None:
            empty.pack_forget()

        ordered = sorted(stats.items(), key=lambda kv: -kv[1][0] / kv[1][1])
        for proto, (ok, total) in ordered:
            rate = ok / total
            entry = rows.get(proto)
            if entry is None:
                row = frame(self.works_rows, fg_color=CARD)
                top = frame(row, fg_color=CARD)
                top.pack(fill="x")
                name_lbl = label(top, PROTO_NAMES.get(proto, proto), 12)
                name_lbl.pack(side=start())
                rate_lbl = label(top, "", font=mono(11))
                rate_lbl.pack(side=end())
                count_lbl = label(top, "", font=mono(11), text_color=MUTED)
                count_lbl.pack(side=end(), padx=pads(0, 10))
                bar = Bar(row, BORDER, rate_color(rate), height=6, corner_radius=3)
                bar.show(rate)
                bar.pack(fill="x", pady=(4, 0))
                entry = {"row": row, "rate": rate_lbl, "count": count_lbl, "bar": bar}
                rows[proto] = entry

            entry["rate"].configure(text=f"{rate:.0%}")
            entry["count"].configure(text=f"{ok}/{total}")
            # The colour is the tier, and the bar carries it; only touch it when the tier moves.
            colour = rate_color(rate)
            if entry.get("colour") != colour:
                entry["colour"] = colour
                try:
                    entry["bar"].configure(fg_color=colour)
                except (tk.TclError, AttributeError):
                    pass
            try:
                entry["bar"].show(rate)
            except (tk.TclError, AttributeError):
                pass

        # Anything no longer in the data (a cleared run) is parked, not rebuilt later.
        for proto, entry in list(rows.items()):
            if proto is not None and proto not in stats:
                entry["row"].pack_forget()
                del rows[proto]

        # Keep the visible order matching the ranking without churning unchanged slots.
        desired = [rows[p]["row"] for p, _ in ordered]
        try:
            current = list(self.works_rows.pack_slaves())
        except Exception:
            current = None
        if current != desired:
            if current is not None:
                for w in current:
                    w.pack_forget()
            for w in desired:
                w.pack(fill="x", pady=(0, 10))

        self._render_tip(stats)

    def _render_tip(self, stats):
        """The "these protocols are struggling" hint, shown only when it has something to say."""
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
        # The user acted on the starred list itself, so its table is redrawn now rather
        # than waiting for a switch - that is the feedback the click is supposed to give.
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
        self._refresh_view("Results")
        self._refresh_view("Starred")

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

    def toggle_high_contrast(self):
        """Save the palette choice and relaunch, exactly like changing the language.

        Refusing while a run is in progress is the important half: a relaunch would kill it.
        """
        wanted = bool(self.sw_contrast.get())
        if wanted == self.high_contrast:
            return
        if self.worker.running:
            self.sw_contrast.select() if self.high_contrast else self.sw_contrast.deselect()
            self.toast(t("lang_busy"), "warn")
            return
        self.config_data["high_contrast"] = wanted
        self.high_contrast = wanted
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
        """The scope as configured, before "Skip already tested" takes anything out of it."""
        return len(self.scope_locations()) * sum(len(p) for p in self.get_plan().values())

    def pending_test_count(self):
        """What a run would actually execute right now.

        With "Skip already tested" on, the number on the Start button has to be the number of
        tests that will run, not the size of the selection - otherwise the button promises 7,128
        tests and the run does 40. The already-tested set comes back in one query; the loop is
        over the scope, not over the database.
        """
        if not self.sw_resume.get():
            return self.test_count()
        db = getattr(self, "db", None) or getattr(getattr(self, "worker", None), "db", None)
        tested_keys = getattr(db, "tested_route_keys", None)
        if tested_keys is None:
            return self.test_count()        # a stub, or a database older than this method
        try:
            tested = tested_keys()
        except Exception:
            return self.test_count()
        plan = self.get_plan()
        remaining = 0
        for loc in self.scope_locations():
            for proto, ports in plan.items():
                for port in ports:
                    if (loc.get("location", ""), loc["city"], loc["country"],
                            proto, int(port)) not in tested:
                        remaining += 1
        return remaining

    def on_resume_toggle(self):
        """Toggling "Skip already tested" changes what Start will run, so say so at once."""
        self.update_scope_preview(user_change=True)
        self.save_all_config()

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
        # The user acted on the starred list itself, so its table is redrawn now rather
        # than waiting for a switch - that is the feedback the click is supposed to give.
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

    def connect_best_starred(self):
        """Connect to the best starred route instead of testing them all.

        Three tiers, because each one answers a different question. Results first: they are this
        session's live measurements. Then starred entries that succeeded before, ranked by the ping
        saved in config.json - the only evidence left after "Start fresh" clears the results table,
        and without this the order would collapse to however the user happened to star them.
        Finally the untested and previously failed ones, so a stale entry still gets a chance
        rather than being excluded outright.
        """
        if self.worker.running:
            return
        starred = self.valid_starred()
        if not starred:
            self.toast(t("favourite_no_route"), "warn", ms=4200)
            return

        def rkey(row):
            return (row.get("city", ""), row.get("node", ""), row.get("proto", ""),
                    int(row.get("port") or 0))

        by_route = {rkey(r): r for r in starred}
        ordered, used = [], set()

        def take(row):
            key = rkey(row)
            if key in by_route and key not in used:
                used.add(key)
                ordered.append(by_route[key])

        for row in diag.rank_best_routes(self.results):
            take(row)
        for row in diag.rank_best_routes(starred):
            take(row)
        for r in starred:
            take(r)

        routes = [{"city": r.get("city", ""), "node": r.get("node", ""),
                   "country": r.get("country", ""), "proto": r["proto"], "port": int(r["port"]),
                   "is_free": bool(r.get("is_free"))} for r in ordered]
        if not routes:
            self.toast(t("nothing_to_test"), "warn", ms=3600)
            return

        self.reload_results_table()
        self._testing_starred = True
        # The order IS the feature here. chaos_mode would shuffle the ranked starred routes and
        # spend the run on a slow one, which is the opposite of "connect to the best".
        self.start_job(routes=routes, force_stop_on_success=True,
                       overrides={"chaos_mode": False})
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
            self._refresh_view("Starred")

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
            self._refresh_view("Starred")
            self._refresh_view("Results")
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
        # The headline number follows "Skip already tested": it is what Start will run.
        tests = self.pending_test_count()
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
        if hasattr(self, "btn_connect_best"):
            self.btn_connect_best.configure(state="disabled" if running else "normal")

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
        # Routes that have carried traffic before are tried first - on a network that has been
        # used before, yesterday's working tunnel beats a diagonal guess. History only reorders
        # the budget; it never bypasses the account check, because is_free comes from the
        # current server list.
        history = diag.rank_history_for_quick_find(self.results, self.starred, self.locations)
        routes = diag.build_diagonal_quick_routes(self.locations, self.locations, combos,
                                                 mix_tiers=True, history_routes=history)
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
        if ok:
            # Whatever blocked GitHub is likely gone now that a tunnel works.
            self.on_tunnel_connected()
        if self.run:
            self.run.update(finished=datetime.datetime.now(), stopped=stopped, kept=kept_connection)
        self.title(APP_NAME)
        self.set_running_ui(False)
        self.render_header()
        self.render_data()
        # These routes have verdicts now, so with "Skip already tested" on there is less to do.
        self.update_scope_preview()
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
            # That route now has a verdict, so the Start button's count is stale by one.
            self.update_scope_preview()
        if connected:
            self.set_connected(f"{where} · {route}")
            self.on_tunnel_connected()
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
        # The quiet refresh used to swap the list and stop there, so every key, the selection and
        # the scope count still described the previous list - a server added by the download was
        # untickable until the next restart, and a removed one stayed in the selection.
        old_keys = self.all_keys
        self.all_keys = {loc_key(l) for l in fresh}
        self.selected_keys &= self.all_keys
        self.refresh_locations_info()
        self.render_header()
        self.update_scope_preview()
        self.log_message(t("locations_refreshed", n=num(len(fresh))), "INFO")
        if old_keys != self.all_keys:
            self.save_all_config()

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
        try:
            self.worker.cleanup()
        except Exception:
            pass        # closing must never fail on tidying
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
    app.schedule_update_check()
    if swap_locked:
        app.after(600, lambda: app.toast(t("update_swap_locked"), "warn", ms=9000))
    app.mainloop()
    if app.relaunch:
        # The new language changes the whole layout direction, so the window is rebuilt from scratch.
        restart()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
