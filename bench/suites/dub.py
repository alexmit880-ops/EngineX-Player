"""DUB: выбор русской аудиодорожки.

D1 — тональный MKV (250 Гц комментарий / 500 Гц EN / 1000 Гц RU-дубляж):
mpv с --alang=ru,orig,en с нулевой секунды играет только 1000 Гц
(запись ao=pcm, анализ спектра по сегментам).

D2 — таблица скоринга desktop audio_track_score/normalize_lang (11 случаев).

D3 — без русской дорожки mpv берёт первую EN (MEASURED, поведение mpv;
приложение на десктопе дополнительно перевыбирает по скорингу в обработчике).
"""

from pathlib import Path

import numpy as np

from bench.context import Ctx
from bench.records import rec

ALANG = (
    "--alang=ru,orig,en",
    "--slang=ru,orig,en",
    "--subs-with-matching-audio=forced",
)


def _tone_mkv(ctx: Ctx, name: str, tracks: list[tuple[int, str, str]]) -> Path:
    mkv = ctx.data / name
    if mkv.exists():
        return mkv
    cmd = [
        str(ctx.ffmpeg),
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=320x180:rate=10:duration=4",
    ]
    for freq, _lang, _title in tracks:
        cmd += [
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={freq}:duration=4:sample_rate=44100",
        ]
    cmd += ["-map", "0:v"]
    for i in range(1, len(tracks) + 1):
        cmd += ["-map", str(i), f"-c:a:{i - 1}", "libopus"]
    for i, (_freq, lang, title) in enumerate(tracks):
        cmd += [
            f"-metadata:s:a:{i}",
            f"language={lang}",
            f"-metadata:s:a:{i}",
            f"title={title}",
        ]
    cmd += [
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-shortest",
        str(mkv),
    ]
    ctx.run(cmd, timeout=180)
    return mkv


def _dominant_freq(ctx, wav: Path, start_s: float, dur_s: float) -> float:
    import subprocess

    rate = 44100
    raw = subprocess.run(
        [
            str(ctx.ffmpeg),
            "-v",
            "error",
            "-i",
            str(wav),
            "-f",
            "s16le",
            "-ac",
            "1",
            "-ar",
            str(rate),
            "-",
        ],
        capture_output=True,
        timeout=120,
        check=True,
    ).stdout
    data = np.frombuffer(raw, dtype=np.int16).astype(np.float64)
    seg = data[int(start_s * rate) : int((start_s + dur_s) * rate)]
    if len(seg) < 2048:
        return -1.0
    seg = seg * np.hanning(len(seg))
    spec = np.abs(np.fft.rfft(seg))
    freqs = np.fft.rfftfreq(len(seg), 1.0 / rate)
    peak = int(np.argmax(spec[1:]) + 1)
    return float(freqs[peak])


def d1_tones(ctx: Ctx) -> dict:
    mkv = _tone_mkv(
        ctx,
        "dub_tones.mkv",
        [
            (250, "en", "Commentary"),
            (500, "en", "English"),
            (1000, "ru", "Русский (дубляж)"),
        ],
    )
    wav, _proc = ctx.mpv_ao_pcm(
        mkv, channels="stereo", extra=ALANG, out_name="dub_tones.wav"
    )
    f_start = _dominant_freq(ctx, wav, 0.0, 0.4)
    f_mid = _dominant_freq(ctx, wav, 0.8, 1.0)
    f_end = _dominant_freq(ctx, wav, 2.5, 1.0)
    ok = all(abs(f - 1000) <= 40 for f in (f_start, f_mid, f_end))
    return rec(
        "D1",
        "Тональный MKV: с 0-й секунды играет RU-дубляж (1000 Гц)",
        "ok" if ok else "fail",
        measured=f"start={f_start:.0f}Hz mid={f_mid:.0f}Hz end={f_end:.0f}Hz",
        threshold="1000±40 Гц во всех сегментах",
        unit="Hz",
        command="mpv --alang=ru,orig,en --slang=ru,orig,en --subs-with-matching-audio=forced ao=pcm",
        notes="Проверка спектра ao=pcm: EN-блип в начале = провал.",
    )


def d3_no_ru(ctx: Ctx) -> dict:
    mkv = _tone_mkv(
        ctx,
        "dub_noru.mkv",
        [
            (250, "en", "Commentary"),
            (500, "en", "English"),
        ],
    )
    wav, _proc = ctx.mpv_ao_pcm(
        mkv, channels="stereo", extra=ALANG, out_name="dub_noru.wav"
    )
    f_mid = _dominant_freq(ctx, wav, 1.0, 1.5)
    ok = abs(f_mid - 250) <= 40 or abs(f_mid - 500) <= 40
    return rec(
        "D3",
        "Без RU-дорожки mpv берёт первую EN (поведение mpv)",
        "ok" if ok else "fail",
        level="MEASURED",
        measured=f"mid={f_mid:.0f}Hz",
        threshold="250 Гц (первая EN) или 500 Гц",
        unit="Hz",
        command="mpv --alang=ru,orig,en ao=pcm",
        notes="Уровень mpv без приложения: десктопный обработчик дополнительно перевыбирает по скорингу; здесь фиксируем базу mpv.",
        classification="LIMITATION" if not ok else None,
    )


def _t(lang="", title="", codec="aac", channels=2, default=False) -> dict:
    return {
        "lang": lang,
        "title": title,
        "codec": codec,
        "channels": channels,
        "demux-channel-count": channels,
        "default": default,
    }


def d2_scoring(ctx: Ctx) -> dict:
    app = ctx.app
    norm = app.normalize_lang
    score = app.audio_track_score
    norm_title = getattr(app, "_norm_title", lambda s: str(s).strip().lower())

    cases: list[tuple[str, list[dict], tuple | None, int]] = [
        (
            "ru vs en-default",
            [_t("en", "English", default=True), _t("ru", "Русский (дубляж)")],
            None,
            1,
        ),
        ("rus code", [_t("en", "English", default=True), _t("rus", "Дубляж")], None, 1),
        (
            "ru-RU code",
            [_t("en", "English", default=True), _t("ru-RU", "Russian")],
            None,
            1,
        ),
        (
            "und+Дубляж vs en-default",
            [_t("en", "English", default=True), _t("und", "Дубляж")],
            None,
            1,
        ),
        (
            "uk/be not ru",
            [
                _t("uk", "Українська"),
                _t("be", "Беларуская"),
                _t("en", "English", default=True),
            ],
            None,
            2,
        ),
        (
            "ru commentary vs ru dub",
            [_t("ru", "Russian commentary"), _t("ru", "Русский (дубляж)")],
            None,
            1,
        ),
        (
            "ru AD vs ru plain",
            [_t("ru", "Audio Description"), _t("ru", "Русский")],
            None,
            1,
        ),
        (
            "ru dub 5.1 vs voiceover",
            [
                _t("ru", "Одноголосый перевод", "aac", 2),
                _t("ru", "Русский (дубляж)", "ac3", 6),
            ],
            None,
            1,
        ),
        ("single ru original", [_t("ru", "Оригинал")], None, 0),
        (
            "empty titles default wins",
            [_t("en", "", default=True), _t("en", "")],
            None,
            0,
        ),
        (
            "memory wins",
            [_t("ru", "Русский (дубляж)"), _t("ru", "Русский B")],
            ("ru", norm_title("Русский B")),
            1,
        ),
    ]
    fails = []
    for name, tracks, memory, expected in cases:
        got = max(range(len(tracks)), key=lambda i: score(tracks[i], memory))
        if got != expected:
            fails.append(f"{name}: got {got}, want {expected}")
    norm_checks = [
        (norm("rus"), "ru"),
        (norm("ru-RU"), "ru"),
        (norm("und"), ""),
        (norm("uk") != "ru", True),
        (norm("be") != "ru", True),
        (norm(""), ""),
    ]
    for got, want in norm_checks:
        if got != want:
            fails.append(f"normalize: got {got!r}, want {want!r}")
    total = len(cases) + len(norm_checks)
    passed = total - len(fails)
    return rec(
        "D2",
        "Таблица скоринга audio_track_score + normalize_lang",
        "ok" if not fails else "fail",
        measured=f"{passed}/{total}",
        threshold="все случаи",
        unit="cases",
        command="audio_track_score / normalize_lang (desktop main.py)",
        notes="; ".join(fails)
        if fails
        else "ru/rus/ru-RU/und+дубляж/uk/be/комментарий/AD/две RU/оригинал/empty+default/memory — все как ожидается.",
    )


CHECKS = [
    ("D1", "Тональный MKV: RU-дубляж с 0-й секунды (mpv ao=pcm)", d1_tones),
    ("D2", "Таблица скоринга audio_track_score + normalize_lang", d2_scoring),
    ("D3", "Без русской дорожки: поведение mpv (MEASURED)", d3_no_ru),
]
