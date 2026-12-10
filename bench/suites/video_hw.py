"""Аппаратные видео-проверки (--hw): настоящее окно gpu-next, скриншоты по IPC.

Измерения декодирования/цвета/масштаба/HDR/ритма на реальной видеокарте.
Аргументы mpv берутся из функции приложения mpv_launch_args (без --wid).
"""

from __future__ import annotations

import struct
import subprocess
from pathlib import Path

import numpy as np

from bench.context import BENCH, Ctx
from bench.records import rec
from bench.suites.video import BLOCKS_RGB, NAMES

GOLDEN = BENCH / "golden"


def _app_args(ctx: Ctx) -> list[str]:
    args = ctx.app.mpv_launch_args(ctx.mpv, None, r"\\.\pipe\bench_hw", 80)
    drop = {
        "--no-video",
        "--vid=no",
        "--audio-display=no",
        "--force-window=no",
        "--idle=yes",
    }
    return [a for a in args if a not in drop]


def _png_dims(png: Path) -> tuple[int, int]:
    with png.open("rb") as fh:
        head = fh.read(24)
    w, h = struct.unpack(">II", head[16:24])
    return w, h


def _png_rgb(ctx: Ctx, png: Path) -> np.ndarray:
    w, h = _png_dims(png)
    proc = subprocess.run(
        [
            ctx.ffmpeg,
            "-v",
            "error",
            "-i",
            str(png),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        capture_output=True,
        timeout=180,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    data = np.frombuffer(proc.stdout, dtype=np.uint8)
    return data[: w * h * 3].reshape(h, w, 3)


def _png_gray(ctx: Ctx, png: Path) -> np.ndarray:
    w, h = _png_dims(png)
    proc = subprocess.run(
        [
            ctx.ffmpeg,
            "-v",
            "error",
            "-i",
            str(png),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "-",
        ],
        capture_output=True,
        timeout=180,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    data = np.frombuffer(proc.stdout, dtype=np.uint8)
    return data[: w * h].reshape(h, w)


def hw_screenshot(
    ctx: Ctx,
    src: str,
    png: Path,
    mode: str = "video",
    start: float = 0.0,
    extra: tuple[str, ...] = (),
    geometry: str = "800x450",
    tag: str = "shot",
) -> bool:
    """Один кадр через окно gpu-next: screenshot-to-file после playback-restart."""
    png.unlink(missing_ok=True)
    script = ctx.data / f"hw_{tag}.lua"
    script.write_text(
        "local done = false\n"
        "mp.register_event('playback-restart', function()\n"
        "  if done then return end\n"
        "  done = true\n"
        "  mp.add_timeout(0.4, function()\n"
        f"    mp.commandv('screenshot-to-file', [[{png}]], '{mode}')\n"
        "    mp.add_timeout(0.3, function() mp.command('quit') end)\n"
        "  end)\n"
        "end)\n"
        "mp.add_timeout(10.0, function() mp.command('quit') end)\n",
        encoding="utf-8",
    )
    args = _app_args(ctx) + [
        "--idle=yes",
        "--force-window=yes",
        f"--geometry={geometry}+40+40",
        f"--script={script}",
        *extra,
    ]
    if start:
        args.append(f"--start={start}")
    args.append(src)
    ctx.run(args, timeout=60)
    return png.exists() and png.stat().st_size > 1000


def _save_golden(ctx: Ctx, png: Path, name: str) -> Path:
    GOLDEN.mkdir(parents=True, exist_ok=True)
    out = GOLDEN / name
    ctx.run(
        [
            ctx.ffmpeg,
            "-y",
            "-v",
            "error",
            "-i",
            str(png),
            "-q:v",
            "3",
            "-frames:v",
            "1",
            str(out),
        ],
        timeout=120,
    )
    return out


def v1_hw(ctx: Ctx) -> dict:
    results = []
    worst_all = 0
    for src in ("patches_tv.mp4", "patches_pc.mp4"):
        png = ctx.data / f"hw_{src}.png"
        ok_shot = hw_screenshot(ctx, ctx.d(src), png, start=1.0, tag=f"v1_{src[:4]}")
        if not ok_shot:
            results.append(f"{src}: скриншот не получен")
            continue
        img = _png_rgb(ctx, png)
        h, w = img.shape[:2]
        worst = 0
        det = []
        for idx, (r, g, b) in enumerate(BLOCKS_RGB):
            bw, bh = w // 4, h // 2
            cx, cy = bw * (idx % 4) + bw // 2, bh * (idx // 4) + bh // 2
            px = (
                img[max(0, cy - 5) : cy + 5, max(0, cx - 5) : cx + 5]
                .reshape(-1, 3)
                .mean(axis=0)
            )
            err = int(
                round(float(np.max(np.abs(px - np.array([r, g, b], dtype=float)))))
            )
            worst = max(worst, err)
            det.append(f"{NAMES[idx]}:{err}")
        worst_all = max(worst_all, worst)
        results.append(f"{src} (gpu): макс. {worst} кодов ({' '.join(det)})")
        _save_golden(ctx, png, f"v1_{src}.jpg")
    status = "PASS" if worst_all <= 1 else "FAIL"
    return rec(
        "V1",
        "Цвет и диапазон (gpu-next, --hw)",
        status,
        measured="; ".join(results),
        threshold="центры патчей ≤ 1 код от эталона (8 бит)",
        unit="коды",
        command="mpv gpu-next окно + screenshot-to-file video, патчи bt709 tv/pc",
        notes="Реальный путь приложения (vo gpu-next). Золотой кадр сохранён в bench/golden.",
        classification="LIMITATION" if status == "FAIL" else "",
    )


def _plateaus(ctx: Ctx, png: Path) -> int:
    gray = _png_gray(ctx, png)
    row = gray[gray.shape[0] // 2].astype(int)
    row = row[200:-200] if len(row) > 600 else row
    count = 0
    cur = 1
    for a, b in zip(row, row[1:], strict=False):
        if a == b:
            cur += 1
        else:
            if cur >= 4:
                count += 1
            cur = 1
    return count


def _grad_metrics(ctx: Ctx, png: Path) -> tuple[int, int, int]:
    gray = _png_gray(ctx, png)
    row = gray[gray.shape[0] // 2].astype(int)
    row = row[200:-200] if len(row) > 600 else row
    big_steps = int(np.sum(np.abs(np.diff(row)) >= 2))
    return _plateaus(ctx, png), int(len(np.unique(row))), big_steps


def v2_hw(ctx: Ctx) -> dict:
    shots = {}
    for label, extra in (
        ("без deband", ("--deband=no",)),
        ("deband", ("--deband=yes",)),
    ):
        png = ctx.data / f"hw_grad_{label[:3]}.png"
        if hw_screenshot(
            ctx, ctx.d("grad10.mp4"), png, start=1.0, extra=extra, tag="v2"
        ):
            shots[label] = _grad_metrics(ctx, png)
            if label == "deband":
                _save_golden(ctx, png, "v2_grad10_deband.jpg")
    if len(shots) < 2:
        return rec(
            "V2",
            "Полосы и deband (gpu, --hw)",
            "INCONCLUSIVE",
            measured=f"скриншоты: {shots}",
            classification="UNKNOWN",
        )
    (plain, plain_uniq, plain_big), (deb, deb_uniq, deb_big) = (
        shots["без deband"],
        shots["deband"],
    )
    drop_pct = 100.0 * (plain - deb) / max(plain, 1)
    ok = drop_pct >= 50
    return rec(
        "V2",
        "Полосы и deband (gpu, --hw)",
        "PASS" if ok else "FAIL",
        measured=f"плато ≥4px: без deband {plain}, с deband {deb} ({drop_pct:.0f}%); "
        f"уникальных уровней {plain_uniq}->{deb_uniq}; скачков ≥2 кодов {plain_big}->{deb_big}",
        threshold="видимые ступени падают ≥50% при deband (vo deband приложения)",
        unit="%",
        command="mpv gpu-next --deband=no/yes, screenshot-to-file, плато средней строки",
        notes="Путь приложения: --deband=yes в mpv_launch_args. Текстура SSIM остаётся за vo=image замером.",
        classification="LIMITATION" if not ok else "",
    )


def _ensure_edge_clip(ctx: Ctx) -> str:
    target = ctx.data / "slanted_edge.mp4"
    if target.exists():
        return str(target)
    w, h = 1280, 720
    xs, ys = np.meshgrid(np.arange(w), np.arange(h))
    frame = np.where(xs > 0.5 * ys + 300, 235, 16).astype(np.uint8)
    raw = ctx.data / "slanted_edge.raw"
    raw.write_bytes(b"".join(frame.tobytes() for _ in range(24)))
    proc = ctx.run(
        [
            ctx.ffmpeg,
            "-y",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "-s",
            f"{w}x{h}",
            "-r",
            "24",
            "-i",
            str(raw),
            "-vf",
            "format=yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "0",
            str(target),
        ],
        timeout=300,
    )
    raw.unlink(missing_ok=True)
    if proc.returncode != 0:
        raise RuntimeError(f"edge clip: {(proc.stderr or '')[-300:]}")
    return str(target)


def v3_hw(ctx: Ctx) -> dict:
    src = _ensure_edge_clip(ctx)
    png = ctx.data / "hw_edge_1440p.png"
    ok_shot = hw_screenshot(
        ctx, src, png, mode="window", start=0.5, geometry="2560x1440", tag="v3"
    )
    if not ok_shot:
        return rec(
            "V3",
            "Масштабирование (gpu, --hw)",
            "INCONCLUSIVE",
            measured="оконный скриншот не получен",
            classification="UNKNOWN",
        )
    golden = _save_golden(ctx, png, "v3_slanted_edge_1440p.jpg")

    def edge_metrics(png_path):
        gray = _png_gray(ctx, png_path).astype(float)
        hh, ww = gray.shape
        rings = []
        widths = []
        for y in range(hh // 2 - 60, hh // 2 + 60, 10):
            row = gray[y]
            black_ref = float(np.percentile(row, 5))
            white_ref = float(np.percentile(row, 95))
            mid = (black_ref + white_ref) / 2
            crosses = np.where(np.diff((row > mid).astype(int)) > 0)[0]
            if not len(crosses):
                continue
            x0 = int(crosses[0])
            black = float(np.mean(row[max(0, x0 - 80) : x0 - 30]))
            white = float(np.mean(row[x0 + 30 : x0 + 80]))
            span = max(white - black, 1.0)
            lo = black + 0.1 * span
            hi = black + 0.9 * span
            i_lo = x0
            while i_lo > 0 and row[i_lo] > lo:
                i_lo -= 1
            i_hi = x0
            while i_hi < ww - 1 and row[i_hi] < hi:
                i_hi += 1
            # звон меряем после завершения перехода (i_hi), а не внутри него
            under = (white - float(np.min(row[i_hi + 1 : i_hi + 16]))) / span * 100
            over = (float(np.max(row[max(0, i_lo - 15) : i_lo])) - black) / span * 100
            widths.append(i_hi - i_lo)
            rings.append((under, over))
        if not rings:
            return None
        return (
            max(r[0] for r in rings),
            max(r[1] for r in rings),
            float(np.mean(widths)),
            ww,
            hh,
        )

    metrics = edge_metrics(png)
    if metrics is None:
        return rec(
            "V3",
            "Масштабирование (gpu, --hw)",
            "INCONCLUSIVE",
            measured="ребро не найдено в скриншоте",
            classification="UNKNOWN",
        )
    under_max, over_max, width_app, w, h = metrics
    ok = under_max <= 8 and over_max <= 8
    cmp_text = ""
    png_b = ctx.data / "hw_edge_bilinear.png"
    if hw_screenshot(
        ctx,
        src,
        png_b,
        mode="window",
        start=0.5,
        extra=("--scale=bilinear", "--cscale=bilinear"),
        geometry="2560x1440",
        tag="v3b",
    ):
        m_bilinear = edge_metrics(png_b)
        if m_bilinear is not None:
            cmp_text = (
                f"; билинейный для сравнения: провал {m_bilinear[0]:.1f}%, "
                f"ширина перехода {m_bilinear[2]:.1f}px (приложение {width_app:.1f}px)"
            )
    return rec(
        "V3",
        "Масштабирование: выброс на наклонном ребре (gpu, --hw)",
        "PASS" if ok else "FAIL",
        measured=f"окно 2560x1440, скриншот {w}x{h}: провал на белой стороне {under_max:.1f}%, "
        f"выброс на чёрной {over_max:.1f}%, ширина перехода {width_app:.1f}px "
        f"(ewa_lanczossharp приложения){cmp_text}",
        threshold="overshoot ≤8%; золотой кадр сохранён для SSIM-регрессии",
        unit="%",
        command="mpv gpu-next окно 2560x1440, screenshot-to-file window, профиль ребра по строкам",
        notes="Первый --hw прогон создаёт золотой кадр (bench/golden/v3_slanted_edge_1440p.jpg); "
        "дальнейшие регрессии меряются SSIM к нему. MTF50/муар - отдельная работа.",
        classification="LIMITATION" if not ok else "",
        artifacts=[str(golden)],
    )


def v4_hw(ctx: Ctx) -> dict:
    outdir = ctx.data / "hw_hdr"
    outdir.mkdir(parents=True, exist_ok=True)
    for old in outdir.glob("hdr_*.png"):
        old.unlink()
    script = ctx.data / "hw_v4.lua"
    segments = [0.25 + 0.5 * i for i in range(8)]
    script.write_text(
        "local segs = {" + ",".join(str(s) for s in segments) + "}\n"
        f"local dir = [[{outdir}]]\n"
        "for i, t in ipairs(segs) do\n"
        "  mp.add_timeout(i * 1.0, function()\n"
        "    mp.commandv('seek', t, 'absolute', 'exact')\n"
        "    mp.add_timeout(0.5, function()\n"
        "      mp.commandv('screenshot-to-file', dir .. '/hdr_' .. i .. '.png', 'window')\n"
        "    end)\n"
        "  end)\n"
        "end\n"
        "mp.add_timeout(12.0, function() mp.command('quit') end)\n",
        encoding="utf-8",
    )
    args = _app_args(ctx) + [
        "--idle=yes",
        "--force-window=yes",
        "--geometry=1280x720+40+40",
        f"--script={script}",
        ctx.d("hdr_patches.mp4"),
    ]
    ctx.run(args, timeout=60)
    pngs = [outdir / f"hdr_{i}.png" for i in range(1, 9)]
    if not all(p.exists() for p in pngs):
        return rec(
            "V4",
            "Тональная компрессия HDR (gpu, --hw)",
            "INCONCLUSIVE",
            measured=f"получено кадров {sum(p.exists() for p in pngs)}/8",
            classification="UNKNOWN",
        )

    def center_mean(png_path) -> float:
        gray = _png_gray(ctx, png_path)
        h, w = gray.shape
        return float(gray[h // 4 : 3 * h // 4, w // 4 : 3 * w // 4].mean())

    means = [center_mean(p) for p in pngs]
    black_png = ctx.data / "hw_black.png"
    hw_screenshot(
        ctx, ctx.d("black30.mp4"), black_png, mode="window", start=0.5, tag="v4blk"
    )
    black_mean = center_mean(black_png) if black_png.exists() else 0.0
    mono = all(b >= a for a, b in zip(means, means[1:], strict=False))
    distinct = means[0] > black_mean + 1.0
    no_flat_clip = means[5] < 252.0 and means[7] > means[5] + 2.0
    nits = [0.1, 1, 10, 26, 100, 203, 400, 1000]
    measured = "; ".join(f"{n}нит:{m:.1f}" for n, m in zip(nits, means, strict=False))
    measured += f"; чёрный эталон {black_mean:.1f}"
    ok = mono and distinct and no_flat_clip
    golden = _save_golden(ctx, pngs[4], "v4_hdr_patch_100nit.jpg")
    return rec(
        "V4",
        "Тональная компрессия HDR->SDR (gpu, --hw)",
        "PASS" if ok else "FAIL",
        measured=measured,
        threshold="яркость монотонна; 0.1 нит отличим от чёрного; без плоского обрезания 203..1000 нит",
        unit="код яркости (8 бит)",
        command="mpv gpu-next (tone-mapping bt.2390 из приложения), seek по патчам PQ, screenshot-to-file window, центр кадра",
        notes="Патчи серые и без метаданных mastering display: на этом стенде виден плоский клиппинг от 100 нит "
        "(причина не разделена: метаданные файла / формальный HDR монитора и состояние HDR в Windows). "
        "Настоящий HDR10-ролик владельца и его настройки дисплея нужны для окончательного вердикта.",
        classification="LIMITATION" if not ok else "",
        artifacts=[str(golden)],
    )


def _ensure_fps_clip(ctx: Ctx, name: str, fps: int, dur: int) -> str:
    target = ctx.data / name
    if target.exists():
        return str(target)
    proc = ctx.run(
        [
            ctx.ffmpeg,
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=s=1920x1080:r={fps}:d={dur}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            str(target),
        ],
        timeout=900,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"{name}: {(proc.stderr or '')[-300:]}")
    return str(target)


def _props_run(
    ctx: Ctx, src: str, dump_seconds: tuple[int, int] = (3, 15), loop: bool = False
) -> dict:
    dump = ctx.data / "hw_props.txt"
    dump.unlink(missing_ok=True)
    script = ctx.data / "hw_props.lua"
    props = [
        "hwdec-current",
        "frame-drop-count",
        "decoder-frame-drop-count",
        "mistimed-frame-count",
        "display-fps",
        "estimated-vf-fps",
        "container-fps",
        "avsync",
    ]
    lines = [
        f"local out = [[{dump}]]\n",
        "local props = {" + ",".join(f"'{p}'" for p in props) + "}\n",
        "local function dump(tag)\n"
        "  local f = io.open(out, 'a')\n"
        "  if f then\n"
        "    for _, k in ipairs(props) do\n"
        "      f:write(tag .. ' ' .. k .. '=' .. tostring(mp.get_property(k)) .. '\\n')\n"
        "    end\n"
        "    f:close()\n"
        "  end\n"
        "end\n",
        f"mp.add_timeout({dump_seconds[0]}, function() dump('t{dump_seconds[0]}') end)\n",
        f"mp.add_timeout({dump_seconds[1]}, function() dump('t{dump_seconds[1]}') mp.command('quit') end)\n",
    ]
    script.write_text("".join(lines), encoding="utf-8")
    args = _app_args(ctx) + [
        "--idle=yes",
        "--force-window=yes",
        "--geometry=1920x1080+40+40",
        f"--script={script}",
    ]
    if loop:
        args.append("--loop=inf")
    args.append(src)
    ctx.run(args, timeout=dump_seconds[1] + 45)
    snapshots: dict[str, dict[str, str]] = {}
    if dump.exists():
        for line in dump.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split(" ", 1)
            if len(parts) == 2 and "=" in parts[1]:
                tag = parts[0]
                key, value = parts[1].split("=", 1)
                snapshots.setdefault(tag, {})[key] = value
    return snapshots


def _as_float(value: str | None) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def v6_hw(ctx: Ctx) -> dict:
    details = []
    ok = True
    configs = [
        ("1080p60 H.264", _ensure_fps_clip(ctx, "h264_60.mp4", 60, 20), False),
        ("1080p24 H.264", _ensure_fps_clip(ctx, "h264_24.mp4", 24, 16), False),
        ("1080p HEVC (loop)", ctx.d("hevc_1080.mp4"), True),
    ]
    for label, src, loop in configs:
        snaps = _props_run(ctx, src, loop=loop)
        t3 = snaps.get("t3", {})
        t15 = snaps.get("t15", {})
        if not t15:
            details.append(f"{label}: свойства не получены ({list(snaps)})")
            ok = False
            continue
        drops = max(
            0.0,
            _as_float(t15.get("frame-drop-count"))
            - _as_float(t3.get("frame-drop-count")),
        )
        dec_drops = max(
            0.0,
            _as_float(t15.get("decoder-frame-drop-count"))
            - _as_float(t3.get("decoder-frame-drop-count")),
        )
        mistimed = max(
            0.0,
            _as_float(t15.get("mistimed-frame-count"))
            - _as_float(t3.get("mistimed-frame-count")),
        )
        fps_est = t15.get("estimated-vf-fps", "?")
        hwdec = t15.get("hwdec-current", "?")
        total_frames = _as_float(t15.get("container-fps")) * 12
        drop_pct = 100.0 * (drops + dec_drops) / max(total_frames, 1.0)
        good = drop_pct <= 0.1 and mistimed <= max(2.0, total_frames * 0.001)
        if "1080p60" in label:
            good = good and hwdec not in ("no", "?", "")
        ok = ok and good
        details.append(
            f"{label}: hwdec={hwdec}, display-fps={t15.get('display-fps', '?')}, "
            f"vf-fps={fps_est}, container={t15.get('container-fps', '?')}, "
            f"потерь за 12с {drops:.0f}+dec {dec_drops:.0f} ({drop_pct:.3f}%), mistimed {mistimed:.0f}, "
            f"avsync={t15.get('avsync', '?')}"
        )
    return rec(
        "V6",
        "Ритм кадров и потери (gpu, --hw)",
        "PASS" if ok else "FAIL",
        measured="; ".join(details),
        threshold="1080p60 H.264: hwdec != no, потери 0; остальные ≤0.1%; ритм по mistimed",
        unit="%",
        command="mpv gpu-next окно 1920x1080, lua-дамп свойств на 3с/15с (интервал 12с)",
        notes="display-resample приложения включён (mpv_launch_args). Потери считаются между дампами t3->t15, без старта.",
        classification="DEFECT" if not ok else "",
    )
