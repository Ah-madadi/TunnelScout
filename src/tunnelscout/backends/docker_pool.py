"""Parallel multi-container Windscribe probing pool (Docker-backed accelerator)."""

from __future__ import annotations

import concurrent.futures
import os
import subprocess
import threading
import time
from typing import Any, Callable

from tunnelscout.backends.windscribe_cli import connect_target_for
from tunnelscout.constants import DOCKER_MAX_WORKERS
from tunnelscout.core.database import DatabaseManager
from tunnelscout.core.network import hidden_process_kwargs, valid_ping_host

DEFAULT_IMAGE = "tunnelscout/windscribe-probe:latest"


def docker_available(runner: Callable[..., Any] | None = None, timeout: float = 5.0) -> tuple[bool, str]:
    run_fn = runner or subprocess.run
    try:
        res = run_fn(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=timeout,
            **hidden_process_kwargs(),
        )
    except FileNotFoundError:
        return False, "Docker CLI not installed"
    except subprocess.TimeoutExpired:
        return False, "Docker daemon timed out"
    except Exception as exc:
        return False, str(exc)

    if res.returncode != 0:
        err = (res.stderr or res.stdout or "").strip() or f"exit {res.returncode}"
        return False, err
    return True, (res.stdout or "").strip() or "ready"


def shard_tasks(tasks: list[tuple[dict[str, Any], str, int]], workers: int) -> list[list[tuple[dict[str, Any], str, int]]]:
    seq = list(tasks or [])
    if not seq:
        return []
    count = max(1, min(int(workers or 1), len(seq), DOCKER_MAX_WORKERS))
    shards: list[list[tuple[dict[str, Any], str, int]]] = [[] for _ in range(count)]
    for idx, task in enumerate(seq):
        shards[idx % count].append(task)
    return [s for s in shards if s]


def build_container_name(worker_idx: Any, run_id: str) -> str:
    safe_run = "".join(ch for ch in str(run_id) if ch.isalnum() or ch in ("-", "_"))[:24] or "run"
    return f"tunnelscout-w{worker_idx}-{safe_run}"


def build_probe_command(
    container_name: str,
    image: str,
    target: str,
    proto: str,
    port: int,
    timeout: int = 30,
    ping_host: str = "1.1.1.1",
) -> list[str]:
    if not valid_ping_host(ping_host):
        raise ValueError(f"invalid ping host: {ping_host!r}")
    return [
        "docker",
        "run",
        "--rm",
        "--name",
        container_name,
        "--cap-add=NET_ADMIN",
        "--device",
        "/dev/net/tun:/dev/net/tun",
        "-e",
        "WINDSCRIBE_USERNAME",
        "-e",
        "WINDSCRIBE_PASSWORD",
        "-e",
        f"TS_TARGET={target}",
        "-e",
        f"TS_PROTO={proto}",
        "-e",
        f"TS_PORT={int(port)}",
        "-e",
        f"TS_TIMEOUT={int(timeout)}",
        "-e",
        f"TS_PING_HOST={ping_host}",
        image or DEFAULT_IMAGE,
    ]


def _is_number(val: str) -> bool:
    try:
        float(val)
        return True
    except (TypeError, ValueError):
        return False


def parse_probe_stdout(stdout: str) -> dict[str, Any]:
    data: dict[str, str] = {}
    for line in (stdout or "").splitlines():
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip().upper()] = v.strip()
    status = data.get("STATUS") or "FAILURE"
    ping = float(data["PING"]) if "PING" in data and _is_number(data["PING"]) else None
    loss = float(data["LOSS"]) if "LOSS" in data and _is_number(data["LOSS"]) else None
    duration = float(data["DURATION"]) if "DURATION" in data and _is_number(data["DURATION"]) else 0.0
    reason = data.get("REASON", "")
    return {"status": status, "ping": ping, "loss": loss, "duration": duration, "reason": reason}


class ParallelDockerPool:
    """Runs sharded VPN route probes concurrently across ephemeral Docker containers."""

    def __init__(
        self,
        db: DatabaseManager,
        on_result: Callable[[dict[str, Any]], None] | None = None,
        on_log: Callable[[str, str], None] | None = None,
        runner: Callable[..., Any] | None = None,
        image: str = DEFAULT_IMAGE,
        workers: int = 2,
        credentials: dict[str, str] | None = None,
    ) -> None:
        self.db = db
        self._on_result = on_result
        self._on_log = on_log
        self._run_fn = runner or subprocess.run
        self.image = image or DEFAULT_IMAGE
        self.workers = max(1, min(int(workers or 1), DOCKER_MAX_WORKERS))
        self._creds = dict(credentials or {})
        self.stop_event = threading.Event()
        self._lock = threading.RLock()
        self._active_containers: set[str] = set()

    def cleanup(self) -> None:
        self.stop_event.set()
        with self._lock:
            names = list(self._active_containers)
            self._active_containers.clear()
        for cname in names:
            try:
                self._run_fn(
                    ["docker", "rm", "-f", cname],
                    capture_output=True,
                    text=True,
                    timeout=8,
                    **hidden_process_kwargs(),
                )
            except Exception:
                pass

    def run(self, tasks: list[tuple[dict[str, Any], str, int]], opts: dict[str, Any]) -> dict[str, int]:
        shards = shard_tasks(tasks, self.workers)
        if not shards:
            return {"ok": 0, "fail": 0, "ran": 0}

        run_id = str(int(time.time() * 1000))
        summary = {"ok": 0, "fail": 0, "ran": 0}
        stop_on_success = bool(opts.get("stop_on_success"))
        timeout = int(opts.get("timeout", 25))
        ping_host = str(opts.get("ping_host", "1.1.1.1")).strip() or "1.1.1.1"
        if not valid_ping_host(ping_host):
            if self._on_log:
                self._on_log(f"Invalid ping host: {ping_host!r}", "FAILURE")
            raise ValueError(f"invalid ping host: {ping_host!r}")
        profile_name = str(opts.get("profile_name", "default"))
        net_fp = str(opts.get("net_fp", ""))

        env = os.environ.copy()
        if self._creds.get("username"):
            env["WINDSCRIBE_USERNAME"] = self._creds["username"]
        if self._creds.get("password"):
            env["WINDSCRIBE_PASSWORD"] = self._creds["password"]

        def run_shard(worker_idx: int, shard: list[tuple[dict[str, Any], str, int]]) -> None:
            for seq, (loc, proto, port) in enumerate(shard):
                if self.stop_event.is_set():
                    break
                city = loc.get("city", "")
                node = loc.get("location", "")
                country = loc.get("country", "")
                target = connect_target_for(city, node)
                cname = build_container_name(f"{worker_idx}_{seq}", run_id)
                cmd = build_probe_command(
                    cname, self.image, target, proto, port, timeout=timeout, ping_host=ping_host
                )
                with self._lock:
                    self._active_containers.add(cname)
                t0 = time.monotonic()
                try:
                    res = self._run_fn(
                        cmd,
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=timeout + 20,
                        **hidden_process_kwargs(),
                    )
                    if res.returncode == 0:
                        parsed = parse_probe_stdout(res.stdout)
                    else:
                        parsed = {
                            "status": "FAILURE",
                            "ping": None,
                            "loss": None,
                            "duration": time.monotonic() - t0,
                            "reason": "engine_error",
                        }
                except Exception:
                    parsed = {
                        "status": "FAILURE",
                        "ping": None,
                        "loss": None,
                        "duration": time.monotonic() - t0,
                        "reason": "connect_timeout",
                    }
                finally:
                    with self._lock:
                        self._active_containers.discard(cname)

                status = parsed["status"]
                ping = parsed["ping"]
                loss = parsed["loss"]
                duration = parsed["duration"]
                reason = parsed["reason"]
                self.db.record_result(
                    node,
                    city,
                    country,
                    proto,
                    port,
                    status,
                    duration,
                    ping,
                    loss,
                    profile_name,
                    reason=reason,
                    net_fp=net_fp,
                )
                with self._lock:
                    summary["ran"] += 1
                    if status == "SUCCESS":
                        summary["ok"] += 1
                    else:
                        summary["fail"] += 1
                if self._on_result:
                    self._on_result(
                        {
                            "city": city,
                            "node": node,
                            "country": country,
                            "proto": proto,
                            "port": int(port),
                            "status": status,
                            "duration": duration,
                            "ping": ping,
                            "loss": loss,
                            "reason": reason,
                            "net_fp": net_fp,
                            "speed_mbps": None,
                        }
                    )
                if self._on_log:
                    self._on_log(
                        f"[Docker-{worker_idx}] {city} ({country}) via {proto}:{port} -> {status}",
                        "SUCCESS" if status == "SUCCESS" else "FAILURE",
                    )
                if status == "SUCCESS" and stop_on_success:
                    self.stop_event.set()
                    break

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(shards)) as pool:
            futs = [pool.submit(run_shard, idx + 1, shard) for idx, shard in enumerate(shards)]
            for fut in futs:
                fut.result()
        return summary
