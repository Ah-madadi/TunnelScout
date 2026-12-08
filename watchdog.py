"""Auto-failover tunnel watchdog for TunnelScout (v1.9.0 core).

Monitors an active VPN connection on a configurable cadence, tracks consecutive failures without
thrashing, and selects the best alternative route prioritizing the active network fingerprint.
"""

import threading
import time


def route_id(route):
    """Canonical tuple identifying a route dict across comparisons."""
    if not isinstance(route, dict):
        return None
    return (
        route.get("country", ""),
        route.get("city", ""),
        route.get("node", "") or route.get("location", ""),
        route.get("proto", ""),
        int(route.get("port") or 0),
    )


def pick_fallback_route(candidates, current_route=None, failed_keys=None, net_fp=""):
    """Choose the next healthiest route, skipping *current_route* and *failed_keys*."""
    cur = route_id(current_route)
    failed = set(failed_keys or ())
    eligible = []
    for row in candidates or ():
        rid = route_id(row)
        if rid is None or rid == cur or rid in failed:
            continue
        eligible.append(row)
    if not eligible:
        return None
    eligible.sort(key=lambda r: (
        0 if (net_fp and r.get("net_fp") == net_fp) else 1,
        1 if (r.get("loss") is not None and r.get("loss") > 35) else 0,
        r.get("loss") if r.get("loss") is not None else 0.0,
        r.get("ping") if r.get("ping") is not None else float("inf"),
        -(r.get("speed_mbps") or 0.0),
    ))
    return eligible[0]


class TunnelWatchdog:
    """Background monitor that triggers automatic failover after consecutive health-check drops."""

    def __init__(
        self,
        check_fn,
        candidates_fn,
        on_failover,
        on_event=None,
        interval_sec=20.0,
        max_failures=2,
        cooldown_sec=30.0,
        clock=None,
    ):
        self._check_fn = check_fn
        self._candidates_fn = candidates_fn
        self._on_failover = on_failover
        self._on_event = on_event
        self.interval_sec = max(1.0, float(interval_sec))
        self.max_failures = max(1, int(max_failures))
        self.cooldown_sec = max(0.0, float(cooldown_sec))
        self._clock = clock or time.monotonic

        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._current = None
        self._net_fp = ""
        self._failures = 0
        self._failed_keys = set()
        self._last_failover_at = -1e9

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def set_current_route(self, route, net_fp=None):
        with self._lock:
            self._current = route
            if net_fp is not None:
                self._net_fp = net_fp
            self._failures = 0

    def reset_failures(self):
        with self._lock:
            self._failures = 0
            self._failed_keys.clear()

    def start(self, current_route=None, net_fp=""):
        with self._lock:
            if self.running:
                if current_route is not None:
                    self.set_current_route(current_route, net_fp=net_fp)
                return False
            self._stop.clear()
            if current_route is not None:
                self._current = current_route
            self._net_fp = net_fp or ""
            self._failures = 0
            self._thread = threading.Thread(target=self._loop, name="TunnelWatchdog", daemon=True)
            self._thread.start()
            return True

    def stop(self):
        self._stop.set()
        t = self._thread
        if t is not None and t.is_alive() and threading.current_thread() is not t:
            t.join(timeout=1.5)
        self._thread = None

    def _emit(self, kind, payload=None):
        if self._on_event:
            try:
                self._on_event(kind, payload)
            except Exception:
                pass

    def run_once(self):
        """Execute a single health check and trigger failover if threshold + cooldown are satisfied."""
        try:
            healthy = bool(self._check_fn())
        except Exception:
            healthy = False

        with self._lock:
            if healthy:
                if self._failures:
                    self._failures = 0
                    self._emit("recovered", self._current)
                return "healthy"

            self._failures += 1
            self._emit("check_failed", {"failures": self._failures, "route": self._current})
            if self._failures < self.max_failures:
                return "degraded"

            now = self._clock()
            if now - self._last_failover_at < self.cooldown_sec:
                return "cooldown"

            cur_id = route_id(self._current)
            if cur_id is not None:
                self._failed_keys.add(cur_id)
            candidates = self._candidates_fn() or []
            nxt = pick_fallback_route(candidates, self._current, self._failed_keys, self._net_fp)
            if nxt is None:
                self._emit("no_fallback", self._current)
                return "exhausted"

            self._last_failover_at = now
            self._failures = 0
            self._current = nxt

        self._emit("failover", nxt)
        self._on_failover(nxt)
        return "failover"

    def _loop(self):
        while not self._stop.wait(self.interval_sec):
            if self._stop.is_set():
                break
            self.run_once()
