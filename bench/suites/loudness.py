"""LOUD: двухпроходная нормализация локальных файлов (linear gain).

L1 — точность: измерение -> фиксированное усиление -> интегральная
громкость в пределах ±0,5 LU от цели -16 LUFS (музыка).
L2 — без «дыхания»: разница уровней громкого/тихого сегментов после
фиксированного усиления не меняется; контроль - dynaudnorm сжимает её.
L3 — потолок пика: когда усиление упирается в true-peak, оно обрезается,
выходной пик не выше потолка; динамика при этом не сжимается.
"""

import subprocess

import numpy as np

from bench.context import Ctx
from bench.records import rec

TARGET_MUSIC = -16.0
LIMITER = "alimiter=limit=0.84:level=0:latency=1"


def _pink(ctx: Ctx, name: str, vol_db: float, seed: int, dur: float = 20.0) -> str:
    out = str(ctx.data / name)
    ctx.run(
        [
            str(ctx.ffmpeg),
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"anoisesrc=color=pink:duration={dur}:sample_rate=48000:seed={seed}",
            "-af",
            f"volume={vol_db}dB",
            out,
        ],
        timeout=180,
    )
    return out


def _apply_chain(ctx: Ctx, src: str, out_name: str, af: str) -> str:
    out = str(ctx.data / out_name)
    ctx.run(
        [str(ctx.ffmpeg), "-y", "-v", "error", "-i", src, "-af", af, out], timeout=180
    )
    return out


def _decode_mono(ctx: Ctx, wav: str) -> np.ndarray:
    raw = subprocess.run(
        [
            str(ctx.ffmpeg),
            "-v",
            "error",
            "-i",
            wav,
            "-f",
            "s16le",
            "-ac",
            "1",
            "-ar",
            "48000",
            "-",
        ],
        capture_output=True,
        timeout=120,
        check=True,
    ).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float64) / 32768.0


def _rms_db(seg: np.ndarray) -> float:
    rms = float(np.sqrt(np.mean(seg * seg))) if len(seg) else 0.0
    return 20.0 * np.log10(rms) if rms > 0 else -999.0


def _twopass_out(
    ctx: Ctx, src: str, out_name: str, target: float
) -> tuple[str, float, dict]:
    meas = ctx.app.measure_loudnorm(src)
    assert meas, f"measure failed for {src}"
    gain = ctx.app.linear_gain_db(meas["i"], meas["tp"], target)
    out = _apply_chain(ctx, src, out_name, f"volume={gain:.2f}dB,{LIMITER}")
    return out, gain, meas


def l1_accuracy(ctx: Ctx) -> dict:
    errs = []
    details = []
    for name, vol, seed in (("loud_quiet.wav", -12.0, 42), ("loud_mid.wav", -6.0, 7)):
        src = _pink(ctx, name, vol, seed)
        out, gain, meas = _twopass_out(
            ctx, src, name.replace(".wav", "_out.wav"), TARGET_MUSIC
        )
        meas2 = ctx.app.measure_loudnorm(out)
        assert meas2, f"remeasure failed for {out}"
        err = abs(meas2["i"] - TARGET_MUSIC)
        errs.append(err)
        details.append(
            f"{name}: {meas['i']:.2f}->{meas2['i']:.2f} (gain {gain:.2f}, err {err:.2f})"
        )
    ok = max(errs) <= 0.5
    return rec(
        "L1",
        "Двухпроходная нормализация: интегральная громкость в ±0,5 LU от −16 LUFS",
        "ok" if ok else "fail",
        measured="; ".join(details),
        threshold="ошибка ≤ 0,5 LU на обоих файлах",
        unit="LU",
        command="app.measure_loudnorm + linear_gain_db + volume/alimiter, повторное измерение",
        notes="Фиксированное усиление без компрессии: точность ровно по измерению.",
    )


def l2_no_breathing(ctx: Ctx) -> dict:
    loud = _pink(ctx, "loud_seg.wav", -14.0, 42, dur=10.0)
    quiet = _pink(ctx, "loud_quietseg.wav", -34.0, 43, dur=10.0)
    joined = str(ctx.data / "loud_joined.wav")
    ctx.run(
        [
            str(ctx.ffmpeg),
            "-y",
            "-v",
            "error",
            "-i",
            loud,
            "-i",
            quiet,
            "-filter_complex",
            "[0:a][1:a]concat=n=2:v=0:a=1",
            joined,
        ],
        timeout=180,
    )

    def seg_diff(path: str) -> float:
        data = _decode_mono(ctx, path)
        rate = 48000
        first = data[int(1.0 * rate) : int(9.0 * rate)]
        second = data[int(11.0 * rate) : int(19.0 * rate)]
        return _rms_db(first) - _rms_db(second)

    in_diff = seg_diff(joined)
    out, gain, meas = _twopass_out(ctx, joined, "loud_joined_out.wav", TARGET_MUSIC)
    tp_diff = seg_diff(out)
    dyn = _apply_chain(
        ctx,
        joined,
        "loud_joined_dyn.wav",
        "dynaudnorm=f=100:g=31:p=0.95:m=30:r=0.15,aresample=48000",
    )
    dyn_diff = seg_diff(dyn)
    dev = abs(tp_diff - in_diff)
    ok = dev <= 0.5
    return rec(
        "L2",
        "Без «дыхания»: разница сегментов после усиления не меняется",
        "ok" if ok else "fail",
        measured=(
            f"вход {in_diff:.2f} dB; twopass {tp_diff:.2f} dB (gain {gain:.2f}); "
            f"dynaudnorm {dyn_diff:.2f} dB"
        ),
        threshold="отклонение twopass ≤ 0,5 dB от входной разницы",
        unit="dB",
        command="RMS сегментов 1-9 с / 11-19 с после volume+alimiter vs dynaudnorm",
        notes="Контроль: dynaudnorm подтягивает тихий сегмент (разница сжимается) - это и есть «дыхание».",
    )


def l3_peak_ceiling(ctx: Ctx) -> dict:
    # импульсный сигнал: короткие всплески розового шума на полной шкале
    # (20 мс каждые 0,4 c) - crest-фактор ~24 dB. Интегральная громкость
    # низкая, а пик у нуля -> нужное усиление упирается в потолок TP.
    src = str(ctx.data / "loud_hot.wav")
    expr = r"volume=volume='if(lt(mod(t\,0.4)\,0.02)\,1\,0.0001)':eval=frame"
    ctx.run(
        [
            str(ctx.ffmpeg),
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "anoisesrc=color=pink:duration=20:sample_rate=48000:seed=99",
            "-af",
            expr,
            src,
        ],
        timeout=180,
    )
    out, gain, meas = _twopass_out(ctx, src, "loud_hot_out.wav", TARGET_MUSIC)
    meas2 = ctx.app.measure_loudnorm(out)
    assert meas2, "remeasure failed"
    cap = -1.5 - meas["tp"]
    needed = TARGET_MUSIC - meas["i"]
    capped = gain <= cap + 0.01 and gain < needed - 0.5
    ok = capped and meas2["tp"] <= -1.2
    return rec(
        "L3",
        "Потолок пика: усиление обрезано по true-peak, выходной пик в норме",
        "ok" if ok else "fail",
        measured=(
            f"вход I={meas['i']:.2f} TP={meas['tp']:.2f}; gain {gain:.2f} (потолок {cap:.2f}); "
            f"выход I={meas2['i']:.2f} TP={meas2['tp']:.2f}"
        ),
        threshold="gain обрезан по потолку TP (меньше нужного >0,5 dB); выходной TP ≤ −1,2 dBTP",
        unit="dBTP",
        command="linear_gain_db с ceiling −1,5 + alimiter 0.84",
        notes="Если линейный режим невозможен, интегральная громкость не дотягивает до цели - динамика не сжимается.",
    )


def _dlg_file(ctx: Ctx) -> str:
    """5.1 синтетика: фронт −12 dB, центр «речь» −30 dB (AM), тыл −18 dB."""
    out = str(ctx.data / "dlg51_bench.mkv")
    specs = [
        ("anoisesrc=color=pink:duration=20:sample_rate=48000:seed=21", "volume=-12dB"),
        ("anoisesrc=color=pink:duration=20:sample_rate=48000:seed=22", "volume=-12dB"),
        (
            "anoisesrc=color=pink:duration=20:sample_rate=48000:seed=23",
            r"volume='if(lt(mod(t\,0.5)\,0.35)\,0.0316\,0.0025)':eval=frame",
        ),
        ("anoisesrc=color=pink:duration=20:sample_rate=48000:seed=24", "volume=-40dB"),
        ("anoisesrc=color=pink:duration=20:sample_rate=48000:seed=25", "volume=-18dB"),
        ("anoisesrc=color=pink:duration=20:sample_rate=48000:seed=26", "volume=-18dB"),
    ]
    cmd = [str(ctx.ffmpeg), "-y", "-v", "error"]
    for src_spec, _vol in specs:
        cmd += ["-f", "lavfi", "-i", src_spec]
    fc = "".join(f"[{i}:a]{specs[i][1]}[a{i}];" for i in range(6))
    fc += (
        "[a0][a1][a2][a3][a4][a5]join=inputs=6:channel_layout=5.1"
        ":map=0.0-FL|1.0-FR|2.0-FC|3.0-LFE|4.0-BL|5.0-BR"
    )
    cmd += ["-filter_complex", fc, "-c:a", "pcm_s16le", out]
    ctx.run(cmd, timeout=300)
    return out


def _chan_rms_db(ctx: Ctx, wav: str, ch: int) -> float:
    raw = subprocess.run(
        [
            str(ctx.ffmpeg),
            "-v",
            "error",
            "-i",
            wav,
            "-af",
            f"pan=mono|c0=c{ch}",
            "-f",
            "s16le",
            "-ac",
            "1",
            "-ar",
            "48000",
            "-",
        ],
        capture_output=True,
        timeout=180,
        check=True,
    ).stdout
    data = np.frombuffer(raw, dtype=np.int16).astype(np.float64) / 32768.0
    return _rms_db(data)


def l4_dialogue_mode(ctx: Ctx) -> dict:
    src = _dlg_file(ctx)
    meta = {
        "index": 0,
        "ordinal": 0,
        "codec": "pcm_s16le",
        "channels": 6,
        "lang": "ru",
        "title": "test",
    }
    rec_a = ctx.app.analyze_track(src, meta, has_video=True)
    assert rec_a is not None, "track analysis failed"
    gap = ctx.app.dialogue_gap(rec_a)
    flag = ctx.app.quiet_dialogue_flag(rec_a)
    boost, presence = ctx.app.dialogue_boost_for(rec_a, "auto")

    plain_chain = ctx.app.mpv_audio_chain(True, 6, "")
    dlg_chain = ctx.app.mpv_audio_chain(
        True, 6, "", dialogue_boost_db=boost, dialogue_presence_db=presence
    )
    wav_plain, _ = ctx.mpv_ao_pcm(
        src, af=plain_chain, channels="5.1", out_name="dlg_plain.wav"
    )
    wav_dlg, _ = ctx.mpv_ao_pcm(
        src, af=dlg_chain, channels="5.1", out_name="dlg_on.wav"
    )
    d_center = _chan_rms_db(ctx, str(wav_dlg), 2) - _chan_rms_db(ctx, str(wav_plain), 2)
    d_front = _chan_rms_db(ctx, str(wav_dlg), 0) - _chan_rms_db(ctx, str(wav_plain), 0)
    meas_after = ctx.app.measure_loudnorm(str(wav_dlg))
    tp_ok = meas_after is not None and meas_after["tp"] <= -0.5
    ok = (
        bool(flag)
        and boost >= 3.0
        and d_center >= 3.0
        # С 2026-12-14 компрессор диалога усилен (threshold=0.02 ratio=4 makeup=1.9):
        # makeup поднимает устойчивый фронт синтетики (~+1.8 dB измерено), зато
        # центр/фронт растёт на ~6 dB и на реальном кино цепочка попадает в
        # -23 LUFS при LRA ~12. Порог фронта расширен до +2.5 осознанно (NOTES).
        and abs(d_front) <= 2.5
        and tp_ok
    )
    return rec(
        "L4",
        "Режим «Диалоги»: синтетика помечена, центр поднят, фронт и пик целы",
        "ok" if ok else "fail",
        measured=(
            f"gap={gap:.1f} dB flag={flag} boost={boost:.1f} dB; "
            f"центр {d_center:+.2f} dB, фронт {d_front:+.2f} dB; "
            f"TP после={meas_after['tp']:.2f}"
            if meas_after
            else "TP n/a"
        ),
        threshold="gap≥3 и флаг; центр +≥3 dB; фронт ±2,5 dB (makeup); TP ≤ −0,5 dBTP",
        unit="dB",
        command="app.analyze_track + mpv_audio_chain(dialogue) через mpv ao=pcm",
        notes="Синтетика §6: тихий AM-центр против громкого фронта; слепое сравнение на реальном кино - отдельно.",
    )


CHECKS = [
    ("L1", "Точность двухпроходной нормализации (±0,5 LU)", l1_accuracy),
    ("L2", "Без «дыхания» на тихих фрагментах (контроль dynaudnorm)", l2_no_breathing),
    ("L3", "Потолок true-peak при обрезанном усилении", l3_peak_ceiling),
    ("L4", "Режим «Диалоги» на синтетике центра против фронта", l4_dialogue_mode),
]
