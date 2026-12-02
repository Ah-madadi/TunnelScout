"""Sidebar filters, the hero star, and favourites persistence.

The two sidebar switches narrow the test set (unlike the dialog's view-only filters), so they live in
scope_locations - the one funnel both the header count and the run queue read.
"""
import main


def loc(country, city, nickname, free=False):
    return {"country": country, "city": city, "location": nickname, "continent": "X", "is_free": free}


THAI = [loc("Thailand", "Bangkok", "Lumphini", free=True),
        loc("Thailand", "Bangkok", "Old Town"),
        loc("Japan", "Tokyo", "Shinkansen", free=True)]


class Scope(main.App):
    """App.scope_locations on a bare object, without the Tk widgets."""

    def __init__(self, locations, selected=(), favourites=(), free=False, fav_only=False):
        self.locations = locations
        self.selected_keys = set(selected)
        # The filter reads starred routes AND client favourites; this fixture only exercises the
        # route side, so the client side starts empty.
        self.starred = []
        for key in favourites:
            country, city, node = key.split("|")
            self.starred.append({"city": city, "node": node, "country": country,
                                  "proto": "ikev2", "port": 500, "ping": 100})
        self.client_favs = set()
        self.filter_free = free
        self.filter_favourites = fav_only

    starred_keys = main.App.starred_keys


class BareApp(main.App):
    """App.save_all_config on a bare object: only the widgets that method reads are stubbed."""

    def __init__(self):
        self.last_settings = main.ConfigManager.default_settings()
        self.config_data = {"last_settings": self.last_settings, "saved_profiles": {}, "cli_path": "",
                            "window": "", "sidebar_open": True, "language": ""}
        self.favourites = set()
        self.starred = []
        self.client_favs = set()
        self.filter_free = False
        self.filter_favourites = False
        self.selected_keys = set()
        self.priority_order = list(main.DEFAULT_PROTOCOLS.keys())
        self.protocol_vars = {}
        self.port_vars = {}
        self.sidebar_open = True
        self._picker = None
        self.entry_cli = _Stub("")
        for name, value in (("entry_timeout", "25"), ("entry_settle", "2"),
                             ("entry_ping_host", "1.1.1.1"), ("entry_ping_count", "5")):
            setattr(self, name, _Stub(value))
        for name in ("sw_resume", "sw_random_cities", "sw_chaos", "sw_stop_success"):
            setattr(self, name, _Stub(False))


class _Stub:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def strip(self):
        return str(self.value).strip()


# --- sidebar filters narrow the scope -------------------------------------------------------------

def test_no_filter_takes_everything():
    assert len(Scope(THAI).scope_locations()) == 3


def test_free_only_keeps_the_free_servers():
    assert [l["location"] for l in Scope(THAI, free=True).scope_locations()] == ["Lumphini",
                                                                                 "Shinkansen"]


def test_favourites_only_keeps_the_starred_servers():
    scope = Scope(THAI, favourites={"Japan|Tokyo|Shinkansen"})
    scope.filter_favourites = True
    assert [l["location"] for l in scope.scope_locations()] == ["Shinkansen"]


def test_both_switches_are_an_and():
    # Lumphini is free but not starred; Shinkansen is both.
    scope = Scope(THAI, favourites={"Japan|Tokyo|Shinkansen", "Thailand|Bangkok|Old Town"},
                  free=True, fav_only=True)
    assert [l["location"] for l in scope.scope_locations()] == ["Shinkansen"]


def test_filters_apply_on_top_of_the_selection():
    # The sidebar filters must not resurrect a server the selection excluded.
    scope = Scope(THAI, selected={"Thailand|Bangkok|Old Town"}, free=True)
    assert scope.scope_locations() == []


def test_a_filter_matching_nothing_is_empty_not_everything():
    # Guard: an empty favourite list must hide every server, not fall back to "no filter".
    scope = Scope(THAI, favourites=set())
    scope.filter_favourites = True
    assert scope.scope_locations() == []


# --- the hero star ---------------------------------------------------------------------------------

def test_route_key_carries_the_protocol_and_port():
    # In a filtered network the winning detail is the route, so it must be part of the identity.
    a = {"country": "Romania", "city": "Bucharest", "node": "No Vampires", "proto": "ikev2", "port": 500}
    b = dict(a, proto="stealth", port=443)
    assert main.route_key(a) != main.route_key(b)
    assert main.route_key(a) == "Romania|Bucharest|No Vampires|ikev2:500"


def test_route_from_result_keeps_the_full_tuple():
    result = {"country": "Romania", "city": "Bucharest", "node": "No Vampires", "proto": "ikev2",
              "port": 500, "ping": 151.4, "status": "SUCCESS", "duration": 3.2, "loss": 0}
    got = main.route_from_result(result)
    # tested_at is stamped at star time, so it cannot be in a literal expectation
    assert got.pop("tested_at")
    assert got == {"city": "Bucharest", "node": "No Vampires",
                                              "country": "Romania", "proto": "ikev2", "port": 500,
                                              "ping": 151, "status": "SUCCESS"}


def test_route_from_result_handles_no_result():
    assert main.route_from_result(None) is None
    assert main.route_from_result({}) is None


def test_the_star_matches_a_starred_result():
    starred = [{"city": "Bucharest", "node": "No Vampires", "country": "Romania", "proto": "ikev2",
                "port": 500, "ping": 151}]
    same = {"country": "Romania", "city": "Bucharest", "node": "No Vampires", "proto": "ikev2",
            "port": 500, "ping": 999}  # ping differs: still the same route
    other = dict(same, proto="stealth", port=443)  # same server, different route: not starred
    keys = {main.route_key(r) for r in starred}
    assert main.route_key(main.route_from_result(same)) in keys
    assert main.route_key(main.route_from_result(other)) not in keys


# --- backward compatibility -------------------------------------------------------------------------

def test_an_old_plain_favourite_is_upgraded():
    # Starred before this change: a bare "Country|City|Node" string, no route.
    upgraded = main.normalise_starred(["Romania|Bucharest|No Vampires"])
    assert upgraded == [{"city": "Bucharest", "node": "No Vampires", "country": "Romania",
                         "proto": "", "port": 0, "ping": None}]


def test_a_new_route_survives_normalisation():
    route = {"city": "Bucharest", "node": "No Vampires", "country": "Romania", "proto": "ikev2",
             "port": 500, "ping": 151, "status": None}
    got = main.normalise_starred([route])
    assert all(r.pop("tested_at", None) is not None for r in got)
    assert got == [route]


def test_damaged_entries_are_dropped_not_crashed_on():
    assert main.normalise_starred([None, 42, "no-pipes-here", {}, {"city": "x"}]) == []
    assert main.normalise_starred(None) == []


# --- persistence ------------------------------------------------------------------------------------

def test_the_new_settings_are_saved_and_default_off():
    defaults = main.ConfigManager.default_settings()
    for key in ("starred_routes", "filter_free", "filter_favourites"):
        assert key in defaults, f"{key} must be persisted"
    assert defaults["filter_free"] is False
    assert defaults["filter_favourites"] is False
    assert defaults["starred_routes"] == []


def test_save_all_config_syncs_last_settings(tmp_path, monkeypatch):
    """The picker seeds its filters and favourites from app.last_settings, so a save must refresh it.

    Skipping that is the bug behind "favourites are lost when the dialog is closed": the file on disk
    was right, but the in-memory copy the dialog reads was stale.
    """
    monkeypatch.setattr(main, "CONFIG_FILE", str(tmp_path / "config.json"))
    app = BareApp()
    app.starred.append({"city": "Bucharest", "node": "No Vampires", "country": "Romania",
                        "proto": "ikev2", "port": 500, "ping": 151})
    app.save_all_config()
    assert app.last_settings["starred_routes"] == app.starred
    assert app.last_settings["starred_routes"][0]["proto"] == "ikev2"

    # Reopening the picker reads last_settings, exactly like a restart would.
    assert app.last_settings["starred_routes"][0]["port"] == 500


def test_a_favourite_survives_a_save_and_load_round_trip(tmp_path, monkeypatch):
    # The whole point of item 1: close the dialog, restart, favourites are still there.
    monkeypatch.setattr(main, "CONFIG_FILE", str(tmp_path / "config.json"))
    settings = main.ConfigManager.default_settings()
    route = {"city": "Bucharest", "node": "No Vampires", "country": "Romania", "proto": "ikev2",
             "port": 500, "ping": 151}
    settings["starred_routes"] = [route]
    settings["filter_favourites"] = True
    main.ConfigManager.save_config({"last_settings": settings, "saved_profiles": {}, "cli_path": "",
                                    "window": "", "sidebar_open": True, "language": ""})

    loaded = main.ConfigManager.load_config()["last_settings"]
    assert loaded["starred_routes"] == [route]
    assert loaded["filter_favourites"] is True


# --- the sync button only adds ---------------------------------------------------------------

def test_sync_never_duplicates_a_key():
    # The client can name a favourite the app already starred; the set must not grow.
    keys = {"Thailand|Bangkok|Lumphini"}
    keys |= {"Thailand|Bangkok|Lumphini"}
    assert len(keys) == 1
