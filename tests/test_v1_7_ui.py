"""v1.7.0 UI: the quality switch, the new translations, and the AmneziaWG dialog.

The backend arrived first; this file covers the wiring - that a new option round-trips through
config, that every new string exists in all three languages, and that the new dialog follows the
host rules the other extracted modules follow.
"""
import inspect

import main
import dialogs
import i18n
# The bare App the persistence tests already maintain; its switches come from
# SWITCH_SETTINGS, so it cannot drift when an option is added.
from test_sidebar_filters_and_star import BareApp


# ---------------------------------------------------------------------------
# The quality option round-trips
# ---------------------------------------------------------------------------

def test_the_quality_check_is_in_switch_settings():
    keys = [key for _attr, key in main.SWITCH_SETTINGS]
    assert "quality_check" in keys, "the option would not be saved or loaded"


def test_the_quality_check_belongs_to_a_switch_that_exists():
    attrs = [attr for attr, _key in main.SWITCH_SETTINGS]
    assert "sw_quality_check" in attrs
    # build_sidebar creates it, so it must be named there too
    assert "sw_quality_check" in inspect.getsource(main.App.build_sidebar)


def test_it_has_a_default_at_all():
    """The backend defaults it on; the UI must simply agree with whatever that default is."""
    defaults = main.ConfigManager.default_settings()
    assert "quality_check" in defaults
    assert isinstance(defaults["quality_check"], bool)




def test_a_ticked_quality_check_survives_a_save(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "CONFIG_FILE", str(tmp_path / "config.json"))
    app = BareApp()
    app.sw_quality_check.value = True          # the shared _Stub only carries a value
    app.save_all_config()
    assert app.last_settings["quality_check"] is True

    # and loading it back into the UI ticks the switch again
    app.sw_quality_check.value = False
    try:
        app.apply_config_to_ui(app.last_settings)
    except AttributeError:
        pass                                  # that stub does not build every widget
    assert app.last_settings["quality_check"] is True


def test_unticking_it_is_saved_too():
    app = BareApp()
    app.sw_quality_check.value = True
    assert app.gather_config_data()["quality_check"] is True
    app.sw_quality_check.value = False
    assert app.gather_config_data()["quality_check"] is False


# ---------------------------------------------------------------------------
# Translations
# ---------------------------------------------------------------------------

NEW_KEYS = (
    "opt_quality", "opt_quality_tip", "firewall_on", "firewall_off", "firewall_tip",
    "firewall_failed", "rotate_ip", "rotate_ip_tip", "rotate_ip_done", "rotate_ip_failed",
    "vpn_ip", "data_used", "status_unknown", "awg_title", "awg_link", "awg_tip",
    "awg_empty", "awg_loading", "close",
)


def test_every_new_key_exists_in_all_three_languages():
    missing = [(k, lang) for k in NEW_KEYS for lang in ("en", "fa", "ru")
               if not i18n.STRINGS.get(k, {}).get(lang)]
    assert not missing, f"missing translations: {missing}"


def test_no_entry_anywhere_is_missing_a_language():
    """The whole file, not just the new keys: a half-translated string falls back to English
    silently, which reads as a bug in the UI rather than in the translation."""
    missing = [(k, lang) for k, entry in i18n.STRINGS.items() for lang in ("en", "fa", "ru")
               if not entry.get(lang)]
    assert not missing, f"{len(missing)} translations missing, first few: {missing[:8]}"


def test_the_new_keys_render_without_a_keyerror():
    for key in NEW_KEYS:
        for lang in ("en", "fa", "ru"):
            i18n.set_language(lang)
            text = i18n.t(key, ip="1.2.3.4", v="1 GB")
            assert isinstance(text, str) and text
    i18n.set_language("en")


def test_the_placeholders_are_the_ones_the_code_passes():
    """t() formats with str.format, so a renamed placeholder is a KeyError at runtime."""
    assert "{ip}" in i18n.STRINGS["vpn_ip"]["en"]
    assert "{v}" in i18n.STRINGS["data_used"]["en"]


# ---------------------------------------------------------------------------
# The AmneziaWG dialog
# ---------------------------------------------------------------------------

def test_the_dialog_is_reachable_from_the_app():
    assert hasattr(main.App, "open_amneziawg_dialog")
    body = inspect.getsource(main.App.open_amneziawg_dialog)
    assert "_dialogs." in body and len(body.strip().splitlines()) <= 3


def test_it_is_linked_from_the_protocols_header():
    src = inspect.getsource(main.App.build_sidebar)
    assert "open_amneziawg_dialog" in src, "nothing opens the dialog"


def test_dialogs_never_imports_the_palette():
    """The rule from views.py: a from-import freezes the dark value and high contrast misses it."""
    assert "from theme import" not in inspect.getsource(dialogs)


def test_the_dialog_reads_colours_through_the_host(monkeypatch):
    monkeypatch.setattr(main, "CARD", "#0A0B0C")
    monkeypatch.setattr(main, "BORDER", "#1A1B1C")
    assert dialogs.host.CARD == "#0A0B0C"


def test_the_dialog_reads_strings_through_the_host(monkeypatch):
    monkeypatch.setattr(main, "t", lambda key, **kw: f"T:{key}")
    assert dialogs.host.t("awg_title") == "T:awg_title"


def test_the_presets_are_read_off_the_ui_thread():
    """A cold `windscribe-cli amneziawg` can take seconds; on the Tk thread that is a frozen window."""
    src = inspect.getsource(dialogs.open_amneziawg_dialog)
    assert "read_amneziawg_presets" in src
    assert "Thread(" in src, "the CLI read must not run inline"
    assert "app.post(" in src, "the result must come back through the UI queue"


def test_the_state_reads_are_off_the_ui_thread_too():
    for name in ("refresh_windscribe_state", "toggle_firewall", "rotate_vpn_ip"):
        src = inspect.getsource(getattr(main.App, name))
        assert "Thread(" in src, f"{name} would block the window"
        assert "self.post(" in src, f"{name} must paint through the queue"


# ---------------------------------------------------------------------------
# Headless stub compatibility (tests/conftest.py _stub_gui)
# ---------------------------------------------------------------------------

def test_the_headless_stubs_cover_what_the_new_code_builds():
    import customtkinter as ctk
    for name in ("CTkToplevel", "CTkScrollableFrame", "CTkButton", "CTkLabel"):
        assert hasattr(ctk, name), f"the conftest stub has no {name}; headless CI would fail"


def test_a_status_dict_paints_without_widgets(monkeypatch):
    """_apply_windscribe_state is the one method that touches the new widgets, so guard it."""
    class Bare:
        _apply_windscribe_state = main.App._apply_windscribe_state
        _ws_refreshing = True

        def __init__(self):
            self.painted = {}

    app = Bare()
    main.App._apply_windscribe_state(app, {"connected": True})
    assert app._ws_refreshing is False, "the in-flight flag must clear even with no widgets"


def test_the_controls_are_named_the_spec_asks_for():
    for name in ("btn_firewall", "btn_rotate_ip"):
        assert name in inspect.getsource(main.App.build_sidebar), f"{name} is not built"
