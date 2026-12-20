"""Hierarchical QStandardItemModel for Choose Locations with bundled flags & ◉ / ◐ / ○ tri-state."""

from __future__ import annotations

import collections
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel

from tunnelscout.ui.resources import small_flag_icon

ROLE_LOC_KEY = Qt.ItemDataRole.UserRole + 10
ROLE_COUNTRY_NAME = Qt.ItemDataRole.UserRole + 11
ROLE_IS_COUNTRY = Qt.ItemDataRole.UserRole + 12
ROLE_COUNT_TEXT = Qt.ItemDataRole.UserRole + 13
ROLE_IS_FAV = Qt.ItemDataRole.UserRole + 14
ROLE_IS_FREE = Qt.ItemDataRole.UserRole + 15


def location_key(loc: dict[str, Any]) -> str:
    return f"{loc['city']}|{loc['location']}" if loc.get("location") else loc["city"]


class LocationTreeModel(QStandardItemModel):
    """Country -> Server tree model supporting search, region/free/favourites filters, and tri-state."""

    def __init__(self, assets_dir: Path | None = None) -> None:
        super().__init__()
        self._assets_dir = assets_dir
        self._all_locations: list[dict[str, Any]] = []
        self._selected_keys: set[str] = set()
        self._client_favs: set[str] = set()
        self._region_filter: str = "All"
        self._free_only: bool = False
        self._fav_only: bool = False
        self._query: str = ""
        self._shown_keys: list[str] = []
        self._updating_checks = False

    def set_data_source(
        self,
        locations: list[dict[str, Any]],
        selected_keys: set[str],
        client_favs: set[str],
    ) -> None:
        self._all_locations = list(locations)
        self._selected_keys = set(selected_keys)
        self._client_favs = set(client_favs)
        self.rebuild()

    def set_filters(
        self,
        *,
        region: str | None = None,
        free_only: bool | None = None,
        fav_only: bool | None = None,
        query: str | None = None,
    ) -> None:
        if region is not None:
            self._region_filter = region
        if free_only is not None:
            self._free_only = bool(free_only)
        if fav_only is not None:
            self._fav_only = bool(fav_only)
        if query is not None:
            self._query = query.strip().lower()
        self.rebuild()

    def selected_keys(self) -> set[str]:
        return set(self._selected_keys)

    def shown_count(self) -> int:
        return len(self._shown_keys)

    def select_shown(self) -> None:
        self._selected_keys.update(self._shown_keys)
        self.rebuild()

    def clear_selection(self) -> None:
        self._selected_keys.clear()
        self.rebuild()

    def _matches_region(self, continent: str, country: str) -> bool:
        if self._region_filter == "All":
            return True
        if self._region_filter == "USA":
            return country.startswith("US") or continent == "USA"
        return continent == self._region_filter

    def rebuild(self) -> None:
        self._updating_checks = True
        self.clear()
        self._shown_keys.clear()

        grouped: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
        country_codes: dict[str, str] = {}
        for loc in self._all_locations:
            if not self._matches_region(loc.get("continent", ""), loc.get("country", "")):
                continue
            if self._free_only and not loc.get("is_free"):
                continue
            lk = location_key(loc)
            if self._fav_only and lk not in self._client_favs:
                continue
            if self._query:
                hay = f"{loc.get('country', '')} {loc.get('city', '')} {loc.get('location', '')}".lower()
                if self._query not in hay:
                    continue
            grouped[loc["country"]].append(loc)
            if loc.get("country_code"):
                country_codes[loc["country"]] = loc["country_code"]

        root = self.invisibleRootItem()
        for country in sorted(grouped.keys()):
            locs = sorted(grouped[country], key=lambda x: (x["city"], x.get("location", "")))
            sel_count = sum(1 for l in locs if location_key(l) in self._selected_keys)
            total_c = len(locs)

            c_item = QStandardItem(country)
            c_item.setEditable(False)
            c_item.setCheckable(True)
            c_item.setAutoTristate(True)
            c_item.setData(True, ROLE_IS_COUNTRY)
            c_item.setData(country, ROLE_COUNTRY_NAME)
            c_item.setData(f"{sel_count}/{total_c}", ROLE_COUNT_TEXT)
            if sel_count == total_c:
                c_item.setCheckState(Qt.CheckState.Checked)
            elif sel_count > 0:
                c_item.setCheckState(Qt.CheckState.PartiallyChecked)
            else:
                c_item.setCheckState(Qt.CheckState.Unchecked)

            if self._assets_dir is not None and country_codes.get(country):
                c_item.setIcon(small_flag_icon(self._assets_dir, country_codes[country]))

            for loc in locs:
                lk = location_key(loc)
                self._shown_keys.append(lk)
                city = loc["city"]
                node = loc.get("location", "")
                label = f"{city} — {node}" if node else city

                s_item = QStandardItem(label)
                s_item.setEditable(False)
                s_item.setCheckable(True)
                s_item.setData(False, ROLE_IS_COUNTRY)
                s_item.setData(lk, ROLE_LOC_KEY)
                s_item.setData(bool(loc.get("is_free")), ROLE_IS_FREE)
                s_item.setData(lk in self._client_favs, ROLE_IS_FAV)
                s_item.setCheckState(
                    Qt.CheckState.Checked if lk in self._selected_keys else Qt.CheckState.Unchecked
                )
                c_item.appendRow([s_item])

            root.appendRow([c_item])
        self._updating_checks = False

    def handle_item_changed(self, item: QStandardItem) -> None:
        if self._updating_checks or item is None:
            return
        self._updating_checks = True
        try:
            is_country = bool(item.data(ROLE_IS_COUNTRY))
            state = item.checkState()
            if is_country:
                checked = state == Qt.CheckState.Checked
                for r in range(item.rowCount()):
                    child = item.child(r, 0)
                    if child is None:
                        continue
                    lk = child.data(ROLE_LOC_KEY)
                    child.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                    if checked:
                        self._selected_keys.add(lk)
                    else:
                        self._selected_keys.discard(lk)
                self._refresh_country_caption(item)
            else:
                lk = item.data(ROLE_LOC_KEY)
                if state == Qt.CheckState.Checked:
                    self._selected_keys.add(lk)
                else:
                    self._selected_keys.discard(lk)
                parent = item.parent()
                if parent is not None:
                    self._sync_country_state(parent)
        finally:
            self._updating_checks = False

    def _sync_country_state(self, country_item: QStandardItem) -> None:
        total = country_item.rowCount()
        checked = sum(
            1 for r in range(total) if country_item.child(r, 0).checkState() == Qt.CheckState.Checked
        )
        if checked == total and total > 0:
            country_item.setCheckState(Qt.CheckState.Checked)
        elif checked > 0:
            country_item.setCheckState(Qt.CheckState.PartiallyChecked)
        else:
            country_item.setCheckState(Qt.CheckState.Unchecked)
        self._refresh_country_caption(country_item)

    @staticmethod
    def _refresh_country_caption(country_item: QStandardItem) -> None:
        country = country_item.data(ROLE_COUNTRY_NAME) or ""
        total = country_item.rowCount()
        checked = sum(
            1 for r in range(total) if country_item.child(r, 0).checkState() == Qt.CheckState.Checked
        )
        country_item.setText(country)
        country_item.setData(f"{checked}/{total}", ROLE_COUNT_TEXT)
