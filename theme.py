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
WARN_DOT = "#FBBF24"
WARN_SOFT = "#2A2312"
WARN_TEXT = "#FCD98A"
BAD = "#F87171"
BAD_DOT = "#F87171"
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

# The palette above is the default dark theme. A theme name swaps it for another; the switch has to
# happen before App() exists - hence the relaunch, exactly like changing the language.
_DARK_THEME = {name: value for name, value in list(globals().items())
               if name.isupper() and isinstance(value, str) and value.startswith("#")}


def _palette(**overrides):
    """The dark palette with this theme's own colours on top.

    Built by merge, not typed out six times: a token added to the file then lands in every theme
    rather than silently missing from five of them.
    """
    palette = dict(_DARK_THEME)
    palette.update(overrides)
    return palette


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
    "WARN": "#FFD21E", "WARN_DOT": "#FFD21E", "WARN_SOFT": "#2A2200", "WARN_TEXT": "#FFE785",
    "BAD": "#FF5C5C", "BAD_DOT": "#FF5C5C", "BAD_SOFT": "#2A0000", "BAD_LINE": "#FF5C5C", "BAD_TEXT": "#FFB0B0",
    "BAD_HOVER": "#4A0000",
    "REC_BG": "#001A26", "REC_LINE": "#58C4FF",
    "CONN_BG": "#001E36", "CONN_LINE": "#58C4FF",
    "SCOPE_BOX": "#0A0A0A", "SCOPE_LINE": "#7A7A7A",
    "SEG_SELECTED": "#103A52", "SEG_HOVER": "#58C4FF",
    "ICON_BOX": "#000000", "ICON_LINE": "#58C4FF",
    "GOOD_HOVER": "#005522",
    "UPDATE_BG": "#58C4FF", "UPDATE_HOVER": "#8FD9FF", "UPDATE_TEXT": "#000000",
}

# Paper white, dark ink. Every accent is dark enough to stay AA on the lightest surface, because
# the same token is used for text and for button fills.
_LIGHT_THEME = _palette(
    BG="#F4F6F9", SIDEBAR="#ECEEF3", CARD="#FFFFFF", INPUT="#FFFFFF", DEEP="#E8EBF1",
    ROW="#FFFFFF", ROW_ALT="#F7F8FA", BORDER="#D2D8E1", BORDER_2="#BFC7D3", HOVER="#E6EAF1",
    TEXT="#14181F", TEXT_2="#3B4450", MUTED="#58616E", DIM="#8A93A0",
    ACCENT="#1667C7", ACCENT_HOVER="#0F54A6", ON_ACCENT="#FFFFFF",
    ACCENT_SOFT="#E4EFFB", ACCENT_LINE="#A6C8EC", CHIP="#E4EFFB", CHIP_TEXT="#0B4A92",
    SELECTED="#D3E4F8",
    GOOD="#0E7A47", GOOD_SOFT="#E2F5EA", GOOD_LINE="#9FD8BA", GOOD_TEXT="#0A5C36",
    WARN="#B45309", WARN_DOT="#EAB308", WARN_SOFT="#FCF2DA", WARN_TEXT="#92400E",
    BAD="#B32626", BAD_DOT="#DC2626", BAD_SOFT="#FBE6E6", BAD_LINE="#EFB2B2", BAD_TEXT="#8A1414",
    BAD_HOVER="#F5D4D4",
    REC_BG="#E7EEF7", REC_LINE="#B4C7DD", CONN_BG="#DBE8F7", CONN_LINE="#1F6BC4",
    SCOPE_BOX="#F1F3F7", SCOPE_LINE="#CBD2DD", SEG_SELECTED="#FFFFFF", SEG_HOVER="#E1E6EE",
    ICON_BOX="#E9EDF4", ICON_LINE="#BCC6D3", GOOD_HOVER="#C9EBDA",
    UPDATE_BG="#1667C7", UPDATE_HOVER="#0F54A6", UPDATE_TEXT="#FFFFFF",
)

# Soft pink on a warm near-black. Kept dark rather than pastel so the hero flags, the log and the
# result rows still read the way they do on the default theme.
_ROSE_THEME = _palette(
    BG="#150E12", SIDEBAR="#1B1118", CARD="#211620", INPUT="#271B25", DEEP="#120B0F",
    ROW="#211620", ROW_ALT="#271B25", BORDER="#3C2733", BORDER_2="#4E3444", HOVER="#2E1C26",
    TEXT="#F8EAEF", TEXT_2="#DEBFCC", MUTED="#B79AA8", DIM="#836877",
    ACCENT="#FF8FB8", ACCENT_HOVER="#FFB0CC", ON_ACCENT="#25101A",
    ACCENT_SOFT="#3B2030", ACCENT_LINE="#6E3A52", CHIP="#3B2030", CHIP_TEXT="#FFC9DE",
    SELECTED="#4C2637",
    GOOD="#7DE0B0", GOOD_SOFT="#15301F", GOOD_LINE="#2D5B3F", GOOD_TEXT="#C0F3D7",
    WARN="#F5C46B", WARN_SOFT="#2F2413", WARN_TEXT="#FADD9F",
    BAD="#FF8A8A", BAD_SOFT="#341A1D", BAD_LINE="#6C3136", BAD_TEXT="#FFC0C0",
    BAD_HOVER="#452226",
    REC_BG="#2A1723", REC_LINE="#5C3450", CONN_BG="#2C1220", CONN_LINE="#FF8FB8",
    SCOPE_BOX="#241822", SCOPE_LINE="#412A39", SEG_SELECTED="#3B2532", SEG_HOVER="#472C3C",
    ICON_BOX="#2C1B25", ICON_LINE="#513545", GOOD_HOVER="#1F4131",
    UPDATE_BG="#FF8FB8", UPDATE_HOVER="#FFB0CC", UPDATE_TEXT="#25101A",
)

# Deep water blue: the same layout, colder.
_OCEAN_THEME = _palette(
    BG="#07111C", SIDEBAR="#0A1624", CARD="#0C1B2B", INPUT="#0F2134", DEEP="#050E17",
    ROW="#0C1B2B", ROW_ALT="#0F2134", BORDER="#1A334C", BORDER_2="#24455F", HOVER="#122740",
    TEXT="#E6F1FB", TEXT_2="#B4CBE0", MUTED="#8FA9C0", DIM="#5F7994",
    ACCENT="#4FC3F7", ACCENT_HOVER="#83D7FF", ON_ACCENT="#04121D",
    ACCENT_SOFT="#0E2A40", ACCENT_LINE="#2A5A7C", CHIP="#0E2A40", CHIP_TEXT="#A9E1FF",
    SELECTED="#123B58",
    GOOD="#5FE3B0", GOOD_SOFT="#0F2E24", GOOD_LINE="#245A47", GOOD_TEXT="#B5F3DC",
    WARN="#F7C86A", WARN_SOFT="#2A2413", WARN_TEXT="#FBE0A2",
    BAD="#FF8F8F", BAD_SOFT="#2C191C", BAD_LINE="#5E2E33", BAD_TEXT="#FFC4C4",
    BAD_HOVER="#3B2024",
    REC_BG="#0B2434", REC_LINE="#24506B", CONN_BG="#0A2547", CONN_LINE="#4FC3F7",
    SCOPE_BOX="#0D1E2F", SCOPE_LINE="#1F3B52", SEG_SELECTED="#143850", SEG_HOVER="#1B4665",
    ICON_BOX="#102436", ICON_LINE="#264A66", GOOD_HOVER="#143E2F",
    UPDATE_BG="#4FC3F7", UPDATE_HOVER="#83D7FF", UPDATE_TEXT="#04121D",
)

# Deep green: calm, for long runs.
_EMERALD_THEME = _palette(
    BG="#0A1411", SIDEBAR="#0D1A16", CARD="#11201B", INPUT="#15271F", DEEP="#08110E",
    ROW="#11201B", ROW_ALT="#15271F", BORDER="#1F3A31", BORDER_2="#2B4C40", HOVER="#193328",
    TEXT="#E8F6F0", TEXT_2="#B6D3C8", MUTED="#90AEA3", DIM="#628074",
    ACCENT="#5EE0A6", ACCENT_HOVER="#8CECC4", ON_ACCENT="#04150D",
    ACCENT_SOFT="#133025", ACCENT_LINE="#2B6150", CHIP="#133025", CHIP_TEXT="#A9F2D3",
    SELECTED="#184530",
    GOOD="#6EE7A8", GOOD_SOFT="#12301F", GOOD_LINE="#275A3D", GOOD_TEXT="#C0F3D7",
    WARN="#F5C86B", WARN_SOFT="#2B2412", WARN_TEXT="#F9DFA2",
    BAD="#FF9494", BAD_SOFT="#2F191A", BAD_LINE="#602D31", BAD_TEXT="#FFC5C5",
    BAD_HOVER="#3C2022",
    REC_BG="#0F2721", REC_LINE="#265546", CONN_BG="#0D2B2A", CONN_LINE="#5EE0A6",
    SCOPE_BOX="#12231D", SCOPE_LINE="#234639", SEG_SELECTED="#1C3B2E", SEG_HOVER="#234737",
    ICON_BOX="#152822", ICON_LINE="#2D5245", GOOD_HOVER="#17432F",
    UPDATE_BG="#5EE0A6", UPDATE_HOVER="#8CECC4", UPDATE_TEXT="#04150D",
)

# Editorial obsidian charcoal with subtle studio warmth and cream cashmere accents.
_VELVET_THEME = _palette(
    BG="#121215", SIDEBAR="#161519", CARD="#1B1A1F", INPUT="#211F26", DEEP="#0D0D10",
    ROW="#1B1A1F", ROW_ALT="#201E24", BORDER="#2B2930", BORDER_2="#3A3740", HOVER="#27252C",
    TEXT="#F3F0EA", TEXT_2="#CDC7C2", MUTED="#9E9794", DIM="#6E6868",
    ACCENT="#E5D9C5", ACCENT_HOVER="#F2E9DA", ON_ACCENT="#121215",
    ACCENT_SOFT="#262326", ACCENT_LINE="#544C47", CHIP="#262428", CHIP_TEXT="#EDE2D0",
    SELECTED="#312E34",
    GOOD="#79CE9C", GOOD_SOFT="#15221C", GOOD_LINE="#2B4B3A", GOOD_TEXT="#BCEBC9",
    WARN="#E6BE6E", WARN_SOFT="#272116", WARN_TEXT="#F6DAA0",
    BAD="#E98282", BAD_SOFT="#2A1719", BAD_LINE="#5B2F33", BAD_TEXT="#F9BCBC",
    BAD_HOVER="#381F22",
    REC_BG="#1A191F", REC_LINE="#3B3844", CONN_BG="#191F24", CONN_LINE="#82C7A4",
    SCOPE_BOX="#19181D", SCOPE_LINE="#333039", SEG_SELECTED="#2E2B33", SEG_HOVER="#38343E",
    ICON_BOX="#201E25", ICON_LINE="#413D48", GOOD_HOVER="#1D3127",
    UPDATE_BG="#E5D9C5", UPDATE_HOVER="#F2E9DA", UPDATE_TEXT="#121215",
)

THEMES = {
    "dark": _DARK_THEME,
    "velvet": _VELVET_THEME,
    "light": _LIGHT_THEME,
    "rose": _ROSE_THEME,
    "ocean": _OCEAN_THEME,
    "emerald": _EMERALD_THEME,
    "high_contrast": _HIGH_CONTRAST_THEME,
}

# The order the sidebar menu lists them in: Velvet default first, classic Dark/Light paired next,
# accent palettes after, and the accessibility theme last.
THEME_ORDER = ("velvet", "dark", "light", "ocean", "emerald", "rose", "high_contrast")

# What apply_theme() last installed, so the UI can show the current choice and code that only has
# the module handle can ask.
CURRENT_THEME = "dark"


def resolve_theme(choice):
    """Accepts a theme name, or the old True/False high-contrast flag, and always returns a name.

    Unknown or damaged config values fall back to dark rather than handing back a palette that
    does not exist.
    """
    if isinstance(choice, bool):
        return "high_contrast" if choice else "dark"
    name = str(choice or "").strip().lower()
    return name if name in THEMES else "dark"


def apply_theme(choice, sync_main=True):
    """Swaps the module palette. Must run before any widget is built, which is why it relaunches.

    Nothing here touches Tk: the colours are plain module globals that label()/button()/frame()
    read when they create a widget. Recolouring a live window would need every widget rebuilt, and
    a relaunch already does that correctly for the language switch.
    """
    global CURRENT_THEME
    name = resolve_theme(choice)
    palette = THEMES[name]
    CURRENT_THEME = name
    for token, value in palette.items():
        globals()[token] = value
    if sync_main:
        # Every namespace that reads the palette: main.py as imported by the tests, and __main__
        # when the app is started as a script or a frozen exe. Only `main` was handled before, so
        # under the exe the swap went to a module nothing reads - which is why high contrast did
        # nothing in a build, and why widgets.chip() crashed on a missing CHIP.
        import sys as _sys
        for module in (host, _sys.modules.get("main")):
            if module is None:
                continue
            setattr(module, "CURRENT_THEME", name)
            for token, value in palette.items():
                setattr(module, token, value)
    # bool in, bool out: test_v1_4 asserts `apply_theme(True) is True` and the old call sites
    # treat the return value as the flag.
    return choice if isinstance(choice, bool) else name
