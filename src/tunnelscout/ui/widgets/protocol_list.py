"""Protocol priority order cards with VelvetCheckBox, port summaries, and vector reorder buttons."""

from __future__ import annotations

import collections
from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from tunnelscout.constants import DEFAULT_PROTOCOLS, PROTO_NAMES
from tunnelscout.core.i18n import num, t
from tunnelscout.ui.icons import vector_icon
from tunnelscout.ui.theme import THEMES, ThemePalette
from tunnelscout.ui.widgets.controls import VelvetCheckBox


class ProtocolPriorityList(QWidget):
    """Reorderable protocol list emitting `changed` and `portsRequested(proto)`."""

    changed = Signal()
    portsRequested = Signal(str)

    def __init__(self, palette: ThemePalette | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette or THEMES["velvet"]
        self._order: list[str] = list(DEFAULT_PROTOCOLS.keys())
        self._enabled: dict[str, bool] = {p: True for p in self._order}
        self._ports: dict[str, dict[int, bool]] = {
            p: {int(port): True for port in ports} for p, ports in DEFAULT_PROTOCOLS.items()
        }
        self._locked = False
        self._yields: dict[str, tuple[int, int]] = {}
        self._row_widgets: dict[str, tuple[QFrame, VelvetCheckBox, QLabel, QPushButton, QPushButton, QPushButton]] = {}

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(6)
        self._rebuild_rows()

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        for proto, (_row, chk, lbl_y, _btn_p, btn_up, btn_dn) in self._row_widgets.items():
            chk.apply_palette(pal)
            btn_up.setIcon(vector_icon("arrow_up", pal.TEXT_2, 13))
            btn_dn.setIcon(vector_icon("arrow_down", pal.TEXT_2, 13))
            self._style_yield_label(lbl_y, *self._yields.get(proto, (0, 0)))

    def _style_yield_label(self, lbl: QLabel, ok: int, total: int) -> None:
        if total <= 0:
            lbl.setVisible(False)
            return
        p = self._palette
        pct = int(round((ok / total) * 100))
        if pct >= 35:
            bg, fg, bd = p.GOOD_SOFT, p.GOOD_TEXT, p.GOOD_LINE
        elif pct >= 10:
            bg, fg, bd = p.WARN_SOFT, p.WARN_TEXT, p.WARN
        else:
            bg, fg, bd = p.BAD_SOFT, p.BAD_TEXT, p.BAD_LINE
        lbl.setText(f"{num(pct)}% ({ok}/{total})")
        lbl.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
            f"border-radius: 7px; padding: 0px 4px; font-size: 10.5px; font-weight: 600;"
        )
        lbl.setVisible(True)

    def update_yields(self, rows: list[dict[str, Any]]) -> list[str]:
        """Update inline per-protocol yield badges and return names of protocols with 0 wins (n>=2)."""
        stats: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
        for r in rows:
            proto = str(r.get("proto") or "").lower()
            if not proto:
                continue
            stats[proto][1] += 1
            if r.get("status") == "SUCCESS":
                stats[proto][0] += 1
        self._yields = {k: (v[0], v[1]) for k, v in stats.items()}
        dead_names: list[str] = []
        for proto, (_row, _chk, lbl_y, _btn_p, _btn_up, _btn_dn) in self._row_widgets.items():
            ok, total = self._yields.get(proto, (0, 0))
            self._style_yield_label(lbl_y, ok, total)
            if ok == 0 and total >= 2:
                dead_names.append(PROTO_NAMES.get(proto, proto))
        return dead_names

    def load_state(self, priority_order: list[str], protocols_cfg: dict[str, Any]) -> None:
        order = [p for p in (priority_order or []) if p in DEFAULT_PROTOCOLS]
        for p in DEFAULT_PROTOCOLS:
            if p not in order:
                order.append(p)
        self._order = order
        for p, default_ports in DEFAULT_PROTOCOLS.items():
            cfg = (protocols_cfg or {}).get(p) or {}
            self._enabled[p] = bool(cfg.get("enabled", True))
            pmap = cfg.get("ports") if isinstance(cfg.get("ports"), dict) else {}
            self._ports[p] = {int(port): bool(pmap.get(str(port), True)) for port in default_ports}
        self._rebuild_rows()

    def export_state(self) -> tuple[list[str], dict[str, Any]]:
        cfg: dict[str, Any] = {}
        for p in self._order:
            cfg[p] = {
                "enabled": bool(self._enabled.get(p, True)),
                "ports": {str(port): bool(on) for port, on in self._ports.get(p, {}).items()},
            }
        return list(self._order), cfg

    def work_plan(self) -> dict[str, list[int]]:
        plan: dict[str, list[int]] = {}
        for p in self._order:
            if not self._enabled.get(p, True):
                continue
            ports = [port for port, on in self._ports.get(p, {}).items() if on]
            if ports:
                plan[p] = ports
        return plan

    def set_ports_for(self, proto: str, port_states: dict[int, bool]) -> None:
        if proto in self._ports:
            self._ports[proto] = {int(k): bool(v) for k, v in port_states.items()}
            self._update_port_button(proto)
            self.changed.emit()

    def ports_for(self, proto: str) -> dict[int, bool]:
        return dict(self._ports.get(proto, {}))

    def apply_advisory_order(self, pairs: list[tuple[str, int]]) -> None:
        if not pairs:
            return
        seen_p: list[str] = []
        by_p: dict[str, set[int]] = {}
        for proto, port in pairs:
            if proto in DEFAULT_PROTOCOLS:
                if proto not in seen_p:
                    seen_p.append(proto)
                by_p.setdefault(proto, set()).add(int(port))
        if not seen_p:
            return
        self._order = seen_p + [p for p in self._order if p not in seen_p]
        for p in seen_p:
            self._enabled[p] = True
            advised_ports = by_p.get(p, set())
            if advised_ports and p in self._ports:
                self._ports[p] = {port: (port in advised_ports) for port in self._ports[p]}
        self._rebuild_rows()
        self.changed.emit()

    def apply_narrowed_plan(
        self,
        new_order: list[str],
        enabled_protos: dict[str, bool],
        enabled_ports: dict[str, dict[int, bool]],
    ) -> None:
        self._order = [p for p in new_order if p in DEFAULT_PROTOCOLS]
        for p in DEFAULT_PROTOCOLS:
            if p not in self._order:
                self._order.append(p)
        self._enabled.update(enabled_protos)
        for p, pmap in enabled_ports.items():
            if p in self._ports:
                self._ports[p].update(pmap)
        self._rebuild_rows()
        self.changed.emit()

    def set_locked(self, locked: bool) -> None:
        self._locked = bool(locked)
        for idx, proto in enumerate(self._order):
            entry = self._row_widgets.get(proto)
            if not entry:
                continue
            _row, chk, _lbl_y, btn_ports, btn_up, btn_dn = entry
            chk.setEnabled(not self._locked)
            btn_ports.setEnabled(not self._locked)
            btn_up.setEnabled(not self._locked and idx > 0)
            btn_dn.setEnabled(not self._locked and idx < len(self._order) - 1)

    def retranslate(self) -> None:
        for p in self._order:
            self._update_port_button(p)

    def _rebuild_rows(self) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._row_widgets.clear()

        p = self._palette
        for idx, proto in enumerate(self._order):
            row = QFrame(self)
            row.setObjectName("ScopeBox")
            row.setMinimumHeight(40)
            hl = QHBoxLayout(row)
            hl.setContentsMargins(12, 4, 10, 4)
            hl.setSpacing(8)

            chk = VelvetCheckBox(PROTO_NAMES.get(proto, proto), p, row)
            chk.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            chk.setChecked(self._enabled.get(proto, True))
            chk.setAccessibleName(PROTO_NAMES.get(proto, proto))
            chk.toggled.connect(lambda on, pr=proto: self._on_toggle(pr, on))

            lbl_yield = QLabel("", row)
            lbl_yield.setFixedSize(96, 24)
            lbl_yield.setProperty("mono", "true")
            lbl_yield.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._style_yield_label(lbl_yield, *self._yields.get(proto, (0, 0)))

            btn_ports = QPushButton(row)
            btn_ports.setFixedSize(72, 26)
            btn_ports.setProperty("mono", "true")
            btn_ports.setToolTip(t("ports_tip"))
            btn_ports.setStyleSheet("padding: 2px 6px; font-size: 11.5px;")
            btn_ports.clicked.connect(lambda _=False, pr=proto: self.portsRequested.emit(pr))

            btn_up = QPushButton("", row)
            btn_up.setFixedSize(26, 26)
            btn_up.setProperty("variant", "ghost")
            btn_up.setStyleSheet("padding: 0px;")
            btn_up.setIcon(vector_icon("arrow_up", p.TEXT_2, 13))
            btn_up.setIconSize(QSize(13, 13))
            btn_up.setEnabled(not self._locked and idx > 0)
            btn_up.clicked.connect(lambda _=False, pr=proto: self.move(pr, -1))

            btn_dn = QPushButton("", row)
            btn_dn.setFixedSize(26, 26)
            btn_dn.setProperty("variant", "ghost")
            btn_dn.setStyleSheet("padding: 0px;")
            btn_dn.setIcon(vector_icon("arrow_down", p.TEXT_2, 13))
            btn_dn.setIconSize(QSize(13, 13))
            btn_dn.setEnabled(not self._locked and idx < len(self._order) - 1)
            btn_dn.clicked.connect(lambda _=False, pr=proto: self.move(pr, 1))

            hl.addWidget(chk, 1)
            hl.addWidget(lbl_yield, 0)
            hl.addWidget(btn_ports, 0)
            hl.addWidget(btn_up, 0)
            hl.addWidget(btn_dn, 0)
            self._layout.addWidget(row)
            self._row_widgets[proto] = (row, chk, lbl_yield, btn_ports, btn_up, btn_dn)
            self._update_port_button(proto)

        self.set_locked(self._locked)

    def _update_port_button(self, proto: str) -> None:
        entry = self._row_widgets.get(proto)
        if not entry:
            return
        btn = entry[3]
        pmap = self._ports.get(proto, {})
        total = len(pmap)
        active = [str(port) for port, on in pmap.items() if on]
        n = len(active)
        if n == 0:
            btn.setText(t("ports_none"))
        elif n <= 2:
            btn.setText(", ".join(active))
        elif n == total and total > 2:
            btn.setText(t("ports_all", n=total))
        else:
            btn.setText(t("ports_some", a=n, b=total))

    def _on_toggle(self, proto: str, on: bool) -> None:
        self._enabled[proto] = bool(on)
        self.changed.emit()

    def move(self, proto: str, delta: int) -> None:
        if proto not in self._order:
            return
        idx = self._order.index(proto)
        nxt = idx + delta
        if not (0 <= nxt < len(self._order)):
            return
        self._order[idx], self._order[nxt] = self._order[nxt], self._order[idx]
        self._rebuild_rows()
        self.changed.emit()
