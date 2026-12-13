# EngineX Player bench report 20261213-221417

Коммит приложения: `43124968fb001932be069809c6bbcfab869f09c2`
mpv: mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects
ffmpeg: ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers

## Сводка

Всего проверок: 3; fail: 1, ok: 2

## Результаты

| ID | Проверка | Статус | Уровень | Измерение | Порог |
|---|---|---|---|---|---|
| E1 | Качество апскейла 480p->720p: Anime4K против ewa_lanczossharp (SSIM/PSNR) | ok | MEASURED | ewa: SSIM 0.7160 PSNR 22.83; a4kS: SSIM 0.7016 PSNR 22.74; a4kM: SSIM 0.7163 PSNR 22.75 | лучший Anime4K SSIM > ewa SSIM |
| E2 | Перф апскейла на RX 570: потери кадров 720p60 -> 3440x1440 за 6 с | ok | MEASURED | ewa: drops 0/480; a4kS: drops 0/480; a4kM: drops 0/480 | ewa и Anime4K M: ≤3 потерянных кадров за 6 с (60 fps) |
| E3 | Deband (ffmpeg vf) на тёмном градиенте: ступенчатость и уровни | fail | MEASURED | plain: /d2/ 0.554, уровней 102; deband: /d2/ 0.533, уровней 102; улучшение 3.8% | снижение ступенчатости ≥20% |

## Заметки по проверкам

### E1 Качество апскейла 480p->720p: Anime4K против ewa_lanczossharp (SSIM/PSNR) — ok

Метрики любят сглаживание: смотреть глазами ещё нужно (PNG в bench/data/enh_shot_*).

### E2 Перф апскейла на RX 570: потери кадров 720p60 -> 3440x1440 за 6 с — ok

estimated-frame-count = оценка всего файла, drops - абсолютные за окно. UL вариант отсеян заранее (21-28 потерь).

### E3 Deband (ffmpeg vf) на тёмном градиенте: ступенчатость и уровни — fail

Синтетический градиент: при отсутствии эффекта пресет не принимается (критерий рецензента).

## Реестр находок

(заполняется по итогам прогона - см. bench/report/NOTES.md)

## Топ-10 улучшений

(см. bench/report/NOTES.md)
