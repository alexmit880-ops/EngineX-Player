# Окружение (Фаза 0 брифа)

Собрано `python -m bench.envinfo`. Уровень: MEASURED (команды ниже воспроизводимы).

## Версии

- mpv: `mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects`
- ffmpeg: `ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers`
- ffprobe: `ffprobe version 9.1-essentials_build-www.gyan.dev Copyright (c) 2007-2026 the FFmpeg developers`
- python: `3.11.9`
- PyQt6: проверяется импортом в приложении (main.py)

## Возможности ffmpeg

- нужны из брифа: surround, loudnorm, dynaudnorm, alimiter, acompressor, adelay, pan, ebur128, astats, aresample, cropdetect, ssim, psnr, zscale, tonemap, deband, libvmaf
- присутствуют: surround, loudnorm, dynaudnorm, alimiter, acompressor, adelay, pan, ebur128, astats, aresample, cropdetect, ssim, psnr, zscale, tonemap, deband, libvmaf
- отсутствуют: нет

## Дисплей

- основной дисплей: 3440x1440
- DPI: не удалось (function 'GetDpiForSystem' not found)
- режим: 640x480 @ 60 Гц, 32 бит
- видеокарта: Radeon RX 570 Series

## Карта кода (где что собирается)

| Подсистема | Место |
|---|---|
| Строка af (5.1/калибровка/лимитер) | `mpv_audio_chain`/`_surround_parts` main.py ~3106-3163; `mpv_music_chain` ~3178; `apply_mpv_audio` ~3208 (ad-lavc-o drc_scale тут же) |
| Нормализация музыки | `music_norm_filter` ~3165: loudnorm=I=-16:TP=-1.5:LRA=11 + aresample 48000; dynaudnorm без параметров |
| Аргументы запуска mpv | `mpv_launch_args` ~3242: --hwdec=auto-safe, profile=high-quality, scale/cscale=ewa_lanczossharp, video-sync=display-resample, interpolation, deband=yes, tone-mapping=bt.2390, audio-samplerate=48000, IPC по именованному каналу `ytmw_mpv_<pid>_<n>` (~7628) |
| Применение af | `MpvEngine.set_audio_filter` ~7855: один set_property af целиком + чтение обратно af (req 10) и audio-out-params (req 11) |
| Автообрезка | `detect_crop` ~3829 (cropdetect=limit=24:round=2:reset=0, позиции 10/40/70%), вызывается из воркера ~3927 |
| Субтитры | `normalize_cues` ~3537, `karaoke_text` ~3566, `build_ass` ~3680, `merge_rolling_captions` ~3662, `parse_vtt` ~3616; вызов - LyricsScreen.set_subtitles ~9338 по реальным w/h видео |
| LRCLIB | `lookup_lrclib` ~3034, приём в `_on_lrclib_loaded` ~14644 |
| Сторожок потока | `_check_stream_stall` ~9155: 12с/20с/25с, до 5 переподключений |
| Gapless | предзагрузка в плейлист mpv (`preload_next`), playlist-pos ~8013; защита от устаревших - generation у prefetch ~13741 и проверки video_id |
| Журнал событий | EventLog, events.db в %LOCALAPPDATA%\SubQ\YouTubeMusicWidget |
| Persistent настройки | QSettings SubQ/YouTubeMusicWidget: volume, theme_mode, window_geometry, калибровка (calib_dist/trim/center) |

## Именованные конфигурации цепочек (используются во всех тестах)

- `off`: `(пусто)`
- `stereo_plain`: `(пусто)`
- `5.1_plain`: `lavfi=[aformat=channel_layouts=5.1,alimiter=limit=0.97:level=0:latency=1]`
- `5.1_upmix`: `lavfi=[surround,aformat=channel_layouts=5.1,alimiter=limit=0.97:level=0:latency=1]`
- `5.1_calibrated`: `lavfi=[aformat=channel_layouts=5.1,pan=5.1|FL=1.000*FL|FR=0.891*FR|FC=2.239*FC|LFE=1.000*LFE|BL=0.794*BL|BR=0.794*BR,adelay=3|3|4|4|0|0,alimiter=limit=0.97:level=0:latency=1]`
- `music_loudnorm`: `lavfi=[equalizer=f=60:t=q:w=1:g=2,equalizer=f=250:t=q:w=1:g=-1,equalizer=f=3000:t=q:w=1:g=1.5,equalizer=f=12000:t=q:w=1:g=1,loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000,alimiter=limit=0.95:level=0:latency=1]`
- `music_dynaudnorm`: `lavfi=[equalizer=f=60:t=q:w=1:g=2,equalizer=f=250:t=q:w=1:g=-1,equalizer=f=3000:t=q:w=1:g=1.5,equalizer=f=12000:t=q:w=1:g=1,dynaudnorm,alimiter=limit=0.95:level=0:latency=1]`
- `music_norm_off`: `lavfi=[equalizer=f=60:t=q:w=1:g=2,equalizer=f=250:t=q:w=1:g=-1,equalizer=f=3000:t=q:w=1:g=1.5,equalizer=f=12000:t=q:w=1:g=1,alimiter=limit=0.95:level=0:latency=1]`
- `cinema_profile`: `lavfi=[equalizer=f=60:t=q:w=1:g=2,equalizer=f=250:t=q:w=1:g=-1,equalizer=f=3000:t=q:w=1:g=1.5,equalizer=f=12000:t=q:w=1:g=1,stereowiden=delay=20:feedback=0.3:crossfeed=0.3:drymix=0.8,alimiter=limit=0.95:level=0:latency=1`
- `headphones_crossfeed`: `lavfi=[equalizer=f=60:t=q:w=1:g=2,equalizer=f=250:t=q:w=1:g=-1,equalizer=f=3000:t=q:w=1:g=1.5,equalizer=f=12000:t=q:w=1:g=1,crossfeed=strength=0.35:range=0.6:slope=0.5,alimiter=limit=0.95:level=0:latency=1]`
- `drc_off/movie/night`: НЕ af-строка, а `--ad-lavc-o=drc_scale=0.0/0.5/1.0` (apply_mpv_audio, main.py:3214-3216)
- `restoration`: не реализовано (INFO, не провал)

## Что в проекте не реализовано, но обсуждалось (INFO)

- Программный компрессор для не-AC-3 (acompressor в цепочках отсутствует) - A7 INFO.
- Компенсация латентности lavfi-графа при калибровке - измерено в A3/A9/V10.
- Восстановление очереди и позиции после перезапуска - R6 INFO (геометрия/громкость/тема сохраняются).
- Политика принятия LRCLIB по длительности/артисту и slowed/sped - S4 CODE_REVIEW FAIL.
- Золотые кадры для V3/V4 (нужен --hw) и ABX-субъективные сравнения (владелец).

## Открытые вопросы владельцу (раздел 12 брифа)

1. AC-3/E-AC-3 с dynrng для A8. 2. Настоящий HDR10-ролик для V4. 3. Образец IPTV с зависающими каналами для R1 (прикладной уровень). 4. Расстояния до колонок владельца: 1 м по всем каналам (записано в QSettings calib_dist 2026-12-10); trim ещё не измерен. В bench A3 - документированные тестовые значения как контролируемый эксперимент. Подтвердить аппаратный кроссовер сабвуфера. 5. Разрешение и время для --hw (V3/V4/V6/V9/P3-4K). 6. Точная модель монитора, режим Windows (HDR), кабель. 7. ABX: готовность/время владельца.
