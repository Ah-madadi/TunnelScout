"""Bundled fonts (Vazirmatn), app icons, country flags, and proportional Hero backdrop rendering."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QIcon, QPainter, QPixmap

_FONT_FAMILIES_LOADED = False
_PERSIAN_FONT_FAMILY = ""
_CACHED_UI_FAMILIES: set[str] | None = None
_RESOLVED_UI_FAMILY = ""
_RESOLVED_MONO_FAMILY = ""


def _available_families() -> set[str]:
    global _CACHED_UI_FAMILIES
    if _CACHED_UI_FAMILIES is not None:
        return _CACHED_UI_FAMILIES
    if QGuiApplication.instance() is None:
        return set()
    _CACHED_UI_FAMILIES = set(QFontDatabase.families())
    return _CACHED_UI_FAMILIES


def load_bundled_fonts(assets_dir: Path) -> str:
    """Register bundled Vazirmatn TTFs privately into Qt's QFontDatabase."""
    global _FONT_FAMILIES_LOADED, _PERSIAN_FONT_FAMILY, _CACHED_UI_FAMILIES
    if _FONT_FAMILIES_LOADED:
        return _PERSIAN_FONT_FAMILY
    _FONT_FAMILIES_LOADED = True
    fonts_dir = assets_dir / "fonts"
    for fname in ("Vazirmatn-Regular.ttf", "Vazirmatn-Medium.ttf", "Vazirmatn-Bold.ttf"):
        fpath = fonts_dir / fname
        if fpath.is_file():
            fid = QFontDatabase.addApplicationFont(str(fpath))
            if fid >= 0:
                families = QFontDatabase.applicationFontFamilies(fid)
                if families and not _PERSIAN_FONT_FAMILY:
                    _PERSIAN_FONT_FAMILY = families[0]
    _CACHED_UI_FAMILIES = None
    return _PERSIAN_FONT_FAMILY


def resolve_ui_font_family(lang: str = "en") -> str:
    """Select the cleanest installed variable/geometric UI font for the given language."""
    if lang == "fa" and _PERSIAN_FONT_FAMILY:
        return _PERSIAN_FONT_FAMILY
    global _RESOLVED_UI_FAMILY
    if _RESOLVED_UI_FAMILY:
        return _RESOLVED_UI_FAMILY
    fams = _available_families()
    for cand in ("Inter", "Segoe UI Variable", "SF Pro Text", "IBM Plex Sans", "Noto Sans", "Segoe UI", "DejaVu Sans"):
        if cand in fams:
            _RESOLVED_UI_FAMILY = cand
            return cand
    return "Segoe UI"


def resolve_mono_font_family() -> str:
    """Select a crisp tabular monospace font for telemetry numbers and routes."""
    global _RESOLVED_MONO_FAMILY
    if _RESOLVED_MONO_FAMILY:
        return _RESOLVED_MONO_FAMILY
    fams = _available_families()
    for cand in ("JetBrains Mono", "Cascadia Mono", "Cascadia Code", "IBM Plex Mono", "SF Mono", "Consolas", "DejaVu Sans Mono"):
        if cand in fams:
            _RESOLVED_MONO_FAMILY = cand
            return cand
    return "Consolas"


def ui_font(lang: str, size: int = 10, bold: bool = False) -> QFont:
    fam = resolve_ui_font_family(lang)
    f = QFont(fam, size)
    f.setHintingPreference(QFont.HintingPreference.PreferDefaultHinting)
    if bold:
        f.setWeight(QFont.Weight.DemiBold)
    return f


def mono_font(size: int = 10, bold: bool = False) -> QFont:
    f = QFont(resolve_mono_font_family(), size)
    f.setHintingPreference(QFont.HintingPreference.PreferDefaultHinting)
    if bold:
        f.setWeight(QFont.Weight.Bold)
    return f


def app_icon(assets_dir: Path) -> QIcon:
    ico = assets_dir / "icons" / "tunnelscout.ico"
    png = assets_dir / "icons" / "tunnelscout.png"
    icon = QIcon()
    if png.is_file():
        icon.addFile(str(png))
    if ico.is_file():
        icon.addFile(str(ico))
    return icon


def logo_pixmap(assets_dir: Path, size: int = 44) -> QPixmap:
    cand = assets_dir / "icons" / f"logo_{size}.png"
    if not cand.is_file():
        cand = assets_dir / "icons" / "tunnelscout.png"
    pm = QPixmap(str(cand)) if cand.is_file() else QPixmap()
    if not pm.isNull() and (pm.width() != size or pm.height() != size):
        pm = pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return pm


def small_flag_icon(assets_dir: Path, country_code: str) -> QIcon:
    code = (country_code or "").strip().lower()
    if not code:
        return QIcon()
    for suffix in (f"{code}_s.png", f"{code}.png"):
        p = assets_dir / "flags" / suffix
        if p.is_file():
            return QIcon(str(p))
    return QIcon()


def render_hero_flag(
    assets_dir: Path,
    country_code: str,
    width: int,
    height: int,
    *,
    is_dark: bool = True,
) -> QPixmap:
    """Render the pre-feathered smoky wide Hero flag watermark without double-dimming its alpha."""
    code = (country_code or "").strip().lower()
    if not code or width <= 0 or height <= 0:
        return QPixmap()
    path = assets_dir / "flags" / f"{code}.png"
    if not path.is_file():
        return QPixmap()
    src = QPixmap(str(path))
    if src.isNull():
        return QPixmap()

    scaled = src.scaled(
        max(1, width),
        max(1, height),
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    if is_dark:
        return scaled

    canvas = QPixmap(scaled.size())
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.setOpacity(0.72)
    painter.drawPixmap(0, 0, scaled)
    painter.end()
    return canvas
