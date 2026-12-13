"""Auto-failover tunnel watchdog for TunnelScout (v1.9.0 core).

Implements the 4-stage safe recovery ladder:
  0. Grace during Windscribe's own Connecting/Checking handshake.
  1. Pause in `waiting_for_net` if base ISP internet is down (never mark healthy servers dead).
  2. Retry the exact same route once (handles momentary DPI/NAT hiccups without changing IP/city).
  3. Escalate to another protocol/port on the SAME server, then another server in the SAME country
     (cross-country failover stays disabled unless `allow_country_switch=True`).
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


def _country_group(name):
    """Collapse regional splits like 'US Central'/'US West' or 'Canada East'/'West' to one nation."""
    s = (name or "").strip().lower()
    if s in ("us", "usa", "united states") or s.startswith("us "):
        return "us"
    if s == "canada" or s.startswith("canada "):
        return "canada"
    return s


def pick_fallback_route(candidates, current_route=None, failed_keys=None, net_fp="",
                        allow_country_switch=False):
    """Choose the safest next route, preferring same server -> same region/nation -> cross-country."""
    cur = route_id(current_route)
    cur_country = (current_route or {}).get("country", "")
    cur_group = _country_group(cur_country)
    cur_city = (current_route or {}).get("city", "")
    cur_node = (current_route or {}).get("node", "") or (current_route or {}).get("location", "")
    failed = set(failed_keys or ())

    eligible = []
    for row in candidates or ():
        rid = route_id(row)
        if rid is None or rid == cur or rid in failed:
            continue
        if not allow_country_switch and cur_group and _country_group(row.get("country", "")) != cur_group:
            continue
        eligible.append(row)
    if not eligible:
        return None

    def rank(r):
        same_srv = 0 if (cur_city and r.get("city") == cur_city
                         and (r.get("node", "") or r.get("location", "")) == cur_node) else 1
        same_region = 0 if (cur_country and r.get("country") == cur_country) else 1
        same_country = 0 if (cur_group and _country_group(r.get("country", "")) == cur_group) else 1
        net_match = 0 if (net_fp and _same_network(r.get("net_fp"), net_fp)) else 1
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
    """Background monitor driving the safe recovery ladder after sustained tunnel drops."""

    def __init__(
        self,
        check_fn,
        candidates_fn,
        on_failover,
        on_event=None,
        status_fn=None,
        net_check_fn=None,
        interval_sec=12.0,
        max_failures=2,
        cooldown_sec=25.0,
        allow_country_switch=False,
        retry_same_once=True,
        clock=None,
    ):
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
        self._thread = None
        self._current = None
        self._original = None
        self._net_fp = ""
        self._failures = 0
        self._failed_keys = set()
        self._retried_same = set()
        self._waiting_for_net = False
        self._exhausted_emitted = False
        self._last_failover_at = -1e9

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def set_current_route(self, route, net_fp=None):
        with self._lock:
            self._current = route
            if self._original is None:
                self._original = route
            if net_fp is not None:
                self._net_fp = net_fp
            self._failures = 0
            self._exhausted_emitted = False

    def reset_failures(self):
        with self._lock:
            self._failures = 0
            self._failed_keys.clear()
            self._retried_same.clear()
            self._waiting_for_net = False
            self._exhausted_emitted = False

    def start(self, current_route=None, net_fp="", original_route=None):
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

    def _base_net_up(self):
        if self._net_check_fn is None:
            return True
        try:
            return bool(self._net_check_fn())
        except Exception:
            return False

    def run_once(self):
        """Execute one monitoring pass; returns outcome token for callers and tests."""
        # If base internet was paused, check whether base connectivity returned first.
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

        # Respect Windscribe's own connecting / checking handshake window, or an explicit manual
        # disconnect in Windscribe itself (so the watchdog stops instead of reconnecting).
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

            # If base ISP internet is down, pause cleanly without blacklisting healthy routes.
            if not self._base_net_up():
                self._waiting_for_net = True
                self._failures = 0
                self._emit("waiting_for_net", self._current)
                return "waiting_for_net"

            now = self._clock()
            if now - self._last_failover_at < self.cooldown_sec:
                return "cooldown"

            cur_id = route_id(self._current)
            # Stage 1: reconnect the exact same route once before escalating servers/countries.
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
                    candidates, self._current, self._failed_keys, self._net_fp,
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

        self._emit(event_kind, nxt)
        self._on_failover(nxt)
        return event_kind

    def _loop(self):
        while not self._stop.wait(self.interval_sec):
            if self._stop.is_set():
                break
            self.run_once()

def _same_network(a, b):
    """Row key vs the network in use; imported lazily to keep this module dependency-free."""
    try:
        from network import same_network
        return bool(same_network(a, b))
    except Exception:
        return a == b
