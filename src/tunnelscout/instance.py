"""Single-instance loopback IPC guard (stdlib-only networking; zero QtNetwork dependency)."""

from __future__ import annotations

import ctypes
import hashlib
import hmac
import json
import os
import secrets
import socket
import threading
from pathlib import Path
from typing import Any, Callable

try:
    from PySide6.QtCore import QObject, Signal

    _HAS_QT = True
except ImportError:  # pragma: no cover - pure-stdlib unit-test environment
    _HAS_QT = False

    class QObject:  # type: ignore[no-redef]
        def __init__(self, parent: Any = None) -> None:
            pass

    class _SignalStub:
        def __init__(self) -> None:
            self._slots: list[Callable[[], Any]] = []

        def connect(self, slot: Callable[[], Any], *_args: Any) -> None:
            self._slots.append(slot)

        def emit(self) -> None:
            for slot in list(self._slots):
                slot()

    def Signal() -> Any:  # type: ignore[no-redef]
        return None


def _data_dir_digest(data_dir: Path) -> str:
    norm = os.path.normcase(str(Path(data_dir).resolve()))
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def instance_file(data_dir: Path) -> Path:
    return Path(data_dir) / ".instance.json"


def _allow_foreground_windows(pid: int) -> None:
    if os.name != "nt" or pid <= 0:
        return
    try:
        ctypes.windll.user32.AllowSetForegroundWindow(int(pid))
    except Exception:
        pass


def notify_existing_instance(data_dir: Path, command: str = "SHOW", timeout: float = 0.8) -> bool:
    """Ping an already-running instance for *data_dir*. Returns True if it acknowledged."""
    meta_path = instance_file(data_dir)
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        pid = int(data.get("pid") or 0)
        port = int(data.get("port") or 0)
        token = str(data.get("token") or "")
        if port <= 0 or not token:
            raise ValueError("invalid instance metadata")
    except Exception:
        try:
            meta_path.unlink(missing_ok=True)
        except OSError:
            pass
        return False

    cmd = (command or "SHOW").strip().upper()
    if cmd == "SHOW":
        _allow_foreground_windows(pid)

    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(f"{cmd} {token}\n".encode("utf-8"))
            resp = sock.recv(32)
            return resp.startswith(b"OK")
    except (OSError, ValueError):
        try:
            meta_path.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def _write_private_text(path: Path, payload: str, *, is_posix: bool | None = None) -> None:
    """Write *payload* atomically with 0o600 permissions on POSIX."""
    use_posix = (os.name == "posix") if is_posix is None else is_posix
    tmp = Path(str(path) + ".tmp")
    if use_posix:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
        os.chmod(tmp, 0o600)
    else:
        tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, path)


class SingleInstanceGuard(QObject):
    """Owns the per-data-dir loopback listener and optional Windows named mutexes."""

    if _HAS_QT:
        showRequested = Signal()
        quitRequested = Signal()

    def __init__(
        self,
        data_dir: Path,
        parent: QObject | None = None,
        on_show: Callable[[], None] | None = None,
        on_quit: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        if not _HAS_QT:
            self.showRequested = _SignalStub()
            self.quitRequested = _SignalStub()
        self._on_show = on_show
        self._on_quit = on_quit
        self._data_dir = Path(data_dir)
        self._meta_path = instance_file(self._data_dir)
        self._token = ""
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._closed = False
        self._mutex_handles: list[object] = []

    def _acquire_windows_mutexes(self) -> None:
        if os.name != "nt":
            return
        digest = _data_dir_digest(self._data_dir)
        for name in ("TunnelScoutAppMutex", f"Local\\TunnelScout_{digest}"):
            try:
                handle = ctypes.windll.kernel32.CreateMutexW(None, False, name)
                if handle:
                    self._mutex_handles.append(handle)
            except Exception:
                pass

    def start(self) -> bool:
        if self._sock is not None:
            return True
        self._closed = False
        self._acquire_windows_mutexes()
        self._data_dir.mkdir(parents=True, exist_ok=True)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
        sock.bind(("127.0.0.1", 0))
        sock.listen(5)
        port = int(sock.getsockname()[1])
        self._sock = sock
        self._token = secrets.token_hex(16)

        payload = json.dumps({"pid": os.getpid(), "port": port, "token": self._token})
        _write_private_text(self._meta_path, payload)

        self._thread = threading.Thread(target=self._serve, daemon=True, name="SingleInstanceIPC")
        self._thread.start()
        return True

    def _serve(self) -> None:
        sock = self._sock
        if sock is None:
            return
        while not self._closed:
            try:
                conn, _addr = sock.accept()
            except OSError:
                break
            try:
                conn.settimeout(0.5)
                raw = conn.recv(256).decode("utf-8", errors="replace").strip()
                parts = raw.split(None, 1)
                if len(parts) == 2 and hmac.compare_digest(
                    parts[1].encode("utf-8"), self._token.encode("utf-8")
                ):
                    cmd = parts[0].upper()
                    if cmd == "SHOW":
                        conn.sendall(b"OK\n")
                        if self._on_show is not None:
                            self._on_show()
                        self.showRequested.emit()
                    elif cmd == "QUIT":
                        conn.sendall(b"OK\n")
                        if self._on_quit is not None:
                            self._on_quit()
                        self.quitRequested.emit()
                    else:
                        conn.sendall(b"ERR\n")
                else:
                    conn.sendall(b"ERR\n")
            except OSError:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    def stop(self) -> None:
        self._closed = True
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        try:
            if self._meta_path.is_file():
                data = json.loads(self._meta_path.read_text(encoding="utf-8"))
                if int(data.get("pid") or 0) == os.getpid():
                    self._meta_path.unlink(missing_ok=True)
        except Exception:
            pass
        for handle in self._mutex_handles:
            try:
                ctypes.windll.kernel32.CloseHandle(handle)
            except Exception:
                pass
        self._mutex_handles.clear()
