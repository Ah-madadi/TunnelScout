"""A filtered-to-nothing scope must queue nothing, not everything.

`_build_tasks` has always read an empty key set as "every server". The sidebar filters can now
produce an empty scope, and the app used to hand that empty set to the worker: the header said 0
tests while the run tested the whole list (after clearing the stored results).
"""
import contextlib

import main

LOCS = [{"city": f"C{i}", "location": f"N{i}", "country": "X", "continent": "Y", "is_free": False}
        for i in range(5)]
BASE = {"random_cities": False, "chaos_mode": False}


def build(opts):
    # Patched as a context manager on purpose: assigning straight onto the class used to leak a
    # fake server list into every later test in the session, which surfaced as an unrelated
    # module failing a few hundred tests away.
    with _fake_locations():
        w = main.WindscribeWorker.__new__(main.WindscribeWorker)
        return w._build_tasks({"ikev2": [500]}, dict(BASE, **opts))


@contextlib.contextmanager
def _fake_locations():
    saved = main.LocationManager.load_locations
    main.LocationManager.load_locations = staticmethod(lambda: LOCS)
    try:
        yield
    finally:
        main.LocationManager.load_locations = saved


def test_an_empty_scoped_selection_queues_nothing():
    locations, tasks = build({"keys": set(), "scoped": True})
    assert locations == [] and tasks == []


def test_an_empty_unscoped_selection_still_means_every_server():
    locations, _ = build({"keys": set()})
    assert len(locations) == 5


def test_a_scoped_selection_keeps_only_its_servers():
    locations, tasks = build({"keys": {main.loc_key(LOCS[1])}, "scoped": True})
    assert [l["city"] for l in locations] == ["C1"] and len(tasks) == 1
