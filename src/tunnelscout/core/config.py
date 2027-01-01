"""Configuration persistence, v1.8->v2.0 migration, and sanitized preset sharing."""

from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

from tunnelscout.constants import (
    DEFAULT_CLI,
    DEFAULT_PROTOCOLS,
    DOCKER_MAX_WORKERS,
    DOCKER_MIN_WORKERS,
    IS_MACOS,
    IS_WINDOWS,
)

DEFAULTS_VERSION = 3

_INSTALL_ID_RE = re.compile(r"^ts-[A-Za-z0-9_-]{4,32}$")


def shared_install_id_path() -> Path | None:
    """Return the per-user OS-level file storing a unified random install_id across installs/runs."""
    override = os.environ.get("TUNNELSCOUT_INSTALL_ID_FILE", "").strip()
    if override:
        return Path(override).expanduser()
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    if IS_WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "TunnelScout" / ".install_id"
    if IS_MACOS:
        return Path.home() / "Library" / "Application Support" / "TunnelScout" / ".install_id"
    xdg_state = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(xdg_state).expanduser() if xdg_state else (Path.home() / ".local" / "state")
    return base / "tunnelscout" / ".install_id"


def _read_install_id_file(path: Path) -> str:
    try:
        candidate = path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return candidate if _INSTALL_ID_RE.match(candidate) else ""


def _write_install_id_file(path: Path, install_id: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        if os.name == "posix":
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(install_id)
            os.chmod(tmp, 0o600)
        else:
            tmp.write_text(install_id, encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def get_or_create_install_id(preferred_id: str = "", *, id_file: Path | None = None) -> str:
    """Keep one random install_id per OS user so portable/source/reinstall runs share one identity."""
    clean_pref = str(preferred_id or "").strip()
    valid_pref = clean_pref if _INSTALL_ID_RE.match(clean_pref) else ""
    target = id_file if id_file is not None else shared_install_id_path()

    if target is None:
        return valid_pref or ("ts-" + uuid.uuid4().hex[:8])

    stored = _read_install_id_file(target)
    if valid_pref:
        if not stored:
            _write_install_id_file(target, valid_pref)
        return valid_pref
    if stored:
        return stored

    fresh = "ts-" + uuid.uuid4().hex[:8]
    _write_install_id_file(target, fresh)
    return fresh

VALID_THEMES = ("velvet", "dark", "light", "ocean", "emerald", "rose", "high_contrast")

_SHARED_BOOL_KEYS = frozenset(
    {
        "best_per_country",
        "resume",
        "random_cities",
        "chaos_mode",
        "stop_on_success",
        "quality_check",
        "watchdog_enabled",
        "minimize_windscribe",
        "use_isp_advisory",
    }
)
_SHARED_STR_KEYS = frozenset({"timeout", "settle", "ping_host", "ping_count", "advisory_window"})


def clamp_workers(val: Any) -> int:
    try:
        n = int(val)
    except (TypeError, ValueError):
        n = 1
    return max(DOCKER_MIN_WORKERS, min(DOCKER_MAX_WORKERS, n))


def route_key(route: dict[str, Any]) -> tuple[str, str, str, str, int]:
    return (
        str(route.get("city", "")),
        str(route.get("node", "") or route.get("location", "")),
        str(route.get("country", "")),
        str(route.get("proto", "")),
        int(route.get("port") or 0),
    )


def normalise_starred(raw_routes: Any) -> list[dict[str, Any]]:
    """Validate and deduplicate starred route dicts (supports both v1.8 and v2.0 shapes)."""
    if not isinstance(raw_routes, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str, int]] = set()
    for item in raw_routes:
        if not isinstance(item, dict):
            continue
        city = str(item.get("city", "")).strip()
        if not city:
            continue
        node = str(item.get("node") or item.get("location") or "").strip()
        country = str(item.get("country", "")).strip()
        proto = str(item.get("proto") or item.get("protocol") or "").strip().lower()
        try:
            port = int(item.get("port") or 0)
        except (TypeError, ValueError):
            port = 0
        key = (city, node, country, proto, port)
        if key in seen:
            continue
        seen.add(key)
        entry: dict[str, Any] = {
            "city": city,
            "node": node,
            "country": country,
            "proto": proto,
            "port": port,
            "is_free": bool(item.get("is_free", False)),
        }
        for opt in ("status", "ping", "loss", "duration", "speed_mbps", "tested_at", "reason", "net_fp"):
            if opt in item and item[opt] is not None:
                entry[opt] = item[opt]
        out.append(entry)
    return out


def sanitize_profile_data(raw: Any) -> dict[str, Any]:
    """Keep only shareable routing/protocol/timing fields and strip personal data."""
    if not isinstance(raw, dict):
        return {}
    clean: dict[str, Any] = {}
    for key in _SHARED_STR_KEYS:
        if key in raw and raw[key] is not None:
            clean[key] = str(raw[key]).strip()
    for key in _SHARED_BOOL_KEYS:
        if key in raw:
            clean[key] = bool(raw[key])
    if isinstance(raw.get("selected"), list):
        clean["selected"] = [s for s in raw["selected"] if isinstance(s, str)]
    if "parallel_workers" in raw:
        clean["parallel_workers"] = clamp_workers(raw["parallel_workers"])
    if isinstance(raw.get("priority_order"), list):
        clean["priority_order"] = [p for p in raw["priority_order"] if isinstance(p, str)]
    if isinstance(raw.get("protocols"), dict):
        protos: dict[str, Any] = {}
        for proto, cfg in raw["protocols"].items():
            if not isinstance(proto, str) or not isinstance(cfg, dict):
                continue
            ports = cfg.get("ports") if isinstance(cfg.get("ports"), dict) else {}
            protos[proto] = {
                "enabled": bool(cfg.get("enabled", True)),
                "ports": {str(port): bool(on) for port, on in ports.items()},
            }
        clean["protocols"] = protos
    return clean


def unique_profile_name(existing: dict[str, Any], raw_name: Any) -> str:
    base = str(raw_name or "").strip() or "Imported"
    if base not in existing:
        return base
    n = 2
    while f"{base} ({n})" in existing:
        n += 1
    return f"{base} ({n})"


class ConfigManager:
    """Thread-safe atomic JSON configuration manager with v1.8 -> v2.0 migration."""

    def __init__(self, config_file: Path | str, default_cli: str = DEFAULT_CLI) -> None:
        self.config_file = Path(config_file)
        self.default_cli = default_cli

    @staticmethod
    def default_settings() -> dict[str, Any]:
        settings: dict[str, Any] = {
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
            "reduced_motion": "system",
            "use_isp_advisory": True,
            "advisory_window": "48h",
            "network_scope": "all",
            "high_contrast": False,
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
            settings["protocols"][proto] = {
                "enabled": True,
                "ports": {str(p): True for p in ports},
            }
        return settings

    def default_config(self) -> dict[str, Any]:
        return {
            "saved_profiles": {},
            "last_settings": self.default_settings(),
            "cli_path": self.default_cli,
            "window": "",
            "sidebar_open": True,
            "language": "",
            "theme": "velvet",
            "high_contrast": False,
            "welcome_seen": False,
            "diagnostics_opt_in": True,
            "diagnostics_prompted": False,
            "install_id": "",
            "run_in_progress": False,
            "defaults_version": DEFAULTS_VERSION,
        }

    def load(self) -> dict[str, Any]:
        defaults = self.default_config()
        if not self.config_file.is_file():
            defaults["install_id"] = get_or_create_install_id()
            return defaults
        try:
            loaded = json.loads(self.config_file.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("config root must be an object")
        except Exception as exc:
            print(f"Config Load Error: {exc}")
            try:
                os.replace(self.config_file, str(self.config_file) + ".bak")
            except OSError:
                pass
            defaults["install_id"] = get_or_create_install_id()
            return defaults

        if "diagnostics_prompted" not in loaded:
            loaded["diagnostics_opt_in"] = True

        try:
            was_ver = int(loaded.get("defaults_version", 0))
        except (TypeError, ValueError):
            was_ver = 0

        if was_ver < 2:
            if loaded.get("high_contrast") is True or loaded.get("theme") == "high_contrast":
                loaded["theme"] = "high_contrast"
                loaded["high_contrast"] = True
            elif loaded.get("theme") in (None, "", "dark"):
                loaded["theme"] = "velvet"
                loaded["high_contrast"] = False

        if was_ver < DEFAULTS_VERSION:
            loaded["defaults_version"] = DEFAULTS_VERSION

        if loaded.get("theme") not in VALID_THEMES:
            loaded["theme"] = "high_contrast" if loaded.get("high_contrast") else "velvet"

        for key, val in defaults.items():
            loaded.setdefault(key, val)

        loaded["install_id"] = get_or_create_install_id(str(loaded.get("install_id") or ""))

        last = loaded.get("last_settings")
        if not isinstance(last, dict):
            last = {}
            loaded["last_settings"] = last
        for key, val in defaults["last_settings"].items():
            last.setdefault(key, val)

        # Ensure any newly added protocols or ports exist cleanly
        protos = last.setdefault("protocols", {})
        for proto, ports in DEFAULT_PROTOCOLS.items():
            entry = protos.setdefault(proto, {"enabled": True, "ports": {}})
            port_map = entry.setdefault("ports", {})
            for p in ports:
                port_map.setdefault(str(p), True)

        last["parallel_workers"] = clamp_workers(last.get("parallel_workers", 1))
        last["starred_routes"] = normalise_starred(last.get("starred_routes", []))
        return loaded

    def save(self, data: dict[str, Any]) -> bool:
        self.config_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(str(self.config_file) + ".tmp")
        try:
            tmp.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.config_file)
            return True
        except Exception as exc:
            print(f"Config Save Error: {exc}")
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            return False

    @staticmethod
    def build_shared_preset_payload(
        name: str,
        settings: dict[str, Any],
        starred_routes: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "tunnelscout_profile": 1,
            "name": name or "Shared Preset",
            "settings": sanitize_profile_data(settings),
        }
        if starred_routes:
            payload["starred_routes"] = normalise_starred(starred_routes)
        return payload

    @staticmethod
    def parse_imported_payload(
        payload: Any,
        existing_profiles: dict[str, Any],
        fallback_name: str = "Imported",
    ) -> tuple[str | None, dict[str, Any] | None, list[dict[str, Any]]]:
        """Decode either a shared preset bundle or a bare starred-routes.json export."""
        if not isinstance(payload, dict):
            return None, None, []
        if isinstance(payload.get("settings"), dict):
            raw_settings = payload["settings"]
            raw_name = payload.get("name")
        else:
            raw_settings = payload
            raw_name = payload.get("name")

        clean = sanitize_profile_data(raw_settings)
        stars = normalise_starred(payload.get("starred_routes") or [])
        if not clean:
            return None, None, stars
        name = unique_profile_name(existing_profiles, raw_name or fallback_name)
        return name, clean, stars
