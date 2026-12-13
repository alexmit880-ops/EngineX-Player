# Third-party licenses

EngineX Player uses the following third-party components. Full license texts
are those of the respective projects; the Anime4K text is reproduced below
because its shader file is distributed with this application.

## Bundled with this application

### Anime4K (shader)
- File: `assets/shaders/anime4k/Anime4K_Upscale_CNN_x2_M.glsl`
  (and `Anime4K_Upscale_CNN_x2_S.glsl`, used by benchmark only)
- Source: https://github.com/bloc97/Anime4K
- License: MIT (see `assets/shaders/anime4k/LICENSE`)

MIT License

Copyright (c) 2019 bloc97

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE
OR OTHER DEALINGS IN THE SOFTWARE.

## External tools invoked as subprocesses (not bundled by this project)

- **mpv** — GPL-2.0-or-later (https://mpv.io). The application drives an
  installed/bundled mpv binary over its JSON IPC socket.
- **FFmpeg / ffprobe** — LGPL-2.1-or-later as distributed by ffmpeg.org
  (exact terms depend on the build). Used for probing, loudness analysis
  and audio/video decoding outside mpv.
- **yt-dlp** — Unlicense (https://github.com/yt-dlp/yt-dlp). Invoked as a
  subprocess for stream resolution.

## Libraries

- **PyQt6** (Riverbank Computing) — Qt is linked dynamically through the
  PyQt6 wheels; this application does not modify the library. License terms
  of PyQt6/Qt (GPLv3/LGPLv3 dual licensing) apply to the library itself.
- **ytmusicapi** — MIT (bundled via PyInstaller `collect_data_files`).

## Network services (no code copied)

RadioBrowser, LRCLIB, Invidious instances, Internet Archive, Jamendo and the
YouTube/Rutube/SoundCloud web endpoints are accessed over the network under
their respective terms of service / API licenses.

## Ideas only (no code or config copied)

- **mpv_PlayKit** (hooke007) — scaling/deband presets were evaluated as
  ideas and measured in `bench/suites/videoenh.py`; no shaders or config
  files from that project are included (its license is not clearly stated).
- **MPV-LoudNorm / mkvrg / ffmpeg loudnorm helpers** — two-pass linear
  loudness was implemented independently in `main.py`
  (`measure_loudnorm`, `linear_gain_db`); no code copied.
