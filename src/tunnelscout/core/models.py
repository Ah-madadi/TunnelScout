"""Typed domain data models used across core, backends, and UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass(slots=True)
class Location:
    city: str
    location: str
    country: str
    country_code: str = ""
    continent: str = "Unknown"
    is_free: bool = False

    @property
    def key(self) -> str:
        return f"{self.city}|{self.location}" if self.location else self.city

    @property
    def target_name(self) -> str:
        return f"{self.city} - {self.location}" if self.location else self.city

    def to_dict(self) -> dict[str, Any]:
        return {
            "city": self.city,
            "location": self.location,
            "country": self.country,
            "country_code": self.country_code,
            "continent": self.continent,
            "is_free": self.is_free,
        }


@dataclass(slots=True)
class Route:
    city: str
    node: str
    country: str
    proto: str
    port: int
    is_free: bool = False

    @property
    def route_str(self) -> str:
        return f"{self.proto}:{self.port}" if self.proto and self.port else (self.proto or "")

    @property
    def target_name(self) -> str:
        return f"{self.city} - {self.node}" if self.node else self.city

    @property
    def key(self) -> tuple[str, str, str, str, int]:
        return (self.city, self.node, self.country, self.proto, int(self.port or 0))

    def to_dict(self) -> dict[str, Any]:
        return {
            "city": self.city,
            "node": self.node,
            "country": self.country,
            "proto": self.proto,
            "port": int(self.port),
            "is_free": self.is_free,
        }


@dataclass(slots=True)
class NetworkInfo:
    """Zero-permission physical network identity + optional coarse ISP enrichment."""

    net_fp: str
    label: str = ""
    isp: str = ""
    country: str = ""
    city: str = ""
    iface_hint: str = ""
    gateway_ip: str = ""

    @property
    def display_name(self) -> str:
        if self.label:
            return self.label
        if self.isp:
            return f"{self.isp} ({self.iface_hint})" if self.iface_hint else self.isp
        if self.iface_hint:
            return self.iface_hint
        return self.net_fp or "Unknown network"


@dataclass(slots=True)
class ProtocolRecommendation:
    proto: str
    port: int
    tried: int
    ok: int
    rate: float
    score: float

    @property
    def route_str(self) -> str:
        return f"{self.proto}:{self.port}"


@dataclass(slots=True)
class IspAdvisory:
    isp_key: str
    display_name: str
    country: str = ""
    w48h: list[ProtocolRecommendation] = field(default_factory=list)
    w7d: list[ProtocolRecommendation] = field(default_factory=list)
    generated_at: str = ""


@dataclass(slots=True)
class RunSummary:
    ok: int = 0
    fail: int = 0
    ran: int = 0
    stopped: bool = False
    kept_route: Optional[dict[str, Any]] = None
    elapsed_sec: float = 0.0
    paid_skipped: int = 0
