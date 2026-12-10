"""Фаза 0: разведка окружения -> bench/ENVIRONMENT.md.

Запуск: python -m bench.envinfo
"""

from __future__ import annotations

import sys
from ctypes import wintypes

from bench.context import BENCH, Ctx

FILTERS_NEEDED = [
    "surround",
    "loudnorm",
    "dynaudnorm",
    "alimiter",
    "acompressor",
    "adelay",
    "pan",
    "ebur128",
    "astats",
    "aresample",
    "cropdetect",
    "ssim",
    "psnr",
    "zscale",
    "tonemap",
    "deband",
    "libvmaf",
]


def _first(ctx: Ctx, cmd: list[str]) -> str:
    try:
        proc = ctx.run(cmd, timeout=60)
        out = (proc.stdout or proc.stderr or "").strip().splitlines()
        return out[0] if out else "(пусто)"
    except Exception as exc:  # noqa: BLE001
        return f"n/a ({exc})"


def _display_lines(ctx: Ctx) -> list[str]:
    import ctypes

    lines = []
    user32 = ctypes.windll.user32
    w = user32.GetSystemMetrics(0)
    h = user32.GetSystemMetrics(1)
    lines.append(f"основной дисплей: {w}x{h}")
    try:
        shcore = ctypes.windll.shcore
        dpi = shcore.GetDpiForSystem()
        lines.append(f"DPI системы: {dpi} (масштаб {round(dpi / 96 * 100)}%)")
    except Exception as exc:  # noqa: BLE001
        lines.append(f"DPI: не удалось ({exc})")

    class DEVMODE(ctypes.Structure):
        _fields_ = [
            ("dmDeviceName", wintypes.WCHAR * 32),
            ("dmSpecVersion", wintypes.WORD),
            ("dmDriverVersion", wintypes.WORD),
            ("dmSize", wintypes.WORD),
            ("dmDriverExtra", wintypes.WORD),
            ("dmFields", wintypes.DWORD),
            ("dmPositionX", wintypes.LONG),
            ("dmPositionY", wintypes.LONG),
            ("dmDisplayOrientation", wintypes.DWORD),
            ("dmDisplayFixedOutput", wintypes.DWORD),
            ("dmColor", wintypes.WORD),
            ("dmDuplex", wintypes.WORD),
            ("dmYResolution", wintypes.WORD),
            ("dmTTOption", wintypes.WORD),
            ("dmCollate", wintypes.WORD),
            ("dmFormName", wintypes.WCHAR * 32),
            ("dmLogPixels", wintypes.WORD),
            ("dmBitsPerPel", wintypes.DWORD),
            ("dmPelsWidth", wintypes.DWORD),
            ("dmPelsHeight", wintypes.DWORD),
            ("dmDisplayFlags", wintypes.DWORD),
            ("dmDisplayFrequency", wintypes.DWORD),
        ]

    dm = DEVMODE()
    dm.dmSize = ctypes.sizeof(DEVMODE)
    if user32.EnumDisplaySettingsW(
        None, 0xFFFFFFFF & 0, ctypes.byref(dm)
    ):  # ENUM_CURRENT_SETTINGS=0
        lines.append(
            f"режим: {dm.dmPelsWidth}x{dm.dmPelsHeight} @ {dm.dmDisplayFrequency} Гц, {dm.dmBitsPerPel} бит"
        )
    try:
        proc = ctx.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_VideoController | Select-Object -First 1 -ExpandProperty Name",
            ],
            timeout=60,
        )
        name = (proc.stdout or "").strip()
        if name:
            lines.append(f"видеокарта: {name}")
    except Exception:  # noqa: BLE001
        pass
    return lines


def main() -> int:
    ctx = Ctx()
    proc = ctx.run([ctx.ffmpeg, "-hide_banner", "-filters"], timeout=120)
    filters_text = proc.stdout or ""
    present = [
        f
        for f in FILTERS_NEEDED
        if f" {f} " in filters_text or f" {f}\n" in filters_text
    ]
    absent = [f for f in FILTERS_NEEDED if f not in present]
    chains = ctx.chains()
    lines = [
        "# Окружение (Фаза 0 брифа)",
        "",
        "Собрано `python -m bench.envinfo`. Уровень: MEASURED (команды ниже воспроизводимы).",
        "",
        "## Версии",
        "",
        f"- mpv: `{_first(ctx, [ctx.mpv, '--version'])}`",
        f"- ffmpeg: `{_first(ctx, [ctx.ffmpeg, '-version'])}`",
        f"- ffprobe: `{_first(ctx, [ctx.ffprobe, '-version'])}`",
        f"- python: `{sys.version.split()[0]}`",
        "- PyQt6: проверяется импортом в приложении (main.py)",
        "",
        "## Возможности ffmpeg",
        "",
        f"- нужны из брифа: {', '.join(FILTERS_NEEDED)}",
        f"- присутствуют: {', '.join(present) or 'нет'}",
        f"- отсутствуют: {', '.join(absent) or 'нет'}",
        "",
        "## Дисплей",
        "",
    ]
    lines += [f"- {ln}" for ln in _display_lines(ctx)]
    lines += [
        "",
        "## Карта кода (где что собирается)",
        "",
        "| Подсистема | Место |",
        "|---|---|",
        "| Строка af (5.1/калибровка/лимитер) | `mpv_audio_chain`/`_surround_parts` main.py ~3106-3163; `mpv_music_chain` ~3178; `apply_mpv_audio` ~3208 (ad-lavc-o drc_scale тут же) |",
        "| Нормализация музыки | `music_norm_filter` ~3165: loudnorm=I=-16:TP=-1.5:LRA=11 + aresample 48000; dynaudnorm без параметров |",
        "| Аргументы запуска mpv | `mpv_launch_args` ~3242: --hwdec=auto-safe, profile=high-quality, scale/cscale=ewa_lanczossharp, video-sync=display-resample, interpolation, deband=yes, tone-mapping=bt.2390, audio-samplerate=48000, IPC по именованному каналу `ytmw_mpv_<pid>_<n>` (~7628) |",
        "| Применение af | `MpvEngine.set_audio_filter` ~7855: один set_property af целиком + чтение обратно af (req 10) и audio-out-params (req 11) |",
        "| Автообрезка | `detect_crop` ~3829 (cropdetect=limit=24:round=2:reset=0, позиции 10/40/70%), вызывается из воркера ~3927 |",
        "| Субтитры | `normalize_cues` ~3537, `karaoke_text` ~3566, `build_ass` ~3680, `merge_rolling_captions` ~3662, `parse_vtt` ~3616; вызов - LyricsScreen.set_subtitles ~9338 по реальным w/h видео |",
        "| LRCLIB | `lookup_lrclib` ~3034, приём в `_on_lrclib_loaded` ~14644 |",
        "| Сторожок потока | `_check_stream_stall` ~9155: 12с/20с/25с, до 5 переподключений |",
        "| Gapless | предзагрузка в плейлист mpv (`preload_next`), playlist-pos ~8013; защита от устаревших - generation у prefetch ~13741 и проверки video_id |",
        "| Журнал событий | EventLog, events.db в %LOCALAPPDATA%\\SubQ\\YouTubeMusicWidget |",
        "| Persistent настройки | QSettings SubQ/YouTubeMusicWidget: volume, theme_mode, window_geometry, калибровка (calib_dist/trim/center) |",
        "",
        "## Именованные конфигурации цепочек (используются во всех тестах)",
        "",
    ]
    for name, af in chains.items():
        shown = af if af else "(пусто)"
        lines.append(f"- `{name}`: `{shown[:220]}`")
    lines += [
        "- `drc_off/movie/night`: НЕ af-строка, а `--ad-lavc-o=drc_scale=0.0/0.5/1.0` (apply_mpv_audio, main.py:3214-3216)",
        "- `restoration`: не реализовано (INFO, не провал)",
        "",
        "## Что в проекте не реализовано, но обсуждалось (INFO)",
        "",
        "- Программный компрессор для не-AC-3 (acompressor в цепочках отсутствует) - A7 INFO.",
        "- Компенсация латентности lavfi-графа при калибровке - измерено в A3/A9/V10.",
        "- Восстановление очереди и позиции после перезапуска - R6 INFO (геометрия/громкость/тема сохраняются).",
        "- Политика принятия LRCLIB по длительности/артисту и slowed/sped - S4 CODE_REVIEW FAIL.",
        "- Золотые кадры для V3/V4 (нужен --hw) и ABX-субъективные сравнения (владелец).",
        "",
        "## Открытые вопросы владельцу (раздел 12 брифа)",
        "",
        "1. AC-3/E-AC-3 с dynrng для A8. 2. Настоящий HDR10-ролик для V4. 3. Образец IPTV с зависающими каналами для R1 (прикладной уровень). "
        "4. Расстояния до колонок владельца: 1 м по всем каналам (записано в QSettings calib_dist 2026-12-10); trim ещё не измерен. В bench A3 - документированные тестовые значения как контролируемый эксперимент. Подтвердить аппаратный кроссовер сабвуфера. 5. Разрешение и время для --hw (V3/V4/V6/V9/P3-4K). "
        "6. Точная модель монитора, режим Windows (HDR), кабель. 7. ABX: готовность/время владельца.",
        "",
    ]
    (BENCH / "ENVIRONMENT.md").write_text("\n".join(lines), encoding="utf-8")
    print("written bench/ENVIRONMENT.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
