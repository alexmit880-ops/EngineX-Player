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
    for name, vol, seed in (("loud_quiet.wav", -21.0, 42), ("loud_mid.wav", -12.0, 7)):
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


CHECKS = [
    ("L1", "Точность двухпроходной нормализации (±0,5 LU)", l1_accuracy),
    ("L2", "Без «дыхания» на тихих фрагментах (контроль dynaudnorm)", l2_no_breathing),
    ("L3", "Потолок true-peak при обрезанном усилении", l3_peak_ceiling),
]
