"""ENH: пресеты масштабирования/deband и Anime4K (идеи из mpv_PlayKit).

E1 — качество апскейла: эталон 720p уменьшен до 480p, обратно вверх
(ewa_lanczossharp vs Anime4K CNN) в окне 1280x720, SSIM/PSNR к оригиналу.
E2 — перф на RX 570: 720p60 в окне 3440x1440, потерянные кадры за 6 с.
E3 — deband (ffmpeg vf) на grad_steep: метрика ступенчатости градиента
и время кадра; принимается только при заметном улучшении метрики.
"""

import json
import os
import re
import subprocess
from pathlib import Path

import numpy as np

from bench.context import Ctx
from bench.records import rec

SHOT_LUA = (
    'mp.set_property("screenshot-format", "png")\n'
    'mp.register_event("file-loaded", function()\n'
    "  mp.add_timeout(0.6, function()\n"
    '    mp.command_native({"screenshot", "window"})\n'
    '    mp.add_timeout(0.4, function() mp.command("quit") end)\n'
    "  end)\n"
    "end)\n"
)
STAT_LUA = (
    'local out = os.getenv("ENH_STAT")\n'
    "local t0 = nil\n"
    'mp.register_event("file-loaded", function()\n'
    "  t0 = mp.get_time()\n"
    "  mp.add_timeout(6.0, function()\n"
    '    local drops = tonumber(mp.get_property("frame-drop-count")) or -1\n'
    '    local frames = tonumber(mp.get_property("estimated-frame-count")) or -1\n'
    '    local f = io.open(out, "w")\n'
    '    f:write(string.format("{\\"drops\\":%s,\\"frames\\":%s,\\"elapsed\\":%.3f}", drops, frames, mp.get_time() - (t0 or 0)))\n'
    "    f:close()\n"
    '    mp.command("quit")\n'
    "  end)\n"
    "end)\n"
)

A4K_DIR = (
    Path(__file__).resolve().parent.parent.parent / "assets" / "shaders" / "anime4k"
)
PRESETS = {
    "ewa": [
        "--scale=ewa_lanczossharp",
        "--cscale=ewa_lanczossharp",
        "--dscale=ewa_lanczossharp",
    ],
    "a4kS": [f"--glsl-shaders={A4K_DIR}/Anime4K_Upscale_CNN_x2_S.glsl"],
    "a4kM": [f"--glsl-shaders={A4K_DIR}/Anime4K_Upscale_CNN_x2_M.glsl"],
}


def _ensure_clips(ctx: Ctx) -> tuple[Path, Path, Path]:
    ref = ctx.data / "enh_ref720.mp4"
    low = ctx.data / "enh_low480.mp4"
    src60 = ctx.data / "enh_src720p60.mp4"
    if not ref.exists():
        ctx.run(
            [
                str(ctx.ffmpeg),
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=1280x720:rate=10:duration=3",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                str(ref),
            ],
            timeout=300,
        )
    if not low.exists():
        ctx.run(
            [
                str(ctx.ffmpeg),
                "-y",
                "-v",
                "error",
                "-i",
                str(ref),
                "-vf",
                "scale=854:480:flags=lanczos",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                str(low),
            ],
            timeout=300,
        )
    if not src60.exists():
        ctx.run(
            [
                str(ctx.ffmpeg),
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=1280x720:rate=60:duration=8",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                str(src60),
            ],
            timeout=600,
        )
    return ref, low, src60


def _lua(ctx: Ctx, name: str, text: str) -> Path:
    p = ctx.data / name
    p.write_text(text, encoding="utf-8")
    return p


def _screenshot(ctx: Ctx, source: Path, extra: list[str], tag: str) -> Path:
    lua = _lua(ctx, "enh_shot.lua", SHOT_LUA)
    outdir = ctx.data / f"enh_shot_{tag}"
    outdir.mkdir(parents=True, exist_ok=True)
    for old in outdir.glob("*.png"):
        old.unlink()
    cmd = (
        [
            ctx.mpv,
            "--no-config",
            "--no-audio",
            "--vo=gpu",
            "--geometry=1280x720+80+80",
            "--hwdec=d3d11va",
            f"--script={lua}",
        ]
        + extra
        + [str(source)]
    )
    subprocess.run(
        cmd,
        capture_output=True,
        timeout=120,
        cwd=str(outdir),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    pngs = sorted(outdir.glob("*.png"))
    assert pngs, f"screenshot failed for {tag}"
    return pngs[0]


def _ssim_psnr(ctx: Ctx, ref_png: Path, other_png: Path) -> tuple[float, float]:
    r = subprocess.run(
        [
            str(ctx.ffmpeg),
            "-i",
            str(ref_png),
            "-i",
            str(other_png),
            "-lavfi",
            "[0:v][1:v]ssim",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        timeout=300,
    )
    m = re.search(r"SSIM .*All:([\d.]+)", r.stderr or "")
    ssim_v = float(m.group(1)) if m else -1.0
    r2 = subprocess.run(
        [
            str(ctx.ffmpeg),
            "-i",
            str(ref_png),
            "-i",
            str(other_png),
            "-lavfi",
            "[0:v][1:v]psnr",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        timeout=300,
    )
    m2 = re.search(r"PSNR .*average:([\d.]+)", r2.stderr or "")
    psnr_v = float(m2.group(1)) if m2 else -1.0
    return ssim_v, psnr_v


def e1_quality(ctx: Ctx) -> dict:
    ref, low, _src60 = _ensure_clips(ctx)
    if not A4K_DIR.exists():
        return rec(
            "E1",
            "Качество апскейла 480p->720p (SSIM/PSNR к оригиналу)",
            "inconclusive",
            measured="нет шейдеров Anime4K в assets/shaders/anime4k",
            notes="Шейдеры не установлены - проверка пропущена.",
        )
    ref_png = _screenshot(ctx, ref, [], "ref")
    results = {}
    for name, extra in PRESETS.items():
        shot = _screenshot(ctx, low, extra, name)
        results[name] = _ssim_psnr(ctx, ref_png, shot)
    best_a4k = max(results.get("a4kS", (-1, 0))[0], results.get("a4kM", (-1, 0))[0])
    ok = best_a4k > results["ewa"][0]
    meas = "; ".join(
        f"{k}: SSIM {v[0]:.4f} PSNR {v[1]:.2f}" for k, v in results.items()
    )
    return rec(
        "E1",
        "Качество апскейла 480p->720p: Anime4K против ewa_lanczossharp (SSIM/PSNR)",
        "ok" if ok else "fail",
        measured=meas,
        threshold="лучший Anime4K SSIM > ewa SSIM",
        unit="SSIM",
        command="mpv vo=gpu окно 1280x720, screenshot; ffmpeg ssdeep/psnr к оригиналу testsrc2",
        notes="Метрики любят сглаживание: смотреть глазами ещё нужно (PNG в bench/data/enh_shot_*).",
    )


def e2_perf(ctx: Ctx) -> dict:
    _ref, _low, src60 = _ensure_clips(ctx)
    lua = _lua(ctx, "enh_stat.lua", STAT_LUA)
    results = {}
    for name, extra in PRESETS.items():
        stat = ctx.data / f"enh_stat_{name}.json"
        if stat.exists():
            stat.unlink()
        env = dict(os.environ)
        env["ENH_STAT"] = str(stat)
        cmd = (
            [
                ctx.mpv,
                "--no-config",
                "--no-audio",
                "--vo=gpu",
                "--geometry=3440x1440+0+0",
                "--hwdec=d3d11va",
                f"--script={lua}",
            ]
            + extra
            + [str(src60)]
        )
        subprocess.run(
            cmd,
            capture_output=True,
            timeout=120,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert stat.exists(), f"stat failed for {name}"
        data = json.loads(stat.read_text(encoding="utf-8"))
        results[name] = (int(data["drops"]), int(data["frames"]))
    meas = "; ".join(f"{k}: drops {v[0]}/{v[1]}" for k, v in results.items())
    ok = results.get("a4kM", (999, 0))[0] <= 3 and results.get("ewa", (999, 0))[0] <= 3
    return rec(
        "E2",
        "Перф апскейла на RX 570: потери кадров 720p60 -> 3440x1440 за 6 с",
        "ok" if ok else "fail",
        measured=meas,
        threshold="ewa и Anime4K M: ≤3 потерянных кадров за 6 с (60 fps)",
        unit="frames",
        command="mpv vo=gpu окно 3440x1440, lua читает frame-drop-count через 6 с",
        notes="estimated-frame-count = оценка всего файла, drops - абсолютные за окно. UL вариант отсеян заранее (21-28 потерь).",
    )


def _frame_gray(ctx: Ctx, source: Path, extra: list[str], tag: str) -> np.ndarray:
    outdir, _proc = ctx.mpv_vo_image(str(source), frames=1, extra=tuple(extra), tag=tag)
    pngs = sorted(outdir.glob("*.png"))
    assert pngs, f"vo=image failed {tag}"
    raw = subprocess.run(
        [
            str(ctx.ffmpeg),
            "-v",
            "error",
            "-i",
            str(pngs[0]),
            "-f",
            "s16le" if False else "rawvideo",
            "-pix_fmt",
            "gray",
            "-",
        ],
        capture_output=True,
        timeout=120,
        check=True,
    ).stdout
    # размеры кадра из ffprobe через ffmpeg stdin не нужны: берём из PNG заголовка через ffprobe
    r = subprocess.run(
        [
            str(ctx.ffprobe),
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0",
            str(pngs[0]),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    w_str, h_str = r.stdout.strip().split(",")[:2]
    w, h = int(w_str), int(h_str)
    return np.frombuffer(raw[: w * h], dtype=np.uint8).reshape(h, w).astype(np.float64)


def e3_deband(ctx: Ctx) -> dict:
    src = ctx.data / "grad_steep.mp4"
    if not src.exists():
        generated = ctx.data / "enh_grad.mp4"
        ctx.run(
            [
                str(ctx.ffmpeg),
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "gradients=size=1280x720:rate=10:duration=3:c0=0x000000:c1=0x101418:c2=0x182028:c3=0x0A0E14",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "38",
                str(generated),
            ],
            timeout=300,
        )
        src = generated

    def band_metric(img: np.ndarray) -> tuple[float, int]:
        # центральная полоса: ступенчатость = средний |2-я производная| по x
        h, w = img.shape
        crop = img[h // 2 - 40 : h // 2 + 40, w // 4 : 3 * w // 4]
        d2 = np.abs(np.diff(crop, n=2, axis=1))
        return float(d2.mean()), int(len(np.unique(crop.astype(np.uint8))))

    plain = _frame_gray(ctx, src, [], "enh_plain")
    deb = _frame_gray(ctx, src, ["--vf=deband"], "enh_deband")
    m_plain, levels_plain = band_metric(plain)
    m_deb, levels_deb = band_metric(deb)
    improve = (m_plain - m_deb) / m_plain * 100 if m_plain > 0 else 0.0
    ok = improve >= 20.0
    return rec(
        "E3",
        "Deband (ffmpeg vf) на тёмном градиенте: ступенчатость и уровни",
        "ok" if ok else "fail",
        measured=(
            f"plain: |d2| {m_plain:.3f}, уровней {levels_plain}; "
            f"deband: |d2| {m_deb:.3f}, уровней {levels_deb}; улучшение {improve:.1f}%"
        ),
        threshold="снижение ступенчатости ≥20%",
        unit="%",
        command="mpv vo=image --vf=deband против grad_steep.mp4, метрика |2-я производная|",
        classification="" if ok else "LIMITATION",
        notes="Синтетический градиент: при отсутствии эффекта пресет не принимается (критерий рецензента).",
    )


CHECKS = [
    ("E1", "Качество апскейла: SSIM/PSNR ewa против Anime4K", e1_quality),
    ("E2", "Перф: потери кадров на 3440x1440 (RX 570)", e2_perf),
    ("E3", "Deband на тёмном градиенте", e3_deband),
]
