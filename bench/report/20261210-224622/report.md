# EngineX Player bench report 20261210-224622

Коммит приложения: `4a576323150af5fe72a9d7f81aff8cb181e409fb`
mpv: mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects
ffmpeg: ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers

## Сводка

Всего проверок: 1; PASS: 1

## Результаты

| ID | Проверка | Статус | Уровень | Измерение | Порог |
|---|---|---|---|---|---|
| V6 | Ритм кадров и потери (gpu, --hw) | PASS | MEASURED | 1080p60 H.264: hwdec=d3d11va, display-fps=144.000000, vf-fps=60.000000, container=60.000000, потерь за 12с 0+dec 0 (0.000%), mistimed 0, avsync=nil; 1080p24 H.264: hwdec=d3d11va, display-fps=144.000000, vf-fps=24.000000, container=24.000000, потерь за 12с 0+dec 0 (0.000%), mistimed 0, avsync=nil; 1080p HEVC (loop): hwdec=d3d11va, display-fps=144.000000, vf-fps=30.000000, container=30.000000, потерь за 12с 0+dec 0 (0.000%), mistimed 0, avsync=nil; 1440p60 VP9: hwdec=no, display-fps=144.000000, vf-fps=60.000002, container=60.000004, потерь за 12с 0+dec 0 (0.000%), mistimed 0, avsync=nil; 4K30 VP9: hwdec=no, display-fps=144.000000, vf-fps=30.000000, container=30.000000, потерь за 12с 0+dec 0 (0.000%), mistimed 0, avsync=nil; 4K60 VP9: hwdec=no, display-fps=144.000000, vf-fps=60.000002, container=60.000004, потерь за 12с 0+dec 0 (0.000%), mistimed 0, avsync=nil; 1080p AV1: hwdec=no, display-fps=144.000000, vf-fps=30.000000, container=30.000000, потерь за 12с 0+dec 0 (0.000%), mistimed 0, avsync=nil | 1080p60 H.264: hwdec != no, потери 0; остальные ≤0.1%; ритм по mistimed |

## Заметки по проверкам

### V6 Ритм кадров и потери (gpu, --hw) — PASS

display-resample приложения включён (mpv_launch_args). Потери считаются между дампами t3->t15, без старта.

## Реестр находок

(заполняется по итогам прогона - см. bench/report/NOTES.md)

## Топ-10 улучшений

(см. bench/report/NOTES.md)
