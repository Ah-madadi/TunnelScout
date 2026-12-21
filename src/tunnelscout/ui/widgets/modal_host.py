"""In-window frosted/blurred modal sheet host keeping all dialogs centered inside MainWindow."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QEventLoop, QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from tunnelscout.core.i18n import t
from tunnelscout.ui.theme import ThemePalette
from tunnelscout.ui.widgets.controls import esc_amp


class ModalOverlayHost(QWidget):
    """Renders dialogs as centered rounded sheets over a live frosted out-of-focus backdrop."""

    def __init__(self, parent: QMainWindow, palette: ThemePalette) -> None:
        super().__init__(parent)
        self._palette = palette
        self._backdrop_pm = QPixmap()
        self._stack: list[tuple[QFrame, QDialog, QEventLoop, bool]] = []

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setVisible(False)
        parent.installEventFilter(self)

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        for card, _dlg, _loop, _close_bd in self._stack:
            self._style_card(card)
        self.update()

    def is_active(self) -> bool:
        return bool(self._stack)

    def _style_card(self, card: QFrame) -> None:
        p = self._palette
        card.setStyleSheet(
            f"QFrame#ModalSheetCard {{ background-color: {p.BG}; border: 1.5px solid {p.BORDER_2}; border-radius: 16px; }}"
        )

    def _capture_blurred_backdrop(self) -> None:
        parent = self.parentWidget()
        if not isinstance(parent, QMainWindow):
            self._backdrop_pm = QPixmap()
            return
        cw = parent.centralWidget()
        if cw is None or cw.width() <= 16 or cw.height() <= 16:
            self._backdrop_pm = QPixmap()
            return
        raw = cw.grab()
        if raw.isNull():
            self._backdrop_pm = QPixmap()
            return
        w, h = raw.width(), raw.height()
        # Two fast smooth down/up passes give a lush Gaussian-like frosted blur without QGraphicsEffect hazards.
        s1 = raw.scaled(max(24, w // 5), max(24, h // 5), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        u1 = s1.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        s2 = u1.scaled(max(24, w // 4), max(24, h // 4), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        blurred = s2.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)

        out = QPixmap(self.size())
        out.fill(QColor(self._palette.BG))
        painter = QPainter(out)
        painter.drawPixmap(0, 0, blurred)
        scrim = QColor(8, 9, 12, 168) if self._palette.is_dark else QColor(20, 24, 34, 105)
        painter.fillRect(out.rect(), scrim)
        painter.end()
        self._backdrop_pm = out

    def _layout_card(self, card: QFrame, dlg: QDialog) -> None:
        pw, ph = max(200, self.width()), max(180, self.height())
        hint = dlg.sizeHint()
        cur = dlg.size()
        pref_w = max(hint.width(), cur.width() if cur.width() > 160 else 0)
        pref_h = max(hint.height(), cur.height() if cur.height() > 100 else 0)
        min_w = max(260, dlg.minimumWidth())
        min_h = max(140, dlg.minimumHeight())
        w = max(min(min_w, pw - 48), min(pref_w + 4, pw - 56))
        h = max(min(min_h, ph - 40), min(pref_h + 4, ph - 48))
        x = max(12, (pw - w) // 2)
        y = max(12, (ph - h) // 2)
        card.setGeometry(x, y, w, h)

    def _reposition_all(self) -> None:
        for card, dlg, _loop, _close_bd in self._stack:
            self._layout_card(card, dlg)
        self.update()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize and self.isVisible():
            self.setGeometry(watched.rect())
            self._capture_blurred_backdrop()
            self._reposition_all()
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape and self._stack:
            self._stack[-1][1].reject()
            event.accept()
            return
        super().keyPressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._stack:
            card, dlg, _loop, close_on_backdrop = self._stack[-1]
            if close_on_backdrop:
                pos = event.position().toPoint() if hasattr(event, "position") else QPoint(event.pos())
                if not card.geometry().contains(pos):
                    dlg.reject()
                    return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self._backdrop_pm.isNull():
            painter.drawPixmap(0, 0, self._backdrop_pm)
        else:
            painter.fillRect(
                self.rect(),
                QColor(8, 9, 12, 180) if self._palette.is_dark else QColor(20, 24, 34, 110),
            )

        # Concentric soft shadow behind the topmost modal sheet (safe with QTableView / QTreeView children)
        if self._stack:
            top_rect = QRectF(self._stack[-1][0].geometry())
            for pad, alpha in ((18, 22), (12, 34), (6, 48)):
                sp = QPainterPath()
                sp.addRoundedRect(top_rect.adjusted(-pad, -pad + 4, pad, pad + 6), 18.0 + pad * 0.4, 18.0 + pad * 0.4)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(0, 0, 0, alpha))
                painter.drawPath(sp)
        painter.end()

    def exec_dialog(self, dlg: QDialog, *, close_on_backdrop: bool = True) -> int:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
        if not self._stack:
            self._capture_blurred_backdrop()

        card = QFrame(self)
        card.setObjectName("ModalSheetCard")
        self._style_card(card)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(2, 2, 2, 2)
        cl.setSpacing(0)

        dlg.setWindowFlags(Qt.WindowType.Widget)
        dlg.setParent(card)
        dlg.setLayoutDirection(self.layoutDirection())
        cl.addWidget(dlg)

        for prev_card, _pd, _pl, _pc in self._stack:
            prev_card.setEnabled(False)

        loop = QEventLoop(self)
        entry = (card, dlg, loop, close_on_backdrop)
        self._stack.append(entry)

        def _on_done(_res: int) -> None:
            if loop.isRunning():
                loop.quit()

        dlg.finished.connect(_on_done)
        self._layout_card(card, dlg)
        self.setVisible(True)
        self.raise_()
        card.show()
        dlg.show()
        dlg.setFocus()
        self.update()

        loop.exec()
        result = int(dlg.result())

        if entry in self._stack:
            self._stack.remove(entry)
        dlg.setParent(None)
        card.hide()
        card.deleteLater()

        if self._stack:
            self._stack[-1][0].setEnabled(True)
            self._stack[-1][1].setFocus()
            self.update()
        else:
            self._backdrop_pm = QPixmap()
            self.setVisible(False)
        return result

    def close_all(self) -> None:
        while self._stack:
            _card, dlg, loop, _cb = self._stack[-1]
            dlg.reject()
            if loop.isRunning():
                loop.quit()

    def ask_confirm(
        self,
        title: str,
        message: str,
        *,
        confirm_text: str = "",
        cancel_text: str = "",
        danger: bool = False,
    ) -> bool:
        dlg = QDialog(self)
        dlg.resize(420, 180)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(12)

        lbl_t = QLabel(title, dlg)
        lbl_t.setStyleSheet("font-size: 16px; font-weight: 700;")
        lbl_m = QLabel(message, dlg)
        lbl_m.setProperty("role", "secondary")
        lbl_m.setWordWrap(True)
        lay.addWidget(lbl_t)
        lay.addWidget(lbl_m, 1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.addStretch(1)
        btn_cancel = QPushButton(esc_amp(cancel_text or t("cancel")), dlg)
        btn_cancel.clicked.connect(dlg.reject)
        btn_ok = QPushButton(esc_amp(confirm_text or t("done")), dlg)
        btn_ok.setProperty("variant", "danger" if danger else "primary")
        btn_ok.clicked.connect(dlg.accept)
        foot.addWidget(btn_cancel)
        foot.addWidget(btn_ok)
        lay.addLayout(foot)
        return self.exec_dialog(dlg) == int(QDialog.DialogCode.Accepted)

    def ask_text(self, title: str, label: str, *, initial: str = "") -> tuple[str, bool]:
        dlg = QDialog(self)
        dlg.resize(420, 185)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)

        lbl_t = QLabel(title, dlg)
        lbl_t.setStyleSheet("font-size: 16px; font-weight: 700;")
        lbl_sub = QLabel(label, dlg)
        lbl_sub.setProperty("role", "secondary")
        lbl_sub.setWordWrap(True)
        edit = QLineEdit(initial, dlg)
        edit.selectAll()
        edit.returnPressed.connect(dlg.accept)
        lay.addWidget(lbl_t)
        lay.addWidget(lbl_sub)
        lay.addWidget(edit)
        lay.addStretch(1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.addStretch(1)
        btn_cancel = QPushButton(esc_amp(t("cancel")), dlg)
        btn_cancel.clicked.connect(dlg.reject)
        btn_ok = QPushButton(esc_amp(t("done")), dlg)
        btn_ok.setProperty("variant", "primary")
        btn_ok.clicked.connect(dlg.accept)
        foot.addWidget(btn_cancel)
        foot.addWidget(btn_ok)
        lay.addLayout(foot)

        accepted = self.exec_dialog(dlg) == int(QDialog.DialogCode.Accepted)
        return edit.text().strip(), accepted
