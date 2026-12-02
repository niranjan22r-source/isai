"""Recently Played page: real playback history from the library database."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QSizePolicy,
    QWidget,
)

from core.theme_manager import ThemeColors, ThemeManager
from services.audio_engine import AudioEngine
from services.library_database import LibraryDatabase, TrackRecord
from ui.components.empty_state import EmptyState
from ui.components.track_table import (
    TrackCell,
    TrackRowData,
    TrackTableView,
    configure_track_view,
    decorate_track_row,
    reset_track_table_artwork,
)
from ui.pages.base_page import BasePage, page_loads_deferred
from ui.player_bar import format_time


class RecentlyPlayedPage(BasePage):
    def __init__(
        self,
        theme_manager: ThemeManager,
        library_db: LibraryDatabase,
        audio_engine: AudioEngine,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("Recently Played", "Pick up where you left off.", parent=parent)
        self._theme_manager = theme_manager
        self._db = library_db
        self._engine = audio_engine
        self._tracks: list[TrackRecord] = []

        self.table = TrackTableView(4, self)
        self.table.setObjectName("recentTable")
        self.table.setHorizontalHeaderLabels(["Title", "Artist", "Album", "Duration"])
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        configure_track_view(self.table)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.doubleClicked.connect(self._play_selected)
        self.table.setMinimumHeight(300)
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.body.addWidget(self.table, 1)

        self.empty_state = EmptyState(
            "recent",
            "Nothing played yet",
            "Tracks you listen to from your library will appear here.",
            parent=self,
        )
        self.empty_state.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.body.addWidget(self.empty_state, 1)
        self.refresh_theme(theme_manager.colors)
        if page_loads_deferred():
            self._library_dirty = True
        else:
            self.refresh_library()

    def refresh_library(self) -> None:
        try:
            self._tracks = self._db.get_recently_played(limit=100)
        except Exception:
            self._tracks = []
        reset_track_table_artwork(self.table)
        tracks = self._tracks
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        rows: list[TrackRowData] = []
        for track in tracks:
            values = (track.title, track.artist, track.album, format_time(track.duration))
            cells = []
            for col, value in enumerate(values):
                cells.append(
                    TrackCell(
                        text=str(value),
                        alignment=right if col == 3 else left,
                        tooltip=str(value),
                    )
                )
            rows.append(TrackRowData(cells=cells))
        self.table.set_rows(rows)
        for row_idx, track in enumerate(tracks):
            decorate_track_row(self.table, row_idx, 0, track)
        has = bool(self._tracks)
        self.table.setVisible(has)
        self.empty_state.setVisible(not has)

    def _play_selected(self) -> None:
        row = self.table.currentRow()
        if not 0 <= row < len(self._tracks):
            return
        track = self._tracks[row]
        self._engine.open_files([track], autoplay=True)

    def refresh_theme(self, colors: ThemeColors) -> None:
        self.empty_state.refresh_theme(colors)
