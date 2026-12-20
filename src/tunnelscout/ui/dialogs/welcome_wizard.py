"""Three-slide Welcome & Diagnostics Wizard dialog matching TunnelScout Velvet polish."""

from __future__ import annotations

import webbrowser
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from tunnelscout.constants import APP_VERSION, REPO_URL, WINDSCRIBE_REFERRAL_URL
from tunnelscout.core.i18n import t
from tunnelscout.ui.icons import vector_pixmap
from tunnelscout.ui.motion import fade_in_widget
from tunnelscout.ui.theme import THEMES, ThemePalette
from tunnelscout.ui.widgets.controls import ActionButton, VelvetCheckBox, esc_amp

WINDSCRIBE_DOWNLOAD_URL = "https://windscribe.com/download"


class _ClickableReferralCard(QFrame):
    """Unified interactive Windscribe referral card with synchronized inline CTA badge."""

    def __init__(self, url: str, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._url = url
        self._palette = palette
        self._cta_badge: QLabel | None = None
        self._cta_pill: QFrame | None = None
        self._cta_icon: QLabel | None = None
        self.setObjectName("ReferralCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._apply_style(False)

    def bind_cta_badge(self, badge: QLabel, pill: QFrame | None = None, icon: QLabel | None = None) -> None:
        self._cta_badge = badge
        self._cta_pill = pill
        self._cta_icon = icon
        self._apply_style(self.underMouse() or self.hasFocus())

    def _apply_style(self, hovered: bool) -> None:
        p = self._palette
        bd = p.ACCENT if hovered else p.BORDER_2
        bg = p.HOVER if hovered else p.CARD
        self.setStyleSheet(
            f"QFrame#ReferralCard {{ background-color: {bg}; border: 1px solid {bd}; border-radius: 13px; }}"
        )
        if hovered:
            c_bg, c_fg, c_bd = p.ACCENT, p.ON_ACCENT, p.ACCENT
        else:
            c_bg, c_fg, c_bd = p.ACCENT_SOFT, p.CHIP_TEXT, p.ACCENT_LINE
        if self._cta_pill is not None:
            self._cta_pill.setStyleSheet(
                f"QFrame#ReferralCtaPill {{ background-color: {c_bg}; border: 1px solid {c_bd}; border-radius: 9px; }}"
            )
        if self._cta_badge is not None:
            self._cta_badge.setStyleSheet(
                f"QLabel#ReferralCtaBadge {{ background-color: {c_bg}; color: {c_fg}; "
                f"border: none; font-size: 12px; font-weight: 700; }}"
            )
        if self._cta_icon is not None:
            self._cta_icon.setPixmap(vector_pixmap("external", c_fg, size=12, dpr=2.0))

    def enterEvent(self, event) -> None:
        self._apply_style(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._apply_style(self.hasFocus())
        super().leaveEvent(event)

    def focusInEvent(self, event) -> None:
        self._apply_style(True)
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:
        self._apply_style(self.underMouse())
        super().focusOutEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            webbrowser.open(self._url)
            event.accept()
            return
        super().keyPressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            webbrowser.open(self._url)
        super().mouseReleaseEvent(event)


class WelcomeWizardDialog(QDialog):
    """3-slide onboarding wizard: Features -> Diagnostics -> Support & Windscribe Referral."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        cli_ok: bool = True,
        diag_opt_in: bool = True,
        dont_show_again: bool = False,
        palette: ThemePalette | None = None,
        current_lang: str = "en",
        on_lang_switch: Callable[[str], None] | None = None,
        on_start_tour: Callable[[], None] | None = None,
        on_open_feedback: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._palette = palette or THEMES["velvet"]
        self._cli_ok = cli_ok
        self._current_lang = current_lang
        self._on_lang_switch = on_lang_switch
        self._on_start_tour = on_start_tour
        self._on_open_feedback = on_open_feedback

        self.setModal(True)
        self.resize(650, 560)
        self.setMinimumSize(580, 500)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(14)

        # Top row: Brand pill + language switcher pills (EN | فا | RU)
        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self._lbl_brand = QLabel(f"TunnelScout v{APP_VERSION}", self)
        self._lbl_brand.setProperty("role", "muted")
        self._lbl_brand.setStyleSheet("font-size: 12px; font-weight: 600;")
        top_row.addWidget(self._lbl_brand)
        top_row.addStretch(1)

        self._lang_btns: dict[str, QPushButton] = {}
        for code, label in (("en", "EN"), ("fa", "فا"), ("ru", "RU")):
            btn = QPushButton(label, self)
            btn.setProperty("variant", "pill")
            btn.setProperty("active", "true" if code == self._current_lang else "false")
            btn.setFixedHeight(26)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, c=code: self._switch_lang(c))
            top_row.addWidget(btn)
            self._lang_btns[code] = btn
        root.addLayout(top_row)

        self.stack = QStackedWidget(self)
        root.addWidget(self.stack, 1)

        self._build_slide_1()
        self._build_slide_2(diag_opt_in)
        self._build_slide_3()

        # Footer: Don't show again | Step dots (● ○ ○) | Back / Next / Start
        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.chk_dont_show = VelvetCheckBox("", palette=self._palette, parent=self)
        self.chk_dont_show.setChecked(dont_show_again)
        footer.addWidget(self.chk_dont_show)
        footer.addStretch(1)

        self._step_dots: list[QLabel] = []
        dots_wrap = QHBoxLayout()
        dots_wrap.setSpacing(6)
        for _ in range(3):
            dot = QLabel("●", self)
            dot.setStyleSheet("font-size: 10px;")
            dots_wrap.addWidget(dot)
            self._step_dots.append(dot)
        footer.addLayout(dots_wrap)
        footer.addSpacing(10)

        self.btn_back = QPushButton(self)
        self.btn_back.clicked.connect(lambda: self._go(max(0, self.stack.currentIndex() - 1)))
        footer.addWidget(self.btn_back)

        self.btn_next = QPushButton(self)
        self.btn_next.setProperty("variant", "primary")
        self.btn_next.clicked.connect(self._on_next_or_finish)
        footer.addWidget(self.btn_next)
        root.addLayout(footer)

        self._retranslate()
        self._go(0)

    def _build_slide_1(self) -> None:
        s1 = QWidget(self)
        lay = QVBoxLayout(s1)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        self._lbl_head = QLabel(s1)
        self._lbl_head.setStyleSheet("font-size: 20px; font-weight: 700;")
        lay.addWidget(self._lbl_head)

        self._lbl_sub = QLabel(s1)
        self._lbl_sub.setProperty("role", "secondary")
        self._lbl_sub.setWordWrap(True)
        lay.addWidget(self._lbl_sub)

        self._cli_banner = QFrame(s1)
        self._cli_banner.setObjectName("BannerGood" if self._cli_ok else "BannerBad")
        banner_lay = QHBoxLayout(self._cli_banner)
        banner_lay.setContentsMargins(12, 8, 12, 8)
        banner_lay.setSpacing(8)
        self._lbl_cli_dot = QLabel("●", self._cli_banner)
        p = self._palette
        self._lbl_cli_dot.setStyleSheet(
            f"color: {p.GOOD if self._cli_ok else p.BAD}; font-size: 12px;"
        )
        self._lbl_cli_text = QLabel(self._cli_banner)
        self._lbl_cli_text.setWordWrap(True)
        self._lbl_cli_text.setStyleSheet(
            f"color: {p.GOOD_TEXT if self._cli_ok else p.BAD_TEXT}; font-weight: 600;"
        )
        banner_lay.addWidget(self._lbl_cli_dot, 0)
        banner_lay.addWidget(self._lbl_cli_text, 1)
        lay.addWidget(self._cli_banner)

        # 2x3 Velvet feature grid cards with IconBox
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        self._feature_cards: list[tuple[QLabel, QLabel]] = []
        icons = ["zap", "download", "star", "shield", "activity", "grid"]
        for i, iname in enumerate(icons):
            card = QFrame(s1)
            card.setObjectName("Card")
            c_lay = QHBoxLayout(card)
            c_lay.setContentsMargins(10, 10, 10, 10)
            c_lay.setSpacing(10)

            icon_box = QFrame(card)
            icon_box.setObjectName("IconBox")
            icon_box.setFixedSize(30, 30)
            i_lay = QVBoxLayout(icon_box)
            i_lay.setContentsMargins(0, 0, 0, 0)
            lbl_icon = QLabel(icon_box)
            lbl_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_icon.setPixmap(vector_pixmap(iname, p.ACCENT, size=15, dpr=2.0))
            i_lay.addWidget(lbl_icon)
            c_lay.addWidget(icon_box, 0, Qt.AlignmentFlag.AlignTop)

            txt_col = QVBoxLayout()
            txt_col.setSpacing(2)
            t_lbl = QLabel(card)
            t_lbl.setStyleSheet("font-size: 12.5px; font-weight: 700;")
            t_lbl.setWordWrap(True)
            d_lbl = QLabel(card)
            d_lbl.setProperty("role", "muted")
            d_lbl.setStyleSheet("font-size: 11.5px;")
            d_lbl.setWordWrap(True)
            txt_col.addWidget(t_lbl)
            txt_col.addWidget(d_lbl)
            c_lay.addLayout(txt_col, 1)

            grid.addWidget(card, i // 2, i % 2)
            self._feature_cards.append((t_lbl, d_lbl))
        lay.addLayout(grid, 1)

        tour_row = QHBoxLayout()
        tour_row.setSpacing(10)
        self._lbl_tour_note = QLabel(s1)
        self._lbl_tour_note.setProperty("role", "muted")
        self._lbl_tour_note.setWordWrap(True)
        tour_row.addWidget(self._lbl_tour_note, 1)

        self._btn_tour = QPushButton(s1)
        self._btn_tour.clicked.connect(self._launch_tour)
        tour_row.addWidget(self._btn_tour, 0)
        lay.addLayout(tour_row)

        self.stack.addWidget(s1)

    def _build_slide_2(self, diag_opt_in: bool) -> None:
        s2 = QWidget(self)
        lay = QVBoxLayout(s2)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        self._lbl_diag_title = QLabel(s2)
        self._lbl_diag_title.setStyleSheet("font-size: 19px; font-weight: 700;")
        lay.addWidget(self._lbl_diag_title)

        self.chk_diag = VelvetCheckBox("", palette=self._palette, parent=s2)
        self.chk_diag.setChecked(diag_opt_in)
        lay.addWidget(self.chk_diag)

        self._lbl_diag_desc = QLabel(s2)
        self._lbl_diag_desc.setProperty("role", "secondary")
        self._lbl_diag_desc.setWordWrap(True)
        lay.addWidget(self._lbl_diag_desc)

        card = QFrame(s2)
        card.setObjectName("Card")
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(14, 12, 14, 12)
        c_lay.setSpacing(6)

        self._lbl_diag_sent = QLabel(card)
        self._lbl_diag_sent.setStyleSheet("font-weight: 700;")
        c_lay.addWidget(self._lbl_diag_sent)

        self._diag_item_lbls: list[QLabel] = []
        for _ in range(4):
            item_lbl = QLabel(card)
            item_lbl.setProperty("role", "secondary")
            item_lbl.setWordWrap(True)
            c_lay.addWidget(item_lbl)
            self._diag_item_lbls.append(item_lbl)
        lay.addWidget(card)

        self._lbl_diag_footer = QLabel(s2)
        self._lbl_diag_footer.setProperty("role", "muted")
        self._lbl_diag_footer.setWordWrap(True)
        lay.addWidget(self._lbl_diag_footer)
        lay.addStretch(1)
        self.stack.addWidget(s2)

    def _build_slide_3(self) -> None:
        s3 = QWidget(self)
        lay = QVBoxLayout(s3)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        self._lbl_thanks_title = QLabel(s3)
        self._lbl_thanks_title.setStyleSheet("font-size: 19px; font-weight: 700;")
        lay.addWidget(self._lbl_thanks_title)

        self._lbl_thanks_body = QLabel(s3)
        self._lbl_thanks_body.setProperty("role", "secondary")
        self._lbl_thanks_body.setWordWrap(True)
        lay.addWidget(self._lbl_thanks_body)

        ref_card = _ClickableReferralCard(WINDSCRIBE_REFERRAL_URL, self._palette, s3)
        self._ref_card = ref_card
        rc_lay = QVBoxLayout(ref_card)
        rc_lay.setContentsMargins(14, 12, 14, 12)
        rc_lay.setSpacing(6)

        top_r = QHBoxLayout()
        top_r.setSpacing(8)
        lbl_gift = QLabel(ref_card)
        lbl_gift.setPixmap(vector_pixmap("gift", self._palette.ACCENT, size=16, dpr=2.0))
        top_r.addWidget(lbl_gift, 0)
        self._lbl_ref_title = QLabel(ref_card)
        self._lbl_ref_title.setStyleSheet("font-weight: 700; font-size: 13px;")
        top_r.addWidget(self._lbl_ref_title, 1)

        cta_pill = QFrame(ref_card)
        cta_pill.setObjectName("ReferralCtaPill")
        cta_pill.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        cp_lay = QHBoxLayout(cta_pill)
        cp_lay.setContentsMargins(11, 5, 10, 5)
        cp_lay.setSpacing(6)
        self._lbl_ref_cta = QLabel(cta_pill)
        self._lbl_ref_cta.setObjectName("ReferralCtaBadge")
        self._lbl_ref_cta.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lbl_ref_icon = QLabel(cta_pill)
        lbl_ref_icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        cp_lay.addWidget(self._lbl_ref_cta, 0)
        cp_lay.addWidget(lbl_ref_icon, 0)
        ref_card.bind_cta_badge(self._lbl_ref_cta, cta_pill, lbl_ref_icon)
        top_r.addWidget(cta_pill, 0)
        rc_lay.addLayout(top_r)

        self._lbl_ref_note = QLabel(ref_card)
        self._lbl_ref_note.setProperty("role", "secondary")
        self._lbl_ref_note.setWordWrap(True)
        rc_lay.addWidget(self._lbl_ref_note)

        self._lbl_ws_steps = QLabel(ref_card)
        self._lbl_ws_steps.setProperty("role", "muted")
        self._lbl_ws_steps.setStyleSheet("font-size: 11.5px;")
        self._lbl_ws_steps.setWordWrap(True)
        rc_lay.addWidget(self._lbl_ws_steps)
        lay.addWidget(ref_card)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self._btn_star = ActionButton("", "star", self._palette.WARN, 14, s3)
        self._btn_star.clicked.connect(self._star_github)
        actions.addWidget(self._btn_star)

        self._btn_ideas = ActionButton("", "message", self._palette.TEXT_2, 14, s3)
        self._btn_ideas.clicked.connect(self._open_feedback_cb)
        actions.addWidget(self._btn_ideas)

        self._btn_ws_dl = ActionButton("", "download", self._palette.TEXT_2, 14, s3)
        self._btn_ws_dl.clicked.connect(lambda: webbrowser.open(WINDSCRIBE_DOWNLOAD_URL))
        actions.addWidget(self._btn_ws_dl)
        actions.addStretch(1)
        lay.addLayout(actions)
        lay.addStretch(1)
        self.stack.addWidget(s3)

    def _switch_lang(self, code: str) -> None:
        self._current_lang = code
        for c, btn in self._lang_btns.items():
            btn.setProperty("active", "true" if c == code else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if self._on_lang_switch:
            self._on_lang_switch(code)
        rtl = code == "fa"
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight)
        self._retranslate()

    def _retranslate(self) -> None:
        self.setWindowTitle(t("welcome_title"))
        self.chk_dont_show.setText(t("welcome_dont_show"))
        self.btn_back.setText(esc_amp(t("welcome_back")))

        self._lbl_head.setText(t("welcome_head", v=APP_VERSION))
        self._lbl_sub.setText(t("welcome_subtitle"))
        self._lbl_cli_text.setText(t("welcome_cli_ok" if self._cli_ok else "welcome_cli_missing"))
        for idx, (t_lbl, d_lbl) in enumerate(self._feature_cards, start=1):
            t_lbl.setText(t(f"welcome_f{idx}_title"))
            d_lbl.setText(t(f"welcome_f{idx}_desc"))
        self._lbl_tour_note.setText(t("welcome_slide1_note"))
        self._btn_tour.setText(esc_amp(t("welcome_tour_btn")))

        self._lbl_diag_title.setText(t("welcome_diag_title"))
        self.chk_diag.setText(t("welcome_diag_toggle"))
        self._lbl_diag_desc.setText(t("welcome_diag_desc"))
        self._lbl_diag_sent.setText(t("welcome_diag_whats_sent"))
        for i, lbl in enumerate(self._diag_item_lbls, start=1):
            lbl.setText(f"• {t(f'welcome_diag_item{i}')}")
        self._lbl_diag_footer.setText(t("welcome_diag_footer"))

        self._lbl_thanks_title.setText(t("welcome_thanks_title"))
        self._lbl_thanks_body.setText(t("welcome_thanks_body"))
        self._lbl_ref_title.setText(t("welcome_referral_title"))
        self._lbl_ref_cta.setText(t("welcome_referral_action"))
        self._lbl_ref_note.setText(t("welcome_referral_note"))
        self._lbl_ws_steps.setText(t("welcome_ws_steps"))
        self._btn_star.setText(esc_amp(t("welcome_star_btn")))
        self._btn_ideas.setText(esc_amp(t("welcome_ideas_btn")))
        self._btn_ws_dl.setText(esc_amp(t("welcome_ws_download")))

        idx = self.stack.currentIndex()
        self.btn_next.setText(esc_amp(t("welcome_start_btn") if idx == 2 else t("welcome_next")))

    def _go(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        cur = self.stack.currentWidget()
        if cur is not None:
            fade_in_widget(cur, duration=160)
        self.btn_back.setVisible(idx > 0)
        self.btn_next.setText(esc_amp(t("welcome_start_btn") if idx == 2 else t("welcome_next")))
        p = self._palette
        for i, dot in enumerate(self._step_dots):
            dot.setText("●" if i == idx else "○")
            dot.setStyleSheet(f"color: {p.ACCENT if i == idx else p.DIM}; font-size: 11px;")

    def _on_next_or_finish(self) -> None:
        idx = self.stack.currentIndex()
        if idx < 2:
            self._go(idx + 1)
        else:
            self.accept()

    def _launch_tour(self) -> None:
        self.accept()
        if self._on_start_tour:
            QTimer.singleShot(20, self._on_start_tour)

    def _star_github(self) -> None:
        webbrowser.open(REPO_URL)
        self._btn_star.setText(esc_amp(t("welcome_starred_thanks")))

    def _open_feedback_cb(self) -> None:
        if self._on_open_feedback:
            self._on_open_feedback()
