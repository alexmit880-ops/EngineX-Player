# EngineX Player bench report 20261210-223926

Коммит приложения: `4a576323150af5fe72a9d7f81aff8cb181e409fb`
mpv: mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects
ffmpeg: ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers

## Сводка

Всего проверок: 2; FAIL: 2

## Результаты

| ID | Проверка | Статус | Уровень | Измерение | Порог |
|---|---|---|---|---|---|
| V2 | Полосы и deband: крутой градиент (gpu, --hw) | FAIL | MEASURED | без deband: плато 153; range16: плато 144 (6%), уровней 163, скачков≥2 11; range32: плато 143 (7%), уровней 163, скачков≥2 11; текстура SSIM=0.99916 | ступеней после усреднения 12px падает ≥50%; SSIM на текстуре ≥0.98 |
| V4 | Тональная компрессия HDR->SDR (gpu, --hw) | FAIL | MEASURED | 0.1нит:14.3; 1нит:62.9; 10нит:100.5; 26нит:186.5; 100нит:255.0; 203нит:255.0; 400нит:255.0; 1000нит:255.0; чёрный эталон 0.0; video-params: pixelformat=d3d11, primaries=bt.2020, trc=?, colormatrix=bt.2020-ncl, sig-peak=4.9261083602905; опции: --profile=high-quality --scale=ewa_lanczossharp --cscale=ewa_lanczossharp --interpolation=yes --tscale=oversample --deband=yes --tone-mapping=bt.2390 --hdr-compute-peak=yes / SDR target-peak=203: 14,63,101,186,255,255,255,255 | яркость монотонна; 0.1 нит отличим от чёрного; без плоского обрезания 203..1000 нит |

## Заметки по проверкам

### V2 Полосы и deband: крутой градиент (gpu, --hw) — FAIL

Прежний пологий градиент (32 уровня на 1920px) deband почти не видит: плато широкие. Крутой градиент (0x14..0xec) даёт ступени каждые ~8px - рабочая зона deband.

### V4 Тональная компрессия HDR->SDR (gpu, --hw) — FAIL

Файл теперь с mastering display (1000 нит) и maxCLL=1000; фактические video-params и опции рендера записаны в измерение. Настоящий HDR10-ролик владельца ещё не прогнан (ждём файл).

## Реестр находок

(заполняется по итогам прогона - см. bench/report/NOTES.md)

## Топ-10 улучшений

(см. bench/report/NOTES.md)
