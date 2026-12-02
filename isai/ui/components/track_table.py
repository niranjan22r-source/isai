"""Shared sizing/artwork decoration for the library track tables."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView, QTableWidget, QTableWidgetItem

from services.library_database import TrackRecord
from ui.components.artwork import artwork_ready_connect, request_rounded_pixmap

ROW_HEIGHT = 54
HEADER_HEIGHT = 40
ARTWORK_SIZE = 38

_ART_ICON_ROLE = 0x0151  # UserRole+81, stores artwork key tuple


def configure_track_table(
    table,
    *,
    row_height: int = ROW_HEIGHT,
    artwork_size: int = ARTWORK_SIZE,
) -> None:
    """Apply the Atmospheric list rhythm without changing table semantics."""
    table.verticalHeader().setDefaultSectionSize(int(row_height))
    table.verticalHeader().setMinimumSectionSize(int(row_height))
    table.horizontalHeader().setFixedHeight(HEADER_HEIGHT)
    table.setIconSize(QSize(int(artwork_size), int(artwork_size)))
    table.setWordWrap(False)
    table.setShowGrid(False)


class TrackTableFiller(QObject):
    """Populate a track table in time-sliced batches.

    Building one ``QTableWidgetItem`` per cell is the dominant cost of a
    library page refresh (about 12k items for 2,000 tracks). Creating them all
    synchronously blocks the event loop for hundreds of milliseconds, which is
    visible as a stall when navigating to Songs/Favorites.

    Small tables are still filled synchronously so callers (and tests) always
    see a complete table right after ``fill`` returns. Large tables get the
    first screenful immediately and the rest in small batches on the event
    loop, so the page becomes usable at once.
    """

    SYNC_LIMIT = 200
    FIRST_BATCH = 40
    BATCH = 80
    RESUME_MS = 0

    def __init__(self, table: QTableWidget) -> None:
        super().__init__(table)
        self._table = table
        self._builder: Callable[[int], None] | None = None
        self._count = 0
        self._next = 0
        self._token = 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timeout)

    def fill(self, count: int, builder: Callable[[int], None]) -> None:
        """Reset the table and fill ``count`` rows using ``builder(row)``."""
        self.cancel()
        token = self._token
        self._builder = builder
        self._count = count
        self._next = 0

        table = self._table
        table.setUpdatesEnabled(False)
        try:
            # Important: do NOT set rowCount to the full `count` for large
            # tables. QTableWidget becomes catastrophically slow (effectively
            # quadratic) when adding items to a table with a large rowCount,
            # even if only a few rows are populated. Growing the rowCount as we
            # fill keeps each setItem cheap and the UI responsive.
            if count <= self.SYNC_LIMIT:
                table.setRowCount(count)
            else:
                table.setRowCount(0)
        finally:
            table.setUpdatesEnabled(True)

        if count <= self.SYNC_LIMIT:
            self._run(token, count)
        elif count:
            self._run(token, min(count, self.FIRST_BATCH))
            if self._next < count:
                self._timer.start(self.RESUME_MS)

    def cancel(self) -> None:
        self._token += 1
        self._timer.stop()
        self._builder = None

    def _run(self, token: int, end: int) -> None:
        builder = self._builder
        if builder is None or token != self._token:
            return
        table = self._table
        end = min(end, self._count)
        table.setUpdatesEnabled(False)
        try:
            # Grow the table to the batch boundary. This keeps rowCount close to
            # the number of populated rows, avoiding QTableWidget's
            # large-rowCount setItem slowdown.
            if end > table.rowCount():
                table.setRowCount(end)
            for row in range(self._next, end):
                if token != self._token:
                    return
                builder(row)
            self._next = end
            # Once fully built, ensure the final count is exact (it normally is).
            if self._next >= self._count and table.rowCount() != self._count:
                table.setRowCount(self._count)
        finally:
            try:
                table.setUpdatesEnabled(True)
            except RuntimeError:
                pass

    def _on_timeout(self) -> None:
        token = self._token
        end = min(self._count, self._next + self.BATCH)
        try:
            self._run(token, end)
        except RuntimeError:
            # The table was deleted (window closed) mid-fill.
            self.cancel()
            return
        if self._next < self._count:
            self._timer.start(self.RESUME_MS)


def _ensure_artwork_handler(table: QTableWidget) -> None:
    if getattr(table, "_artwork_handler", False):
        return

    # artwork key -> [(row, column), ...] of the items waiting for that pixmap.
    # The previous implementation scanned every cell of every row for each
    # decoded cover, which was O(rows x columns) per image and could freeze the
    # window for seconds on a large library.
    index: dict[tuple, list[tuple[int, int]]] = {}
    table._artwork_index = index

    def _on_ready(key, pixmap):
        if pixmap is None:
            return
        entries = index.get(key)
        if not entries:
            return
        icon = QIcon(pixmap)
        alive: list[tuple[int, int]] = []
        for position in entries:
            row, col = position
            try:
                item = table.item(row, col)
            except RuntimeError:
                continue
            if not isinstance(item, QTableWidgetItem):
                continue
            try:
                if item.data(_ART_ICON_ROLE) != key:
                    # Row was reused for another track; drop the stale entry.
                    continue
                item.setIcon(icon)
                alive.append(position)
            except RuntimeError:
                # Underlying C++ item was deleted by a table refresh.
                continue
        if alive:
            index[key] = alive
        else:
            index.pop(key, None)

    try:
        artwork_ready_connect(_on_ready)
        table._artwork_handler = True
        table._artwork_ready_slot = _on_ready  # keep ref
    except Exception:
        pass



@dataclass
class TrackCell:
    text: str = ""
    alignment: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    tooltip: str = ""
    user_role: object = None
    foreground: QColor | None = None
    icon: QIcon | None = None


@dataclass
class TrackRowData:
    cells: list[TrackCell] = field(default_factory=list)
    art_key: tuple | None = None
    art_col: int = -1


class TrackTableModel(QAbstractTableModel):
    """Lightweight model for large song tables.

    QTableWidget becomes pathologically slow at large row counts because
    setItem/rowCount cost scales badly. A model/view keeps row objects in
    Python and only renders visible cells.
    """

    def __init__(self, headers: list[str], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._headers = list(headers)
        self._rows: list[TrackRowData] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        if parent.isValid():
            return 0
        return len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        if parent.isValid():
            return 0
        return len(self._headers)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(self._headers):
            return self._headers[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = index.row()
        col = index.column()
        if not (0 <= row < len(self._rows)):
            return None
        rd = self._rows[row]
        if not (0 <= col < len(rd.cells)):
            return None
        cell = rd.cells[col]
        if role == Qt.ItemDataRole.DisplayRole:
            return cell.text
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(cell.alignment)
        if role == Qt.ItemDataRole.ToolTipRole:
            return cell.tooltip
        if role == Qt.ItemDataRole.UserRole:
            return cell.user_role
        if role == Qt.ItemDataRole.ForegroundRole:
            return cell.foreground
        if role == Qt.ItemDataRole.DecorationRole:
            return cell.icon
        return None

    def set_rows(self, rows: list[TrackRowData]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def clear(self) -> None:
        self.set_rows([])

    def row_data(self, row: int) -> TrackRowData | None:
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def set_icon(self, row: int, col: int, icon: QIcon) -> None:
        rd = self.row_data(row)
        if rd is None or not (0 <= col < len(rd.cells)):
            return
        rd.cells[col].icon = icon
        idx = self.index(row, col)
        self.dataChanged.emit(idx, idx, [Qt.ItemDataRole.DecorationRole])

    def cell(self, row: int, col: int) -> TrackCell | None:
        rd = self.row_data(row)
        if rd is None or not (0 <= col < len(rd.cells)):
            return None
        return rd.cells[col]


class _CellProxy:
    """Small compat shim for tests that do table.item(r,c).text()."""

    __slots__ = ("_cell",)

    def __init__(self, cell: TrackCell | None) -> None:
        self._cell = cell

    def text(self) -> str:
        return "" if self._cell is None else str(self._cell.text)

    def data(self, _role):
        return None if self._cell is None else self._cell.user_role


class TrackTableView(QTableView):
    """QTableView with a small QTableWidget-compat API used by tests/pages."""

    def __init__(self, columns: int = 0, parent=None) -> None:
        super().__init__(parent)
        self._model = TrackTableModel([""] * max(0, int(columns)), self)
        self.setModel(self._model)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setShowGrid(False)
        self.setAlternatingRowColors(False)
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setStretchLastSection(False)
        self.setSortingEnabled(False)
        self.setWordWrap(False)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._artwork_index: dict[tuple, list[tuple[int, int]]] = {}
        self._artwork_handler = False

    # ---- QTableWidget-compat API ----
    def setHorizontalHeaderLabels(self, labels: list[str]) -> None:  # noqa: N802
        self._model._headers = list(labels)
        self._model.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, max(0, len(labels) - 1))

    def horizontalHeaderItem(self, section: int):  # noqa: N802
        headers = self._model._headers
        if 0 <= section < len(headers):
            return _CellProxy(TrackCell(text=str(headers[section])))
        return None

    def rowCount(self) -> int:  # noqa: N802
        return self._model.rowCount()

    def columnCount(self) -> int:  # noqa: N802
        return self._model.columnCount()

    def setRowCount(self, count: int) -> None:  # noqa: N802
        # Compatibility for tests/code that clear tables. Prefer set_rows().
        rows = self._model._rows[: max(0, int(count))]
        while len(rows) < int(count):
            rows.append(TrackRowData(cells=[TrackCell() for _ in range(self._model.columnCount())]))
        self._model.set_rows(rows)

    def clearContents(self) -> None:  # noqa: N802
        self._model.clear()
        self._artwork_index.clear()

    def item(self, row: int, col: int):
        cell = self._model.cell(row, col)
        if cell is None:
            return None
        return _CellProxy(cell)

    def setItem(self, row: int, col: int, item) -> None:  # noqa: N802
        # Compatibility shim; not used by model-backed pages.
        rd = self._model.row_data(row)
        if rd is None or not (0 <= col < len(rd.cells)):
            return
        cell = rd.cells[col]
        try:
            cell.text = item.text()
        except Exception:
            pass
        try:
            cell.tooltip = item.toolTip()
        except Exception:
            pass
        try:
            cell.user_role = item.data(Qt.ItemDataRole.UserRole)
        except Exception:
            pass
        idx = self._model.index(row, col)
        self._model.dataChanged.emit(idx, idx)

    def selectRow(self, row: int) -> None:  # noqa: N802
        super().selectRow(row)

    def currentRow(self) -> int:  # noqa: N802
        idx = self.currentIndex()
        return idx.row() if idx.isValid() else -1

    def set_rows(self, rows: list[TrackRowData]) -> None:
        self._artwork_index.clear()
        self._model.set_rows(rows)

    def track_model(self) -> TrackTableModel:
        return self._model


def configure_track_view(
    table: TrackTableView | QTableWidget,
    *,
    row_height: int = ROW_HEIGHT,
    artwork_size: int = ARTWORK_SIZE,
) -> None:
    """Apply the Atmospheric list rhythm to table or model/view."""
    table.verticalHeader().setDefaultSectionSize(int(row_height))
    table.verticalHeader().setMinimumSectionSize(int(row_height))
    table.horizontalHeader().setFixedHeight(HEADER_HEIGHT)
    table.setIconSize(QSize(int(artwork_size), int(artwork_size)))
    table.setWordWrap(False)
    table.setShowGrid(False)


def reset_track_view_artwork(table: TrackTableView | QTableWidget) -> None:
    if isinstance(table, TrackTableView):
        table._artwork_index.clear()
        return
    reset_track_table_artwork(table)


def _ensure_view_artwork_handler(table: TrackTableView) -> None:
    if getattr(table, "_artwork_handler", False):
        return

    def _on_ready(key, pixmap):
        if pixmap is None:
            return
        entries = table._artwork_index.get(key)
        if not entries:
            return
        icon = QIcon(pixmap)
        model = table.track_model()
        alive: list[tuple[int, int]] = []
        for row, col in entries:
            rd = model.row_data(row)
            if rd is None or rd.art_key != key:
                continue
            model.set_icon(row, col, icon)
            alive.append((row, col))
        if alive:
            table._artwork_index[key] = alive
        else:
            table._artwork_index.pop(key, None)

    try:
        artwork_ready_connect(_on_ready)
        table._artwork_handler = True
        table._artwork_ready_slot = _on_ready
    except Exception:
        pass


def decorate_track_view_row(
    table: TrackTableView,
    row: int,
    title_column: int,
    track: TrackRecord,
    *,
    artwork_size: int = ARTWORK_SIZE,
) -> None:
    rd = table.track_model().row_data(row)
    if rd is None:
        return
    _ensure_view_artwork_handler(table)
    pixmap, key = request_rounded_pixmap(
        track.artwork_path,
        artwork_size,
        8,
        fallback_color="#6a738233",
        fallback_icon="note",
    )
    rd.art_key = key
    rd.art_col = title_column
    if key is not None:
        table._artwork_index.setdefault(key, []).append((row, title_column))
    if pixmap is not None:
        table.track_model().set_icon(row, title_column, QIcon(pixmap))


# Keep old name working for QTableWidget call sites.
def reset_track_table_artwork(table) -> None:
    """Drop pending artwork references before a table is rebuilt."""
    if isinstance(table, TrackTableView):
        table._artwork_index.clear()
        return
    index = getattr(table, "_artwork_index", None)
    if isinstance(index, dict):
        index.clear()


def decorate_track_row(
    table,
    row: int,
    title_column: int,
    track: TrackRecord,
    *,
    artwork_size: int = ARTWORK_SIZE,
) -> None:
    """Attach a cached/async rounded thumbnail to a table or view row."""
    if isinstance(table, TrackTableView):
        decorate_track_view_row(table, row, title_column, track, artwork_size=artwork_size)
        return
    item = table.item(row, title_column)
    if not isinstance(item, QTableWidgetItem):
        return
    _ensure_artwork_handler(table)
    pixmap, key = request_rounded_pixmap(
        track.artwork_path,
        artwork_size,
        8,
        fallback_color="#6a738233",
        fallback_icon="note",
    )
    if key is not None:
        item.setData(_ART_ICON_ROLE, key)
        index = getattr(table, "_artwork_index", None)
        if isinstance(index, dict):
            index.setdefault(key, []).append((row, title_column))
    if pixmap is not None:
        item.setIcon(QIcon(pixmap))
    item.setToolTip(track.file_path)
