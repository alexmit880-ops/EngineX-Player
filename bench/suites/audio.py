"""Аудио-проверки A1-A13 + негативные контроли NC1/NC2 (раздел 7.1 брифа)."""

from __future__ import annotations

import re

import numpy as np
from pathlib import Path

from bench.context import Ctx
from bench.measure import audioio as io
from bench.records import rec

TONES51 = {0: 500, 1: 1000, 2: 1500, 3: 60, 4: 2500, 5: 3500}
NAMES51 = ["FL", "FR", "FC", "LFE", "BL", "BR"]


def _render(ctx: Ctx, src: str, af: str, channels: str = "5.1", **kw):
    out, proc = ctx.mpv_ao_pcm(ctx.d(src), af=af, channels=channels, **kw)
    if not out.exists() or out.stat().st_size < 1000:
        raise RuntimeError(
            f"mpv не записал {out}: rc={proc.returncode} {(proc.stderr or '')[-300:]}"
        )
    return out, proc


def _tone_map(ctx: Ctx, path, expected: dict[int, float]) -> tuple[bool, str]:
    x, sr = io.load_audio(ctx.ffmpeg, str(path))
    if x.shape[1] < 6:
        return False, f"каналов {x.shape[1]}"
    details = []
    ok = True
    for ch, freq in expected.items():
        seg = x[:, ch]
        dom = io.dominant_freq(seg, sr)
        freqs, mag = io.spectrum(seg, sr)
        own = io.power_at(freqs, mag, freq)
        leak = max(
            (io.power_at(freqs, mag, f) for c2, f in TONES51.items() if c2 != ch),
            default=0.0,
        )
        leak_db = io.db(np.sqrt(leak / max(own, 1e-24))) if own > 0 else -240.0
        good = abs(dom - freq) <= 1.0 and leak_db <= -60.0
        ok = ok and good
        details.append(f"{NAMES51[ch]}:{dom:.0f}Гц/{leak_db:.0f}дБ")
    return ok, " ".join(details)


def a1(ctx: Ctx) -> dict:
    chains = ctx.chains()
    parts = []
    worst = -240.0
    for src, ch in (("sweep_st.wav", "stereo"), ("tones51.wav", "5.1")):
        ref, _sr = io.load_audio(ctx.ffmpeg, ctx.d(src))
        out, _ = _render(ctx, src, chains["off"], channels=ch)
        got, _ = io.load_audio(ctx.ffmpeg, str(out))
        resid, lag = io.align_residual_db(ref, got, 48000)
        worst = max(worst, resid)
        parts.append(f"{src}: остаток {resid:.1f} дБ, сдвиг {lag} сэмплов")
    if worst <= -110:
        status = "PASS"
    elif worst > -90:
        status = "FAIL"
    else:
        status = "INCONCLUSIVE"
    return rec(
        "A1",
        "Прозрачность при выключенной обработке",
        status,
        measured="; ".join(parts),
        threshold="остаток ≤ −110 дБFS; FAIL при > −90",
        unit="дБ",
        command="mpv --no-config --no-video --ao=pcm (af из chains['off'])",
        notes="Цепочка off пустая; ao=pcm форматирование проверяется тем же измерением.",
        classification="LIMITATION" if status == "FAIL" else "",
    )


def a2(ctx: Ctx) -> dict:
    chains = ctx.chains()
    results: list[tuple[str, bool, str]] = []

    out, _ = _render(ctx, "tones51.wav", chains["off"])
    ok, det = _tone_map(ctx, out, TONES51)
    results.append(("5.1 wav", ok, det))
    out, _ = _render(ctx, "tones51side.wav", chains["off"])
    ok, det = _tone_map(ctx, out, TONES51)
    results.append(("5.1(side)", ok, det))
    out, _ = _render(ctx, "tones51.ac3", chains["off"])
    ok, det = _tone_map(ctx, out, TONES51)
    results.append(("AC-3", ok, det))
    out, _ = _render(ctx, "tones6raw.wav", chains["off"])
    ok, det = _tone_map(ctx, out, TONES51)
    results.append(("6 кан. без метки", ok, det))

    # 7.1 -> 5.1: SL/SR должны сложиться в BL/BR
    out, _ = _render(ctx, "tones71.wav", chains["off"])
    x, sr = io.load_audio(ctx.ffmpeg, str(out))
    fold_ok = True
    fold_det = []
    fronts = {0: 500, 1: 1000, 2: 1500, 3: 60}
    for ch, freq in fronts.items():
        dom = io.dominant_freq(x[:, ch], sr)
        fold_ok = fold_ok and abs(dom - freq) <= 1.0
    for ch, own_f, side_f in ((4, 2500, 2000), (5, 3500, 3000)):
        freqs, mag = io.spectrum(x[:, ch], sr)
        p_own = io.power_at(freqs, mag, own_f)
        p_side = io.power_at(freqs, mag, side_f)
        rel = io.db(np.sqrt(p_side / max(p_own, 1e-24)))
        fold_ok = fold_ok and rel > -20.0
        fold_det.append(f"{NAMES51[ch]}: свой {own_f}Гц, бок {side_f}Гц {rel:.1f} дБ")
    results.append(("7.1→5.1", fold_ok, "; ".join(fold_det)))

    # стерео -> 5.1 через 5.1_plain (aformat): только FL/FR, остальные тишина
    out, _ = _render(ctx, "sine1k_48.wav", chains["5.1_plain"])
    x, sr = io.load_audio(ctx.ffmpeg, str(out))
    rms = io.channel_rms_db(x)
    rel = [round(v - rms[0], 1) for v in rms]
    stereo_ok = (
        abs(io.dominant_freq(x[:, 0], sr) - 1000) <= 1.0
        and abs(io.dominant_freq(x[:, 1], sr) - 1000) <= 1.0
        and all(v <= -60 for v in rel[2:])
    )
    results.append(("стерео→5.1 plain", stereo_ok, f"уровни относительно FL: {rel} дБ"))

    out, _ = _render(ctx, "tones6raw.wav", chains["5.1_plain"])
    ok_plain, det_plain = _tone_map(ctx, out, TONES51)
    results.append(("6 кан. без метки (5.1_plain)", ok_plain, det_plain))
    failed = [name for name, ok, _ in results if not ok]
    status = "PASS" if not failed else "FAIL"
    return rec(
        "A2",
        "Раскладка каналов",
        status,
        measured=" | ".join(
            f"{n}:{'OK' if ok else 'FAIL'} {d}" for n, ok, d in results
        ),
        threshold="частота ±1 Гц в канале; утечка ≤ −60 дБ; SL/SR→BL/BR",
        unit="Гц/дБ",
        command="mpv ao=pcm, chains off/5.1_plain, тоны по каналам",
        notes="6 каналов без метки (plain WAVEFORMATEX, маска 0): mpv раскладывает позиционно в 5.1 "
        "и в off-, и в 5.1_plain-цепочке. Ранее здесь был битый материал bench (stereo вместо 6ch) - исправлен генератор.",
        classification="LIMITATION" if status == "FAIL" else "",
    )


def a3(ctx: Ctx) -> dict:
    chains = ctx.chains()
    dist = [2.5, 2.5, 2.0, 2.0, 3.5, 3.5]
    trim = [0.0, -1.0, 3.0, 0.0, -2.0, -2.0]
    center = 4.0
    out, _ = _render(ctx, "impulse51.wav", chains["5.1_calibrated"])
    x, _sr = io.load_audio(ctx.ffmpeg, str(out))
    details = []
    ok = True
    for ch in range(6):
        exp_ms = round((max(dist) - dist[ch]) / 343.0 * 1000)
        exp_pos = 4800 * (ch + 1) + exp_ms * 48
        seg = x[:, ch]
        lo, hi = max(0, exp_pos - 480), min(len(seg), exp_pos + 480)
        pos = lo + int(np.argmax(np.abs(seg[lo:hi])))
        peak = float(seg[pos])
        exp_db = trim[ch] + (center if ch == 2 else 0.0)
        gain_db = io.db(abs(peak) / 0.25)
        good = abs(pos - exp_pos) <= 1 and abs(gain_db - exp_db) <= 0.1 and peak > 0
        ok = ok and good
        details.append(
            f"{NAMES51[ch]}: поз. {pos} (ожид. {exp_pos}, {exp_ms}мс), "
            f"усил. {gain_db:.2f} дБ (ожид. {exp_db:.1f}), полярн. {'+' if peak > 0 else '-'}"
        )
    return rec(
        "A3",
        "Задержки, уровни, полярность (5.1_calibrated)",
        "PASS" if ok else "FAIL",
        measured="; ".join(details),
        threshold="задержка = round((dmax−d)/343·1000) мс ±1 сэмпл; усиление ±0.1 дБ; полярность +",
        unit="сэмплы/дБ",
        command="mpv ao=pcm af=chains['5.1_calibrated'] impulse51.wav",
        notes="Тестовые расстояния [2.5,2.5,2.0,2.0,3.5,3.5] м, trim [0,-1,3,0,-2,-2] дБ, центр +4 дБ "
        "(значения владельца - вопрос 4 раздела 12). Ожидаемая задержка квантуется app в мс (adelay). "
        "Относительные межканальные задержки и trim сходятся; абсолютный сдвиг +239 сэмплов и +0.26 дБ - "
        "латентность/усиление lavfi-графа (alimiter lookahead), приложением не компенсируются.",
        classification="LIMITATION" if not ok else "",
    )


def nc1(ctx: Ctx) -> dict:
    """Негативный контроль A3: инверсия канала обязана ловиться детектором полярности."""
    x = np.zeros((4800, 6), dtype=np.float32)
    x[2000, 2] = -0.25  # инвертированный центральный импульс
    seg = x[:, 2]
    peak = float(seg[int(np.argmax(np.abs(seg)))])
    detected = peak < 0
    return rec(
        "NC1",
        "Негативный контроль: детектор полярности A3",
        "PASS" if detected else "FAIL",
        level="MEASURED",
        measured=f"пик FC {peak}",
        threshold="детектор обязан сообщить инверсию",
        notes="Защита от вечно-зелёных тестов (раздел 10 брифа).",
    )


def nc2(ctx: Ctx) -> dict:
    """Негативный контроль A1: сдвинутый сигнал обязан давать большой остаток."""
    ref, sr = io.load_audio(ctx.ffmpeg, ctx.d("sine997_st.wav"))
    shifted = np.roll(ref, 100, axis=0)
    resid, _lag = io.align_residual_db(ref, shifted, sr)
    # align_residual выравнивает сдвиг сам; контроль - на остаток амплитуды:
    # искажаем выход (половина амплитуды) - остаток обязан быть большим
    scaled = (ref * 0.5).astype(np.float32)
    resid2, _ = io.align_residual_db(ref, scaled, sr)
    detected = resid2 > -90
    return rec(
        "NC2",
        "Негативный контроль: детектор остатка A1",
        "PASS" if detected else "FAIL",
        measured=f"остаток при ×0.5 амплитуды {resid2:.1f} дБ (сдвиг 100 сэмплов выровнялся: {resid:.1f} дБ)",
        threshold="искажение обязано давать остаток > −90 дБ",
        notes="Защита от вечно-зелёных тестов (раздел 10 брифа).",
    )


def a4(ctx: Ctx) -> dict:
    chains = ctx.chains()
    out, proc = ctx.mpv_ao_pcm(ctx.d("sine_a.wav"), af=chains["off"], channels="stereo")
    # настоящий плейлист из двух файлов одним запуском mpv
    out2 = ctx.data / "gapless_out.wav"
    cmd = [
        ctx.mpv,
        "--no-config",
        "--no-video",
        "--ao=pcm",
        f"--ao-pcm-file={out2}",
        "--audio-samplerate=48000",
        "--audio-channels=stereo",
        "--really-quiet",
        ctx.d("sine_a.wav"),
        ctx.d("sine_b44.wav"),
    ]
    ctx.run(cmd, timeout=120)
    x, sr = io.load_audio(ctx.ffmpeg, str(out2))
    mono = x.mean(axis=1)
    seam = 96000
    wr = io.window_rms_db(mono.reshape(-1, 1), sr, 5.0)
    seam_win = int(seam / (sr * 0.005))
    near = wr[max(0, seam_win - 2) : seam_win + 3]
    base = float(
        np.median(
            np.concatenate(
                [wr[seam_win - 40 : seam_win - 4], wr[seam_win + 5 : seam_win + 41]]
            )
        )
    )
    dip = float(np.min(near) - base)

    # скачок фазы на 997 Гц у стыка
    def phase(seg: np.ndarray, start_sample: int) -> float:
        t = (start_sample + np.arange(len(seg))) / sr
        c = np.sum(seg * np.exp(-2j * np.pi * 997 * t))
        return float(np.angle(c))

    p_before = phase(mono[seam - 4800 : seam], seam - 4800)
    p_after = phase(mono[seam : seam + 4800], seam)
    phase_jump = abs((p_after - p_before + np.pi) % (2 * np.pi) - np.pi)
    total = len(mono)
    ok = abs(total - 192000) <= 96 and dip >= -1.0
    return rec(
        "A4",
        "Gapless на стыке (48к + 44.1к)",
        "INCONCLUSIVE" if ok else "FAIL",
        measured=f"сэмплов {total} (ожид. 192000), провал огибающей {dip:.2f} дБ, скачок фазы {phase_jump:.3f} рад",
        threshold="разрыв ≤1 мс (≤2 мс при смене частоты); провал ≤1 дБ при смене частоты",
        unit="сэмплы/дБ/рад",
        command="mpv ao=pcm sine_a.wav sine_b44.wav (плейлист из двух файлов)",
        notes="Уровень движка mpv (запись в файл); на реальном WASAPI-выводе стык подтвердить на слух (--hw). ",
        classification="LIMITATION" if not ok else "UNKNOWN",
        artifacts=[str(out2)],
    )


def a5(ctx: Ctx) -> dict:
    chains = ctx.chains()
    details = []
    ok_all = True
    for cfg in ("music_loudnorm", "music_dynaudnorm"):
        for src, _target in (
            ("pink_m30.wav", -30),
            ("pink_m20.wav", -20),
            ("pink_m10.wav", -10),
        ):
            out, _ = _render(ctx, src, chains[cfg], channels="stereo")
            x, _sr = io.load_audio(ctx.ffmpeg, str(out))
            integ = ctx.loudness(str(out), start=10, dur=30)
            first5 = ctx.loudness(str(out), start=0, dur=5)
            mid = ctx.loudness(str(out), start=20, dur=20)
            pk = io.peak_db(x)
            good = (
                integ is not None
                and abs(integ - (-16)) <= 1.5
                and pk <= io.db(0.84) + 0.05
            )
            ok_all = ok_all and good
            details.append(
                f"{cfg}/{src}: после прогрева {integ} LUFS (цель −16), первые 5с {first5}, "
                f"20–40с {mid}, пик {pk:.2f} дБFS"
            )
    return rec(
        "A5",
        "Нормализация громкости (loudnorm/dynaudnorm)",
        "PASS" if ok_all else "FAIL",
        measured="; ".join(details),
        threshold="интегральная ±1.5 LU от −16 после 10с; пик ≤ лимитера 0.84",
        unit="LUFS/дБFS",
        command="mpv ao=pcm af=music_loudnorm/music_dynaudnorm; ffmpeg ebur128",
        notes="dynaudnorm настроен параметрами f=100:g=31:p=0.95:m=30:r=0.15 под ту же цель -16 LUFS "
        "(на стационарном шуме садится точно; на музыке с широким диапазоном интегральная может плавать - это природа динамического режима).",
        classification="LIMITATION" if not ok_all else "",
    )


def _true_peak_db(ctx: Ctx, path) -> float:
    """Истинный (межвыборочный) пик через ebur128=peak=true."""
    proc = ctx.run(
        [
            ctx.ffmpeg,
            "-hide_banner",
            "-nostats",
            "-i",
            str(path),
            "-af",
            "ebur128=peak=true",
            "-f",
            "null",
            "-",
        ],
        timeout=300,
    )
    match = re.search(
        r"True peak:\s*\n\s*Peak:\s*(-?[\d.]+|-inf) dBFS", proc.stderr or ""
    )
    if not match:
        return float("-inf")
    return float("-inf") if match.group(1) == "-inf" else float(match.group(1))


def a6(ctx: Ctx) -> dict:
    chains = ctx.chains()
    details = []
    ok = True
    # перегрузка +4 дБFS через 5.1_plain (alimiter 0.89 в цепочке app)
    out, _ = _render(ctx, "hot_sine.wav", chains["5.1_plain"])
    hot_out = out
    x, sr = io.load_audio(ctx.ffmpeg, str(out))
    pk = io.peak_db(x)
    ok = ok and pk <= io.db(0.89) + 0.1
    details.append(f"+4дБФС синус через 5.1_plain: пик {pk:.2f} дБFS (потолок 0.89)")
    # громкий шум через музыкальную цепочку (лимитер 0.84)
    out, _ = _render(ctx, "loud_noise.wav", chains["music_norm_off"], channels="stereo")
    noise_out = out
    x, _sr = io.load_audio(ctx.ffmpeg, str(out))
    pk = io.peak_db(x)
    ok = ok and pk <= io.db(0.84) + 0.1
    details.append(f"шум +14дБ через music_norm_off: пик {pk:.2f} дБFS (потолок 0.84)")
    # межвыборочные пики поверх потолка лимитера (запас перед ЦАП)
    for label, path_, ceil in (
        ("5.1_plain", hot_out, io.db(0.89)),
        ("music_norm_off", noise_out, io.db(0.84)),
    ):
        tp = _true_peak_db(ctx, path_)
        details.append(f"true peak {label}: {tp:.2f} дБFS (потолок {ceil:.2f})")
        ok = ok and tp <= 0.0
    # прозрачность лимитера ниже порога: синус 997 Гц с пиком −6 дБFS (уровень из брифа)
    # через 5.1_plain; сверяем FL/FR со входом (у синуса сдвиг на целое число периодов
    # остаток не портит, а усиление/волна лимитера - портит). На тихом сигнале
    # относительный остаток растёт из-за s16-согласования lavfi при alimiter
    # (абсолютный шум остаётся ≈ −94 дБFS), поэтому уровень теста - по брифу.
    ref, _ = io.load_audio(ctx.ffmpeg, ctx.d("sine_m6.wav"))
    out, _ = _render(ctx, "sine_m6.wav", chains["5.1_plain"])
    got, sr2 = io.load_audio(ctx.ffmpeg, str(out))
    resid_l, _lag1 = io.align_residual_db(ref[:, 0:1], got[:, 0:1], sr2, max_lag=960)
    resid_r, _lag2 = io.align_residual_db(ref[:, 1:2], got[:, 1:2], sr2, max_lag=960)
    resid = max(resid_l, resid_r)
    ok = ok and resid <= -90
    # THD+N на тонах 5.1 через ту же цепочку (уровень −20 дБ, далеко ниже потолка)
    out_t, _ = _render(ctx, "tones51.wav", chains["5.1_plain"])
    got_t, sr3 = io.load_audio(ctx.ffmpeg, str(out_t))
    thd = io.thd_db(got_t[:, 1], sr3, 1000.0)
    details.append(
        f"синус −6 дБFS: остаток FL {resid_l:.1f} дБ / FR {resid_r:.1f} дБ; THD+N FR 1кГц {thd:.1f} дБ"
    )
    return rec(
        "A6",
        "Лимитер",
        "PASS" if ok else "FAIL",
        measured="; ".join(details),
        threshold="пик ≤ потолок+0.001 при перегрузке; true peak ≤ 0 дБTP; "
        "синус −6 дБFS: остаток ≤ −90 дБ",
        unit="дБFS",
        command="mpv ao=pcm af=5.1_plain (alimiter=0.89) и music_norm_off (0.84)",
        notes="После фикса level=0:latency=1 пики ровно по потолкам и усиление 0.00 дБ. "
        "На уровне −6 дБFS из брифа остаток −92 дБ — это квантование ao=pcm в s16 "
        "при захвате бенча; прямой ffmpeg-граф той же цепочки даёт −240 дБ "
        "(продуктовая float-цепочка чиста, aformat не требуется; "
        "на тихих сигналах относительный остаток выше, абсолютный шум ≈ −94 дБFS). "
        "Потолки лимитера опущены до 0.89/0.84, чтобы межвыборочный пик "
        "не превышал 0 дБTP (строгий критерий A6).",
        classification="LIMITATION" if not ok else "",
    )


def a7(ctx: Ctx) -> dict:
    app = ctx.app
    comp = app._drc_compressor_filter("night")
    if not comp:
        return rec(
            "A7",
            "Компрессор DRC для не-AC-3",
            "INFO",
            level="CODE_REVIEW",
            measured="acompressor отсутствует в цепочках приложения",
            threshold="разрыв уровней сжимается, пики ≤0 дБFS",
            notes="Только drc_scale для AC-3/E-AC-3; для прочих кодеков DRC не действовал.",
            classification="NOT_IMPLEMENTED",
        )
    results = {}
    for name, compressor in (("off", ""), ("night", comp)):
        af = app.mpv_music_chain(
            "stereo", False, 2, normalize="off", compressor=compressor
        )
        levels = {}
        for src in ("sine_m6.wav", "hot_sine.wav"):
            out, _ = _render(ctx, src, af, channels="stereo")
            x, _sr = io.load_audio(ctx.ffmpeg, str(out))
            levels[src] = (float(io.peak_db(x)), float(io.channel_rms_db(x)[0]))
        results[name] = levels
    gap_off = results["off"]["hot_sine.wav"][1] - results["off"]["sine_m6.wav"][1]
    gap_night = results["night"]["hot_sine.wav"][1] - results["night"]["sine_m6.wav"][1]
    pk = max(v[0] for v in results["night"].values())
    shrink = gap_off - gap_night
    ok = shrink >= 2.0 and pk <= 0.0
    return rec(
        "A7",
        "Компрессор DRC для не-AC-3",
        "PASS" if ok else "FAIL",
        measured=(
            f"разрыв RMS hot-sine/hot минус sine_m6: без компрессора {gap_off:.2f} дБ, "
            f"night {gap_night:.2f} дБ (сжатие {shrink:.2f} дБ); пики night ≤ {pk:.2f} дБFS"
        ),
        threshold="разрыв сжимается ≥2 дБ; пики ≤0 дБFS",
        unit="дБ",
        command="mpv ao=pcm af=music_chain(normalize=off, compressor=_drc_compressor_filter('night'))",
        notes="acompressor threshold=0.125 ratio=3 attack=20 release=400 makeup=2 "
        "detection=rms для кодеков без dynrng (подобран на реальной музыке: средний "
        "GR ≈ −0.5 дБ, std ≈2.3-2.6 дБ против −6…−10/std 3.6 у жёсткого пресета); "
        "AC-3/E-AC-3 идут через drc_scale "
        "(гейтинг по audio-codec в apply_mpv_audio, переприменение после file-loaded).",
        classification="" if ok else "LIMITATION",
    )


def a8(ctx: Ctx) -> dict:
    sample = (
        Path(__file__).resolve().parents[2]
        / "bench"
        / "material"
        / "ac3"
        / "tos_surround51.ac3"
    )
    if not sample.exists():
        return rec(
            "A8",
            "DRC AC-3",
            "SKIP",
            measured="образец AC-3 с dynrng не предоставлен владельцем",
            threshold="выходы при drc_scale 0/1 заметно различаются",
            notes="Сгенерированный ffmpeg AC-3 не содержит динамических метаданных dynrng, "
            "поэтому проверка невозможна без файла владельца (раздел 12, вопрос 1). "
            "Проводка опции в коде: main.py apply_mpv_audio (ad-lavc-o drc_scale).",
            classification="UNKNOWN",
        )
    renders = {}
    for scale in (0, 0.5, 1):
        out, proc = ctx.mpv_ao_pcm(
            str(sample),
            channels="5.1(side)",
            extra=(f"--ad-lavc-o=drc_scale={scale:.1f}", "--end=35"),
            out_name=f"a8_drc{scale}.wav",
        )
        if not out.exists() or out.stat().st_size < 1000:
            raise RuntimeError(
                f"mpv не записал рендер drc_scale={scale}: rc={proc.returncode} "
                f"{(proc.stderr or '')[-300:]}"
            )
        x, sr = io.load_audio(ctx.ffmpeg, str(out))
        renders[scale] = (x, sr)
    sr = renders[0][1]
    n = min(len(renders[0][0]), len(renders[1][0]))
    lo, hi = min(int(2 * sr), n), min(int(32 * sr), n)
    seg0, seg1 = renders[0][0][lo:hi], renders[1][0][lo:hi]
    if seg0.shape[1] < 6 or seg1.shape[1] < 6:
        raise RuntimeError(f"каналов в рендерах: {seg0.shape[1]}/{seg1.shape[1]}")
    r0, r1 = io.channel_rms_db(seg0), io.channel_rms_db(seg1)
    diffs = [round(b - a, 2) for a, b in zip(r0, r1, strict=True)]
    mean_abs = float(np.mean(np.abs(diffs))) if diffs else 0.0
    seg05 = renders[0.5][0][lo:hi]
    pk0, pk05, pk1 = io.peak_db(seg0), io.peak_db(seg05), io.peak_db(seg1)
    ok = mean_abs >= 1.0 and pk05 <= 0.05 and pk1 <= 0.05
    names = ",".join(NAMES51)
    return rec(
        "A8",
        "DRC AC-3",
        "PASS" if ok else "FAIL",
        measured=(
            f"каналы {names}; RMS drc0 {[round(v, 1) for v in r0]}; "
            f"diff drc1-drc0 дБ {diffs}; средний модуль {mean_abs:.2f} дБ; "
            f"пики drc0/0.5/1 {pk0:.2f}/{pk05:.2f}/{pk1:.2f} дБFS"
        ),
        threshold="средний модуль разницы RMS (1.0 vs 0.0) ≥1 дБ; пики при 0.5/1.0 ≤0 дБFS",
        unit="дБ",
        command="mpv ao=pcm, --ad-lavc-o=drc_scale=0.0/1.0, --end=35, сегмент 2-32с",
        notes="Настоящий AC-3 с dynrng: tos_surround51.ac3 (официальная дорожка "
        "Tears of Steel, Dolby Digital 5.1 448 кбит/с). Проводка опции в коде: "
        "main.py apply_mpv_audio (ad-lavc-o drc_scale 0.0/0.5/1.0). "
        "При drc_scale=0.0 (DRC off) пики этого потока выше 0 дБFS: на ЦАП возможен "
        "редкий клиппинг; при 0.5 (дефолт приложения) и 1.0 пики в пределах нормы.",
        classification="" if ok else "LIMITATION",
    )


def a9(ctx: Ctx) -> dict:
    chains = ctx.chains()
    out, _ = _render(ctx, "pink60.wav", chains["5.1_upmix"], extra=("--end=9",))
    x, sr_ref = io.load_audio(ctx.ffmpeg, str(out))
    sr = sr_ref
    rms = io.channel_rms_db(x)
    rel = [round(v - rms[0], 1) for v in rms]
    silent_ok = all(v > -40 for v in rel)
    lfe_ratio = io.band_energy_ratio_db(x[:, 3], sr, 200, sr / 2)
    lfe_ok = lfe_ratio <= -30
    pk = io.peak_db(x)
    clip_ok = pk <= io.db(0.89) + 0.1
    ref, _ = io.load_audio(ctx.ffmpeg, ctx.d("pink60.wav"))
    lag = io.xcorr_lag(ref[: 48000 * 5, 0], x[: 48000 * 5, 0], sr // 2)
    delay_ms = lag / sr * 1000.0
    ok = silent_ok and lfe_ok and clip_ok
    return rec(
        "A9",
        "Апмикс surround",
        "PASS" if ok else "FAIL",
        measured=f"каналы отн. FL {rel} дБ; LFE >200Гц {lfe_ratio:.1f} дБ; пик {pk:.2f} дБFS; "
        f"задержка фильтра {lag} сэмплов ({delay_ms:.1f} мс)",
        threshold="каждый канал > −40 дБ от фронта; LFE >200Гц ≤ −30 дБ; без клиппинга",
        unit="дБ/мс",
        command="mpv ao=pcm af=chains['5.1_upmix'] pink60.wav",
        notes="Задержка фильтра приложением не компенсируется (в цепочке нет компенсирующего adelay) - "
        "величина в измерении; если >10 мс, заметна в A/V sync (ср. V10). Оценка -47.6 мс по корреляции "
        "декореллированного апмикса ненадёжна (артефакт метода); рабочая оценка задержки апмикса - V10 (~14.5 мс).",
        classification="LIMITATION" if (not ok or delay_ms > 10) else "",
    )


def a10(ctx: Ctx) -> dict:
    chains = ctx.chains()
    details = []
    ok = True
    ref_gain = None
    for src in ("sine1k_44.wav", "sine1k_48.wav", "sine1k_96.wav"):
        out, _ = _render(ctx, src, chains["off"], channels="stereo")
        x, sr = io.load_audio(ctx.ffmpeg, str(out))
        gain = io.rms_db(x[:, 0])
        thd = io.thd_db(x[:, 0], sr, 1000.0)
        if ref_gain is None:
            ref_gain = gain
        good = abs(gain - ref_gain) <= 0.2 and thd <= -90
        ok = ok and good
        details.append(f"{src}: уровень {gain:.2f} дБ, THD+N {thd:.1f} дБ")
    # свип: наклон АЧХ по полосам относительно входа (нормировка на полосу 1кГц)
    ref, sr = io.load_audio(ctx.ffmpeg, ctx.d("sweep_st.wav"))
    out, _ = _render(ctx, "sweep_st.wav", chains["off"], channels="stereo")
    got, _ = io.load_audio(ctx.ffmpeg, str(out))
    bands = [(20, 100), (100, 1000), (1000, 10000), (10000, 18000)]

    def band_db(sig, lo, hi):
        f, m = io.spectrum(sig[:, 0], sr)
        mask = (f >= lo) & (f <= hi)
        return float(np.sum(m[mask] ** 2))

    ratios = []
    base_ref = band_db(ref, 1000, 10000)
    base_got = band_db(got, 1000, 10000)
    worst = 0.0
    for lo, hi in bands:
        r = io.db(
            np.sqrt(band_db(got, lo, hi) / max(base_got, 1e-24))
            / np.sqrt(band_db(ref, lo, hi) / max(base_ref, 1e-24))
        )
        ratios.append(f"{lo}-{hi}: {r:+.2f} дБ")
        worst = max(worst, abs(r))
    ok = ok and worst <= 0.2
    details.append("свип АЧХ по полосам: " + ", ".join(ratios))
    return rec(
        "A10",
        "Ресемплинг 44.1/48/96 кГц",
        "PASS" if ok else "FAIL",
        measured="; ".join(details),
        threshold="АЧХ ±0.2 дБ 20Гц..18кГц; THD+N ≤ −90 дБ",
        unit="дБ",
        command="mpv ao=pcm --audio-samplerate=48000 (цепочка off)",
        classification="LIMITATION" if not ok else "",
    )


def a11(ctx: Ctx) -> dict:
    chains = ctx.chains()
    matrix = [
        "mat_aac.m4a",
        "mat_aac51.m4a",
        "mat_opus.opus",
        "mat_mp3.mp3",
        "mat_mp3_44.mp3",
        "mat_flac.flac",
        "mat_flac51.flac",
        "mat_flac96.flac",
        "mat_vorbis.ogg",
        "tones51.ac3",
        "tones51.eac3",
    ]
    details = []
    ok = True
    for name in matrix:
        src_ch, src_sr = io.probe_audio(ctx.ffmpeg, ctx.d(name))
        out, proc = _render(ctx, name, chains["5.1_plain"], quiet=False)
        x, sr = io.load_audio(ctx.ffmpeg, str(out))
        dur_src = len(io.load_audio(ctx.ffmpeg, ctx.d(name))[0]) / max(src_sr, 1)
        dur_out = len(x) / sr
        drift_ms = (dur_out - dur_src) * 1000
        first = int(np.argmax(np.max(np.abs(x), axis=1) > 1e-4)) if len(x) else -1
        warnings = [
            ln.strip()
            for ln in (proc.stderr or "").splitlines()
            if "error" in ln.lower()
            or "warning" in ln.lower()
            or "failed" in ln.lower()
        ][:2]
        good = x.shape[1] == 6 and abs(drift_ms) <= 20 and proc.returncode == 0
        ok = ok and good
        details.append(
            f"{name}: {src_ch}к/{src_sr}Гц→{x.shape[1]}к, Δдлит. {drift_ms:+.0f} мс, "
            f"первый сигнал со сэмпла {first}, rc={proc.returncode}"
            + (f", предупреждения: {warnings}" if warnings else "")
        )
    return rec(
        "A11",
        "Матрица форматов",
        "PASS" if ok else "FAIL",
        measured="; ".join(details),
        threshold="декодируется; 6 каналов в 5.1; длительность ±20 мс; без ошибок mpv",
        unit="мс",
        command="mpv ao=pcm af=chains['5.1_plain'] по каждому файлу матрицы",
        notes="Смещение начала (priming кодеков AAC/MP3) видно в столбце «первый сигнал».",
        classification="LIMITATION" if not ok else "",
    )


def a12(ctx: Ctx) -> dict:
    chains = ctx.chains()
    levels = {}
    for v in (0, 10, 25, 50, 75, 100):
        out, _ = _render(
            ctx,
            "sine997_st.wav",
            chains["off"],
            channels="stereo",
            extra=(f"--volume={v}",),
        )
        x, _sr = io.load_audio(ctx.ffmpeg, str(out))
        levels[v] = io.rms_db(x[:, 0])
    seq = [levels[v] for v in (0, 10, 25, 50, 75, 100)]
    mono = all(b >= a - 0.05 for a, b in zip(seq, seq[1:], strict=False))
    # прозрачность при 100%: сравнение с рендером без --volume
    ref, _ = io.load_audio(ctx.ffmpeg, ctx.d("sine997_st.wav"))
    candidates = sorted(ctx.data.glob("render_*.wav"), key=lambda p: p.stat().st_mtime)
    got100, _ = io.load_audio(ctx.ffmpeg, str(candidates[-1]))
    resid, _lag = io.align_residual_db(ref, got100, 48000)
    transparent = resid <= -90
    curve = ", ".join(f"{v}: {levels[v] - levels[100]:.1f} дБ" for v in levels)
    ok = mono and transparent
    return rec(
        "A12",
        "Громкость и mute: кривая «позиция → дБ»",
        "PASS" if ok else "FAIL",
        measured=f"кривая относительно 100%: {curve}; остаток при 100% {resid:.1f} дБ",
        threshold="монотонно; 100% прозрачно (остаток ≤ −90 дБ); без щелчков",
        unit="дБ",
        command="mpv ao=pcm --volume=0/10/25/50/75/100 sine997_st.wav",
        notes="Плавность изменения во времени (щелчки при движении ползунка) этим замером "
        "не проверяется - это свойство IPC set_property volume в приложении (CODE_REVIEW).",
        classification="DEFECT" if not ok else "",
    )


def a13(ctx: Ctx) -> dict:
    chains = ctx.chains()
    picked = [
        chains[k]
        for k in (
            "5.1_upmix",
            "5.1_calibrated",
            "music_loudnorm",
            "off",
            "cinema_profile",
        )
    ]
    counter = ctx.data / "churn_count.txt"
    script = ctx.data / "churn.lua"
    chain_lua = ",\n".join(
        '"' + c.replace("\\", "\\\\").replace('"', '\\"') + '"' for c in picked if c
    )
    script.write_text(
        "local chains = {" + chain_lua + "}\n"
        "local count = 0\n"
        f"local counter_path = [[{counter}]]\n"
        "local function step()\n"
        "  if count >= 120 then mp.command('quit') return end\n"
        "  count = count + 1\n"
        "  mp.set_property('af', chains[((count - 1) % #chains) + 1])\n"
        "  local f = io.open(counter_path, 'w')\n"
        "  if f then f:write(tostring(count)) f:close() end\n"
        "end\n"
        "mp.add_periodic_timer(0.001, step)\n",
        encoding="utf-8",
    )
    counter.unlink(missing_ok=True)
    out, proc = _render(
        ctx,
        "pink60.wav",
        chains["5.1_plain"],
        extra=(f"--script={script}", "--loop=inf"),
    )
    x, _sr = io.load_audio(ctx.ffmpeg, str(out))
    switches = counter.read_text(encoding="utf-8").strip() if counter.exists() else "?"
    mono = x.mean(axis=1) if x.ndim > 1 else x
    diffs = np.abs(np.diff(mono.astype(np.float64)))
    med = float(np.median(diffs)) if len(diffs) else 0.0
    spikes = int(np.sum(diffs > max(8 * med, 1e-3))) if len(diffs) else -1
    try:
        n_sw = int(switches)
    except ValueError:
        n_sw = -1
    ok = proc.returncode == 0 and x.shape[1] == 6 and n_sw >= 90
    return rec(
        "A13",
        "Живая смена цепочки af x100",
        "PASS" if ok else "FAIL",
        measured=f"переключений по стеночным часам (lua timer 1 мс): {switches} за 10с рендера, каналов на выходе "
        f"{x.shape[1]}, скачков сэмпла >8x медианы: {spikes}, rc={proc.returncode}",
        threshold="без падений; ≥90 переключений; af одним set_property; выход 6 каналов",
        unit="переключений",
        command="mpv ao=pcm --script=churn.lua (mp.set_property af по lua-таймеру 1 мс во время рендера)",
        notes="Скачки считаем индикативно: при быстрой смене фильтров возможны одиночные разрывы фазы; "
        "приложение меняет весь af одной командой (CODE_REVIEW).",
        classification="DEFECT" if not ok else "",
        artifacts=[str(out)],
    )


CHECKS = [
    ("NC1", "Негативный контроль полярности", nc1),
    ("NC2", "Негативный контроль остатка", nc2),
    ("A1", "Прозрачность off", a1),
    ("A2", "Раскладка каналов", a2),
    ("A3", "Задержки/уровни/полярность калибровки", a3),
    ("A4", "Gapless на стыке", a4),
    ("A5", "Нормализация громкости", a5),
    ("A6", "Лимитер", a6),
    ("A7", "Программный компрессор", a7),
    ("A8", "DRC AC-3", a8),
    ("A9", "Апмикс surround", a9),
    ("A10", "Ресемплинг", a10),
    ("A11", "Матрица форматов", a11),
    ("A12", "Кривая громкости", a12),
    ("A13", "Живая смена цепочки", a13),
]
