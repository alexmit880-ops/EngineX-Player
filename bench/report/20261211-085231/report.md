# EngineX Player bench report 20261211-085231

Коммит приложения: `8aea684a9af14ab90714d3836e07d045202903c6`
mpv: mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects
ffmpeg: ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers

## Сводка

Всего проверок: 1; PASS: 1

## Результаты

| ID | Проверка | Статус | Уровень | Измерение | Порог |
|---|---|---|---|---|---|
| A7 | Компрессор DRC для не-AC-3 | PASS | MEASURED | разрыв RMS hot-sine/hot минус sine_m6: без компрессора 4.43 дБ, night 1.97 дБ (сжатие 2.46 дБ); пики night ≤ -1.51 дБFS | разрыв сжимается ≥2 дБ; пики ≤0 дБFS |

## Заметки по проверкам

### A7 Компрессор DRC для не-AC-3 — PASS

acompressor threshold=0.125 ratio=3 attack=20 release=400 makeup=2 detection=rms для кодеков без dynrng (подобран на реальной музыке: средний GR ≈ −0.5 дБ, std ≈2.3-2.6 дБ против −6…−10/std 3.6 у жёсткого пресета); AC-3/E-AC-3 идут через drc_scale (гейтинг по audio-codec в apply_mpv_audio, переприменение после file-loaded).

## Реестр находок

(заполняется по итогам прогона - см. bench/report/NOTES.md)

## Топ-10 улучшений

(см. bench/report/NOTES.md)
