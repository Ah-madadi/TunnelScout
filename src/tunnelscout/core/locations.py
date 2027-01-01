"""Windscribe server list (locations.json) loader and mirror-aware updater."""

from __future__ import annotations

import datetime
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from tunnelscout import APP_NAME, APP_VERSION
from tunnelscout.constants import (
    LOCATIONS_GITHUB_API,
    LOCATIONS_MAX_BYTES,
    LOCATIONS_MIRRORS,
    LOCATIONS_URL,
)
from tunnelscout.core.network import build_ssl_context


class LocationManager:
    """Loads, validates, and updates Windscribe server lists with censored-network mirrors."""

    def __init__(
        self,
        locations_file: Path | str,
        fetcher: Callable[[str], bytes] | None = None,
    ) -> None:
        self.locations_file = Path(locations_file)
        self._fetcher = fetcher

    def load_locations(self) -> list[dict[str, Any]]:
        locations: list[dict[str, Any]] = []
        if not self.locations_file.is_file():
            return locations
        try:
            raw = json.loads(self.locations_file.read_text(encoding="utf-8"))
            for _, entry in raw.get("data", {}).get("locations", {}).items():
                country = (entry.get("name") or "Unknown").strip()
                country_code = (entry.get("country_code") or "").strip().lower()
                continent = (entry.get("continent") or "Unknown").strip()

                for pop in entry.get("pops", []):
                    if pop.get("status", 1) != 1:
                        continue
                    pop_name = (pop.get("name") or "").strip()
                    if not pop_name:
                        continue
                    if " - " in pop_name:
                        city, location = pop_name.split(" - ", 1)
                    else:
                        city, location = pop_name, ""
                    locations.append(
                        {
                            "city": city.strip(),
                            "location": location.strip(),
                            "country": country,
                            "country_code": country_code,
                            "continent": continent,
                            "is_free": pop.get("is_premium") == 0,
                        }
                    )
        except Exception as exc:
            print(f"Locations Load Error: {exc}")
        return locations

    def _fetch_locations(self, url: str) -> bytes:
        if self._fetcher is not None:
            raw = self._fetcher(url)
        else:
            headers = {
                "User-Agent": f"{APP_NAME}/{APP_VERSION}",
                "Accept": "application/json",
            }
            parsed = urllib.parse.urlsplit(url)
            if parsed.scheme == "https" and parsed.hostname == "api.windscribe.com":
                headers["Authorization"] = "Bearer 1234"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=20, context=build_ssl_context()) as resp:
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
    def _last_modified(url: str) -> datetime.datetime | None:
        try:
            req = urllib.request.Request(
                url,
                method="HEAD",
                headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}", "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=15, context=build_ssl_context()) as resp:
                raw = resp.headers.get("Last-Modified")
            if raw:
                return datetime.datetime.strptime(raw, "%a, %d %b %Y %H:%M:%S %Z")
        except Exception:
            pass
        return None

    @classmethod
    def _mirror_source_time(cls) -> datetime.datetime | None:
        try:
            req = urllib.request.Request(
                LOCATIONS_GITHUB_API,
                headers={
                    "User-Agent": f"{APP_NAME}/{APP_VERSION}",
                    "Accept": "application/vnd.github+json",
                },
            )
            with urllib.request.urlopen(req, timeout=15, context=build_ssl_context()) as resp:
                payload = json.loads(resp.read(65536).decode("utf-8", "replace"))
            stamp = payload[0]["commit"]["committer"]["date"]
            return datetime.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            pass
        for url in (LOCATIONS_MIRRORS[1], LOCATIONS_MIRRORS[0]):
            stamp = cls._last_modified(url)
            if stamp is not None:
                return stamp
        return None

    def _local_stamp(self) -> datetime.datetime | None:
        try:
            return datetime.datetime.fromtimestamp(
                self.locations_file.stat().st_mtime, datetime.timezone.utc
            ).replace(tzinfo=None)
        except OSError:
            return None

    def _install(self, raw: bytes) -> None:
        self.locations_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(str(self.locations_file) + ".tmp")
        tmp.write_bytes(raw)
        os.replace(tmp, self.locations_file)

    def download(self) -> None:
        try:
            self._install(self._fetch_locations(LOCATIONS_URL))
            return
        except Exception as api_error:
            primary_error = api_error

        local = self._local_stamp()
        remote = self._mirror_source_time()
        if remote is not None and local is not None and local >= remote:
            raise RuntimeError(
                f"windscribe.com is unreachable and the GitHub copy is not newer "
                f"({remote:%Y-%m-%d %H:%M} UTC vs your {local:%Y-%m-%d %H:%M} UTC); keeping your list"
            )

        last_error: Exception = primary_error
        for url in LOCATIONS_MIRRORS:
            try:
                self._install(self._fetch_locations(url))
                return
            except Exception as exc:
                last_error = exc
        raise last_error

    def last_updated(self) -> datetime.datetime | None:
        try:
            return datetime.datetime.fromtimestamp(self.locations_file.stat().st_mtime)
        except OSError:
            return None
