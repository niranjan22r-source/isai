"""Horizontal, lazily populated artwork shelf."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QWidget

from core.theme_manager import ThemeColors
from services.library_database import TrackRecord
from ui.components.artwork import artwork_ready_connect
from ui.components.track_tile import TrackTile


class TrackShelf(QScrollArea):
    """A single-row shelf of artwork tiles with an intentional gutter."""

    def __init__(
        self,
        on_play: Callable[[list[TrackRecord], int], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("trackShelf")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedHeight(226)
        self._on_play = on_play
        self._tracks: list[TrackRecord] = []
        self._tiles: list[TrackTile] = []
        self._colors: ThemeColors | None = None
        self._signature: tuple | None = None
        # One connection per shelf instead of one per tile. Per-tile global
        # connections kept deleted tiles reachable and made every decoded cover
        # fan out to every tile that had ever existed.
        self._art_waiters: dict[object, list[TrackTile]] = {}
        artwork_ready_connect(self._on_artwork_ready)

        self._canvas = QWidget(self)
        self._canvas.setObjectName("shelfCanvas")
        self._row = QHBoxLayout(self._canvas)
        self._row.setContentsMargins(0, 0, 0, 4)
        self._row.setSpacing(12)
        self._row.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self._row.addStretch(1)
        self.setWidget(self._canvas)

    def set_tracks(self, tracks: Iterable[TrackRecord]) -> None:
        tracks = list(tracks)
        signature = tuple(
            (t.file_path, t.artwork_path, t.title, t.artist, t.duration)
            for t in tracks
        )
        if signature == self._signature and len(self._tiles) == len(tracks):
            # Track changes often leave a shelf unchanged (e.g. recently added).
            # Rebuilding identical tiles threw away widgets and re-decoded art.
            self._tracks = tracks
            return
        self._signature = signature
        self._tracks = tracks
        self._clear_tiles()
        if not self._tracks:
            return
        for index, track in enumerate(self._tracks):
            tile = TrackTile(
                title=track.title or "Unknown title",
                artist=track.artist or "Unknown artist",
                artwork_path=track.artwork_path,
                duration=track.duration,
                payload=track,
                parent=self._canvas,
            )
            tile.clicked.connect(lambda _tile, i=index: self._play_index(i))
            tile.double_clicked.connect(lambda _tile, i=index: self._play_index(i))
            if self._colors is not None:
                tile.refresh_theme(self._colors)
            self._tiles.append(tile)
            self._register_waiter(tile)
            self._row.insertWidget(self._row.count() - 1, tile)

    def _register_waiter(self, tile: TrackTile) -> None:
        key = getattr(tile, "_art_key", None)
        if key is not None:
            self._art_waiters.setdefault(key, []).append(tile)

    def _on_artwork_ready(self, key, pixmap) -> None:
        waiters = self._art_waiters.pop(key, None)
        if not waiters:
            return
        for tile in waiters:
            tile.apply_artwork(key, pixmap)

    def refresh_theme(self, colors: ThemeColors) -> None:
        self._colors = colors
        self._art_waiters.clear()
        for tile in list(self._tiles):
            tile.refresh_theme(colors)
            self._register_waiter(tile)

    def _clear_tiles(self) -> None:
        self._art_waiters.clear()
        for tile in self._tiles:
            self._row.removeWidget(tile)
            tile.setParent(None)
            tile.deleteLater()
        self._tiles.clear()

    def _play_index(self, index: int) -> None:
        if self._on_play is not None and 0 <= index < len(self._tracks):
            self._on_play(self._tracks, index)
