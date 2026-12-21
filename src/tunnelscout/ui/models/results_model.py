"""High-performance QAbstractTableModel and missing-last QSortFilterProxyModel for Results & Best routes."""

from __future__ import annotations

import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor

from tunnelscout.core.diagnostics import route_health, route_rank_key, smart_rank_results
from tunnelscout.core.i18n import ltr, num, t
from tunnelscout.ui.resources import mono_font, small_flag_icon
from tunnelscout.ui.theme import ThemePalette

ROLE_ROW_DICT = Qt.ItemDataRole.UserRole + 1
ROLE_DOT_COLOR = Qt.ItemDataRole.UserRole + 2
ROLE_SORT_KEY = Qt.ItemDataRole.UserRole + 3
ROLE_HAS_VALUE = Qt.ItemDataRole.UserRole + 4
ROLE_IS_STARRED = Qt.ItemDataRole.UserRole + 5
ROLE_STAR_COLOR = Qt.ItemDataRole.UserRole + 6

COL_KEYS = ("location", "country", "route", "result", "connect", "ping", "loss", "speed", "tested")


def cycle_multi_sort(specs: list[tuple[str, bool]], col_key: str, shift: bool = False) -> list[tuple[str, bool]]:
    """Update ordered `(col_key, desc)` sort specs.

    Plain click replaces with a 3-state single-column cycle (`Speed` opens desc, others asc, 3rd click resets).
    Shift+Click appends a tie-breaker or toggles/removes an existing tie-breaker cleanly.
    """
    cur = list(specs or ())
    default_desc = col_key == "speed"
    if not shift:
        if len(cur) > 1 or not cur or cur[0][0] != col_key:
            return [(col_key, default_desc)]
        if cur[0][1] == default_desc:
            return [(col_key, not default_desc)]
        return []
    for idx, (k, desc) in enumerate(cur):
        if k == col_key:
            if desc == default_desc:
                cur[idx] = (k, not default_desc)
            else:
                cur.pop(idx)
            return cur
    cur.append((col_key, default_desc))
    return cur


def apply_multi_sort(
    rows: list[dict[str, Any]],
    specs: list[tuple[str, bool]],
    has_val_fn,
    key_fn,
) -> list[dict[str, Any]]:
    """Apply stable multi-column Python Timsort keeping missing values strictly at the bottom."""
    out = list(rows)
    for col, desc in reversed(specs):
        present = [r for r in out if has_val_fn(col, r)]
        missing = [r for r in out if not has_val_fn(col, r)]
        present.sort(key=lambda r, c=col: key_fn(c, r), reverse=desc)
        out = present + missing
    return out


def format_tested_display(ts: str) -> str:
    if not ts:
        return t("never_tested")
    text = str(ts).strip()
    if len(text) >= 16 and text[4] == "-" and text[7] == "-":
        today = datetime.date.today().strftime("%Y-%m-%d")
        hm = text[11:16]
        if text[:10] == today:
            return t("today_at", hm=hm)
        return f"{text[5:10]} {hm}"
    return text


def status_label(status: str, reason: str = "") -> str:
    base = t(f"status_{status}") if f"status_{status}" in ("status_SUCCESS", "status_FAILURE", "status_INVALID_LOC", "status_DROPPED", "status_CLI_STUCK") else status
    if reason:
        rkey = f"reason_{reason}"
        try:
            rtxt = t(rkey)
            if rtxt and rtxt.lower() != base.lower():
                return f"{base} · {rtxt}"
        except KeyError:
            pass
    return base


def dot_color_for_row(row: dict[str, Any], pal: ThemePalette, best_mode: bool = False) -> QColor:
    status = row.get("status", "")
    if status == "SUCCESS":
        loss = row.get("loss")
        ping = row.get("ping")
        spd = row.get("speed_mbps")
        health = route_health(loss)
        if health > 1 or (spd is not None and spd < 0.5):
            return QColor(pal.BAD_DOT)
        if health == 1:
            return QColor(pal.WARN_DOT)
        if best_mode:
            if spd is not None and spd >= 1.0 and (ping is None or ping < 450):
                return QColor(pal.GOOD)
            if ping is not None and ping < 250:
                return QColor(pal.GOOD)
            return QColor(pal.WARN_DOT)
        if ping is not None and ping >= 450:
            return QColor(pal.WARN_DOT)
        return QColor(pal.GOOD)
    if status in ("FAILURE", "DROPPED", "CLI_STUCK"):
        return QColor(pal.BAD_DOT)
    return QColor(pal.DIM)


class ResultsTableModel(QAbstractTableModel):
    """O(1)-indexed table model holding test results across all or single physical networks."""

    def __init__(
        self,
        palette: ThemePalette,
        assets_dir: Path | None = None,
        country_codes: dict[str, str] | None = None,
        best_mode: bool = False,
    ) -> None:
        super().__init__()
        self._palette = palette
        self._assets_dir = assets_dir
        self._country_codes = country_codes or {}
        self._best_mode = best_mode
        self._show_speed = True
        self._all_rows: list[dict[str, Any]] = []
        self._base_rows: list[dict[str, Any]] = []
        self._rows: list[dict[str, Any]] = []
        self._net_index: dict[tuple[str, str, str, str, int, str], int] = {}
        self._network_scope: str = "all"
        self._best_per_country: bool = False
        self._starred_keys: set[tuple[str, str, str, str, int]] = set()
        self._sort_specs: list[tuple[str, bool]] = []

    def sort_specs(self) -> list[tuple[str, bool]]:
        return list(self._sort_specs)

    def cycle_sort_column(self, col_idx: int, shift: bool = False) -> list[tuple[str, bool]]:
        if 0 <= col_idx < len(COL_KEYS):
            self._sort_specs = cycle_multi_sort(self._sort_specs, COL_KEYS[col_idx], shift=shift)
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

    def set_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        if self._rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._rows) - 1, self.columnCount() - 1))

    def set_country_codes(self, mapping: dict[str, str]) -> None:
        self._country_codes = dict(mapping)

    def set_show_speed(self, visible: bool) -> None:
        self._show_speed = bool(visible)

    def set_starred_keys(self, keys: set[tuple[str, str, str, str, int]]) -> None:
        self._starred_keys = set(keys)
        if self._rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._rows) - 1, 0))

    def set_network_scope(self, scope: str) -> None:
        self._network_scope = scope or "all"
        self._rebuild_projection()

    def set_best_per_country(self, enabled: bool) -> None:
        self._best_per_country = bool(enabled)
        if self._best_mode:
            self._rebuild_projection()

    def load_rows(self, rows: list[dict[str, Any]]) -> None:
        self._all_rows = [dict(r) for r in rows]
        self._net_index.clear()
        for idx, r in enumerate(self._all_rows):
            self._net_index[self._full_key(r)] = idx
        self._rebuild_projection()

    def upsert_row(self, row: dict[str, Any]) -> None:
        r = dict(row)
        fk = self._full_key(r)
        if fk in self._net_index:
            self._all_rows[self._net_index[fk]] = r
        else:
            self._net_index[fk] = len(self._all_rows)
            self._all_rows.append(r)
        self._rebuild_projection()

    def clear(self) -> None:
        self.beginResetModel()
        self._all_rows.clear()
        self._base_rows.clear()
        self._rows.clear()
        self._net_index.clear()
        self.endResetModel()

    def all_raw_rows(self) -> list[dict[str, Any]]:
        return list(self._all_rows)

    def visible_raw_rows(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def row_at(self, row_idx: int) -> dict[str, Any] | None:
        if 0 <= row_idx < len(self._rows):
            return self._rows[row_idx]
        return None

    @staticmethod
    def _full_key(r: dict[str, Any]) -> tuple[str, str, str, str, int, str]:
        return (
            str(r.get("city", "")),
            str(r.get("node", "")),
            str(r.get("country", "")),
            str(r.get("proto", "")),
            int(r.get("port") or 0),
            str(r.get("net_fp", "")),
        )

    @staticmethod
    def _route_key(r: dict[str, Any]) -> tuple[str, str, str, str, int]:
        return (
            str(r.get("city", "")),
            str(r.get("node", "")),
            str(r.get("country", "")),
            str(r.get("proto", "")),
            int(r.get("port") or 0),
        )

    def _rebuild_projection(self) -> None:
        self.beginResetModel()
        if self._network_scope and self._network_scope != "all":
            filtered = [r for r in self._all_rows if r.get("net_fp") == self._network_scope]
        else:
            # One row per route (newest tested_at / insertion wins) so Results never duplicates routes
            latest: dict[tuple[str, str, str, str, int], dict[str, Any]] = {}
            for r in self._all_rows:
                rk = self._route_key(r)
                prev = latest.get(rk)
                if prev is None or str(r.get("tested_at") or "") >= str(prev.get("tested_at") or ""):
                    latest[rk] = r
            filtered = list(latest.values())

        if self._best_mode:
            filtered = [r for r in filtered if r.get("status") == "SUCCESS" and r.get("ping") is not None]
            filtered.sort(key=route_rank_key)
            if self._best_per_country:
                seen_c: set[str] = set()
                dedup: list[dict[str, Any]] = []
                for r in filtered:
                    c = r.get("country", "")
                    if c not in seen_c:
                        seen_c.add(c)
                        dedup.append(r)
                filtered = dedup
        else:
            filtered = smart_rank_results(filtered)

        self._base_rows = list(filtered)
        if self._sort_specs:
            filtered = apply_multi_sort(self._base_rows, self._sort_specs, self._has_sort_value, self._sort_value)

        self._rows = filtered
        self.endResetModel()

    def refresh_translations(self) -> None:
        self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, self.columnCount() - 1)
        if self._rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._rows) - 1, self.columnCount() - 1))

    # ---------------- Qt Model API ----------------
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COL_KEYS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if orientation != Qt.Orientation.Horizontal or role != Qt.ItemDataRole.DisplayRole:
            return None
        key = COL_KEYS[section]
        titles = {
            "location": t("col_location"),
            "country": t("col_country"),
            "route": t("col_route"),
            "result": t("col_result"),
            "connect": t("col_connect"),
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
        col = COL_KEYS[index.column()]

        if role == ROLE_ROW_DICT:
            return r
        if role == ROLE_DOT_COLOR:
            return dot_color_for_row(r, self._palette, best_mode=self._best_mode) if col == "location" else None
        if role == ROLE_IS_STARRED:
            return bool(col == "location" and self._route_key(r) in self._starred_keys)
        if role == ROLE_STAR_COLOR:
            return self._palette.WARN if col == "location" else None
        if role == ROLE_HAS_VALUE:
            return self._has_sort_value(col, r)
        if role == ROLE_SORT_KEY:
            return self._sort_value(col, r)

        if role == Qt.ItemDataRole.DecorationRole and col == "country" and self._assets_dir is not None:
            cc = self._country_codes.get(r.get("country", ""), "")
            if cc:
                return small_flag_icon(self._assets_dir, cc)

        if role == Qt.ItemDataRole.FontRole and col in ("route", "connect", "ping", "loss", "speed"):
            return mono_font(9, bold=(col in ("ping", "speed") and r.get("status") == "SUCCESS"))

        if role == Qt.ItemDataRole.ForegroundRole:
            if r.get("status") != "SUCCESS":
                return QColor(self._palette.MUTED)
            if col == "speed" and r.get("speed_mbps") is not None and r["speed_mbps"] < 0.5:
                return QColor(self._palette.BAD_TEXT)
            return QColor(self._palette.TEXT)

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col in ("connect", "ping", "loss", "speed"):
                return int(Qt.AlignmentFlag.AlignCenter)
            return None

        if role == Qt.ItemDataRole.DisplayRole:
            return self._display_text(col, r)
        return None

    def _display_text(self, col: str, r: dict[str, Any]) -> str:
        if col == "location":
            city = r.get("city", "")
            node = r.get("node", "")
            name = f"{city} — {node}" if node else city
            return ltr(name)
        if col == "country":
            return ltr(r.get("country", ""))
        if col == "route":
            proto = r.get("proto", "")
            port = r.get("port", "")
            return ltr(f"{proto}:{port}" if proto and port else proto)
        if col == "result":
            return status_label(r.get("status", ""), r.get("reason", ""))
        if col == "connect":
            if r.get("status") == "SUCCESS" and r.get("duration") is not None:
                return f"{float(r['duration']):.1f}s"
            return "—"
        if col == "ping":
            if r.get("ping") is not None:
                return ltr(f"{num(round(float(r['ping'])))} {t('ms')}")
            return "—"
        if col == "loss":
            if r.get("loss") is not None:
                return f"{round(float(r['loss']))}%"
            return "—"
        if col == "speed":
            if r.get("speed_mbps") is not None:
                return f"{float(r['speed_mbps']):.1f} {t('mbps')}"
            return "—"
        if col == "tested":
            return format_tested_display(str(r.get("tested_at") or ""))
        return ""

    @staticmethod
    def _has_sort_value(col: str, r: dict[str, Any]) -> bool:
        if col == "connect":
            return r.get("status") == "SUCCESS" and r.get("duration") is not None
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
            return (0 if r.get("status") == "SUCCESS" else 1, str(r.get("status", "")), str(r.get("reason", "")))
        if col == "connect":
            return float(r.get("duration") or 0.0)
        if col == "ping":
            return float(r.get("ping") or 0.0)
        if col == "loss":
            return float(r.get("loss") or 0.0)
        if col == "speed":
            return float(r.get("speed_mbps") or 0.0)
        if col == "tested":
            return str(r.get("tested_at") or "")
        return ""


class RouteFilterProxyModel(QSortFilterProxyModel):
    """Filters by text query + status pill and keeps missing values always at the bottom when sorting."""

    def __init__(self) -> None:
        super().__init__()
        self._query = ""
        self._status_filter = "all"  # "all" | "connected" | "failed"
        self._sort_col: int = -1
        self._sort_order = Qt.SortOrder.AscendingOrder

    def set_search_query(self, text: str) -> None:
        self._query = (text or "").strip().lower()
        self.invalidateFilter()

    def set_status_filter(self, kind: str) -> None:
        self._status_filter = kind if kind in ("all", "connected", "failed") else "all"
        self.invalidateFilter()

    def sort_column(self) -> int:
        src = self.sourceModel()
        if isinstance(src, ResultsTableModel):
            specs = src.sort_specs()
            if specs and specs[0][0] in COL_KEYS:
                return COL_KEYS.index(specs[0][0])
            return -1
        return self._sort_col

    def sort_specs(self) -> list[tuple[str, bool]]:
        src = self.sourceModel()
        if isinstance(src, ResultsTableModel):
            return src.sort_specs()
        return []

    def has_active_filter(self) -> bool:
        return bool(self._query) or self._status_filter != "all"

    def reset_sort(self) -> None:
        self._sort_col = -1
        self._sort_order = Qt.SortOrder.AscendingOrder
        src = self.sourceModel()
        if isinstance(src, ResultsTableModel):
            src.reset_sort()
            if self.has_active_filter():
                self.invalidateFilter()

    def cycle_sort(self, column: int, shift: bool = False) -> tuple[int, Qt.SortOrder]:
        """Instant Python Timsort single- or Shift+Click multi-column sort (3rd click resets)."""
        src = self.sourceModel()
        if isinstance(src, ResultsTableModel):
            specs = src.cycle_sort_column(column, shift=shift)
            if self.has_active_filter():
                self.invalidateFilter()
            if not specs:
                self._sort_col = -1
                self._sort_order = Qt.SortOrder.AscendingOrder
                return -1, Qt.SortOrder.AscendingOrder
            first_key, first_desc = specs[0]
            self._sort_col = COL_KEYS.index(first_key)
            self._sort_order = Qt.SortOrder.DescendingOrder if first_desc else Qt.SortOrder.AscendingOrder
            return self._sort_col, self._sort_order
        col_key = COL_KEYS[column]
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
        if model is None:
            return True
        idx = model.index(source_row, 0, source_parent)
        row = model.data(idx, ROLE_ROW_DICT)
        if not isinstance(row, dict):
            return True

        status = row.get("status", "")
        if self._status_filter == "connected" and status != "SUCCESS":
            return False
        if self._status_filter == "failed" and status == "SUCCESS":
            return False

        if self._query:
            haystack = " ".join(
                str(x or "")
                for x in (
                    row.get("city"),
                    row.get("node"),
                    row.get("country"),
                    f"{row.get('proto')}:{row.get('port')}",
                    status,
                    status_label(status, str(row.get("reason") or "")),
                )
            ).lower()
            return self._query in haystack
        return True

    def lessThan(self, source_left: QModelIndex, source_right: QModelIndex) -> bool:
        model = self.sourceModel()
        if model is None:
            return super().lessThan(source_left, source_right)
        has_l = bool(model.data(source_left, ROLE_HAS_VALUE))
        has_r = bool(model.data(source_right, ROLE_HAS_VALUE))
        if has_l != has_r:
            # Keep missing values strictly at the bottom regardless of Ascending vs Descending!
            if self.sortOrder() == Qt.SortOrder.AscendingOrder:
                return has_l and not has_r
            return not has_l and has_r

        val_l = model.data(source_left, ROLE_SORT_KEY)
        val_r = model.data(source_right, ROLE_SORT_KEY)
        try:
            return val_l < val_r
        except TypeError:
            return str(val_l) < str(val_r)
