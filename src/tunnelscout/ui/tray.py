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
    ) -> None:
        super().__init__(parent)
        self._tray = QSystemTrayIcon(icon, parent)
        self._menu = QMenu(parent)

        self._act_show = QAction(self._menu)
        self._act_quick = QAction(self._menu)
        self._act_disc = QAction(self._menu)
        self._act_exit = QAction(self._menu)

        self._act_show.triggered.connect(on_show)
        self._act_quick.triggered.connect(on_quick_find)
        self._act_disc.triggered.connect(on_disconnect)
        self._act_exit.triggered.connect(on_exit)

        self._menu.addAction(self._act_show)
        self._menu.addAction(self._act_quick)
        self._menu.addAction(self._act_disc)
        self._menu.addSeparator()
        self._menu.addAction(self._act_exit)

        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)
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

    def retranslate(self) -> None:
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
