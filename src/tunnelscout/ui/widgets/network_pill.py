"""Zero-permission physical network scope selector & crisp vector management button."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QSize, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton, QSizePolicy, QWidget

from tunnelscout.core.i18n import t
from tunnelscout.ui.icons import vector_icon, vector_pixmap
from tunnelscout.ui.theme import THEMES, ThemePalette


class _ChevronComboBox(QComboBox):
    """QComboBox with a crisp vector chevron aligned for both LTR and RTL."""

    def __init__(self, chevron_hex: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._chevron_hex = chevron_hex

    def set_chevron_color(self, color_hex: str) -> None:
        self._chevron_hex = color_hex
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        pm = vector_pixmap("chevron_down", self._chevron_hex, size=12, dpr=2.0)
        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        x = 9.0 if is_rtl else float(self.width()) - 21.0
        y = (float(self.height()) - 12.0) / 2.0
        painter.drawPixmap(QPointF(x, y), pm)
        painter.end()


class NetworkScopeWidget(QWidget):
    """Lets the user filter results by detected physical network without truncation."""

    scopeChanged = Signal(str)  # "all" or net_fp
    manageClicked = Signal()

    def __init__(self, parent: QWidget | None = None, palette: ThemePalette | None = None) -> None:
        super().__init__(parent)
        self._palette = palette or THEMES["velvet"]
        self._current_fp = ""
        self._networks: list[dict[str, str]] = []
        self._updating = False

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self._combo = _ChevronComboBox(self._palette.MUTED, self)
        self._combo.setToolTip(t("net_scope_tip"))
        self._combo.setAccessibleName(t("net_manage_title"))
        self._combo.setMinimumWidth(164)
        self._combo.setMaximumWidth(250)
        self._combo.setMinimumContentsLength(12)
        self._combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._combo.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self._combo.setMinimumHeight(32)
        self._combo.currentIndexChanged.connect(self._on_idx_changed)

        self._btn_manage = QPushButton("", self)
        self._btn_manage.setFixedSize(32, 32)
        self._btn_manage.setStyleSheet("padding: 0px;")
        self._btn_manage.setToolTip(t("net_manage_title"))
        self._btn_manage.setAccessibleName(t("net_manage_title"))
        self._btn_manage.clicked.connect(self.manageClicked.emit)

        lay.addWidget(self._combo, 1)
        lay.addWidget(self._btn_manage, 0)
        self.apply_palette(self._palette)
        self.set_networks([], "", "all")

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self._combo.set_chevron_color(pal.MUTED)
        self._btn_manage.setIcon(vector_icon("sliders", pal.TEXT_2, 15))
        self._btn_manage.setIconSize(QSize(15, 15))

    def set_networks(self, networks: list[dict[str, str]], current_fp: str, selected_scope: str) -> None:
        self._networks = list(networks)
        self._current_fp = current_fp or ""
        self._updating = True
        try:
            self._combo.clear()
            self._combo.addItem(t("net_all"), "all")
            seen: set[str] = set()
            if self._current_fp:
                cur_row = next((n for n in self._networks if n["net_fp"] == self._current_fp), None)
                name = self._display_label(cur_row) if cur_row else t("net_unknown")
                self._combo.addItem(t("net_this", name=name), self._current_fp)
                seen.add(self._current_fp)
            for n in self._networks:
                fp = n["net_fp"]
                if not fp or fp in seen:
                    continue
                seen.add(fp)
                self._combo.addItem(self._display_label(n), fp)
            idx = self._combo.findData(selected_scope or "all")
            self._combo.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self._updating = False

    def current_scope(self) -> str:
        return str(self._combo.currentData() or "all")

    @staticmethod
    def _display_label(n: dict[str, str] | None) -> str:
        if not n:
            return t("net_unknown")
        if n.get("label"):
            return n["label"]
        if n.get("isp"):
            return f"{n['isp']} · {n['iface_hint']}" if n.get("iface_hint") else n["isp"]
        return n.get("iface_hint") or n.get("net_fp", "")

    def _on_idx_changed(self, idx: int) -> None:
        if self._updating or idx < 0:
            return
        self.scopeChanged.emit(str(self._combo.itemData(idx) or "all"))

    def retranslate(self) -> None:
        self._combo.setToolTip(t("net_scope_tip"))
        self._btn_manage.setToolTip(t("net_manage_title"))
        self.set_networks(self._networks, self._current_fp, self.current_scope())
