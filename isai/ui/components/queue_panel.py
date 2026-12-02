"""Atmospheric queue panel backed entirely by the authoritative QueueManager."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.theme_manager import ThemeColors, ThemeManager
from services.audio_engine import AudioEngine
from services.queue_manager import QueueItem
from ui.components.artwork import artwork_ready_connect
from ui.components.queue_row import QueueRow

# Building thousands of row widgets in one go blocks the event loop. Rows are
# added in small batches so the panel stays responsive with very large queues.
_BATCH_SIZE = 15
_FIRST_BATCH = 15
_SYNC_BUILD_LIMIT = 60
_RESUME_MS = 1


class QueuePanel(QFrame):
    """Right-side queue panel with readable rows and stable ordering."""

    def __init__(
        self,
        theme_manager: ThemeManager,
        audio_engine: AudioEngine,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("queuePanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumWidth(330)
        self.setMaximumWidth(430)
        self._theme_manager = theme_manager
        self._colors = theme_manager.colors
        self._engine = audio_engine
        self._items: list[QueueItem] = []
        self._last_signature: tuple | None = None
        self._last_structure: tuple | None = None
        self._rows: list = []
        self._current_row_index = -1
        self._dirty = False
        self._build_token = 0
        self._pending_items: list[QueueItem] = []
        self._pending_index = -1
        self._pending_selection = None
        self._pending_selection_row: int | None = None
        self._building = False
        self._art_waiters: dict[object, list[QueueRow]] = {}
        artwork_ready_connect(self._on_artwork_ready)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 16)
        layout.setSpacing(12)

        header = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(1)
        self.title_label = QLabel("Queue", self)
        self.title_label.setObjectName("sectionTitle")
        title_col.addWidget(self.title_label)
        self.count_label = QLabel("", self)
        self.count_label.setObjectName("countLabel")
        title_col.addWidget(self.count_label)
        header.addLayout(title_col)
        header.addStretch(1)
        self.clear_btn = QPushButton("Clear", self)
        self.clear_btn.setObjectName("linkButton")
        self.clear_btn.clicked.connect(self._clear_queue)
        header.addWidget(self.clear_btn)
        layout.addLayout(header)

        self.now_label = QLabel("NOW PLAYING", self)
        self.now_label.setObjectName("sectionHint")
        layout.addWidget(self.now_label)
        self.current_label = QLabel("Nothing playing", self)
        self.current_label.setObjectName("queueCurrentLabel")
        self.current_label.setWordWrap(True)
        layout.addWidget(self.current_label)

        self.up_next_label = QLabel("UP NEXT", self)
        self.up_next_label.setObjectName("sectionHint")
        layout.addWidget(self.up_next_label)

        self.list = QListWidget(self)
        self.list.setObjectName("queueList")
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        # Ordering is owned by QueueManager; drag is deliberately disabled so
        # the list can never drift from the model.
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)
        self.list.doubleClicked.connect(self._play_selected)
        self.list.setSpacing(1)
        self.list.verticalScrollBar().valueChanged.connect(self._on_list_scrolled)
        layout.addWidget(self.list, 1)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.play_btn = QPushButton("Play", self)
        self.play_btn.setObjectName("secondaryButton")
        self.play_btn.clicked.connect(self._play_selected)
        self.up_btn = QPushButton("Move up", self)
        self.up_btn.setObjectName("secondaryButton")
        self.up_btn.clicked.connect(lambda: self._move_selected(-1))
        self.down_btn = QPushButton("Move down", self)
        self.down_btn.setObjectName("secondaryButton")
        self.down_btn.clicked.connect(lambda: self._move_selected(1))
        self.remove_btn = QPushButton("Remove", self)
        self.remove_btn.setObjectName("secondaryButton")
        self.remove_btn.clicked.connect(self._remove_selected)
        for button in (self.play_btn, self.up_btn, self.down_btn, self.remove_btn):
            actions.addWidget(button)
        layout.addLayout(actions)

        self.empty_label = QLabel(
            "The queue is empty.\nPlay a song or add tracks to build one.",
            self,
        )
        self.empty_label.setObjectName("pageSubtitle")
        self.empty_label.setWordWrap(True)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty_label)

        self._engine.queue_changed.connect(self._on_queue_auto_refresh)
        self._engine.track_changed.connect(self._on_queue_auto_refresh)
        self.refresh_theme(theme_manager.colors)
        self.refresh_queue()

    # --------------------------------------------------------------- rendering

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        if self._dirty:
            self.refresh_queue()

    def _on_queue_auto_refresh(self, *_args) -> None:
        # Never rebuild a hidden panel. Opening it triggers the build once.
        if not self.isVisible():
            self._dirty = True
            self._update_labels()
            return
        self.refresh_queue()

    def _update_labels(self) -> None:
        qm = self._engine.queue_manager
        items = list(qm.items)
        self._items = items
        current = qm.current_item
        if current is None:
            self.current_label.setText("Nothing playing")
        else:
            artist = current.artist or "Unknown artist"
            self.current_label.setText(f"{current.title} — {artist}")
        count = len(items)
        self.count_label.setText(f"{count} track{'s' if count != 1 else ''}")

    def refresh_queue(self) -> None:
        qm = self._engine.queue_manager
        items = list(qm.items)
        current_index = qm.current_index
        current = qm.current_item
        self._items = items
        self._dirty = False

        if current is None:
            self.current_label.setText("Nothing playing")
        else:
            artist = current.artist or "Unknown artist"
            self.current_label.setText(f"{current.title} — {artist}")

        count = len(items)
        self.count_label.setText(f"{count} track{'s' if count != 1 else ''}")

        # Fast path: the queue contents and theme are unchanged, only the
        # current position moved. Rebuilding thousands of row widgets here
        # is what used to stall track changes, so update rows in place.
        structure = (
            tuple(i.queue_id for i in items),
            self._colors.bg,
            self._colors.surface_alt,
        )
        if (
            structure == self._last_structure
            and len(self._rows) == count
            and not self._pending_items
        ):
            self._apply_current_row(current_index)
            return

        if structure == self._last_structure and self._pending_items:
            # The queue is still being filled lazily. Only move the highlight
            # and make sure the newly current row gets built.
            self._pending_index = current_index
            if current_index >= len(self._rows) and current_index < _SYNC_BUILD_LIMIT:
                self._build_batch(
                    self._build_token,
                    min(current_index + 1, _SYNC_BUILD_LIMIT),
                )
            else:
                self._apply_current_row(current_index)
            return

        self._last_structure = structure
        self._last_signature = (structure[0], current_index)
        self._start_build(items, current_index)

    def _start_build(self, items: list[QueueItem], current_index: int) -> None:
        self._build_token += 1
        token = self._build_token
        selected_id = None
        selected_row = self.list.currentRow()
        if 0 <= selected_row < len(self._items):
            selected_id = self._items[selected_row].queue_id
        self._pending_selection = selected_id
        self._pending_selection_row = selected_row
        self._pending_index = current_index
        self._rows = []
        self._current_row_index = -1
        self._art_waiters.clear()
        # Clear before publishing the new pending list: changing the list
        # contents emits scrollbar signals, and those must not start a build
        # against a half-cleared widget.
        self._pending_items = []
        self._building = True
        try:
            self.list.clear()
        finally:
            self._building = False
        self._pending_items = list(items)

        has = bool(items)
        self.list.setVisible(has)
        self.empty_label.setVisible(not has)
        self.up_next_label.setVisible(has)
        for button in (self.play_btn, self.up_btn, self.down_btn, self.remove_btn):
            button.setEnabled(has)
        self.clear_btn.setEnabled(has)

        if not items:
            self._pending_items = []
            return
        if len(items) <= _SYNC_BUILD_LIMIT:
            self._build_batch(token, len(items))
        else:
            # Large queues are built lazily. Defer the first batch so clicking a
            # track never blocks on queue-row widget creation.
            initial = _FIRST_BATCH
            if 0 <= current_index < _FIRST_BATCH * 2:
                initial = min(current_index + 8, _SYNC_BUILD_LIMIT)
            QTimer.singleShot(0, lambda t=token, e=initial: self._build_batch(t, e))

    def _build_batch(self, token: int, end: int) -> None:
        if token != self._build_token or self._building:
            # Adding items moves the scrollbar, which emits valueChanged. Without
            # this guard the scroll handler re-entered the build and cleared the
            # rows it had just created.
            return
        self._building = True
        try:
            self._build_batch_inner(token, end)
        finally:
            self._building = False

    def _build_batch_inner(self, token: int, end: int) -> None:
        items = self._pending_items
        end = min(len(items), end)
        start = len(self._rows)
        for i in range(start, end):
            item = items[i]
            lw = QListWidgetItem()
            lw.setData(Qt.ItemDataRole.UserRole, item.queue_id)
            lw.setToolTip(str(item.path))
            lw.setSizeHint(QSize(0, QueueRow.ROW_HEIGHT))
            self.list.addItem(lw)
            row = QueueRow(
                item,
                i,
                i == self._pending_index,
                self._colors,
                parent=self.list,
            )
            self.list.setItemWidget(lw, row)
            self._rows.append(row)
            key = getattr(row, "art_key", None)
            if key is not None:
                self._art_waiters.setdefault(key, []).append(row)
        if end < len(items):
            self._schedule_extend()
            return
        self._pending_items = []
        self._current_row_index = self._pending_index
        if self._pending_selection_row is not None:
            if 0 <= self._pending_selection_row < len(self._rows):
                self.list.setCurrentRow(self._pending_selection_row)
            elif self._pending_selection is not None:
                for i, item in enumerate(items):
                    if item.queue_id == self._pending_selection:
                        self.list.setCurrentRow(i)
                        break
        self._pending_selection = None
        self._pending_selection_row = None

    def _schedule_extend(self) -> None:
        if not self._pending_items:
            return
        if not self.list.isVisible():
            return
        QTimer.singleShot(_RESUME_MS, self._extend_if_needed)

    def _extend_if_needed(self) -> None:
        if not self._pending_items or not self.list.isVisible():
            return
        bar = self.list.verticalScrollBar()
        # If the built rows do not fill the viewport yet there is no scrollbar
        # to react to, so keep topping up to a screenful.
        if bar.maximum() == 0 and len(self._rows) < _SYNC_BUILD_LIMIT:
            self._build_batch(self._build_token, len(self._rows) + _BATCH_SIZE)

    def _on_list_scrolled(self, value: int) -> None:
        if not self._pending_items:
            return
        bar = self.list.verticalScrollBar()
        if value >= bar.maximum() - 4:
            self._build_batch(self._build_token, len(self._rows) + _BATCH_SIZE)

    def _apply_current_row(self, current_index: int) -> None:
        previous = self._current_row_index
        for i in (previous, current_index):
            if 0 <= i < len(self._rows):
                try:
                    self._rows[i].set_current(i == current_index, i)
                except RuntimeError:
                    continue
                except Exception:
                    pass
        self._current_row_index = current_index

    def _on_artwork_ready(self, key, pixmap) -> None:
        waiters = self._art_waiters.pop(key, None)
        if not waiters:
            return
        for row in waiters:
            row.set_artwork(key, pixmap)

    # ---------------------------------------------------------------- actions

    def _selected_queue_id(self) -> int | None:
        row = self.list.currentRow()
        if row < 0 or row >= len(self._items):
            return None
        return self._items[row].queue_id

    def _play_selected(self) -> None:
        qid = self._selected_queue_id()
        if qid is not None:
            self._engine.skip_to_queue_id(qid, autoplay=True)

    def _remove_selected(self) -> None:
        qid = self._selected_queue_id()
        if qid is None:
            return
        # AudioEngine listens to QueueManager.current_changed and loads/stops
        # as needed, so the panel never needs to touch engine internals.
        self._engine.queue_manager.remove_from_queue(qid)
        self.refresh_queue()

    def _clear_queue(self) -> None:
        self._engine.stop()
        self._engine.queue_manager.clear_queue()
        self.refresh_queue()

    def _move_selected(self, delta: int) -> None:
        row = self.list.currentRow()
        if row < 0:
            return
        new_row = row + delta
        if not (0 <= new_row < len(self._items)):
            return
        if self._engine.queue_manager.move_queue_item(row, new_row):
            self.refresh_queue()
            self.list.setCurrentRow(new_row)

    # ------------------------------------------------------------------ theme

    def refresh_theme(self, colors: ThemeColors) -> None:
        self._colors = colors
        self.refresh_queue()
