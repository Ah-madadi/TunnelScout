"""Dialog for viewing and renaming zero-permission detected physical networks."""

from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from tunnelscout.core.i18n import t


class NetworkManagerDialog(QDialog):
    def __init__(
        self,
        parent: QWidget,
        networks: list[dict[str, str]],
        current_fp: str,
        on_rename: Callable[[str, str], None],
        on_redetect: Callable[[], list[dict[str, str]]],
        ask_text_fn: Callable[[str, str, str], tuple[str, bool]] | None = None,
    ) -> None:
        super().__init__(parent)
        self._networks = list(networks)
        self._current_fp = current_fp
        self._on_rename = on_rename
        self._on_redetect = on_redetect
        self._ask_text_fn = ask_text_fn

        self.setWindowTitle(t("net_manage_title"))
        self.resize(640, 400)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 16)
        root.setSpacing(10)

        lbl = QLabel(t("net_manage_hint"), self)
        lbl.setProperty("role", "muted")
        lbl.setWordWrap(True)
        root.addWidget(lbl)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels([t("net_label_col"), t("net_isp_col"), t("net_iface_col")])
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 180)
        self.table.setColumnWidth(1, 180)
        root.addWidget(self.table, 1)

        foot = QHBoxLayout()
        btn_rename = QPushButton(t("net_rename_btn"), self)
        btn_rename.clicked.connect(self._rename_selected)
        btn_refresh = QPushButton(t("net_refresh_btn"), self)
        btn_refresh.setProperty("variant", "ghost")
        btn_refresh.clicked.connect(self._redetect)
        btn_close = QPushButton(t("close"), self)
        btn_close.setProperty("variant", "primary")
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_rename)
        foot.addWidget(btn_refresh)
        foot.addStretch(1)
        foot.addWidget(btn_close)
        root.addLayout(foot)

        self._populate()

    def _populate(self) -> None:
        self.table.setRowCount(len(self._networks))
        for r, net in enumerate(self._networks):
            fp = net["net_fp"]
            mark = "● " if fp == self._current_fp else ""
            lbl_item = QTableWidgetItem(f"{mark}{net.get('label') or t('net_unknown')}")
            isp_parts = [x for x in (net.get("isp"), net.get("country")) if x]
            isp_item = QTableWidgetItem(" · ".join(isp_parts) or "—")
            iface_item = QTableWidgetItem(f"{net.get('iface_hint') or ''} ({fp})")
            self.table.setItem(r, 0, lbl_item)
            self.table.setItem(r, 1, isp_item)
            self.table.setItem(r, 2, iface_item)

    def _rename_selected(self) -> None:
        row = self.table.currentRow()
        if not (0 <= row < len(self._networks)):
            return
        net = self._networks[row]
        if self._ask_text_fn is not None:
            text, ok = self._ask_text_fn(t("net_rename_btn"), t("net_label_col"), net.get("label", ""))
        else:
            text, ok = QInputDialog.getText(self, t("net_rename_btn"), t("net_label_col"), text=net.get("label", ""))
        if ok:
            self._on_rename(net["net_fp"], text.strip())
            net["label"] = text.strip()
            self._populate()

    def _redetect(self) -> None:
        self._networks = self._on_redetect()
        self._populate()
