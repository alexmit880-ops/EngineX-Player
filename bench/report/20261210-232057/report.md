# EngineX Player bench report 20261210-232057

Коммит приложения: `999265dc7cfa346499be507890debe29d70658ee`
mpv: mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects
ffmpeg: ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers

## Сводка

Всего проверок: 1; PASS: 1

## Результаты

| ID | Проверка | Статус | Уровень | Измерение | Порог |
|---|---|---|---|---|---|
| A8 | DRC AC-3 | PASS | MEASURED | каналы FL,FR,FC,LFE,BL,BR; RMS drc0 [np.float64(-16.4), np.float64(-16.4), np.float64(-30.7), np.float64(-20.3), np.float64(-19.1), np.float64(-19.1)]; diff drc1-drc0 дБ [np.float64(-11.18), np.float64(-11.49), np.float64(-2.19), np.float64(-13.14), np.float64(-13.11), np.float64(-13.12)]; средний модуль 10.71 дБ; пики drc0/0.5/1 0.46/-4.25/-7.76 дБFS | средний модуль разницы RMS (1.0 vs 0.0) ≥1 дБ; пики при 0.5/1.0 ≤0 дБFS |

## Заметки по проверкам

### A8 DRC AC-3 — PASS

Настоящий AC-3 с dynrng: tos_surround51.ac3 (официальная дорожка Tears of Steel, Dolby Digital 5.1 448 кбит/с). Проводка опции в коде: main.py apply_mpv_audio (ad-lavc-o drc_scale 0.0/0.5/1.0). При drc_scale=0.0 (DRC off) пики этого потока выше 0 дБFS: на ЦАП возможен редкий клиппинг; при 0.5 (дефолт приложения) и 1.0 пики в пределах нормы.

## Реестр находок

(заполняется по итогам прогона - см. bench/report/NOTES.md)

## Топ-10 улучшений

(см. bench/report/NOTES.md)
