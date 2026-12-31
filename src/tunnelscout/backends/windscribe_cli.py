"""Windscribe CLI backend implementation for TunnelScout v2."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Callable

from tunnelscout.backends.base import BackendCapabilities, BackendStatus, ConnectResult, VpnBackend
from tunnelscout.constants import (
    CONNECT_GRACE_SECONDS,
    DEFAULT_CLI,
    DEFAULT_CLIENT_LOG,
    DROPPED_REQUEST_GRACE,
    DROPPED_SERVER_READS,
    HUNG_TIMEOUT_STREAK,
    IS_WINDOWS,
    MAX_ROUTE_SECONDS,
    TUNNEL_TEST_GRACE,
)
from tunnelscout.core import diagnostics as diag
from tunnelscout.core.network import hidden_process_kwargs


def resolve_cli_path(entry_value: str | None = None) -> str | None:
    cand = (entry_value or "").strip() or DEFAULT_CLI
    if os.path.isabs(cand) or os.path.sep in cand or (os.path.altsep and os.path.altsep in cand):
        if os.path.isfile(cand):
            return cand
        if os.path.isfile(DEFAULT_CLI):
            return DEFAULT_CLI
        return None
    found = shutil.which(cand)
    if found:
        return found
    if os.path.isfile(DEFAULT_CLI):
        return DEFAULT_CLI
    return None


def connect_target_for(city: str, node: str = "") -> str:
    """Return the exact nickname (or city fallback) expected by `windscribe-cli connect -n`."""
    return node or city


def cli_server_name(city: str, node: str = "") -> str:
    """Format server name as `windscribe-cli status` prints it: `City - Nickname`."""
    return f"{city} - {node}" if node else city


def is_different_server(actual: str, expected: str) -> bool:
    if not actual or not expected:
        return False
    a, e = actual.strip().lower(), expected.strip().lower()
    if a == e or a.startswith(e) or e.startswith(a):
        return False
    a_city = a.split(" - ", 1)[0].strip()
    e_city = e.split(" - ", 1)[0].strip()
    return a_city != e_city


def parse_favourites(out: str) -> list[tuple[str, str]]:
    favs: list[tuple[str, str]] = []
    for raw_line in (out or "").splitlines():
        line = raw_line.strip()
        if not line or line.lower().startswith("spdlog init failed:"):
            continue
        if line.lower().startswith(("location", "city", "---", "no fav", "error")):
            continue
        cleaned = re.sub(r"\s*\(Pro\)\s*$", "", line, flags=re.I).strip()
        if " - " in cleaned:
            city, nick = cleaned.split(" - ", 1)
            favs.append((city.strip(), nick.strip()))
        else:
            favs.append((cleaned, ""))
    return favs


class WindscribeCliBackend(VpnBackend):
    """Drives the official `windscribe-cli` with serialized file-backed I/O (zero pipe hangs)."""

    name = "windscribe-cli"
    capabilities = BackendCapabilities()

    def __init__(
        self,
        cli_cmd: str = DEFAULT_CLI,
        client_log_path: str = DEFAULT_CLIENT_LOG,
        log_fn: Callable[[str, str], None] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.cli_cmd = cli_cmd
        self.client_log_path = client_log_path
        self._log_fn = log_fn
        self._clock = clock or time.monotonic
        self._cli_lock = threading.Lock()
        self._cli_out_path: str | None = None
        self.consecutive_timeouts = 0

    def _log(self, msg: str, tag: str = "INFO") -> None:
        if self._log_fn:
            try:
                self._log_fn(msg, tag)
            except Exception:
                pass

    def is_available(self) -> tuple[bool, str]:
        resolved = resolve_cli_path(self.cli_cmd)
        if resolved:
            return True, resolved
        return False, ""

    def run_cli(
        self,
        args: list[str],
        timeout: float = 30.0,
        stop_check: Callable[[], bool] | None = None,
    ) -> tuple[int, str]:
        """Execute windscribe-cli writing output to a file (avoids child-inherited pipe hangs)."""
        with self._cli_lock:
            if stop_check is not None and stop_check():
                return -2, ""
            cmd = [self.cli_cmd] + list(args)
            if self._cli_out_path is None:
                fd, self._cli_out_path = tempfile.mkstemp(prefix="ts_cli_", suffix=".log")
                os.close(fd)
            try:
                if stop_check is not None:
                    deadline = self._clock() + timeout
                    with open(self._cli_out_path, "w", encoding="utf-8", errors="replace") as out_f:
                        proc = subprocess.Popen(
                            cmd,
                            stdout=out_f,
                            stderr=subprocess.STDOUT,
                            **hidden_process_kwargs(),
                        )
                        while proc.poll() is None:
                            if stop_check():
                                try:
                                    proc.kill()
                                    proc.wait(timeout=2)
                                except Exception:
                                    pass
                                return -2, ""
                            if self._clock() >= deadline:
                                try:
                                    proc.kill()
                                    proc.wait(timeout=2)
                                except Exception:
                                    pass
                                raise subprocess.TimeoutExpired(cmd, timeout)
                            time.sleep(0.15)
                        rc = int(proc.returncode or 0)
                else:
                    with open(self._cli_out_path, "w", encoding="utf-8", errors="replace") as out_f:
                        result = subprocess.run(
                            cmd,
                            stdout=out_f,
                            stderr=subprocess.STDOUT,
                            timeout=timeout,
                            **hidden_process_kwargs(),
                        )
                        rc = int(result.returncode)
                self.consecutive_timeouts = 0
                with open(self._cli_out_path, encoding="utf-8", errors="replace") as f:
                    return rc, f.read()
            except subprocess.TimeoutExpired:
                self.consecutive_timeouts += 1
                self._log(f"CLI did not answer within {timeout}s: {' '.join(args)}", "WARN")
                return -1, ""
            except Exception as exc:
                self.consecutive_timeouts = 0
                self._log(f"CLI Error: {exc}", "FAILURE")
                return -1, ""

    def probe_status_raw(self, timeout: float = 6.0) -> str:
        """Read-only status check safe for background threads (never modifies timeout streak)."""
        deadline = self._clock() + max(0.5, float(timeout))
        lock_wait = min(1.5, max(0.2, float(timeout) * 0.5))
        if not self._cli_lock.acquire(timeout=lock_wait):
            return ""
        tmp_path: str | None = None
        try:
            fd, tmp_path = tempfile.mkstemp(prefix="ts_probe_", suffix=".log")
            os.close(fd)
            for attempt in range(2):
                remaining = deadline - self._clock()
                if remaining <= 0.15:
                    return ""
                with open(tmp_path, "w", encoding="utf-8", errors="replace") as out_f:
                    proc = subprocess.Popen(
                        [self.cli_cmd, "status"],
                        stdin=subprocess.DEVNULL,
                        stdout=out_f,
                        stderr=subprocess.STDOUT,
                        **hidden_process_kwargs(),
                    )
                    try:
                        proc.wait(timeout=remaining)
                    except subprocess.TimeoutExpired:
                        try:
                            proc.kill()
                            proc.wait(timeout=1.5)
                        except Exception:
                            pass
                        return ""
                with open(tmp_path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
                if attempt == 0 and "already running" in text.lower():
                    time.sleep(0.15)
                    continue
                return text
            return ""
        except Exception:
            return ""
        finally:
            self._cli_lock.release()
            if tmp_path:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def cleanup(self) -> None:
        path = self._cli_out_path
        self._cli_out_path = None
        if path:
            try:
                os.remove(path)
            except OSError:
                pass

    def engine_is_hung(self) -> bool:
        return self.consecutive_timeouts >= HUNG_TIMEOUT_STREAK

    @staticmethod
    def engine_is_stuck(out: str) -> bool:
        return "VPN PROCESS IS NOT RESPONDING" in (out or "").upper()

    def engine_is_dead(self, status_out: str) -> bool:
        return self.engine_is_stuck(status_out) or self.engine_is_hung()

    @staticmethod
    def is_disconnected_output(out: str) -> bool:
        up = (out or "").upper()
        return "DISCONNECTED" in up or "CONNECTION:  ERROR" in up or "CONNECTION: ERROR" in up

    def read_status_raw(self, retries: int = 1) -> str:
        for _ in range(retries + 1):
            code, out = self.run_cli(["status"])
            if code == -1 and not out:
                continue
            return out
        return ""

    def read_status(self, retries: int = 1) -> BackendStatus:
        raw = self.read_status_raw(retries=retries)
        parsed = diag.parse_cli_status(raw)
        return BackendStatus(
            raw=raw,
            logged_in=bool(parsed["logged_in"]),
            connection=str(parsed["connection"]),
            connected=bool(parsed["connected"]),
            server=str(parsed["server"]),
            protocol=str(parsed["protocol"]),
            ip=str(parsed["ip"]),
            firewall=parsed["firewall"],
            data_usage=str(parsed["data_usage"]),
            internet=str(parsed["internet"]),
            engine_stuck=self.engine_is_stuck(raw),
            active_amneziawg=diag.read_active_amneziawg(self.client_log_path),
        )

    def discover_combos(self, default_protocols: dict[str, list[int]]) -> list[tuple[str, int]]:
        found: list[tuple[str, int]] = []
        for proto, fallback_ports in default_protocols.items():
            ports: list[int] = []
            try:
                res = subprocess.run(
                    [self.cli_cmd, "ports", proto],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                    **hidden_process_kwargs(),
                )
                if res.returncode == 0 and res.stdout:
                    ports = [int(x) for x in re.split(r"[,\s]+", res.stdout.strip()) if x.isdigit()]
            except Exception:
                ports = []
            for port in (ports or fallback_ports):
                found.append((proto, int(port)))
        return diag.order_protocol_combos(found)

    def disconnect_now(self) -> tuple[int, str]:
        return self.run_cli(["disconnect"], timeout=15)

    def ensure_disconnected(self, stop_check: Callable[[], bool]) -> bool:
        started = self._clock()
        for attempt in range(3):
            if stop_check():
                self._log("Stop pressed; abandoning the disconnect.", "WARN")
                return False
            _, out = self.run_cli(["status"], timeout=10)
            parsed = diag.parse_cli_status(out)
            is_disc = self.is_disconnected_output(out)
            self._log(
                f"Disconnect check {attempt + 1}/3: {'disconnected' if is_disc else 'still connected'} "
                f"({self._clock() - started:.0f}s)",
                "INFO",
            )
            if is_disc:
                return True
            if self.engine_is_hung():
                self._log("CLI stopped answering; leaving the disconnect to recovery.", "WARN")
                return False
            if stop_check():
                return False
            if not parsed.get("disconnecting"):
                if parsed.get("firewall") is True or (attempt > 0 and parsed.get("firewall") is None):
                    self.run_cli(["firewall", "off"], timeout=10)
                    if self.engine_is_hung() or stop_check():
                        return False
                self.run_cli(["disconnect"], timeout=10)
                if self.engine_is_hung() or stop_check():
                    return False
            # Poll quickly instead of sleeping a blind 2.0s; Windscribe often drops in <300ms.
            poll_deadline = self._clock() + 2.1
            while self._clock() < poll_deadline:
                if stop_check():
                    return False
                time.sleep(0.3)
                if stop_check():
                    return False
                _, poll_out = self.run_cli(["status"], timeout=10)
                if self.is_disconnected_output(poll_out):
                    self._log(f"Disconnected ({self._clock() - started:.1f}s).", "INFO")
                    return True
                if self.engine_is_hung():
                    self._log("CLI stopped answering; leaving the disconnect to recovery.", "WARN")
                    return False
        if stop_check():
            return False
        _, out = self.run_cli(["status"], timeout=10)
        done = self.is_disconnected_output(out)
        self._log(
            f"Disconnect finished after {self._clock() - started:.0f}s: {'clean' if done else 'still connected'}",
            "INFO" if done else "WARN",
        )
        return done

    def wait_for_connection(
        self,
        start_time: float,
        timeout: int,
        stop_check: Callable[[], bool],
        stable_reads: int = 2,
        initial_status: str | None = None,
    ) -> tuple[bool, float]:
        ok, dur, _last = self._wait_for_connection_ex(
            start_time, timeout, stop_check, stable_reads=stable_reads, initial_status=initial_status
        )
        return ok, dur

    def _wait_for_connection_ex(
        self,
        start_time: float,
        timeout: int,
        stop_check: Callable[[], bool],
        stable_reads: int = 2,
        initial_status: str | None = None,
    ) -> tuple[bool, float, str]:
        seen = 0
        picked_up = False
        ever_connected = False
        checking = False
        bare_connecting = 0
        last_out = ""
        pending_status = initial_status
        give_up_at = start_time + min(timeout, DROPPED_REQUEST_GRACE)
        grace_until: float | None = None
        checking_until: float | None = None

        while True:
            now = self._clock()
            extra = max(filter(None, (grace_until, checking_until)), default=None)
            if now - start_time >= timeout and (extra is None or now >= extra):
                if ever_connected and grace_until is None:
                    grace_until = min(now + CONNECT_GRACE_SECONDS, start_time + MAX_ROUTE_SECONDS)
                    self._log("Still confirming the connection; waiting a moment longer.", "WARN")
                    continue
                return False, 0.0, last_out

            if pending_status is not None:
                out = pending_status
                pending_status = None
            else:
                _, out = self.run_cli(["status"])
            last_out = out
            up = out.upper()
            if "CONNECTING TO" in up or "CONNECTED TO" in up:
                picked_up = True

            if picked_up and checking and "CONNECTING TO" not in up and "CONNECTED TO" not in up and "CONNECTING" in up:
                bare_connecting += 1
                if bare_connecting >= DROPPED_SERVER_READS:
                    self._log("Windscribe dropped this server; the route is not usable.", "FAILURE")
                    return False, 0.0, last_out
            else:
                bare_connecting = 0

            if "CHECKING THE CONNECTION" in up:
                checking = True
                checking_until = min(self._clock() + TUNNEL_TEST_GRACE, start_time + MAX_ROUTE_SECONDS)

            connected_now = bool(diag.parse_cli_status(out)["connected"])
            ever_connected = ever_connected or connected_now
            seen = seen + 1 if connected_now else 0
            if seen >= stable_reads:
                return True, self._clock() - start_time, last_out

            if picked_up and "DISCONNECTED" in up:
                self._log("Windscribe gave up on this route.", "FAILURE")
                return False, 0.0, last_out
            if not picked_up and self._clock() >= give_up_at:
                return False, 0.0, last_out
            if stop_check():
                return False, 0.0, last_out
            wait_steps = 2 if seen > 0 else 3
            for _ in range(wait_steps):
                if stop_check():
                    return False, 0.0, last_out
                time.sleep(0.2)

    def connect_and_wait(
        self,
        target: str,
        proto: str,
        port: int,
        timeout: int,
        stop_check: Callable[[], bool],
    ) -> ConnectResult:
        route = f"{proto}:{port}"
        start_ts = self._clock()
        self.run_cli(["connect", "-n", target, route], timeout=timeout + 15, stop_check=stop_check)
        if stop_check():
            return ConnectResult(connected=False, stopped=True)
        for _ in range(2):
            if stop_check():
                return ConnectResult(connected=False, stopped=True)
            time.sleep(0.15)
        _, status_out = self.run_cli(["status"])
        if "Location does not exist" in status_out or "is disabled" in status_out:
            return ConnectResult(connected=False, invalid_location=True)

        connected, duration, after = self._wait_for_connection_ex(
            start_ts, timeout, stop_check, initial_status=status_out
        )
        if not after:
            _, after = self.run_cli(["status"])
        if self.engine_is_dead(after):
            return ConnectResult(connected=False, engine_dead=True)
        if stop_check() and not connected:
            return ConnectResult(connected=False, stopped=True)
        return ConnectResult(connected=connected, duration=duration)

    def detect_free_account(self) -> bool | None:
        try:
            code, out = self.run_cli(["locations"], timeout=5)
        except Exception:
            code, out = -1, ""
        return diag.detect_free_account_from_locations_cli(out if code == 0 else "")

    def read_favourites(self) -> tuple[list[tuple[str, str]] | None, str | None]:
        code, out = self.run_cli(["locations", "fav"], timeout=20)
        if code == -1:
            return None, "the CLI did not answer"
        if out.strip().lower().startswith("error"):
            return None, out.strip().splitlines()[0]
        return parse_favourites(out), None

    def set_firewall(self, on: bool) -> tuple[bool, str]:
        code, out = self.run_cli(["firewall", "on" if on else "off"], timeout=15)
        return code == 0, out

    def rotate_ip(self) -> tuple[bool, str]:
        code, out = self.run_cli(["ip", "rotate"], timeout=20)
        return code == 0, (out or "").strip()

    def read_amneziawg_presets(self) -> list[str]:
        code, out = self.run_cli(["amneziawg"], timeout=10)
        if code != 0 and not out:
            return []
        return diag.parse_amneziawg_presets(out)

    def read_client_log_offset(self) -> tuple[int, int]:
        return diag.client_log_offset(self.client_log_path)

    def read_client_log_since(self, offset: tuple[int, int]) -> str:
        return diag.read_client_log_since(offset, self.client_log_path)

    def saw_manual_disconnect(self, log_text: str) -> bool:
        return diag.saw_manual_disconnect(log_text)

    @staticmethod
    def windscribe_gui_running() -> bool:
        if IS_WINDOWS:
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq Windscribe.exe", "/NH"],
                capture_output=True,
                text=True,
                errors="replace",
                **hidden_process_kwargs(),
            ).stdout
            return "windscribe.exe" in out.lower()
        out = subprocess.run(["pgrep", "-x", "Windscribe"], capture_output=True, text=True).stdout
        return bool(out.strip())

    def minimize_client_window(self) -> bool:
        if not IS_WINDOWS or os.environ.get("PYTEST_CURRENT_TEST"):
            return False
        try:
            import ctypes
            import ctypes.wintypes as wt

            res = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq Windscribe.exe", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=3,
                **hidden_process_kwargs(),
            )
            pids: set[int] = set()
            for line in (res.stdout or "").splitlines():
                parts = [p.strip('" ') for p in line.split(",")]
                if len(parts) >= 2 and parts[0].lower() == "windscribe.exe" and parts[1].isdigit():
                    pids.add(int(parts[1]))
            if not pids:
                return False

            user32 = ctypes.windll.user32
            minimized = False

            def _enum_cb(hwnd: int, _lp: int) -> bool:
                nonlocal minimized
                if not user32.IsWindowVisible(hwnd) or user32.GetWindowTextLengthW(hwnd) <= 0:
                    return True
                pid = wt.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value in pids and not user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, 6)
                    minimized = True
                return True

            cb_type = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
            user32.EnumWindows(cb_type(_enum_cb), 0)
            return minimized
        except Exception:
            return False

    def _resolve_gui_path(self) -> tuple[str | None, str]:
        if IS_WINDOWS:
            gui = self.cli_cmd.replace("windscribe-cli.exe", "Windscribe.exe")
            if os.path.exists(gui):
                return gui, gui
            fallback = DEFAULT_CLI.replace("windscribe-cli.exe", "Windscribe.exe")
            if os.path.exists(fallback):
                return fallback, fallback
            return None, fallback

        candidates: list[str] = []
        cli_resolved = resolve_cli_path(self.cli_cmd) or self.cli_cmd
        for base in (self.cli_cmd, cli_resolved, os.path.realpath(cli_resolved)):
            parent = os.path.dirname(base)
            stem = os.path.basename(base)
            if parent and stem == "windscribe-cli":
                candidates.append(os.path.join(parent, "Windscribe"))
        which_gui = shutil.which("Windscribe")
        if which_gui:
            candidates.append(which_gui)
        candidates.extend(
            (
                "/Applications/Windscribe.app/Contents/MacOS/Windscribe",
                "/opt/windscribe/Windscribe",
            )
        )
        seen: list[str] = []
        for cand in candidates:
            if cand in seen:
                continue
            seen.append(cand)
            if os.path.exists(cand):
                return cand, cand
        return None, seen[0] if seen else "Windscribe"

    def recover_engine(self, stop_check: Callable[[], bool], wait_seconds: int = 60) -> bool:
        gui, missing_label = self._resolve_gui_path()
        if not gui:
            self._log(f"Cannot restart Windscribe: {missing_label} not found.", "FAILURE")
            return False

        self._log("Restarting Windscribe to clear the stuck VPN engine...", "WARN")
        if IS_WINDOWS:
            subprocess.run(
                ["taskkill", "/IM", "Windscribe.exe", "/F"],
                capture_output=True,
                **hidden_process_kwargs(),
            )
        else:
            subprocess.run(["pkill", "-x", "Windscribe"], capture_output=True)

        gone = time.monotonic() + 15
        while time.monotonic() < gone and self.windscribe_gui_running():
            time.sleep(1.0)

        try:
            if IS_WINDOWS:
                si = subprocess.STARTUPINFO()
                si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                si.wShowWindow = 7  # SW_SHOWMINNOACTIVE
                subprocess.Popen([gui], startupinfo=si, **hidden_process_kwargs())
            else:
                subprocess.Popen([gui])
        except OSError as exc:
            self._log(f"Could not start Windscribe: {exc}", "FAILURE")
            return False

        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            if stop_check():
                return False
            time.sleep(3.0)
            if not self.windscribe_gui_running():
                continue
            code, out = self.run_cli(["status"], timeout=10)
            if code != -1 and self.is_disconnected_output(out):
                self._log("Windscribe is answering again.", "SUCCESS")
                self.minimize_client_window()
                return True
        self._log("Windscribe did not come back in time.", "FAILURE")
        return False

    def wait_until_accepts_connect(
        self,
        target: str,
        proto: str,
        port: int,
        stop_check: Callable[[], bool],
        attempts: int = 5,
        probe_seconds: int = 6,
    ) -> bool:
        route = f"{proto}:{port}"
        for _ in range(attempts):
            if stop_check():
                return False
            self.run_cli(["connect", "-n", target, route], timeout=30)
            deadline = self._clock() + probe_seconds
            while self._clock() < deadline:
                if stop_check():
                    return False
                time.sleep(1.0)
                _, out = self.run_cli(["status"], timeout=10)
                up = out.upper()
                if "CONNECTING TO" in up or "CONNECTED TO" in up:
                    self.run_cli(["disconnect"])
                    return True
                if stop_check():
                    return False
            time.sleep(2.0)
        return False
