"""Parallel multi-container Windscribe probing pool (Docker-backed accelerator).

Each worker runs an isolated Linux container with `--cap-add=NET_ADMIN` and `/dev/net/tun` so
several candidate routes can be probed concurrently without interfering with the host's single
desktop Windscribe daemon. Credentials stay in process environment variables, never CLI args.
"""

import concurrent.futures
import os
import subprocess
import threading
import time

DEFAULT_IMAGE = "tunnelscout/windscribe-probe:latest"
MAX_WORKERS = 6


def _hidden_kwargs():
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def docker_available(runner=None, timeout=5):
    """Return `(True, server_version)` when the Docker daemon is reachable, else `(False, reason)`."""
    run_fn = runner or subprocess.run
    try:
        res = run_fn(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True, text=True, timeout=timeout, **_hidden_kwargs(),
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
    ver = (res.stdout or "").strip() or "ready"
    return True, ver


def shard_tasks(tasks, workers):
    """Distribute `(loc, proto, port)` tasks round-robin across up to `workers` balanced shards."""
    seq = list(tasks or [])
    if not seq:
        return []
    count = max(1, min(int(workers or 1), len(seq), MAX_WORKERS))
    shards = [[] for _ in range(count)]
    for idx, task in enumerate(seq):
        shards[idx % count].append(task)
    return [s for s in shards if s]


def build_container_name(worker_idx, run_id):
    safe_run = "".join(ch for ch in str(run_id) if ch.isalnum() or ch in ("-", "_"))[:24] or "run"
    return f"tunnelscout-w{int(worker_idx)}-{safe_run}"


def build_probe_command(container_name, image, target, proto, port, timeout=30, ping_host="1.1.1.1"):
    """Build a hardened `docker run` argv for one container probe (secrets passed by env only)."""
    return [
        "docker", "run", "--rm",
        "--name", container_name,
        "--cap-add=NET_ADMIN",
        "--device", "/dev/net/tun:/dev/net/tun",
        "-e", "WINDSCRIBE_USERNAME",
        "-e", "WINDSCRIBE_PASSWORD",
        "-e", f"TS_TARGET={target}",
        "-e", f"TS_PROTO={proto}",
        "-e", f"TS_PORT={int(port)}",
        "-e", f"TS_TIMEOUT={int(timeout)}",
        "-e", f"TS_PING_HOST={ping_host}",
        image or DEFAULT_IMAGE,
    ]


def _parse_probe_stdout(stdout):
    """Parse key=value lines printed by a probe container (`STATUS=SUCCESS`, `PING=210.4`, `LOSS=0`)."""
    data = {}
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


def _is_number(val):
    try:
        float(val)
        return True
    except (TypeError, ValueError):
        return False


class ParallelDockerPool:
    """Runs sharded VPN route probes concurrently across ephemeral Docker containers."""

    def __init__(self, app, db, runner=None, image=DEFAULT_IMAGE, workers=2, credentials=None):
        self.app = app
        self.db = db
        self._run_fn = runner or subprocess.run
        self.image = image or DEFAULT_IMAGE
        self.workers = max(1, min(int(workers or 1), MAX_WORKERS))
        self._creds = dict(credentials or {})
        self.stop_event = threading.Event()
        self._lock = threading.RLock()
        self._active_containers = set()

    def cleanup(self):
        """Force-remove any in-flight containers tracked by this pool."""
        self.stop_event.set()
        with self._lock:
            names = list(self._active_containers)
            self._active_containers.clear()
        for cname in names:
            try:
                self._run_fn(["docker", "rm", "-f", cname],
                             capture_output=True, text=True, timeout=8, **_hidden_kwargs())
            except Exception:
                pass

    def run(self, tasks, opts):
        """Probe *tasks* concurrently across container workers and record results thread-safely."""
        shards = shard_tasks(tasks, self.workers)
        if not shards:
            return {"ok": 0, "fail": 0, "ran": 0}

        run_id = str(int(time.time() * 1000))
        summary = {"ok": 0, "fail": 0, "ran": 0}
        stop_on_success = bool(opts.get("stop_on_success"))
        timeout = int(opts.get("timeout", 25))
        ping_host = opts.get("ping_host", "1.1.1.1")
        profile_name = opts.get("profile_name", "default")

        env = os.environ.copy()
        if self._creds.get("username"):
            env["WINDSCRIBE_USERNAME"] = self._creds["username"]
        if self._creds.get("password"):
            env["WINDSCRIBE_PASSWORD"] = self._creds["password"]

        def run_shard(worker_idx, shard):
            for seq, (loc, proto, port) in enumerate(shard):
                if self.stop_event.is_set():
                    break
                city = loc.get("city", "")
                node = loc.get("location", "")
                country = loc.get("country", "")
                target = f"{city} - {node}" if node else city
                cname = build_container_name(f"{worker_idx}_{seq}", run_id)
                cmd = build_probe_command(cname, self.image, target, proto, port, timeout=timeout, ping_host=ping_host)
                with self._lock:
                    self._active_containers.add(cname)
                t0 = time.monotonic()
                try:
                    res = self._run_fn(
                        cmd, env=env, capture_output=True, text=True,
                        timeout=timeout + 20, **_hidden_kwargs(),
                    )
                    parsed = _parse_probe_stdout(res.stdout) if res.returncode == 0 else {
                        "status": "FAILURE", "ping": None, "loss": None,
                        "duration": time.monotonic() - t0, "reason": "engine_error",
                    }
                except Exception:
                    parsed = {
                        "status": "FAILURE", "ping": None, "loss": None,
                        "duration": time.monotonic() - t0, "reason": "connect_timeout",
                    }
                finally:
                    with self._lock:
                        self._active_containers.discard(cname)

                status = parsed["status"]
                ping_avg = parsed["ping"]
                loss = parsed["loss"]
                dur = parsed["duration"] or (time.monotonic() - t0)
                reason = parsed["reason"]

                if self.db is not None:
                    self.db.record_result(node, city, country, proto, int(port), status,
                                          dur, ping_avg, loss, profile_name, reason=reason)
                if self.app is not None and hasattr(self.app, "post") and hasattr(self.app, "add_result_row"):
                    self.app.post(self.app.add_result_row, city, node, country, proto, int(port),
                                  status, dur, ping_avg, loss)
                with self._lock:
                    summary["ran"] += 1
                    if status == "SUCCESS":
                        summary["ok"] += 1
                    else:
                        summary["fail"] += 1
                if status == "SUCCESS" and stop_on_success:
                    self.stop_event.set()
                    break

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(shards)) as ex:
            futs = [ex.submit(run_shard, idx, shard) for idx, shard in enumerate(shards)]
            for fut in futs:
                fut.result()
        return summary
