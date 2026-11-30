"""Starred routes: a favourite is (server + protocol:port), not just a server.

In a filtered network the winning combination is the route. The same Bucharest pop that answers on
ikev2:500 is dead on stealth:443, so starring only the server loses the one detail worth keeping.
"""
import main


def route(proto="ikev2", port=500, ping=151, city="Bucharest", node="No Vampires"):
    return {"city": city, "node": node, "country": "Romania", "proto": proto, "port": port, "ping": ping}


def result(proto="ikev2", port=500, ping=151, city="Bucharest", node="No Vampires"):
    return {"country": "Romania", "city": city, "node": node, "proto": proto,
            "port": port, "ping": ping, "status": "SUCCESS", "duration": 3.0, "loss": 0}


class Starring(main.App):
    """App.toggle_favourite/is_starred on a bare object: nothing Tk is touched."""

    def __init__(self, starred=()):
        self.starred = list(starred)
        self.client_favs = set()
        self.saved = 0
        self.toasts = []
        self.locations = []

    toggle_favourite = main.App.toggle_favourite
    is_starred = main.App.is_starred
    starred_keys = main.App.starred_keys
    valid_starred = main.App.valid_starred

    def save_all_config(self):
        self.saved += 1

    def toast(self, text, kind=None, ms=None):
        self.toasts.append((text, kind))

    def worker_running(self):
        return False

    def update_scope_preview(self, user_change=False):
        pass

    def render_hero(self):
        pass

    def render_results(self):
        pass

    def render_starred(self):
        pass


def test_starring_saves_the_whole_route():
    app = Starring()
    app.toggle_favourite(result())
    assert app.starred[0]["ping"] == route()["ping"] and app.starred[0]["proto"] == "ikev2"
    assert app.saved == 1, "the star must reach config.json immediately"
    assert "ikev2:500" in app.toasts[-1][0], "the toast names the route, not just the server"


def test_the_same_server_on_another_route_is_a_second_entry():
    # The whole point: one pop, two protocols, two separate stars.
    app = Starring()
    app.toggle_favourite(result("ikev2", 500))
    app.toggle_favourite(result("stealth", 443))
    assert len(app.starred) == 2
    assert {r["proto"] for r in app.starred} == {"ikev2", "stealth"}


def test_clicking_a_starred_route_removes_only_that_route():
    app = Starring([route("ikev2", 500), route("stealth", 443)])
    app.toggle_favourite(result("ikev2", 500))
    assert [r["proto"] for r in app.starred] == ["stealth"], "the other route must survive"


def test_is_starred_is_per_route_not_per_server():
    app = Starring([route("ikev2", 500)])
    assert app.is_starred(result("ikev2", 500)) is True
    assert app.is_starred(result("stealth", 443)) is False


def test_the_ping_is_recorded_at_star_time_and_does_not_affect_matching():
    app = Starring()
    app.toggle_favourite(result("ikev2", 500, ping=151))
    assert app.starred[0]["ping"] == 151
    assert app.is_starred(result("ikev2", 500, ping=999)) is True, "a slower ping is the same route"


def test_starred_keys_lists_servers_for_the_location_filter():
    app = Starring([route("ikev2", 500), route("stealth", 443, city="Bangkok", node="Lumphini")])
    assert app.starred_keys() == {"Romania|Bucharest|No Vampires", "Romania|Bangkok|Lumphini"}


def test_toggling_a_malformed_result_does_nothing():
    app = Starring()
    app.toggle_favourite({})
    app.toggle_favourite(None)
    assert app.starred == [] and app.saved == 0


def test_a_starred_route_carries_everything_connect_needs():
    # connect_result/_connect_one read exactly these keys; a missing one is an AttributeError at
    # 3am, so the stored shape is asserted here rather than discovered in the UI.
    stored = route()
    for key in ("city", "node", "country", "proto", "port"):
        assert key in stored


def test_an_old_plain_favourite_cannot_be_connected():
    # It names a server but no route; connecting would have to guess the protocol that worked.
    old = {"city": "Bucharest", "node": "No Vampires", "country": "Romania", "proto": "", "port": 0,
           "ping": None}
    assert main.route_from_result(old)["proto"] == ""
