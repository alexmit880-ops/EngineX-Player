# EngineX Player bench report 20261210-143754

Коммит приложения: `c062eea1ec2b01e4d024253eccc3f489f51067f2`
mpv: mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects
ffmpeg: ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers

## Сводка

Всего проверок: 1; PASS: 1

## Результаты

| ID | Проверка | Статус | Уровень | Измерение | Порог |
|---|---|---|---|---|---|
| V5 | Автообрезка (detect_crop приложения) | PASS | MEASURED | box239.mp4: ожид. (1280, 534, 0, 93), получ. (1280, 534, 0, 92); box20.mp4: ожид. (1280, 640, 0, 40), получ. (1280, 640, 0, 40); pillar.mp4: ожид. (960, 720, 160, 0), получ. (960, 720, 160, 0); nobars.mp4: ожид. None, получ. None; noisebars.mp4: ожид. (1280, 534, 0, 93), получ. (1280, 534, 0, 92); darkbars.mp4: ожид. None, получ. None; varfmt.mp4: ожид. None, получ. None; subbars.mp4 (субтитры в полосе): получ. (1280, 566, 0, 92) - поведение описано, строгая проверка ±2px к нему не применяется | рамка ±2px; 0 ложных на безполосных; <2% и >25% отбрасывается; сброс на след. файле |

## Заметки по проверкам

### V5 Автообрезка (detect_crop приложения) — PASS

detect_crop приложения: cropdetect=limit=24:round=2:reset=0, медиана/union, normalize_crop (≥50% стороны), crop_divergence>3% -> отказ. subbars - неоднозначный случай.

## Реестр находок

(заполняется по итогам прогона - см. bench/report/NOTES.md)

## Топ-10 улучшений

(см. bench/report/NOTES.md)
