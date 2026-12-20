"""Release notes & verified self-update confirmation dialog."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from tunnelscout.core.i18n import t


class UpdateDialog(QDialog):
    def __init__(self, parent: QWidget, tag: str, notes: str, can_self_update: bool) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("update_available", v=tag))
        self.resize(480, 360)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        lbl = QLabel(t("update_available", v=tag), self)
        lbl.setStyleSheet("font-size: 16px; font-weight: 700;")
        root.addWidget(lbl)

        txt = QPlainTextEdit(self)
        txt.setReadOnly(True)
        txt.setPlainText(notes or "")
        root.addWidget(txt, 1)

        foot = QHBoxLayout()
        btn_cancel = QPushButton(t("cancel"), self)
        btn_cancel.clicked.connect(self.reject)
        btn_go = QPushButton(t("update_now") if can_self_update else t("open_release_page"), self)
        btn_go.setProperty("variant", "primary")
        btn_go.clicked.connect(self.accept)
        foot.addStretch(1)
        foot.addWidget(btn_cancel)
        foot.addWidget(btn_go)
        root.addLayout(foot)
