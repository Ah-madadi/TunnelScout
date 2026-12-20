"""Per-protocol port VelvetCheckBox selector dialog."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from tunnelscout.constants import PROTO_NAMES
from tunnelscout.core.i18n import t
from tunnelscout.ui.theme import THEMES, ThemePalette
from tunnelscout.ui.widgets.controls import VelvetCheckBox, esc_amp


class PortSelectorDialog(QDialog):
    def __init__(
        self,
        parent: QWidget,
        proto: str,
        port_states: dict[int, bool],
        palette: ThemePalette | None = None,
    ) -> None:
        super().__init__(parent)
        self._proto = proto
        self._palette = palette or THEMES["velvet"]
        title = t("ports_title", p=PROTO_NAMES.get(proto, proto))
        self.setWindowTitle(title)
        self.setMinimumWidth(360)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 16)
        root.setSpacing(12)

        head = QLabel(title, self)
        head.setStyleSheet("font-size: 16px; font-weight: 700;")
        root.addWidget(head)

        lbl = QLabel(t("ports_hint"), self)
        lbl.setProperty("role", "muted")
        lbl.setWordWrap(True)
        root.addWidget(lbl)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        self._checks: dict[int, VelvetCheckBox] = {}
        for idx, (port, checked) in enumerate(sorted(port_states.items())):
            chk = VelvetCheckBox(str(port), palette=self._palette, parent=self)
            chk.setChecked(bool(checked))
            grid.addWidget(chk, idx // 3, idx % 3)
            self._checks[int(port)] = chk
        root.addLayout(grid)

        quick = QHBoxLayout()
        btn_all = QPushButton(esc_amp(t("select_all")), self)
        btn_all.setProperty("variant", "ghost")
        btn_all.clicked.connect(lambda: [c.setChecked(True) for c in self._checks.values()])
        btn_none = QPushButton(esc_amp(t("select_none")), self)
        btn_none.setProperty("variant", "ghost")
        btn_none.clicked.connect(lambda: [c.setChecked(False) for c in self._checks.values()])
        quick.addWidget(btn_all)
        quick.addWidget(btn_none)
        quick.addStretch(1)
        root.addLayout(quick)

        foot = QHBoxLayout()
        btn_cancel = QPushButton(esc_amp(t("cancel")), self)
        btn_cancel.clicked.connect(self.reject)
        btn_done = QPushButton(esc_amp(t("done")), self)
        btn_done.setProperty("variant", "primary")
        btn_done.clicked.connect(self.accept)
        foot.addStretch(1)
        foot.addWidget(btn_cancel)
        foot.addWidget(btn_done)
        root.addLayout(foot)

    def result_ports(self) -> dict[int, bool]:
        return {port: chk.isChecked() for port, chk in self._checks.items()}
