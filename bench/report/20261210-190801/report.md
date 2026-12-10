# EngineX Player bench report 20261210-190801

Коммит приложения: `ec2ae82b0156ef84ac32e7c84d7c797e7dcf5026`
mpv: mpv v0.42.0-3-g902818753 Copyright В© 2000-2026 mpv/MPlayer/mplayer2 projects
ffmpeg: ffmpeg version 9.1-essentials_build-www.gyan.dev Copyright (c) 2000-2026 the FFmpeg developers

## Сводка

Всего проверок: 2; FAIL: 2

## Результаты

| ID | Проверка | Статус | Уровень | Измерение | Порог |
|---|---|---|---|---|---|
| V1 | Цвет и диапазон (gpu-next, --hw) | FAIL | MEASURED | patches_tv.mp4 (gpu): макс. 2 кодов (чёрный:0 белый:1 серый64:2 серый128:2 серый192:2 красный:1 зелёный:1 синий:2); patches_pc.mp4 (gpu): макс. 2 кодов (чёрный:1 белый:1 серый64:2 серый128:1 серый192:1 красный:1 зелёный:0 синий:1) | центры патчей ≤ 1 код от эталона (8 бит) |
| V2 | Полосы и deband (gpu, --hw) | FAIL | MEASURED | плато ≥4px: без deband 23, с deband 101 (-339%) | видимые ступени падают ≥50% при deband (vo deband приложения) |

## Заметки по проверкам

### V1 Цвет и диапазон (gpu-next, --hw) — FAIL

Реальный путь приложения (vo gpu-next). Золотой кадр сохранён в bench/golden.

### V2 Полосы и deband (gpu, --hw) — FAIL

Путь приложения: --deband=yes в mpv_launch_args. Текстура SSIM остаётся за vo=image замером.

## Реестр находок

(заполняется по итогам прогона - см. bench/report/NOTES.md)

## Топ-10 улучшений

(см. bench/report/NOTES.md)
