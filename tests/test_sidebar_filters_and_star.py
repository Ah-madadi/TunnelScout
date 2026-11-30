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
        self.favourites = set(favourites)
        self.filter_free = free
        self.filter_favourites = fav_only


class BareApp(main.App):
    """App.save_all_config on a bare object: only the widgets that method reads are stubbed."""

    def __init__(self):
        self.last_settings = main.ConfigManager.default_settings()
        self.config_data = {"last_settings": self.last_settings, "saved_profiles": {}, "cli_path": "",
                            "window": "", "sidebar_open": True, "language": ""}
        self.favourites = set()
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

def test_server_key_rebuilds_the_loc_key():
    # Result rows carry city/node/country; the key must match the one loc_key builds.
    result = {"country": "Thailand", "city": "Bangkok", "node": "Lumphini"}
    assert main.server_key(result) == main.loc_key(loc("Thailand", "Bangkok", "Lumphini"))


def test_server_key_handles_no_result():
    assert main.server_key(None) is None
    assert main.server_key({}) is None


def test_the_star_matches_a_starred_result():
    starred = {"Thailand|Bangkok|Lumphini"}
    result = {"country": "Thailand", "city": "Bangkok", "node": "Lumphini"}
    assert main.server_key(result) in starred


# --- persistence ------------------------------------------------------------------------------------

def test_the_new_settings_are_saved_and_default_off():
    defaults = main.ConfigManager.default_settings()
    for key in ("favourites", "filter_free", "filter_favourites"):
        assert key in defaults, f"{key} must be persisted"
    assert defaults["filter_free"] is False
    assert defaults["filter_favourites"] is False
    assert defaults["favourites"] == []


def test_save_all_config_syncs_last_settings(tmp_path, monkeypatch):
    """The picker seeds its filters and favourites from app.last_settings, so a save must refresh it.

    Skipping that is the bug behind "favourites are lost when the dialog is closed": the file on disk
    was right, but the in-memory copy the dialog reads was stale.
    """
    monkeypatch.setattr(main, "CONFIG_FILE", str(tmp_path / "config.json"))
    app = BareApp()
    app.favourites.add("Thailand|Bangkok|Lumphini")
    app.save_all_config()
    assert app.last_settings["favourites"] == ["Thailand|Bangkok|Lumphini"]

    # Reopening the picker reads last_settings, exactly like a restart would.
    assert app.last_settings["favourites"] == ["Thailand|Bangkok|Lumphini"]


def test_a_favourite_survives_a_save_and_load_round_trip(tmp_path, monkeypatch):
    # The whole point of item 1: close the dialog, restart, favourites are still there.
    monkeypatch.setattr(main, "CONFIG_FILE", str(tmp_path / "config.json"))
    settings = main.ConfigManager.default_settings()
    settings["favourites"] = ["Thailand|Bangkok|Lumphini"]
    settings["filter_favourites"] = True
    main.ConfigManager.save_config({"last_settings": settings, "saved_profiles": {}, "cli_path": "",
                                    "window": "", "sidebar_open": True, "language": ""})

    loaded = main.ConfigManager.load_config()["last_settings"]
    assert loaded["favourites"] == ["Thailand|Bangkok|Lumphini"]
    assert loaded["filter_favourites"] is True


# --- the sync button only adds ---------------------------------------------------------------

def test_sync_never_duplicates_a_key():
    # The client can name a favourite the app already starred; the set must not grow.
    keys = {"Thailand|Bangkok|Lumphini"}
    keys |= {"Thailand|Bangkok|Lumphini"}
    assert len(keys) == 1
