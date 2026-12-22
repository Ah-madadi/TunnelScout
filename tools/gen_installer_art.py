"""Generate HiDPI Velvet-themed Inno Setup artwork (`wizard-banner.png` & `wizard-small.png`)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication  # noqa: E402

from tunnelscout import APP_VERSION  # noqa: E402
from tunnelscout.ui.icons import vector_pixmap  # noqa: E402
from tunnelscout.ui.resources import load_bundled_fonts, resolve_ui_font_family  # noqa: E402


def _draw_banner(out_path: Path, assets_dir: Path, ui_fam: str) -> None:
    w, h = 328, 628
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor("#161519"))

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    # Warm Velvet vertical gradient matching WizardBackColor=#121215 seamlessly
    bg = QLinearGradient(0, 0, 0, h)
    bg.setColorAt(0.0, QColor("#1A181E"))
    bg.setColorAt(0.45, QColor("#161519"))
    bg.setColorAt(1.0, QColor("#111014"))
    p.fillRect(QRectF(0, 0, w, h), bg)

    # Soft champagne-gold + subtle emerald radial archway glow
    cx, cy = w / 2.0, 212.0
    g_gold = QRadialGradient(QPointF(cx, cy), 148.0)
    c0 = QColor("#E5D4B8")
    c0.setAlpha(46)
    c1 = QColor("#E5D4B8")
    c1.setAlpha(12)
    c2 = QColor("#161519")
    c2.setAlpha(0)
    g_gold.setColorAt(0.0, c0)
    g_gold.setColorAt(0.55, c1)
    g_gold.setColorAt(1.0, c2)
    p.fillRect(QRectF(0, 40, w, 340), g_gold)

    g_mint = QRadialGradient(QPointF(cx, cy + 8.0), 66.0)
    m0 = QColor("#67E3B0")
    m0.setAlpha(52)
    m1 = QColor("#161519")
    m1.setAlpha(0)
    g_mint.setColorAt(0.0, m0)
    g_mint.setColorAt(1.0, m1)
    p.fillRect(QRectF(cx - 90, cy - 82, 180, 180), g_mint)

    # Concentric halo rings behind logo
    for radius, alpha in ((82.0, 34), (68.0, 52)):
        rc = QColor("#E5D4B8")
        rc.setAlpha(alpha)
        p.setPen(QPen(rc, 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), radius, radius)

    # Crisp 3D TunnelScout icon
    logo_path = assets_dir / "icons" / "tunnelscout.png"
    logo_pm = QPixmap(str(logo_path))
    if not logo_pm.isNull():
        size = 112
        scaled = logo_pm.scaled(
            size,
            size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        p.drawPixmap(QPointF(cx - size / 2.0, cy - size / 2.0), scaled)

    # Title: TunnelScout
    f_title = QFont(ui_fam)
    f_title.setPixelSize(26)
    f_title.setWeight(QFont.Weight.Bold)
    p.setFont(f_title)
    p.setPen(QColor("#F4EFE6"))
    p.drawText(QRectF(16, 304, w - 32, 36), Qt.AlignmentFlag.AlignCenter, "TunnelScout")

    # Velvet gold v2.0 pill badge
    ver_short = "v" + ".".join(APP_VERSION.split(".")[:2])
    f_pill = QFont(ui_fam)
    f_pill.setPixelSize(11)
    f_pill.setWeight(QFont.Weight.DemiBold)
    p.setFont(f_pill)
    pill_w = QFontMetricsF(f_pill).horizontalAdvance(ver_short) + 22.0
    pill_rect = QRectF(cx - pill_w / 2.0, 346.0, pill_w, 22.0)
    p.setPen(QPen(QColor("#695944"), 1.0))
    p.setBrush(QColor("#2A251F"))
    p.drawRoundedRect(pill_rect, 11.0, 11.0)
    p.setPen(QColor("#EAD5B3"))
    p.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, ver_short)

    # Subtitle
    f_sub = QFont(ui_fam)
    f_sub.setPixelSize(12)
    f_sub.setWeight(QFont.Weight.Normal)
    p.setFont(f_sub)
    p.setPen(QColor("#A39C92"))
    p.drawText(QRectF(20, 378, w - 40, 22), Qt.AlignmentFlag.AlignCenter, "Route, Protocol & Speed Scout")

    # Subtle champagne accent divider
    div_grad = QLinearGradient(cx - 56, 0, cx + 56, 0)
    d0 = QColor("#E5D4B8")
    d0.setAlpha(0)
    d1 = QColor("#E5D4B8")
    d1.setAlpha(130)
    div_grad.setColorAt(0.0, d0)
    div_grad.setColorAt(0.5, d1)
    div_grad.setColorAt(1.0, d0)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(div_grad)
    p.drawRect(QRectF(cx - 56, 418, 112, 1.5))

    # 3 crisp Velvet feature rows at bottom
    features = (
        ("zap", "#70E0A8", "Quick Find & Smart Rank"),
        ("shield", "#E5D4B8", "4-Stage Failover Watchdog"),
        ("globe", "#7EC8FF", "Live ISP Protocol Advisory"),
    )
    f_feat = QFont(ui_fam)
    f_feat.setPixelSize(12)
    f_feat.setWeight(QFont.Weight.Medium)
    p.setFont(f_feat)

    y = 456.0
    row_x = 40.0
    for icon_name, accent_hex, label in features:
        box = QRectF(row_x, y, 26.0, 26.0)
        p.setPen(QPen(QColor("#2E2B35"), 1.0))
        p.setBrush(QColor("#1F1D24"))
        p.drawRoundedRect(box, 7.0, 7.0)
        ic_pm = vector_pixmap(icon_name, accent_hex, size=14, dpr=2.0)
        p.drawPixmap(QPointF(box.center().x() - 7.0, box.center().y() - 7.0), ic_pm)

        p.setPen(QColor("#DED8CE"))
        p.drawText(QRectF(row_x + 36.0, y, w - row_x - 50.0, 26.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
        y += 40.0

    # Bottom hairline copyright caption
    f_foot = QFont(ui_fam)
    f_foot.setPixelSize(10)
    p.setFont(f_foot)
    p.setPen(QColor("#6E6964"))
    p.drawText(QRectF(16, h - 34, w - 32, 20), Qt.AlignmentFlag.AlignCenter, "Open-source · AGPL-3.0-or-later")

    # Right 1px divider blending banner into WizardBackColor=#121215
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#26242C"))
    p.drawRect(QRectF(w - 1, 0, 1, h))
    p.end()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out_path), "PNG")


def _draw_small(out_path: Path, assets_dir: Path) -> None:
    size = 110
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor("#161519"))

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    cx, cy = size / 2.0, size / 2.0
    g = QRadialGradient(QPointF(cx, cy), 54.0)
    c0 = QColor("#E5D4B8")
    c0.setAlpha(38)
    c1 = QColor("#161519")
    c1.setAlpha(0)
    g.setColorAt(0.0, c0)
    g.setColorAt(1.0, c1)
    p.fillRect(QRectF(0, 0, size, size), g)

    ring_col = QColor("#E5D4B8")
    ring_col.setAlpha(58)
    p.setPen(QPen(ring_col, 1.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(cx, cy), 49.0, 49.0)

    logo_path = assets_dir / "icons" / "tunnelscout.png"
    logo_pm = QPixmap(str(logo_path))
    if not logo_pm.isNull():
        ico_sz = 82
        scaled = logo_pm.scaled(
            ico_sz,
            ico_sz,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        p.drawPixmap(QPointF(cx - ico_sz / 2.0, cy - ico_sz / 2.0), scaled)

    p.end()
    img.save(str(out_path), "PNG")


def main() -> int:
    _app = QApplication([])
    assets_dir = ROOT / "assets"
    load_bundled_fonts(assets_dir)
    ui_fam = resolve_ui_font_family("en")
    out_dir = ROOT / "packaging" / "windows"
    _draw_banner(out_dir / "wizard-banner.png", assets_dir, ui_fam)
    _draw_small(out_dir / "wizard-small.png", assets_dir)
    print("Generated packaging/windows/wizard-banner.png and packaging/windows/wizard-small.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
