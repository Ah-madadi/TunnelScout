"""UI-agnostic test orchestration engine for TunnelScout v2."""

from __future__ import annotations

import random
import threading
import time
from typing import Any, Callable

from tunnelscout.backends.base import VpnBackend
from tunnelscout.backends.docker_pool import ParallelDockerPool, docker_available
from tunnelscout.backends.windscribe_cli import cli_server_name, connect_target_for, is_different_server
from tunnelscout.constants import MAX_STUCK_RECOVERIES
from tunnelscout.core import diagnostics as diag
from tunnelscout.core.database import DatabaseManager
from tunnelscout.core.locations import LocationManager
from tunnelscout.core.network import PingRunner, measure_tunnel_quality


class RunnerEvents:
    """Callback bundle consumed by UI bridge or headless tests."""

    def on_log(self, msg: str, tag: str = "INFO") -> None: ...
    def on_phase(self, idx: int, state: str, secs: float | None = None, label: str | None = None) -> None: ...
    def on_begin_test(self, idx: int, total: int, executed: int, city: str, node: str, country: str, route: str) -> None: ...
    def on_ping(self, result: dict[str, float] | None) -> None: ...
    def on_result(self, row: dict[str, Any]) -> None: ...
    def on_toast(self, msg: str, kind: str = "info", ms: int = 4000) -> None: ...
    def on_job_finished(self, kept_connection: str | None, kept_route: dict[str, Any] | None, ok: int, fail: int) -> None: ...
    def on_connect_finished(self, route: dict[str, Any], connected: bool, **kw: Any) -> None: ...
    def on_disconnect_finished(self, ok: bool) -> None: ...


class TestRunner:
    """Executes batch sweeps, Quick Find, Smart Probe, single Connect, and Disconnect."""

    __test__ = False
    DISCONNECT, CONNECT, SETTLE, PING, SPEED = range(5)

    def __init__(
        self,
        backend: VpnBackend,
        db: DatabaseManager,
        locations_mgr: LocationManager,
        events: RunnerEvents,
        pinger: PingRunner | None = None,
        quality_fn: Callable[[], dict[str, Any]] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.backend = backend
        self.db = db
        self.locations_mgr = locations_mgr
        self.events = events
        self.pinger = pinger or PingRunner()
        self._quality_fn = quality_fn or measure_tunnel_quality
        self._clock = clock or time.monotonic

        self.stop_event = threading.Event()
        self._state_lock = threading.Lock()
        self.running = False
        self.last_detected_free: bool | None = None
        self.last_stop_reason: str = "done"
        self.last_skipped_disconnect: int = 0
        self.last_qc_errors: dict[str, int] = {}
        self.last_scope: dict[str, int] = {}
        self.last_kept_ttfb_ms: float | None = None
        self._docker_pool: ParallelDockerPool | None = None

    def _log(self, msg: str, tag: str = "INFO") -> None:
        try:
            self.events.on_log(msg, tag)
        except Exception:
            pass

    def _phase(self, idx: int, state: str, secs: float | None = None, label: str | None = None) -> None:
        try:
            self.events.on_phase(idx, state, secs, label)
        except Exception:
            pass

    def _stop_check(self) -> bool:
        return self.stop_event.is_set()

    @staticmethod
    def _loc_key(loc: dict[str, Any]) -> str:
        return f"{loc['city']}|{loc['location']}" if loc.get("location") else loc["city"]

    @staticmethod
    def _loc_name(city: str, node: str = "") -> str:
        return f"{city} — {node}" if node else city

    @staticmethod
    def _failure_suffix(reason: str) -> str:
        return f" ({reason})" if reason else ""

    def tunnel_carries_traffic(
        self, ping_host: str, ping_count: int, expected: str | None = None
    ) -> tuple[bool, dict[str, float] | None, str | None]:
        if self.stop_event.is_set():
            return False, None, "stopped"
        before = self.backend.read_status(retries=1)
        if not before.connected:
            return False, None, "not connected before the ping"
        if expected and is_different_server(before.server, expected):
            return False, None, f"connected to {before.server} instead of {expected}"
        try:
            result, err = self.pinger.run(ping_host, ping_count, stop_check=self._stop_check)
        except TypeError:
            result, err = self.pinger.run(ping_host, ping_count)
        if self.stop_event.is_set():
            return False, result, "stopped"
        after = self.backend.read_status(retries=1)
        if not after.connected:
            return False, result, "the connection dropped during the ping"
        if result:
            return True, result, None
        return False, None, err

    def settle_and_ping(
        self, ping_host: str, ping_count: int, settle: int, expected: str | None
    ) -> tuple[bool, dict[str, float] | None, str | None]:
        if settle > 0:
            self._phase(self.SETTLE, "active")
            self.stop_event.wait(settle)
            self._phase(self.SETTLE, "done", float(settle))
        else:
            self._phase(self.SETTLE, "skip")
        if self.stop_event.is_set():
            return False, None, "stopped"

        self._phase(self.PING, "active")
        t_ping = self._clock()
        carried, result, err = self.tunnel_carries_traffic(ping_host, ping_count, expected=expected)
        self._phase(self.PING, "done" if carried else "fail", self._clock() - t_ping)
        self.events.on_ping(result)
        if isinstance(result, dict):
            self._log(
                f"Ping avg {result['avg']:.0f} ms (min {result['min']:.0f} / "
                f"max {result['max']:.0f}), loss {result['loss']:.0f}%",
                "INFO",
            )
        else:
            self._log(f"Ping failed: {err}", "WARN")
        return carried, result, err

    def start(self, work_plan: dict[str, list[int]], opts: dict[str, Any]) -> bool:
        with self._state_lock:
            if self.running:
                return False
            self.stop_event.clear()
            self.running = True
            threading.Thread(target=self._run, args=(work_plan, opts), daemon=True, name="TunnelRunner").start()
            return True

    def stop(self) -> None:
        was_running = self.running
        self.stop_event.set()
        pool = self._docker_pool
        if pool is not None:
            pool.stop_event.set()
        if was_running:
            self._log("Stopping after the current step...", "WARN")

    def connect_to(
        self,
        route: dict[str, Any],
        timeout: int,
        ping_host: str = "1.1.1.1",
        settle: int = 0,
        ping_count: int = 3,
        quality_check: bool = False,
        net_fp: str = "",
        minimize_client: bool = True,
    ) -> bool:
        with self._state_lock:
            if self.running:
                return False
            self.stop_event.clear()
            self.running = True
            threading.Thread(
                target=self._connect_one,
                args=(route, timeout, ping_host, settle, ping_count, quality_check, net_fp, minimize_client),
                daemon=True,
                name="TunnelConnect",
            ).start()
            return True

    def disconnect(self) -> bool:
        with self._state_lock:
            if self.running:
                return False
            self.stop_event.clear()
            self.running = True
            threading.Thread(target=self._disconnect, daemon=True, name="TunnelDisconnect").start()
            return True

    def cleanup(self) -> None:
        pool = self._docker_pool
        if pool is not None:
            self._docker_pool = None
            try:
                pool.cleanup()
            except Exception:
                pass
        self.backend.cleanup()

    def _build_tasks(
        self, work_plan: dict[str, list[int]], opts: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], list[tuple[dict[str, Any], str, int]]]:
        explicit = opts.get("routes")
        if explicit is not None:
            locations: list[dict[str, Any]] = []
            seen_locs: set[str] = set()
            tasks: list[tuple[dict[str, Any], str, int]] = []
            for r in explicit:
                loc = {
                    "city": r["city"],
                    "location": r.get("node", ""),
                    "country": r["country"],
                    "is_free": bool(r.get("is_free")),
                }
                lk = self._loc_key(loc)
                if lk not in seen_locs:
                    seen_locs.add(lk)
                    locations.append(loc)
                tasks.append((loc, r["proto"], int(r["port"])))
            if opts.get("chaos_mode"):
                random.shuffle(tasks)
            return locations, tasks

        keys: set[str] = set(opts.get("keys") or ())
        everything = not keys and not opts.get("scoped")
        all_locs = self.locations_mgr.load_locations()
        locations = [loc for loc in all_locs if everything or self._loc_key(loc) in keys]
        if opts.get("random_cities"):
            random.shuffle(locations)
        tasks = [(loc, proto, int(port)) for loc in locations for proto, ports in work_plan.items() for port in ports]
        if opts.get("chaos_mode"):
            random.shuffle(tasks)
        return locations, tasks

    def _connect_one(
        self,
        r: dict[str, Any],
        timeout: int,
        ping_host: str,
        settle: int,
        ping_count: int,
        quality_check: bool,
        net_fp: str,
        minimize_client: bool,
    ) -> None:
        connected = False
        attempted = False
        duration = 0.0
        ping_res: dict[str, float] | None = None
        speed_mbps: float | None = None
        status_str = "FAILURE"
        reason = ""
        err: str | None = ""
        route_str = f"{r['proto']}:{r['port']}"
        try:
            if minimize_client:
                self.backend.minimize_client_window()
            loc_label = self._loc_name(r["city"], r.get("node", ""))
            country_suffix = f" ({r['country']})" if r.get("country") else ""
            self._log(f"Connecting to {loc_label}{country_suffix} via {route_str}", "HEADER")
            self._phase(self.DISCONNECT, "active")
            t0 = self._clock()
            if not self.backend.ensure_disconnected(self._stop_check):
                self._phase(self.DISCONNECT, "fail")
                self._log("Could not disconnect the current session first.", "FAILURE")
                return
            self._phase(self.DISCONNECT, "done", self._clock() - t0)

            self._phase(self.CONNECT, "active")
            target = connect_target_for(r["city"], r.get("node", ""))
            expected = cli_server_name(r["city"], r.get("node", ""))
            log_off = self.backend.read_client_log_offset()
            attempted = True
            res = self.backend.connect_and_wait(target, r["proto"], int(r["port"]), timeout, self._stop_check)
            connected, duration = res.connected, res.duration

            if not connected and self.stop_event.is_set():
                self._log("Stopped while connecting; this test was not recorded.", "WARN")
                self._phase(self.CONNECT, "skip")
                self.backend.disconnect_now()
                attempted = False
                return

            if not connected:
                reason = diag.classify_failure(self.backend.read_client_log_since(log_off), status_str, "")
                self._phase(self.CONNECT, "fail", float(timeout))
                self._log(
                    f"Could not connect to {r['city']} via {route_str}{self._failure_suffix(reason)}",
                    "FAILURE",
                )
                self.backend.disconnect_now()
                return

            self._phase(self.CONNECT, "done", duration)
            self._log(f"Connected to {loc_label}{country_suffix} via {route_str} in {duration:.2f}s", "SUCCESS")
            carried, ping_res, err = self.settle_and_ping(ping_host, ping_count, settle, expected)

            if self.stop_event.is_set():
                self._log("Stopped while pinging; this test was not recorded.", "WARN")
                self.backend.disconnect_now()
                connected = False
                attempted = False
                return

            if carried:
                status_str = "SUCCESS"
                if quality_check:
                    self._phase(self.SPEED, "active")
                    try:
                        q = self._quality_fn(stop_check=self._stop_check)
                    except TypeError:
                        q = self._quality_fn()
                    except Exception:
                        q = None
                    if isinstance(q, dict) and q.get("mbps") is not None:
                        speed_mbps = q["mbps"]
                        ttfb_ms = q.get("ttfb_ms") or 0.0
                        self._phase(self.SPEED, "done", None, f"{speed_mbps:.1f} Mbps")
                        self._log(f"Quality check: {speed_mbps:.2f} Mbps (TTFB {ttfb_ms:.0f} ms)", "INFO")
                    elif isinstance(q, dict) and q.get("ok"):
                        self._phase(self.SPEED, "done", None, "HTTPS OK")
                    else:
                        self._phase(self.SPEED, "fail", None, "no HTTPS")
                else:
                    self._phase(self.SPEED, "skip")
                if minimize_client:
                    self.backend.minimize_client_window()
            else:
                connected = False
                status_str = "DROPPED"
                reason = diag.classify_failure(self.backend.read_client_log_since(log_off), status_str, err or "")
                self._log(
                    f"{r['city']} via {route_str} reports connected but carries no traffic"
                    f"{self._failure_suffix(reason)}",
                    "FAILURE",
                )
                self.backend.disconnect_now()
        except Exception as exc:
            self._log(f"Critical Error: {exc}", "FAILURE")
        finally:
            self.running = False
            self.events.on_connect_finished(
                r,
                connected,
                ping_res=ping_res,
                duration=duration,
                status_str=status_str,
                reason=reason,
                attempted=attempted,
                speed_mbps=speed_mbps,
                net_fp=net_fp,
            )

    def _disconnect(self) -> None:
        done = False
        try:
            done = self.backend.ensure_disconnected(self._stop_check)
            self._log("Disconnected." if done else "Could not disconnect.", "INFO" if done else "FAILURE")
        finally:
            self.running = False
            self.events.on_disconnect_finished(done)

    def _emit_row(
        self,
        city: str,
        node: str,
        country: str,
        proto: str,
        port: int,
        status: str,
        duration: float,
        ping: float | None,
        loss: float | None,
        profile_name: str,
        reason: str = "",
        net_fp: str = "",
        speed_mbps: float | None = None,
    ) -> dict[str, Any]:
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
            speed_mbps=speed_mbps,
        )
        row = {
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
            "speed_mbps": speed_mbps,
            "tested_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        self.events.on_result(row)
        return row

    def _run(self, work_plan: dict[str, list[int]], opts: dict[str, Any]) -> None:
        kept_connection: str | None = None
        kept_route: dict[str, Any] | None = None
        ok = fail = executed = 0
        stuck_recoveries = 0
        consec_disconnect_fails = 0
        self.last_stop_reason = "done"
        self.last_skipped_disconnect = 0
        self.last_qc_errors = {}
        self.last_scope = {}
        self.last_kept_ttfb_ms = None
        quality_gate_active = bool(opts.get("quality_check"))
        slow_rejects = 0
        net_fp = str(opts.get("net_fp", ""))
        minimize_client = bool(opts.get("minimize_windscribe", True))
        profile_name = str(opts.get("profile_name", "Manual"))

        try:
            if minimize_client:
                self.backend.minimize_client_window()

            locations, tasks = self._build_tasks(work_plan, opts)
            if not locations:
                self._log("No locations match the selection (or locations.json is missing).", "FAILURE")
                return

            total = len(tasks)
            self.last_scope = {"loc": len(locations), "tests": total}

            skip_paid = False
            free_acc: bool | None = None
            if opts.get("quick_find") or opts.get("routes") is None or opts.get("probe_candidates"):
                free_acc = self.backend.detect_free_account()
                if free_acc is not None:
                    self.last_detected_free = free_acc
                if free_acc is True:
                    skip_paid = True
                    self._log("Free Windscribe account detected; testing free servers only.", "WARN")
                elif free_acc is False:
                    self._log("Windscribe Pro account detected; testing all regions.", "INFO")

            probe_candidates = opts.get("probe_candidates") or []
            if probe_candidates:
                self._log(f"Queued {len(locations)} locations, {total} tests", "HEADER")
                seen_c: set[tuple[str, int]] = set()
                combos: list[tuple[str, int]] = []
                for _l, p, port in tasks:
                    pair = (p, int(port))
                    if pair not in seen_c:
                        seen_c.add(pair)
                        combos.append(pair)
                adv_combos = list(opts.get("advisory_combos") or [])
                if free_acc is True:
                    free_cands = [c for c in probe_candidates if c.get("is_free")]
                    if free_cands:
                        probe_candidates = free_cands
                    else:
                        self.last_stop_reason = "free_no_servers"
                    capped = diag.quick_probe_combos(combos, advisory_combos=adv_combos)
                    if capped:
                        combos = capped
                    total = len(combos)
                    self._log(
                        f"Smart Probe (Free account): testing {len(combos)} high-yield routes per server.",
                        "INFO",
                    )
                batches = [[(cand, proto, port) for proto, port in combos] for cand in probe_candidates]
            else:
                if skip_paid:
                    free_tasks = [t for t in tasks if t[0].get("is_free")]
                    if free_tasks:
                        free_locs = {self._loc_key(t[0]) for t in free_tasks}
                        self._log(
                            f"Queued {len(free_locs)} free locations, {len(free_tasks)} tests "
                            f"(filtered from {len(locations)} locations, {total} tests)",
                            "HEADER",
                        )
                    else:
                        self._log(f"Queued {len(locations)} locations, {total} tests", "HEADER")
                else:
                    self._log(f"Queued {len(locations)} locations, {total} tests", "HEADER")
                batches = [tasks]

            for b_idx, batch_tasks in enumerate(batches):
                is_probe = bool(probe_candidates)
                if skip_paid:
                    kept = [t for t in batch_tasks if t[0].get("is_free")]
                    if kept:
                        batch_tasks = kept
                    else:
                        self._log("No free servers in this batch; using the mixed queue.", "WARN")

                has_next = is_probe and (b_idx + 1 < len(batches))
                cand_ok = 0
                switched_invalid = False
                aborted = False
                effective_stop_on_success = bool(opts.get("stop_on_success")) or (is_probe and free_acc is True)

                if opts.get("resume") and opts.get("routes") is None and not is_probe and not opts.get("quick_find"):
                    before = len(batch_tasks)
                    tested = self.db.tested_route_keys(net_fp=net_fp or None)
                    batch_tasks = [
                        t
                        for t in batch_tasks
                        if (t[0].get("location", ""), t[0]["city"], t[0]["country"], t[1], int(t[2])) not in tested
                    ]
                    skipped = before - len(batch_tasks)
                    if skipped:
                        self._log(
                            f"Skip already tested: skipped {skipped} tested routes ({len(batch_tasks)} remaining).",
                            "INFO",
                        )
                    if not batch_tasks:
                        self._log("All selected routes were already tested; nothing remaining to run.", "WARN")
                        continue

                total = len(batch_tasks)
                workers = int(opts.get("parallel_workers") or 1)
                if workers > 1 and total > 1 and not is_probe:
                    dok, dinfo = docker_available()
                    if dok:
                        self._log(
                            f"Running {total} tests concurrently across {workers} Docker workers ({dinfo})...",
                            "INFO",
                        )
                        pool = ParallelDockerPool(
                            self.db,
                            on_result=self.events.on_result,
                            on_log=self._log,
                            workers=workers,
                        )
                        self._docker_pool = pool
                        try:
                            summary = pool.run(batch_tasks, opts)
                        finally:
                            if self._docker_pool is pool:
                                self._docker_pool = None
                        ok += summary.get("ok", 0)
                        fail += summary.get("fail", 0)
                        break
                    self._log(f"Docker parallel mode unavailable ({dinfo}); using sequential mode.", "WARN")

                has_free_in_batch = any(t[0].get("is_free") for t in batch_tasks)
                batch_skipped_paid = 0
                if b_idx > 0 and batch_tasks:
                    cand = batch_tasks[0][0]
                    self._log(f"Smart Probe: trying fallback server {cand['city']} ({cand['country']})", "HEADER")

                for i, (loc, proto, port) in enumerate(batch_tasks, 1):
                    if self.stop_event.is_set():
                        break
                    if skip_paid and not loc.get("is_free") and has_free_in_batch:
                        batch_skipped_paid += 1
                        continue

                    city, node, country = loc["city"], loc.get("location", ""), loc["country"]
                    route_str = f"{proto}:{port}"

                    executed += 1
                    self.events.on_begin_test(i, total, executed, city, node, country, route_str)
                    self._log(f"[{i}/{total}] {city} ({country}) via {route_str}", "HEADER")

                    self._phase(self.DISCONNECT, "active")
                    t0 = self._clock()
                    if not self.backend.ensure_disconnected(self._stop_check):
                        self._phase(self.DISCONNECT, "fail")
                        recovered = False
                        is_hung = self.backend.engine_is_hung()
                        if not is_hung:
                            consec_disconnect_fails += 1
                        should_recover = (
                            (is_hung or consec_disconnect_fails == 2)
                            and stuck_recoveries < MAX_STUCK_RECOVERIES
                        )
                        if should_recover:
                            stuck_recoveries += 1
                            recovered = self.backend.recover_engine(self._stop_check)
                            if recovered:
                                consec_disconnect_fails = 0
                                self._log(
                                    "Windscribe stopped answering; restarted it."
                                    if is_hung
                                    else "Windscribe could not disconnect; restarted it.",
                                    "WARN",
                                )
                                if not self.backend.wait_until_accepts_connect(
                                    connect_target_for(city, node), proto, port, self._stop_check
                                ):
                                    if self.stop_event.is_set():
                                        break
                                    self._emit_row(
                                        city, node, country, proto, port, "CLI_STUCK", 0.0, None, None,
                                        profile_name, reason="engine_error", net_fp=net_fp,
                                    )
                                    fail += 1
                                    continue
                        if not recovered:
                            if self.stop_event.is_set():
                                break
                            fail += 1
                            if is_hung:
                                self.last_stop_reason = "engine_hung"
                                self._log(
                                    f"Windscribe stopped answering and could not be restarted "
                                    f"({stuck_recoveries}/{MAX_STUCK_RECOVERIES} restarts used).",
                                    "FAILURE",
                                )
                                aborted = True
                                break
                            self.last_skipped_disconnect += 1
                            if consec_disconnect_fails >= 3:
                                self.last_stop_reason = "disconnect_failed"
                                self._log(
                                    f"Could not disconnect after {consec_disconnect_fails} consecutive attempts; "
                                    "aborting run. Please disconnect or restart Windscribe manually.",
                                    "FAILURE",
                                )
                                aborted = True
                                break
                            self._log("Could not disconnect, skipping this test.", "FAILURE")
                            continue
                    else:
                        consec_disconnect_fails = 0

                    self._phase(self.DISCONNECT, "done", self._clock() - t0)
                    if self.stop_event.is_set():
                        break

                    self._phase(self.CONNECT, "active")
                    target = connect_target_for(city, node)
                    log_off = self.backend.read_client_log_offset()
                    res = self.backend.connect_and_wait(target, proto, port, int(opts["timeout"]), self._stop_check)

                    if res.invalid_location:
                        self._phase(self.CONNECT, "fail")
                        self._log(f"{city} is unavailable, skipping.", "FAILURE")
                        self._emit_row(
                            city, node, country, proto, port, "INVALID_LOC", 0.0, None, None,
                            profile_name, reason="server_unavailable", net_fp=net_fp,
                        )
                        fail += 1
                        if (
                            free_acc is not False
                            and not loc.get("is_free")
                            and not skip_paid
                            and (opts.get("quick_find") or opts.get("routes") is None)
                        ):
                            skip_paid = True
                            self._log("Skipping paid-only servers for this free account.", "WARN")
                        if is_probe and has_next:
                            switched_invalid = True
                            break
                        continue

                    if res.engine_dead:
                        self._phase(self.CONNECT, "fail")
                        restarted = False
                        if stuck_recoveries < MAX_STUCK_RECOVERIES:
                            stuck_recoveries += 1
                            restarted = self.backend.recover_engine(self._stop_check)
                        if restarted:
                            self._phase(self.CONNECT, "active")
                            if not self.backend.wait_until_accepts_connect(target, proto, port, self._stop_check):
                                if self.stop_event.is_set():
                                    aborted = True
                                    break
                                self._emit_row(
                                    city, node, country, proto, port, "CLI_STUCK", 0.0, None, None,
                                    profile_name, reason="engine_error", net_fp=net_fp,
                                )
                                fail += 1
                                continue
                            res = self.backend.connect_and_wait(
                                target, proto, port, int(opts["timeout"]), self._stop_check
                            )
                            if res.engine_dead:
                                self._emit_row(
                                    city, node, country, proto, port, "CLI_STUCK", 0.0, None, None,
                                    profile_name, reason="engine_error", net_fp=net_fp,
                                )
                                fail += 1
                                continue
                        else:
                            if self.stop_event.is_set():
                                aborted = True
                                break
                            self._emit_row(
                                city, node, country, proto, port, "CLI_STUCK", 0.0, None, None,
                                profile_name, reason="engine_error", net_fp=net_fp,
                            )
                            fail += 1
                            self.last_stop_reason = "engine_hung"
                            aborted = True
                            break

                    if res.stopped or (self.stop_event.is_set() and not res.connected):
                        self.backend.disconnect_now()
                        self._log("Stopped while connecting; this test was not recorded.", "WARN")
                        aborted = True
                        break

                    connected, duration = res.connected, res.duration
                    ping_avg = loss = speed_mbps = ttfb_ms = None
                    quality_ok = True
                    carried = False
                    status_str = "FAILURE"
                    err: str | None = ""
                    reason = ""

                    if connected:
                        self._phase(self.CONNECT, "done", duration)
                        self._log(f"Connected to {self._loc_name(city, node)} via {route_str} in {duration:.2f}s", "SUCCESS")
                        carried, ping_res, err = self.settle_and_ping(
                            opts["ping_host"],
                            int(opts["ping_count"]),
                            int(opts["settle"]),
                            cli_server_name(city, node),
                        )
                        if isinstance(ping_res, dict):
                            ping_avg, loss = ping_res["avg"], ping_res["loss"]

                        if carried:
                            status_str = "SUCCESS"
                            ok += 1
                            cand_ok += 1
                            if opts.get("quality_check") and not self.stop_event.is_set() and diag.route_health(loss) <= 1:
                                self._phase(self.SPEED, "active")
                                try:
                                    q = self._quality_fn(stop_check=self._stop_check)
                                except TypeError:
                                    q = self._quality_fn()
                                except Exception:
                                    q = None
                                if isinstance(q, dict):
                                    speed_mbps = q.get("mbps")
                                    ttfb_ms = q.get("ttfb_ms")
                                    min_mbps = float(opts.get("min_speed_mbps", 0.5))
                                    if q.get("dns_error"):
                                        self.last_qc_errors["dns"] = self.last_qc_errors.get("dns", 0) + 1
                                        self._phase(self.SPEED, "skip", None, "DNS N/A")
                                        self._log(
                                            f"Quality check skipped on {route_str} (DNS lookup failed; ping passed).",
                                            "WARN",
                                        )
                                    elif q.get("ssl_error"):
                                        self.last_qc_errors["ssl"] = self.last_qc_errors.get("ssl", 0) + 1
                                        self._phase(self.SPEED, "skip", None, "SSL N/A")
                                        self._log(
                                            f"Quality check skipped on {route_str} (SSL certificate error; ping passed).",
                                            "WARN",
                                        )
                                    elif not q.get("ok") or (speed_mbps is not None and speed_mbps < min_mbps):
                                        if not q.get("ok"):
                                            err_low = str(q.get("error") or "").lower()
                                            qc_kind = "timeout" if ("timed out" in err_low or "timeout" in err_low) else "http"
                                        else:
                                            qc_kind = "speed_low"
                                        self.last_qc_errors[qc_kind] = self.last_qc_errors.get(qc_kind, 0) + 1
                                        detail = (
                                            f"{speed_mbps:.2f} Mbps < {min_mbps} Mbps"
                                            if speed_mbps is not None
                                            else (q.get("error") or "no HTTPS")
                                        )
                                        bar_txt = f"{speed_mbps:.1f} Mbps" if speed_mbps is not None else "no HTTPS"
                                        self._phase(self.SPEED, "fail", None, bar_txt)
                                        if effective_stop_on_success and quality_gate_active:
                                            quality_ok = False
                                            reason = "quality_slow"
                                            slow_rejects += 1
                                            self._log(f"Route {route_str} failed quality check ({detail}); keeping search going.", "WARN")
                                            self.events.on_toast(f"Skipped {route_str}: slow ({detail})", "warn", 4200)
                                            if slow_rejects >= 3 and q.get("ok"):
                                                quality_gate_active = False
                                                self._log("Quality speed gate paused for this run (slow base ISP).", "WARN")
                                    elif speed_mbps is not None:
                                        self._phase(self.SPEED, "done", None, f"{speed_mbps:.1f} Mbps")
                                        self._log(f"Quality check: {speed_mbps:.2f} Mbps (TTFB {(ttfb_ms or 0.0):.0f} ms)", "INFO")
                                    else:
                                        self._phase(self.SPEED, "done", None, "HTTPS OK")
                                else:
                                    self._phase(self.SPEED, "fail", None, "no HTTPS")
                            else:
                                self._phase(self.SPEED, "skip")
                        else:
                            if self.stop_event.is_set() and err == "stopped":
                                kept_connection = f"{self._loc_name(city, node)} · {route_str}"
                                kept_route = {
                                    "city": city,
                                    "node": node,
                                    "country": country,
                                    "proto": proto,
                                    "port": int(port),
                                    "status": "SUCCESS",
                                    "duration": duration,
                                    "ping": ping_avg,
                                    "loss": loss,
                                    "reason": "",
                                    "net_fp": net_fp,
                                    "speed_mbps": speed_mbps,
                                    "tested_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                }
                                self._log(f"Stopped while connected; staying on {kept_connection}.", "SUCCESS")
                                aborted = True
                                break
                            fail += 1
                            status_str = "DROPPED"
                            reason = diag.classify_failure(
                                self.backend.read_client_log_since(log_off), status_str, err or ""
                            )
                            self._log(
                                f"Connected but the tunnel dropped: {err}{self._failure_suffix(reason)}",
                                "FAILURE",
                            )
                    else:
                        fail += 1
                        self._phase(self.CONNECT, "fail", float(opts["timeout"]))
                        reason = diag.classify_failure(
                            self.backend.read_client_log_since(log_off), status_str, err or ""
                        )
                        self._log(f"Timed out on {route_str}{self._failure_suffix(reason)}", "FAILURE")

                    row = self._emit_row(
                        city,
                        node,
                        country,
                        proto,
                        port,
                        status_str,
                        duration,
                        ping_avg,
                        loss,
                        profile_name,
                        reason=reason,
                        net_fp=net_fp,
                        speed_mbps=speed_mbps,
                    )

                    if carried:
                        if self.stop_event.is_set():
                            kept_connection = f"{self._loc_name(city, node)} · {route_str}"
                            kept_route = row
                            self.last_kept_ttfb_ms = round(float(ttfb_ms), 1) if ttfb_ms is not None else None
                            self._log(f"Stopped while connected; staying on {kept_connection}.", "SUCCESS")
                            aborted = True
                            break
                        if effective_stop_on_success:
                            loss_ok = diag.route_health(loss) <= 1
                            if not loss_ok:
                                self._log(f"Route {route_str} had {loss:.0f}% packet loss (>35%); keeping search going.", "WARN")
                            elif quality_ok:
                                kept_connection = f"{self._loc_name(city, node)} · {route_str}"
                                kept_route = row
                                self.last_kept_ttfb_ms = round(float(ttfb_ms), 1) if ttfb_ms is not None else None
                                label = "Smart Probe" if (is_probe and free_acc is True and not opts.get("stop_on_success")) else "Stop on success"
                                self._log(f"{label}: staying connected to {kept_connection}.", "SUCCESS")
                                aborted = True
                                break

                    self.backend.disconnect_now()
                    self.stop_event.wait(0.5)

                if batch_skipped_paid:
                    self._log(f"Skipped {batch_skipped_paid} paid-only servers for this Free account.", "WARN")

                if self.stop_event.is_set() or aborted or kept_connection:
                    break
                if not is_probe or cand_ok > 0:
                    break
                if has_next and not switched_invalid and batch_tasks:
                    self._log(
                        f"Smart Probe: 0 working routes on {batch_tasks[0][0]['city']}; retrying on another server.",
                        "WARN",
                    )

        except Exception as exc:
            self._log(f"Critical Error: {exc}", "FAILURE")
        finally:
            if self.last_stop_reason == "done" and self.stop_event.is_set():
                self.last_stop_reason = "user_stop"
            self.running = False
            self.events.on_job_finished(kept_connection, kept_route, ok, fail)
