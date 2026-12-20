"""Dedicated Page 4: Log viewer with top toolbar, Support Report export, and Feedback."""

from __future__ import annotations

import datetime

from PySide6.QtCore import QSize, Signal
from PySide6.QtGui import QColor, QGuiApplication, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QHBoxLayout, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from tunnelscout.core.i18n import t
from tunnelscout.ui.icons import vector_icon
from tunnelscout.ui.resources import mono_font
from tunnelscout.ui.theme import ThemePalette
from tunnelscout.ui.widgets.controls import esc_amp


class LogView(QWidget):
    supportReportRequested = Signal()
    feedbackRequested = Signal()
    toastRequested = Signal(str, str, int)

    def __init__(self, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette

        self.toolbar = QWidget(self)
        bar = QHBoxLayout(self.toolbar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)
        self.btn_copy = QPushButton(esc_amp(t("copy")), self.toolbar)
        self.btn_copy.setProperty("variant", "ghost")
        self.btn_copy.clicked.connect(self._copy_all)

        self.btn_clear = QPushButton(esc_amp(t("clear")), self.toolbar)
        self.btn_clear.setProperty("variant", "ghost")
        self.btn_clear.clicked.connect(lambda: self.txt.clear())

        self.btn_support = QPushButton(esc_amp(t("support_report")), self.toolbar)
        self.btn_support.clicked.connect(self.supportReportRequested.emit)

        self.btn_feedback = QPushButton(esc_amp(t("feedback_btn")), self.toolbar)
        self.btn_feedback.clicked.connect(self.feedbackRequested.emit)

        bar.addStretch(1)
        bar.addWidget(self.btn_copy)
        bar.addWidget(self.btn_clear)
        bar.addWidget(self.btn_support)
        bar.addWidget(self.btn_feedback)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        self.txt = QPlainTextEdit(self)
        self.txt.setProperty("mono", "true")
        self.txt.setFont(mono_font(9))
        self.txt.setReadOnly(True)
        self.txt.setMaximumBlockCount(4000)
        self.txt.setAccessibleName(t("tab_log"))
        root.addWidget(self.txt, 1)
        self.apply_palette(palette)

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self.btn_copy.setIcon(vector_icon("copy", pal.TEXT_2, 14))
        self.btn_clear.setIcon(vector_icon("trash", pal.TEXT_2, 14))
        self.btn_support.setIcon(vector_icon("download", pal.TEXT_2, 14))
        self.btn_feedback.setIcon(vector_icon("message", pal.TEXT_2, 14))
        for b in (self.btn_copy, self.btn_clear, self.btn_support, self.btn_feedback):
            b.setIconSize(QSize(14, 14))

    def append_line(self, msg: str, tag: str = "INFO") -> str:
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"{ts} [{tag}] {msg}"
        color_hex = {
            "SUCCESS": self._palette.GOOD,
            "FAILURE": self._palette.BAD,
            "WARN": self._palette.WARN,
            "HEADER": self._palette.ACCENT,
        }.get(tag, self._palette.TEXT_2)

        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color_hex))
        cursor = self.txt.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(line + "\n", fmt)
        self.txt.setTextCursor(cursor)
        self.txt.ensureCursorVisible()
        return line

    def _copy_all(self) -> None:
        QGuiApplication.clipboard().setText(self.txt.toPlainText())
        self.toastRequested.emit(t("log_copied"), "info", 2200)

    def retranslate(self) -> None:
        self.btn_copy.setText(esc_amp(t("copy")))
        self.btn_clear.setText(esc_amp(t("clear")))
        self.btn_support.setText(esc_amp(t("support_report")))
        self.btn_feedback.setText(esc_amp(t("feedback_btn")))
