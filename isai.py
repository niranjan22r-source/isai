#!/usr/bin/env python3
"""
ISAI - a lightweight, offline music player (warm, Spotify-inspired UI).

Install:   pip install PySide6 mutagen
Run:       python isai_player.py [files or folders...]

Keyboard
  Space            play / pause          Ctrl+Right / Ctrl+Left   next / previous
  Shift+Right/Left seek +/- 5 s          Ctrl+Up / Ctrl+Down      volume +/- 5
  M                mute                  Ctrl+S / Ctrl+R          shuffle / repeat
  Ctrl+L           like current track    Ctrl+F                   search
  Ctrl+O / Ctrl+Shift+O  add files / folder   Ctrl+Q queue   Ctrl+Y now playing & lyrics
  Enter            play selected         Delete   remove selected   Esc  back
"""
from __future__ import annotations

import base64
import bisect
import functools
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import time
import zlib
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

try:
    import mutagen
    from mutagen import flac as mflac
    from PySide6.QtCore import (QAbstractTableModel, QByteArray, QEvent, QModelIndex, QPointF, QRect,
                                QRectF, QSize, Qt, QThread, QTimer, QUrl, QVariantAnimation, Signal)
    from PySide6.QtGui import (QActionGroup, QColor, QDesktopServices, QFont, QFontMetrics, QIcon,
                               QKeySequence, QLinearGradient, QPainter, QPainterPath, QPalette, QPen,
                               QPixmap, QPolygonF, QShortcut)
    from PySide6.QtMultimedia import QAudio, QAudioOutput, QMediaPlayer
    from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox,
                                   QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QInputDialog,
                                   QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMainWindow,
                                   QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSlider,
                                   QStackedWidget, QStyle, QStyledItemDelegate, QTableView, QToolButton,
                                   QVBoxLayout, QWidget)
except ImportError as exc:  # pragma: no cover
    sys.exit(f"Missing dependency ({exc}).\nInstall with:  pip install PySide6 mutagen")

APP = "ISAI"
ACCENT, ACCENT_HI = "#d9a35b", "#ebbb78"
TEXT, MUTED, DIM = "#f3e9dc", "#9d9185", "#6b6157"
BG, SIDE, CARD, BORDER = "#0d0a08", "#100c09", "#1a1510", "#2a2219"
SEL, HOVER = "#261d14", "#1b1611"
AUDIO_EXT = {".mp3", ".flac", ".wav", ".ogg", ".oga", ".opus", ".m4a", ".aac",
             ".wma", ".aif", ".aiff", ".mp4"}
FILE_FILTER = "Audio files (" + " ".join("*" + e for e in sorted(AUDIO_EXT)) + ");;All files (*)"


# ───────────────────────────── helpers ─────────────────────────────
def data_dir() -> Path:
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA", Path.home()))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    d = base / "isai-player"
    if not d.exists():
        d.mkdir(parents=True, exist_ok=True)
        old = base / "pulse-player" / "state.json"       # carry over a library made with the earlier "Pulse" build
        if old.exists():
            try:
                shutil.copy2(old, d / "state.json")
            except Exception:
                pass
    return d


def fmt_time(ms) -> str:
    s = max(0, int(ms // 1000))
    h, r = divmod(s, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_total(ms) -> str:
    m = int(ms // 60000)
    h, m = divmod(m, 60)
    if h:
        return f"{h} hr {m} min"
    return f"{m} min" if m else f"{int(ms // 1000)} sec"


def reveal_in_folder(path: str):
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))
    except Exception:
        pass


def greeting() -> str:
    h = datetime.now().hour
    return "GOOD MORNING" if h < 12 else "GOOD AFTERNOON" if h < 17 else "GOOD EVENING"


# ───────────────────────────── metadata ─────────────────────────────
_TLD = r"(?:com|dev|net|in|org|co|info|me|xyz|club|tv|cc|io|site|online|app|fm|ws)"
_SITES = (r"(?:masstamilan|isaiwave|isaimini|starmusiq|naasongs|tamilwire|sensongs|kuttyweb|tamilmp3|"
          r"songsmp3|jiosaavn|pagalworld|djmaza|mr-?jatt)")
_SEP = r"(?:[-–—|~]|::|:)"
_CLEAN_RE = re.compile(
    rf"\s*{_SEP}\s*(?:www\.)?(?:[\w\-]+\.)+{_TLD}\s*$"
    rf"|\s*{_SEP}\s*{_SITES}[\w.\-]*\s*$"
    rf"|\s*[\[(]\s*(?:www\.)?(?:[\w\-]+\.)+{_TLD}\s*[\])]\s*$"
    rf"|\s*www\.(?:[\w\-]+\.)+{_TLD}\s*$"
    rf"|\s+{_SITES}[\w.\-]*\s*$", re.I)


def clean_text(s: str) -> str:
    """Strip trailing download-site tags such as ' - MassTamilan.com' or ' :: isaiwave.com'."""
    out = s
    for _ in range(3):
        n = _CLEAN_RE.sub("", out).strip(" -–—|:~")
        if n == out:
            break
        out = n
    return out or s


def read_meta(path: str):
    """Return metadata dict or None if the file cannot be parsed as audio."""
    f = None
    for easy in (True, False):
        try:
            f = mutagen.File(path, easy=easy)
        except Exception:
            f = None
        if f is not None and getattr(f, "info", None) is not None:
            break
    if f is None or getattr(f, "info", None) is None:
        return None
    alt = {"title": ("TIT2", "\xa9nam"), "artist": ("TPE1", "\xa9ART"), "albumartist": ("TPE2", "aART"),
           "album": ("TALB", "\xa9alb"), "tracknumber": ("TRCK",)}

    def tag(key):
        try:
            v = f.get(key)
            if v:
                return str(v[0]).strip()
        except Exception:
            pass
        for k in alt.get(key, ()):
            try:
                v = f.get(k)
                if v:
                    t = getattr(v, "text", v)
                    return str(t[0] if isinstance(t, (list, tuple)) else t).strip()
            except Exception:
                continue
        return ""

    try:
        track = int(tag("tracknumber").split("/")[0])
    except Exception:
        track = 0
    length = float(getattr(f.info, "length", 0) or 0)
    return {
        "title": tag("title") or Path(path).stem,
        "artist": tag("artist") or tag("albumartist") or "Unknown Artist",
        "album": tag("album") or "Unknown Album",
        "duration": int(length * 1000),
        "added": time.time(),
        "track": track,
    }


def split_artists(s: str):
    """'A, B & C' -> ['A', 'B', 'C'] (falls back to the raw string)."""
    parts = [x.strip() for x in re.split(r"\s*(?:,|;|&|/|\bfeat\.?|\bft\.?)\s*", s or "", flags=re.I)]
    parts = [x for x in parts if x]
    return list(dict.fromkeys(parts)) or [s or "Unknown Artist"]


_TS = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
_META = re.compile(r"^\[[A-Za-z#]+:[^\]]*\]$")


def read_text_file(path: str) -> str:
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


def parse_lrc(text: str):
    """Return (lines, synced). lines = [(ms, text)]; plain text gets ms=0 and synced=False."""
    offset, out, plain = 0, [], []
    for raw in text.replace("\ufeff", "").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        mo = re.match(r"^\[offset:\s*([+-]?\d+)\s*\]$", raw, re.I)
        if mo:
            offset = int(mo.group(1))
            continue
        stamps = list(_TS.finditer(raw))
        if not stamps:
            if not _META.match(raw):
                plain.append(raw)
            continue
        body = re.sub(r"<\d+:\d+(?:[.:]\d+)?>", "", _TS.sub("", raw)).strip()
        for m in stamps:
            frac = m.group(3) or "0"
            ms = int(m.group(1)) * 60000 + int(m.group(2)) * 1000 + int(frac.ljust(3, "0")[:3])
            out.append((max(0, ms - offset), body))
    if out:
        out.sort(key=lambda x: x[0])
        return out, True
    return [(0, t) for t in plain], False


def read_cover_bytes(path: str):
    try:
        f = mutagen.File(path)
        if f is not None:
            pics = getattr(f, "pictures", None)
            if pics:
                return pics[0].data
            t = f.tags
            if t is not None:
                if hasattr(t, "getall"):
                    apic = t.getall("APIC")
                    if apic:
                        return apic[0].data
                if "covr" in t:
                    return bytes(t["covr"][0])
                mbp = t.get("metadata_block_picture") if hasattr(t, "get") else None
                if mbp:
                    return mflac.Picture(base64.b64decode(mbp[0])).data
    except Exception:
        pass
    d = os.path.dirname(path)
    for n in ("cover", "folder", "front", "album"):
        for e in (".jpg", ".jpeg", ".png"):
            p = os.path.join(d, n + e)
            if os.path.isfile(p):
                try:
                    return Path(p).read_bytes()
                except Exception:
                    pass
    return None


# ───────────────────────────── icons ─────────────────────────────
def _glyph(p: QPainter, name: str, c: QColor, extra: str):
    pen = QPen(c, 2)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    fill = lambda: (p.setPen(Qt.NoPen), p.setBrush(c))
    stroke = lambda: (p.setPen(pen), p.setBrush(Qt.NoBrush))
    poly = lambda *pts: p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))

    if name == "play":
        fill(); poly((7, 4), (20, 12), (7, 20))
    elif name == "pause":
        fill(); p.drawRoundedRect(QRectF(6, 4, 4.2, 16), 1, 1); p.drawRoundedRect(QRectF(13.8, 4, 4.2, 16), 1, 1)
    elif name == "next":
        fill(); poly((5, 5), (16, 12), (5, 19)); p.drawRoundedRect(QRectF(17, 5, 2.6, 14), 1, 1)
    elif name == "prev":
        fill(); poly((19, 5), (8, 12), (19, 19)); p.drawRoundedRect(QRectF(4.4, 5, 2.6, 14), 1, 1)
    elif name in ("heart", "heart_on"):
        path = QPainterPath()
        path.moveTo(12, 20.5)
        path.cubicTo(5, 15.5, 2.5, 12, 2.5, 8.5)
        path.cubicTo(2.5, 5.5, 4.8, 3.5, 7.4, 3.5)
        path.cubicTo(9.4, 3.5, 11, 4.6, 12, 6.2)
        path.cubicTo(13, 4.6, 14.6, 3.5, 16.6, 3.5)
        path.cubicTo(19.2, 3.5, 21.5, 5.5, 21.5, 8.5)
        path.cubicTo(21.5, 12, 19, 15.5, 12, 20.5)
        fill() if name == "heart_on" else stroke()
        p.drawPath(path)
    elif name in ("vol", "mute"):
        fill(); poly((3, 9.5), (7, 9.5), (12, 5), (12, 19), (7, 14.5), (3, 14.5))
        stroke()
        if name == "vol":
            p.drawArc(QRectF(8, 7, 9, 10), -55 * 16, 110 * 16)
            p.drawArc(QRectF(5, 3.5, 15, 17), -55 * 16, 110 * 16)
        else:
            p.drawLine(QPointF(16, 9.5), QPointF(21.5, 14.5))
            p.drawLine(QPointF(21.5, 9.5), QPointF(16, 14.5))
    elif name == "shuffle":
        stroke()
        a = QPainterPath(); a.moveTo(3, 7); a.lineTo(7, 7); a.cubicTo(13, 7, 11, 17, 17, 17); a.lineTo(18.5, 17)
        b = QPainterPath(); b.moveTo(3, 17); b.lineTo(7, 17); b.cubicTo(13, 17, 11, 7, 17, 7); b.lineTo(18.5, 7)
        p.drawPath(a); p.drawPath(b)
        fill(); poly((18, 14), (22.5, 17), (18, 20)); poly((18, 4), (22.5, 7), (18, 10))
    elif name == "repeat":
        stroke(); p.drawRoundedRect(QRectF(4, 6.5, 16, 11), 4, 4)
        fill(); poly((14.5, 3.5), (19.5, 6.5), (14.5, 9.5)); poly((9.5, 14.5), (4.5, 17.5), (9.5, 20.5))
        if extra == "one":
            f = QFont(); f.setBold(True); f.setPixelSize(8); p.setFont(f); p.setPen(c)
            p.drawText(QRectF(8, 8.5, 8, 7), Qt.AlignCenter, "1")
    elif name == "queue":
        stroke()
        p.drawLine(QPointF(3, 6), QPointF(15, 6)); p.drawLine(QPointF(3, 12), QPointF(15, 12))
        p.drawLine(QPointF(3, 18), QPointF(10, 18))
        fill(); poly((16, 13.5), (22, 17.5), (16, 21.5))
    elif name == "note":
        fill(); p.drawEllipse(QPointF(8, 18), 3.4, 2.8); p.drawRect(QRectF(10.6, 4, 1.8, 14))
        poly((12.4, 4), (18.5, 7), (18.5, 10), (12.4, 7.2))
    elif name == "person":
        fill(); p.drawEllipse(QPointF(12, 8), 4.2, 4.2)
        path = QPainterPath(); path.moveTo(4, 21); path.cubicTo(4, 13.5, 20, 13.5, 20, 21); path.closeSubpath()
        p.drawPath(path)
    elif name == "disc":
        stroke(); p.drawEllipse(QPointF(12, 12), 9, 9); fill(); p.drawEllipse(QPointF(12, 12), 2.6, 2.6)
    elif name == "folder":
        stroke()
        path = QPainterPath(); path.moveTo(3, 6.5); path.lineTo(9.5, 6.5); path.lineTo(12, 9)
        path.lineTo(21, 9); path.lineTo(21, 19); path.lineTo(3, 19); path.closeSubpath()
        p.drawPath(path)
    elif name == "clock":
        stroke(); p.drawEllipse(QPointF(12, 12), 9, 9)
        p.drawLine(QPointF(12, 7), QPointF(12, 12)); p.drawLine(QPointF(12, 12), QPointF(16, 14.5))
    elif name == "lyrics":
        stroke(); p.drawRoundedRect(QRectF(3, 4, 18, 13), 3, 3)
        p.drawLine(QPointF(7.5, 9), QPointF(16.5, 9)); p.drawLine(QPointF(7.5, 12.5), QPointF(13, 12.5))
        fill(); poly((8, 16.5), (8, 21), (12.5, 16.5))
    elif name == "more":
        fill()
        for x in (5, 12, 19):
            p.drawEllipse(QPointF(x, 12), 1.9, 1.9)
    elif name == "list":
        stroke()
        for y in (6, 12, 18):
            p.drawLine(QPointF(8, y), QPointF(20, y))
        fill()
        for y in (6, 12, 18):
            p.drawEllipse(QPointF(4, y), 1.3, 1.3)
    elif name == "home":
        stroke()
        path = QPainterPath(); path.moveTo(3.5, 11.5); path.lineTo(12, 4); path.lineTo(20.5, 11.5)
        path.moveTo(6, 10); path.lineTo(6, 20); path.lineTo(10, 20); path.lineTo(10, 14.5)
        path.lineTo(14, 14.5); path.lineTo(14, 20); path.lineTo(18, 20); path.lineTo(18, 10)
        p.drawPath(path)
    elif name == "wave":
        fill()
        for x, h in ((4.5, 8), (9.5, 17), (14.5, 11), (19.5, 14)):
            p.drawRoundedRect(QRectF(x - 1.4, 12 - h / 2, 2.8, h), 1.4, 1.4)
    elif name == "gear":
        stroke(); p.drawEllipse(QPointF(12, 12), 6.2, 6.2); p.drawEllipse(QPointF(12, 12), 2.4, 2.4)
        for i in range(8):
            a = i * math.pi / 4
            p.drawLine(QPointF(12 + 8.2 * math.cos(a), 12 + 8.2 * math.sin(a)),
                       QPointF(12 + 10.2 * math.cos(a), 12 + 10.2 * math.sin(a)))
    elif name in ("chev_left", "chev_right"):
        stroke()
        s = -1 if name == "chev_left" else 1
        path = QPainterPath(); path.moveTo(12 - 3.5 * s, 5); path.lineTo(12 + 3.5 * s, 12); path.lineTo(12 - 3.5 * s, 19)
        p.drawPath(path)
    elif name == "plus":
        stroke(); p.drawLine(QPointF(12, 5), QPointF(12, 19)); p.drawLine(QPointF(5, 12), QPointF(19, 12))


def _pm(name, color, size, extra="") -> QPixmap:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    p.scale(size * 2 / 24, size * 2 / 24)
    _glyph(p, name, QColor(color), extra)
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


@functools.lru_cache(maxsize=None)
def icon(name: str, color: str = MUTED, hover: str = TEXT, extra: str = "", size: int = 24) -> QIcon:
    ic = QIcon()
    ic.addPixmap(_pm(name, color, size, extra), QIcon.Normal)
    ic.addPixmap(_pm(name, hover, size, extra), QIcon.Active)
    ic.addPixmap(_pm(name, "#4a4036", size, extra), QIcon.Disabled)
    return ic


@functools.lru_cache(maxsize=None)
def nav_icon(name: str, size: int = 20) -> QIcon:
    ic = QIcon()
    for col, mode, state in ((MUTED, QIcon.Normal, QIcon.Off), (ACCENT, QIcon.Normal, QIcon.On),
                             (TEXT, QIcon.Active, QIcon.Off), (ACCENT, QIcon.Active, QIcon.On)):
        ic.addPixmap(_pm(name, col, size), mode, state)
    return ic


def placeholder_art(seed: str, size: int, glyph: str = "note", dpr: int = 2) -> QPixmap:
    h = zlib.crc32(seed.encode("utf-8", "ignore")) % 360
    px = size * dpr
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, px, px)
    g.setColorAt(0, QColor.fromHsv(h, 110, 130))
    g.setColorAt(1, QColor.fromHsv((h + 35) % 360, 150, 55))
    p.fillRect(pm.rect(), g)
    gs = px * 0.5
    p.translate((px - gs) / 2, (px - gs) / 2)
    p.scale(gs / 24, gs / 24)
    _glyph(p, glyph, QColor(255, 255, 255, 170), "")
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def rounded(pm: QPixmap, size: int, radius: int = 8, dpr: int = 2, circle: bool = False) -> QPixmap:
    pm = QPixmap(pm)
    pm.setDevicePixelRatio(1)
    px = size * dpr
    src = pm.scaled(px, px, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    x, y = (src.width() - px) // 2, (src.height() - px) // 2
    src = src.copy(x, y, px, px)
    out = QPixmap(px, px)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    if circle:
        path.addEllipse(QRectF(0, 0, px, px))
    else:
        path.addRoundedRect(QRectF(0, 0, px, px), radius * dpr, radius * dpr)
    p.setClipPath(path)
    p.drawPixmap(0, 0, src)
    p.end()
    out.setDevicePixelRatio(dpr)
    return out


# ───────────────────────────── persistence ─────────────────────────────
class Store:
    """`raw` is what is saved; `library` is what the UI shows (optionally with site tags removed)."""

    def __init__(self):
        self.file = data_dir() / "state.json"
        self.raw: dict[str, dict] = {}
        self.library: dict[str, dict] = self.raw
        self.clean = False
        self.liked: list[str] = []
        self.playlists: dict[str, list[str]] = {}
        self.recent: list[str] = []
        self.lyrics: dict[str, str] = {}
        self.settings: dict = {}
        self.load()
        self.clean = bool(self.settings.get("clean_titles", False))
        self.make_view()

    # view handling
    def _cleaned(self, m):
        c = dict(m)
        for k in ("title", "artist", "album"):
            c[k] = clean_text(c[k])
        return c

    def make_view(self):
        self.library = {p: self._cleaned(m) for p, m in self.raw.items()} if self.clean else self.raw

    def add(self, path, meta):
        if path in self.raw:
            return
        self.raw[path] = meta
        if self.library is not self.raw:
            self.library[path] = self._cleaned(meta)

    def remove(self, path):
        self.raw.pop(path, None)
        self.library.pop(path, None)

    def set_duration(self, path, ms):
        for d in (self.raw, self.library):
            if path in d:
                d[path]["duration"] = ms

    def load(self):
        if not self.file.exists():
            return
        try:
            d = json.loads(self.file.read_text("utf-8"))
            if not isinstance(d, dict):
                raise ValueError
        except Exception:
            try:
                os.replace(self.file, self.file.with_suffix(".bak"))
            except Exception:
                pass
            return
        lib = d.get("library", {})
        if isinstance(lib, dict):
            for p, m in lib.items():
                if isinstance(m, dict) and isinstance(p, str):
                    try:
                        self.raw[p] = {
                            "title": str(m.get("title", Path(p).stem)),
                            "artist": str(m.get("artist", "Unknown Artist")),
                            "album": str(m.get("album", "Unknown Album")),
                            "duration": int(m.get("duration", 0) or 0),
                            "added": float(m.get("added", 0) or 0),
                            "track": int(m.get("track", 0) or 0),
                        }
                    except Exception:
                        continue
        liked = d.get("liked", [])
        self.liked = [p for p in liked if isinstance(p, str) and p in self.raw] if isinstance(liked, list) else []
        pls = d.get("playlists", {})
        if isinstance(pls, dict):
            for n, lst in pls.items():
                if isinstance(lst, list):
                    self.playlists[str(n)] = [p for p in lst if isinstance(p, str) and p in self.raw]
        rc = d.get("recent", [])
        self.recent = [p for p in rc if isinstance(p, str) and p in self.raw] if isinstance(rc, list) else []
        ly = d.get("lyrics", {})
        if isinstance(ly, dict):
            self.lyrics = {k: v for k, v in ly.items() if isinstance(k, str) and isinstance(v, str) and k in self.raw}
        s = d.get("settings", {})
        self.settings = s if isinstance(s, dict) else {}

    def save(self):
        try:
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps({"library": self.raw, "liked": self.liked, "playlists": self.playlists,
                                       "recent": self.recent, "lyrics": self.lyrics, "settings": self.settings},
                                      ensure_ascii=False), "utf-8")
            os.replace(tmp, self.file)
        except Exception:
            pass


# ───────────────────────────── scanning thread ─────────────────────────────
class ScanThread(QThread):
    batch = Signal(list)
    summary = Signal(int, int)

    def __init__(self, paths, known):
        super().__init__()
        self.paths, self.known = paths, known

    def run(self):
        files = []
        for p in self.paths:
            if self.isInterruptionRequested():
                return
            if os.path.isdir(p):
                for root, dirs, names in os.walk(p):
                    dirs.sort()
                    for n in sorted(names):
                        if Path(n).suffix.lower() in AUDIO_EXT:
                            files.append(os.path.join(root, n))
            elif os.path.isfile(p) and Path(p).suffix.lower() in AUDIO_EXT:
                files.append(p)
        seen, buf, added, skipped = set(), [], 0, 0
        for f in files:
            if self.isInterruptionRequested():
                return
            f = os.path.abspath(f)
            if f in self.known or f in seen:
                continue
            seen.add(f)
            meta = read_meta(f)
            if meta is None:
                skipped += 1
                continue
            buf.append((f, meta))
            added += 1
            if len(buf) >= 40:
                self.batch.emit(buf)
                buf = []
        if buf:
            self.batch.emit(buf)
        self.summary.emit(added, skipped)


# ───────────────────────────── small widgets ─────────────────────────────
class ClickSlider(QSlider):
    """Rounded slider that jumps to the clicked point and supports dragging."""
    userMoved = Signal(int)
    userReleased = Signal(int)

    def __init__(self, wheel_step=0):
        super().__init__(Qt.Horizontal)
        self.wheel_step = wheel_step
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(18)
        self.setMouseTracking(True)

    def enterEvent(self, e):
        super().enterEvent(e)
        self.update()

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        inset, h = 7.0, 4.0
        groove = QRectF(inset, (self.height() - h) / 2, self.width() - inset * 2, h)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#3a3027"))
        p.drawRoundedRect(groove, h / 2, h / 2)
        span = self.maximum() - self.minimum()
        enabled = self.isEnabled()
        frac = min(1.0, max(0.0, (self.value() - self.minimum()) / span)) if span > 0 else 0.0
        hot = self.underMouse() or self.isSliderDown()
        fw = groove.width() * frac
        if enabled and fw > 0:
            p.setBrush(QColor(ACCENT_HI if hot else ACCENT))
            p.drawRoundedRect(QRectF(groove.left(), groove.top(), max(fw, h), h), h / 2, h / 2)
        p.setBrush(QColor(TEXT if enabled else "#4a4036"))
        p.drawEllipse(QPointF(groove.left() + fw, groove.center().y()), 6.5 if hot else 5.5, 6.5 if hot else 5.5)

    def _value_at(self, x):
        inset = 7
        w = max(1, self.width() - inset * 2)
        pos = min(max(int(x) - inset, 0), w)
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), pos, w)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.isEnabled() and self.maximum() > self.minimum():
            self.setSliderDown(True)
            self.setValue(self._value_at(e.position().x()))
            self.userMoved.emit(self.value())
            e.accept()
        else:
            e.ignore()

    def mouseMoveEvent(self, e):
        if self.isSliderDown():
            self.setValue(self._value_at(e.position().x()))
            self.userMoved.emit(self.value())
            e.accept()

    def mouseReleaseEvent(self, e):
        if self.isSliderDown() and e.button() == Qt.LeftButton:
            self.setSliderDown(False)
            self.userReleased.emit(self.value())
            e.accept()

    def wheelEvent(self, e):
        if not self.wheel_step or not self.isEnabled():
            e.ignore()
            return
        d = e.angleDelta().y()
        if d:
            step = self.wheel_step if d > 0 else -self.wheel_step
            self.setValue(min(self.maximum(), max(self.minimum(), self.value() + step)))
            self.userMoved.emit(self.value())
            self.userReleased.emit(self.value())
        e.accept()


class ElidedLabel(QLabel):
    def __init__(self, text=""):
        super().__init__()
        self._full = ""
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(10)
        self.setFullText(text)

    def setFullText(self, t):
        self._full = t
        self.setToolTip(t)
        self._elide()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()

    def _elide(self):
        self.setText(self.fontMetrics().elidedText(self._full, Qt.ElideRight, max(0, self.width())))


def tool_button(name, size=20, tip="", box=34):
    b = QToolButton()
    b.setIcon(icon(name))
    b.setIconSize(QSize(size, size))
    b.setFixedSize(box, box)
    b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    b.setFocusPolicy(Qt.NoFocus)
    b.setAutoRaise(True)
    return b


def button(text, kind="gold", h=40):
    b = QPushButton(text)
    b.setObjectName(kind)
    b.setCursor(Qt.PointingHandCursor)
    b.setFocusPolicy(Qt.NoFocus)
    if h:
        b.setFixedHeight(h)
    return b


class CoverJobs:
    """Loads cover art a few at a time so pages open instantly."""

    def __init__(self, win):
        self.win, self.gen = win, 0

    def cancel(self):
        self.gen += 1

    def run(self, jobs):
        self.gen += 1
        gen, it = self.gen, iter(jobs)

        def step():
            if gen != self.gen:
                return
            for _ in range(3):
                j = next(it, None)
                if j is None:
                    return
                paths, size, circle, setter = j
                pm = self.win.cover_for(paths, size, circle)
                if pm is not None:
                    setter(pm)
            QTimer.singleShot(6, step)
        QTimer.singleShot(20, step)


# ───────────────────────────── dynamic background ─────────────────────────────
DEFAULT_TINT = QColor("#3b2a17")


def blend(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(int(a.red() + (b.red() - a.red()) * t), int(a.green() + (b.green() - a.green()) * t),
                  int(a.blue() + (b.blue() - a.blue()) * t))


def dominant_tint(pm: QPixmap) -> QColor:
    """Pick a dark, rich background colour from the dominant hue of a cover image."""
    img = pm.toImage().scaled(24, 24, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    r = g = b = wsum = 0.0
    for y in range(24):
        for x in range(24):
            c = QColor(img.pixel(x, y))
            _h, s, v, _a = c.getHsv()
            w = 0.1 + (s / 255.0) * (0.35 + v / 255.0) * 2.0      # favour colourful, bright pixels
            r += c.red() * w; g += c.green() * w; b += c.blue() * w; wsum += w
    col = QColor(int(r / wsum), int(g / wsum), int(b / wsum))
    h, s, v, _ = col.getHsv()
    if h < 0:
        h = 30
    s = int(min(190, max(s * 0.85, 0 if s < 25 else 55)))
    return QColor.fromHsv(h, s, 92)


class GradientBg(QWidget):
    """Window background: a tinted vertical gradient that cross-fades when the tint changes."""

    def __init__(self):
        super().__init__()
        self._tint = QColor(DEFAULT_TINT)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(700)
        self._anim.valueChanged.connect(self._on_anim)

    def _on_anim(self, v):
        self._tint = QColor(v)
        self.update()

    def set_tint(self, c):
        c = QColor(c)
        if not self.isVisible():
            self._tint = c
            self.update()
            return
        self._anim.stop()
        self._anim.setStartValue(self._tint)
        self._anim.setEndValue(c)
        self._anim.start()

    def paintEvent(self, _e):
        p = QPainter(self)
        g = QLinearGradient(0, 0, 0, self.height())
        base = QColor(BG)
        g.setColorAt(0.0, self._tint)
        g.setColorAt(0.5, blend(self._tint, base, 0.62))
        g.setColorAt(1.0, base)
        p.fillRect(self.rect(), g)


# ───────────────────────────── track table ─────────────────────────────
HEADERS = ["#", "Title", "Artist", "Album", "Duration"]


class TrackModel(QAbstractTableModel):
    def __init__(self, store: Store):
        super().__init__()
        self.store = store
        self.base: list[str] = []
        self.rows: list[str] = []
        self.current: str | None = None
        self.playing = False
        self.sort_col, self.sort_order = -1, Qt.AscendingOrder
        self.hover = -1

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(HEADERS)

    def data(self, idx, role=Qt.DisplayRole):
        if not idx.isValid() or idx.row() >= len(self.rows):
            return None
        path = self.rows[idx.row()]
        m = self.store.library.get(path)
        if m is None:
            return None
        c = idx.column()
        if role == Qt.DisplayRole:
            if c == 0:
                return ("♫" if self.playing else "♪") if path == self.current else str(idx.row() + 1)
            return (None, m["title"], m["artist"], m["album"], fmt_time(m["duration"]))[c]
        if role == Qt.BackgroundRole:
            return QColor(255, 255, 255, 16) if idx.row() == self.hover else None
        if role == Qt.ForegroundRole:
            if path == self.current and c in (0, 1):
                return QColor(ACCENT)
            return QColor(TEXT) if c == 1 else QColor(MUTED)
        if role == Qt.TextAlignmentRole:
            if c == 0:
                return int(Qt.AlignCenter)
            if c == 4:
                return int(Qt.AlignRight | Qt.AlignVCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)
        if role == Qt.ToolTipRole and c in (1, 2, 3):
            return (None, m["title"], m["artist"], m["album"])[c]
        return None

    def headerData(self, s, orient, role=Qt.DisplayRole):
        if orient == Qt.Horizontal:
            if role == Qt.DisplayRole:
                return HEADERS[s]
            if role == Qt.TextAlignmentRole:
                return int(Qt.AlignCenter if s == 0 else Qt.AlignRight | Qt.AlignVCenter if s == 4
                           else Qt.AlignLeft | Qt.AlignVCenter)
        return None

    def set_hover(self, row):
        if row == self.hover:
            return
        old, self.hover = self.hover, row
        for r in (old, row):
            if 0 <= r < len(self.rows):
                self.dataChanged.emit(self.index(r, 0), self.index(r, len(HEADERS) - 1))

    def set_paths(self, paths):
        self.hover = -1
        self.beginResetModel()
        self.base = list(paths)
        self.rows = list(paths)
        self._sort()
        self.endResetModel()

    def apply_sort(self, col, order):
        self.layoutAboutToBeChanged.emit()
        self.sort_col, self.sort_order = col, order
        self._sort()
        self.layoutChanged.emit()

    def _sort(self):
        lib = self.store.library
        if self.sort_col <= 0:
            self.rows = list(self.base)
            if self.sort_col == 0 and self.sort_order == Qt.DescendingOrder:
                self.rows.reverse()
            return
        key = {1: lambda p: lib[p]["title"].lower(), 2: lambda p: (lib[p]["artist"].lower(), lib[p]["album"].lower()),
               3: lambda p: (lib[p]["album"].lower(), lib[p]["title"].lower()),
               4: lambda p: lib[p]["duration"]}[self.sort_col]
        self.rows = sorted(self.base, key=key, reverse=self.sort_order == Qt.DescendingOrder)

    def set_now(self, path, playing):
        if (path, playing) != (self.current, self.playing):
            self.current, self.playing = path, playing
            self.refresh_all()

    def refresh_all(self):
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(HEADERS) - 1))


class TrackView(QTableView):
    playRequested = Signal(int)
    deleteRequested = Signal()

    def __init__(self, model):
        super().__init__()
        self.setModel(model)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.ElideRight)
        self.setMouseTracking(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(48)
        self.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        h = self.horizontalHeader()
        h.setSectionsClickable(True)
        h.setSortIndicatorShown(True)
        h.setSortIndicator(-1, Qt.AscendingOrder)
        h.setHighlightSections(False)
        h.setStretchLastSection(False)
        h.setSectionResizeMode(QHeaderView.Fixed)
        self.doubleClicked.connect(lambda i: self.playRequested.emit(i.row()))
        self._fit()

    def _fit(self):
        w = self.viewport().width()
        fixed0, fixed4 = 56, 90
        rest = max(300, w - fixed0 - fixed4)
        artist = album = int(rest * .27)
        for c, wd in ((0, fixed0), (1, rest - artist - album), (2, artist), (3, album), (4, fixed4)):
            self.setColumnWidth(c, wd)

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        self.model().set_hover(self.rowAt(int(e.position().y())))

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.model().set_hover(-1)

    def viewportEvent(self, e):
        r = super().viewportEvent(e)
        if e.type() in (QEvent.Resize, QEvent.Show, QEvent.LayoutRequest):
            self._fit()
        return r

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            r = self.currentIndex().row()
            if r >= 0:
                self.playRequested.emit(r)
            return
        if e.key() == Qt.Key_Delete:
            self.deleteRequested.emit()
            return
        super().keyPressEvent(e)

    def selected_rows(self):
        return sorted({i.row() for i in self.selectionModel().selectedRows()})


# ───────────────────────────── cards (home rows + grids) ─────────────────────────────
class CardDelegate(QStyledItemDelegate):
    W, H, ART = 172, 226, 144

    def sizeHint(self, option, index):
        return QSize(self.W, self.H)

    def paint(self, p, o, idx):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = o.rect.adjusted(4, 4, -4, -4)
        sel, hov = bool(o.state & QStyle.State_Selected), bool(o.state & QStyle.State_MouseOver)
        if sel or hov:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 30 if sel else 18))
            p.drawRoundedRect(r, 12, 12)
        art = QRect(r.left() + 12, r.top() + 12, self.ART, self.ART)
        if idx.data(Qt.UserRole) == "__new__":
            p.setPen(QPen(QColor("#5a4a38"), 1.5, Qt.DashLine))
            p.setBrush(QColor(255, 255, 255, 10))
            p.drawRoundedRect(art, 12, 12)
            icon("plus", ACCENT, ACCENT, size=40).paint(p, QRect(art.center().x() - 20, art.center().y() - 20, 40, 40))
        else:
            pm = idx.data(Qt.DecorationRole)
            if isinstance(pm, QPixmap):
                p.drawPixmap(art, pm)
        w = self.ART
        f = QFont(o.font); f.setBold(True)
        p.setFont(f); p.setPen(QColor(TEXT))
        p.drawText(art.left(), art.bottom() + 25, QFontMetrics(f).elidedText(str(idx.data(Qt.DisplayRole) or ""), Qt.ElideRight, w))
        f2 = QFont(o.font)
        p.setFont(f2); p.setPen(QColor(MUTED))
        p.drawText(art.left(), art.bottom() + 44, QFontMetrics(f2).elidedText(str(idx.data(Qt.UserRole + 1) or ""), Qt.ElideRight, w))
        p.restore()


class Card(QFrame):
    clicked = Signal()

    def __init__(self, title, sub="", size=140, circle=False, glyph="note"):
        super().__init__()
        self.setObjectName("card")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedWidth(size + 20)
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(5)
        self.art = QLabel()
        self.art.setFixedSize(size, size)
        self.art.setPixmap(rounded(placeholder_art(title, size, glyph, 1), size, 10, 1, circle))
        self.t = ElidedLabel(title); self.t.setObjectName("cardTitle")
        self.s = ElidedLabel(sub); self.s.setObjectName("cardSub")
        v.addWidget(self.art); v.addWidget(self.t); v.addWidget(self.s)

    def set_pixmap(self, pm):
        self.art.setPixmap(pm)

    def set_playing(self, on):
        self.setProperty("playing", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()


class HRow(QScrollArea):
    def __init__(self, h=214):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFixedHeight(h)
        self.box = QWidget()
        self.hl = QHBoxLayout(self.box)
        self.hl.setContentsMargins(0, 0, 0, 0)
        self.hl.setSpacing(8)
        self.setWidget(self.box)
        self.box.setAutoFillBackground(False)
        self.viewport().setAutoFillBackground(False)

    def clear(self):
        while self.hl.count():
            it = self.hl.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def scroll_by(self, dx):
        b = self.horizontalScrollBar()
        b.setValue(b.value() + dx)

    def wheelEvent(self, e):
        dx, dy = e.angleDelta().x(), e.angleDelta().y()
        if abs(dx) > abs(dy) or (e.modifiers() & Qt.ShiftModifier):
            self.scroll_by(-(dx or dy))
            e.accept()
        else:
            e.ignore()


class CardRow(QWidget):
    def __init__(self, title, on_all=None):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        head = QHBoxLayout()
        lbl = QLabel(title); lbl.setObjectName("rowTitle")
        head.addWidget(lbl); head.addStretch()
        self.row = HRow()
        for name, dx in (("chev_left", -360), ("chev_right", 360)):
            b = tool_button(name, 18, "", 30)
            b.clicked.connect(lambda _=False, dx=dx: self.row.scroll_by(dx))
            head.addWidget(b)
        if on_all:
            a = QPushButton("View all"); a.setObjectName("link"); a.setCursor(Qt.PointingHandCursor)
            a.setFocusPolicy(Qt.NoFocus); a.clicked.connect(on_all)
            head.addSpacing(8); head.addWidget(a)
        v.addLayout(head)
        v.addWidget(self.row)

    def set_cards(self, cards):
        self.row.clear()
        for c in cards:
            self.row.hl.addWidget(c)
        self.row.hl.addStretch()


# ───────────────────────────── lyrics ─────────────────────────────
class LyricsPanel(QFrame):
    seekRequested = Signal(int)
    loadRequested = Signal()
    clearRequested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("lyricsPanel")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.times: list[int] = []
        self.synced = False
        self.cur = -1
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 20, 26, 12)
        head = QHBoxLayout()
        col = QVBoxLayout(); col.setSpacing(2)
        self.h1 = QLabel("Lyrics"); self.h1.setObjectName("rowTitle")
        self.h2 = ElidedLabel(); self.h2.setObjectName("sub")
        col.addWidget(self.h1); col.addWidget(self.h2)
        head.addLayout(col, 1)
        self.btn_load = button("Load .lrc file…", "gold", 36)
        self.btn_clear = button("Remove", "outline", 36)
        head.addWidget(self.btn_load, 0, Qt.AlignTop); head.addWidget(self.btn_clear, 0, Qt.AlignTop)
        self.btn_load.clicked.connect(self.loadRequested)
        self.btn_clear.clicked.connect(self.clearRequested)
        lay.addLayout(head)
        self.inner = QStackedWidget()
        self.lst = QListWidget(); self.lst.setObjectName("lyr")
        self.lst.setWordWrap(True); self.lst.setSelectionMode(QAbstractItemView.NoSelection)
        self.lst.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.lst.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.lst.setFocusPolicy(Qt.NoFocus)
        self.lst.itemClicked.connect(self._clicked)
        msg = QWidget(); ml = QVBoxLayout(msg); ml.setAlignment(Qt.AlignCenter)
        self.m1 = QLabel(); self.m1.setObjectName("emptyTitle"); self.m1.setAlignment(Qt.AlignCenter)
        self.m2 = QLabel(); self.m2.setObjectName("sub"); self.m2.setAlignment(Qt.AlignCenter); self.m2.setWordWrap(True)
        ml.addWidget(self.m1); ml.addWidget(self.m2)
        self.inner.addWidget(self.lst); self.inner.addWidget(msg)
        lay.addWidget(self.inner, 1)
        self.show_empty("Nothing playing", "Play a song to see its lyrics.", False)

    def set_track(self, title, artist):
        self.h2.setFullText(f"{title} • {artist}")

    def show_empty(self, title, sub, can_load=True):
        self.times, self.synced, self.cur = [], False, -1
        self.lst.clear()
        self.m1.setText(title); self.m2.setText(sub)
        self.inner.setCurrentIndex(1)
        self.btn_load.setEnabled(can_load)
        self.btn_clear.setVisible(False)
        self.h1.setText("Lyrics")
        if not can_load:
            self.h2.setFullText("")

    def set_lyrics(self, lines, synced):
        self.times = [t for t, _ in lines]
        self.synced, self.cur = synced, -1
        self.lst.clear()
        for _, txt in lines:
            it = QListWidgetItem(txt or "♪")
            it.setTextAlignment(Qt.AlignCenter)
            self._style(it, False)
            self.lst.addItem(it)
        self.inner.setCurrentIndex(0)
        self.btn_load.setEnabled(True)
        self.btn_clear.setVisible(True)
        self.lst.setCursor(Qt.PointingHandCursor if synced else Qt.ArrowCursor)
        self.h1.setText("Lyrics" + ("" if synced else "  (not synced)"))
        self.lst.scrollToTop()

    def _style(self, it, active):
        f = it.font(); f.setBold(True); f.setPointSize(21 if active else 16); it.setFont(f)
        it.setForeground(QColor(TEXT if active else "#8d8176"))
        if not self.synced:
            it.setForeground(QColor("#d8ccbd"))

    def update_position(self, ms):
        if not self.synced or not self.times:
            return
        i = bisect.bisect_right(self.times, ms + 150) - 1
        if i == self.cur:
            return
        if 0 <= self.cur < self.lst.count():
            self._style(self.lst.item(self.cur), False)
        self.cur = i
        if i >= 0:
            it = self.lst.item(i)
            self._style(it, True)
            self.lst.scrollToItem(it, QAbstractItemView.PositionAtCenter)

    def _clicked(self, it):
        if self.synced:
            self.seekRequested.emit(self.times[self.lst.row(it)])


# ───────────────────────────── queue dialog ─────────────────────────────
class QueueDialog(QDialog):
    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Queue")
        self.resize(400, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        self.lst = QListWidget()
        self.lst.itemDoubleClicked.connect(self.activate)
        clear = button("Clear queue", "outline", 34)
        clear.clicked.connect(self.win.clear_queue)
        lay.addWidget(self.lst)
        lay.addWidget(clear, 0, Qt.AlignRight)

    def _header(self, text):
        it = QListWidgetItem(text.upper())
        it.setFlags(Qt.NoItemFlags)
        f = it.font(); f.setBold(True); f.setPointSize(8); it.setFont(f)
        it.setForeground(QColor(DIM))
        self.lst.addItem(it)

    def _track(self, path, data):
        m = self.win.store.library.get(path)
        if not m:
            return
        it = QListWidgetItem(f"{m['title']}\n{m['artist']}")
        it.setData(Qt.UserRole, data)
        it.setSizeHint(QSize(0, 50))
        self.lst.addItem(it)

    def refresh(self):
        w = self.win
        self.lst.clear()
        if w.current:
            self._header("Now playing")
            self._track(w.current, "now:")
        if [p for p in w.user_queue if p in w.store.library]:
            self._header("Next in queue")
            for i, p in enumerate(w.user_queue):
                self._track(p, f"queue:{i}")
        nxt = [p for p in w.order[w.pos + 1:w.pos + 61] if w.valid(p)]
        if nxt:
            self._header("Next up")
            for p in nxt:
                self._track(p, f"next:{p}")
        if self.lst.count() == 0:
            self._header("Nothing is queued")

    def activate(self, item):
        d = item.data(Qt.UserRole)
        if not d:
            return
        kind, val = d.split(":", 1)
        if kind == "queue":
            i = int(val)
            if i < len(self.win.user_queue):
                self.win.play_track(self.win.user_queue.pop(i), in_queue=True)
        elif kind == "next":
            self.win.play_track(val)
        self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()


# ───────────────────────────── pages ─────────────────────────────
def _scroll_page(win_widget: QScrollArea):
    win_widget.setWidgetResizable(True)
    win_widget.setFrameShape(QFrame.NoFrame)
    win_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    body = QWidget()
    body.setObjectName("pageBody")
    win_widget.setWidget(body)
    body.setAutoFillBackground(False)
    win_widget.viewport().setAutoFillBackground(False)
    return body


class HomePage(QScrollArea):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.jobs = CoverJobs(win)
        body = _scroll_page(self)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(36, 30, 36, 36)
        lay.setSpacing(22)
        t = QLabel("Welcome to ISAI"); t.setObjectName("pageTitle")
        s = QLabel("Your music. Your space."); s.setObjectName("sub")
        lay.addWidget(t); lay.addWidget(s)

        hero = QFrame(); hero.setObjectName("hero"); hero.setAttribute(Qt.WA_StyledBackground, True)
        hl = QVBoxLayout(hero); hl.setContentsMargins(34, 30, 34, 30); hl.setSpacing(8)
        self.eyebrow = QLabel(); self.eyebrow.setObjectName("eyebrow")
        h = QLabel("Your music, beautifully at home."); h.setObjectName("heroTitle"); h.setWordWrap(True)
        self.desc = QLabel(); self.desc.setObjectName("sub"); self.desc.setWordWrap(True)
        hl.addWidget(self.eyebrow); hl.addWidget(h); hl.addWidget(self.desc); hl.addSpacing(10)
        stats = QHBoxLayout(); stats.setSpacing(36)
        self.stat = {}
        for key, label in (("songs", "songs"), ("favorites", "favorites"), ("playlists", "playlists")):
            col = QVBoxLayout(); col.setSpacing(0)
            n = QLabel("0"); n.setObjectName("statNum"); l = QLabel(label); l.setObjectName("sub")
            col.addWidget(n); col.addWidget(l); stats.addLayout(col); self.stat[key] = n
        stats.addStretch()
        hl.addLayout(stats); hl.addSpacing(14)
        btns = QHBoxLayout(); btns.setSpacing(10)
        self.b_browse = button("Browse Library", "gold", 42); self.b_now = button("Now Playing", "outline", 42)
        self.b_add = button("Add music", "gold", 42)
        self.b_browse.clicked.connect(lambda: win.set_view("all"))
        self.b_now.clicked.connect(lambda: win.set_view("now"))
        self.b_add.clicked.connect(win.add_folder)
        for b in (self.b_browse, self.b_now, self.b_add):
            btns.addWidget(b)
        btns.addStretch()
        hl.addLayout(btns)
        lay.addWidget(hero)

        self.r_recent = CardRow("Recently played", lambda: win.set_view("recent"))
        self.r_added = CardRow("Recently added", lambda: win.set_view("all"))
        self.r_albums = CardRow("Albums", lambda: win.set_view("albums"))
        for r in (self.r_recent, self.r_added, self.r_albums):
            lay.addWidget(r)
        lay.addStretch()

    def _track_cards(self, paths, jobs):
        w = self.win
        lib = w.store.library
        cards = []
        for p in paths:
            c = Card(lib[p]["title"], lib[p]["artist"])
            c.set_playing(p == w.current)
            c.clicked.connect(lambda p=p, ctx=list(paths): w.play_track(p, context=ctx))
            jobs.append(([p], 140, False, c.set_pixmap))
            cards.append(c)
        return cards

    def refresh(self):
        w = self.win
        lib = w.store.library
        self.eyebrow.setText(greeting())
        self.stat["songs"].setText(str(len(lib)))
        self.stat["favorites"].setText(str(len([p for p in w.store.liked if p in lib])))
        self.stat["playlists"].setText(str(len(w.store.playlists)))
        empty = not lib
        self.desc.setText("Add a folder of songs to get started — everything stays on your device." if empty else
                          "Everything you already love — offline, private and right here.")
        self.b_add.setVisible(empty)
        self.b_browse.setVisible(not empty)
        self.b_now.setVisible(not empty)
        jobs = []
        recent = [p for p in w.store.recent if p in lib][:14]
        added = sorted(lib, key=lambda p: lib[p].get("added", 0), reverse=True)[:14]
        self.r_recent.set_cards(self._track_cards(recent, jobs))
        self.r_added.set_cards(self._track_cards(added, jobs))
        cards = []
        for key, name, sub, ps in w.build_groups("albums")[:14]:
            c = Card(name, sub, glyph="disc")
            c.clicked.connect(lambda key=key: w.set_view("album:" + key))
            jobs.append((ps[:2], 140, False, c.set_pixmap))
            cards.append(c)
        self.r_albums.set_cards(cards)
        self.r_recent.setVisible(bool(recent))
        self.r_added.setVisible(not empty)
        self.r_albums.setVisible(not empty)
        self.jobs.run(jobs)


class NowPlayingPage(QWidget):
    ART = 300

    def __init__(self, win):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(36, 30, 36, 24)
        lay.setSpacing(30)
        left = QVBoxLayout(); left.setSpacing(6); left.addStretch()
        self.art = QLabel(); self.art.setFixedSize(self.ART, self.ART)
        self.title = ElidedLabel(); self.title.setObjectName("npBig")
        self.artist = ElidedLabel(); self.artist.setObjectName("npArtistBig")
        self.album = ElidedLabel(); self.album.setObjectName("sub")
        left.addWidget(self.art, 0, Qt.AlignHCenter); left.addSpacing(14)
        left.addWidget(self.title); left.addWidget(self.artist); left.addWidget(self.album); left.addStretch()
        lw = QWidget(); lw.setLayout(left); lw.setFixedWidth(self.ART + 10)
        self.lyrics = LyricsPanel()
        lay.addWidget(lw); lay.addWidget(self.lyrics, 1)
        self.set_track(None, None)

    def set_track(self, meta, pm):
        if meta is None:
            self.art.setPixmap(rounded(placeholder_art("none", self.ART, "note", 1), self.ART, 16, 1))
            self.title.setFullText("Nothing playing"); self.artist.setFullText("Pick a song to start")
            self.album.setFullText("")
            return
        self.art.setPixmap(pm if pm is not None else rounded(placeholder_art(meta["album"], self.ART, "note", 1), self.ART, 16, 1))
        self.title.setFullText(meta["title"]); self.artist.setFullText(meta["artist"]); self.album.setFullText(meta["album"])


class TrackPage(QWidget):
    def __init__(self, win):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QHBoxLayout(); head.setContentsMargins(36, 28, 36, 12)
        left = QVBoxLayout(); left.setSpacing(4)
        self.back_btn = button("‹  Back", "chip", 30)
        self.back_btn.clicked.connect(win.go_back)
        self.title_lbl = ElidedLabel(); self.title_lbl.setObjectName("pageTitle")
        self.sub_lbl = QLabel(); self.sub_lbl.setObjectName("sub")
        actions = QHBoxLayout(); actions.setSpacing(10)
        self.play_btn = QPushButton(); self.play_btn.setObjectName("bigPlay"); self.play_btn.setFixedSize(52, 52)
        self.play_btn.setIconSize(QSize(24, 24)); self.play_btn.setCursor(Qt.PointingHandCursor)
        self.play_btn.setFocusPolicy(Qt.NoFocus); self.play_btn.clicked.connect(win.on_view_play)
        self.more_btn = tool_button("more", 22, "More", 38)
        self.more_menu = QMenu(self)
        self.more_menu.aboutToShow.connect(win.build_page_menu)
        self.more_btn.setMenu(self.more_menu); self.more_btn.setPopupMode(QToolButton.InstantPopup)
        actions.addWidget(self.play_btn); actions.addWidget(self.more_btn); actions.addStretch()
        left.addWidget(self.back_btn, 0, Qt.AlignLeft); left.addWidget(self.title_lbl); left.addWidget(self.sub_lbl)
        left.addSpacing(8); left.addLayout(actions)
        self.search = QLineEdit(); self.search.setPlaceholderText("Search songs, artists, albums")
        self.search.setClearButtonEnabled(True); self.search.setMinimumWidth(320); self.search.setMaximumWidth(400)
        self.search.textChanged.connect(lambda _: win.refresh_view())
        self.search.returnPressed.connect(win.focus_table)
        head.addLayout(left, 1); head.addWidget(self.search, 0, Qt.AlignTop)
        lay.addLayout(head)

        self.model = TrackModel(win.store)
        self.table = TrackView(self.model)
        self.table.playRequested.connect(win.on_row_play)
        self.table.deleteRequested.connect(win.delete_selected)
        self.table.customContextMenuRequested.connect(win.table_menu)
        self.table.horizontalHeader().sectionClicked.connect(win.on_header_click)
        wrap = QWidget(); wl = QVBoxLayout(wrap); wl.setContentsMargins(24, 0, 24, 0); wl.addWidget(self.table)

        self.empty = QWidget()
        el = QVBoxLayout(self.empty); el.setAlignment(Qt.AlignCenter)
        self.e1 = QLabel(); self.e1.setObjectName("emptyTitle"); self.e1.setAlignment(Qt.AlignCenter)
        self.e2 = QLabel(); self.e2.setObjectName("sub"); self.e2.setAlignment(Qt.AlignCenter); self.e2.setWordWrap(True)
        self.e_btn = button("Add music", "gold", 40); self.e_btn.setFixedWidth(160); self.e_btn.clicked.connect(win.add_folder)
        el.addWidget(self.e1); el.addWidget(self.e2); el.addSpacing(10); el.addWidget(self.e_btn, 0, Qt.AlignCenter)
        self.stack = QStackedWidget(); self.stack.addWidget(wrap); self.stack.addWidget(self.empty)
        lay.addWidget(self.stack, 1)

    def show_empty(self, title, sub, show_btn=False):
        self.stack.setCurrentWidget(self.empty)
        self.e1.setText(title); self.e2.setText(sub); self.e_btn.setVisible(show_btn)


class GridPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.jobs = CoverJobs(win)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QHBoxLayout(); head.setContentsMargins(36, 28, 36, 12)
        col = QVBoxLayout(); col.setSpacing(4)
        self.title_lbl = ElidedLabel(); self.title_lbl.setObjectName("pageTitle")
        self.sub_lbl = QLabel(); self.sub_lbl.setObjectName("sub")
        col.addWidget(self.title_lbl); col.addWidget(self.sub_lbl)
        self.search = QLineEdit(); self.search.setPlaceholderText("Search")
        self.search.setClearButtonEnabled(True); self.search.setMinimumWidth(320); self.search.setMaximumWidth(400)
        self.search.textChanged.connect(lambda _: win.refresh_view())
        head.addLayout(col, 1); head.addWidget(self.search, 0, Qt.AlignTop)
        lay.addLayout(head)
        self.grid = QListWidget(); self.grid.setObjectName("grid")
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMovement(QListView.Static)
        self.grid.setWrapping(True)
        self.grid.setUniformItemSizes(True)
        self.grid.setSpacing(0)
        self.grid.setGridSize(QSize(CardDelegate.W, CardDelegate.H))
        self.grid.setItemDelegate(CardDelegate(self.grid))
        self.grid.setMouseTracking(True)
        self.grid.setFocusPolicy(Qt.NoFocus)
        self.grid.setFrameShape(QFrame.NoFrame)
        self.grid.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.grid.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.itemClicked.connect(win.open_group)
        self.grid.customContextMenuRequested.connect(win.groups_menu)
        wrap = QWidget(); wl = QVBoxLayout(wrap); wl.setContentsMargins(24, 0, 12, 0); wl.addWidget(self.grid)
        self.empty = QWidget()
        el = QVBoxLayout(self.empty); el.setAlignment(Qt.AlignCenter)
        self.e1 = QLabel(); self.e1.setObjectName("emptyTitle"); self.e1.setAlignment(Qt.AlignCenter)
        self.e2 = QLabel(); self.e2.setObjectName("sub"); self.e2.setAlignment(Qt.AlignCenter); self.e2.setWordWrap(True)
        self.e_btn = button("Add music", "gold", 40); self.e_btn.setFixedWidth(160); self.e_btn.clicked.connect(win.add_folder)
        el.addWidget(self.e1); el.addWidget(self.e2); el.addSpacing(10); el.addWidget(self.e_btn, 0, Qt.AlignCenter)
        self.stack = QStackedWidget(); self.stack.addWidget(wrap); self.stack.addWidget(self.empty)
        lay.addWidget(self.stack, 1)

    def fill(self, kind, groups, with_new):
        glyph = {"artists": "person", "albums": "disc", "folders": "folder", "playlists": "list"}[kind]
        circle = kind == "artists"
        art = CardDelegate.ART
        sb = self.grid.verticalScrollBar()
        scroll = sb.value()
        self.grid.clear()
        jobs = []
        if with_new:
            it = QListWidgetItem("New playlist")
            it.setData(Qt.UserRole, "__new__"); it.setData(Qt.UserRole + 1, "Create a playlist")
            self.grid.addItem(it)
        for key, name, sub, ps in groups:
            it = QListWidgetItem(name)
            it.setData(Qt.UserRole, key); it.setData(Qt.UserRole + 1, sub)
            it.setData(Qt.DecorationRole, rounded(placeholder_art(name + sub, art, glyph, 1), art, 10, 1, circle))
            self.grid.addItem(it)
            jobs.append((ps[:2], art, circle, lambda pm, it=it: it.setData(Qt.DecorationRole, pm)))
        sb.setValue(scroll)
        self.jobs.run(jobs)

    def show_empty(self, title, sub, show_btn=False):
        self.jobs.cancel()
        self.stack.setCurrentWidget(self.empty)
        self.e1.setText(title); self.e2.setText(sub); self.e_btn.setVisible(show_btn)


class SettingsPage(QScrollArea):
    def __init__(self, win):
        super().__init__()
        self.win = win
        body = _scroll_page(self)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(36, 30, 36, 36)
        lay.setSpacing(18)
        t = QLabel("Settings"); t.setObjectName("pageTitle")
        lay.addWidget(t)

        def card(title):
            f = QFrame(); f.setObjectName("setCard"); f.setAttribute(Qt.WA_StyledBackground, True)
            v = QVBoxLayout(f); v.setContentsMargins(24, 20, 24, 20); v.setSpacing(12)
            l = QLabel(title); l.setObjectName("rowTitle"); v.addWidget(l)
            lay.addWidget(f)
            return v

        v = card("Library")
        self.lib_lbl = QLabel(); self.lib_lbl.setObjectName("sub")
        v.addWidget(self.lib_lbl)
        row = QHBoxLayout(); row.setSpacing(10)
        for text, kind, fn in (("Add files…", "gold", win.add_files), ("Add folder…", "gold", win.add_folder),
                               ("Remove missing files", "outline", win.cleanup_missing),
                               ("Clear listening history", "outline", win.clear_history)):
            b = button(text, kind, 38); b.clicked.connect(fn); row.addWidget(b)
        row.addStretch(); v.addLayout(row)

        v = card("Playback")
        self.c_resume = QCheckBox("Resume the last song (and position) when ISAI starts")
        self.c_resume.toggled.connect(lambda x: win.set_pref("resume", x))
        v.addWidget(self.c_resume)
        r = QHBoxLayout(); r.addWidget(QLabel("Playback speed"))
        self.speed = QComboBox()
        for sp in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            self.speed.addItem(f"{sp:g}x", sp)
        self.speed.currentIndexChanged.connect(lambda i: win.set_speed(self.speed.itemData(i)))
        r.addWidget(self.speed); r.addStretch(); v.addLayout(r)

        v = card("Appearance")
        self.c_dyn = QCheckBox("Background colour follows the album art of the playing song")
        self.c_dyn.toggled.connect(win.set_dynamic_bg)
        self.c_clean = QCheckBox("Hide website tags in titles and artists  (e.g. “- MassTamilan.com”, “:: isaiwave.com”)")
        self.c_clean.toggled.connect(win.set_clean_titles)
        v.addWidget(self.c_dyn); v.addWidget(self.c_clean)

        v = card("Lyrics")
        self.c_lrc = QCheckBox("Load a .lrc file automatically when it sits next to the song with the same name")
        self.c_lrc.toggled.connect(lambda x: (win.set_pref("auto_lrc", x), win.refresh_lyrics()))
        v.addWidget(self.c_lrc)
        n = QLabel("Load lyrics by hand from Now Playing → “Load .lrc file…”, or drop a .lrc file on the window.")
        n.setObjectName("sub"); n.setWordWrap(True); v.addWidget(n)

        v = card("Keyboard shortcuts")
        keys = [("Space", "Play / pause"), ("Ctrl + → / ←", "Next / previous"), ("Shift + → / ←", "Seek ±5 s"),
                ("Ctrl + ↑ / ↓", "Volume"), ("M", "Mute"), ("Ctrl + S / R", "Shuffle / repeat"),
                ("Ctrl + L", "Like current song"), ("Ctrl + F", "Search"), ("Ctrl + Y", "Now Playing & lyrics"),
                ("Ctrl + Q", "Queue"), ("Ctrl + O / Shift + O", "Add files / folder"), ("Esc", "Back")]
        grid = "".join(f"<tr><td style='padding:3px 24px 3px 0;color:{ACCENT}'><b>{k}</b></td>"
                       f"<td style='color:{MUTED}'>{d}</td></tr>" for k, d in keys)
        kl = QLabel(f"<table>{grid}</table>"); kl.setTextFormat(Qt.RichText); v.addWidget(kl)

        v = card("About")
        self.about = QLabel(); self.about.setObjectName("sub"); self.about.setWordWrap(True)
        self.about.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.about)
        lay.addStretch()

    def refresh(self):
        w = self.win
        s = w.store
        self.lib_lbl.setText(f"{len(s.library)} songs  •  {len(s.playlists)} playlists  •  {len(s.liked)} favorites")
        for c, key, dflt in ((self.c_resume, "resume", True), (self.c_dyn, "dyn_bg", True),
                             (self.c_lrc, "auto_lrc", True), (self.c_clean, "clean_titles", False)):
            c.blockSignals(True); c.setChecked(bool(s.settings.get(key, dflt))); c.blockSignals(False)
        self.speed.blockSignals(True)
        self.speed.setCurrentIndex(max(0, self.speed.findData(w.speed))); self.speed.blockSignals(False)
        self.about.setText(f"ISAI — a lightweight offline music player.\nYour library and settings are stored in:\n{s.file}")


# ───────────────────────────── main window ─────────────────────────────
def make_logo() -> QPixmap:
    pm = QPixmap(88, 88)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(255, 255, 255, 28), 2))
    p.setBrush(QColor(255, 255, 255, 22))
    p.drawRoundedRect(QRectF(2, 2, 84, 84), 22, 22)
    p.translate(22, 22)
    p.scale(44 / 24, 44 / 24)
    _glyph(p, "note", QColor(ACCENT), "")
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


class MainWindow(QMainWindow):
    TRACK_KEYS = ("all", "liked", "recent")
    GRID_KEYS = ("artists", "albums", "folders", "playlists")
    PARENT = {"artist": "artists", "album": "albums", "folder": "folders", "pl": "playlists"}
    SINGULAR = {"artists": "artist", "albums": "album", "folders": "folder", "playlists": "pl"}
    TITLES = {"home": "Home", "now": "Now Playing", "settings": "Settings", "all": "Songs", "liked": "Favorites",
              "recent": "Recently Played", "artists": "Artists", "albums": "Albums", "folders": "Folders",
              "playlists": "Playlists"}
    NAV = [("home", "Home", "home"), ("now", "Now Playing", "wave"), ("all", "Songs", "note"),
           ("albums", "Albums", "disc"), ("artists", "Artists", "person"), ("playlists", "Playlists", "list"),
           ("liked", "Favorites", "heart"), ("recent", "Recently Played", "clock"), ("folders", "Folders", "folder")]

    def __init__(self):
        super().__init__()
        self.store = Store()
        st = self.store.settings
        self.setWindowTitle(APP)
        self.resize(1280, 780)
        self.setMinimumSize(1000, 600)
        self.setAcceptDrops(True)

        # playback state
        self.context: list[str] = []
        self.order: list[str] = []
        self.pos = -1
        self.user_queue: list[str] = []
        self.history: list[str] = []
        self.current: str | None = None
        self.shuffle = bool(st.get("shuffle", False))
        self.repeat = int(st.get("repeat", 0)) % 3
        self.volume = min(100, max(0, int(st.get("volume", 70))))
        self.muted = bool(st.get("muted", False))
        sp = st.get("speed", 1.0)
        self.speed = sp if sp in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0) else 1.0
        self.sleep_timer = QTimer(self)
        self.sleep_timer.setSingleShot(True)
        self.sleep_timer.timeout.connect(self._sleep_fire)
        self.sleep_minutes = 0
        self.sleep_end = False
        self.pending_seek = 0
        self.fail_streak = 0
        self._token = 0
        self._err_token = -1
        self.scanner: ScanThread | None = None
        self.backlog: list = []
        self.view_key = "home"
        self.prev_view = "home"
        self.collapsed = False
        self.group_map: dict = {}
        self.cover_cache: OrderedDict = OrderedDict()
        self._cb: OrderedDict = OrderedDict()
        self.tint_cache: dict[str, QColor] = {}
        self.queue_dlg: QueueDialog | None = None

        self.audio = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio)
        self.player.setPlaybackRate(self.speed)

        self._rt = QTimer(self)
        self._rt.setSingleShot(True)
        self._rt.timeout.connect(self.refresh_view)

        self._build_ui()
        self._build_shortcuts()
        self._connect_player()
        self.apply_volume()
        self.update_mode_buttons()

        g = st.get("geometry")
        if isinstance(g, str):
            try:
                self.restoreGeometry(QByteArray.fromBase64(g.encode()))
            except Exception:
                pass
        if st.get("collapsed"):
            self.toggle_sidebar()
        self.set_view(st.get("view", "home") if st.get("view") != "now" else "home")
        if st.get("resume", True):
            self._restore_last_track()

        self.autosave = QTimer(self)
        self.autosave.timeout.connect(self.save_state)
        self.autosave.start(20000)

    # ── UI construction ──
    def _nav_button(self, label, ic):
        b = QPushButton(label)
        b.setObjectName("nav")
        b.setIcon(nav_icon(ic)); b.setIconSize(QSize(20, 20))
        b.setCursor(Qt.PointingHandCursor); b.setFocusPolicy(Qt.NoFocus)
        b.setToolTip(label); b.setProperty("full", label)
        return b

    def _build_ui(self):
        root = GradientBg()
        root.setObjectName("root")
        self.root = root
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        top = QHBoxLayout(); top.setSpacing(0)
        outer.addLayout(top, 1)

        # sidebar
        side = QFrame(); side.setObjectName("side"); side.setAttribute(Qt.WA_StyledBackground, True)
        side.setFixedWidth(240)
        self.side = side
        sl = QVBoxLayout(side); sl.setContentsMargins(14, 20, 14, 14); sl.setSpacing(3)
        brand = QHBoxLayout(); brand.setSpacing(12)
        logo = QLabel(); logo.setPixmap(make_logo()); logo.setFixedSize(44, 44)
        self.brand_txt = QWidget()
        bv = QVBoxLayout(self.brand_txt); bv.setContentsMargins(0, 0, 0, 0); bv.setSpacing(0)
        n = QLabel("ISAI"); n.setObjectName("brandName")
        s = QLabel("Your music. Your space."); s.setObjectName("brandSub")
        bv.addWidget(n); bv.addWidget(s)
        brand.addWidget(logo); brand.addWidget(self.brand_txt, 1)
        sl.addLayout(brand); sl.addSpacing(22)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav: dict[str, QPushButton] = {}
        for key, label, ic in self.NAV:
            b = self._nav_button(label, ic)
            self._register_nav(key, b); sl.addWidget(b)
        sl.addStretch()
        b = self._nav_button("Settings", "gear"); self._register_nav("settings", b); sl.addWidget(b)
        self.btn_collapse = QPushButton("Collapse"); self.btn_collapse.setObjectName("navDim")
        self.btn_collapse.setIcon(icon("chev_left", DIM, MUTED, size=20)); self.btn_collapse.setIconSize(QSize(20, 20))
        self.btn_collapse.setCursor(Qt.PointingHandCursor); self.btn_collapse.setFocusPolicy(Qt.NoFocus)
        self.btn_collapse.clicked.connect(self.toggle_sidebar)
        sl.addWidget(self.btn_collapse)
        top.addWidget(side)

        # pages
        self.pages = QStackedWidget(); self.pages.setObjectName("pages")
        self.home = HomePage(self); self.npage = NowPlayingPage(self)
        self.tpage = TrackPage(self); self.gpage = GridPage(self); self.spage = SettingsPage(self)
        for pg in (self.home, self.npage, self.tpage, self.gpage, self.spage):
            self.pages.addWidget(pg)
        self.model, self.table = self.tpage.model, self.tpage.table
        self.lyrics_page = self.npage.lyrics
        self.lyrics_page.loadRequested.connect(self.load_lyrics_dialog)
        self.lyrics_page.clearRequested.connect(self.remove_lyrics)
        self.lyrics_page.seekRequested.connect(lambda ms: self.current and self.player.setPosition(ms))
        top.addWidget(self.pages, 1)

        # player bar
        bar = QFrame(); bar.setObjectName("bar"); bar.setAttribute(Qt.WA_StyledBackground, True)
        bar.setFixedHeight(96)
        bl = QHBoxLayout(bar); bl.setContentsMargins(18, 6, 18, 6); bl.setSpacing(14)
        left = QHBoxLayout(); left.setSpacing(14)
        self.art = QLabel(); self.art.setFixedSize(62, 62)
        txt = QVBoxLayout(); txt.setSpacing(2); txt.addStretch()
        self.np_title = ElidedLabel(); self.np_title.setObjectName("npTitle")
        self.np_artist = ElidedLabel(); self.np_artist.setObjectName("npArtist")
        txt.addWidget(self.np_title); txt.addWidget(self.np_artist); txt.addStretch()
        self.btn_like = tool_button("heart", 20, "Add to Favorites  (Ctrl+L)")
        self.btn_like.clicked.connect(lambda: self.current and self.toggle_like([self.current]))
        left.addWidget(self.art); left.addLayout(txt, 1); left.addWidget(self.btn_like)
        lw = QWidget(); lw.setLayout(left); lw.setMinimumWidth(260)
        bl.addWidget(lw, 3)

        center = QVBoxLayout(); center.setSpacing(0); center.addStretch()
        ctl = QHBoxLayout(); ctl.setSpacing(14); ctl.addStretch()
        self.btn_shuffle = tool_button("shuffle", 20, "Shuffle  (Ctrl+S)")
        self.btn_prev = tool_button("prev", 22, "Previous  (Ctrl+Left)")
        self.btn_play = QPushButton(); self.btn_play.setObjectName("playBtn"); self.btn_play.setFixedSize(52, 52)
        self.btn_play.setIconSize(QSize(24, 24)); self.btn_play.setCursor(Qt.PointingHandCursor)
        self.btn_play.setFocusPolicy(Qt.NoFocus); self.btn_play.setToolTip("Play / Pause  (Space)")
        self.btn_next = tool_button("next", 22, "Next  (Ctrl+Right)")
        self.btn_repeat = tool_button("repeat", 20, "Repeat  (Ctrl+R)")
        for w in (self.btn_shuffle, self.btn_prev, self.btn_play, self.btn_next, self.btn_repeat):
            ctl.addWidget(w)
        ctl.addStretch()
        center.addLayout(ctl)
        seek = QHBoxLayout(); seek.setSpacing(10)
        self.lbl_pos = QLabel("0:00"); self.lbl_pos.setObjectName("time"); self.lbl_pos.setFixedWidth(46)
        self.lbl_pos.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.lbl_dur = QLabel("0:00"); self.lbl_dur.setObjectName("time"); self.lbl_dur.setFixedWidth(46)
        self.seek = ClickSlider(); self.seek.setRange(0, 0); self.seek.setEnabled(False)
        seek.addWidget(self.lbl_pos); seek.addWidget(self.seek, 1); seek.addWidget(self.lbl_dur)
        center.addLayout(seek); center.addStretch()
        cw = QWidget(); cw.setLayout(center); cw.setMinimumWidth(380); cw.setMaximumWidth(760)
        bl.addWidget(cw, 5)

        right = QHBoxLayout(); right.setSpacing(6); right.addStretch()
        self.btn_more = tool_button("more", 20, "More: speed, sleep timer, lyrics…")
        self.more_menu = QMenu(self)
        self.more_menu.aboutToShow.connect(self.build_more_menu)
        self.btn_more.setMenu(self.more_menu); self.btn_more.setPopupMode(QToolButton.InstantPopup)
        self.btn_lyrics = tool_button("lyrics", 20, "Now Playing & lyrics  (Ctrl+Y)")
        self.btn_queue = tool_button("queue", 20, "Queue  (Ctrl+Q)")
        self.btn_vol = tool_button("vol", 20, "Mute  (M)")
        self.vol = ClickSlider(wheel_step=5); self.vol.setRange(0, 100); self.vol.setFixedWidth(110)
        for w in (self.btn_more, self.btn_lyrics, self.btn_queue, self.btn_vol, self.vol):
            right.addWidget(w)
        rw = QWidget(); rw.setLayout(right); rw.setMinimumWidth(290)
        bl.addWidget(rw, 3)
        outer.addWidget(bar)
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().hide()

        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_next.clicked.connect(lambda: self.go_next())
        self.btn_prev.clicked.connect(self.go_prev)
        self.btn_shuffle.clicked.connect(self.toggle_shuffle)
        self.btn_repeat.clicked.connect(self.cycle_repeat)
        self.btn_queue.clicked.connect(self.show_queue)
        self.btn_lyrics.clicked.connect(self.toggle_now)
        self.btn_vol.clicked.connect(self.toggle_mute)
        self.vol.userMoved.connect(self.on_volume_user)
        self.seek.userMoved.connect(lambda v: self.lbl_pos.setText(fmt_time(v)))
        self.seek.userReleased.connect(self.on_seek_release)
        self.set_play_icons(False)
        self.set_now_playing_ui()

    def _register_nav(self, key, btn):
        btn.setCheckable(True)
        self.nav_group.addButton(btn)
        self.nav[key] = btn
        btn.clicked.connect(lambda _=False, k=key: self.set_view(k))

    def toggle_sidebar(self):
        self.collapsed = not self.collapsed
        c = self.collapsed
        self.side.setFixedWidth(76 if c else 240)
        for b in self.nav.values():
            b.setText("" if c else b.property("full"))
        self.brand_txt.setVisible(not c)
        self.btn_collapse.setText("" if c else "Collapse")
        self.btn_collapse.setIcon(icon("chev_right" if c else "chev_left", DIM, MUTED, size=20))

    def _build_shortcuts(self):
        def sc(keys, fn):
            s = QShortcut(QKeySequence(keys), self)
            s.setContext(Qt.WindowShortcut)
            s.activated.connect(fn)
        sc("Space", self.toggle_play)
        sc("Ctrl+Right", lambda: self.go_next())
        sc("Ctrl+Left", self.go_prev)
        sc("Shift+Right", lambda: self.seek_relative(5000))
        sc("Shift+Left", lambda: self.seek_relative(-5000))
        sc("Ctrl+Up", lambda: self.change_volume(5))
        sc("Ctrl+Down", lambda: self.change_volume(-5))
        sc("M", self.toggle_mute)
        sc("Ctrl+S", self.toggle_shuffle)
        sc("Ctrl+R", self.cycle_repeat)
        sc("Ctrl+L", lambda: self.current and self.toggle_like([self.current]))
        sc("Ctrl+F", self.focus_search)
        sc("Ctrl+O", self.add_files)
        sc("Ctrl+Shift+O", self.add_folder)
        sc("Ctrl+Q", self.show_queue)
        sc("Ctrl+Y", self.toggle_now)
        sc("Esc", self.escape)
        sc(Qt.Key_MediaTogglePlayPause, self.toggle_play)
        sc(Qt.Key_MediaPlay, self.toggle_play)
        sc(Qt.Key_MediaNext, lambda: self.go_next())
        sc(Qt.Key_MediaPrevious, self.go_prev)

    def _connect_player(self):
        p = self.player
        p.positionChanged.connect(self.on_position)
        p.durationChanged.connect(self.on_duration)
        p.playbackStateChanged.connect(self.on_state)
        p.mediaStatusChanged.connect(self.on_status)
        p.errorOccurred.connect(self.on_error)

    # ── small utilities ──
    def toast(self, msg, ms=5000):
        sb = self.statusBar()
        sb.show()
        sb.showMessage(msg, ms)
        QTimer.singleShot(ms + 100 if ms else 8000, lambda: sb.hide() if not sb.currentMessage() else None)

    def valid(self, path):
        return bool(path) and path in self.store.library and os.path.isfile(path)

    def title_of(self, path):
        m = self.store.library.get(path)
        return m["title"] if m else Path(path or "").stem

    def is_playing(self):
        return self.player.playbackState() == QMediaPlayer.PlayingState

    def active_search(self):
        if self.view_key in self.TRACK_KEYS or self._kind() in self.PARENT and self.view_key.split(":")[0] != "now":
            if self.view_key in self.GRID_KEYS:
                return self.gpage.search
            return self.tpage.search
        return self.gpage.search if self.view_key in self.GRID_KEYS else None

    def focus_search(self):
        s = self.active_search()
        if s is not None:
            s.setFocus(); s.selectAll()

    def escape(self):
        if self.view_key == "now":
            self.toggle_now()
            return
        s = self.active_search()
        if s is not None and s.text():
            s.clear()
            return
        if self._kind() in self.PARENT:
            self.go_back()
            return
        self.table.setFocus()

    def focus_table(self):
        self.table.setFocus()
        if self.model.rows and not self.table.selectionModel().hasSelection():
            self.table.selectRow(0)

    # ── covers & colours ──
    def cover_bytes(self, path):
        if path in self._cb:
            self._cb.move_to_end(path)
            return self._cb[path]
        data = read_cover_bytes(path)
        self._cb[path] = data
        while len(self._cb) > 8:
            self._cb.popitem(last=False)
        return data

    def cover_pm(self, path, size, circle=False, dpr=1, radius=10):
        key = (path, size, circle, dpr)
        if key in self.cover_cache:
            self.cover_cache.move_to_end(key)
            return self.cover_cache[key] or None
        pm = None
        data = self.cover_bytes(path)
        if data:
            img = QPixmap()
            if img.loadFromData(data):
                pm = rounded(img, size, radius, dpr, circle)
        self.cover_cache[key] = pm or False
        while len(self.cover_cache) > 700:
            self.cover_cache.popitem(last=False)
        return pm

    def cover_for(self, paths, size, circle=False):
        for p in paths:
            pm = self.cover_pm(p, size, circle)
            if pm is not None:
                return pm
        return None

    def apply_tint(self):
        tint = QColor(DEFAULT_TINT)
        p = self.current
        if p and self.store.settings.get("dyn_bg", True):
            if p not in self.tint_cache:
                data = self.cover_bytes(p)
                img = QPixmap()
                self.tint_cache[p] = dominant_tint(img) if data and img.loadFromData(data) else QColor(DEFAULT_TINT)
            tint = self.tint_cache[p]
        self.root.set_tint(tint)

    # ── views / navigation ──
    def _kind(self, k=None):
        return (k or self.view_key).split(":", 1)[0]

    def _view_exists(self, k):
        if k in ("home", "now", "settings") + self.TRACK_KEYS + self.GRID_KEYS:
            return True
        if k.startswith("pl:"):
            return k[3:] in self.store.playlists
        return self._kind(k) in self.PARENT and bool(self.view_paths(k))

    def _view_title(self, k):
        if k in self.TITLES:
            return self.TITLES[k]
        kind, _, arg = k.partition(":")
        return (os.path.basename(arg) or arg) if kind == "folder" else arg

    def set_view(self, key):
        if not self._view_exists(key):
            key = "home"
        old = self.view_key
        if key == "now" and old != "now":
            self.prev_view = old
        self.view_key = key
        if key != old:
            for pg in (self.tpage, self.gpage):
                pg.search.blockSignals(True); pg.search.clear(); pg.search.blockSignals(False)
            self.tpage.table.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
            self.model.sort_col = -1
        page = {"home": self.home, "now": self.npage, "settings": self.spage}.get(key) or \
               (self.gpage if key in self.GRID_KEYS else self.tpage)
        self.pages.setCurrentWidget(page)
        self.refresh_view(keep_scroll=False)
        self.sync_nav()

    def sync_nav(self):
        k = self.view_key
        nk = self.PARENT.get(self._kind(k), k) if ":" in k else k
        b = self.nav.get(nk)
        if b is not None:
            b.setChecked(True)
        self.btn_lyrics.setIcon(icon("lyrics", ACCENT if k == "now" else MUTED, ACCENT if k == "now" else TEXT))

    def go_back(self):
        self.set_view(self.PARENT.get(self._kind(), "home"))

    def toggle_now(self):
        if self.view_key == "now":
            self.set_view(self.prev_view if self.prev_view != "now" else "home")
        else:
            self.set_view("now")

    def schedule_refresh(self):
        if not self._rt.isActive():
            self._rt.start(250)

    def refresh_view(self, keep_scroll=True):
        k = self.view_key
        if k == "home":
            self.home.refresh()
        elif k == "now":
            self.refresh_lyrics()
        elif k == "settings":
            self.spage.refresh()
        elif k in self.GRID_KEYS:
            self.refresh_grid(k)
        else:
            self.refresh_tracks(k, keep_scroll)
        self.update_view_play_icon()

    def view_paths(self, k=None):
        k = k or self.view_key
        lib = self.store.library
        kind, _, arg = k.partition(":")
        if k == "all":
            return list(lib.keys())
        if k == "liked":
            return [p for p in self.store.liked if p in lib]
        if k == "recent":
            return [p for p in self.store.recent if p in lib]
        if kind == "pl":
            return [p for p in self.store.playlists.get(arg, []) if p in lib]
        if kind == "artist":
            ps = [p for p, m in lib.items() if arg in split_artists(m["artist"])]
            ps.sort(key=lambda p: (lib[p]["album"].lower(), lib[p].get("track") or 9999, lib[p]["title"].lower()))
            return ps
        if kind == "album":
            ps = [p for p, m in lib.items() if m["album"] == arg]
            ps.sort(key=lambda p: (lib[p].get("track") or 9999, lib[p]["title"].lower()))
            return ps
        if kind == "folder":
            ps = [p for p in lib if os.path.dirname(p) == arg]
            ps.sort(key=lambda p: os.path.basename(p).lower())
            return ps
        return []

    def build_groups(self, kind):
        lib = self.store.library
        out = []
        if kind == "playlists":
            for name, ps in self.store.playlists.items():
                ps = [p for p in ps if p in lib]
                out.append((name, name, f"{len(ps)} song{'s' if len(ps) != 1 else ''}", ps))
            out.sort(key=lambda g: g[1].lower())
            return out
        d: dict[str, list[str]] = {}
        for p, m in lib.items():
            keys = split_artists(m["artist"]) if kind == "artists" else [m["album"]] if kind == "albums" else [os.path.dirname(p)]
            for key in keys:
                d.setdefault(key, []).append(p)
        for key, ps in d.items():
            n = f"{len(ps)} song{'s' if len(ps) != 1 else ''}"
            if kind == "folders":
                name, sub = os.path.basename(key) or key, n
            elif kind == "albums":
                firsts = [split_artists(lib[p]["artist"])[0] for p in ps]
                name, sub = key, f"{max(set(firsts), key=firsts.count)}  •  {n}"
            else:
                name, sub = key, n
            out.append((key, name, sub, ps))
        out.sort(key=lambda g: g[1].lower())
        return out

    def refresh_tracks(self, k, keep_scroll=True):
        pg = self.tpage
        kind = self._kind(k)
        pg.back_btn.setVisible(kind in self.PARENT)
        pg.title_lbl.setFullText(self._view_title(k))
        pg.more_btn.setVisible(k.startswith("pl:") or k in ("recent", "all", "liked") or kind in self.PARENT)
        q = pg.search.text().strip().lower()
        sb = self.table.verticalScrollBar()
        scroll = sb.value() if keep_scroll else 0
        paths = self.view_paths(k)
        lib = self.store.library
        if q:
            paths = [p for p in paths if q in lib[p]["title"].lower() or q in lib[p]["artist"].lower()
                     or q in lib[p]["album"].lower()]
        self.model.set_paths(paths)
        self.model.set_now(self.current, self.is_playing())
        sb.setValue(scroll)
        dur = sum(lib[p]["duration"] for p in paths)
        if q:
            pg.sub_lbl.setText(f"{len(paths)} result{'s' if len(paths) != 1 else ''}")
        else:
            pg.sub_lbl.setText(f"{len(paths)} song{'s' if len(paths) != 1 else ''}" + (f"  •  {fmt_total(dur)}" if paths else ""))
        if paths:
            pg.stack.setCurrentIndex(0)
            return
        if q:
            pg.show_empty(f"No results for “{pg.search.text().strip()}”", "Check the spelling or try a different keyword.")
        elif k == "all":
            pg.show_empty("Your library is empty", "Add songs or a whole folder — or just drag & drop them here.", True)
        elif k == "liked":
            pg.show_empty("Songs you favorite will appear here", "Tap the heart next to a song, or right-click a song → Add to Favorites.")
        elif k == "recent":
            pg.show_empty("Nothing played yet", "Songs you listen to will show up here.")
        else:
            pg.show_empty("This playlist is empty" if k.startswith("pl:") else "No songs here",
                          "Right-click any song → Add to playlist.")

    def refresh_grid(self, kind):
        pg = self.gpage
        q = pg.search.text().strip().lower()
        groups = self.build_groups(kind)
        total = len(groups)
        if q:
            groups = [g for g in groups if q in g[1].lower() or q in g[2].lower()]
        self.group_map = {g[0]: g for g in groups}
        pg.title_lbl.setFullText(self._view_title(kind))
        word = {"artists": "artist", "albums": "album", "folders": "folder", "playlists": "playlist"}[kind]
        pg.sub_lbl.setText(f"{len(groups)} result{'s' if len(groups) != 1 else ''}" if q else f"{total} {word}{'s' if total != 1 else ''}")
        with_new = kind == "playlists" and not q
        if groups or with_new:
            pg.stack.setCurrentIndex(0)
            pg.fill(kind, groups, with_new)
        elif q:
            pg.show_empty(f"No results for “{pg.search.text().strip()}”", "Check the spelling or try a different keyword.")
        else:
            pg.show_empty("Your library is empty", "Add songs or a whole folder — or just drag & drop them here.", True)

    def open_group(self, item):
        key = item.data(Qt.UserRole)
        if key == "__new__":
            self.new_playlist()
            return
        kind = self.SINGULAR.get(self.view_key)
        if kind and key is not None:
            self.set_view(f"{kind}:{key}")

    def groups_menu(self, pos):
        grid = self.gpage.grid
        it = grid.itemAt(pos)
        if not it or it.data(Qt.UserRole) == "__new__":
            return
        g = self.group_map.get(it.data(Qt.UserRole))
        if not g:
            return
        paths = g[3]
        m = QMenu(self)
        m.addAction("Open", lambda: self.open_group(it))
        if paths:
            m.addAction("Play", lambda: self.play_track(random.choice(paths) if self.shuffle else paths[0], context=paths))
            m.addAction("Play next", lambda: self.add_to_queue(paths, front=True))
            m.addAction("Add to queue", lambda: self.add_to_queue(paths))
            if self.view_key != "playlists":
                sub = m.addMenu("Add to playlist")
                sub.addAction("＋ New playlist…", lambda: self.new_playlist(paths))
                for n in self.store.playlists:
                    sub.addAction(n, lambda n=n: self.add_to_playlist(n, paths))
        if self.view_key == "playlists":
            m.addSeparator()
            m.addAction("Rename…", lambda: self.rename_playlist(g[0]))
            m.addAction("Delete", lambda: self.delete_playlist(g[0]))
        m.exec(grid.viewport().mapToGlobal(pos))

    def build_page_menu(self):
        m = self.tpage.more_menu
        m.clear()
        k = self.view_key
        rows = list(self.model.rows)
        if rows:
            m.addAction("Play next", lambda: self.add_to_queue(rows, front=True))
            m.addAction("Add all to queue", lambda: self.add_to_queue(rows))
        if k.startswith("pl:"):
            name = k[3:]
            m.addSeparator()
            m.addAction("Rename playlist…", lambda: self.rename_playlist(name))
            m.addAction("Delete playlist", lambda: self.delete_playlist(name))
        elif k == "recent":
            m.addSeparator()
            m.addAction("Clear listening history", self.clear_history)

    def on_header_click(self, col):
        h = self.table.horizontalHeader()
        if self.model.sort_col == col:
            if self.model.sort_order == Qt.AscendingOrder:
                order, newcol = Qt.DescendingOrder, col
            else:
                order, newcol = Qt.AscendingOrder, -1
        else:
            order, newcol = Qt.AscendingOrder, col
        h.setSortIndicator(newcol, order)
        self.model.apply_sort(newcol, order)

    def update_view_play_icon(self):
        playing_here = self.is_playing() and self.current in self.model.rows
        self.tpage.play_btn.setIcon(icon("pause" if playing_here else "play", "#1a1208", "#1a1208"))
        self.tpage.play_btn.setEnabled(bool(self.model.rows))

    def on_view_play(self):
        rows = self.model.rows
        if not rows:
            return
        if self.current in rows:
            self.toggle_play()
            return
        self.play_track(random.choice(rows) if self.shuffle else rows[0], context=rows)

    def on_row_play(self, row):
        if 0 <= row < len(self.model.rows):
            self.play_track(self.model.rows[row], context=self.model.rows)

    # ── playback core ──
    def rebuild_order(self):
        ctx = [p for p in self.context if p in self.store.library]
        if self.shuffle:
            rest = [p for p in ctx if p != self.current]
            random.shuffle(rest)
            if self.current in ctx:
                self.order, self.pos = [self.current] + rest, 0
            else:
                self.order, self.pos = rest, -1
        else:
            self.order = ctx
            self.pos = ctx.index(self.current) if self.current in ctx else -1

    def play_track(self, path, context=None, push_history=True, in_queue=False, autoplay=True):
        if not self.valid(path):
            self.toast(f"Can't play “{self.title_of(path)}” — file not found")
            return False
        if push_history and self.current and self.current != path:
            self.history.append(self.current)
            del self.history[:-300]
        same = path == self.current
        self.current = path
        if context is not None:
            self.context = list(context)
            self.rebuild_order()
        elif not in_queue and path in self.order:
            self.pos = self.order.index(path)
        if autoplay:
            r = self.store.recent
            if path in r:
                r.remove(path)
            r.insert(0, path)
            del r[200:]
        self._token += 1
        url = QUrl.fromLocalFile(path)
        if same and self.player.source() == url and self.player.error() == QMediaPlayer.NoError:
            self.player.setPosition(0)
        else:
            self.player.setSource(url)
        if autoplay:
            self.player.play()
        self.set_now_playing_ui()
        self.refresh_queue()
        return True

    def _take_next(self):
        while self.user_queue:
            p = self.user_queue.pop(0)
            if self.valid(p):
                return p, True
        n = len(self.order)
        if not n:
            return None, False
        for i in range(self.pos + 1, n):
            if self.valid(self.order[i]):
                return self.order[i], False
        if self.repeat == 1:
            if self.shuffle and n > 1:
                random.shuffle(self.order)
                if self.order[0] == self.current:
                    j = random.randrange(1, n)
                    self.order[0], self.order[j] = self.order[j], self.order[0]
            for i in range(n):
                if self.valid(self.order[i]):
                    return self.order[i], False
        return None, False

    def go_next(self, auto=False):
        p, from_q = self._take_next()
        if p is None:
            if self.current and self.valid(self.current):
                self.player.setPosition(0)
                self.player.pause()
            self.toast("End of the list — turn on Repeat to keep going", 3000)
            self.refresh_queue()
            return
        self.play_track(p, in_queue=from_q)

    def go_prev(self):
        if not self.current:
            return
        if self.player.position() > 3000 or not self.history:
            self.player.setPosition(0)
            return
        while self.history:
            p = self.history.pop()
            if p != self.current and self.valid(p):
                self.play_track(p, push_history=False)
                return
        self.player.setPosition(0)

    def toggle_play(self):
        if self.is_playing():
            self.player.pause()
            return
        if self.current and self.valid(self.current):
            if self.player.mediaStatus() == QMediaPlayer.EndOfMedia:
                self.player.setPosition(0)
            self.player.play()
            return
        rows = self.model.rows if self.view_key in self.TRACK_KEYS or self._kind() in self.PARENT else []
        rows = rows or list(self.store.library)
        if not rows:
            self.toast("Add some music first")
            return
        sel = self.table.selected_rows() if self.model.rows else []
        start = rows[sel[0]] if sel and rows is self.model.rows else (random.choice(rows) if self.shuffle else rows[0])
        self.play_track(start, context=rows)

    def seek_relative(self, ms):
        if self.current and self.player.duration() > 0:
            self.player.setPosition(min(max(0, self.player.position() + ms), self.player.duration()))

    def on_seek_release(self, v):
        if self.current:
            self.player.setPosition(v)

    def toggle_shuffle(self):
        self.shuffle = not self.shuffle
        self.rebuild_order()
        self.update_mode_buttons()
        self.refresh_queue()
        self.toast("Shuffle on" if self.shuffle else "Shuffle off", 1500)

    def cycle_repeat(self):
        self.repeat = (self.repeat + 1) % 3
        self.update_mode_buttons()
        self.toast(["Repeat off", "Repeat all", "Repeat one"][self.repeat], 1500)

    def update_mode_buttons(self):
        self.btn_shuffle.setIcon(icon("shuffle", ACCENT if self.shuffle else MUTED, ACCENT if self.shuffle else TEXT))
        on = self.repeat != 0
        self.btn_repeat.setIcon(icon("repeat", ACCENT if on else MUTED, ACCENT if on else TEXT, "one" if self.repeat == 2 else ""))

    # ── volume ──
    def apply_volume(self):
        lin = QAudio.convertVolume(self.volume / 100.0, QAudio.VolumeScale.LogarithmicVolumeScale,
                                   QAudio.VolumeScale.LinearVolumeScale)
        self.audio.setVolume(lin)
        self.audio.setMuted(self.muted)
        self.vol.blockSignals(True)
        self.vol.setValue(0 if self.muted else self.volume)
        self.vol.blockSignals(False)
        self.btn_vol.setIcon(icon("mute" if self.muted or self.volume == 0 else "vol"))

    def on_volume_user(self, v):
        self.volume = v
        self.muted = v == 0
        self.apply_volume()

    def change_volume(self, d):
        base = 0 if self.muted else self.volume
        self.volume = min(100, max(0, base + d))
        self.muted = self.volume == 0
        self.apply_volume()

    def toggle_mute(self):
        if self.muted or self.volume == 0:
            self.muted = False
            if self.volume == 0:
                self.volume = 50
        else:
            self.muted = True
        self.apply_volume()

    # ── player signals ──
    def on_position(self, pos):
        if not self.seek.isSliderDown():
            self.seek.setValue(pos)
            self.lbl_pos.setText(fmt_time(pos))
        if self.view_key == "now":
            self.lyrics_page.update_position(pos)

    def on_duration(self, dur):
        dur = max(0, dur)
        self.seek.setRange(0, dur)
        self.seek.setEnabled(dur > 0 and self.current is not None)
        self.lbl_dur.setText(fmt_time(dur))
        m = self.store.library.get(self.current) if self.current else None
        if m and dur > 0 and abs(m["duration"] - dur) > 2000:
            self.store.set_duration(self.current, dur)
            self.model.refresh_all()

    def on_state(self, _state):
        playing = self.is_playing()
        self.set_play_icons(playing)
        self.model.set_now(self.current, playing)
        self.update_view_play_icon()

    def set_play_icons(self, playing):
        self.btn_play.setIcon(icon("pause" if playing else "play", "#1a1208", "#1a1208"))

    def on_status(self, st):
        S = QMediaPlayer.MediaStatus
        if st in (S.LoadedMedia, S.BufferedMedia):
            self.fail_streak = 0
            if self.pending_seek:
                self.player.setPosition(self.pending_seek)
                self.pending_seek = 0
        elif st == S.EndOfMedia:
            QTimer.singleShot(0, self._ended)

    def _ended(self):
        if self.player.mediaStatus() != QMediaPlayer.MediaStatus.EndOfMedia:
            return
        if self.sleep_end:
            self.sleep_end = False
            self.toast("Sleep timer: stopped after this track")
            p, fq = self._take_next()
            if p:
                self.play_track(p, in_queue=fq, autoplay=False)
            else:
                self.player.setPosition(0)
                self.player.pause()
            return
        if self.repeat == 2:
            self.player.setPosition(0)
            self.player.play()
        else:
            self.go_next(auto=True)

    def on_error(self, err, msg):
        if err == QMediaPlayer.Error.NoError or self._err_token == self._token or not self.current:
            return
        self._err_token = self._token
        self.toast(f"Couldn't play “{self.title_of(self.current)}”: {msg or 'unsupported or corrupt file'}")
        self.fail_streak += 1
        if self.fail_streak <= 15 and (self.user_queue or len(self.order) > 1):
            QTimer.singleShot(500, lambda t=self._token: self._skip_after_error(t))

    def _skip_after_error(self, token):
        if token == self._token:
            self.go_next(auto=True)

    # ── now playing UI ──
    def set_now_playing_ui(self):
        p = self.current
        m = self.store.library.get(p) if p else None
        if m:
            self.np_title.setFullText(m["title"])
            self.np_artist.setFullText(m["artist"])
            self.art.setPixmap(self.cover_pm(p, 62, False, 2, 8) or rounded(placeholder_art(m["album"], 62), 62, 8))
            self.npage.set_track(m, self.cover_pm(p, NowPlayingPage.ART, False, 1, 16))
            self.setWindowTitle(f"{m['title']} • {m['artist']} — {APP}")
            self.btn_like.setEnabled(True)
        else:
            self.np_title.setFullText("Nothing playing")
            self.np_artist.setFullText("Pick a song to start")
            self.art.setPixmap(rounded(placeholder_art("none", 62), 62, 8))
            self.npage.set_track(None, None)
            self.setWindowTitle(f"{APP} Music Player")
            self.btn_like.setEnabled(False)
            self.seek.setValue(0); self.seek.setRange(0, 0); self.seek.setEnabled(False)
            self.lbl_pos.setText("0:00"); self.lbl_dur.setText("0:00")
        self.apply_tint()
        self.update_like_button()
        self.model.set_now(p, self.is_playing())
        self.update_view_play_icon()
        if self.view_key == "now":
            self.refresh_lyrics()
        elif self.view_key == "home":
            self.home.refresh()

    def update_like_button(self):
        liked = bool(self.current) and self.current in self.store.liked
        self.btn_like.setIcon(icon("heart_on", ACCENT, ACCENT) if liked else icon("heart"))
        self.btn_like.setToolTip("Remove from Favorites  (Ctrl+L)" if liked else "Add to Favorites  (Ctrl+L)")

    # ── queue ──
    def show_queue(self):
        if self.queue_dlg is None:
            self.queue_dlg = QueueDialog(self)
        if self.queue_dlg.isVisible():
            self.queue_dlg.hide()
        else:
            self.queue_dlg.show()
            self.queue_dlg.raise_()

    def refresh_queue(self):
        if self.queue_dlg is not None and self.queue_dlg.isVisible():
            self.queue_dlg.refresh()

    def add_to_queue(self, paths, front=False):
        paths = [p for p in paths if self.valid(p)]
        if not paths:
            return
        if front:
            self.user_queue[0:0] = paths
        else:
            self.user_queue.extend(paths)
        self.toast(f"{'Will play next' if front else 'Added to queue'}: {len(paths)} song{'s' if len(paths) > 1 else ''}", 2500)
        self.refresh_queue()

    def clear_queue(self):
        self.user_queue.clear()
        self.refresh_queue()

    # ── favorites / playlists ──
    def toggle_like(self, paths):
        paths = [p for p in paths if p in self.store.library]
        if not paths:
            return
        if all(p in self.store.liked for p in paths):
            for p in paths:
                self.store.liked.remove(p)
            self.toast("Removed from Favorites", 2000)
        else:
            for p in reversed(paths):
                if p not in self.store.liked:
                    self.store.liked.insert(0, p)
            self.toast("Added to Favorites", 2000)
        self.store.save()
        self.update_like_button()
        if self.view_key in ("liked", "home"):
            self.refresh_view()

    def _ask_name(self, title, default=""):
        while True:
            name, ok = QInputDialog.getText(self, title, "Playlist name:", text=default)
            if not ok:
                return None
            name = name.strip()[:60]
            if not name:
                return None
            if any(n.lower() == name.lower() and n != default for n in self.store.playlists):
                QMessageBox.information(self, APP, f"A playlist named “{name}” already exists.")
                default = name
                continue
            return name

    def new_playlist(self, paths=None):
        name = self._ask_name("New playlist")
        if not name:
            return
        self.store.playlists[name] = []
        if paths:
            self.add_to_playlist(name, paths, refresh=False)
        self.store.save()
        self.toast(f"Created playlist “{name}”", 2500)
        if self.view_key == "playlists":
            self.refresh_view()

    def add_to_playlist(self, name, paths, refresh=True):
        pl = self.store.playlists.get(name)
        if pl is None:
            return
        new = [p for p in paths if p in self.store.library and p not in pl]
        pl.extend(dict.fromkeys(new))
        self.store.save()
        self.toast(f"Added {len(new)} to “{name}”" if new else f"Already in “{name}”", 2500)
        if refresh and self.view_key in ("pl:" + name, "playlists"):
            self.refresh_view()

    def rename_playlist(self, name):
        new = self._ask_name("Rename playlist", name)
        if not new or new == name:
            return
        self.store.playlists = {(new if n == name else n): v for n, v in self.store.playlists.items()}
        if self.view_key == "pl:" + name:
            self.view_key = "pl:" + new
        self.store.save()
        self.refresh_view()

    def delete_playlist(self, name):
        if QMessageBox.question(self, APP, f"Delete playlist “{name}”?\nYour songs stay in the library.") != QMessageBox.Yes:
            return
        self.store.playlists.pop(name, None)
        self.store.save()
        if self.view_key == "pl:" + name:
            self.set_view("playlists")
        else:
            self.refresh_view()

    # ── table context menu / deletion ──
    def selected_paths(self):
        return [self.model.rows[r] for r in self.table.selected_rows() if r < len(self.model.rows)]

    def table_menu(self, pos):
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        if idx.row() not in self.table.selected_rows():
            self.table.selectRow(idx.row())
        paths = self.selected_paths()
        if not paths:
            return
        one = len(paths) == 1
        m = QMenu(self)
        m.addAction("Play", lambda: self.play_track(paths[0], context=self.model.rows))
        m.addAction("Play next", lambda: self.add_to_queue(paths, front=True))
        m.addAction("Add to queue", lambda: self.add_to_queue(paths))
        m.addSeparator()
        all_liked = all(p in self.store.liked for p in paths)
        m.addAction("Remove from Favorites" if all_liked else "Add to Favorites", lambda: self.toggle_like(paths))
        sub = m.addMenu("Add to playlist")
        sub.addAction("＋ New playlist…", lambda: self.new_playlist(paths))
        if self.store.playlists:
            sub.addSeparator()
        for n in self.store.playlists:
            sub.addAction(n, lambda n=n: self.add_to_playlist(n, paths))
        if self.view_key.startswith("pl:"):
            m.addAction("Remove from this playlist", lambda: self.remove_from_playlist(paths))
        m.addSeparator()
        if one:
            self.add_goto_actions(m, paths[0])
            m.addAction("Show in folder", lambda: reveal_in_folder(paths[0]))
        m.addAction("Remove from library…", lambda: self.remove_from_library(paths))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def add_goto_actions(self, menu, path):
        m = self.store.library.get(path)
        if not m:
            return
        arts = split_artists(m["artist"])
        if len(arts) == 1:
            menu.addAction(f"Go to artist: {arts[0]}", lambda a=arts[0]: self.set_view("artist:" + a))
        else:
            sub = menu.addMenu("Go to artist")
            for a in arts:
                sub.addAction(a, lambda a=a: self.set_view("artist:" + a))
        menu.addAction("Go to album", lambda: self.set_view("album:" + m["album"]))
        menu.addAction("Go to folder", lambda: self.set_view("folder:" + os.path.dirname(path)))

    def remove_from_playlist(self, paths):
        name = self.view_key[3:]
        pl = self.store.playlists.get(name)
        if pl is None:
            return
        s = set(paths)
        self.store.playlists[name] = [p for p in pl if p not in s]
        self.store.save()
        self.refresh_view()

    def delete_selected(self):
        paths = self.selected_paths()
        if not paths:
            return
        if self.view_key.startswith("pl:"):
            self.remove_from_playlist(paths)
        elif self.view_key == "liked":
            self.toggle_like(paths)
        elif self.view_key == "recent":
            s = set(paths)
            self.store.recent = [p for p in self.store.recent if p not in s]
            self.refresh_view()
        else:
            self.remove_from_library(paths)

    def remove_from_library(self, paths, confirm=True):
        if not paths:
            return
        if confirm:
            n = len(paths)
            box = QMessageBox.question(self, APP, f"Remove {n} song{'s' if n > 1 else ''} from the library?\n"
                                       "The files on disk are not deleted.")
            if box != QMessageBox.Yes:
                return
        s = set(paths)
        for p in s:
            self.store.remove(p)
            self.store.lyrics.pop(p, None)
        self.store.liked = [p for p in self.store.liked if p not in s]
        for n in self.store.playlists:
            self.store.playlists[n] = [p for p in self.store.playlists[n] if p not in s]
        self.store.recent = [p for p in self.store.recent if p not in s]
        self.user_queue = [p for p in self.user_queue if p not in s]
        self.history = [p for p in self.history if p not in s]
        if self.current in s:
            self.player.stop()
            self.player.setSource(QUrl())
            self.current = None
            self.pos = -1
        else:
            cur = self.current
            self.order = [p for p in self.order if p not in s]
            self.context = [p for p in self.context if p not in s]
            self.pos = self.order.index(cur) if cur in self.order else min(self.pos, len(self.order) - 1)
        self.store.save()
        if self.view_key.partition(":")[0] in self.PARENT and not self._view_exists(self.view_key):
            self.view_key = "home"
            self.set_view("all")
        self.set_now_playing_ui()
        self.refresh_view()
        self.refresh_queue()

    def cleanup_missing(self):
        gone = [p for p in self.store.raw if not os.path.isfile(p)]
        if not gone:
            self.toast("No missing files found", 3000)
            return
        self.remove_from_library(gone, confirm=False)
        self.toast(f"Removed {len(gone)} missing file{'s' if len(gone) > 1 else ''} from the library", 4000)

    def clear_history(self):
        self.store.recent = []
        self.store.save()
        self.toast("Listening history cleared", 2500)
        self.refresh_view()

    # ── adding music ──
    def add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Add music files", str(Path.home()), FILE_FILTER)
        self.add_paths(files)

    def add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Add music folder", str(Path.home()))
        if d:
            self.add_paths([d])

    def add_paths(self, paths, play_first=None):
        paths = [p for p in paths if p]
        if not paths:
            return
        if self.scanner is not None:
            self.backlog.append((paths, play_first))
            return
        t = ScanThread(paths, set(self.store.raw))
        t.batch.connect(self.on_scan_batch)
        t.summary.connect(functools.partial(self.on_scan_summary, play_first=play_first))
        t.finished.connect(self.on_scan_finished)
        self.scanner = t
        self.toast("Scanning for music…", 0)
        t.start()

    def on_scan_batch(self, items):
        for f, meta in items:
            self.store.add(f, meta)
        if self.view_key in ("home", "all") + self.GRID_KEYS:
            self.schedule_refresh()
        self.toast(f"Scanning… {len(self.store.library)} songs", 0)

    def on_scan_summary(self, added, skipped, play_first=None):
        msg = f"Added {added} song{'s' if added != 1 else ''}" if added else "No new songs found"
        if skipped:
            msg += f" ({skipped} unreadable file{'s' if skipped > 1 else ''} skipped)"
        self.toast(msg, 6000)
        self.store.save()
        if self.view_key in ("home", "all", "settings") + self.GRID_KEYS:
            self.refresh_view()
        if play_first:
            f = os.path.abspath(play_first)
            if f in self.store.library:
                self.play_track(f, context=list(self.store.library))

    def on_scan_finished(self):
        t, self.scanner = self.scanner, None
        if t is not None:
            t.deleteLater()
        if self.backlog:
            p, pf = self.backlog.pop(0)
            self.add_paths(p, pf)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        files = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        lrcs = [f for f in files if f.lower().endswith(".lrc")]
        if lrcs and self.current:
            self.set_lyrics_file(lrcs[0])
        elif lrcs:
            self.toast("Play a song first, then drop its .lrc file")
        self.add_paths([f for f in files if not f.lower().endswith(".lrc")])

    # ── lyrics ──
    def find_lyrics_file(self, path):
        if path in self.store.lyrics:                       # explicit choice (empty string = removed)
            v = self.store.lyrics[path]
            return v if v and os.path.isfile(v) else None
        if not self.store.settings.get("auto_lrc", True):
            return None
        base = os.path.splitext(path)[0]
        for ext in (".lrc", ".LRC", ".Lrc"):
            if os.path.isfile(base + ext):
                return base + ext
        return None

    def refresh_lyrics(self):
        pg = self.lyrics_page
        m = self.store.library.get(self.current) if self.current else None
        if not m:
            pg.show_empty("Nothing playing", "Play a song to see its lyrics.", False)
            return
        pg.set_track(m["title"], m["artist"])
        lrc = self.find_lyrics_file(self.current)
        if lrc:
            try:
                lines, synced = parse_lrc(read_text_file(lrc))
            except Exception:
                lines, synced = [], False
            if lines:
                pg.set_lyrics(lines, synced)
                pg.update_position(self.player.position())
                return
        pg.show_empty("No lyrics loaded", "Click “Load .lrc file…” to choose a lyrics file for this song "
                      "(or drop a .lrc file on the window).")

    def load_lyrics_dialog(self):
        if not self.current:
            self.toast("Play a song first, then load its lyrics")
            return
        fn, _ = QFileDialog.getOpenFileName(self, "Load lyrics", os.path.dirname(self.current),
                                            "Lyrics (*.lrc *.txt);;All files (*)")
        if fn:
            self.set_lyrics_file(fn)

    def set_lyrics_file(self, fn):
        try:
            lines, synced = parse_lrc(read_text_file(fn))
        except Exception as e:
            QMessageBox.warning(self, APP, f"Couldn't read that file:\n{e}")
            return
        if not lines:
            QMessageBox.warning(self, APP, "That file doesn't contain any lyrics.")
            return
        self.store.lyrics[self.current] = fn
        self.store.save()
        if self.view_key != "now":
            self.set_view("now")
        else:
            self.refresh_lyrics()
        self.toast("Lyrics loaded (synced)" if synced else "Lyrics loaded (no timestamps — shown as plain text)", 4000)

    def remove_lyrics(self):
        if self.current:
            self.store.lyrics[self.current] = ""
            self.store.save()
            self.refresh_lyrics()

    # ── speed / sleep timer / more menu ──
    def build_more_menu(self):
        m = self.more_menu
        m.clear()
        sp = m.addMenu("Playback speed")
        grp = QActionGroup(sp)
        for r in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            a = sp.addAction(f"{r:g}x" + ("  (Normal)" if r == 1 else ""))
            a.setCheckable(True); a.setChecked(abs(r - self.speed) < 1e-6); grp.addAction(a)
            a.triggered.connect(lambda _=False, r=r: self.set_speed(r))
        sl = m.addMenu("Sleep timer")
        grp2 = QActionGroup(sl)
        off = not self.sleep_timer.isActive() and not self.sleep_end
        for label, mins, end in (("Off", 0, False), ("15 minutes", 15, False), ("30 minutes", 30, False),
                                 ("45 minutes", 45, False), ("1 hour", 60, False), ("End of current track", 0, True)):
            a = sl.addAction(label); a.setCheckable(True); grp2.addAction(a)
            a.setChecked(off if label == "Off" else (self.sleep_end if end else self.sleep_timer.isActive() and self.sleep_minutes == mins))
            a.triggered.connect(lambda _=False, mins=mins, end=end: self.set_sleep(mins, end))
        m.addSeparator()
        m.addAction("Lyrics / Now Playing", self.toggle_now)
        m.addAction("Load lyrics (.lrc)…", self.load_lyrics_dialog).setEnabled(bool(self.current))
        if self.current:
            self.add_goto_actions(m, self.current)
            m.addAction("Show in folder", lambda: reveal_in_folder(self.current))

    def set_speed(self, r):
        if r is None:
            return
        self.speed = r
        self.player.setPlaybackRate(r)
        self.toast(f"Playback speed {r:g}x", 2000)

    def set_sleep(self, minutes, end):
        self.sleep_timer.stop()
        self.sleep_end, self.sleep_minutes = False, 0
        if end:
            self.sleep_end = True
            self.toast("Sleep timer: will stop after the current track", 3500)
        elif minutes:
            self.sleep_minutes = minutes
            self.sleep_timer.start(minutes * 60000)
            self.toast(f"Sleep timer: playback will pause in {minutes} min", 3500)
        else:
            self.toast("Sleep timer off", 2000)

    def _sleep_fire(self):
        self.sleep_minutes = 0
        self.player.pause()
        self.toast("Sleep timer: playback paused", 6000)

    # ── settings ──
    def set_pref(self, key, val):
        self.store.settings[key] = val
        self.store.save()

    def set_dynamic_bg(self, on):
        self.set_pref("dyn_bg", bool(on))
        self.apply_tint()

    def set_clean_titles(self, on):
        self.store.clean = bool(on)
        self.store.make_view()
        self.set_pref("clean_titles", bool(on))
        self.set_now_playing_ui()
        self.refresh_view()
        self.refresh_queue()

    # ── state save / restore ──
    def _restore_last_track(self):
        p = self.store.settings.get("last_path")
        if isinstance(p, str) and self.valid(p):
            try:
                self.pending_seek = max(0, int(self.store.settings.get("last_pos", 0)))
            except Exception:
                self.pending_seek = 0
            self.context = list(self.store.library)
            self.play_track(p, autoplay=False, push_history=False)
            self.on_duration(self.player.duration())

    def save_state(self):
        s = self.store.settings
        s.update({
            "volume": self.volume, "muted": self.muted, "shuffle": self.shuffle, "repeat": self.repeat,
            "last_path": self.current or "", "last_pos": int(self.player.position()) if self.current else 0,
            "view": self.view_key, "speed": self.speed, "collapsed": self.collapsed,
            "geometry": bytes(self.saveGeometry().toBase64()).decode(),
        })
        self.store.save()

    def closeEvent(self, e):
        self.save_state()
        if self.scanner is not None:
            self.scanner.requestInterruption()
            self.scanner.wait(3000)
        self.player.stop()
        super().closeEvent(e)


# ───────────────────────────── styling ─────────────────────────────
QSS = f"""
* {{ outline:none; }}
QWidget {{ color:{TEXT}; font-size:13px; }}
QMainWindow {{ background:{BG}; }}
QLabel {{ background:transparent; }}
QFrame#side {{ background:rgba(0,0,0,115); border:none; border-right:1px solid rgba(255,255,255,12); }}
QFrame#bar {{ background:rgba(0,0,0,170); border:none; border-top:1px solid rgba(255,255,255,16); }}
QLabel#brandName {{ font-size:21px; font-weight:800; letter-spacing:1px; }}
QLabel#brandSub {{ color:{MUTED}; font-size:11px; }}
QPushButton#nav {{ text-align:left; padding:11px 14px; border:none; border-radius:10px; color:#cbbfb1; font-weight:600; background:transparent; }}
QPushButton#nav:hover {{ background:rgba(255,255,255,16); color:{TEXT}; }}
QPushButton#nav:checked {{ background:rgba(217,163,91,38); color:{ACCENT}; }}
QPushButton#navDim {{ text-align:left; padding:10px 14px; border:none; border-radius:10px; color:{DIM}; font-weight:600; background:transparent; }}
QPushButton#navDim:hover {{ color:{MUTED}; background:rgba(255,255,255,10); }}
QLabel#pageTitle {{ font-size:34px; font-weight:800; }}
QLabel#sub {{ color:{MUTED}; }}
QLabel#rowTitle {{ font-size:20px; font-weight:700; }}
QLabel#emptyTitle {{ font-size:22px; font-weight:700; }}
QLabel#eyebrow {{ color:{ACCENT}; font-size:12px; font-weight:800; letter-spacing:2px; }}
QLabel#heroTitle {{ font-size:36px; font-weight:800; }}
QLabel#statNum {{ font-size:24px; font-weight:800; }}
QLabel#npBig {{ font-size:26px; font-weight:800; }}
QLabel#npArtistBig {{ font-size:16px; color:#d8ccbd; font-weight:600; }}
QLabel#npTitle {{ font-weight:700; font-size:14px; }}
QLabel#npArtist {{ color:{MUTED}; font-size:12px; }}
QLabel#time {{ color:{MUTED}; font-size:11px; }}
QLabel#cardTitle {{ font-weight:700; }}
QLabel#cardSub {{ color:{MUTED}; font-size:12px; }}
QFrame#hero {{ background:rgba(0,0,0,95); border:1px solid rgba(255,255,255,20); border-radius:18px; }}
QFrame#setCard {{ background:rgba(0,0,0,85); border:1px solid rgba(255,255,255,16); border-radius:14px; }}
QFrame#lyricsPanel {{ background:rgba(0,0,0,75); border:1px solid rgba(255,255,255,16); border-radius:16px; }}
QFrame#card {{ background:transparent; border-radius:12px; }}
QFrame#card:hover {{ background:rgba(255,255,255,20); }}
QFrame#card[playing="true"] {{ background:rgba(217,163,91,46); }}
QPushButton#gold {{ background:{ACCENT}; color:#1a1208; border:none; border-radius:9px; padding:0 22px; font-weight:800; }}
QPushButton#gold:hover {{ background:{ACCENT_HI}; }}
QPushButton#gold:disabled {{ background:#4a3d2c; color:#7a6a55; }}
QPushButton#outline {{ background:rgba(0,0,0,60); color:{TEXT}; border:1px solid rgba(255,255,255,40); border-radius:9px; padding:0 20px; font-weight:700; }}
QPushButton#outline:hover {{ border-color:{ACCENT}; color:{ACCENT}; }}
QPushButton#chip {{ background:rgba(255,255,255,18); color:{TEXT}; border:none; border-radius:15px; padding:0 14px; font-weight:600; }}
QPushButton#chip:hover {{ background:rgba(255,255,255,34); }}
QPushButton#link {{ background:transparent; border:none; color:{ACCENT}; font-weight:700; padding:4px 6px; }}
QPushButton#link:hover {{ color:{ACCENT_HI}; }}
QPushButton#bigPlay {{ background:{ACCENT}; border:none; border-radius:26px; }}
QPushButton#bigPlay:hover {{ background:{ACCENT_HI}; }}
QPushButton#bigPlay:disabled {{ background:#4a3d2c; }}
QPushButton#playBtn {{ background:{ACCENT}; border:none; border-radius:26px; }}
QPushButton#playBtn:hover {{ background:{ACCENT_HI}; }}
QToolButton {{ background:transparent; border:none; border-radius:6px; }}
QToolButton:hover {{ background:rgba(255,255,255,14); }}
QToolButton::menu-indicator {{ image:none; width:0; }}
QLineEdit {{ background:rgba(0,0,0,90); border:1px solid rgba(255,255,255,26); border-radius:19px; padding:9px 16px; color:{TEXT}; selection-background-color:{ACCENT}; selection-color:#1a1208; }}
QLineEdit:hover {{ border-color:rgba(255,255,255,60); }}
QLineEdit:focus {{ border-color:{ACCENT}; }}
QTableView {{ background:transparent; border:none; color:{MUTED}; selection-background-color:rgba(217,163,91,52); selection-color:{TEXT}; }}
QTableView::item {{ padding:0 8px; border:none; }}
QHeaderView {{ background:transparent; }}
QHeaderView::section {{ background:transparent; color:{MUTED}; border:none; border-bottom:1px solid rgba(255,255,255,26); padding:8px 8px; font-size:11px; font-weight:700; }}
QHeaderView::section:hover {{ color:{TEXT}; }}
QScrollArea {{ background:transparent; border:none; }}
QWidget#pageBody {{ background:transparent; }}
QListWidget#grid, QListWidget#lyr {{ background:transparent; border:none; }}
QListWidget#lyr::item {{ padding:10px 8px; background:transparent; }}
QListWidget#lyr::item:hover {{ background:transparent; }}
QListWidget {{ background:#17120d; border:none; border-radius:8px; }}
QListWidget::item {{ padding:4px 8px; }}
QListWidget::item:selected {{ background:#2e2418; color:{TEXT}; }}
QScrollBar:vertical {{ background:transparent; width:12px; margin:0; }}
QScrollBar::handle:vertical {{ background:rgba(255,255,255,50); border-radius:6px; min-height:36px; margin:2px; }}
QScrollBar::handle:vertical:hover {{ background:rgba(255,255,255,90); }}
QScrollBar::add-line, QScrollBar::sub-line {{ height:0; width:0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background:transparent; }}
QScrollBar:horizontal {{ height:0; }}
QCheckBox {{ spacing:12px; padding:3px 0; }}
QCheckBox::indicator {{ width:20px; height:20px; border-radius:6px; border:1px solid #5a4a38; background:rgba(0,0,0,90); }}
QCheckBox::indicator:hover {{ border-color:{ACCENT}; }}
QCheckBox::indicator:checked {{ background:{ACCENT}; border-color:{ACCENT}; }}
QComboBox {{ background:rgba(0,0,0,90); border:1px solid rgba(255,255,255,30); border-radius:8px; padding:7px 14px; min-width:90px; margin-left:12px; }}
QComboBox:hover {{ border-color:{ACCENT}; }}
QComboBox::drop-down {{ border:none; width:22px; }}
QComboBox QAbstractItemView {{ background:#1a1510; border:1px solid #3a2f23; selection-background-color:#3a2c1c; outline:none; }}
QMenu {{ background:#1c1610; border:1px solid #3a2f23; border-radius:8px; padding:5px; }}
QMenu::item {{ padding:8px 28px 8px 14px; border-radius:5px; color:#eadfce; }}
QMenu::item:selected {{ background:#3a2c1c; color:{TEXT}; }}
QMenu::separator {{ height:1px; background:#3a2f23; margin:4px 6px; }}
QToolTip {{ background:#1c1610; color:{TEXT}; border:1px solid #3a2f23; padding:4px 6px; }}
QStatusBar {{ background:rgba(0,0,0,170); color:{MUTED}; font-size:11px; min-height:20px; }}
QStatusBar::item {{ border:none; }}
QDialog, QMessageBox, QInputDialog {{ background:#17120d; }}
QPushButton {{ background:#2c231a; border:none; border-radius:14px; padding:6px 16px; }}
QPushButton:hover {{ background:#3a2f23; }}
"""


def dark_palette() -> QPalette:
    p = QPalette()
    for role, col in ((QPalette.Window, "#17120d"), (QPalette.WindowText, TEXT), (QPalette.Base, "#1a1510"),
                      (QPalette.AlternateBase, "#211a13"), (QPalette.Text, TEXT), (QPalette.Button, "#2c231a"),
                      (QPalette.ButtonText, TEXT), (QPalette.Highlight, ACCENT),
                      (QPalette.HighlightedText, "#1a1208"), (QPalette.ToolTipBase, "#1c1610"),
                      (QPalette.ToolTipText, TEXT), (QPalette.PlaceholderText, "#8a7f73")):
        p.setColor(role, QColor(col))
    return p


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    app.setStyle("Fusion")
    app.setPalette(dark_palette())
    app.setStyleSheet(QSS)
    w = MainWindow()
    w.show()
    args = [a for a in sys.argv[1:] if os.path.exists(a)]
    if args:
        first = next((a for a in args if os.path.isfile(a)), None)
        w.add_paths([os.path.abspath(a) for a in args], play_first=first)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()