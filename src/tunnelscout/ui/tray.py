"""Cross-platform native system tray controller using Qt6 QSystemTrayIcon."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QWidget

from tunnelscout.core.i18n import t


class TrayManager(QObject):
    """Cross-platform system tray icon & context menu (Windows, Linux, macOS)."""

    def __init__(
        self,
        parent: QWidget,
        icon: QIcon,
        on_show: Callable[[], None],
        on_quick_find: Callable[[], None],
        on_disconnect: Callable[[], None],
        on_exit: Callable[[], None],
        on_update: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._tray = QSystemTrayIcon(icon, parent)
        self._menu = QMenu(parent)
        self._update_tag: str | None = None
        self._update_ready = False

        self._act_update = QAction(self._menu)
        self._act_show = QAction(self._menu)
        self._act_quick = QAction(self._menu)
        self._act_disc = QAction(self._menu)
        self._act_exit = QAction(self._menu)

        self._act_update.triggered.connect(on_update or on_show)
        self._act_show.triggered.connect(on_show)
        self._act_quick.triggered.connect(on_quick_find)
        self._act_disc.triggered.connect(on_disconnect)
        self._act_exit.triggered.connect(on_exit)

        self._menu.addAction(self._act_update)
        self._sep_update = self._menu.addSeparator()
        self._act_update.setVisible(False)
        self._sep_update.setVisible(False)

        self._menu.addAction(self._act_show)
        self._menu.addAction(self._act_quick)
        self._menu.addAction(self._act_disc)
        self._menu.addSeparator()
        self._menu.addAction(self._act_exit)

        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)
        self._tray.messageClicked.connect(self._on_message_clicked)
        self.retranslate()

    @staticmethod
    def is_supported() -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._act_show.trigger()

    def _on_message_clicked(self) -> None:
        if self._update_tag:
            self._act_update.trigger()
        else:
            self._act_show.trigger()

    def _refresh_update_action_text(self) -> None:
        if not self._update_tag:
            self._act_update.setText("")
            return
        key = "update_capsule_ready" if self._update_ready else "update_pill_version"
        self._act_update.setText(t(key, v=self._update_tag))

    def set_update_state(self, tag: str | None, *, ready: bool = False) -> None:
        clean = str(tag or "").strip() or None
        self._update_tag = clean
        self._update_ready = bool(ready and clean)
        visible = bool(clean)
        self._act_update.setVisible(visible)
        self._sep_update.setVisible(visible)
        self._refresh_update_action_text()

    def notify(self, title: str, message: str, ms: int = 7000) -> bool:
        if self._tray.isVisible() and QSystemTrayIcon.supportsMessages():
            self._tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, ms)
            return True
        return False

    def retranslate(self) -> None:
        self._refresh_update_action_text()
        self._act_show.setText(t("tray_show"))
        self._act_quick.setText(t("tray_quick_find"))
        self._act_disc.setText(t("tray_disconnect"))
        self._act_exit.setText(t("tray_exit"))

    def set_visible(self, visible: bool) -> None:
        if visible and self.is_supported():
            self._tray.show()
        else:
            self._tray.hide()

    def update_tooltip(self, text: str) -> None:
        self._tray.setToolTip((text or "TunnelScout")[:120])

    def stop(self) -> None:
        self._tray.hide()
