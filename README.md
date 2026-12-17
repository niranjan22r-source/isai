# ISAI

A lightweight, fully offline music player for the desktop, written in Python.
Warm dark interface, with a background that takes its colour from the album art of the song that is playing.

> *Your music. Your space.*

---

## Features

| Area | What you get |
|---|---|
| **Library** | Add files or whole folders (including sub-folders), drag and drop, background scanning, tags and duration read with `mutagen`. |
| **Browse** | Songs, Albums, Artists, Folders, Playlists, Favorites and Recently Played. Albums and artists are shown as cards with real cover art. |
| **Home** | Time-of-day greeting, library statistics, and rows for Recently played, Recently added and Albums. |
| **Now Playing** | Large cover art with title, artist and album, next to the lyrics panel. |
| **Player bar** | Shuffle, previous, play/pause, next, repeat (off / all / one), seek bar, volume with mute, favorite button, queue and lyrics buttons. |
| **Queue** | "Play next" and "Add to queue" from any song, album, artist or folder. A queue window shows what is playing and what comes next. |
| **Lyrics** | Load `.lrc` files by hand, with synced highlighting that follows the song. Click a line to jump to it. Plain-text lyrics are supported too. |
| **Playlists** | Create, rename, delete, add songs from the right-click menu. |
| **Extras** | Playback speed (0.5x to 2x), sleep timer (15 / 30 / 45 / 60 minutes or end of current track), collapsible sidebar. |
| **Memory** | Library, favorites, playlists, history, volume, shuffle, repeat, window size and the last song with its position are saved and restored. |

### Dynamic background

The window background is tinted with the dominant colour of the current cover art and fades smoothly when the song changes. A song without art (or nothing playing) gets a warm brown. Turn it off in **Settings → Appearance**.

---

## Installation

Requires **Python 3.9 or newer**.

```bash
pip install PySide6 mutagen
```

Run it:

```bash
python isai_player.py
```

You can also pass files or folders to open and play straight away:

```bash
python isai_player.py ~/Music
python isai_player.py "song.mp3"
```

---

## Getting started

1. Start ISAI and click **Add music** (or use **Settings → Add folder…**, or drag a folder onto the window).
2. Wait a moment while your library is scanned. Songs appear as they are found.
3. Open **Songs**, **Albums** or **Artists** and double-click a song to play it.

---

## Supported formats

`mp3`, `flac`, `wav`, `ogg`, `oga`, `opus`, `m4a`, `aac`, `wma`, `aif`, `aiff`, `mp4` (audio).

Files that cannot be read as audio are skipped during scanning, and the number skipped is shown when the scan finishes.

---

## Lyrics (.lrc)

1. Play a song and open **Now Playing** (sidebar, the lyrics button in the bottom bar, or `Ctrl+Y`).
2. Click **Load .lrc file…** and pick the lyrics file. You can also drag a `.lrc` file onto the window while the song is playing.
3. The current line is highlighted and scrolls into view. Click any line to seek to it.

Details:

- Supports several timestamps on one line, the `[offset:]` tag, and word-level tags (which are ignored for display).
- Files in UTF-8 or UTF-16 load correctly, including Tamil and other non-Latin scripts.
- A file with no timestamps is shown as plain text.
- The link between a song and its lyrics file is remembered. **Remove** unlinks it.
- If a `.lrc` file with the same name sits next to the song, it loads automatically. This can be turned off in **Settings → Lyrics**.

---

## Keyboard shortcuts

| Key | Action |
|---|---|
| `Space` | Play / pause |
| `Ctrl + →` / `Ctrl + ←` | Next / previous |
| `Shift + →` / `Shift + ←` | Seek forward / back 5 seconds |
| `Ctrl + ↑` / `Ctrl + ↓` | Volume up / down |
| `M` | Mute |
| `Ctrl + S` / `Ctrl + R` | Shuffle / repeat |
| `Ctrl + L` | Add or remove the current song from Favorites |
| `Ctrl + F` | Search |
| `Ctrl + Y` | Now Playing and lyrics |
| `Ctrl + Q` | Queue |
| `Ctrl + O` / `Ctrl + Shift + O` | Add files / add folder |
| `Enter` | Play the selected song |
| `Delete` | Remove the selected song (from the playlist, favorites or library, depending on the page) |
| `Esc` | Go back / clear search |

The keyboard media keys (play, next, previous) work while the ISAI window is focused.

---

## Behaviour notes

- **Previous** restarts the song if more than 3 seconds have played; otherwise it goes back through your play history. This also works with shuffle.
- **Shuffle** plays every song once, starting with the current one, and reshuffles when Repeat All loops.
- **Missing or damaged files** are skipped with a message. After several failures in a row, playback stops instead of looping forever.
- **Removing a song from the library** never deletes the file on disk.

---

## Settings

| Setting | Default | Description |
|---|---|---|
| Resume last song | On | Reopens the last song at its saved position (paused). |
| Background follows album art | On | Dynamic background colour. |
| Hide website tags | Off | Hides tags such as `- MassTamilan.com` or `:: isaiwave.com` in titles, artists and albums. The files and the saved data are not changed. |
| Auto-load `.lrc` next to song | On | Loads a same-named lyrics file automatically. |
| Playback speed | 1x | 0.5x to 2x. |

The Settings page also has **Remove missing files** and **Clear listening history**.

---

## Where your data is stored

Everything is kept in one JSON file:

| System | Location |
|---|---|
| Linux | `~/.config/isai-player/state.json` |
| Windows | `%APPDATA%\isai-player\state.json` |
| macOS | `~/Library/Application Support/isai-player/state.json` |

If you used the earlier "Pulse" build, your library is copied over automatically the first time ISAI starts.
If the file is ever damaged, it is renamed to `state.bak` and ISAI starts with an empty library.

---

## Troubleshooting

**The window does not open on Linux (error about the "xcb" plugin).**
Install the missing system library, for example on Debian, Ubuntu or Zorin:

```bash
sudo apt install libxcb-cursor0
```

**No sound.**
Check that a default audio output device is available and not muted. ISAI uses the system default output.

**A file will not play.**
Some codecs may not be supported on your system. The message at the bottom of the window shows the reason.

**Songs show the wrong title or artist.**
ISAI shows the tags stored inside the files. Fix them with a tag editor, then remove and re-add the songs. Website tags can be hidden in **Settings**.

---

## Limitations

- There is **no equalizer**. The audio engine used (Qt Multimedia) cannot change the sound itself.
- Playlists cannot be reordered by dragging.
- System-wide media keys and desktop media controls (MPRIS) are not supported.

---

## Built with

- [Python](https://www.python.org/)
- [PySide6](https://doc.qt.io/qtforpython-6/) (Qt 6) for the interface and audio playback
- [mutagen](https://mutagen.readthedocs.io/) for reading tags, durations and cover art
