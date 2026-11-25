# ISAI

ISAI is a modern, lightweight, Linux-native music player built with Python and
PySide6. It aims to be fast, clean, and comfortable to use on the Linux desktop
without the overhead of a browser-based interface.

> **Status:** Session 1 — project foundation. The application currently opens a
> minimal window; music library and playback features are not implemented yet.

## Technology stack

| Layer            | Technology                          |
| ---------------- | ----------------------------------- |
| Language         | Python 3.12                         |
| GUI framework    | PySide6 (Qt 6)                      |
| Audio framework  | Qt Multimedia (FFmpeg backend)      |
| Target platform  | Linux (Zorin OS / Ubuntu)           |

## Project structure

```text
isai/
├── main.py                 # Application entry point
├── requirements.txt        # Runtime dependencies
├── README.md
├── DEVELOPMENT_LOG.md
├── .gitignore
│
├── core/                   # Domain logic (library, models, playback state)
├── ui/                     # User interface components
├── services/               # Library scanning, persistence, playback services
│
├── assets/
│   ├── icons/
│   ├── images/
│   ├── fonts/
│   └── styles/
│
├── data/
│   └── cache/              # Runtime cache (git-ignored)
│
└── tests/                  # Automated tests
```

## Environment setup

Requirements: Python 3.10+ (developed on Python 3.12) and a Linux desktop with
an X11 or Wayland session.

From the project directory, create and activate a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

> This working copy already has a prepared environment at `../.isai`
> (the repository root). Activate it with `source ../.isai/bin/activate`.
> Both names are ignored by Git.

## Installation

With the virtual environment activated:

```bash
pip install -r requirements.txt
```

`PySide6` bundles the Qt libraries, the Qt Multimedia module, and its FFmpeg
backend, so no system packages or `sudo` are required.

## Run

```bash
python main.py
```

The application opens the ISAI window and closes when the window is closed (or
with `Ctrl+Q` after the shortcut is added in a later session).

## Tests

```bash
python -m unittest discover -s tests -v
```

The GUI smoke tests use Qt's `offscreen` platform, so they also run without an
active desktop session.

## Development roadmap

ISAI is built across 13 sessions. Session 1 delivers the foundation only.
Library management, playback, playlists, and the full player interface are
added in later sessions.
