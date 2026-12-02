"""Favourites and free-server filtering.

Two view filters in the location picker, plus the favourites that come from the client. Everything here
runs without a network or a Tk window.
"""
import json

import main


def loc(country, city, nickname, free=False):
    return {"country": country, "city": city, "location": nickname, "continent": "X", "is_free": free}


# --- parsing `windscribe-cli locations fav` ------------------------------------------------------

def test_parses_city_and_nickname():
    out = "Bangkok - Lumphini\r\nHanoi - Long Bien\r\nSeoul - Namsan\r\n"
    assert main.parse_favourites(out) == [("Bangkok", "Lumphini"), ("Hanoi", "Long Bien"),
                                          ("Seoul", "Namsan")]


def test_parses_the_speed_suffix():
    # The real output appends this on some lines; it must not end up in the nickname.
    out = "Melbourne - Yarra (10 Gbps)\r\nKansas City - Glinda (10 Gbps)\r\n"
    assert main.parse_favourites(out) == [("Melbourne", "Yarra"), ("Kansas City", "Glinda")]


def test_a_cli_warning_is_not_read_as_a_favourite():
    # The CLI writes diagnostics to stdout (e.g. an spdlog line when it cannot rotate its log file).
    # Anything that is not "City - Nickname" must be dropped, or it becomes a phantom server.
    out = ("spdlog init failed: rotating_file_sink: failed renaming "
           "C:/Users/x/cli.log: permission denied\r\n"
           "Bangkok - Lumphini\r\n")
    assert main.parse_favourites(out) == [("Bangkok", "Lumphini")]


def test_ignores_error_and_empty_output():
    assert main.parse_favourites("Error: not logged in\n") == []
    assert main.parse_favourites("") == []
    assert main.parse_favourites("\r\n\r\n") == []


def test_a_favourite_without_a_nickname_is_dropped():
    # The real output is always "City - Nickname"; a bare city name is not a server.
    assert main.parse_favourites("Reykjavik\n") == []


# --- matching favourites against the server list --------------------------------------------------

def test_favourite_keys_match_city_and_nickname():
    locations = [loc("Thailand", "Bangkok", "Lumphini"), loc("Thailand", "Bangkok", "Old Town"),
                 loc("Japan", "Tokyo", "Shinkansen")]
    out = "Bangkok - Lumphini\n"
    assert main.favourite_keys(locations, main.parse_favourites(out)) == {"Thailand|Bangkok|Lumphini"}


def test_matching_is_case_insensitive():
    locations = [loc("Thailand", "Bangkok", "Lumphini")]
    assert main.favourite_keys(locations, [("bangkok", "lumphini")]) == {"Thailand|Bangkok|Lumphini"}


def test_a_favourite_whose_server_is_gone_is_dropped():
    # The server list changes; a stale favourite must not become a dangling key.
    locations = [loc("Thailand", "Bangkok", "Lumphini")]
    assert main.favourite_keys(locations, [("Atlantis", "Lost City")]) == set()


def test_empty_output_never_clears_the_filter():
    # Guard: an unparsed/empty answer must yield no keys, so the caller keeps what it had.
    locations = [loc("Thailand", "Bangkok", "Lumphini")]
    assert main.favourite_keys(locations, []) == set()


# --- free servers --------------------------------------------------------------------------------

def test_free_flag_comes_from_the_json(monkeypatch, tmp_path):
    data = {"data": {"locations": {"TH": {
        "name": "Thailand", "continent": "Asia",
        "pops": [
            {"name": "Bangkok - Lumphini", "status": 1, "is_premium": 0},
            {"name": "Bangkok - Old Town", "status": 1, "is_premium": 1},
        ]}}}}
    path = tmp_path / "locations.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(main, "LOCATIONS_FILE", str(path))

    loaded = main.LocationManager.load_locations()
    assert [l["is_free"] for l in loaded] == [True, False], "is_premium=0 is the free node"


def test_a_missing_premium_flag_is_treated_as_paid(monkeypatch, tmp_path):
    # An older server list without the field must not silently mark everything free.
    data = {"data": {"locations": {"TH": {
        "name": "Thailand", "continent": "Asia",
        "pops": [{"name": "Bangkok - Lumphini", "status": 1}]}}}}
    path = tmp_path / "locations.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(main, "LOCATIONS_FILE", str(path))
    assert main.LocationManager.load_locations()[0]["is_free"] is False


def test_disabled_servers_are_still_skipped(monkeypatch, tmp_path):
    data = {"data": {"locations": {"TH": {
        "name": "Thailand", "continent": "Asia",
        "pops": [{"name": "Bangkok - Lumphini", "status": 2, "is_premium": 0},
                 {"name": "Bangkok - Old Town", "status": 1, "is_premium": 0}]}}}}
    path = tmp_path / "locations.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(main, "LOCATIONS_FILE", str(path))
    names = [l["location"] for l in main.LocationManager.load_locations()]
    assert names == ["Old Town"], "a disabled node is not offered as a free one either"


# --- the filter itself ----------------------------------------------------------------------------

class FakeVar:
    def __init__(self, value=False):
        self.value = value

    def get(self):
        return self.value


class FakePicker(main.LocationPicker):
    """The filtering half of the picker, without the Tk widgets."""

    def __init__(self, locations, region="All", tokens="", free=False, favourites_only=False,
                 favourites=()):
        self._locations = locations
        self.region = region
        self.var_free = FakeVar(free)
        self.var_fav = FakeVar(favourites_only)
        self.favourites = set(favourites)
        self._tokens = tokens
        self.by_country = {}
        for l in sorted(locations, key=lambda l: (l["country"].lower(), l["city"].lower(),
                                                 l["location"].lower())):
            self.by_country.setdefault(l["country"], []).append(l)

    @property
    def entry(self):
        outer = self

        class E:
            def get(self):
                return outer._tokens
        return E()

    def _all(self):
        return [l for _, locs in self._matches()[0] for l in locs]


THAI = [loc("Thailand", "Bangkok", "Lumphini", free=True), loc("Thailand", "Bangkok", "Old Town")]


def test_no_filter_shows_everything():
    picker = FakePicker(THAI)
    assert len(picker._all()) == 2


def test_free_only_keeps_only_the_free_node():
    picker = FakePicker(THAI, free=True)
    assert [l["location"] for l in picker._all()] == ["Lumphini"]


def test_favourites_only_keeps_the_favourited_node():
    picker = FakePicker(THAI, favourites_only=True, favourites={"Thailand|Bangkok|Old Town"})
    assert [l["location"] for l in picker._all()] == ["Old Town"]


def test_both_filters_together_apply_as_an_and():
    # Lumphini is free but not a favourite; Old Town is a favourite but paid.
    picker = FakePicker(THAI, free=True, favourites_only=True,
                         favourites={"Thailand|Bangkok|Old Town"})
    assert picker._all() == []


def test_search_and_filter_compose():
    picker = FakePicker(THAI, free=True, tokens="bangkok")
    assert [l["location"] for l in picker._all()] == ["Lumphini"]
    picker = FakePicker(THAI, free=True, tokens="old")
    assert picker._all() == [], "the search cannot resurrect a filtered-out node"


def test_filters_do_not_touch_the_selection():
    # Both are view filters: a selected node stays selected while hidden.
    picker = FakePicker(THAI, free=True)
    picker.selected = {"Thailand|Bangkok|Old Town"}
    picker._all()
    assert picker.selected == {"Thailand|Bangkok|Old Town"}


# --- the worker handoff ----------------------------------------------------------------------------

def test_read_favourites_feeds_favourite_keys_directly():
    # The worker parses and hands the parsed list to favourite_keys. Passing the raw CLI text here
    # instead was a real bug: the smoke test died with 'list has no attribute splitlines'.
    favourites = main.parse_favourites("Bangkok - Lumphini\n")
    keys = main.favourite_keys([loc("Thailand", "Bangkok", "Lumphini")], favourites)
    assert keys == {"Thailand|Bangkok|Lumphini"}


def test_read_favourites_reports_an_error_instead_of_an_empty_list():
    # An empty list would silently clear the filter and look like "you have no favourites".
    worker = main.WindscribeWorker.__new__(main.WindscribeWorker)
    worker.run_cli = lambda *a, **k: (-1, "")
    worker.log = lambda *a, **k: None
    favourites, error = worker.read_favourites()
    assert favourites is None and error, "a CLI that never answers must be reported, not swallowed"


def test_read_favourites_surfaces_a_client_error():
    worker = main.WindscribeWorker.__new__(main.WindscribeWorker)
    worker.run_cli = lambda *a, **k: (0, "Error: you are not logged in")
    worker.log = lambda *a, **k: None
    favourites, error = worker.read_favourites()
    assert favourites is None and "not logged in" in error


# --- persistence ----------------------------------------------------------------------------------

def test_the_filters_are_saved_and_default_off():
    defaults = main.ConfigManager.default_settings()
    assert defaults["show_free"] is False
    assert defaults["show_favourites"] is False
    assert "starred_routes" in defaults
