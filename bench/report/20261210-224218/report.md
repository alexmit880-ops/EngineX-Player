# EngineX Player bench report 20261210-224218

Коммит приложения: `4a576323150af5fe72a9d7f81aff8cb181e409fb`
mpv: mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects
ffmpeg: ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers

## Сводка

Всего проверок: 1; PASS: 1

## Результаты

| ID | Проверка | Статус | Уровень | Измерение | Порог |
|---|---|---|---|---|---|
| V8 | Аппаратное декодирование на RX 570 | PASS | MEASURED | h264_1080.mp4: hwdec-current='d3d11va-copy' rc=0; hevc_1080.mp4: hwdec-current='d3d11va-copy' rc=0; vp9_1440p60.webm: hwdec-current='no' rc=0; vp9_4k30.webm: hwdec-current='no' rc=0; vp9_4k60.webm: hwdec-current='no' rc=0; av1_1080p.webm: hwdec-current='no' rc=0 | FAIL, если H.264 1080p не аппаратный (hwdec-current=no) |

## Заметки по проверкам

### V8 Аппаратное декодирование на RX 570 — PASS

Приложение запускается с --hwdec=auto-safe (main.py:3266); --wid окно не требуется.

## Реестр находок

(заполняется по итогам прогона - см. bench/report/NOTES.md)

## Топ-10 улучшений

(см. bench/report/NOTES.md)
