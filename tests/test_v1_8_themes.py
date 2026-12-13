"""v1.8.0: the theme selector.

The palettes are plain module globals read when a widget is built, so the whole feature rests on
three promises: every name resolves to a complete palette, switching never leaves a token behind
from the previous theme, and the choice survives a save/load. Contrast is checked here rather than
eyeballed, because a pretty palette that fails at 4.5:1 is a bug in a tool people read numbers in.
"""
import main
import theme


def _luminance(hex_color):
    channels = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _ratio(a, b):
    la, lb = _luminance(a), _luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


class _Menu:
    """Stand-in for CTkOptionMenu: change_theme only reads it and sets it back."""

    def __init__(self, value):
        self._value = value

    def get(self):
        return self._value

    def set(self, value):
        self._value = value


def _theme_app(theme_name="dark", running=False):
    app = object.__new__(main.App)
    app.theme = theme_name
    app.theme_menu = _Menu(main.t("theme_" + theme_name))
    app.referenced = []
    app.config_data = {}
    app.relaunch = False
    app.worker = type("W", (), {"running": running})()
    app.on_close = lambda: app.referenced.append("closed")
    app.change_theme = main.App.change_theme.__get__(app)
    return app


# ---------------------------------------------------------------------------
# the palettes
# ---------------------------------------------------------------------------

def test_every_theme_is_a_complete_palette():
    """A token missing from one theme is a widget that keeps the previous theme's colour."""
    expected = set(theme._DARK_THEME)
    for name in theme.THEME_ORDER:
        assert name in theme.THEMES, name
        assert set(theme.THEMES[name]) == expected, name
    assert set(theme.THEMES) == set(theme.THEME_ORDER), "a palette exists that the menu cannot show"


def test_every_theme_keeps_its_text_readable():
    for name in theme.THEME_ORDER:
        palette = theme.THEMES[name]
        assert _ratio(palette["TEXT"], palette["BG"]) >= 7, name
        assert _ratio(palette["TEXT_2"], palette["CARD"]) >= 4.5, name
        assert _ratio(palette["MUTED"], palette["BG"]) >= 4.5, name
        assert _ratio(palette["ACCENT"], palette["BG"]) >= 4.5, name
        assert _ratio(palette["ON_ACCENT"], palette["ACCENT"]) >= 4.5, name
        assert _ratio(palette["GOOD"], palette["BG"]) >= 4.5, name
        assert _ratio(palette["BAD"], palette["BG"]) >= 4.5, name


def test_the_light_theme_is_actually_light():
    """Otherwise a save/load round trip could silently hand back the dark palette as 'light'."""
    assert _luminance(theme.THEMES["light"]["BG"]) > _luminance(theme.THEMES["light"]["TEXT"])
    assert _luminance(theme.THEMES["dark"]["BG"]) < _luminance(theme.THEMES["dark"]["TEXT"])


# ---------------------------------------------------------------------------
# applying
# ---------------------------------------------------------------------------

def test_apply_theme_takes_a_name_and_returns_it():
    try:
        assert main.apply_theme("rose") == "rose"
        assert main.BG == theme.THEMES["rose"]["BG"]
        assert theme.BG == theme.THEMES["rose"]["BG"], "both namespaces must agree"
        assert theme.CURRENT_THEME == "rose"
    finally:
        main.apply_theme("dark")


def test_apply_theme_still_takes_the_old_boolean():
    """Configs written before themes existed carry high_contrast as a bool, not a name."""
    try:
        assert main.apply_theme(True) is True
        assert main.BG == "#000000" and theme.CURRENT_THEME == "high_contrast"
        assert main.apply_theme(False) is False
        assert main.BG == "#0B0D10" and theme.CURRENT_THEME == "dark"
    finally:
        main.apply_theme("dark")


def test_an_unknown_theme_name_falls_back_to_dark():
    """A hand-edited or half-written config must not leave the window with no palette at all."""
    try:
        assert main.apply_theme("chartreuse") == "dark"
        assert main.BG == "#0B0D10"
        assert theme.resolve_theme(None) == "dark"
        assert theme.resolve_theme("  LIGHT ") == "light"
    finally:
        main.apply_theme("dark")


def test_going_light_and_back_restores_every_dark_token():
    """The first high-contrast attempt left stale greys behind; this is the regression."""
    dark = dict(theme._DARK_THEME)
    try:
        main.apply_theme("light")
        main.apply_theme("emerald")
        assert main.apply_theme("dark") == "dark"
        for token, value in dark.items():
            assert getattr(main, token) == value, token
            assert getattr(theme, token) == value, token
    finally:
        main.apply_theme("dark")


# ---------------------------------------------------------------------------
# the choice
# ---------------------------------------------------------------------------

def test_choosing_a_theme_saves_its_name_and_relaunches():
    app = _theme_app()
    app.change_theme(main.t("theme_ocean"))

    assert app.config_data["theme"] == "ocean"
    assert app.config_data["high_contrast"] is False, "the old flag has to stay in step"
    assert app.theme == "ocean"
    assert app.relaunch is True and app.referenced == ["closed"]


def test_choosing_high_contrast_sets_the_old_flag_too():
    app = _theme_app()
    app.change_theme(main.t("theme_high_contrast"))

    assert app.config_data["theme"] == "high_contrast"
    assert app.config_data["high_contrast"] is True


def test_choosing_the_theme_already_in_use_does_nothing():
    app = _theme_app("rose")
    app.change_theme(main.t("theme_rose"))

    assert app.relaunch is False and app.referenced == []
    assert app.config_data == {}


def test_the_menu_lists_every_theme_in_translated_form():
    for name in theme.THEME_ORDER:
        label = main.t("theme_" + name)
        assert label and label != "theme_" + name, name
    assert len({main.t("theme_" + n) for n in theme.THEME_ORDER}) == len(theme.THEME_ORDER)
