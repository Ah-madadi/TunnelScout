"""The colour palettes, and swapping between them.

`sans()`, `label()`, `frame()` and the rest read these as plain module globals at widget-build time,
and so does main.py - so `apply_theme` has to write to BOTH modules. Keeping main's copies live is
not tidiness: `main.BG`, `main.TEXT` and `main._HIGH_CONTRAST_THEME` are read directly by the tests
and by any code that builds a widget from main's namespace.
"""

# Set by main.py to its own module object. Under `python main.py` or the frozen exe that
# module is __main__, not `main`, and only this handle reaches it.
host = None

BG = "#0B0D10"
SIDEBAR = "#101318"
CARD = "#12151A"
INPUT = "#161A20"
DEEP = "#0E1014"
ROW = "#141820"
ROW_ALT = "#15191F"
BORDER = "#1F242C"
BORDER_2 = "#262C35"
HOVER = "#1C222B"
TEXT = "#E8EAED"
TEXT_2 = "#AEB6C1"
MUTED = "#8E97A3"
DIM = "#5B6470"
ACCENT = "#7CC4FF"
ACCENT_HOVER = "#9BD2FF"
ON_ACCENT = "#0B0D10"
ACCENT_SOFT = "#18212C"
ACCENT_LINE = "#2E3B4C"
CHIP = "#1A2330"
CHIP_TEXT = "#A9D8FF"
SELECTED = "#1E2B3B"
GOOD = "#6EE7A8"
GOOD_SOFT = "#12201B"
GOOD_LINE = "#1E3A2E"
GOOD_TEXT = "#B7F0D2"
WARN = "#FBBF24"
WARN_SOFT = "#2A2312"
WARN_TEXT = "#FCD98A"
BAD = "#F87171"
BAD_SOFT = "#2A1517"
BAD_LINE = "#5A2A2E"
BAD_TEXT = "#FFB4B4"
BAD_HOVER = "#3A1C1F"
REC_BG = "#111A22"
REC_LINE = "#23364A"
CONN_BG = "#0E2238"
CONN_LINE = "#3B8CE6"

# Chrome that used to be a hex literal at its call site. Named so both palettes can
# carry it, and so the high-contrast theme does not inherit dark-theme greys.
SCOPE_BOX = "#141922"
SCOPE_LINE = "#2A3442"
SEG_SELECTED = "#20262F"
SEG_HOVER = "#262D37"
ICON_BOX = "#16202B"
ICON_LINE = "#27384A"
GOOD_HOVER = "#17372B"

# The update pill matches the app's own primary action accent (Start / Connect / logo) so it
# reads as native to the window while keeping AAA text contrast on both palettes.
UPDATE_BG = "#7CC4FF"
UPDATE_HOVER = "#9BD2FF"
UPDATE_TEXT = "#0B0D10"

# The palette above is the default dark theme; apply_theme() can swap it for a high-contrast one.
# Colours are module globals that the rest of the file reads at widget-build time, so the switch has
# to happen before App() exists - hence the relaunch, exactly like changing the language.
_DARK_THEME = {name: value for name, value in list(globals().items())
               if name.isupper() and isinstance(value, str) and value.startswith("#")}

# WCAG AAA on black: 21:1 for body text, 12:1 for the accent, and every semantic colour keeps a
# readable contrast against the card it sits on. Bright and unambiguous, not pretty.
_HIGH_CONTRAST_THEME = {
    "BG": "#000000", "SIDEBAR": "#000000", "CARD": "#0A0A0A", "INPUT": "#101010",
    "DEEP": "#000000", "ROW": "#0A0A0A", "ROW_ALT": "#141414",
    "BORDER": "#7A7A7A", "BORDER_2": "#9A9A9A", "HOVER": "#1E1E1E",
    "TEXT": "#FFFFFF", "TEXT_2": "#F0F0F0", "MUTED": "#D0D0D0", "DIM": "#A8A8A8",
    "ACCENT": "#58C4FF", "ACCENT_HOVER": "#8FD9FF", "ON_ACCENT": "#000000",
    "ACCENT_SOFT": "#00263A", "ACCENT_LINE": "#58C4FF",
    "CHIP": "#00263A", "CHIP_TEXT": "#BFE6FF", "SELECTED": "#103A52",
    "GOOD": "#3DFF9E", "GOOD_SOFT": "#00281A", "GOOD_LINE": "#3DFF9E", "GOOD_TEXT": "#9CFFCC",
    "WARN": "#FFD21E", "WARN_SOFT": "#2A2200", "WARN_TEXT": "#FFE785",
    "BAD": "#FF5C5C", "BAD_SOFT": "#2A0000", "BAD_LINE": "#FF5C5C", "BAD_TEXT": "#FFB0B0",
    "BAD_HOVER": "#4A0000",
    "REC_BG": "#001A26", "REC_LINE": "#58C4FF",
    "CONN_BG": "#001E36", "CONN_LINE": "#58C4FF",
    "SCOPE_BOX": "#0A0A0A", "SCOPE_LINE": "#7A7A7A",
    "SEG_SELECTED": "#103A52", "SEG_HOVER": "#58C4FF",
    "ICON_BOX": "#000000", "ICON_LINE": "#58C4FF",
    "GOOD_HOVER": "#005522",
    "UPDATE_BG": "#58C4FF", "UPDATE_HOVER": "#8FD9FF", "UPDATE_TEXT": "#000000",
}


def apply_theme(high_contrast, sync_main=True):
    """Swaps the module palette. Must run before any widget is built, which is why it relaunches.

    Nothing here touches Tk: the colours are plain module globals that label()/button()/frame()
    read when they create a widget. Recolouring a live window would need every widget rebuilt, and
    a relaunch already does that correctly for the language switch.
    """
    palette = _HIGH_CONTRAST_THEME if high_contrast else _DARK_THEME
    for name, value in palette.items():
        globals()[name] = value
    if sync_main:
        # Every namespace that reads the palette: main.py as imported by the tests, and __main__
        # when the app is started as a script or a frozen exe. Only `main` was handled before, so
        # under the exe the swap went to a module nothing reads - which is why high contrast did
        # nothing in a build, and why widgets.chip() crashed on a missing CHIP.
        import sys as _sys
        for module in (host, _sys.modules.get("main")):
            if module is None:
                continue
            for name, value in palette.items():
                setattr(module, name, value)
    return bool(high_contrast)

