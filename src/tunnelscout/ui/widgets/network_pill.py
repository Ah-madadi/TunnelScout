"""Zero-permission physical network scope selector & crisp vector management button."""

from __future__ import annotations

from PySide6.QtCore import QSize, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton, QSizePolicy, QWidget

from tunnelscout.core.i18n import ltr, t
from tunnelscout.ui.icons import vector_icon
from tunnelscout.ui.theme import THEMES, ThemePalette
from tunnelscout.ui.widgets.controls import VelvetComboBox


class NetworkScopeWidget(QWidget):
    """Lets the user filter results by detected physical network without truncation."""

    scopeChanged = Signal(str)  # "all" or net_fp
    manageClicked = Signal()

    def __init__(self, parent: QWidget | None = None, palette: ThemePalette | None = None) -> None:
        super().__init__(parent)
        self._palette = palette or THEMES["velvet"]
        self._current_fp = ""
        self._vpn_active = False
        self._networks: list[dict[str, str]] = []
        self._updating = False

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self._combo = VelvetComboBox(self._palette.MUTED, self._palette.DIM, self)
        self._combo.setToolTip(t("net_scope_tip"))
        self._combo.setAccessibleName(t("net_manage_title"))
        self._combo.setMinimumWidth(136)
        self._combo.setMaximumWidth(250)
        self._combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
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
        self._combo.apply_palette(pal)
        self._btn_manage.setIcon(vector_icon("sliders", pal.TEXT_2, 15))
        self._btn_manage.setIconSize(QSize(15, 15))

    def set_networks(
        self,
        networks: list[dict[str, str]],
        current_fp: str,
        selected_scope: str,
        *,
        vpn_active: bool = False,
    ) -> None:
        self._networks = list(networks)
        self._current_fp = current_fp or ""
        self._vpn_active = bool(vpn_active)
        self._updating = True
        try:
            self._combo.clear()
            self._combo.addItem(t("net_all"), "all")
            seen: set[str] = set()
            if self._current_fp:
                cur_row = next((n for n in self._networks if n["net_fp"] == self._current_fp), None)
                name = self._display_label(cur_row, vpn_active=self._vpn_active)
                self._combo.addItem(t("net_this", name=ltr(name)), self._current_fp)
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
        self._sync_tooltip()

    def _sync_tooltip(self) -> None:
        cur = self._combo.currentText().strip()
        tip = t("net_scope_tip")
        self._combo.setToolTip(f"{cur}\n{tip}" if cur else tip)

    def current_scope(self) -> str:
        return str(self._combo.currentData() or "all")

    @staticmethod
    def _display_label(n: dict[str, str] | None, *, vpn_active: bool = False) -> str:
        if not n:
            return t("net_unknown_vpn") if vpn_active else t("net_unknown")
        if n.get("label"):
            return n["label"]
        if n.get("isp"):
            return f"{n['isp']} · {n['iface_hint']}" if n.get("iface_hint") else n["isp"]
        if vpn_active:
            return t("net_unknown_vpn")
        return n.get("iface_hint") or n.get("net_fp", "")

    def _on_idx_changed(self, idx: int) -> None:
        if self._updating or idx < 0:
            return
        self._sync_tooltip()
        self.scopeChanged.emit(str(self._combo.itemData(idx) or "all"))

    def retranslate(self) -> None:
        self._btn_manage.setToolTip(t("net_manage_title"))
        self.set_networks(self._networks, self._current_fp, self.current_scope(), vpn_active=self._vpn_active)
        self._sync_tooltip()
