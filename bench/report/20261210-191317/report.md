# EngineX Player bench report 20261210-191317

Коммит приложения: `ec2ae82b0156ef84ac32e7c84d7c797e7dcf5026`
mpv: mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects
ffmpeg: ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers

## Сводка

Всего проверок: 1; INCONCLUSIVE: 1

## Результаты

| ID | Проверка | Статус | Уровень | Измерение | Порог |
|---|---|---|---|---|---|
| V6 | Ритм кадров и потери | INCONCLUSIVE | MEASURED | TimeoutExpired: Command '['C:\\Program Files\\MPV Player\\mpv.exe', '--no-terminal', '--really-quiet', '--keep-open=no', '--no-osc', '--no-osd-bar', '--osd-level=0', '--no-border', '--no-window-dragging', '--input-ipc-server=\\\\.\\pipe\\bench_hw', '--volume=80', '--audio-channels=auto', '--hwdec=auto-safe', '--cache=yes', '--demuxer-max-bytes=64MiB', '--audio-samplerate=48000', '--profile=high-quality', '--scale=ewa_lanczossharp', '--cscale=ewa_lanczossharp', '--video-sync=display-resample', '--interpolation=yes', '--tscale=oversample', '--deband=yes', '--tone-mapping=bt.2390', '--hdr-compute-peak=yes', '--icc-profile-auto=yes', '--idle=yes', '--force-window=yes', '--geometry=1920x1080+40+40', '--script=C:\\Users\\btc\\youtube_music_widget\\bench\\data\\hw_props.lua', 'C:\\Users\\btc\\youtube_music_widget\\bench\\data\\h264_60.mp4']' timed out after 60 seconds |  |

## Заметки по проверкам

### V6 Ритм кадров и потери — INCONCLUSIVE

Traceback (most recent call last):
  File "C:\Users\btc\youtube_music_widget\bench\run.py", line 101, in main
    record = fn(ctx)
             ^^^^^^^
  File "C:\Users\btc\youtube_music_widget\bench\suites\video.py", line 349, in v6
    return v6_hw(ctx)
           ^^^^^^^^^^
  File "C:\Users\btc\youtube_music_widget\bench\suites\video_hw.py", line 575, in v6_hw
    snaps = _props_run(ctx, src, loop=loop)
            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
subprocess.TimeoutExpired: Command '['C:\\Program Files\\MPV Player\\mpv.exe', '--no-terminal', '--really-quiet', '--keep-open=no', '--no-osc', '--no-osd-bar', '--osd-level=0', '--no-border', '--no-window-dragging', '--input-ipc-server=\\\\.\\pipe\\bench_hw', '--volume=80', '--audio-channels=auto', '--hwdec=auto-safe', '--cache=yes', '--demuxer-max-bytes=64MiB', '--audio-samplerate=48000', '--profile=high-quality', '--scale=ewa_lanczossharp', '--cscale=ewa_lanczossharp', '--video-sync=display-resample', '--interpolation=yes', '--tscale=oversample', '--deband=yes', '--tone-mapping=bt.2390', '--hdr-compute-peak=yes', '--icc-profile-auto=yes', '--idle=yes', '--force-window=yes', '--geometry=1920x1080+40+40', '--script=C:\\Users\\btc\\youtube_music_widget\\bench\\data\\hw_props.lua', 'C:\\Users\\btc\\youtube_music_widget\\bench\\data\\h264_60.mp4']' timed out after 60 seconds


## Реестр находок

(заполняется по итогам прогона - см. bench/report/NOTES.md)

## Топ-10 улучшений

(см. bench/report/NOTES.md)
