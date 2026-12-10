# EngineX Player bench report 20261210-152930

Коммит приложения: `d60d6d6cac71a085402fcd56b2a0253d4a23c24a`
mpv: mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects
ffmpeg: ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers

## Сводка

Всего проверок: 1; INCONCLUSIVE: 1

## Результаты

| ID | Проверка | Статус | Уровень | Измерение | Порог |
|---|---|---|---|---|---|
| P3 | Загрузка CPU/GPU | INCONCLUSIVE | MEASURED | 1080p H.264 софт-декод: CPU 18% ядра; 4K VP9 hwdec-current='no'; 4K VP9 софт-декод: CPU 106% ядра; GPU суммарно по системе во время hwdec 4K VP9: 29% | отчёт; предупреждение при потерях на 4K VP9 |

## Заметки по проверкам

### P3 Загрузка CPU/GPU — INCONCLUSIVE

GPU-оценка системная (все движки + рабочий стол), не только mpv; окна нет, потери кадров на реальном выводе не измерялись - до --hw статус INCONCLUSIVE.

## Реестр находок

(заполняется по итогам прогона - см. bench/report/NOTES.md)

## Топ-10 улучшений

(см. bench/report/NOTES.md)
