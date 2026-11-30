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


CHECKING = "Login:       Logged in\nConnection:  Connected to Prague (checking the connection)\n"
CONNECTING_ONLY = "Login:       Logged in\nConnection:  Connecting to Prague\n"
CONNECTED_ONLY = "Login:       Logged in\nConnection:  Connected to Prague\n"
DISCONNECTED_ONLY = "Login:       Logged in\nConnection:  Disconnected\n"
# A bare "Connecting" with no city: the client let go of the server it was told to use.
BARE_CONNECTING = "Login:       Logged in\nConnection:  Connecting\n"


def test_a_client_that_let_go_of_the_server_ends_the_wait():
    # Measured with the real CLI: after a failed tunnel test the status drops to a bare "Connecting"
    # with no city name and stays there for ever. That bare word is the give-up signal. The earlier
    # rule keyed off "checking" being followed by any non-connected line, which also fired for the
    # named "Connecting to <city>" that a working route passes through on its way to a second test.
    clock = Clock()
    worker = Waiter(clock, [CONNECTING_ONLY] + [CHECKING] * 14 + [BARE_CONNECTING] * 40)
    ok, _ = worker.wait_for_connection(0.0, timeout=30)
    assert ok is False
    assert clock.now() <= 20, f"waited {clock.now()}s; the client had let go at ~15s"


def test_a_brief_bare_connecting_dip_is_a_retry_not_a_failure():
    # The working route's measured sequence includes a two-second dip into bare "Connecting" between
    # two tunnel tests, and then it connects. Anything that reads the dip as a verdict throws away
    # the only kind of route this network has.
    clock = Clock()
    statuses = ([CONNECTING_ONLY] + [CHECKING] * 5 + [BARE_CONNECTING] * 2
                + [CHECKING] * 6 + [CONNECTED_ONLY] * 4)
    ok, _ = Waiter(clock, statuses).wait_for_connection(0.0, timeout=30)
    assert ok is True


def test_a_named_connecting_that_goes_on_is_not_a_give_up():
    # "Connecting to Prague" is the client still working on that server: it gets its whole budget.
    clock = Clock()
    worker = Waiter(clock, [CONNECTING_ONLY] * 200)
    ok, _ = worker.wait_for_connection(0.0, timeout=10)
    assert ok is False
    assert clock.now() <= 11


def test_a_tunnel_test_that_succeeds_is_still_a_connection():
    clock = Clock()
    worker = Waiter(clock, [CHECKING] * 3 + [CONNECTED_ONLY] * 5)
    ok, _ = worker.wait_for_connection(0.0, timeout=30)
    assert ok is True
    assert clock.now() < 15


def test_the_early_exit_needs_the_checking_stage_first():
    # A route that never reached "checking" must not be cut short by this rule; it keeps the old
    # behaviour (give up at DROPPED_REQUEST_GRACE when the request was never picked up).
    clock = Clock()
    worker = Waiter(clock, [DISCONNECTED_ONLY] * 60)
    ok, _ = worker.wait_for_connection(0.0, timeout=30)
    assert ok is False
    assert clock.now() <= main.DROPPED_REQUEST_GRACE + 2


def test_disconnected_is_the_clients_own_verdict_and_ends_the_wait():
    # Measured with windscribe-cli on this machine: a dead route answers "Connecting to Adelaide -
    # Oval" and then says "Disconnected" at ~18s, with no "checking" stage at all. The app used to
    # ignore that word and burn the rest of a 30s budget.
    clock = Clock()
    worker = Waiter(clock, [CONNECTING_ONLY] * 15 + [DISCONNECTED_ONLY] * 40)
    ok, _ = worker.wait_for_connection(0.0, timeout=30)
    assert ok is False
    assert clock.now() <= 20, f"waited {clock.now()}s for a verdict the client gave at ~18s"


def test_a_slow_route_is_not_cut_off_mid_tunnel_test():
    # A working route here needs ~53s: 11s of "Connecting", 12s of "checking", a brief fall back to
    # "Connecting", then 26s of "checking" again before it settles. The user's 30s timeout used to
    # kill it in the middle of the first tunnel test.
    clock = Clock()
    statuses = ([CONNECTING_ONLY] * 11 + [CHECKING] * 12 + [CONNECTING_ONLY] * 2
                + [CHECKING] * 26 + [CONNECTED_ONLY] * 4)
    ok, duration = Waiter(clock, statuses).wait_for_connection(0.0, timeout=30)
    assert ok is True, "a route that finishes its tunnel test must not be reported as a timeout"
    assert 40 < duration < 70


def test_the_tunnel_test_grace_has_a_ceiling():
    # A client wedged in "checking" for ever must not hold up a run of thousands of tests.
    clock = Clock()
    ok, _ = Waiter(clock, [CHECKING] * 5000).wait_for_connection(0.0, timeout=30)
    assert ok is False
    assert clock.now() <= main.MAX_ROUTE_SECONDS + 2


def test_a_connection_after_the_tunnel_test_is_still_proved_by_the_ping():
    # Guard against the grace turning into "assume connected": a route that reaches Connected only
    # after the tunnel test still has to survive the stability reads.
    clock = Clock()
    statuses = [CHECKING] * 5 + [CONNECTED_ONLY] * 10
    ok, _ = Waiter(clock, statuses).wait_for_connection(0.0, timeout=5)
    assert ok is True
