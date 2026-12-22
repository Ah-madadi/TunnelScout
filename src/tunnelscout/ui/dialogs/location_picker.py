"""Searchable tri-state tree location picker dialog matching Velvet 2x region pills."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QModelIndex, QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from tunnelscout.core.i18n import region_name, t
from tunnelscout.ui.icons import vector_icon, vector_pixmap
from tunnelscout.ui.models.locations_model import (
    ROLE_COUNT_TEXT,
    ROLE_IS_COUNTRY,
    ROLE_IS_FAV,
    ROLE_IS_FREE,
    ROLE_LOC_KEY,
    LocationTreeModel,
    location_key,
)
from tunnelscout.ui.theme import THEMES, ThemePalette
from tunnelscout.ui.widgets.controls import VelvetCheckBox, esc_amp, optical_text_cy

REGION_ROW_1 = ("All", "Africa", "Antarctica", "Asia", "Europe")
REGION_ROW_2 = ("North America", "Oceania", "South America", "USA")


class LocationDelegate(QStyledItemDelegate):
    """Paints a crisp Velvet tri-state checkbox, flag, name, and right-aligned count/badges."""

    BOX_SIZE = 16
    ROW_HEIGHT = 32

    def __init__(self, palette: ThemePalette, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette

    def apply_palette(self, palette: ThemePalette) -> None:
        self._palette = palette

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        sz = super().sizeHint(option, index)
        return QSize(sz.width(), self.ROW_HEIGHT)

    @staticmethod
    def _checkbox_rect(r: QRect, is_rtl: bool) -> QRect:
        y = r.top() + (r.height() - LocationDelegate.BOX_SIZE) // 2
        x = (r.right() - 10 - LocationDelegate.BOX_SIZE) if is_rtl else (r.left() + 8)
        return QRect(x, y, LocationDelegate.BOX_SIZE, LocationDelegate.BOX_SIZE)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        p = self._palette
        is_rtl = option.direction == Qt.LayoutDirection.RightToLeft
        is_country = bool(index.data(ROLE_IS_COUNTRY))
        r = option.rect

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(r, QColor(p.SELECTED))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(r, QColor(p.HOVER))

        # 1. Crisp Velvet rounded tri-state checkbox optically centered with text
        cy = optical_text_cy(float(r.top()), float(r.height()), option.font)
        cbox = self._checkbox_rect(r, is_rtl)
        raw_state = index.data(Qt.ItemDataRole.CheckStateRole)
        check_state = Qt.CheckState(raw_state) if raw_state is not None else Qt.CheckState.Unchecked
        by = cy - float(self.BOX_SIZE) / 2.0
        box_rect = QRectF(float(cbox.x()) + 0.5, by + 0.5, float(self.BOX_SIZE) - 1.0, float(self.BOX_SIZE) - 1.0)

        if check_state == Qt.CheckState.Checked:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p.ACCENT))
            painter.drawRoundedRect(box_rect, 4.5, 4.5)
            pen = QPen(QColor(p.ON_ACCENT), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawLine(int(cbox.x() + 4), int(round(by + 8)), int(cbox.x() + 7), int(round(by + 11)))
            painter.drawLine(int(cbox.x() + 7), int(round(by + 11)), int(cbox.x() + 12), int(round(by + 5)))
        elif check_state == Qt.CheckState.PartiallyChecked:
            painter.setPen(QPen(QColor(p.ACCENT), 1.4))
            painter.setBrush(QColor(p.ACCENT_SOFT))
            painter.drawRoundedRect(box_rect, 4.5, 4.5)
            pen = QPen(QColor(p.ACCENT), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            mid_y = int(round(cy))
            painter.drawLine(cbox.x() + 4, mid_y, cbox.x() + cbox.width() - 4, mid_y)
        else:
            painter.setPen(QPen(QColor(p.BORDER_2), 1.3))
            painter.setBrush(QColor(p.INPUT))
            painter.drawRoundedRect(box_rect, 4.5, 4.5)

        # Advance cursor past checkbox
        pad = 8
        cursor_left = r.left() + 10
        cursor_right = r.right() - 10
        if is_rtl:
            cursor_right = cbox.left() - pad
        else:
            cursor_left = cbox.right() + pad

        # 2. Country flag icon (if present) optically centered with text
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(icon, QIcon) and not icon.isNull():
            iw, ih = 18, 13
            iy = int(round(cy - ih / 2.0))
            if is_rtl:
                ix = cursor_right - iw
                cursor_right = ix - 8
            else:
                ix = cursor_left
                cursor_left = ix + iw + 8
            icon.paint(painter, QRect(ix, iy, iw, ih))

        # 3. Right-edge metadata (country count "1/2" or server Free/★ tags)
        fm = option.fontMetrics
        if is_country:
            count_text = str(index.data(ROLE_COUNT_TEXT) or "")
            if count_text:
                tw = fm.horizontalAdvance(count_text) + 12
                has_sel = not count_text.startswith("0/")
                painter.setPen(QColor(p.ACCENT if has_sel else p.MUTED))
                f_cnt = QFont(option.font)
                f_cnt.setBold(has_sel)
                painter.setFont(f_cnt)
                if is_rtl:
                    cnt_rect = QRect(cursor_left, r.top(), tw, r.height())
                    painter.drawText(cnt_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, count_text)
                    cursor_left += tw + 6
                else:
                    cnt_rect = QRect(cursor_right - tw, r.top(), tw, r.height())
                    painter.drawText(cnt_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, count_text)
                    cursor_right -= tw + 6
        else:
            is_fav = bool(index.data(ROLE_IS_FAV))
            is_free = bool(index.data(ROLE_IS_FREE))
            if is_fav:
                sw = 18
                pm_star = vector_pixmap("star_filled", p.WARN, size=13, dpr=2.0)
                sy = int(round(cy - 6.5))
                if is_rtl:
                    painter.drawPixmap(cursor_left + 2, sy, pm_star)
                    cursor_left += sw + 4
                else:
                    painter.drawPixmap(cursor_right - 15, sy, pm_star)
                    cursor_right -= sw + 4
            if is_free:
                badge_txt = "Free"
                bw = fm.horizontalAdvance(badge_txt) + 12
                bh = 18
                by = r.top() + (r.height() - bh) // 2
                if is_rtl:
                    bx = cursor_left
                    cursor_left += bw + 6
                else:
                    bx = cursor_right - bw
                    cursor_right -= bw + 6
                painter.setPen(QPen(QColor(p.GOOD_LINE), 1.0))
                painter.setBrush(QColor(p.GOOD_SOFT))
                painter.drawRoundedRect(QRectF(bx, by, bw, bh), 6.0, 6.0)
                painter.setPen(QColor(p.GOOD_TEXT))
                f_b = QFont(option.font)
                f_b.setPointSize(max(7, f_b.pointSize() - 1))
                painter.setFont(f_b)
                painter.drawText(QRect(bx, by, bw, bh), Qt.AlignmentFlag.AlignCenter, badge_txt)

        # 4. Main label
        text_w = max(20, cursor_right - cursor_left)
        text_rect = QRect(cursor_left, r.top(), text_w, r.height())
        f_main = QFont(option.font)
        f_main.setBold(is_country)
        painter.setFont(f_main)
        painter.setPen(QColor(p.TEXT if is_country else p.TEXT_2))
        label = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        elided = fm.elidedText(label, Qt.TextElideMode.ElideRight, text_w)
        align = (Qt.AlignmentFlag.AlignRight if is_rtl else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(text_rect, align, elided)
        painter.restore()

    def editorEvent(self, event, model, option, index) -> bool:
        if event.type() == event.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            pos: QPoint = event.position().toPoint() if hasattr(event, "position") else event.pos()
            is_rtl = option.direction == Qt.LayoutDirection.RightToLeft
            cbox = self._checkbox_rect(option.rect, is_rtl).adjusted(-6, -6, 6, 6)
            is_country = bool(index.data(ROLE_IS_COUNTRY))
            if cbox.contains(pos) or not is_country:
                cur = Qt.CheckState(index.data(Qt.ItemDataRole.CheckStateRole) or 0)
                nxt = Qt.CheckState.Unchecked if cur == Qt.CheckState.Checked else Qt.CheckState.Checked
                model.setData(index, nxt, Qt.ItemDataRole.CheckStateRole)
                return True
        return super().editorEvent(event, model, option, index)


class LocationPickerDialog(QDialog):
    """Tree location picker with 2-row region pills, search, tri-state checkboxes, and ★/Free filters."""

    def __init__(
        self,
        parent: QWidget | None,
        assets_dir: Path,
        locations: list[dict[str, Any]],
        selected_keys: set[str],
        client_favs: set[str],
        *,
        palette: ThemePalette | None = None,
        on_sync_favs: Callable[[], None] | None = None,
        on_update_list: Callable[[], None] | None = None,
        on_star_keys: Callable[[list[dict[str, Any]], bool], None] | None = None,
        show_favourites: bool = False,
        show_free: bool = False,
    ) -> None:
        super().__init__(parent)
        self._palette = palette or THEMES["velvet"]
        self._locations = locations
        self._client_favs = set(client_favs)
        self._on_sync_favs = on_sync_favs
        self._on_update_list = on_update_list
        self._on_star_keys = on_star_keys
        self._current_region = "All"

        self.setWindowTitle(t("choose_locations"))
        self.resize(670, 660)
        self.setMinimumSize(600, 520)
        self.setModal(True)

        self.model = LocationTreeModel(assets_dir=assets_dir)
        self.model.set_data_source(locations, selected_keys, self._client_favs)
        self.model.set_filters(free_only=show_free, fav_only=show_favourites)
        self.model.itemChanged.connect(self._on_item_changed)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(10)

        # Header row with Update list button on top-right
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        lbl_title = QLabel(t("choose_locations"), self)
        lbl_title.setStyleSheet("font-size: 17px; font-weight: 700;")
        hdr.addWidget(lbl_title, 1)

        if self._on_update_list is not None:
            btn_upd = QPushButton(esc_amp(t("update_list")), self)
            btn_upd.setToolTip(t("update_tip"))
            btn_upd.clicked.connect(self._on_update_list)
            hdr.addWidget(btn_upd, 0)
        root.addLayout(hdr)

        hint = QLabel(t("picker_hint"), self)
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        root.addWidget(hint)

        # Full-width search bar (keep self.entry_search name for tests/callers)
        self.entry_search = QLineEdit(self)
        self.entry_search.setPlaceholderText(t("search_locations"))
        self.entry_search.setClearButtonEnabled(True)
        self.entry_search.textChanged.connect(self._apply_filters)
        root.addWidget(self.entry_search)

        # 2-row region filter pills
        pill_grid = QGridLayout()
        pill_grid.setHorizontalSpacing(6)
        pill_grid.setVerticalSpacing(6)
        self._region_btns: dict[str, QPushButton] = {}
        for row_idx, row_regions in enumerate((REGION_ROW_1, REGION_ROW_2)):
            for col_idx, reg in enumerate(row_regions):
                btn = QPushButton(esc_amp(region_name(reg)), self)
                btn.setProperty("variant", "pill")
                btn.setProperty("active", "true" if reg == "All" else "false")
                btn.setFixedHeight(27)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _c=False, r=reg: self._select_region(r))
                pill_grid.addWidget(btn, row_idx, col_idx)
                self._region_btns[reg] = btn
        root.addLayout(pill_grid)

        # Toggles + Expand/Collapse + compact Sync icon row
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(12)
        self.chk_favs = VelvetCheckBox(t("filter_favourites"), palette=self._palette, parent=self)
        self.chk_favs.setChecked(show_favourites)
        self.chk_favs.toggled.connect(self._apply_filters)
        ctrl_row.addWidget(self.chk_favs)

        if self._on_sync_favs is not None:
            btn_sync = QPushButton("", self)
            btn_sync.setProperty("variant", "ghost")
            btn_sync.setFixedSize(28, 28)
            btn_sync.setStyleSheet("padding: 0px;")
            btn_sync.setIcon(vector_icon("refresh", self._palette.TEXT_2, 14))
            btn_sync.setIconSize(QSize(14, 14))
            btn_sync.setToolTip(t("sync_favs_tip"))
            btn_sync.setAccessibleName(t("refresh_favourites"))
            btn_sync.clicked.connect(self._on_sync_favs)
            ctrl_row.addWidget(btn_sync)

        self.chk_free = VelvetCheckBox(t("filter_free"), palette=self._palette, parent=self)
        self.chk_free.setChecked(show_free)
        self.chk_free.toggled.connect(self._apply_filters)
        ctrl_row.addWidget(self.chk_free)
        ctrl_row.addStretch(1)

        btn_exp = QPushButton(esc_amp(t("expand_all")), self)
        btn_exp.setProperty("variant", "ghost")
        btn_exp.clicked.connect(lambda: self.tree.expandAll())
        ctrl_row.addWidget(btn_exp)

        btn_col = QPushButton(esc_amp(t("collapse_all")), self)
        btn_col.setProperty("variant", "ghost")
        btn_col.clicked.connect(lambda: self.tree.collapseAll())
        ctrl_row.addWidget(btn_col)
        root.addLayout(ctrl_row)

        # Tree view with custom Velvet LocationDelegate
        self.tree = QTreeView(self)
        self.tree.setModel(self.model)
        self._delegate = LocationDelegate(self._palette, self.tree)
        self.tree.setItemDelegate(self._delegate)
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setAnimated(True)
        self.tree.setIndentation(18)
        self.tree.setMouseTracking(True)
        self.tree.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
        root.addWidget(self.tree, 1)

        self.lbl_count = QLabel("", self)
        self.lbl_count.setProperty("role", "muted")
        root.addWidget(self.lbl_count)

        # Bottom action buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        btn_sel_shown = QPushButton(esc_amp(t("select_shown")), self)
        btn_sel_shown.setProperty("variant", "ghost")
        btn_sel_shown.clicked.connect(self._select_shown)
        btn_row.addWidget(btn_sel_shown)

        btn_clear = QPushButton(esc_amp(t("clear")), self)
        btn_clear.setProperty("variant", "ghost")
        btn_clear.clicked.connect(self._clear)
        btn_row.addWidget(btn_clear)

        if self._on_star_keys is not None:
            btn_star = QPushButton(esc_amp(t("picker_star")), self)
            btn_star.setProperty("variant", "ghost")
            btn_star.setIcon(vector_icon("star_filled", self._palette.WARN, 14))
            btn_star.setIconSize(QSize(14, 14))
            btn_star.clicked.connect(self._star_selected)
            btn_row.addWidget(btn_star)

        btn_row.addStretch(1)

        btn_cancel = QPushButton(esc_amp(t("cancel")), self)
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)

        btn_done = QPushButton(esc_amp(t("done")), self)
        btn_done.setProperty("variant", "primary")
        btn_done.clicked.connect(self.accept)
        btn_row.addWidget(btn_done)
        root.addLayout(btn_row)

        self._update_summary()

    def _select_region(self, reg: str) -> None:
        self._current_region = reg
        for r, btn in self._region_btns.items():
            btn.setProperty("active", "true" if r == reg else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._apply_filters()

    def _apply_filters(self) -> None:
        self.model.set_filters(
            region=self._current_region,
            free_only=self.chk_free.isChecked(),
            fav_only=self.chk_favs.isChecked(),
            query=self.entry_search.text(),
        )
        if self.entry_search.text().strip():
            self.tree.expandAll()
        self._update_summary()

    def _on_item_changed(self, item) -> None:
        self.model.handle_item_changed(item)
        self._update_summary()

    def _select_shown(self) -> None:
        self.model.select_shown()
        self._update_summary()

    def _clear(self) -> None:
        self.model.clear_selection()
        self._update_summary()

    def _star_selected(self) -> None:
        if not self._on_star_keys:
            return
        keys = set(self.model.selected_keys())
        locs = [loc for loc in self._locations if location_key(loc) in keys]
        if locs:
            self._on_star_keys(locs, True)
            self._client_favs.update(keys)
            self.model.set_data_source(self._locations, keys, self._client_favs)
            self._apply_filters()

    def _update_summary(self) -> None:
        sel = len(self.model.selected_keys())
        tot = len(self._locations)
        if sel == 0:
            self.lbl_count.setText(t("nothing_selected", total=tot))
        else:
            self.lbl_count.setText(t("n_selected", n=sel, total=tot))

    def selected_keys(self) -> set[str]:
        return self.model.selected_keys()

    def sync_selected_from_tree(self) -> set[str]:
        keys: set[str] = set()
        root = self.model.invisibleRootItem()
        for r in range(root.rowCount()):
            c_item = root.child(r)
            if c_item is None:
                continue
            for sr in range(c_item.rowCount()):
                s_item = c_item.child(sr)
                if s_item is not None and s_item.checkState() == Qt.CheckState.Checked:
                    lk = s_item.data(ROLE_LOC_KEY)
                    if lk:
                        keys.add(str(lk))
        return keys
