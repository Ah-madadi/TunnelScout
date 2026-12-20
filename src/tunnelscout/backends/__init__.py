"""VPN backend abstractions and concrete implementations."""

from tunnelscout.backends.base import BackendCapabilities, BackendStatus, ConnectResult, VpnBackend
from tunnelscout.backends.windscribe_cli import WindscribeCliBackend, resolve_cli_path

__all__ = [
    "BackendCapabilities",
    "BackendStatus",
    "ConnectResult",
    "VpnBackend",
    "WindscribeCliBackend",
    "resolve_cli_path",
]
