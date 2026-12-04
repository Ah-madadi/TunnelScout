"""Every switch on the Options panel must survive a close and reopen.

The bug this guards: "Shuffle every test" (chaos_mode) was drawn and restored, but gather_config_data
never wrote it, so it always came back off. The same shape of mistake is possible for any control, so
this walks a representative set of settings through save -> load -> apply and compares the result.

The App is not built here (it needs a display); the two methods are called on a stand-in that owns
exactly the widgets and fields they touch.
"""
import main


class FakeSwitch:
    def __init__(self):
        self._on = False

    def select(self):
        self._on = True

    def deselect(self):
        self._on = False

    def get(self):
        return self._on

    def set(self, value):
        self._on = bool(value)


class FakeEntry:
    def __init__(self, text=""):
        self._text = text

    def get(self):
        return self._text


class FakeApp:
    """The state gather_config_data / apply_config_to_ui actually read and write."""

    def __init__(self):
        for attr, _ in main.SWITCH_SETTINGS:
            setattr(self, attr, FakeSwitch())
        self.sw_best_country = FakeSwitch()
        self.entry_timeout = FakeEntry("25")
        self.entry_settle = FakeEntry("2")
        self.entry_ping_host = FakeEntry("1.1.1.1")
        self.entry_ping_count = FakeEntry("5")
        self.selected_keys = set()
        self.all_keys = set()
        self.starred = []
        self.client_favs = set()
        self.filter_favourites = False
        self.best_per_country = False
        self.priority_order = list(main.DEFAULT_PROTOCOLS.keys())
        self.protocol_vars = {}
        self.port_vars = {}
        self.last_settings = {}
        self.config_data = {}

    # copied from App so the walk below matches the real class
    gather_config_data = main.App.gather_config_data
    apply_config_to_ui = main.App.apply_config_to_ui

    def _picker_flag(self, key):
        return bool(self.last_settings.get(key, False))

    def refresh_protocol_list(self):
        pass

    def update_timing_summary(self):
        pass

    def set_entry(self, widget, value):
        widget._text = value

    def sanitize_priority(self, order):
        return list(self.priority_order if not order else order)


def test_every_option_switch_round_trips():
    """Turn each switch on, save, reset them all, load, and check they come back on."""
    app = FakeApp()

    for attr, key in main.SWITCH_SETTINGS:
        getattr(app, attr).select()

    saved = app.gather_config_data()

    # the exact failure that was reported: this key was simply absent from the saved data
    for _, key in main.SWITCH_SETTINGS:
        assert key in saved, f"{key!r} is never written to the config"

    for attr, _ in main.SWITCH_SETTINGS:
        getattr(app, attr).deselect()

    app.apply_config_to_ui(saved)
    for attr, key in main.SWITCH_SETTINGS:
        assert getattr(app, attr).get() is True, f"{key!r} did not come back after reopening"


def test_switch_off_is_saved_as_off():
    """The other direction: an unchecked switch must be written as False, not left out."""
    app = FakeApp()
    for attr, _ in main.SWITCH_SETTINGS:
        getattr(app, attr).deselect()

    saved = app.gather_config_data()
    for _, key in main.SWITCH_SETTINGS:
        assert saved[key] is False, f"{key!r} should be saved as False"


def test_text_fields_round_trip():
    app = FakeApp()
    app.entry_timeout._text = "40"
    app.entry_settle._text = "3"
    app.entry_ping_host._text = "8.8.8.8"
    app.entry_ping_count._text = "7"

    saved = app.gather_config_data()
    assert (saved["timeout"], saved["settle"], saved["ping_host"], saved["ping_count"]) == \
        ("40", "3", "8.8.8.8", "7")

    app.apply_config_to_ui(saved)
    assert app.entry_timeout.get() == "40"
    assert app.entry_settle.get() == "3"
    assert app.entry_ping_host.get() == "8.8.8.8"
    assert app.entry_ping_count.get() == "7"
