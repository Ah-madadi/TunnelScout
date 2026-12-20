"""4-stage auto-failover tunnel watchdog for TunnelScout v2."""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

from tunnelscout.core.network import same_network


def route_id(route: dict[str, Any] | None) -> tuple[str, str, str, str, int] | None:
    if not isinstance(route, dict):
        return None
    return (
        route.get("country", ""),
        route.get("city", ""),
        route.get("node", "") or route.get("location", ""),
        route.get("proto", ""),
        int(route.get("port") or 0),
    )


def _country_group(name: str) -> str:
    s = (name or "").strip().lower()
    if s in ("us", "usa", "united states") or s.startswith("us "):
        return "us"
    if s == "canada" or s.startswith("canada "):
        return "canada"
    return s


def pick_fallback_route(
    candidates: list[dict[str, Any]],
    current_route: dict[str, Any] | None = None,
    failed_keys: set[tuple[str, str, str, str, int]] | None = None,
    net_fp: str = "",
    allow_country_switch: bool = False,
) -> dict[str, Any] | None:
    """Choose the safest next route: same server -> same region/country -> optional cross-country."""
    cur = route_id(current_route)
    cur_country = (current_route or {}).get("country", "")
    cur_group = _country_group(cur_country)
    cur_city = (current_route or {}).get("city", "")
    cur_node = (current_route or {}).get("node", "") or (current_route or {}).get("location", "")
    failed = set(failed_keys or ())

    eligible: list[dict[str, Any]] = []
    for row in candidates or ():
        rid = route_id(row)
        if rid is None or rid == cur or rid in failed:
            continue
        if not allow_country_switch and cur_group and _country_group(row.get("country", "")) != cur_group:
            continue
        eligible.append(row)
    if not eligible:
        return None

    def rank(r: dict[str, Any]) -> tuple[Any, ...]:
        same_srv = 0 if (cur_city and r.get("city") == cur_city and (r.get("node", "") or r.get("location", "")) == cur_node) else 1
        same_region = 0 if (cur_country and r.get("country") == cur_country) else 1
        same_country = 0 if (cur_group and _country_group(r.get("country", "")) == cur_group) else 1
        net_match = 0 if (net_fp and same_network(r.get("net_fp"), net_fp)) else 1
        bad_loss = r.get("loss") is not None and r.get("loss") > 35
        spd = r.get("speed_mbps")
        bad_speed = spd is not None and spd < 0.5
        unhealthy = 1 if (bad_loss or bad_speed) else 0
        speed_tier = 2 if bad_speed else (1 if spd is None else 0)
        loss = r.get("loss") if r.get("loss") is not None else 0.0
        ping = r.get("ping") if r.get("ping") is not None else float("inf")
        speed = -(spd or 0.0)
        return (same_country, unhealthy, same_srv, same_region, net_match, speed_tier, loss, ping, speed)

    eligible.sort(key=rank)
    return eligible[0]


class TunnelWatchdog:
    """Background monitor driving the safe 4-stage recovery ladder."""

    def __init__(
        self,
        check_fn: Callable[[], bool],
        candidates_fn: Callable[[], list[dict[str, Any]]],
        on_failover: Callable[[dict[str, Any]], Any],
        on_event: Callable[[str, Any], Any] | None = None,
        status_fn: Callable[[], str | None] | None = None,
        net_check_fn: Callable[[], bool] | None = None,
        interval_sec: float = 12.0,
        max_failures: int = 2,
        cooldown_sec: float = 25.0,
        allow_country_switch: bool = False,
        retry_same_once: bool = True,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._check_fn = check_fn
        self._candidates_fn = candidates_fn
        self._on_failover = on_failover
        self._on_event = on_event
        self._status_fn = status_fn
        self._net_check_fn = net_check_fn
        self.interval_sec = max(1.0, float(interval_sec))
        self.max_failures = max(1, int(max_failures))
        self.cooldown_sec = max(0.0, float(cooldown_sec))
        self.allow_country_switch = bool(allow_country_switch)
        self.retry_same_once = bool(retry_same_once)
        self._clock = clock or time.monotonic

        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._current: dict[str, Any] | None = None
        self._original: dict[str, Any] | None = None
        self._net_fp = ""
        self._failures = 0
        self._failed_keys: set[tuple[str, str, str, str, int]] = set()
        self._retried_same: set[tuple[str, str, str, str, int]] = set()
        self._waiting_for_net = False
        self._exhausted_emitted = False
        self._last_failover_at = -1e9

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def set_current_route(self, route: dict[str, Any] | None, net_fp: str | None = None) -> None:
        with self._lock:
            self._current = route
            if self._original is None:
                self._original = route
            if net_fp is not None:
                self._net_fp = net_fp
            self._failures = 0
            self._exhausted_emitted = False

    def reset_failures(self) -> None:
        with self._lock:
            self._failures = 0
            self._failed_keys.clear()
            self._retried_same.clear()
            self._waiting_for_net = False
            self._exhausted_emitted = False

    def start(
        self,
        current_route: dict[str, Any] | None = None,
        net_fp: str = "",
        original_route: dict[str, Any] | None = None,
    ) -> bool:
        with self._lock:
            if self.running:
                if current_route is not None:
                    self._original = original_route or current_route
                    self.set_current_route(current_route, net_fp=net_fp)
                return False
            self._stop.clear()
            if current_route is not None:
                self._current = current_route
                self._original = original_route or current_route
            elif original_route is not None:
                self._original = original_route
            self._net_fp = net_fp or ""
            self._failures = 0
            self._waiting_for_net = False
            self._exhausted_emitted = False
            self._thread = threading.Thread(target=self._loop, name="TunnelWatchdog", daemon=True)
            self._thread.start()
            return True

    def stop(self) -> None:
        self._stop.set()
        t = self._thread
        if t is not None and t.is_alive() and threading.current_thread() is not t:
            t.join(timeout=1.5)
        self._thread = None

    def _emit(self, kind: str, payload: Any = None) -> None:
        if self._on_event:
            try:
                self._on_event(kind, payload)
            except Exception:
                pass

    def _base_net_up(self) -> bool:
        if self._net_check_fn is None:
            return True
        try:
            return bool(self._net_check_fn())
        except Exception:
            return False

    def run_once(self) -> str:
        with self._lock:
            paused_for_net = self._waiting_for_net
            orig = self._original or self._current
        if paused_for_net:
            if not self._base_net_up():
                return "waiting_for_net"
            with self._lock:
                self._waiting_for_net = False
                self._failures = 0
                if orig is not None:
                    self._current = orig
                    self._last_failover_at = self._clock()
            if orig is not None:
                self._emit("net_restored", orig)
                self._on_failover(orig)
                return "failover"
            return "recovered"

        if self._status_fn is not None:
            try:
                st = self._status_fn()
            except Exception:
                st = None
            if st == "manual_disconnect":
                with self._lock:
                    self._failures = 0
                    self._waiting_for_net = False
                    self._stop.set()
                    route = self._current
                self._emit("manual_disconnect", route)
                return "manual_disconnect"
            if st == "grace":
                return "grace"

        try:
            healthy = bool(self._check_fn())
        except Exception:
            healthy = False

        with self._lock:
            if healthy:
                self._exhausted_emitted = False
                if self._failures:
                    self._failures = 0
                    self._emit("recovered", self._current)
                return "healthy"

            self._failures += 1
            self._emit("check_failed", {"failures": self._failures, "route": self._current})
            if self._failures < self.max_failures:
                return "degraded"

            if not self._base_net_up():
                self._waiting_for_net = True
                self._failures = 0
                self._emit("waiting_for_net", self._current)
                return "waiting_for_net"

            now = self._clock()
            if now - self._last_failover_at < self.cooldown_sec:
                return "cooldown"

            cur_id = route_id(self._current)
            if self.retry_same_once and cur_id is not None and cur_id not in self._retried_same:
                self._retried_same.add(cur_id)
                self._last_failover_at = now
                self._failures = 0
                nxt = self._current
                event_kind = "reconnect_same"
            else:
                if cur_id is not None:
                    self._failed_keys.add(cur_id)
                candidates = self._candidates_fn() or []
                nxt = pick_fallback_route(
                    candidates,
                    self._current,
                    self._failed_keys,
                    self._net_fp,
                    allow_country_switch=self.allow_country_switch,
                )
                if nxt is None:
                    if not self._exhausted_emitted:
                        self._exhausted_emitted = True
                        self._emit("no_fallback", self._current)
                    return "exhausted"
                self._exhausted_emitted = False
                self._last_failover_at = now
                self._failures = 0
                self._current = nxt
                event_kind = "failover"

        if nxt is not None:
            self._emit(event_kind, nxt)
            self._on_failover(nxt)
        return event_kind

    def _loop(self) -> None:
        while not self._stop.wait(self.interval_sec):
            if self._stop.is_set():
                break
            self.run_once()
