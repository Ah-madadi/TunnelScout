"""Model and proxy for the ★ Starred tab with live search and missing-last sorting."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor

from tunnelscout.core.diagnostics import smart_rank_starred
from tunnelscout.core.i18n import ltr, num, t
from tunnelscout.ui.models.results_model import (
    ROLE_DOT_COLOR,
    ROLE_HAS_VALUE,
    ROLE_ROW_DICT,
    ROLE_SORT_KEY,
    apply_multi_sort,
    cycle_multi_sort,
    dot_color_for_row,
    format_tested_display,
    status_label,
)
from tunnelscout.ui.resources import mono_font, small_flag_icon
from tunnelscout.ui.theme import ThemePalette

STARRED_COL_KEYS = ("location", "country", "route", "result", "ping", "loss", "speed", "tested")


class StarredTableModel(QAbstractTableModel):
    def __init__(
        self,
        palette: ThemePalette,
        assets_dir: Path | None = None,
        country_codes: dict[str, str] | None = None,
    ) -> None:
        super().__init__()
        self._palette = palette
        self._assets_dir = assets_dir
        self._country_codes = country_codes or {}
        self._raw_rows: list[dict[str, Any]] = []
        self._base_rows: list[dict[str, Any]] = []
        self._rows: list[dict[str, Any]] = []
        self._sort_specs: list[tuple[str, bool]] = []

    def sort_specs(self) -> list[tuple[str, bool]]:
        return list(self._sort_specs)

    def cycle_sort_column(self, col_idx: int, shift: bool = False) -> list[tuple[str, bool]]:
        if 0 <= col_idx < len(STARRED_COL_KEYS):
            self._sort_specs = cycle_multi_sort(self._sort_specs, STARRED_COL_KEYS[col_idx], shift=shift)
            self._apply_sort_only()
        return list(self._sort_specs)

    def reset_sort(self) -> None:
        if self._sort_specs:
            self._sort_specs.clear()
            self._apply_sort_only()

    def _apply_sort_only(self) -> None:
        ordered = (
            apply_multi_sort(self._base_rows, self._sort_specs, self._has_sort_value, self._sort_value)
            if self._sort_specs
            else list(self._base_rows)
        )
        if len(ordered) == len(self._rows):
            self._rows = ordered
            if self._rows:
                self.dataChanged.emit(self.index(0, 0), self.index(len(self._rows) - 1, self.columnCount() - 1))
        else:
            self.beginResetModel()
            self._rows = ordered
            self.endResetModel()

    @staticmethod
    def _has_sort_value(col: str, r: dict[str, Any]) -> bool:
        if col == "ping":
            return r.get("ping") is not None
        if col == "loss":
            return r.get("loss") is not None
        if col == "speed":
            return r.get("speed_mbps") is not None
        if col == "tested":
            return bool(r.get("tested_at"))
        return True

    @staticmethod
    def _sort_value(col: str, r: dict[str, Any]) -> Any:
        if col == "location":
            return (str(r.get("city", "")).lower(), str(r.get("node", "")).lower())
        if col == "country":
            return str(r.get("country", "")).lower()
        if col == "route":
            return (str(r.get("proto", "")).lower(), int(r.get("port") or 0))
        if col == "result":
            return str(r.get("status") or "")
        if col == "ping":
            return float(r.get("ping") or 0.0)
        if col == "loss":
            return float(r.get("loss") or 0.0)
        if col == "speed":
            return float(r.get("speed_mbps") or 0.0)
        if col == "tested":
            return str(r.get("tested_at") or "")
        return ""

    def _rebuild_projection(self) -> None:
        self.beginResetModel()
        ordered = smart_rank_starred([dict(r) for r in self._raw_rows])
        self._base_rows = list(ordered)
        if self._sort_specs:
            ordered = apply_multi_sort(self._base_rows, self._sort_specs, self._has_sort_value, self._sort_value)
        self._rows = ordered
        self.endResetModel()

    def set_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        if self._rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._rows) - 1, self.columnCount() - 1))

    def set_country_codes(self, mapping: dict[str, str]) -> None:
        self._country_codes = dict(mapping)

    def set_rows(self, rows: list[dict[str, Any]]) -> None:
        self._raw_rows = [dict(r) for r in rows]
        self._rebuild_projection()

    def row_at(self, idx: int) -> dict[str, Any] | None:
        return self._rows[idx] if 0 <= idx < len(self._rows) else None

    def refresh_translations(self) -> None:
        self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, self.columnCount() - 1)
        if self._rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._rows) - 1, self.columnCount() - 1))

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(STARRED_COL_KEYS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if orientation != Qt.Orientation.Horizontal or role != Qt.ItemDataRole.DisplayRole:
            return None
        key = STARRED_COL_KEYS[section]
        titles = {
            "location": t("col_location"),
            "country": t("col_country"),
            "route": t("col_route"),
            "result": t("col_result"),
            "ping": t("col_ping"),
            "loss": t("col_loss"),
            "speed": t("col_speed"),
            "tested": t("col_tested"),
        }
        return titles.get(key, key)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        r = self._rows[index.row()]
        col = STARRED_COL_KEYS[index.column()]

        if role == ROLE_ROW_DICT:
            return r
        if role == ROLE_DOT_COLOR:
            return dot_color_for_row(r, self._palette, best_mode=False) if col == "location" else None
        if role == ROLE_HAS_VALUE:
            if col == "ping":
                return r.get("ping") is not None
            if col == "loss":
                return r.get("loss") is not None
            if col == "speed":
                return r.get("speed_mbps") is not None
            if col == "tested":
                return bool(r.get("tested_at"))
            return True
        if role == ROLE_SORT_KEY:
            if col == "location":
                return (str(r.get("city", "")).lower(), str(r.get("node", "")).lower())
            if col == "country":
                return str(r.get("country", "")).lower()
            if col == "route":
                return (str(r.get("proto", "")).lower(), int(r.get("port") or 0))
            if col == "result":
                return str(r.get("status") or "")
            if col == "ping":
                return float(r.get("ping") or 0.0)
            if col == "loss":
                return float(r.get("loss") or 0.0)
            if col == "speed":
                return float(r.get("speed_mbps") or 0.0)
            if col == "tested":
                return str(r.get("tested_at") or "")
            return ""

        if role == Qt.ItemDataRole.DecorationRole and col == "country" and self._assets_dir is not None:
            cc = self._country_codes.get(r.get("country", ""), "")
            if cc:
                return small_flag_icon(self._assets_dir, cc)

        if role == Qt.ItemDataRole.FontRole and col in ("route", "ping", "loss", "speed"):
            return mono_font(9, bold=(col in ("ping", "speed") and r.get("status") == "SUCCESS"))

        if role == Qt.ItemDataRole.ForegroundRole:
            st = r.get("status")
            if st and st != "SUCCESS":
                return QColor(self._palette.MUTED)
            return QColor(self._palette.TEXT)

        if role == Qt.ItemDataRole.TextAlignmentRole and col in ("ping", "loss", "speed"):
            return int(Qt.AlignmentFlag.AlignCenter)

        if role == Qt.ItemDataRole.DisplayRole:
            if col == "location":
                city = r.get("city", "")
                node = r.get("node", "")
                return ltr(f"{city} — {node}" if node else city)
            if col == "country":
                return ltr(r.get("country", ""))
            if col == "route":
                proto = r.get("proto") or ""
                port = r.get("port") or 0
                return ltr(f"{proto}:{port}") if proto and port else t("route_auto")
            if col == "result":
                st = r.get("status") or ""
                return status_label(st, str(r.get("reason") or "")) if st else "—"
            if col == "ping":
                return ltr(f"{num(round(float(r['ping'])))} {t('ms')}") if r.get("ping") is not None else "—"
            if col == "loss":
                return f"{round(float(r['loss']))}%" if r.get("loss") is not None else "—"
            if col == "speed":
                return f"{float(r['speed_mbps']):.1f} {t('mbps')}" if r.get("speed_mbps") is not None else "—"
            if col == "tested":
                return format_tested_display(str(r.get("tested_at") or ""))
        return None


class StarredFilterProxyModel(QSortFilterProxyModel):
    def __init__(self) -> None:
        super().__init__()
        self._query = ""
        self._sort_col = -1
        self._sort_order = Qt.SortOrder.AscendingOrder

    def set_search_query(self, text: str) -> None:
        self._query = (text or "").strip().lower()
        self.invalidateFilter()

    def sort_column(self) -> int:
        src = self.sourceModel()
        if isinstance(src, StarredTableModel):
            specs = src.sort_specs()
            if specs and specs[0][0] in STARRED_COL_KEYS:
                return STARRED_COL_KEYS.index(specs[0][0])
            return -1
        return self._sort_col

    def sort_specs(self) -> list[tuple[str, bool]]:
        src = self.sourceModel()
        if isinstance(src, StarredTableModel):
            return src.sort_specs()
        return []

    def has_active_filter(self) -> bool:
        return bool(self._query)

    def reset_sort(self) -> None:
        self._sort_col = -1
        self._sort_order = Qt.SortOrder.AscendingOrder
        src = self.sourceModel()
        if isinstance(src, StarredTableModel):
            src.reset_sort()
            if self.has_active_filter():
                self.invalidateFilter()

    def cycle_sort(self, column: int, shift: bool = False) -> tuple[int, Qt.SortOrder]:
        src = self.sourceModel()
        if isinstance(src, StarredTableModel):
            specs = src.cycle_sort_column(column, shift=shift)
            if self.has_active_filter():
                self.invalidateFilter()
            if not specs:
                self._sort_col = -1
                self._sort_order = Qt.SortOrder.AscendingOrder
                return -1, Qt.SortOrder.AscendingOrder
            first_key, first_desc = specs[0]
            self._sort_col = STARRED_COL_KEYS.index(first_key)
            self._sort_order = Qt.SortOrder.DescendingOrder if first_desc else Qt.SortOrder.AscendingOrder
            return self._sort_col, self._sort_order
        col_key = STARRED_COL_KEYS[column]
        default_desc = col_key == "speed"
        if self._sort_col != column:
            self._sort_col = column
            self._sort_order = Qt.SortOrder.DescendingOrder if default_desc else Qt.SortOrder.AscendingOrder
        else:
            first_order = Qt.SortOrder.DescendingOrder if default_desc else Qt.SortOrder.AscendingOrder
            if self._sort_order == first_order:
                self._sort_order = (
                    Qt.SortOrder.AscendingOrder
                    if first_order == Qt.SortOrder.DescendingOrder
                    else Qt.SortOrder.DescendingOrder
                )
            else:
                self._sort_col = -1
                self._sort_order = Qt.SortOrder.AscendingOrder
        self.sort(self._sort_col, self._sort_order)
        return self._sort_col, self._sort_order

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model = self.sourceModel()
        if model is None or not self._query:
            return True
        idx = model.index(source_row, 0, source_parent)
        r = model.data(idx, ROLE_ROW_DICT)
        if not isinstance(r, dict):
            return True
        proto = r.get("proto") or ""
        port = r.get("port") or ""
        route_txt = f"{proto}:{port}" if proto and port else ""
        st = r.get("status") or ""
        haystack = " ".join(
            str(x or "")
            for x in (
                r.get("city"),
                r.get("node"),
                r.get("country"),
                route_txt,
                st,
                status_label(st, str(r.get("reason") or "")) if st else "",
            )
        ).lower()
        return self._query in haystack

    def lessThan(self, source_left: QModelIndex, source_right: QModelIndex) -> bool:
        model = self.sourceModel()
        if model is None:
            return super().lessThan(source_left, source_right)
        has_l = bool(model.data(source_left, ROLE_HAS_VALUE))
        has_r = bool(model.data(source_right, ROLE_HAS_VALUE))
        if has_l != has_r:
            if self.sortOrder() == Qt.SortOrder.AscendingOrder:
                return has_l and not has_r
            return not has_l and has_r
        val_l = model.data(source_left, ROLE_SORT_KEY)
        val_r = model.data(source_right, ROLE_SORT_KEY)
        try:
            return val_l < val_r
        except TypeError:
            return str(val_l) < str(val_r)
