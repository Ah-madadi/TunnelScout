"""Linear-inspired collapsible multi-page navigation sidebar with animated active indicator."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from tunnelscout import APP_NAME, APP_VERSION
from tunnelscout.core.i18n import t
from tunnelscout.ui.icons import vector_icon, vector_pixmap
from tunnelscout.ui.motion import is_reduced_motion
from tunnelscout.ui.resources import logo_pixmap
from tunnelscout.ui.theme import ThemePalette
from tunnelscout.ui.widgets.controls import ActionButton, esc_amp

NAV_PAGES: tuple[tuple[str, str], ...] = (
    ("compass", "nav_dashboard"),
    ("globe", "nav_setup"),
    ("settings", "nav_settings"),
)


class _StatusDot(QWidget):
    """Custom-painted optical status dot with soft halo (zero font glyph drift)."""

    def __init__(self, color_hex: str = "#4CD97B", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = QColor(color_hex)
        self.setFixedSize(14, 14)

    def set_color(self, color_hex: str) -> None:
        c = QColor(color_hex)
        if c != self._color:
            self._color = c
            self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        halo = QColor(self._color)
        halo.setAlpha(46)
        painter.setBrush(halo)
        painter.drawEllipse(QRectF(1.0, 1.0, 12.0, 12.0))
        painter.setBrush(self._color)
        painter.drawEllipse(QRectF(3.25, 3.25, 7.5, 7.5))
        painter.end()


class _NavItemButton(QPushButton):
    """Single sidebar navigation row with geometric vector icon, text, and optional badge."""

    def __init__(self, icon_name: str, label_key: str, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._label_key = label_key
        self._palette = palette
        self._active = False
        self._expanded = True
        self._badge = ""
        self.setFixedHeight(38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self._refresh_visuals()

    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = active
            self._refresh_visuals()

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded
        self._refresh_visuals()

    def set_badge(self, text: str) -> None:
        if self._badge != text:
            self._badge = text
            self.update()

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self._refresh_visuals()

    def retranslate(self) -> None:
        self.setToolTip(t(self._label_key))
        self.setAccessibleName(t(self._label_key))
        self._refresh_visuals()

    def _refresh_visuals(self) -> None:
        txt = t(self._label_key)
        self.setToolTip(txt)
        self.setAccessibleName(txt)
        self.setText("")
        self.update()

    def paintEvent(self, _event) -> None:
        p = self._palette
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        r = QRectF(0, 0, self.width(), self.height())

        if self._active:
            bg = QColor(p.SEG_SELECTED)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(r.adjusted(2, 1, -2, -1), 9.0, 9.0)
        elif self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p.HOVER))
            painter.drawRoundedRect(r.adjusted(2, 1, -2, -1), 9.0, 9.0)

        fg_hex = p.TEXT if self._active else (p.TEXT_2 if self.underMouse() else p.MUTED)
        icon_col = p.ACCENT if self._active else fg_hex
        pm = vector_pixmap(self._icon_name, icon_col, size=16, dpr=2.0)

        if not self._expanded:
            ix = (self.width() - 16) // 2
            iy = (self.height() - 16) // 2
            painter.drawPixmap(ix, iy, pm)
            painter.end()
            return

        pad = 12
        iy = (self.height() - 16) // 2
        if is_rtl:
            ix = self.width() - pad - 16
            painter.drawPixmap(ix, iy, pm)
            left_limit = 10
            if self._badge:
                bw = max(20, painter.fontMetrics().horizontalAdvance(self._badge) + 12)
                brect = QRectF(10, (self.height() - 18) / 2.0, bw, 18)
                painter.setBrush(QColor(p.CHIP))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(brect, 9.0, 9.0)
                painter.setPen(QColor(p.CHIP_TEXT))
                f_b = self.font()
                f_b.setPointSize(max(7, f_b.pointSize() - 2))
                f_b.setBold(True)
                painter.setFont(f_b)
                painter.drawText(brect, Qt.AlignmentFlag.AlignCenter, self._badge)
                left_limit = int(brect.right() + 6)
            trect = QRectF(left_limit, 0, max(10, ix - 10 - left_limit), self.height())
            align = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        else:
            ix = pad
            painter.drawPixmap(ix, iy, pm)
            right_limit = self.width() - 10
            if self._badge:
                bw = max(20, painter.fontMetrics().horizontalAdvance(self._badge) + 12)
                brect = QRectF(self.width() - 10 - bw, (self.height() - 18) / 2.0, bw, 18)
                painter.setBrush(QColor(p.CHIP))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(brect, 9.0, 9.0)
                painter.setPen(QColor(p.CHIP_TEXT))
                f_b = self.font()
                f_b.setPointSize(max(7, f_b.pointSize() - 2))
                f_b.setBold(True)
                painter.setFont(f_b)
                painter.drawText(brect, Qt.AlignmentFlag.AlignCenter, self._badge)
                right_limit = int(brect.left() - 6)
            trect = QRectF(ix + 26, 0, max(10, right_limit - (ix + 26)), self.height())
            align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        f = self.font()
        f.setBold(self._active)
        painter.setFont(f)
        painter.setPen(QColor(fg_hex))
        txt = painter.fontMetrics().elidedText(t(self._label_key), Qt.TextElideMode.ElideRight, int(trect.width()))
        painter.drawText(trect, align, txt)
        painter.end()


class _UpdateCapsule(QPushButton):
    """Compact Antigravity-style stadium capsule pill for silent background updates."""

    def __init__(self, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._state = "ready"  # "ready" | "downloading" | "available"
        self._progress = 0.0
        self._expanded = True
        self._label = ""
        self.setFixedHeight(26)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self.update()

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self.updateGeometry()
        self.update()

    def set_capsule(self, text: str, *, state: str = "ready", progress: float = 0.0, tooltip: str = "") -> None:
        self._label = text
        self._state = state if state in ("ready", "downloading", "available") else "ready"
        self._progress = max(0.0, min(1.0, float(progress)))
        self.setAccessibleName(text)
        if tooltip:
            self.setToolTip(tooltip)
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:
        if not self._expanded:
            return QSize(36, 26)
        f = self.font()
        f.setPointSizeF(8.5 if self._state == "downloading" else 8.8)
        f.setBold(True)
        tw = QFontMetricsF(f).horizontalAdvance(self._label)
        return QSize(min(196, max(76, int(round(tw + 12.0 + 6.0 + 22.0)))), 26)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, _event) -> None:
        p = self._palette
        hovered = self.underMouse()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        r = QRectF(0.75, 0.75, max(2.0, float(self.width()) - 1.5), max(2.0, float(self.height()) - 1.5))
        radius = r.height() / 2.0
        clip = QPainterPath()
        clip.addRoundedRect(r, radius, radius)

        if self._state == "ready":
            bg = QColor(p.UPDATE_HOVER if hovered else p.UPDATE_BG)
            bd = QColor(p.ACCENT)
            fg_hex = p.UPDATE_TEXT
            icon_name = "zap"
            icon_hex = p.UPDATE_TEXT
        elif self._state == "downloading":
            bg = QColor(p.ACCENT_SOFT)
            bd = QColor(p.ACCENT if hovered else p.ACCENT_LINE)
            fg_hex = p.CHIP_TEXT
            icon_name = "download"
            icon_hex = p.ACCENT
        else:
            bg = QColor(p.HOVER if hovered else p.CHIP)
            bd = QColor(p.ACCENT)
            fg_hex = p.CHIP_TEXT
            icon_name = "download"
            icon_hex = p.ACCENT

        painter.save()
        painter.setClipPath(clip)
        painter.fillPath(clip, bg)
        if self._state == "downloading" and self._progress > 0.0:
            prog_col = QColor(p.ACCENT)
            prog_col.setAlpha(60)
            is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
            fw = r.width() * self._progress
            fx = (r.right() - fw) if is_rtl else r.left()
            painter.fillRect(QRectF(fx, r.top(), fw, r.height()), prog_col)
        painter.restore()

        painter.setPen(QPen(bd, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(clip)

        pm = vector_pixmap(icon_name, icon_hex, size=12, dpr=2.0)
        if not self._expanded:
            ix = (float(self.width()) - 12.0) / 2.0
            iy = (float(self.height()) - 12.0) / 2.0
            painter.drawPixmap(QPointF(ix, iy), pm)
            if self._state == "ready":
                painter.setPen(QPen(QColor(p.SIDEBAR), 1.2))
                painter.setBrush(QColor(p.GOOD))
                painter.drawEllipse(QRectF(float(self.width()) - 9.0, 2.0, 6.5, 6.5))
            painter.end()
            return

        f = self.font()
        f.setPointSizeF(8.5 if self._state == "downloading" else 8.8)
        f.setBold(True)
        painter.setFont(f)
        fm = QFontMetricsF(f)
        avail_txt = max(12.0, float(self.width()) - 22.0 - 12.0 - 6.0)
        elided = fm.elidedText(self._label, Qt.TextElideMode.ElideRight, int(avail_txt))
        tw = fm.horizontalAdvance(elided)
        total_w = 12.0 + 6.0 + tw
        start_x = (float(self.width()) - total_w) / 2.0
        iy = (float(self.height()) - 12.0) / 2.0
        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft

        if is_rtl:
            tx = start_x
            ix = tx + tw + 6.0
        else:
            ix = start_x
            tx = ix + 12.0 + 6.0

        painter.drawPixmap(QPointF(ix, iy), pm)
        painter.setPen(QColor(fg_hex))
        painter.drawText(QRectF(tx, 0.0, tw + 2.0, float(self.height())), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)
        painter.end()


class NavigationSidebar(QFrame):
    """Collapsible multi-page Linear navigation rail with sliding indicator and status dock."""

    pageSelected = Signal(int)
    collapseToggled = Signal(bool)
    updatePillClicked = Signal()
    feedbackRequested = Signal()
    welcomeRequested = Signal()
    firewallToggleRequested = Signal()
    rotateIpRequested = Signal()

    def __init__(self, assets_dir: Path, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._expanded = True
        self._current_idx = 0
        self._cli_ok = False
        self._ws_connected = False
        self._ws_firewall: bool | None = None
        self._ws_ip = ""
        self._ws_data = ""
        self._starred_count = 0
        self._indicator_y = 0.0
        self._ind_anim = QVariantAnimation(self)
        self._ind_anim.setDuration(170)
        self._ind_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._ind_anim.valueChanged.connect(self._set_ind_y)

        self.setObjectName("NavSidebar")
        self.setFixedWidth(216)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 12, 10, 12)
        root.setSpacing(10)

        # Header: Logo + Brand + Collapse button
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self._lbl_logo = QLabel(self)
        pm = logo_pixmap(assets_dir, 28)
        if not pm.isNull():
            self._lbl_logo.setPixmap(pm)
        self._lbl_logo.setFixedSize(28, 28)

        self._brand_wrap = QWidget(self)
        bw_lay = QVBoxLayout(self._brand_wrap)
        bw_lay.setContentsMargins(0, 0, 0, 0)
        bw_lay.setSpacing(0)
        lbl_app = QLabel(APP_NAME, self._brand_wrap)
        lbl_app.setStyleSheet("font-size: 14px; font-weight: 700;")
        self._lbl_ver = QLabel(f"v{APP_VERSION}", self._brand_wrap)
        self._lbl_ver.setProperty("role", "muted")
        self._lbl_ver.setStyleSheet("font-size: 10.5px;")
        bw_lay.addWidget(lbl_app)
        bw_lay.addWidget(self._lbl_ver)

        self._btn_collapse = QPushButton("", self)
        self._btn_collapse.setFixedSize(28, 28)
        self._btn_collapse.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_collapse.setProperty("variant", "ghost")
        self._btn_collapse.setStyleSheet("padding: 0px;")
        self._btn_collapse.clicked.connect(lambda: self.set_expanded(not self._expanded, emit=True))

        hdr.addWidget(self._lbl_logo)
        hdr.addWidget(self._brand_wrap, 1)
        hdr.addWidget(self._btn_collapse)
        root.addLayout(hdr)

        # Optional Antigravity-style Update Capsule (stays visible as icon badge when collapsed)
        self._has_update = False
        self._update_text = ""
        self._update_state = "ready"
        self._update_progress = 0.0
        self._update_tip = ""
        self._btn_update = _UpdateCapsule(palette, self)
        self._btn_update.setVisible(False)
        self._btn_update.setToolTip(t("check_updates_tip"))
        self._btn_update.clicked.connect(self.updatePillClicked.emit)
        root.addWidget(self._btn_update, 0, Qt.AlignmentFlag.AlignHCenter)

        # Navigation stack container (hosts sliding accent bar overlay)
        self._nav_container = QWidget(self)
        nav_lay = QVBoxLayout(self._nav_container)
        nav_lay.setContentsMargins(0, 4, 0, 4)
        nav_lay.setSpacing(3)
        self._nav_btns: list[_NavItemButton] = []
        for idx, (icon_name, key) in enumerate(NAV_PAGES):
            btn = _NavItemButton(icon_name, key, palette, self._nav_container)
            btn.clicked.connect(lambda _c=False, i=idx: self._select_page(i, emit=True))
            nav_lay.addWidget(btn)
            self._nav_btns.append(btn)
        root.addWidget(self._nav_container)

        root.addStretch(1)

        # Bottom Status Dock Card (CLI + 1-line IP + 1-line Data + Firewall / Rotate IP)
        self._dock_card = QFrame(self)
        self._dock_card.setObjectName("SidebarDockCard")
        self._dock_layout = QVBoxLayout(self._dock_card)
        self._dock_layout.setContentsMargins(9, 8, 9, 8)
        self._dock_layout.setSpacing(6)

        self._cli_row = QHBoxLayout()
        self._cli_row.setContentsMargins(0, 0, 0, 0)
        self._cli_row.setSpacing(6)
        self._cli_row.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self._cli_dot = _StatusDot(palette.BAD, self._dock_card)
        self._lbl_cli_status = QLabel(t("cli_missing"), self._dock_card)
        self._lbl_cli_status.setStyleSheet("font-size: 11px; font-weight: 700; border: none; background: transparent;")
        self._cli_row.addWidget(self._cli_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        self._cli_row.addWidget(self._lbl_cli_status, 1)
        self._dock_layout.addLayout(self._cli_row)

        self._ip_row = QWidget(self._dock_card)
        ip_l = QHBoxLayout(self._ip_row)
        ip_l.setContentsMargins(0, 0, 0, 0)
        ip_l.setSpacing(4)
        self._lbl_ip_k = QLabel(t("dock_ip"), self._ip_row)
        self._lbl_ip_k.setProperty("role", "muted")
        self._lbl_ip_k.setStyleSheet("font-size: 10px; font-weight: 600; border: none; background: transparent;")
        self._lbl_ip_v = QLabel("", self._ip_row)
        self._lbl_ip_v.setProperty("mono", "true")
        self._lbl_ip_v.setStyleSheet("font-size: 10px; font-weight: 600; border: none; background: transparent;")
        self._lbl_ip_v.setWordWrap(False)
        ip_l.addWidget(self._lbl_ip_k, 0)
        ip_l.addStretch(1)
        ip_l.addWidget(self._lbl_ip_v, 0)
        self._ip_row.setVisible(False)
        self._dock_layout.addWidget(self._ip_row)

        self._data_row = QWidget(self._dock_card)
        dt_l = QHBoxLayout(self._data_row)
        dt_l.setContentsMargins(0, 0, 0, 0)
        dt_l.setSpacing(4)
        self._lbl_data_k = QLabel(t("dock_data"), self._data_row)
        self._lbl_data_k.setProperty("role", "muted")
        self._lbl_data_k.setStyleSheet("font-size: 10px; font-weight: 600; border: none; background: transparent;")
        self._lbl_data_v = QLabel("", self._data_row)
        self._lbl_data_v.setProperty("mono", "true")
        self._lbl_data_v.setStyleSheet("font-size: 9.5px; font-weight: 600; border: none; background: transparent;")
        self._lbl_data_v.setWordWrap(False)
        dt_l.addWidget(self._lbl_data_k, 0)
        dt_l.addStretch(1)
        dt_l.addWidget(self._lbl_data_v, 0)
        self._data_row.setVisible(False)
        self._dock_layout.addWidget(self._data_row)

        self._ctrl_row = QWidget(self._dock_card)
        cr_l = QHBoxLayout(self._ctrl_row)
        cr_l.setContentsMargins(0, 2, 0, 0)
        cr_l.setSpacing(5)
        self.btn_firewall = ActionButton(esc_amp(t("fw_short_off")), "shield", palette.TEXT_2, 12, self._ctrl_row)
        self.btn_firewall.setFixedHeight(28)
        self.btn_firewall.setStyleSheet("padding: 0px; font-size: 10.5px;")
        self.btn_firewall.setToolTip(t("firewall_tip"))
        self.btn_firewall.clicked.connect(self.firewallToggleRequested.emit)

        self.btn_rotate_ip = ActionButton(esc_amp(t("rotate_short")), "refresh", palette.TEXT_2, 12, self._ctrl_row)
        self.btn_rotate_ip.setFixedHeight(28)
        self.btn_rotate_ip.setStyleSheet("padding: 0px; font-size: 10.5px;")
        self.btn_rotate_ip.setToolTip(t("rotate_ip_tip"))
        self.btn_rotate_ip.setEnabled(False)
        self.btn_rotate_ip.clicked.connect(self.rotateIpRequested.emit)

        cr_l.addWidget(self.btn_firewall, 1)
        cr_l.addWidget(self.btn_rotate_ip, 1)
        self._dock_layout.addWidget(self._ctrl_row)
        root.addWidget(self._dock_card)

        util_row = QHBoxLayout()
        util_row.setSpacing(6)
        self._btn_fb = ActionButton(esc_amp(t("feedback_btn")), "message", palette.TEXT_2, 14, self)
        self._btn_fb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_fb.setProperty("variant", "ghost")
        self._btn_fb.setToolTip(t("feedback_tip"))
        self._btn_fb.clicked.connect(self.feedbackRequested.emit)

        self._btn_help = ActionButton("", "help", palette.TEXT_2, 15, self)
        self._btn_help.setFixedSize(32, 30)
        self._btn_help.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_help.setProperty("variant", "ghost")
        self._btn_help.setToolTip(t("welcome_open_tip"))
        self._btn_help.clicked.connect(self.welcomeRequested.emit)

        util_row.addWidget(self._btn_fb, 1)
        util_row.addWidget(self._btn_help, 0)
        root.addLayout(util_row)

        self._select_page(0, emit=False)
        self._refresh_icons()

    def nav_button(self, idx: int) -> QPushButton:
        return self._nav_btns[idx]

    def set_expanded(self, expanded: bool, *, emit: bool = False) -> None:
        self._expanded = bool(expanded)
        self.setFixedWidth(216 if self._expanded else 58)
        self._lbl_logo.setVisible(self._expanded)
        self._brand_wrap.setVisible(self._expanded)
        self._lbl_cli_status.setVisible(self._expanded)
        self._ip_row.setVisible(self._expanded and bool(self._ws_ip))
        self._data_row.setVisible(self._expanded and bool(self._ws_data))
        self._ctrl_row.setVisible(self._expanded)
        if self._expanded:
            self._dock_card.setMinimumHeight(0)
            self._dock_card.setMaximumHeight(16777215)
            self._dock_layout.setContentsMargins(9, 8, 9, 8)
            self._dock_layout.setSpacing(6)
            self._cli_row.setSpacing(6)
            self._cli_row.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        else:
            self._dock_card.setFixedHeight(38)
            self._dock_layout.setContentsMargins(0, 0, 0, 0)
            self._dock_layout.setSpacing(0)
            self._cli_row.setSpacing(0)
            self._cli_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._btn_fb.setText(esc_amp(t("feedback_btn")) if self._expanded else "")
        self._btn_help.setVisible(self._expanded)
        self._sync_update_pill()
        for b in self._nav_btns:
            b.set_expanded(self._expanded)
        self._refresh_icons()
        if emit:
            self.collapseToggled.emit(self._expanded)

    def is_expanded(self) -> bool:
        return self._expanded

    def set_current_page(self, idx: int) -> None:
        self._select_page(idx, emit=False)

    def _select_page(self, idx: int, *, emit: bool) -> None:
        if not (0 <= idx < len(self._nav_btns)):
            return
        prev_btn = self._nav_btns[self._current_idx]
        self._current_idx = idx
        for i, b in enumerate(self._nav_btns):
            b.set_active(i == idx)
        target_y = float(self._nav_btns[idx].mapTo(self, self._nav_btns[idx].rect().topLeft()).y() + 8)
        if emit and self.isVisible() and not is_reduced_motion():
            start_y = float(
                self._indicator_y
                if self._ind_anim.state() == QAbstractAnimation.State.Running
                else prev_btn.mapTo(self, prev_btn.rect().topLeft()).y() + 8
            )
            self._ind_anim.stop()
            self._ind_anim.setStartValue(start_y)
            self._ind_anim.setEndValue(target_y)
            self._ind_anim.start()
        else:
            self._ind_anim.stop()
            self._indicator_y = target_y
            self.update()
        if emit:
            self.pageSelected.emit(idx)

    def _set_ind_y(self, val) -> None:
        self._indicator_y = float(val)
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft

        # Crisp 1px inner border separating the sidebar from the workspace on both LTR & RTL
        bx = 0.0 if is_rtl else float(self.width() - 1)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self._palette.BORDER))
        painter.drawRect(QRectF(bx, 0.0, 1.0, float(self.height())))

        if self._nav_btns:
            btn = self._nav_btns[self._current_idx]
            if btn.isVisible():
                if self._ind_anim.state() == QAbstractAnimation.State.Running:
                    y_draw = self._indicator_y
                else:
                    y_draw = float(btn.mapTo(self, btn.rect().topLeft()).y() + 8)
                painter.setBrush(QColor(self._palette.ACCENT))
                x = float(self.width() - 7) if is_rtl else 4.0
                painter.drawRoundedRect(QRectF(x, y_draw, 3.0, 20.0), 1.5, 1.5)
        painter.end()

    def set_starred_count(self, count: int) -> None:
        self._starred_count = max(0, int(count))

    def _update_dock_tooltip(self) -> None:
        lines = [t("cli_ready") if self._cli_ok else t("cli_missing")]
        if self._ws_ip:
            lines.append(f"{t('dock_ip')}: {self._ws_ip}")
        if self._ws_data:
            lines.append(f"{t('dock_data')}: {self._ws_data}")
        if self._ws_firewall is not None:
            lines.append(t("fw_short_on" if self._ws_firewall else "fw_short_off"))
        self._dock_card.setToolTip("\n".join(lines))

    def set_cli_ready(self, ok: bool) -> None:
        self._cli_ok = ok
        p = self._palette
        self._cli_dot.set_color(p.GOOD if ok else p.BAD)
        self._lbl_cli_status.setText(t("cli_ready") if ok else t("cli_missing"))
        self._lbl_cli_status.setStyleSheet(
            f"color: {p.GOOD_TEXT if ok else p.BAD_TEXT}; font-size: 11px; font-weight: 700; border: none; background: transparent;"
        )
        bd = p.GOOD_LINE if ok else p.BAD_LINE
        self._dock_card.setStyleSheet(
            f"QFrame#SidebarDockCard {{ background-color: {p.CARD}; border: 1px solid {bd}; border-radius: 11px; }}"
        )
        self._update_dock_tooltip()

    def set_windscribe_status(self, connected: bool, firewall: bool | None, vpn_ip: str, data_usage: str) -> None:
        self._ws_connected = bool(connected)
        self._ws_firewall = firewall
        if vpn_ip or not connected:
            self._ws_ip = vpn_ip
        if data_usage:
            self._ws_data = data_usage

        self._lbl_ip_v.setText(self._ws_ip)
        self._ip_row.setVisible(self._expanded and bool(self._ws_ip))
        self._lbl_data_v.setText(self._ws_data)
        self._data_row.setVisible(self._expanded and bool(self._ws_data))

        fw_on = firewall is True
        self.btn_firewall.setText(esc_amp(t("fw_short_on" if fw_on else "fw_short_off")))
        self.btn_firewall.setProperty("variant", "good" if fw_on else "default")
        self.btn_firewall.style().unpolish(self.btn_firewall)
        self.btn_firewall.style().polish(self.btn_firewall)
        p = self._palette
        self.btn_firewall.set_vector_icon("shield", p.GOOD_TEXT if fw_on else p.TEXT_2, 12)
        self.btn_rotate_ip.setEnabled(self._ws_connected)
        self.btn_rotate_ip.set_vector_icon("refresh", p.TEXT_2, 12)
        self._update_dock_tooltip()

    def set_windscribe_meta(self, vpn_ip: str, data_usage: str) -> None:
        self.set_windscribe_status(self._ws_connected, self._ws_firewall, vpn_ip, data_usage)

    def _sync_update_pill(self) -> None:
        if not self._has_update:
            self._btn_update.setVisible(False)
            return
        self._btn_update.set_expanded(self._expanded)
        tip = self._update_tip or (self._update_text if not self._expanded else t("check_updates_tip"))
        self._btn_update.set_capsule(
            self._update_text,
            state=self._update_state,
            progress=self._update_progress,
            tooltip=tip,
        )
        self._btn_update.setVisible(True)

    def set_update_capsule(
        self,
        text: str,
        *,
        state: str = "ready",
        progress: float = 0.0,
        tooltip: str = "",
    ) -> None:
        self._has_update = True
        self._update_text = text
        self._update_state = state
        self._update_progress = max(0.0, min(1.0, float(progress)))
        self._update_tip = tooltip
        self._sync_update_pill()

    def clear_update_pill(self) -> None:
        self._has_update = False
        self._update_text = ""
        self._update_tip = ""
        self._update_progress = 0.0
        self._btn_update.setVisible(False)

    def set_update_pill(self, text: str, highlight: bool = False) -> None:
        self.set_update_capsule(text, state="ready" if highlight else "available")

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self._btn_update.apply_palette(pal)
        for b in self._nav_btns:
            b.apply_palette(pal)
        self._refresh_icons()
        self._sync_update_pill()
        self.set_cli_ready(self._cli_ok)
        self.update()

    def _refresh_icons(self) -> None:
        p = self._palette
        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        collapse_icon = ("chevron_right" if self._expanded else "chevron_left") if is_rtl else (
            "chevron_left" if self._expanded else "chevron_right"
        )
        self._btn_collapse.setIcon(vector_icon(collapse_icon, p.TEXT_2, 15))
        self._btn_collapse.setIconSize(QSize(15, 15))
        self._btn_collapse.setToolTip(t("hide_panel_tip") if self._expanded else t("show_panel_tip"))
        self._btn_fb.set_vector_icon("message", p.TEXT_2, 14)
        self._btn_help.set_vector_icon("help", p.TEXT_2, 15)
        self.btn_firewall.set_vector_icon("shield", p.GOOD_TEXT if self._ws_firewall is True else p.TEXT_2, 12)
        self.btn_rotate_ip.set_vector_icon("refresh", p.TEXT_2, 12)

    def retranslate(self) -> None:
        for b in self._nav_btns:
            b.retranslate()
        self._lbl_ip_k.setText(t("dock_ip"))
        self._lbl_data_k.setText(t("dock_data"))
        self.btn_firewall.setToolTip(t("firewall_tip"))
        self.btn_rotate_ip.setText(esc_amp(t("rotate_short")))
        self.btn_rotate_ip.setToolTip(t("rotate_ip_tip"))
        self._btn_fb.setText(esc_amp(t("feedback_btn")) if self._expanded else "")
        self._btn_fb.setToolTip(t("feedback_tip"))
        self._btn_help.setToolTip(t("welcome_open_tip"))
        self._btn_update.setToolTip(t("check_updates_tip"))
        self._refresh_icons()
        self._sync_update_pill()
        self.set_cli_ready(self._cli_ok)
        self.set_windscribe_status(self._ws_connected, self._ws_firewall, self._ws_ip, self._ws_data)
