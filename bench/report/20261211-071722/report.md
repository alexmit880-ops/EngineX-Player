# EngineX Player bench report 20261211-071722

Коммит приложения: `ce464688ed6299a0d72a176c622e84b7352af309`
mpv: mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects
ffmpeg: ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers

## Сводка

Всего проверок: 2; PASS: 2

## Результаты

| ID | Проверка | Статус | Уровень | Измерение | Порог |
|---|---|---|---|---|---|
| A6 | Лимитер | PASS | MEASURED | +4дБФС синус через 5.1_plain: пик -0.26 дБFS (потолок 0.97); шум +14дБ через music_norm_off: пик -0.45 дБFS (потолок 0.95); true peak 5.1_plain: -0.30 дБFS (потолок -0.26); true peak music_norm_off: 0.60 дБFS (потолок -0.45); синус −6 дБFS: остаток FL -92.0 дБ / FR -92.0 дБ; THD+N FR 1кГц -117.5 дБ | пик ≤ потолок+0.001 при перегрузке; true peak ≤ потолок+2 дБ; синус −6 дБFS: остаток ≤ −90 дБ |
| A7 | Компрессор DRC для не-AC-3 | PASS | MEASURED | разрыв RMS hot-sine/hot минус sine_m6: без компрессора 5.50 дБ, night 1.21 дБ (сжатие 4.30 дБ); пики night ≤ -1.66 дБFS | разрыв сжимается ≥2 дБ; пики ≤0 дБFS |

## Заметки по проверкам

### A6 Лимитер — PASS

После фикса level=0:latency=1 пики ровно по потолкам и усиление 0.00 дБ. На уровне −6 дБFS из брифа остаток −92 дБ (s16-согласование lavfi при alimiter; на тихих сигналах относительный остаток выше, абсолютный шум ≈ −94 дБFS).

### A7 Компрессор DRC для не-AC-3 — PASS

acompressor threshold=0.05 ratio=5 attack=10 release=300 makeup=2 detection=rms для кодеков без dynrng; AC-3/E-AC-3 идут через drc_scale (гейтинг по audio-codec в apply_mpv_audio, переприменение после file-loaded).

## Реестр находок

(заполняется по итогам прогона - см. bench/report/NOTES.md)

## Топ-10 улучшений

(см. bench/report/NOTES.md)
