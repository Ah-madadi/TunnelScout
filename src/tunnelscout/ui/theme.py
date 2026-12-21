"""Live multi-theme palette system (Velvet default + 6 curated themes) and QSS generator for Qt6."""

from __future__ import annotations

import os
import platform
from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QWidget

from tunnelscout.core import i18n
from tunnelscout.ui.resources import resolve_mono_font_family, resolve_ui_font_family

IS_WINDOWS = platform.system() == "Windows"


@dataclass(frozen=True)
class ThemePalette:
    name: str
    is_dark: bool
    BG: str
    SIDEBAR: str
    CARD: str
    INPUT: str
    DEEP: str
    ROW: str
    ROW_ALT: str
    BORDER: str
    BORDER_2: str
    HOVER: str
    TEXT: str
    TEXT_2: str
    MUTED: str
    DIM: str
    ACCENT: str
    ACCENT_HOVER: str
    ON_ACCENT: str
    ACCENT_SOFT: str
    ACCENT_LINE: str
    CHIP: str
    CHIP_TEXT: str
    SELECTED: str
    GOOD: str
    GOOD_SOFT: str
    GOOD_LINE: str
    GOOD_TEXT: str
    GOOD_HOVER: str
    WARN: str
    WARN_DOT: str
    WARN_SOFT: str
    WARN_TEXT: str
    BAD: str
    BAD_DOT: str
    BAD_SOFT: str
    BAD_LINE: str
    BAD_TEXT: str
    BAD_HOVER: str
    REC_BG: str
    REC_LINE: str
    CONN_BG: str
    CONN_LINE: str
    SCOPE_BOX: str
    SCOPE_LINE: str
    SEG_SELECTED: str
    SEG_HOVER: str
    ICON_BOX: str
    ICON_LINE: str
    UPDATE_BG: str
    UPDATE_HOVER: str
    UPDATE_TEXT: str


_BASE_DARK = dict(
    is_dark=True,
    BG="#0D0E11", SIDEBAR="#111216", CARD="#15171C", INPUT="#1A1C23", DEEP="#0A0B0E",
    ROW="#14161B", ROW_ALT="#171920", BORDER="#23262F", BORDER_2="#2F3340", HOVER="#1E212A",
    TEXT="#ECEDF0", TEXT_2="#B5BAC5", MUTED="#8B92A0", DIM="#5A616F",
    ACCENT="#7CC4FF", ACCENT_HOVER="#9BD2FF", ON_ACCENT="#0B0D10",
    ACCENT_SOFT="#18212C", ACCENT_LINE="#2E3B4C", CHIP="#1A2330", CHIP_TEXT="#A9D8FF",
    SELECTED="#1E2B3B",
    GOOD="#5CD699", GOOD_SOFT="#102119", GOOD_LINE="#1F4231", GOOD_TEXT="#B7F0D2", GOOD_HOVER="#17372B",
    WARN="#FBBF24", WARN_DOT="#FBBF24", WARN_SOFT="#2A2312", WARN_TEXT="#FCD98A",
    BAD="#F87171", BAD_DOT="#F87171", BAD_SOFT="#2A1517", BAD_LINE="#5A2A2E", BAD_TEXT="#FFB4B4", BAD_HOVER="#3A1C1F",
    REC_BG="#121821", REC_LINE="#263547", CONN_BG="#0F221B", CONN_LINE="#3D9970",
    SCOPE_BOX="#13151B", SCOPE_LINE="#262A35", SEG_SELECTED="#222630", SEG_HOVER="#282C38",
    ICON_BOX="#171B24", ICON_LINE="#2A3242",
    UPDATE_BG="#7CC4FF", UPDATE_HOVER="#9BD2FF", UPDATE_TEXT="#0B0D10",
)


def _make(name: str, **overrides: object) -> ThemePalette:
    merged = dict(_BASE_DARK)
    merged.update(overrides)
    return ThemePalette(name=name, **merged)  # type: ignore[arg-type]


THEMES: dict[str, ThemePalette] = {
    "velvet": _make(
        "velvet",
        BG="#101013", SIDEBAR="#141418", CARD="#19191E", INPUT="#202026", DEEP="#0B0B0D",
        ROW="#18181D", ROW_ALT="#1C1C22", BORDER="#28272E", BORDER_2="#36343E", HOVER="#23222A",
        TEXT="#F3F0EA", TEXT_2="#CBC5BF", MUTED="#98928F", DIM="#686363",
        ACCENT="#E5D9C5", ACCENT_HOVER="#F2E9DA", ON_ACCENT="#111013",
        ACCENT_SOFT="#252225", ACCENT_LINE="#504843", CHIP="#242226", CHIP_TEXT="#EDE2D0",
        SELECTED="#2E2B32",
        GOOD="#75CB98", GOOD_SOFT="#13211B", GOOD_LINE="#284738", GOOD_TEXT="#BCEBC9", GOOD_HOVER="#1B2E25",
        WARN="#E6BE6E", WARN_DOT="#E6BE6E", WARN_SOFT="#262015", WARN_TEXT="#F6DAA0",
        BAD="#E98282", BAD_DOT="#E98282", BAD_SOFT="#281618", BAD_LINE="#582E32", BAD_TEXT="#F9BCBC", BAD_HOVER="#361E21",
        REC_BG="#19181E", REC_LINE="#36333F", CONN_BG="#12211B", CONN_LINE="#46996E",
        SCOPE_BOX="#16161B", SCOPE_LINE="#2D2B34", SEG_SELECTED="#292730", SEG_HOVER="#33303B",
        ICON_BOX="#1E1D23", ICON_LINE="#3A3742",
        UPDATE_BG="#E5D9C5", UPDATE_HOVER="#F2E9DA", UPDATE_TEXT="#111013",
    ),
    "dark": _make("dark"),
    "light": _make(
        "light",
        is_dark=False,
        BG="#F4F6F9", SIDEBAR="#ECEEF3", CARD="#FFFFFF", INPUT="#FFFFFF", DEEP="#E8EBF1",
        ROW="#FFFFFF", ROW_ALT="#F7F8FA", BORDER="#D2D8E1", BORDER_2="#BFC7D3", HOVER="#E6EAF1",
        TEXT="#14181F", TEXT_2="#3B4450", MUTED="#58616E", DIM="#8A93A0",
        ACCENT="#1667C7", ACCENT_HOVER="#0F54A6", ON_ACCENT="#FFFFFF",
        ACCENT_SOFT="#E4EFFB", ACCENT_LINE="#A6C8EC", CHIP="#E4EFFB", CHIP_TEXT="#0B4A92",
        SELECTED="#D3E4F8",
        GOOD="#0E7A47", GOOD_SOFT="#E2F5EA", GOOD_LINE="#9FD8BA", GOOD_TEXT="#0A5C36", GOOD_HOVER="#C9EBDA",
        WARN="#B45309", WARN_DOT="#EAB308", WARN_SOFT="#FCF2DA", WARN_TEXT="#92400E",
        BAD="#B32626", BAD_DOT="#DC2626", BAD_SOFT="#FBE6E6", BAD_LINE="#EFB2B2", BAD_TEXT="#8A1414", BAD_HOVER="#F5D4D4",
        REC_BG="#E7EEF7", REC_LINE="#B4C7DD", CONN_BG="#E3F5EC", CONN_LINE="#229A60",
        SCOPE_BOX="#F1F3F7", SCOPE_LINE="#CBD2DD", SEG_SELECTED="#FFFFFF", SEG_HOVER="#E1E6EE",
        ICON_BOX="#E9EDF4", ICON_LINE="#BCC6D3",
        UPDATE_BG="#1667C7", UPDATE_HOVER="#0F54A6", UPDATE_TEXT="#FFFFFF",
    ),
    "ocean": _make(
        "ocean",
        BG="#07111C", SIDEBAR="#0A1624", CARD="#0C1B2B", INPUT="#0F2134", DEEP="#050E17",
        ROW="#0C1B2B", ROW_ALT="#0F2134", BORDER="#1A334C", BORDER_2="#24455F", HOVER="#122740",
        TEXT="#E6F1FB", TEXT_2="#B4CBE0", MUTED="#8FA9C0", DIM="#5F7994",
        ACCENT="#4FC3F7", ACCENT_HOVER="#83D7FF", ON_ACCENT="#04121D",
        ACCENT_SOFT="#0E2A40", ACCENT_LINE="#2A5A7C", CHIP="#0E2A40", CHIP_TEXT="#A9E1FF",
        SELECTED="#123B58",
        GOOD="#5FE3B0", GOOD_SOFT="#0F2E24", GOOD_LINE="#245A47", GOOD_TEXT="#B5F3DC", GOOD_HOVER="#143E2F",
        WARN="#F7C86A", WARN_DOT="#F7C86A", WARN_SOFT="#2A2413", WARN_TEXT="#FBE0A2",
        BAD="#FF8F8F", BAD_SOFT="#2C191C", BAD_LINE="#5E2E33", BAD_TEXT="#FFC4C4", BAD_HOVER="#3B2024",
        REC_BG="#0B2434", REC_LINE="#24506B", CONN_BG="#0B2926", CONN_LINE="#3AB88F",
        SCOPE_BOX="#0D1E2F", SCOPE_LINE="#1F3B52", SEG_SELECTED="#143850", SEG_HOVER="#1B4665",
        ICON_BOX="#102436", ICON_LINE="#264A66",
        UPDATE_BG="#4FC3F7", UPDATE_HOVER="#83D7FF", UPDATE_TEXT="#04121D",
    ),
    "emerald": _make(
        "emerald",
        BG="#0A1411", SIDEBAR="#0D1A16", CARD="#11201B", INPUT="#15271F", DEEP="#08110E",
        ROW="#11201B", ROW_ALT="#15271F", BORDER="#1F3A31", BORDER_2="#2B4C40", HOVER="#193328",
        TEXT="#E8F6F0", TEXT_2="#B6D3C8", MUTED="#90AEA3", DIM="#628074",
        ACCENT="#5EE0A6", ACCENT_HOVER="#8CECC4", ON_ACCENT="#04150D",
        ACCENT_SOFT="#133025", ACCENT_LINE="#2B6150", CHIP="#133025", CHIP_TEXT="#A9F2D3",
        SELECTED="#184530",
        GOOD="#6EE7A8", GOOD_SOFT="#12301F", GOOD_LINE="#275A3D", GOOD_TEXT="#C0F3D7", GOOD_HOVER="#17432F",
        WARN="#F5C86B", WARN_DOT="#F5C86B", WARN_SOFT="#2B2412", WARN_TEXT="#F9DFA2",
        BAD="#FF9494", BAD_SOFT="#2F191A", BAD_LINE="#602D31", BAD_TEXT="#FFC5C5", BAD_HOVER="#3C2022",
        REC_BG="#0F2721", REC_LINE="#265546", CONN_BG="#0D2B2A", CONN_LINE="#5EE0A6",
        SCOPE_BOX="#12231D", SCOPE_LINE="#234639", SEG_SELECTED="#1C3B2E", SEG_HOVER="#234737",
        ICON_BOX="#152822", ICON_LINE="#2D5245",
        UPDATE_BG="#5EE0A6", UPDATE_HOVER="#8CECC4", UPDATE_TEXT="#04150D",
    ),
    "rose": _make(
        "rose",
        BG="#150E12", SIDEBAR="#1B1118", CARD="#211620", INPUT="#271B25", DEEP="#120B0F",
        ROW="#211620", ROW_ALT="#271B25", BORDER="#3C2733", BORDER_2="#4E3444", HOVER="#2E1C26",
        TEXT="#F8EAEF", TEXT_2="#DEBFCC", MUTED="#B79AA8", DIM="#836877",
        ACCENT="#FF8FB8", ACCENT_HOVER="#FFB0CC", ON_ACCENT="#25101A",
        ACCENT_SOFT="#3B2030", ACCENT_LINE="#6E3A52", CHIP="#3B2030", CHIP_TEXT="#FFC9DE",
        SELECTED="#4C2637",
        GOOD="#7DE0B0", GOOD_SOFT="#15301F", GOOD_LINE="#2D5B3F", GOOD_TEXT="#C0F3D7", GOOD_HOVER="#1F4131",
        WARN="#F5C46B", WARN_DOT="#F5C46B", WARN_SOFT="#2F2413", WARN_TEXT="#FADD9F",
        BAD="#FF8A8A", BAD_SOFT="#341A1D", BAD_LINE="#6C3136", BAD_TEXT="#FFC0C0", BAD_HOVER="#452226",
        REC_BG="#2A1723", REC_LINE="#5C3450", CONN_BG="#172822", CONN_LINE="#55B588",
        SCOPE_BOX="#241822", SCOPE_LINE="#412A39", SEG_SELECTED="#3B2532", SEG_HOVER="#472C3C",
        ICON_BOX="#2C1B25", ICON_LINE="#513545",
        UPDATE_BG="#FF8FB8", UPDATE_HOVER="#FFB0CC", UPDATE_TEXT="#25101A",
    ),
    "high_contrast": _make(
        "high_contrast",
        BG="#000000", SIDEBAR="#000000", CARD="#0A0A0A", INPUT="#101010", DEEP="#000000",
        ROW="#0A0A0A", ROW_ALT="#141414", BORDER="#7A7A7A", BORDER_2="#9A9A9A", HOVER="#1E1E1E",
        TEXT="#FFFFFF", TEXT_2="#F0F0F0", MUTED="#D0D0D0", DIM="#A8A8A8",
        ACCENT="#58C4FF", ACCENT_HOVER="#8FD9FF", ON_ACCENT="#000000",
        ACCENT_SOFT="#00263A", ACCENT_LINE="#58C4FF", CHIP="#00263A", CHIP_TEXT="#BFE6FF",
        SELECTED="#103A52",
        GOOD="#3DFF9E", GOOD_SOFT="#00281A", GOOD_LINE="#3DFF9E", GOOD_TEXT="#9CFFCC", GOOD_HOVER="#005522",
        WARN="#FFD21E", WARN_DOT="#FFD21E", WARN_SOFT="#2A2200", WARN_TEXT="#FFE785",
        BAD="#FF5C5C", BAD_DOT="#FF5C5C", BAD_SOFT="#2A0000", BAD_LINE="#FF5C5C", BAD_TEXT="#FFB0B0", BAD_HOVER="#4A0000",
        REC_BG="#001A26", REC_LINE="#58C4FF", CONN_BG="#002416", CONN_LINE="#3DFF9E",
        SCOPE_BOX="#0A0A0A", SCOPE_LINE="#7A7A7A", SEG_SELECTED="#103A52", SEG_HOVER="#174966",
        ICON_BOX="#000000", ICON_LINE="#58C4FF",
        UPDATE_BG="#58C4FF", UPDATE_HOVER="#8FD9FF", UPDATE_TEXT="#000000",
    ),
}

THEME_ORDER: tuple[str, ...] = ("velvet", "dark", "light", "ocean", "emerald", "rose", "high_contrast")


def resolve_theme(choice: object) -> str:
    if isinstance(choice, bool):
        return "high_contrast" if choice else "velvet"
    name = str(choice or "").strip().lower()
    return name if name in THEMES else "velvet"


def os_high_contrast_active() -> bool:
    """Detect whether the OS requests a high-contrast desktop theme (Windows SPI_GETHIGHCONTRAST)."""
    if not IS_WINDOWS or os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    try:
        import ctypes
        import ctypes.wintypes as wt

        class HIGHCONTRASTW(ctypes.Structure):
            _fields_ = [("cbSize", wt.UINT), ("dwFlags", wt.DWORD), ("lpszDefaultScheme", wt.LPWSTR)]

        hc = HIGHCONTRASTW()
        hc.cbSize = ctypes.sizeof(HIGHCONTRASTW)
        if ctypes.windll.user32.SystemParametersInfoW(0x0042, hc.cbSize, ctypes.byref(hc), 0):
            return bool(hc.dwFlags & 0x00000001)  # HCF_HIGHCONTRASTON
    except Exception:
        pass
    return False


def build_qss(p: ThemePalette, lang: str = "") -> str:
    """Compile crisp Qt Style Sheet for all TunnelScout v2 widgets."""
    active_lang = lang or i18n.LANG
    is_rtl = active_lang == "fa"
    ui_fam = resolve_ui_font_family(active_lang)
    mono_fam = resolve_mono_font_family()
    sidebar_border = f"border-left: 1px solid {p.BORDER};" if is_rtl else f"border-right: 1px solid {p.BORDER};"
    combo_pad = "6px 12px 6px 28px" if is_rtl else "6px 28px 6px 12px"
    combo_dd_pos = "top left" if is_rtl else "top right"
    return f"""
    QMainWindow, QDialog {{
        background-color: {p.BG};
        color: {p.TEXT};
    }}
    QWidget {{
        color: {p.TEXT};
        font-family: "{ui_fam}", "Vazirmatn", sans-serif;
    }}
    [mono="true"] {{
        font-family: "{mono_fam}", "Cascadia Code", "Consolas", monospace;
    }}
    QFrame#SidebarPanel, QFrame#CollapsedRail {{
        background-color: {p.SIDEBAR};
        {sidebar_border}
    }}
    QFrame#NavSidebar {{
        background-color: {p.SIDEBAR};
        border: none;
    }}
    QFrame#TopBar {{
        background-color: {p.BG};
        border-bottom: 1px solid {p.BORDER};
    }}
    QFrame#HeroCard {{
        background: transparent;
        border: none;
    }}
    QFrame#Card, QFrame#InsightsCard, QFrame#AdvisoryCard, QFrame#StatsStrip, QFrame#SettingCard {{
        background-color: {p.CARD};
        border: 1px solid {p.BORDER};
        border-radius: 13px;
    }}
    QFrame#SidebarDockCard {{
        background-color: {p.CARD};
        border: 1px solid {p.BORDER};
        border-radius: 11px;
    }}
    QFrame#ScopeBox {{
        background-color: {p.SCOPE_BOX};
        border: 1px solid {p.SCOPE_LINE};
        border-radius: 11px;
    }}
    QFrame#IconBox, QFrame#BannerGood, QFrame#BannerBad {{
        border-radius: 9px;
    }}
    QFrame#IconBox {{
        background-color: {p.ICON_BOX};
        border: 1px solid {p.ICON_LINE};
    }}
    QFrame#BannerGood {{
        background-color: {p.GOOD_SOFT};
        border: 1px solid {p.GOOD_LINE};
    }}
    QFrame#BannerBad {{
        background-color: {p.BAD_SOFT};
        border: 1px solid {p.BAD_LINE};
    }}
    QLabel {{
        background: transparent;
    }}
    QLabel[role="muted"] {{
        color: {p.MUTED};
    }}
    QLabel[role="secondary"] {{
        color: {p.TEXT_2};
    }}
    QLabel[role="dim"] {{
        color: {p.DIM};
    }}
    QLabel[role="section"] {{
        color: {p.MUTED};
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 0.6px;
    }}
    QLineEdit, QPlainTextEdit, QTextEdit {{
        background-color: {p.INPUT};
        color: {p.TEXT};
        border: 1px solid {p.BORDER_2};
        border-radius: 9px;
        padding: 6px 11px;
        selection-background-color: {p.SELECTED};
        selection-color: {p.TEXT};
    }}
    QComboBox {{
        background-color: {p.INPUT};
        color: {p.TEXT};
        border: 1px solid {p.BORDER_2};
        border-radius: 9px;
        padding: {combo_pad};
        selection-background-color: {p.SELECTED};
        selection-color: {p.TEXT};
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{
        border: 1px solid {p.ACCENT};
    }}
    QLineEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled, QComboBox:disabled {{
        background-color: {p.DEEP};
        color: {p.DIM};
        border-color: {p.BORDER};
    }}
    QComboBox::drop-down {{
        subcontrol-origin: border;
        subcontrol-position: {combo_dd_pos};
        border: none;
        width: 26px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {p.CARD};
        color: {p.TEXT};
        border: 1px solid {p.BORDER_2};
        border-radius: 9px;
        selection-background-color: {p.SELECTED};
    }}
    QPushButton {{
        background-color: {p.INPUT};
        color: {p.TEXT};
        border: 1px solid {p.BORDER_2};
        border-radius: 9px;
        padding: 6px 13px;
        font-weight: 600;
    }}
    ActionButton {{
        padding: 0px;
    }}
    QPushButton:hover {{
        background-color: {p.HOVER};
        border-color: {p.ACCENT_LINE};
    }}
    QPushButton:pressed {{
        background-color: {p.DEEP};
    }}
    QPushButton[variant="primary"] {{
        background-color: {p.ACCENT};
        color: {p.ON_ACCENT};
        border: 1px solid {p.ACCENT};
        font-weight: 700;
    }}
    QPushButton[variant="primary"]:hover {{
        background-color: {p.ACCENT_HOVER};
        border-color: {p.ACCENT_HOVER};
    }}
    QPushButton[variant="danger"] {{
        background-color: {p.BAD_SOFT};
        color: {p.BAD_TEXT};
        border: 1px solid {p.BAD_LINE};
    }}
    QPushButton[variant="danger"]:hover {{
        background-color: {p.BAD_HOVER};
    }}
    QPushButton[variant="good"] {{
        background-color: {p.GOOD_SOFT};
        color: {p.GOOD_TEXT};
        border: 1px solid {p.GOOD_LINE};
    }}
    QPushButton[variant="good"]:hover {{
        background-color: {p.GOOD_HOVER};
    }}
    QPushButton:disabled,
    QPushButton[variant="primary"]:disabled,
    QPushButton[variant="good"]:disabled,
    QPushButton[variant="danger"]:disabled {{
        background-color: {p.DEEP};
        color: {p.DIM};
        border-color: {p.BORDER};
    }}
    QPushButton[variant="ghost"] {{
        background-color: transparent;
        border: 1px solid transparent;
        color: {p.TEXT_2};
    }}
    QPushButton[variant="ghost"]:hover {{
        background-color: {p.HOVER};
        border-color: {p.BORDER};
        color: {p.TEXT};
    }}
    QPushButton[variant="pill"] {{
        background-color: {p.CHIP};
        color: {p.CHIP_TEXT};
        border: 1px solid {p.ACCENT_LINE};
        border-radius: 9px;
        min-height: 26px;
        padding: 3px 12px;
    }}
    QPushButton[variant="pill"][active="true"] {{
        background-color: {p.ACCENT};
        color: {p.ON_ACCENT};
        border-color: {p.ACCENT};
    }}
    QPushButton[variant="update"] {{
        background-color: {p.UPDATE_BG};
        color: {p.UPDATE_TEXT};
        border: none;
        border-radius: 10px;
        padding: 4px 12px;
        font-weight: 700;
    }}
    QPushButton[variant="update"]:hover {{
        background-color: {p.UPDATE_HOVER};
    }}
    QCheckBox {{
        spacing: 8px;
        color: {p.TEXT};
    }}
    QCheckBox:disabled {{
        color: {p.DIM};
    }}
    QCheckBox::indicator {{
        width: 17px;
        height: 17px;
        border-radius: 6px;
        border: 1px solid {p.BORDER_2};
        background-color: {p.INPUT};
    }}
    QCheckBox::indicator:checked {{
        background-color: {p.ACCENT};
        border-color: {p.ACCENT};
    }}
    QTabBar {{
        background-color: {p.DEEP};
        border: 1px solid {p.BORDER};
        border-radius: 10px;
        padding: 3px;
    }}
    QTabBar::tab {{
        background: transparent;
        color: {p.MUTED};
        padding: 5px 10px;
        margin-right: 2px;
        border-radius: 7px;
        font-weight: 600;
        border: 1px solid transparent;
    }}
    QTabBar::tab:hover {{
        background-color: {p.SEG_HOVER};
        color: {p.TEXT};
    }}
    QTabBar::tab:selected {{
        background-color: {p.SEG_SELECTED};
        color: {p.TEXT};
        border: 1px solid {p.BORDER_2};
    }}
    QTableView, QTreeView {{
        background-color: {p.ROW};
        alternate-background-color: {p.ROW_ALT};
        color: {p.TEXT};
        border: 1px solid {p.BORDER};
        border-radius: 13px;
        gridline-color: transparent;
        selection-background-color: {p.SELECTED};
        selection-color: {p.TEXT};
        outline: 0;
    }}
    QTableView:focus, QTreeView:focus {{
        border: 1px solid {p.ACCENT_LINE};
    }}
    QTableView::item, QTreeView::item {{
        padding: 4px 5px;
        border-bottom: 1px solid {p.BORDER};
    }}
    QTableView::item:hover {{
        background: transparent;
    }}
    QHeaderView::section {{
        background-color: {p.DEEP};
        color: {p.MUTED};
        border: none;
        border-bottom: 1px solid {p.BORDER_2};
        padding: 7px 6px;
        font-size: 11px;
        font-weight: 700;
    }}
    QHeaderView::section:hover {{
        background-color: {p.HOVER};
        color: {p.TEXT};
    }}
    QMenu {{
        background-color: {p.CARD};
        color: {p.TEXT};
        border: 1px solid {p.BORDER_2};
        border-radius: 10px;
        padding: 5px;
    }}
    QMenu::item {{
        padding: 6px 16px;
        border-radius: 7px;
    }}
    QMenu::item:selected {{
        background-color: {p.SELECTED};
    }}
    QScrollArea {{
        border: none;
        background: transparent;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 9px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {p.BORDER_2};
        border-radius: 4px;
        min-height: 24px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {p.MUTED};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        height: 0px;
        background: none;
    }}
    QProgressBar {{
        background-color: {p.DEEP};
        border: 1px solid {p.BORDER};
        border-radius: 4px;
        text-align: center;
        color: {p.TEXT};
    }}
    QProgressBar::chunk {{
        background-color: {p.ACCENT};
        border-radius: 4px;
    }}
    QToolTip {{
        background-color: {p.DEEP};
        color: {p.TEXT};
        border: 1px solid {p.BORDER_2};
        padding: 5px 8px;
        border-radius: 6px;
    }}
    """


def apply_windows_titlebar_tint(window: QWidget, palette: ThemePalette) -> None:
    if not IS_WINDOWS or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        import ctypes
        import ctypes.wintypes as wt

        hwnd = int(window.winId())
        dwmapi = ctypes.windll.dwmapi
        use_dark = wt.BOOL(1 if palette.is_dark else 0)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(use_dark), ctypes.sizeof(use_dark))
        c = QColor(palette.BG)
        colorref = wt.DWORD(c.red() | (c.green() << 8) | (c.blue() << 16))
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(colorref), ctypes.sizeof(colorref))
    except Exception:
        pass


class ThemeManager(QObject):
    """Manages active theme palette and emits live themeChanged signals on switch."""

    themeChanged = Signal(object)  # ThemePalette

    def __init__(self, initial: str = "velvet") -> None:
        super().__init__()
        self._name = resolve_theme(initial)

    @property
    def name(self) -> str:
        return self._name

    @property
    def palette(self) -> ThemePalette:
        return THEMES[self._name]

    def apply(self, choice: object, app: QApplication | None = None, lang: str = "") -> ThemePalette:
        self._name = resolve_theme(choice)
        pal = THEMES[self._name]
        qapp = app or QApplication.instance()
        if isinstance(qapp, QApplication):
            qpal = QPalette()
            qpal.setColor(QPalette.ColorRole.Window, QColor(pal.BG))
            qpal.setColor(QPalette.ColorRole.WindowText, QColor(pal.TEXT))
            qpal.setColor(QPalette.ColorRole.Base, QColor(pal.ROW))
            qpal.setColor(QPalette.ColorRole.AlternateBase, QColor(pal.ROW_ALT))
            qpal.setColor(QPalette.ColorRole.Text, QColor(pal.TEXT))
            qpal.setColor(QPalette.ColorRole.Button, QColor(pal.INPUT))
            qpal.setColor(QPalette.ColorRole.ButtonText, QColor(pal.TEXT))
            qpal.setColor(QPalette.ColorRole.Highlight, QColor(pal.SELECTED))
            qpal.setColor(QPalette.ColorRole.HighlightedText, QColor(pal.TEXT))
            qapp.setPalette(qpal)
            qapp.setStyleSheet(build_qss(pal, lang=lang))
        self.themeChanged.emit(pal)
        return pal
