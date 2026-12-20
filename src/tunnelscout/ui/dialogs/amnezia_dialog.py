"""AmneziaWG anti-censorship presets viewer dialog."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from tunnelscout.core.i18n import t


class AmneziaWgDialog(QDialog):
    def __init__(self, parent: QWidget, presets: list[str], active: dict[str, str]) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("awg_title"))
        self.resize(440, 340)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        lbl_tip = QLabel(t("awg_tip"), self)
        lbl_tip.setProperty("role", "muted")
        lbl_tip.setWordWrap(True)
        root.addWidget(lbl_tip)

        active_name = active.get("name") or active.get("id")
        banner = t("awg_active_banner", name=active_name) if active_name else t("awg_none_active")
        lbl_active = QLabel(banner, self)
        lbl_active.setStyleSheet("font-weight: 700;")
        root.addWidget(lbl_active)

        lst = QListWidget(self)
        if presets:
            for p in presets:
                tag = f"  [{t('awg_active_tag')}]" if active_name and p.startswith(active.get("id", "___")) else ""
                lst.addItem(f"{p}{tag}")
        else:
            lst.addItem(t("awg_empty"))
        root.addWidget(lst, 1)

        foot = QHBoxLayout()
        btn_close = QPushButton(t("close"), self)
        btn_close.setProperty("variant", "primary")
        btn_close.clicked.connect(self.accept)
        foot.addStretch(1)
        foot.addWidget(btn_close)
        root.addLayout(foot)
