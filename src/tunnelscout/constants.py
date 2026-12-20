"""Application constants, URLs, protocol defaults, and Dual-Mode path resolution."""

from __future__ import annotations

import os
import platform
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from tunnelscout import APP_NAME, APP_VERSION

IS_WINDOWS = platform.system() == "Windows"
IS_LINUX = platform.system() == "Linux"
IS_MACOS = platform.system() == "Darwin"

REPO_URL = "https://github.com/Ah-madadi/TunnelScout"
RELEASES_LATEST_API = "https://api.github.com/repos/Ah-madadi/TunnelScout/releases/latest"
RELEASES_PAGE_URL = "https://github.com/Ah-madadi/TunnelScout/releases/latest"
WINDSCRIBE_REFERRAL_URL = "https://windscribe.com/yo/dblis5jh"

TELEMETRY_URL = "https://tunnelscout-telemetry.aleoh1381.workers.dev/telemetry"
ADVISORY_URL = "https://tunnelscout-telemetry.aleoh1381.workers.dev/advisory"

LOCATIONS_URL = "https://api.windscribe.com/WebsiteStatus"
LOCATIONS_MIRRORS = (
    "https://raw.githubusercontent.com/Ah-madadi/TunnelScout/main/locations.json",
    "https://cdn.jsdelivr.net/gh/Ah-madadi/TunnelScout@main/locations.json",
)
LOCATIONS_GITHUB_API = "https://api.github.com/repos/Ah-madadi/TunnelScout/commits?path=locations.json&per_page=1"
LOCATIONS_MAX_BYTES = 10 * 1024 * 1024

DEFAULT_CLI = r"C:\Program Files\Windscribe\windscribe-cli.exe" if IS_WINDOWS else "windscribe-cli"
DEFAULT_CLIENT_LOG = (
    os.path.expandvars(r"%LOCALAPPDATA%\Windscribe\Windscribe2\client.log")
    if IS_WINDOWS
    else (
        str(Path.home() / ".local" / "share" / "Windscribe" / "Windscribe2" / "client.log")
        if IS_LINUX
        else str(Path.home() / "Library" / "Application Support" / "Windscribe" / "Windscribe2" / "client.log")
    )
)

PROTO_NAMES: dict[str, str] = {
    "wireguard": "WireGuard",
    "ikev2": "IKEv2",
    "udp": "UDP",
    "tcp": "TCP",
    "stealth": "Stealth",
    "wstunnel": "WStunnel",
}

DEFAULT_PROTOCOLS: dict[str, list[int]] = {
    "wireguard": [443, 80, 53, 123, 1194, 65142],
    "ikev2": [500],
    "udp": [443, 80, 53, 123, 1194, 54783],
    "tcp": [443, 587, 21, 22, 80, 123, 143, 3306, 8080, 54783, 1194],
    "stealth": [443, 587, 21, 22, 80, 123, 143, 3306, 8080, 54783, 8443],
    "wstunnel": [443],
}

MAX_STUCK_RECOVERIES = 3
HUNG_TIMEOUT_STREAK = 2
DROPPED_REQUEST_GRACE = 6
CONNECT_GRACE_SECONDS = 4
TUNNEL_TEST_GRACE = 20
MAX_ROUTE_SECONDS = 120
DROPPED_SERVER_READS = 3
LOG_MAX_BYTES = 2 * 1024 * 1024
DOCKER_MIN_WORKERS = 1
DOCKER_MAX_WORKERS = 4


@dataclass(frozen=True)
class AppPaths:
    """Resolved runtime directories supporting both portable and system-installed modes."""

    app_dir: Path
    data_dir: Path
    assets_dir: Path
    bundled_locations: Path
    config_file: Path
    db_file: Path
    locations_file: Path
    reports_dir: Path
    log_file: Path
    portable: bool


def _detect_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    # Source tree: src/tunnelscout/constants.py -> project root
    return Path(__file__).resolve().parents[2]


def _detect_assets_dir(app_dir: Path) -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / "assets"
        if cand.is_dir():
            return cand
    for cand in (
        app_dir / "assets",
        app_dir.parent / "Resources" / "assets",  # macOS .app bundle
        app_dir.parent / "share" / "tunnelscout" / "assets",  # Linux AppImage / .deb
        Path(__file__).resolve().parents[2] / "assets",
    ):
        if cand.is_dir():
            return cand
    return app_dir / "assets"


def _os_user_data_dir() -> Path:
    override = os.environ.get("TUNNELSCOUT_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if IS_WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / APP_NAME
    if IS_MACOS:
        return Path.home() / "Library" / "Application Support" / APP_NAME
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".local" / "share")
    return base / APP_NAME


def _is_writable_dir(path: Path) -> bool:
    try:
        return path.is_dir() and os.access(path, os.W_OK)
    except OSError:
        return False


def resolve_app_paths(data_dir_override: Path | str | None = None) -> AppPaths:
    """Resolve runtime paths cleanly for Portable, Source, Inno Setup, AppImage, .deb, and .app.

    Portable mode activates when `data_dir_override` is not set AND either:
      - running directly from source checkout, OR
      - a `.portable` marker file or `config.json` already exists next to the executable
        and the folder is writable.
    Otherwise standard OS user data directory is used, automatically importing v1.8 user files
    if present beside the executable on first v2 launch.
    """
    app_dir = _detect_app_dir()
    assets_dir = _detect_assets_dir(app_dir)

    bundled_loc = app_dir / "locations.json"
    if not bundled_loc.is_file():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass and (Path(meipass) / "locations.json").is_file():
            bundled_loc = Path(meipass) / "locations.json"
        elif (app_dir.parent / "Resources" / "locations.json").is_file():
            bundled_loc = app_dir.parent / "Resources" / "locations.json"
        elif (app_dir.parent / "share" / "tunnelscout" / "locations.json").is_file():
            bundled_loc = app_dir.parent / "share" / "tunnelscout" / "locations.json"

    if data_dir_override is not None:
        data_dir = Path(data_dir_override).expanduser().resolve()
        portable = False
    else:
        from_source = not getattr(sys, "frozen", False)
        in_inno_install = IS_WINDOWS and (
            (app_dir / "unins000.exe").is_file() or (app_dir / "unins001.exe").is_file()
        )
        portable_marker = (app_dir / ".portable").exists() or (
            not in_inno_install and (app_dir / "config.json").exists() and _is_writable_dir(app_dir)
        )
        # Never treat AppImage mount or macOS .app/Contents/MacOS as portable unless explicit .portable
        in_appimage = bool(os.environ.get("APPIMAGE"))
        in_macos_bundle = IS_MACOS and ".app/Contents/MacOS" in str(app_dir).replace("\\", "/")
        if (from_source or portable_marker) and not in_appimage and not in_macos_bundle and _is_writable_dir(app_dir):
            data_dir = app_dir
            portable = True
        else:
            data_dir = _os_user_data_dir()
            portable = False

    data_dir.mkdir(parents=True, exist_ok=True)
    locations_file = data_dir / "locations.json"
    if not locations_file.exists() and bundled_loc.is_file() and bundled_loc.resolve() != locations_file.resolve():
        try:
            shutil.copy2(bundled_loc, locations_file)
        except OSError:
            pass

    # One-time v1.8 -> v2.0 data import when transitioning from writable app_dir to OS data_dir.
    if data_dir_override is None and not portable and data_dir != app_dir:
        for fname in ("config.json", "windscribe_results.db"):
            src = app_dir / fname
            dst = data_dir / fname
            if src.is_file() and not dst.exists():
                try:
                    shutil.copy2(src, dst)
                except OSError:
                    pass

    return AppPaths(
        app_dir=app_dir,
        data_dir=data_dir,
        assets_dir=assets_dir,
        bundled_locations=bundled_loc,
        config_file=data_dir / "config.json",
        db_file=data_dir / "windscribe_results.db",
        locations_file=locations_file,
        reports_dir=data_dir / "reports",
        log_file=data_dir / "tunnelscout.log",
        portable=portable,
    )


__all__ = [
    "ADVISORY_URL",
    "APP_NAME",
    "APP_VERSION",
    "AppPaths",
    "CONNECT_GRACE_SECONDS",
    "DEFAULT_CLI",
    "DEFAULT_CLIENT_LOG",
    "DEFAULT_PROTOCOLS",
    "DOCKER_MAX_WORKERS",
    "DOCKER_MIN_WORKERS",
    "DROPPED_REQUEST_GRACE",
    "DROPPED_SERVER_READS",
    "HUNG_TIMEOUT_STREAK",
    "IS_LINUX",
    "IS_MACOS",
    "IS_WINDOWS",
    "LOCATIONS_GITHUB_API",
    "LOCATIONS_MAX_BYTES",
    "LOCATIONS_MIRRORS",
    "LOCATIONS_URL",
    "LOG_MAX_BYTES",
    "MAX_ROUTE_SECONDS",
    "MAX_STUCK_RECOVERIES",
    "PROTO_NAMES",
    "RELEASES_LATEST_API",
    "RELEASES_PAGE_URL",
    "REPO_URL",
    "TELEMETRY_URL",
    "TUNNEL_TEST_GRACE",
    "WINDSCRIBE_REFERRAL_URL",
    "resolve_app_paths",
]
