"""Dedicated Log viewer with live search, All/Errors filter, ActionButtons, and Support Report export."""

from __future__ import annotations

import datetime

from PySide6.QtCore import Signal
from PySide6.QtGui import QColor, QGuiApplication, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPlainTextEdit, QVBoxLayout, QWidget

from tunnelscout.core.i18n import t
from tunnelscout.ui.resources import mono_font
from tunnelscout.ui.theme import ThemePalette
from tunnelscout.ui.widgets.controls import ActionButton, SegmentedControl, esc_amp

_MAX_LOG_ENTRIES = 4000


class LogView(QWidget):
    supportReportRequested = Signal()
    feedbackRequested = Signal()
    toastRequested = Signal(str, str, int)

    def __init__(self, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._entries: list[tuple[str, str]] = []
        self._filter_mode = "all"
        self._query = ""

        self.toolbar = QWidget(self)
        bar = QHBoxLayout(self.toolbar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(6)

        self.entry_search = QLineEdit(self.toolbar)
        self.entry_search.setPlaceholderText(t("log_search_ph"))
        self.entry_search.setAccessibleName(t("log_search_ph"))
        self.entry_search.textChanged.connect(self._on_search)
        bar.addWidget(self.entry_search, 1)

        self.filter_seg = SegmentedControl(
            palette,
            self.toolbar,
            accent_active=False,
            items=[("all", t("filter_all")), ("errors", t("log_filter_errors"))],
        )
        self.filter_seg.keySelected.connect(self._on_filter)
        bar.addWidget(self.filter_seg)

        self.btn_copy = ActionButton(esc_amp(t("copy")), "copy", palette.TEXT_2, 13, self.toolbar)
        self.btn_copy.setProperty("variant", "ghost")
        self.btn_copy.setFixedHeight(30)
        self.btn_copy.clicked.connect(self._copy_all)

        self.btn_clear = ActionButton(esc_amp(t("clear")), "trash", palette.TEXT_2, 13, self.toolbar)
        self.btn_clear.setProperty("variant", "ghost")
        self.btn_clear.setFixedHeight(30)
        self.btn_clear.clicked.connect(self.clear_log)

        self.btn_support = ActionButton(esc_amp(t("support_report")), "download", palette.TEXT_2, 13, self.toolbar)
        self.btn_support.setFixedHeight(30)
        self.btn_support.clicked.connect(self.supportReportRequested.emit)

        self.btn_feedback = ActionButton(esc_amp(t("feedback_btn")), "message", palette.TEXT_2, 13, self.toolbar)
        self.btn_feedback.setFixedHeight(30)
        self.btn_feedback.clicked.connect(self.feedbackRequested.emit)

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
        self.txt.setMaximumBlockCount(_MAX_LOG_ENTRIES)
        self.txt.setAccessibleName(t("tab_log"))
        root.addWidget(self.txt, 1)
        self.apply_palette(palette)

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self.filter_seg.apply_palette(pal)
        self.btn_copy.set_vector_icon("copy", pal.TEXT_2, 13)
        self.btn_clear.set_vector_icon("trash", pal.TEXT_2, 13)
        self.btn_support.set_vector_icon("download", pal.TEXT_2, 13)
        self.btn_feedback.set_vector_icon("message", pal.TEXT_2, 13)
        if self._entries:
            self._rebuild_view()

    def _tag_color(self, tag: str) -> QColor:
        color_hex = {
            "SUCCESS": self._palette.GOOD,
            "FAILURE": self._palette.BAD,
            "ERROR": self._palette.BAD,
            "WARN": self._palette.WARN,
            "HEADER": self._palette.ACCENT,
        }.get(tag, self._palette.TEXT_2)
        return QColor(color_hex)

    def _matches_filter(self, line: str, tag: str) -> bool:
        if self._filter_mode == "errors" and tag not in ("FAILURE", "ERROR", "WARN"):
            return False
        if self._query and self._query not in line.lower():
            return False
        return True

    def _append_formatted(self, line: str, tag: str) -> None:
        fmt = QTextCharFormat()
        fmt.setForeground(self._tag_color(tag))
        cursor = self.txt.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(line + "\n", fmt)
        self.txt.setTextCursor(cursor)

    def _rebuild_view(self) -> None:
        self.txt.setUpdatesEnabled(False)
        try:
            self.txt.clear()
            for line, tag in self._entries:
                if self._matches_filter(line, tag):
                    self._append_formatted(line, tag)
            self.txt.ensureCursorVisible()
        finally:
            self.txt.setUpdatesEnabled(True)

    def clear_log(self) -> None:
        self._entries.clear()
        self.txt.clear()

    def append_line(self, msg: str, tag: str = "INFO") -> str:
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"{ts} [{tag}] {msg}"
        self._entries.append((line, tag))
        if len(self._entries) > _MAX_LOG_ENTRIES:
            del self._entries[: len(self._entries) - _MAX_LOG_ENTRIES]
        if self._matches_filter(line, tag):
            self._append_formatted(line, tag)
            self.txt.ensureCursorVisible()
        return line

    def _on_search(self, text: str) -> None:
        self._query = (text or "").strip().lower()
        self._rebuild_view()

    def _on_filter(self, mode: str) -> None:
        self._filter_mode = mode if mode in ("all", "errors") else "all"
        self._rebuild_view()

    def _copy_all(self) -> None:
        QGuiApplication.clipboard().setText(self.txt.toPlainText())
        self.toastRequested.emit(t("log_copied"), "info", 2200)

    def retranslate(self) -> None:
        self.entry_search.setPlaceholderText(t("log_search_ph"))
        self.entry_search.setAccessibleName(t("log_search_ph"))
        self.filter_seg.setTabText(0, t("filter_all"))
        self.filter_seg.setTabText(1, t("log_filter_errors"))
        self.btn_copy.setText(esc_amp(t("copy")))
        self.btn_clear.setText(esc_amp(t("clear")))
        self.btn_support.setText(esc_amp(t("support_report")))
        self.btn_feedback.setText(esc_amp(t("feedback_btn")))
