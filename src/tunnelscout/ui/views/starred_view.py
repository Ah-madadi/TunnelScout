"""★ Starred tab with inline-capable toolbar, live search, Connect Best, Test Starred, and Export/Import."""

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

from tunnelscout.core.i18n import t
from tunnelscout.ui.delegates.status_delegate import (
    HoverTableView,
    RouteCellDelegate,
    RowHoverDelegate,
    SortableHeaderView,
    StatusDotDelegate,
)
from tunnelscout.ui.models.starred_model import STARRED_COL_KEYS, StarredFilterProxyModel, StarredTableModel
from tunnelscout.ui.theme import THEMES, ThemePalette
from tunnelscout.ui.widgets.controls import ActionButton, esc_amp


class StarredView(QWidget):
    connectRequested = Signal(object)
    connectBestRequested = Signal()
    testStarredRequested = Signal(list)
    syncWindscribeRequested = Signal()
    unstarRequested = Signal(list)
    exportRequested = Signal()
    importRequested = Signal()
    toastRequested = Signal(str, str, int)

    def __init__(
        self,
        model: StarredTableModel,
        palette: ThemePalette | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._model = model
        self._palette = palette or THEMES["velvet"]
        self._running = False

        self.proxy = StarredFilterProxyModel()
        self.proxy.setSourceModel(model)

        self.toolbar = QWidget(self)
        bar = QHBoxLayout(self.toolbar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)
        self.entry_search = QLineEdit(self.toolbar)
        self.entry_search.setPlaceholderText(t("search_results"))
        self.entry_search.setToolTip(t("search_tip"))
        self.entry_search.setAccessibleName(t("search_results"))
        self.entry_search.textChanged.connect(self._on_search)

        self.btn_connect_best = ActionButton(esc_amp(t("connect_best")), "play", self._palette.ON_ACCENT, 14, self.toolbar)
        self.btn_connect_best.setProperty("variant", "primary")
        self.btn_connect_best.setToolTip(t("connect_best_tip"))
        self.btn_connect_best.clicked.connect(self.connectBestRequested.emit)

        self.btn_test_starred = ActionButton(esc_amp(t("test_starred")), "refresh", self._palette.TEXT_2, 14, self.toolbar)
        self.btn_test_starred.clicked.connect(lambda: self.testStarredRequested.emit([]))

        self.btn_sync_ws = ActionButton("", "globe", self._palette.TEXT_2, 14, self.toolbar)
        self.btn_sync_ws.setFixedSize(32, 32)
        self.btn_sync_ws.setProperty("variant", "ghost")
        self.btn_sync_ws.setToolTip(t("sync_favs_tip"))
        self.btn_sync_ws.setAccessibleName(t("refresh_favourites"))
        self.btn_sync_ws.clicked.connect(self.syncWindscribeRequested.emit)

        self.btn_export = ActionButton("", "download", self._palette.TEXT_2, 14, self.toolbar)
        self.btn_export.setFixedSize(32, 32)
        self.btn_export.setProperty("variant", "ghost")
        self.btn_export.setToolTip(t("export_starred"))
        self.btn_export.setAccessibleName(t("export_starred"))
        self.btn_export.clicked.connect(self.exportRequested.emit)

        self.btn_import = ActionButton("", "upload", self._palette.TEXT_2, 14, self.toolbar)
        self.btn_import.setFixedSize(32, 32)
        self.btn_import.setProperty("variant", "ghost")
        self.btn_import.setToolTip(t("import_starred"))
        self.btn_import.setAccessibleName(t("import_starred"))
        self.btn_import.clicked.connect(self.importRequested.emit)

        bar.addWidget(self.entry_search, 1)
        bar.addWidget(self.btn_connect_best)
        bar.addWidget(self.btn_test_starred)
        bar.addWidget(self.btn_sync_ws)
        bar.addWidget(self.btn_export)
        bar.addWidget(self.btn_import)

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
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._open_context_menu)
        self.table.doubleClicked.connect(self._on_double_click)
        self.table.activateRequested.connect(self._on_activate_selected)

        self._row_hover_delegate = RowHoverDelegate(self.table, self._palette)
        self.table.setItemDelegate(self._row_hover_delegate)
        self._dot_delegate = StatusDotDelegate(self.table, self._palette)
        self.table.setItemDelegateForColumn(STARRED_COL_KEYS.index("location"), self._dot_delegate)
        self._route_delegate = RouteCellDelegate(self.table, self._palette)
        self.table.setItemDelegateForColumn(STARRED_COL_KEYS.index("route"), self._route_delegate)

        self._compact_cols: bool | None = None
        hdr = SortableHeaderView(Qt.Orientation.Horizontal, self.table, self._palette)
        hdr.setToolTip(t("sort_header_tip"))
        hdr.setMinimumSectionSize(44)
        hdr.sectionSortClicked.connect(self._on_header_click)
        self.table.setHorizontalHeader(hdr)
        self._header = hdr
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in range(1, len(STARRED_COL_KEYS)):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
        self._sync_column_widths()
        root.addWidget(self.table, 1)
        self.apply_palette(self._palette)

        self._lbl_empty = QLabel(t("starred_empty"), self)
        self._lbl_empty.setProperty("role", "muted")
        self._lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_empty.setWordWrap(True)
        root.addWidget(self._lbl_empty)

        self._model.modelReset.connect(self._update_empty_state)
        self.proxy.rowsInserted.connect(self._update_empty_state)
        self.proxy.rowsRemoved.connect(self._update_empty_state)
        self._update_empty_state()

    def _sync_column_widths(self) -> None:
        w = self.width() if self.width() > 0 else self.table.width()
        compact = w > 0 and w < 860
        if compact == self._compact_cols:
            return
        self._compact_cols = compact
        tested_idx = STARRED_COL_KEYS.index("tested")
        self.table.setColumnHidden(tested_idx, compact)
        if compact:
            col_widths = {1: 102, 2: 120, 3: 88, 4: 66, 5: 52, 6: 98}
        else:
            col_widths = {1: 126, 2: 138, 3: 108, 4: 76, 5: 64, 6: 112, 7: 98}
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
        self.btn_connect_best.set_vector_icon("play", pal.ON_ACCENT, 14)
        self.btn_test_starred.set_vector_icon("refresh", pal.TEXT_2, 14)
        self.btn_sync_ws.set_vector_icon("globe", pal.TEXT_2, 14)
        self.btn_export.set_vector_icon("download", pal.TEXT_2, 14)
        self.btn_import.set_vector_icon("upload", pal.TEXT_2, 14)
        self.table.viewport().update()

    def set_running(self, running: bool) -> None:
        self._running = bool(running)
        self.btn_connect_best.setEnabled(not self._running)
        self.btn_test_starred.setEnabled(not self._running)
        self.btn_sync_ws.setEnabled(not self._running)

    def set_speed_visible(self, visible: bool) -> None:
        self.table.setColumnHidden(STARRED_COL_KEYS.index("speed"), not visible)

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

    def delete_selected(self) -> None:
        sel = self.selected_rows()
        if sel:
            self.unstarRequested.emit(sel)

    def retranslate(self) -> None:
        self.entry_search.setPlaceholderText(t("search_results"))
        self.entry_search.setToolTip(t("search_tip"))
        self._header.setToolTip(t("sort_header_tip"))
        self.btn_connect_best.setText(esc_amp(t("connect_best")))
        self.btn_connect_best.setToolTip(t("connect_best_tip"))
        self.btn_test_starred.setText(esc_amp(t("test_starred")))
        self.btn_sync_ws.setToolTip(t("sync_favs_tip"))
        self.btn_sync_ws.setAccessibleName(t("refresh_favourites"))
        self.btn_export.setToolTip(t("export_starred"))
        self.btn_export.setAccessibleName(t("export_starred"))
        self.btn_import.setToolTip(t("import_starred"))
        self.btn_import.setAccessibleName(t("import_starred"))
        self._model.refresh_translations()
        self._update_empty_state()

    def _on_search(self, text: str) -> None:
        self.proxy.set_search_query(text)
        self._update_empty_state()

    def reset_to_smart_rank(self) -> None:
        self.proxy.reset_sort()
        self._header.set_sort_specs(STARRED_COL_KEYS, [])

    def _on_header_click(self, col: int, shift: bool = False) -> None:
        self.proxy.cycle_sort(col, shift=shift)
        self._header.set_sort_specs(STARRED_COL_KEYS, self.proxy.sort_specs())

    def _update_empty_state(self) -> None:
        has_visible = self.proxy.rowCount() > 0
        self.table.setVisible(has_visible)
        self._lbl_empty.setVisible(not has_visible)
        if not has_visible:
            self._lbl_empty.setText(t("empty_filter") if self._model.rowCount() > 0 else t("starred_empty"))

    def _on_activate_selected(self) -> None:
        if self._running:
            return
        sel = self.selected_rows()
        if sel:
            self.connectRequested.emit(sel[0])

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
        act_conn = menu.addAction(t("menu_connect", place=primary.get("city") or t("this_route")))
        act_conn.setEnabled(not self._running)
        testable = list(selected)
        act_test = menu.addAction(t("menu_test_n", n=len(testable)))
        act_test.setEnabled(not self._running and bool(testable))
        menu.addSeparator()
        act_unstar = menu.addAction(t("menu_unstar") if len(selected) == 1 else t("menu_unstar_n", n=len(selected)))
        menu.addSeparator()
        act_copy = menu.addAction(t("menu_copy_route"))

        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen is act_conn:
            self.connectRequested.emit(primary)
        elif chosen is act_test:
            self.testStarredRequested.emit(testable)
        elif chosen is act_unstar:
            self.unstarRequested.emit(selected)
        elif chosen is act_copy:
            QGuiApplication.clipboard().setText(f"{primary.get('proto', '')}:{primary.get('port', '')}")
            self.toastRequested.emit(t("copied"), "info", 2000)
