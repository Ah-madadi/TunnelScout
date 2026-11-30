"""The connection grace window.

A handshake that lands at the last second was being recorded as a timeout even though the client had
already reported Connected. The window only opens for a connection that is genuinely forming.
"""
import main


class Clock:
    """A clock the test advances explicitly; wait() burns the same second.

    It refuses to advance past `limit`, so a polling loop with no exit condition fails the test
    instead of hanging the suite. Without that, the very bug these tests exist to catch - a loop that
    never returns - would freeze pytest itself.
    """

    def __init__(self, start=0.0, limit=600.0):
        self.t = start
        self.limit = limit

    def now(self):
        return self.t

    def wait(self, seconds):
        self.t += seconds
        if self.t > self.limit:
            raise AssertionError(
                f"time advanced past {self.limit}s: the polling loop never returned")
        return False          # never the stop_event's "stopped"


class Waiter(main.WindscribeWorker):
    """wait_for_connection over a scripted sequence of status outputs."""

    def __init__(self, clock, statuses, stop_event=None):
        self.clock = clock
        self.statuses = list(statuses)
        self.stop_event = stop_event or type("E", (), {"wait": clock.wait, "is_set": lambda _s: False})()

    def now(self):
        return self.clock.now()

    def run_cli(self, _args, timeout=None):
        # one poll per scripted status; when the script runs out the last one repeats.
        # It costs no wall clock: wait() is the only thing that advances time, as in the real loop.
        out = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        return 0, out

    def log(self, *a, **k):
        pass

    wait_for_connection = main.WindscribeWorker.wait_for_connection


CONNECTED = "Status: Connected\n"
CONNECTING = "Status: Connecting to Prague\n"
DOWN = "Status: Disconnected\n"


def test_a_connection_confirmed_at_the_deadline_is_still_a_success():
    # 24 seconds of "connecting", then Connected. Without a grace window the deadline check fires
    # first and the route is recorded as a timeout even though it came up.
    clock = Clock()
    statuses = [CONNECTING] * 24 + [CONNECTED] * 5
    ok, duration = Waiter(clock, statuses).wait_for_connection(0.0, timeout=25)
    assert ok is True, "a handshake at 24s of 25 is a working route"
    assert duration >= 24


def test_the_grace_window_is_bounded():
    # It waits CONNECT_GRACE_SECONDS, not forever.
    clock = Clock()
    # Connected exactly once, then the tunnel flaps: never three stable reads
    statuses = [CONNECTING] * 23 + [CONNECTED] + [DOWN] * 40
    ok, _ = Waiter(clock, statuses).wait_for_connection(0.0, timeout=25)
    assert ok is False
    assert clock.now() <= 25 + main.CONNECT_GRACE_SECONDS + 3, "the grace must end"


def test_a_route_that_never_answered_gets_no_grace():
    # Every failed route in a 200-server sweep waiting four extra seconds would add 13 minutes.
    clock = Clock()
    ok, _ = Waiter(clock, [DOWN] * 60).wait_for_connection(0.0, timeout=25)
    assert ok is False
    assert clock.now() <= 25, f"gave up at {clock.now()}, past the timeout with no grace due"


def test_a_dropped_request_still_returns_early():
    # The existing behaviour: no "Connecting to" within the grace period means the client dropped it.
    clock = Clock()
    ok, _ = Waiter(clock, [DOWN] * 60).wait_for_connection(0.0, timeout=25)
    assert ok is False
    assert clock.now() <= main.DROPPED_REQUEST_GRACE + 2


def test_a_normal_fast_connection_is_unaffected():
    clock = Clock()
    ok, duration = Waiter(clock, [CONNECTING] + [CONNECTED] * 5).wait_for_connection(0.0, timeout=25)
    assert ok is True
    assert duration < 10


def test_a_route_stuck_at_connecting_forever_still_gives_up():
    # The bug the user hit: the loop had no exit once the grace path was entered, so the first route
    # that stayed at "Connecting to" froze the whole run at test 1 and never advanced.
    clock = Clock()
    ok, _ = Waiter(clock, [CONNECTING] * 500).wait_for_connection(0.0, timeout=25)
    assert ok is False
    assert clock.now() <= 25, f"hung at {clock.now()}s - the loop must end at the deadline"


def test_a_stuck_connecting_route_costs_at_most_the_timeout():
    # And it must not be given a grace window: it never connected, so there is nothing to confirm.
    clock = Clock()
    Waiter(clock, [CONNECTING] * 500).wait_for_connection(0.0, timeout=10)
    assert clock.now() <= 10 + 1
