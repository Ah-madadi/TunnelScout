"""Abstract interface for TunnelScout VPN backends."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable


@dataclass(frozen=True)
class BackendCapabilities:
    supports_ports: bool = True
    supports_favourites_sync: bool = True
    supports_free_tier_detection: bool = True
    supports_firewall_toggle: bool = True
    supports_ip_rotation: bool = True
    supports_amneziawg_presets: bool = True
    supports_parallel_containers: bool = True


@dataclass(slots=True)
class BackendStatus:
    raw: str = ""
    logged_in: bool = False
    connection: str = ""
    connected: bool = False
    server: str = ""
    protocol: str = ""
    ip: str = ""
    firewall: bool | None = None
    data_usage: str = ""
    internet: str = ""
    engine_stuck: bool = False
    active_amneziawg: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class ConnectResult:
    connected: bool
    duration: float = 0.0
    invalid_location: bool = False
    engine_dead: bool = False
    stopped: bool = False


class VpnBackend(ABC):
    """Abstract base class so future VPN engines (WireGuard/AmneziaWG/etc.) plug in cleanly."""

    name: str = "unknown"
    capabilities: BackendCapabilities = BackendCapabilities()

    @abstractmethod
    def is_available(self) -> tuple[bool, str]: ...

    @abstractmethod
    def discover_combos(self, default_protocols: dict[str, list[int]]) -> list[tuple[str, int]]: ...

    @abstractmethod
    def probe_status_raw(self, timeout: float = 6.0) -> str: ...

    @abstractmethod
    def read_status(self, retries: int = 1) -> BackendStatus: ...

    @abstractmethod
    def ensure_disconnected(self, stop_check: Callable[[], bool]) -> bool: ...

    @abstractmethod
    def connect_and_wait(
        self,
        target: str,
        proto: str,
        port: int,
        timeout: int,
        stop_check: Callable[[], bool],
    ) -> ConnectResult: ...

    @abstractmethod
    def disconnect_now(self) -> tuple[int, str]: ...

    @abstractmethod
    def detect_free_account(self) -> bool | None: ...

    @abstractmethod
    def read_favourites(self) -> tuple[list[tuple[str, str]] | None, str | None]: ...

    @abstractmethod
    def set_firewall(self, on: bool) -> tuple[bool, str]: ...

    @abstractmethod
    def rotate_ip(self) -> tuple[bool, str]: ...

    @abstractmethod
    def read_amneziawg_presets(self) -> list[str]: ...

    @abstractmethod
    def read_client_log_offset(self) -> tuple[int, int]: ...

    @abstractmethod
    def read_client_log_since(self, offset: tuple[int, int]) -> str: ...

    @abstractmethod
    def saw_manual_disconnect(self, log_text: str) -> bool: ...

    @abstractmethod
    def engine_is_hung(self) -> bool: ...

    @abstractmethod
    def recover_engine(self, stop_check: Callable[[], bool], wait_seconds: int = 60) -> bool: ...

    @abstractmethod
    def wait_until_accepts_connect(
        self,
        target: str,
        proto: str,
        port: int,
        stop_check: Callable[[], bool],
    ) -> bool: ...

    def minimize_client_window(self) -> bool:
        return False

    def cleanup(self) -> None:
        return None
