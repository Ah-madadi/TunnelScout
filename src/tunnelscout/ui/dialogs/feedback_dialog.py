"""In-app Feedback dialog sending suggestions/bug reports directly to Telegram via Cloudflare Worker."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QSize, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from tunnelscout.core.i18n import t
from tunnelscout.ui.icons import vector_icon
from tunnelscout.ui.theme import THEMES, ThemePalette


class FeedbackDialog(QDialog):
    _submit_done = Signal(bool, str)

    def __init__(
        self,
        parent: QWidget,
        on_submit: Callable[[dict[str, str], Callable[[bool, str], None]], bool],
        on_warn: Callable[[str], None],
        palette: ThemePalette | None = None,
    ) -> None:
        super().__init__(parent)
        self._palette = palette or THEMES["velvet"]
        self._on_submit = on_submit
        self._on_warn = on_warn
        self.setWindowTitle(t("feedback_title"))
        self.resize(450, 380)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(10)

        lbl_head = QLabel(t("feedback_title"), self)
        lbl_head.setStyleSheet("font-size: 16px; font-weight: 700;")
        lbl_hint = QLabel(t("feedback_hint"), self)
        lbl_hint.setProperty("role", "muted")
        lbl_hint.setWordWrap(True)
        root.addWidget(lbl_head)
        root.addWidget(lbl_hint)

        # Category pills
        cat_row = QHBoxLayout()
        self._type_group = QButtonGroup(self)
        self._kind_map = {
            0: "idea",
            1: "bug",
            2: "other",
        }
        self._icon_map = {0: "lightbulb", 1: "bug", 2: "help"}
        for idx, key in enumerate(("feedback_type_idea", "feedback_type_bug", "feedback_type_other")):
            btn = QPushButton(t(key), self)
            btn.setCheckable(True)
            btn.setProperty("variant", "pill")
            btn.setIconSize(QSize(14, 14))
            if idx == 0:
                btn.setChecked(True)
                btn.setProperty("active", "true")
            self._type_group.addButton(btn, idx)
            cat_row.addWidget(btn)
        self._refresh_pills()
        self._type_group.idToggled.connect(self._refresh_pills)
        root.addLayout(cat_row)

        root.addWidget(QLabel(t("feedback_msg_label"), self))
        self.txt_msg = QPlainTextEdit(self)
        self.txt_msg.setAccessibleName(t("feedback_msg_label"))
        root.addWidget(self.txt_msg, 1)

        root.addWidget(QLabel(t("feedback_contact_label"), self))
        self.entry_contact = QLineEdit(self)
        self.entry_contact.setAccessibleName(t("feedback_contact_label"))
        root.addWidget(self.entry_contact)

        foot = QHBoxLayout()
        btn_cancel = QPushButton(t("cancel"), self)
        btn_cancel.clicked.connect(self.reject)
        self._btn_send = QPushButton(t("feedback_send"), self)
        self._btn_send.setProperty("variant", "primary")
        self._btn_send.clicked.connect(self._submit)
        self._submit_done.connect(self._on_submit_done)
        foot.addStretch(1)
        foot.addWidget(btn_cancel)
        foot.addWidget(self._btn_send)
        root.addLayout(foot)

    def _refresh_pills(self) -> None:
        p = self._palette
        for idx, b in enumerate(self._type_group.buttons()):
            active = b.isChecked()
            b.setProperty("active", "true" if active else "false")
            b.setIcon(vector_icon(self._icon_map.get(idx, "help"), p.ON_ACCENT if active else p.CHIP_TEXT, 14))
            b.style().unpolish(b)
            b.style().polish(b)

    def _on_submit_done(self, ok: bool, _err: str) -> None:
        if not self.isVisible():
            return
        self._btn_send.setEnabled(True)
        self._btn_send.setText(t("feedback_send"))
        if ok:
            self.accept()

    def _submit(self) -> None:
        msg = self.txt_msg.toPlainText().strip()
        if not msg:
            self._on_warn(t("feedback_empty"))
            return
        kind = self._kind_map.get(self._type_group.checkedId(), "idea")
        extra = {"kind": kind, "message": msg}
        contact = self.entry_contact.text().strip()
        if contact:
            extra["contact"] = contact

        self._btn_send.setEnabled(False)
        self._btn_send.setText(t("feedback_sending"))

        def done(ok: bool, err: str) -> None:
            try:
                self._submit_done.emit(bool(ok), str(err or ""))
            except RuntimeError:
                pass

        started = self._on_submit(extra, done)
        if not started:
            self._btn_send.setEnabled(True)
            self._btn_send.setText(t("feedback_send"))
            self._on_warn(t("feedback_failed"))
