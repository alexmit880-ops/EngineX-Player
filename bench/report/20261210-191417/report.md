# EngineX Player bench report 20261210-191417

Коммит приложения: `ec2ae82b0156ef84ac32e7c84d7c797e7dcf5026`
mpv: mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects
ffmpeg: ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers

## Сводка

Всего проверок: 1; FAIL: 1

## Результаты

| ID | Проверка | Статус | Уровень | Измерение | Порог |
|---|---|---|---|---|---|
| V6 | Ритм кадров и потери (gpu, --hw) | FAIL | MEASURED | 1080p60 H.264: свойства не получены ([]); 1080p24 H.264: свойства не получены ([]); 1080p HEVC (loop): свойства не получены ([]) | 1080p60 H.264: hwdec != no, потери 0; остальные ≤0.1%; ритм по mistimed |

## Заметки по проверкам

### V6 Ритм кадров и потери (gpu, --hw) — FAIL

display-resample приложения включён (mpv_launch_args). Потери считаются между дампами t3->t15, без старта.

## Реестр находок

(заполняется по итогам прогона - см. bench/report/NOTES.md)

## Топ-10 улучшений

(см. bench/report/NOTES.md)
