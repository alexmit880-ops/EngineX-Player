# EngineX Player bench report 20261210-232215

Коммит приложения: `999265dc7cfa346499be507890debe29d70658ee`
mpv: mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects
ffmpeg: ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers

## Сводка

Всего проверок: 1; FAIL: 1

## Результаты

| ID | Проверка | Статус | Уровень | Измерение | Порог |
|---|---|---|---|---|---|
| V4 | Тональная компрессия HDR->SDR (gpu, --hw) | FAIL | MEASURED | 0.1нит:14.3; 1нит:62.9; 10нит:100.5; 26нит:186.5; 100нит:255.0; 203нит:255.0; 400нит:255.0; 1000нит:255.0; чёрный эталон 0.0; video-params: pixelformat=d3d11, primaries=bt.2020, trc=?, colormatrix=bt.2020-ncl, sig-peak=4.9261083602905; опции: --profile=high-quality --scale=ewa_lanczossharp --cscale=ewa_lanczossharp --interpolation=yes --tscale=oversample --deband=yes --tone-mapping=bt.2390 --hdr-compute-peak=yes / SDR target-peak=203: 14,63,101,186,255,255,255,255; реальный HDR10 patterns: плашек 10, PQ-источник(возр.) 0,0,2,21,56,78,113,135,170,191; vo=image 0,0,2,22,57,79,113,135,171,193 (tonemap-ok=True); окно 0,0,1,39,77,103,150,176,223,254 (ok=True) | яркость монотонна; 0.1 нит отличим от чёрного; без плоского обрезания 203..1000 нит |

## Заметки по проверкам

### V4 Тональная компрессия HDR->SDR (gpu, --hw) — FAIL

Файл теперь с mastering display (1000 нит) и maxCLL=1000; фактические video-params и опции рендера записаны в измерение. Сюда же включён настоящий HDR10 patterns (bench/material/hdr10, PQ + mastering/CLL): плашки меряются в vo=image (изоляция тонмапа bt.2390) и оконным скриншотом стенда.

## Реестр находок

(заполняется по итогам прогона - см. bench/report/NOTES.md)

## Топ-10 улучшений

(см. bench/report/NOTES.md)
