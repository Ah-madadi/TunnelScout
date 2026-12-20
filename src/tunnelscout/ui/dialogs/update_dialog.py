"""Velvet in-window Release Notes, live download progress & SHA-256 verified self-update sheet."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from tunnelscout.constants import APP_VERSION, RELEASES_PAGE_URL
from tunnelscout.core.i18n import t
from tunnelscout.ui.icons import vector_pixmap
from tunnelscout.ui.theme import THEMES, ThemePalette
from tunnelscout.ui.widgets.controls import ActionButton, esc_amp


class UpdateDialog(QDialog):
    """3-state Velvet update modal: Release Notes -> Live Download/Verify -> Ready/Retry."""

    startDownloadRequested = Signal()
    applyUpdateRequested = Signal()

    def __init__(
        self,
        parent: QWidget,
        tag: str,
        notes: str,
        can_self_update: bool,
        *,
        palette: ThemePalette | None = None,
        current_version: str = APP_VERSION,
        staged: bool = False,
        releases_url: str = RELEASES_PAGE_URL,
    ) -> None:
        super().__init__(parent)
        self._palette = palette or THEMES["velvet"]
        self._tag = tag
        self._can_self_update = bool(can_self_update)
        self._releases_url = releases_url
        self._downloading = False
        self._failed = False

        p = self._palette
        self.setWindowTitle(t("update_available", v=tag))
        self.setFixedWidth(540)
        self.setMinimumHeight(400)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(14)

        # Header: IconBox + Title + Version transition pill + subtitle
        hdr = QHBoxLayout()
        hdr.setSpacing(12)

        icon_box = QFrame(self)
        icon_box.setObjectName("IconBox")
        icon_box.setFixedSize(40, 40)
        ib_lay = QVBoxLayout(icon_box)
        ib_lay.setContentsMargins(0, 0, 0, 0)
        lbl_ic = QLabel(icon_box)
        lbl_ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_ic.setPixmap(vector_pixmap("download", p.ACCENT, size=18, dpr=2.0))
        ib_lay.addWidget(lbl_ic)
        hdr.addWidget(icon_box, 0, Qt.AlignmentFlag.AlignTop)

        h_col = QVBoxLayout()
        h_col.setSpacing(5)
        lbl_title = QLabel(t("update_available", v=tag), self)
        lbl_title.setStyleSheet("font-size: 17px; font-weight: 700;")
        h_col.addWidget(lbl_title)

        ver_row = QHBoxLayout()
        ver_row.setSpacing(7)
        cur_pill = QLabel(f"v{current_version}", self)
        cur_pill.setProperty("mono", "true")
        cur_pill.setStyleSheet(
            f"background-color: {p.DEEP}; color: {p.MUTED}; border: 1px solid {p.BORDER}; "
            f"border-radius: 6px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
        )
        lbl_arrow = QLabel(self)
        is_rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        lbl_arrow.setPixmap(vector_pixmap("chevron_left" if is_rtl else "chevron_right", p.MUTED, size=11, dpr=2.0))
        new_pill = QLabel(tag, self)
        new_pill.setProperty("mono", "true")
        new_pill.setStyleSheet(
            f"background-color: {p.GOOD_SOFT}; color: {p.GOOD_TEXT}; border: 1px solid {p.GOOD_LINE}; "
            f"border-radius: 6px; padding: 2px 8px; font-size: 11px; font-weight: 700;"
        )
        ver_row.addWidget(cur_pill, 0)
        ver_row.addWidget(lbl_arrow, 0)
        ver_row.addWidget(new_pill, 0)
        ver_row.addStretch(1)
        h_col.addLayout(ver_row)

        self._lbl_sub = QLabel(t("update_modal_sub_auto" if self._can_self_update else "update_modal_sub_manual"), self)
        self._lbl_sub.setProperty("role", "secondary")
        self._lbl_sub.setWordWrap(True)
        self._lbl_sub.setStyleSheet("font-size: 12px;")
        h_col.addWidget(self._lbl_sub)

        hdr.addLayout(h_col, 1)
        root.addLayout(hdr)

        # Release notes box
        lbl_whats = QLabel(t("update_whats_new"), self)
        lbl_whats.setProperty("role", "section")
        root.addWidget(lbl_whats)

        self._notes = QTextBrowser(self)
        self._notes.setOpenExternalLinks(True)
        self._notes.setStyleSheet(
            f"QTextBrowser {{ background-color: {p.DEEP}; color: {p.TEXT_2}; "
            f"border: 1px solid {p.BORDER}; border-radius: 11px; padding: 10px 12px; font-size: 12.5px; }}"
        )
        self._notes.setMarkdown((notes or "").strip() or t("update_no_notes"))
        root.addWidget(self._notes, 1)

        # 3-state footer stack
        self._footer_stack = QStackedWidget(self)
        self._footer_stack.setFixedHeight(44)

        # State 0: Idle prompt
        p_idle = QWidget(self._footer_stack)
        f0 = QHBoxLayout(p_idle)
        f0.setContentsMargins(0, 4, 0, 0)
        f0.setSpacing(8)
        self._btn_open_rel = ActionButton(esc_amp(t("open_release_page")), "external", p.TEXT_2, 13, p_idle)
        self._btn_open_rel.setProperty("variant", "ghost")
        self._btn_open_rel.setFixedHeight(34)
        self._btn_open_rel.clicked.connect(self._open_releases)

        self._btn_later = ActionButton(esc_amp(t("update_later")), "", p.TEXT_2, 13, p_idle)
        self._btn_later.setFixedHeight(34)
        self._btn_later.clicked.connect(self.reject)

        primary_txt = t("update_dl_install") if self._can_self_update else t("open_release_page")
        primary_icon = "download" if self._can_self_update else "external"
        self._btn_go = ActionButton(esc_amp(primary_txt), primary_icon, p.ON_ACCENT, 14, p_idle)
        self._btn_go.setProperty("variant", "primary")
        self._btn_go.setFixedHeight(34)
        self._btn_go.clicked.connect(self._on_primary_click)

        f0.addWidget(self._btn_open_rel, 0)
        f0.addStretch(1)
        f0.addWidget(self._btn_later, 0)
        f0.addWidget(self._btn_go, 0)
        self._footer_stack.addWidget(p_idle)

        # State 1: Live download / SHA-256 verification
        p_dl = QWidget(self._footer_stack)
        f1 = QHBoxLayout(p_dl)
        f1.setContentsMargins(0, 4, 0, 0)
        f1.setSpacing(12)
        prog_col = QVBoxLayout()
        prog_col.setSpacing(4)
        self._lbl_prog = QLabel(t("update_downloading"), p_dl)
        self._lbl_prog.setProperty("mono", "true")
        self._lbl_prog.setStyleSheet(f"color: {p.TEXT_2}; font-size: 11px; font-weight: 600;")
        self._progress = QProgressBar(p_dl)
        self._progress.setFixedHeight(6)
        self._progress.setTextVisible(False)
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        prog_col.addWidget(self._lbl_prog)
        prog_col.addWidget(self._progress)
        f1.addLayout(prog_col, 1)

        self._btn_bg = ActionButton(esc_amp(t("update_bg_btn")), "", p.TEXT_2, 13, p_dl)
        self._btn_bg.setFixedHeight(34)
        self._btn_bg.clicked.connect(self.reject)
        f1.addWidget(self._btn_bg, 0)
        self._footer_stack.addWidget(p_dl)

        # State 2: Ready to restart OR failed/retry
        p_ready = QWidget(self._footer_stack)
        f2 = QHBoxLayout(p_ready)
        f2.setContentsMargins(0, 4, 0, 0)
        f2.setSpacing(8)
        self._lbl_state = QLabel(t("update_ready", v=tag), p_ready)
        self._lbl_state.setStyleSheet(f"color: {p.GOOD_TEXT}; font-size: 12px; font-weight: 600;")
        f2.addWidget(self._lbl_state, 1)

        self._btn_ready_later = ActionButton(esc_amp(t("update_later")), "", p.TEXT_2, 13, p_ready)
        self._btn_ready_later.setFixedHeight(34)
        self._btn_ready_later.clicked.connect(self.reject)
        f2.addWidget(self._btn_ready_later, 0)

        self._btn_restart = ActionButton(esc_amp(t("restart_to_update")), "zap", p.ON_ACCENT, 14, p_ready)
        self._btn_restart.setProperty("variant", "primary")
        self._btn_restart.setFixedHeight(34)
        self._btn_restart.clicked.connect(self._on_state2_action)
        f2.addWidget(self._btn_restart, 0)
        self._footer_stack.addWidget(p_ready)

        root.addWidget(self._footer_stack)
        if staged:
            self.set_ready()

    def _open_releases(self) -> None:
        QDesktopServices.openUrl(QUrl(self._releases_url))

    def _on_primary_click(self) -> None:
        if not self._can_self_update:
            self._open_releases()
            self.accept()
            return
        self.set_downloading()
        self.startDownloadRequested.emit()

    def _on_state2_action(self) -> None:
        if self._failed:
            self.set_downloading()
            self.startDownloadRequested.emit()
        else:
            self.applyUpdateRequested.emit()
            self.accept()

    def set_downloading(self) -> None:
        self._downloading = True
        self._failed = False
        self._lbl_prog.setText(t("update_downloading"))
        self._progress.setRange(0, 0)
        self._footer_stack.setCurrentIndex(1)

    def set_progress(self, done_bytes: int, total_bytes: int) -> None:
        done_mb = max(0.0, done_bytes / (1024.0 * 1024.0))
        if total_bytes > 0:
            pct = max(0, min(100, int(round((done_bytes / total_bytes) * 100))))
            total_mb = total_bytes / (1024.0 * 1024.0)
            self._progress.setRange(0, 100)
            self._progress.setValue(pct)
            self._lbl_prog.setText(t("update_dl_progress", done=done_mb, total=total_mb, pct=pct))
        else:
            self._progress.setRange(0, 0)
            self._lbl_prog.setText(t("update_dl_progress_unknown", done=done_mb))
        self._footer_stack.setCurrentIndex(1)

    def set_verifying(self) -> None:
        self._progress.setRange(0, 0)
        self._lbl_prog.setText(t("update_verifying_sha"))
        self._footer_stack.setCurrentIndex(1)

    def set_ready(self) -> None:
        p = self._palette
        self._downloading = False
        self._failed = False
        self._lbl_state.setText(t("update_ready", v=self._tag))
        self._lbl_state.setStyleSheet(f"color: {p.GOOD_TEXT}; font-size: 12px; font-weight: 600;")
        self._btn_restart.setText(esc_amp(t("restart_to_update")))
        self._btn_restart.set_vector_icon("zap", p.ON_ACCENT, 14)
        self._footer_stack.setCurrentIndex(2)

    def set_failed(self, msg: str = "") -> None:
        p = self._palette
        self._downloading = False
        self._failed = True
        self._lbl_state.setText(msg or t("update_download_failed"))
        self._lbl_state.setStyleSheet(f"color: {p.BAD_TEXT}; font-size: 12px; font-weight: 600;")
        self._btn_restart.setText(esc_amp(t("update_retry")))
        self._btn_restart.set_vector_icon("refresh", p.ON_ACCENT, 14)
        self._footer_stack.setCurrentIndex(2)
