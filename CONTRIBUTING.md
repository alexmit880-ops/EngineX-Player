# Contributing to EngineX Player

Thanks for your interest in contributing! EngineX Player is a Windows media
player written in Python (PyQt6 + mpv) and distributed under GPL-3.0.

## Getting started

Requirements:

- Windows 10+
- Python 3.11 (recommended via [`uv`](https://docs.astral.sh/uv/))
- External tools the app looks up at runtime: **mpv** and **ffmpeg**

```powershell
winget install Gyan.FFmpeg
# mpv: official installer from https://mpv.io/installation/

git clone https://github.com/alexmit880-ops/EngineX-Player.git
cd EngineX-Player
uv venv --python 3.11
uv pip install -r requirements.txt
.venv\Scripts\python main.py
```

## Tests

```powershell
.venv\Scripts\python -m pytest tests/ -q
```

Widget tests run headless (offscreen Qt platform in `tests/conftest.py`).
The measurement contour in `bench/` is optional and needs numpy
(see `bench/README.md`); it is not part of the app bundle.

## Building the installer

See [BUILD.md](BUILD.md). Quick path:

```powershell
.\release.ps1            # tests + PyInstaller + Inno Setup + SHA-256
.\release.ps1 -Publish   # ... + upload a GitHub release
```

## Before opening a PR

1. **Start from an issue** — open one first so the change is agreed before
   the code exists, especially for larger features.
2. **Run the tests** (`pytest tests/ -q`) and make sure nothing regresses.
3. Keep changes focused; match the existing style.
4. **Never commit secrets** — ListenBrainz/Last.fm tokens and similar
   credentials are per-user settings; they must stay out of the repository.
5. Contributions are accepted under **GPL-3.0** (the project's license;
   PyQt6 is GPL, so the whole application stays GPL).

## Reporting bugs

Use the [bug report template](https://github.com/alexmit880-ops/EngineX-Player/issues/new/choose).
Please include: how you installed the app, version, Windows version,
whether mpv/ffmpeg are found, and relevant log excerpts from
`%LOCALAPPDATA%\SubQ\YouTubeMusicWidget\` (without tokens).

## Questions

Use [GitHub Discussions](https://github.com/alexmit880-ops/EngineX-Player/discussions)
for questions and ideas, and Issues for concrete bugs.
