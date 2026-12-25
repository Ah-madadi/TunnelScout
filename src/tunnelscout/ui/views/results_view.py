"""Results & Best routes QTableView with inline-capable toolbar, missing-last sorting, and native context menu."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QVBoxLayout,
    QWidget,
)

from tunnelscout.core.config import route_key
from tunnelscout.core.i18n import t
from tunnelscout.ui.delegates.status_delegate import (
    HoverTableView,
    RouteCellDelegate,
    RowHoverDelegate,
    SortableHeaderView,
    StatusDotDelegate,
)
from tunnelscout.ui.models.results_model import COL_KEYS, ResultsTableModel, RouteFilterProxyModel
from tunnelscout.ui.theme import THEMES, ThemePalette
from tunnelscout.ui.widgets.controls import ActionButton, SegmentedControl, VelvetCheckBox, esc_amp


class ResultsView(QWidget):
    """High-performance table tab for Results and Best routes with detachable inline toolbar."""

    connectRequested = Signal(object)
    testSelectedRequested = Signal(list)
    starToggleRequested = Signal(list, bool)
    bestPerCountryToggled = Signal(bool)
    exportCsvRequested = Signal()
    toastRequested = Signal(str, str, int)

    def __init__(
        self,
        model: ResultsTableModel,
        *,
        best_mode: bool = False,
        palette: ThemePalette | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._model = model
        self._best_mode = best_mode
        self._palette = palette or THEMES["velvet"]
        self._starred_keys: set[tuple[str, str, str, str, int]] = set()
        self._running = False

        self.proxy = RouteFilterProxyModel()
        self.proxy.setSourceModel(model)

        # Detachable toolbar widget so MainWindow can place it inline beside QTabBar
        self.toolbar = QWidget(self)
        bar = QHBoxLayout(self.toolbar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(6)
        self.entry_search = QLineEdit(self.toolbar)
        self.entry_search.setPlaceholderText(t("search_results"))
        self.entry_search.setToolTip(t("search_tip"))
        self.entry_search.setAccessibleName(t("search_results"))
        self.entry_search.textChanged.connect(self._on_search)
        bar.addWidget(self.entry_search, 1)

        self.filter_seg: SegmentedControl | None = None
        self.chk_per_country: VelvetCheckBox | None = None
        self._btn_export: ActionButton | None = None
        if not best_mode:
            self.filter_seg = SegmentedControl(
                self._palette,
                self.toolbar,
                accent_active=False,
                items=[("all", t("filter_all")), ("connected", t("filter_connected")), ("failed", t("filter_failed"))],
            )
            self.filter_seg.keySelected.connect(self._set_filter)
            bar.addWidget(self.filter_seg)
            self._btn_export = ActionButton(esc_amp(t("export_csv")), "download", self._palette.TEXT_2, 14, self.toolbar)
            self._btn_export.setProperty("variant", "ghost")
            self._btn_export.setToolTip(t("export_tip"))
            self._btn_export.clicked.connect(self.exportCsvRequested.emit)
            bar.addWidget(self._btn_export)
        else:
            self.chk_per_country = VelvetCheckBox(t("best_per_country"), self._palette, self.toolbar)
            self.chk_per_country.toggled.connect(self.bestPerCountryToggled.emit)
            bar.addWidget(self.chk_per_country)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        self.table = HoverTableView(self)
        self.table.setModel(self.proxy)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._open_context_menu)
        self.table.doubleClicked.connect(self._on_double_click)
        self.table.activateRequested.connect(self._on_activate_selected)
        self.table.starShortcutRequested.connect(self._on_star_selected)

        self._row_hover_delegate = RowHoverDelegate(self.table, self._palette)
        self.table.setItemDelegate(self._row_hover_delegate)
        self._dot_delegate = StatusDotDelegate(self.table, self._palette)
        self.table.setItemDelegateForColumn(COL_KEYS.index("location"), self._dot_delegate)
        self._route_delegate = RouteCellDelegate(self.table, self._palette)
        self.table.setItemDelegateForColumn(COL_KEYS.index("route"), self._route_delegate)

        self._compact_cols: bool | None = None
        hdr = SortableHeaderView(Qt.Orientation.Horizontal, self.table, self._palette)
        hdr.setToolTip(t("sort_header_tip"))
        hdr.setMinimumSectionSize(44)
        hdr.sectionSortClicked.connect(self._on_header_click)
        self.table.setHorizontalHeader(hdr)
        self._header = hdr
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in range(1, len(COL_KEYS)):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
        self._sync_column_widths()

        root.addWidget(self.table, 1)

        self._lbl_empty = QLabel(t("empty_results"), self)
        self._lbl_empty.setProperty("role", "muted")
        self._lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_empty.setWordWrap(True)
        root.addWidget(self._lbl_empty)

        self._model.modelReset.connect(self._update_empty_state)
        self._model.rowsInserted.connect(self._update_empty_state)
        self.proxy.rowsInserted.connect(self._update_empty_state)
        self.proxy.rowsRemoved.connect(self._update_empty_state)
        self._update_empty_state()
        self.apply_palette(self._palette)

    def _sync_column_widths(self) -> None:
        w = self.width() if self.width() > 0 else self.table.width()
        compact = w > 0 and w < 860
        if compact == self._compact_cols:
            return
        self._compact_cols = compact
        tested_idx = COL_KEYS.index("tested")
        self.table.setColumnHidden(tested_idx, compact)
        if compact:
            col_widths = {1: 102, 2: 120, 3: 88, 4: 74, 5: 66, 6: 52, 7: 98}
        else:
            col_widths = {1: 126, 2: 138, 3: 108, 4: 86, 5: 76, 6: 64, 7: 112, 8: 98}
        for c, w in col_widths.items():
            self.table.setColumnWidth(c, w)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_column_widths()

    def apply_palette(self, pal: ThemePalette) -> None:
        self._palette = pal
        self._header.apply_palette(pal)
        self._row_hover_delegate.apply_palette(pal)
        self._dot_delegate.apply_palette(pal)
        self._route_delegate.apply_palette(pal)
        if self.filter_seg is not None:
            self.filter_seg.apply_palette(pal)
        if self.chk_per_country is not None:
            self.chk_per_country.apply_palette(pal)
        if self._btn_export is not None:
            self._btn_export.set_vector_icon("download", pal.TEXT_2, 14)
        self.table.viewport().update()

    def set_starred_keys(self, keys: set[tuple[str, str, str, str, int]]) -> None:
        self._starred_keys = set(keys)

    def set_running(self, running: bool) -> None:
        self._running = bool(running)

    def set_speed_visible(self, visible: bool) -> None:
        self.table.setColumnHidden(COL_KEYS.index("speed"), not visible)

    def selected_rows(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for idx in self.table.selectionModel().selectedRows():
            src = self.proxy.mapToSource(idx)
            row = self._model.row_at(src.row())
            if isinstance(row, dict):
                out.append(row)
        return out

    def select_all_rows(self) -> None:
        self.table.selectAll()

    def focus_search(self) -> None:
        self.entry_search.setFocus()
        self.entry_search.selectAll()

    def retranslate(self) -> None:
        self.entry_search.setPlaceholderText(t("search_results"))
        self.entry_search.setToolTip(t("search_tip"))
        self._header.setToolTip(t("sort_header_tip"))
        if self.chk_per_country is not None:
            self.chk_per_country.setText(t("best_per_country"))
        if self.filter_seg is not None:
            for idx, key in enumerate(("filter_all", "filter_connected", "filter_failed")):
                self.filter_seg.setTabText(idx, t(key))
        if self._btn_export is not None:
            self._btn_export.setText(esc_amp(t("export_csv")))
            self._btn_export.setToolTip(t("export_tip"))
        self._model.refresh_translations()
        self._update_empty_state()

    def _on_search(self, text: str) -> None:
        self.proxy.set_search_query(text)
        self._update_empty_state()

    def set_status_filter(self, kind: str) -> None:
        if self.filter_seg is not None:
            self.filter_seg.set_active_key(kind, emit=False)
        self._set_filter(kind)

    def _set_filter(self, kind: str) -> None:
        self.proxy.set_status_filter(kind)
        self._update_empty_state()

    def _on_activate_selected(self) -> None:
        if self._running:
            return
        sel = self.selected_rows()
        if sel:
            self.connectRequested.emit(sel[0])

    def _on_star_selected(self) -> None:
        sel = self.selected_rows()
        if not sel:
            return
        all_starred = all(route_key(r) in self._starred_keys for r in sel)
        self.starToggleRequested.emit(sel, not all_starred)

    def reset_to_smart_rank(self) -> None:
        self.proxy.reset_sort()
        self._header.set_sort_specs(COL_KEYS, [])

    def _on_header_click(self, col: int, shift: bool = False) -> None:
        self.proxy.cycle_sort(col, shift=shift)
        self._header.set_sort_specs(COL_KEYS, self.proxy.sort_specs())

    def _update_empty_state(self) -> None:
        has_visible = self.proxy.rowCount() > 0
        self.table.setVisible(has_visible)
        self._lbl_empty.setVisible(not has_visible)
        if not has_visible:
            total = self._model.rowCount()
            self._lbl_empty.setText(t("empty_filter") if total > 0 else t("empty_results"))

    def _on_double_click(self, idx) -> None:
        if self._running:
            return
        src = self.proxy.mapToSource(idx)
        row = self._model.row_at(src.row())
        if row:
            self.connectRequested.emit(row)

    def _open_context_menu(self, pos) -> None:
        idx = self.table.indexAt(pos)
        selected = self.selected_rows()
        if not selected and idx.isValid():
            src = self.proxy.mapToSource(idx)
            row = self._model.row_at(src.row())
            if row:
                selected = [row]
        if not selected:
            return

        primary = selected[0]
        menu = QMenu(self)
        place = primary.get("city") or t("this_route")
        act_conn = menu.addAction(t("menu_connect", place=place))
        act_conn.setEnabled(not self._running)

        act_test = menu.addAction(t("menu_test_n", n=len(selected)))
        act_test.setEnabled(not self._running)

        menu.addSeparator()
        all_starred = all(route_key(r) in self._starred_keys for r in selected)
        if len(selected) == 1:
            star_txt = t("menu_unstar") if all_starred else t("menu_star")
        else:
            star_txt = t("menu_unstar_n", n=len(selected)) if all_starred else t("menu_star_n", n=len(selected))
        act_star = menu.addAction(star_txt)

        menu.addSeparator()
        act_copy_route = menu.addAction(t("menu_copy_route"))
        act_copy_row = menu.addAction(t("menu_copy_row"))

        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen is act_conn:
            self.connectRequested.emit(primary)
        elif chosen is act_test:
            self.testSelectedRequested.emit(selected)
        elif chosen is act_star:
            self.starToggleRequested.emit(selected, not all_starred)
        elif chosen is act_copy_route:
            QGuiApplication.clipboard().setText(f"{primary.get('proto', '')}:{primary.get('port', '')}")
            self.toastRequested.emit(t("copied"), "info", 2000)
        elif chosen is act_copy_row:
            lines = [
                f"{r.get('city', '')} | {r.get('country', '')} | {r.get('proto', '')}:{r.get('port', '')} | "
                f"{r.get('status', '')} | ping={round(r['ping']) if r.get('ping') is not None else '-'}"
                for r in selected
            ]
            QGuiApplication.clipboard().setText("\n".join(lines))
            self.toastRequested.emit(t("copied"), "info", 2000)
