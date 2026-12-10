# EngineX Player bench report 20261210-223809

Коммит приложения: `4a576323150af5fe72a9d7f81aff8cb181e409fb`
mpv: mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects
ffmpeg: ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers

## Сводка

Всего проверок: 2; FAIL: 1, INCONCLUSIVE: 1

## Результаты

| ID | Проверка | Статус | Уровень | Измерение | Порог |
|---|---|---|---|---|---|
| V2 | Полосы и deband | INCONCLUSIVE | MEASURED | RuntimeError: noise still: t non-existent option 'size' to value '1280x720'
[AVFilterGraph @ 0000020267c50c80] Error processing filtergraph: Option not found
[in#0 @ 0000020267c50540] Error opening input: Option not found
Error opening input file noise=alls=40:size=1280x720:rate=1.
Error opening input files: Option not found
 |  |
| V4 | Тональная компрессия HDR->SDR (gpu, --hw) | FAIL | MEASURED | 0.1нит:14.3; 1нит:62.9; 10нит:100.5; 26нит:186.5; 100нит:255.0; 203нит:255.0; 400нит:255.0; 1000нит:255.0; чёрный эталон 0.0; video-params: pixelformat=d3d11, primaries=bt.2020, trc=?, colormatrix=bt.2020-ncl, sig-peak=4.9261083602905; опции: --profile=high-quality --scale=ewa_lanczossharp --cscale=ewa_lanczossharp --interpolation=yes --tscale=oversample --deband=yes --tone-mapping=bt.2390 --hdr-compute-peak=yes | яркость монотонна; 0.1 нит отличим от чёрного; без плоского обрезания 203..1000 нит |

## Заметки по проверкам

### V2 Полосы и deband — INCONCLUSIVE

Traceback (most recent call last):
  File "C:\Users\btc\youtube_music_widget\bench\run.py", line 101, in main
    record = fn(ctx)
             ^^^^^^^
  File "C:\Users\btc\youtube_music_widget\bench\suites\video.py", line 172, in v2
    return v2_hw(ctx)
           ^^^^^^^^^^
  File "C:\Users\btc\youtube_music_widget\bench\suites\video_hw.py", line 398, in v2_hw
    if hw_screenshot(ctx, _ensure_noise_still(ctx), png, start=1.0, extra=extra, tag="v2t"):
                          ^^^^^^^^^^^^^^^^^^^^^^^^
RuntimeError: noise still: t non-existent option 'size' to value '1280x720'
[AVFilterGraph @ 0000020267c50c80] Error processing filtergraph: Option not found
[in#0 @ 0000020267c50540] Error opening input: Option not found
Error opening input file noise=alls=40:size=1280x720:rate=1.
Error opening input files: Option not found



### V4 Тональная компрессия HDR->SDR (gpu, --hw) — FAIL

Файл теперь с mastering display (1000 нит) и maxCLL=1000; фактические video-params и опции рендера записаны в измерение. Настоящий HDR10-ролик владельца ещё не прогнан (ждём файл).

## Реестр находок

(заполняется по итогам прогона - см. bench/report/NOTES.md)

## Топ-10 улучшений

(см. bench/report/NOTES.md)
