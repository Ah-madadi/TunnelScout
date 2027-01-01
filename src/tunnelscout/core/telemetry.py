"""Opt-in telemetry client and anonymized ISP protocol:port advisory client."""

from __future__ import annotations

import datetime
import json
import os
import re
import ssl
import threading
import urllib.request
from pathlib import Path
from typing import Any, Callable

from tunnelscout import APP_NAME, APP_VERSION
from tunnelscout.constants import ADVISORY_URL, IS_LINUX, TELEMETRY_URL
from tunnelscout.core.database import DatabaseManager
from tunnelscout.core.diagnostics import build_telemetry_payload
from tunnelscout.core.models import IspAdvisory, ProtocolRecommendation

_ALLOWED_PROTOS = frozenset({"wireguard", "ikev2", "udp", "tcp", "stealth", "wstunnel"})

_ISP_ALIASES: dict[str, tuple[str, ...]] = {
    "shatel_mobile": ("shatel mobile",),
    "irancell": ("irancell", "mtn irancell", "iran cell"),
    "mci": (
        "mci",
        "mobile communication company of iran",
        "mobile telecommunication company of iran",
        "hamrah e aval",
        "hamrah aval",
    ),
    "rightel": ("rightel", "righ tel"),
    "shatel": ("shatel", "aria shatel"),
    "mokhaberat": ("iran telecommunication company", "telecommunication company of iran", "tci", "mokhaberat"),
    "asiatech": ("asiatech", "asia tech"),
    "parsonline": ("pars online", "parsonline"),
    "hiweb": ("hiweb", "hi web"),
    "mobinnet": ("mobinnet", "mobin net"),
    "ziatel": ("ziatel", "zitel", "zia tel"),
    "pishgaman": ("pishgaman",),
    "respina": ("respina",),
    "fanava": ("fanava",),
    "afranet": ("afranet",),
}


def build_ssl_context() -> ssl.SSLContext:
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


def normalize_isp_key(raw_isp: str) -> str:
    """Normalize an ISP/ASN string into a stable lowercase lookup key."""
    s = re.sub(r"\bAS\d+\b", "", raw_isp or "", flags=re.I)
    s = re.sub(r"[^a-z0-9\s]+", " ", s.lower())
    s = " ".join(s.split())
    if not s:
        return ""
    padded = f" {s} "
    for canonical, aliases in _ISP_ALIASES.items():
        if s == canonical or any(f" {alias} " in padded for alias in aliases):
            return canonical
    return s


def match_advisory_for_isp(payload: dict[str, Any], raw_isp: str) -> IspAdvisory | None:
    """Match the local ISP against the Worker's `GET /advisory` snapshot."""
    if not isinstance(payload, dict):
        return None
    isps = payload.get("isps")
    if not isinstance(isps, dict) or not isps:
        return None

    key = normalize_isp_key(raw_isp)
    if not key:
        return None

    entry = isps.get(key)
    matched_key = key
    if entry is None and key not in _ISP_ALIASES:
        # Substring fallback only for unknown/non-canonical keys so distinct carriers never cross-match
        for k, cand in isps.items():
            if k in _ISP_ALIASES:
                continue
            disp = normalize_isp_key(str((cand or {}).get("display_name", "")))
            if k in key or key in k or (disp and (disp in key or key in disp)):
                entry = cand
                matched_key = k
                break
    if not isinstance(entry, dict):
        return None

    def _parse_rows(rows: Any) -> list[ProtocolRecommendation]:
        parsed: list[ProtocolRecommendation] = []
        if not isinstance(rows, list):
            return parsed
        for r in rows:
            if not isinstance(r, dict):
                continue
            proto = str(r.get("proto", "")).strip().lower()
            try:
                port = int(r.get("port") or 0)
                tried = int(r.get("tried") or 0)
                ok = int(r.get("ok") or 0)
                rate = float(r.get("rate") or 0.0)
                score = float(r.get("score") or 0.0)
            except (TypeError, ValueError):
                continue
            if proto not in _ALLOWED_PROTOS or not (1 <= port <= 65535):
                continue
            parsed.append(ProtocolRecommendation(proto=proto, port=port, tried=tried, ok=ok, rate=rate, score=score))
        return parsed

    return IspAdvisory(
        isp_key=matched_key,
        display_name=str(entry.get("display_name") or raw_isp or matched_key),
        country=str(entry.get("country") or ""),
        w48h=_parse_rows(entry.get("w48h")),
        w7d=_parse_rows(entry.get("w7d")),
        generated_at=str(payload.get("generated_at") or ""),
    )


class TelemetryClient:
    """Async telemetry & feedback sender (never blocks UI)."""

    def __init__(
        self,
        log_file: Path | str,
        telemetry_url: str = TELEMETRY_URL,
    ) -> None:
        self.log_file = Path(log_file)
        self.telemetry_url = telemetry_url
        self.sent_session = False
        self.sent_session_with_isp = False
        self.sent_late_geo = False
        self.retry_pending = False

    def send_async(
        self,
        *,
        event: str = "session",
        client_id: str = "",
        isp_info: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
        opted_in: bool = True,
        force: bool = False,
        on_done: Callable[[bool, str], None] | None = None,
        on_warn: Callable[[str], None] | None = None,
        log_start_offset: int | None = None,
    ) -> bool:
        url = (self.telemetry_url or "").strip()
        if not url or (not force and not opted_in) or os.environ.get("PYTEST_CURRENT_TEST"):
            return False
        if (
            event in ("run_finished", "quick_find")
            and isinstance(extra, dict)
            and extra.get("ok", 0) == 0
            and extra.get("fail", 0) == 0
            and extra.get("stop_reason") not in ("disconnect_failed", "engine_hung", "free_no_servers")
            and int(extra.get("skipped") or 0) <= 0
        ):
            return False

        payload = build_telemetry_payload(
            APP_NAME,
            APP_VERSION,
            self.log_file,
            event=event,
            isp_info=isp_info,
            extra=extra,
            client_id=client_id,
            log_start_offset=log_start_offset,
        )

        def work() -> None:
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
                with urllib.request.urlopen(req, timeout=20, context=build_ssl_context()):
                    ok = True
                self.sent_session = True
                self.retry_pending = False
                if event == "session" and bool((isp_info or {}).get("isp")):
                    self.sent_session_with_isp = True
                if isinstance(extra, dict) and extra.get("late_geo"):
                    self.sent_late_geo = True
            except Exception as exc:
                err = f"{type(exc).__name__}: {exc}"
                if not force:
                    self.retry_pending = True
                if on_warn:
                    on_warn(f"Telemetry {event} skipped ({type(exc).__name__})")
            if callable(on_done):
                on_done(ok, err)

        threading.Thread(target=work, daemon=True, name="TelemetryPost").start()
        return True


class IspAdvisoryClient:
    """Fetches & caches anonymized 48h/7d ISP protocol:port recommendations from Cloudflare KV."""

    CACHE_TTL_SECONDS = 6 * 3600

    def __init__(
        self,
        db: DatabaseManager,
        advisory_url: str = ADVISORY_URL,
        fetcher: Callable[[str], bytes] | None = None,
    ) -> None:
        self.db = db
        self.advisory_url = advisory_url
        self._fetcher = fetcher
        self._payload: dict[str, Any] | None = None
        self._fetched_at: datetime.datetime | None = None

    def load_cached(self) -> dict[str, Any] | None:
        if self._payload is not None:
            return self._payload
        cached = self.db.load_advisory_cache()
        if cached:
            ts_str, data = cached
            try:
                self._fetched_at = datetime.datetime.fromisoformat(ts_str)
            except Exception:
                self._fetched_at = None
            self._payload = data
            return data
        return None

    def is_stale(self) -> bool:
        if self._payload is None or self._fetched_at is None:
            return True
        now = datetime.datetime.now(datetime.timezone.utc)
        dt = self._fetched_at if self._fetched_at.tzinfo else self._fetched_at.replace(tzinfo=datetime.timezone.utc)
        return (now - dt).total_seconds() >= self.CACHE_TTL_SECONDS

    def fetch_sync(self, timeout: float = 8.0) -> dict[str, Any] | None:
        if os.environ.get("PYTEST_CURRENT_TEST") and self._fetcher is None:
            return self.load_cached()
        try:
            if self._fetcher is not None:
                raw = self._fetcher(self.advisory_url)
            else:
                req = urllib.request.Request(
                    self.advisory_url,
                    headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}", "Accept": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=timeout, context=build_ssl_context()) as resp:
                    raw = resp.read(256 * 1024)
            data = json.loads(raw.decode("utf-8", errors="replace"))
            if isinstance(data, dict) and data.get("ok") and isinstance(data.get("isps"), dict):
                self._payload = data
                self._fetched_at = datetime.datetime.now(datetime.timezone.utc)
                self.db.save_advisory_cache(data)
                return data
        except Exception:
            pass
        return self.load_cached()

    def get_for_isp(self, raw_isp: str) -> IspAdvisory | None:
        payload = self.load_cached()
        if not payload:
            return None
        return match_advisory_for_isp(payload, raw_isp)
