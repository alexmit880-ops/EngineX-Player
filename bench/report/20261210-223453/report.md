# EngineX Player bench report 20261210-223453

Коммит приложения: `4a576323150af5fe72a9d7f81aff8cb181e409fb`
mpv: mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects
ffmpeg: ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers

## Сводка

Всего проверок: 3; FAIL: 2, INCONCLUSIVE: 1

## Результаты

| ID | Проверка | Статус | Уровень | Измерение | Порог |
|---|---|---|---|---|---|
| V1 | Цвет и диапазон: среднее по патчу + dither-off (gpu, --hw) | FAIL | MEASURED | patches_tv.mp4: dither auto: макс. 3 (R-подписи [0, -1, -3, -2, -2, -2, 0, 0]); dither=no: макс. 3 (R-подписи [0, -1, -3, -2, -2, -2, 0, 0]); patches_pc.mp4: dither auto: макс. 2 (R-подписи [0, -1, -1, -1, -1, -1, 0, 0]); dither=no: макс. 2 (R-подписи [0, -1, -1, -1, -1, -1, 0, 0]) | среднее по патчу ≤ 1 код от эталона (8 бит), конфиг приложения (dither auto) |
| V2 | Полосы и deband: крутой градиент (gpu, --hw) | FAIL | MEASURED | без deband: плато 153; range16: плато 144 (6%), уровней 163, скачков≥2 11; range32: плато 146 (5%), уровней 163, скачков≥2 11; текстура SSIM=0.061936 | ступеней после усреднения 12px падает ≥50%; SSIM на текстуре ≥0.98 |
| V4 | Тональная компрессия HDR | INCONCLUSIVE | MEASURED | TimeoutExpired: Command '['C:\\Program Files\\MPV Player\\mpv.exe', '--no-terminal', '--really-quiet', '--keep-open=no', '--no-osc', '--no-osd-bar', '--osd-level=0', '--no-border', '--no-window-dragging', '--input-ipc-server=\\\\.\\pipe\\bench_hw', '--volume=80', '--audio-channels=auto', '--hwdec=auto-safe', '--cache=yes', '--demuxer-max-bytes=64MiB', '--audio-samplerate=48000', '--profile=high-quality', '--scale=ewa_lanczossharp', '--cscale=ewa_lanczossharp', '--video-sync=display-resample', '--interpolation=yes', '--tscale=oversample', '--deband=yes', '--tone-mapping=bt.2390', '--hdr-compute-peak=yes', '--icc-profile-auto=yes', '--idle=yes', '--force-window=yes', '--geometry=1280x720+40+40', '--script=C:\\Users\\btc\\youtube_music_widget\\bench\\data\\hw_vparams.lua', 'C:\\Users\\btc\\youtube_music_widget\\bench\\data\\hdr_patches_md.mp4']' timed out after 60 seconds |  |

## Заметки по проверкам

### V1 Цвет и диапазон: среднее по патчу + dither-off (gpu, --hw) — FAIL

Метрика изменена с точки 10x10 на среднее центральной половины блока: дизер-умножение на точку давало шум ±2 кода, среднее показывает систематику конверсии. Сравнение dither=no отделяет вклад дизеринга.

### V2 Полосы и deband: крутой градиент (gpu, --hw) — FAIL

Прежний пологий градиент (32 уровня на 1920px) deband почти не видит: плато широкие. Крутой градиент (0x14..0xec) даёт ступени каждые ~8px - рабочая зона deband.

### V4 Тональная компрессия HDR — INCONCLUSIVE

Traceback (most recent call last):
  File "C:\Users\btc\youtube_music_widget\bench\run.py", line 101, in main
    record = fn(ctx)
             ^^^^^^^
  File "C:\Users\btc\youtube_music_widget\bench\suites\video.py", line 289, in v4
    return v4_hw(ctx)
           ^^^^^^^^^^
  File "C:\Users\btc\youtube_music_widget\bench\suites\video_hw.py", line 550, in v4_hw
    vparams = _video_params_dump(ctx, src)
              ^^^^^^^^^^^^^^^^^^^^^^^^^^^^
subprocess.TimeoutExpired: Command '['C:\\Program Files\\MPV Player\\mpv.exe', '--no-terminal', '--really-quiet', '--keep-open=no', '--no-osc', '--no-osd-bar', '--osd-level=0', '--no-border', '--no-window-dragging', '--input-ipc-server=\\\\.\\pipe\\bench_hw', '--volume=80', '--audio-channels=auto', '--hwdec=auto-safe', '--cache=yes', '--demuxer-max-bytes=64MiB', '--audio-samplerate=48000', '--profile=high-quality', '--scale=ewa_lanczossharp', '--cscale=ewa_lanczossharp', '--video-sync=display-resample', '--interpolation=yes', '--tscale=oversample', '--deband=yes', '--tone-mapping=bt.2390', '--hdr-compute-peak=yes', '--icc-profile-auto=yes', '--idle=yes', '--force-window=yes', '--geometry=1280x720+40+40', '--script=C:\\Users\\btc\\youtube_music_widget\\bench\\data\\hw_vparams.lua', 'C:\\Users\\btc\\youtube_music_widget\\bench\\data\\hdr_patches_md.mp4']' timed out after 60 seconds


## Реестр находок

(заполняется по итогам прогона - см. bench/report/NOTES.md)

## Топ-10 улучшений

(см. bench/report/NOTES.md)
