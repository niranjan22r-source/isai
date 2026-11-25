# ISAI — Development Log

## Session 1 — Project Foundation

**Date:** 2026-11-25
**Goal:** Establish the project skeleton, environment, and a minimal, correctly
shutting-down PySide6 application. No player features yet.

### Progress

- Inspected the development environment (Python, venv, Git, PySide6, Qt Multimedia).
- Created the project directory structure.
- Installed PySide6 into the existing virtual environment (no system packages).
- Implemented a minimal `QApplication` + `QMainWindow` shell.
- Added automated smoke tests covering imports, structure, window configuration,
  event-loop startup, and graceful shutdown.
- Documented setup and run instructions.

### Files created

| File | Purpose |
| --- | --- |
| `main.py` | Application entry point and minimal main window |
| `requirements.txt` | Runtime dependency pin (`PySide6==6.12.0`) |
| `README.md` | Project overview, stack, structure, setup, install, run |
| `DEVELOPMENT_LOG.md` | This log |
| `.gitignore` | Python, venv, tooling, build, and cache ignores |
| `core/__init__.py` | Core package placeholder |
| `ui/__init__.py` | UI package placeholder |
| `services/__init__.py` | Services package placeholder |
| `assets/icons/.gitkeep` | Placeholder for icons |
| `assets/images/.gitkeep` | Placeholder for images |
| `assets/fonts/.gitkeep` | Placeholder for fonts |
| `assets/styles/.gitkeep` | Placeholder for stylesheets |
| `data/cache/.gitkeep` | Placeholder for runtime cache |
| `tests/test_smoke.py` | Session 1 smoke tests (`unittest`, no extra deps) |

Directories `tests/` and `data/cache/` are present; the cache contents are
git-ignored while `.gitkeep` keeps the directory in the repository.

### Environment

- Python: 3.12.3 (`/usr/bin/python3.12`)
- Virtual environment: `/home/niranjnr/projects/isai/.isai` (active)
- Git: 2.56.1
- PySide6: 6.12.0 (Qt 6.12.0, Shiboken 6.12.0)
- Qt Multimedia: available; FFmpeg 9.0.1 backend; PulseAudio output detected
  (`Built-in Audio Analog Stereo`)
- Platform: Zorin OS (Ubuntu-based), X11 session

### Dependencies

Installed into the virtual environment only:

```text
PySide6==6.12.0
├── PySide6_Essentials==6.12.0
├── PySide6_Addons==6.12.0
├── PySide6_Pdf==6.12.0.140
├── PySide6_WebEngine==6.12.0.140
└── shiboken6==6.12.0
```

No system packages were installed and `sudo` was not used.

### Tests performed

Command:

```bash
python -m unittest discover -s tests -v
```

Cases:

1. PySide6 / QtCore / QtWidgets imports.
2. Qt Multimedia imports plus `QMediaPlayer`/`QAudioOutput` construction.
3. Required project structure.
4. Main-window title, default size, and central-widget content.
5. Event loop starts and exits with code `0` (`QTimer`-driven quit).

### Test results

`Ran 5 tests ... OK` — all 5 tests pass (headless `offscreen` platform).

Additional manual checks:

- Real X11 launch: window created and event loop exited cleanly with code `0`.
- `git status` inspected; no commit made (awaiting approval).

### Known issues

- The prepared virtual environment is named `.isai` (at the repository root),
  not `.venv`. It is used as-is and ignored by Git; `README.md` documents both.
- The Git repository root is one level above the project folder, so changes
  appear under the `isai/` subtree.
- Qt Multimedia is verified at the import/object level only; audio playback is
  intentionally not implemented in this session.
- No application icon, desktop entry, or keyboard shortcuts yet (later sessions).
- `requirements.txt` pins PySide6 exactly; revisit when a newer release is
  deliberately adopted.

### Next session objectives

- Begin Session 2 (music library foundation) once Session 1 is approved.
- No Session 2+ code has been written in this session.
