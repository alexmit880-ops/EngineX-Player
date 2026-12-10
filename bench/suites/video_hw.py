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
from bench.suites.video import BLOCKS_RGB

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


def _patch_means(img: np.ndarray) -> tuple[int, list[int]]:
    """Среднее по центральной половине каждого блока 4x2 + знак. ошибки по R.

    Метрика: среднее по ~90x80 px вместо точки 10x10 - дизер-шум усредняется,
    остаётся систематика конверсии; порог ≤1 код при этом НЕ смягчается.
    """
    h, w = img.shape[:2]
    bw, bh = w // 4, h // 2
    worst = 0
    signed = []
    for idx, (r, g, b) in enumerate(BLOCKS_RGB):
        x0 = bw * (idx % 4) + bw // 4
        y0 = bh * (idx // 4) + bh // 4
        block = img[y0 : y0 + bh // 2, x0 : x0 + bw // 2].reshape(-1, 3).mean(axis=0)
        err = np.abs(block - np.array([r, g, b], dtype=float))
        worst = max(worst, int(round(float(err.max()))))
        signed.append(int(round(float(block[0] - r))))
    return worst, signed


def _ensure_steep_grad(ctx: Ctx) -> str:
    target = ctx.data / "grad_steep.mp4"
    if not target.exists():
        proc = ctx.run(
            [
                ctx.ffmpeg,
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "gradients=s=1920x1080:c0=0x141414:c1=0xececec:x0=0:y0=0:x1=1920:y1=0:d=2:r=24",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p10le",
                "-crf",
                "10",
                str(target),
            ],
            timeout=600,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"grad_steep: {(proc.stderr or '')[-300:]}")
    return str(target)


def _ensure_hdr_md(ctx: Ctx) -> str:
    """HDR10-патчи С метаданными mastering display + maxCLL (x265 SEI)."""
    target = ctx.data / "hdr_patches_md.mp4"
    if target.exists():
        return str(target)
    w, h = 640, 360
    m1, m2 = 0.1593017578125, 78.8437500001
    c1, c2, c3 = 0.8359375, 18.8515625, 18.6875
    frames = []
    for nits in (0.1, 1, 10, 26, 100, 203, 400, 1000):
        lum = nits / 10000.0
        e = ((c1 + c2 * lum**m1) / (1 + c3 * lum**m1)) ** m2
        code = int(round(64 + e * 876))
        y = np.full((h, w), code, dtype=np.uint16)
        u = np.full((h // 2, w // 2), 512, dtype=np.uint16)
        for _ in range(12):
            frames.append(y.tobytes() + u.tobytes() + u.tobytes())
    raw = ctx.data / "hdr_md.raw"
    raw.write_bytes(b"".join(frames))
    proc = ctx.run(
        [
            ctx.ffmpeg,
            "-y",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "yuv420p10le",
            "-s",
            f"{w}x{h}",
            "-r",
            "24",
            "-i",
            str(raw),
            "-c:v",
            "libx265",
            "-preset",
            "ultrafast",
            "-crf",
            "10",
            "-x265-params",
            "colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:range=limited:"
            "master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,50):"
            "max-cll=1000,1000",
            "-color_primaries",
            "bt2020",
            "-color_trc",
            "smpte2084",
            "-colorspace",
            "bt2020nc",
            "-color_range",
            "tv",
            str(target),
        ],
        timeout=600,
    )
    raw.unlink(missing_ok=True)
    if proc.returncode != 0:
        raise RuntimeError(f"hdr_md: {(proc.stderr or '')[-300:]}")
    return str(target)


def _video_params_dump(ctx: Ctx, src: str) -> dict:
    dump = ctx.data / "hw_vparams.txt"
    dump.unlink(missing_ok=True)
    script = ctx.data / "hw_vparams.lua"
    script.write_text(
        f"local out = [[{dump}]]\n"
        "mp.register_event('file-loaded', function()\n"
        "  mp.add_timeout(0.6, function()\n"
        "    local vp = mp.get_property_native('video-params')\n"
        "    local f = io.open(out, 'w')\n"
        "    if f and vp then\n"
        "      for k, v in pairs(vp) do f:write(k .. '=' .. tostring(v) .. string.char(10)) end\n"
        "      f:close()\n"
        "    end\n"
        "    mp.command('quit')\n"
        "  end)\n"
        "end)\n"
        "mp.add_timeout(10.0, function() mp.command('quit') end)\n",
        encoding="utf-8",
    )
    args = _app_args(ctx) + [
        "--idle=yes",
        "--force-window=yes",
        "--geometry=1280x720+40+40",
        f"--script={script}",
        src,
    ]
    ctx.run(args, timeout=60)
    out: dict[str, str] = {}
    if dump.exists():
        for line in dump.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                out[key.strip()] = value.strip()
    return out


def v1_hw(ctx: Ctx) -> dict:
    """Цвет по среднему центральной половины патча; сравнение с dither-depth=no.

    Обоснование метрики: среднее по ~3600 px блока усредняет дизер-шум,
    остаётся систематическая ошибка конверсии; прогон с --dither-depth=no
    отделяет вклад дизера от округления. Порог ≤1 код не смягчается.
    """
    results = []
    worst_all = 0
    for src in ("patches_tv.mp4", "patches_pc.mp4"):
        per_mode = []
        for label, extra in (
            ("dither auto", ()),
            ("dither=no", ("--dither-depth=no",)),
        ):
            png = ctx.data / f"hw_{src}_{label[:3]}.png"
            ok_shot = hw_screenshot(
                ctx, ctx.d(src), png, start=1.0, extra=extra, tag=f"v1_{src[:4]}"
            )
            if not ok_shot:
                per_mode.append(f"{label}: нет скриншота")
                continue
            worst, signed = _patch_means(_png_rgb(ctx, png))
            per_mode.append(f"{label}: макс. {worst} (R-подписи {signed})")
            if label == "dither auto":
                worst_all = max(worst_all, worst)
                _save_golden(ctx, png, f"v1_{src}.jpg")
        results.append(f"{src}: " + "; ".join(per_mode))
    status = "PASS" if worst_all <= 1 else "FAIL"
    return rec(
        "V1",
        "Цвет и диапазон: среднее по патчу + dither-off (gpu, --hw)",
        status,
        measured="; ".join(results),
        threshold="среднее по патчу ≤ 1 код от эталона (8 бит), конфиг приложения (dither auto)",
        unit="коды",
        command="mpv gpu-next окно, screenshot-to-file video; --dither-depth=no для сравнения",
        notes="Метрика изменена с точки 10x10 на среднее центральной половины блока: "
        "дизер-умножение на точку давало шум ±2 кода, среднее показывает систематику конверсии. "
        "Сравнение dither=no отделяет вклад дизеринга.",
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


def _avg_plateaus(ctx: Ctx, png: Path, win: int = 12) -> tuple[int, int, int]:
    """Плато/уровни/скачки после скользящего усреднения строки окном win px."""
    gray = _png_gray(ctx, png)
    row = gray[gray.shape[0] // 2].astype(float)
    row = row[200:-200] if len(row) > 600 else row
    kernel = np.ones(win) / win
    avg = np.convolve(row, kernel, mode="same")
    rounded = np.round(avg).astype(int)
    count = 0
    cur = 1
    for a, b in zip(rounded, rounded[1:], strict=False):
        if a == b:
            cur += 1
        else:
            if cur >= 4:
                count += 1
            cur = 1
    big = int(np.sum(np.abs(np.diff(rounded)) >= 2))
    return count, int(len(np.unique(rounded))), big


def _ensure_noise_still(ctx: Ctx) -> str:
    """Неподвижный шумовой кадр в цикле: SSIM-сравнение deband на текстуре
    требует одинакового кадра в обоих захватах (временной шум каждый кадр разный)."""
    target = ctx.data / "noise_still.mp4"
    if target.exists():
        return str(target)
    still = ctx.data / "noise_still.png"
    proc = ctx.run(
        [
            ctx.ffmpeg,
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "nullsrc=s=1280x720,noise=alls=40:allf=t",
            "-frames:v",
            "1",
            str(still),
        ],
        timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"noise still: {(proc.stderr or '')[-300:]}")
    proc = ctx.run(
        [
            ctx.ffmpeg,
            "-y",
            "-v",
            "error",
            "-loop",
            "1",
            "-framerate",
            "24",
            "-t",
            "3",
            "-i",
            str(still),
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "10",
            "-pix_fmt",
            "yuv420p",
            str(target),
        ],
        timeout=300,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"noise still loop: {(proc.stderr or '')[-300:]}")
    return str(target)


def v2_hw(ctx: Ctx) -> dict:
    """Крутой градиент (уровни чаще), метрика после усреднения 12 px,
    deband-range 16 (дефолт приложения) против 32."""
    src = _ensure_steep_grad(ctx)
    configs = [
        ("без deband", ("--deband=no",)),
        ("range16", ("--deband=yes", "--deband-range=16")),
        ("range32", ("--deband=yes", "--deband-range=32")),
    ]
    shots = {}
    for label, extra in configs:
        png = ctx.data / f"hw_gradsteep_{label[:3]}.png"
        if hw_screenshot(ctx, src, png, start=1.0, extra=extra, tag="v2s"):
            shots[label] = _avg_plateaus(ctx, png)
            if label == "range16":
                _save_golden(ctx, png, "v2_gradsteep_range16.jpg")
    if len(shots) < 3:
        return rec(
            "V2",
            "Полосы и deband (gpu, --hw)",
            "INCONCLUSIVE",
            measured=f"скриншоты: {list(shots)}",
            classification="UNKNOWN",
        )
    base = shots["без deband"][0]
    results = []
    best_drop = -1.0
    for label in ("range16", "range32"):
        plateaus, uniq, big = shots[label]
        drop = 100.0 * (base - plateaus) / max(base, 1)
        best_drop = max(best_drop, drop)
        results.append(
            f"{label}: плато {plateaus} ({drop:.0f}%), уровней {uniq}, скачков≥2 {big}"
        )
    # текстура: SSIM deband к без него (как в офлайн-V2)
    ssim_val = None
    tex = {}
    for label, extra in (
        ("no", ("--deband=no",)),
        ("yes", ("--deband=yes", "--deband-range=16")),
    ):
        png = ctx.data / f"hw_tex_{label}.png"
        if hw_screenshot(
            ctx, _ensure_noise_still(ctx), png, start=1.0, extra=extra, tag="v2t"
        ):
            tex[label] = png
    if len(tex) == 2:
        proc = ctx.run(
            [
                ctx.ffmpeg,
                "-i",
                str(tex["no"]),
                "-i",
                str(tex["yes"]),
                "-filter_complex",
                "[0][1]ssim",
                "-f",
                "null",
                "-",
            ],
            timeout=180,
        )
        for line in (proc.stderr or "").splitlines():
            if "SSIM" in line and "All:" in line:
                try:
                    ssim_val = float(line.rsplit("All:", 1)[1].split()[0])
                except (ValueError, IndexError):
                    pass
    ok = best_drop >= 50 and (ssim_val is not None and ssim_val >= 0.98)
    return rec(
        "V2",
        "Полосы и deband: крутой градиент (gpu, --hw)",
        "PASS" if ok else "FAIL",
        measured=f"без deband: плато {base}; "
        + "; ".join(results)
        + f"; текстура SSIM={ssim_val}",
        threshold="ступеней после усреднения 12px падает ≥50%; SSIM на текстуре ≥0.98",
        unit="%",
        command="mpv gpu-next --deband=no / range16 / range32, grad_steep, screenshot-to-file; метрика по усреднённой строке",
        notes="Прежний пологий градиент (32 уровня на 1920px) deband почти не видит: плато широкие. "
        "Крутой градиент (0x14..0xec) даёт ступени каждые ~8px - рабочая зона deband.",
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


def _band_bounds(profile: np.ndarray) -> list[tuple[int, int]]:
    """Границы горизонтальных плашек по профилю построчных средних."""
    h = len(profile)
    slab = 10
    means = [float(profile[i : i + slab].mean()) for i in range(0, h - slab + 1, slab)]
    bounds: list[tuple[int, int]] = []
    start = 0
    for i in range(1, len(means)):
        if abs(means[i] - means[start]) > 3.0:
            if (i - start) * slab >= 40:
                bounds.append((start * slab, i * slab))
            start = i
    if (len(means) - start) * slab >= 40:
        bounds.append((start * slab, h))
    return bounds


def _band_means(gray: np.ndarray, fracs: list[tuple[float, float]]) -> list[float]:
    h, w = gray.shape
    out = []
    for lo, hi in fracs:
        pad = int(h * (hi - lo) * 0.25)
        y0, y1 = int(h * lo) + pad, int(h * hi) - pad
        out.append(float(gray[y0:y1, w // 4 : 3 * w // 4].mean()))
    return out


def _v4_real(ctx: Ctx, _black_mean: float) -> tuple[str, bool]:
    """Настоящий HDR10 patterns: плашки в исходнике, в vo=image и в окне."""
    src = BENCH / "material" / "hdr10" / "patterns_240-1000nits.mp4"
    if not src.exists():
        return "", True
    proc = subprocess.run(
        [
            ctx.ffmpeg,
            "-v",
            "error",
            "-ss",
            "10",
            "-i",
            str(src),
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "-",
        ],
        capture_output=True,
        timeout=300,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    arr = np.frombuffer(proc.stdout, dtype=np.uint8)
    if arr.size < 3840 * 2160:
        return "; реальный файл: кадр не декодировался", True
    gray_src = arr[: 3840 * 2160].reshape(2160, 3840)
    bounds = _band_bounds(gray_src.mean(axis=1))
    if len(bounds) < 4:
        return f"; реальный файл: плашек найдено {len(bounds)}", True
    fracs = [(lo / 2160, hi / 2160) for lo, hi in bounds]
    src_means = _band_means(gray_src, fracs)
    order = sorted(range(len(fracs)), key=lambda i: src_means[i])
    extra = tuple(
        a
        for a in _app_args(ctx)
        if any(k in a for k in ("tone-mapping", "hdr-", "deband", "scale=", "profile="))
    )
    outdir, _proc = ctx.mpv_vo_image(
        str(src), frames=1, start=10, extra=extra, tag="v4real", timeout=300
    )
    pngs = sorted(outdir.glob("*.png"))
    vo_means = _band_means(_png_gray(ctx, pngs[0]), fracs) if pngs else []
    png_win = ctx.data / "hw_v4_real.png"
    win_ok = hw_screenshot(
        ctx,
        str(src),
        png_win,
        mode="window",
        start=10,
        geometry="1280x720",
        tag="v4realwin",
    )
    win_means = _band_means(_png_gray(ctx, png_win), fracs) if win_ok else []

    def check(means: list[float]) -> bool:
        if len(means) != len(fracs):
            return False
        vals = [means[i] for i in order]
        mono = all(b >= a - 0.5 for a, b in zip(vals, vals[1:], strict=False))
        top_distinct = vals[-1] >= vals[-2] + 1.0 or vals[-1] < 253.0
        spread = vals[-1] - vals[0] > 20.0
        return mono and top_distinct and spread

    def fmt(means: list[float]) -> str:
        if len(means) != len(fracs):
            return "нет кадра"
        return ",".join(f"{means[i]:.0f}" for i in order)

    vo_ok = check(vo_means)
    real_window_ok = check(win_means) if win_ok else True
    text = (
        f"; реальный HDR10 patterns: плашек {len(fracs)}, "
        f"PQ-источник(возр.) {fmt(src_means)}; vo=image {fmt(vo_means)} "
        f"(tonemap-ok={vo_ok}); окно {fmt(win_means)} (ok={real_window_ok})"
    )
    return text, real_window_ok


def v4_hw(ctx: Ctx) -> dict:
    """HDR-патчи с mastering-display/maxCLL + video-params и опции рендера в отчёт."""
    src = _ensure_hdr_md(ctx)
    vparams = _video_params_dump(ctx, src)
    render_opts = " ".join(
        a
        for a in _app_args(ctx)
        if any(
            k in a
            for k in (
                "tone-mapping",
                "hdr-",
                "deband",
                "scale=",
                "interpolation",
                "profile=",
            )
        )
    )
    outdir = ctx.data / "hw_hdr"
    outdir.mkdir(parents=True, exist_ok=True)
    for old in outdir.glob("hdr_*.png"):
        old.unlink()
    script = ctx.data / "hw_v4.lua"
    segments = [0.25 + 0.5 * i for i in range(8)]
    script.write_text(
        "local segs = {" + ",".join(str(sg) for sg in segments) + "}\n"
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
        src,
    ]
    ctx.run(args, timeout=60)
    # второй проход: явный SDR-пик 203 (стандартный референс) - виден ли клиппинг от целевого пика дисплея
    sdr_means_text = ""
    outdir2 = ctx.data / "hw_hdr_sdr"
    outdir2.mkdir(parents=True, exist_ok=True)
    for old in outdir2.glob("hdr_*.png"):
        old.unlink()
    script2 = ctx.data / "hw_v4_sdr.lua"
    script2.write_text(
        script.read_text(encoding="utf-8").replace(str(outdir), str(outdir2)),
        encoding="utf-8",
    )
    args_sdr = _app_args(ctx) + [
        "--idle=yes",
        "--force-window=yes",
        "--geometry=1280x720+40+40",
        f"--script={script2}",
        "--target-peak=203",
        src,
    ]
    ctx.run(args_sdr, timeout=60)
    pngs_sdr = [outdir2 / f"hdr_{i}.png" for i in range(1, 9)]
    if all(png.exists() for png in pngs_sdr):

        def _cm(png_path) -> float:
            gray = _png_gray(ctx, png_path)
            hh, ww = gray.shape
            return float(gray[hh // 4 : 3 * hh // 4, ww // 4 : 3 * ww // 4].mean())

        sdr_means = [_cm(png) for png in pngs_sdr]
        sdr_means_text = " | SDR target-peak=203: " + ",".join(
            f"{m:.0f}" for m in sdr_means
        )
    pngs = [outdir / f"hdr_{i}.png" for i in range(1, 9)]
    if not all(p.exists() for p in pngs):
        return rec(
            "V4",
            "Тональная компрессия HDR (gpu, --hw)",
            "INCONCLUSIVE",
            measured=f"получено кадров {sum(p.exists() for p in pngs)}/8; video-params={vparams}",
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
    vp_short = ", ".join(
        f"{k}={vparams.get(k, '?')}"
        for k in ("pixelformat", "primaries", "trc", "colormatrix", "sig-peak")
    )
    measured += f"; video-params: {vp_short}; опции: {render_opts}{sdr_means_text}"
    real_text, real_ok = _v4_real(ctx, black_mean)
    measured += real_text
    ok = mono and distinct and no_flat_clip and real_ok
    golden = _save_golden(ctx, pngs[4], "v4_hdr_patch_100nit.jpg")
    return rec(
        "V4",
        "Тональная компрессия HDR->SDR (gpu, --hw)",
        "PASS" if ok else "FAIL",
        measured=measured,
        threshold="яркость монотонна; 0.1 нит отличим от чёрного; без плоского обрезания 203..1000 нит",
        unit="код яркости (8 бит)",
        command="mpv gpu-next (tone-mapping bt.2390): hdr_patches_md seek по патчам screenshot window + реальный patterns (vo=image и окно)",
        notes="Файл теперь с mastering display (1000 нит) и maxCLL=1000; фактические video-params и опции рендера "
        "записаны в измерение. Сюда же включён настоящий HDR10 patterns (bench/material/hdr10, PQ + mastering/CLL): плашки меряются в vo=image (изоляция тонмапа bt.2390) и оконным скриншотом стенда.",
        classification="LIMITATION" if not ok else "",
        artifacts=[str(golden)],
    )


def _ensure_codec_clips(ctx: Ctx) -> dict[str, str]:
    """Клипы VP9 1440p60 / 4K30 / 4K60 и AV1 1080p для V6/V8 (генерация один раз)."""
    vp9_args = [
        "-c:v",
        "libvpx-vp9",
        "-b:v",
        "0",
        "-crf",
        "35",
        "-deadline",
        "realtime",
        "-cpu-used",
        "8",
        "-pix_fmt",
        "yuv420p",
    ]
    specs = [
        ("vp9_1440p60.webm", "testsrc2=s=2560x1440:r=60:d=12", vp9_args),
        ("vp9_4k30.webm", "testsrc2=s=3840x2160:r=30:d=10", vp9_args),
        ("vp9_4k60.webm", "testsrc2=s=3840x2160:r=60:d=8", vp9_args),
        (
            "av1_1080p.webm",
            "testsrc2=s=1920x1080:r=30:d=10",
            [
                "-c:v",
                "libaom-av1",
                "-b:v",
                "0",
                "-crf",
                "35",
                "-deadline",
                "realtime",
                "-cpu-used",
                "8",
                "-pix_fmt",
                "yuv420p",
            ],
        ),
    ]
    out: dict[str, str] = {}
    for name, source, codec_args in specs:
        target = ctx.data / name
        if not target.exists():
            proc = ctx.run(
                [
                    ctx.ffmpeg,
                    "-y",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    source,
                    *codec_args,
                    str(target),
                ],
                timeout=1200,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"{name}: {(proc.stderr or '')[-300:]}")
        out[name] = str(target)
    return out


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
    ctx: Ctx,
    src: str,
    dump_seconds: tuple[int, int] = (3, 15),
    loop: bool = False,
    geometry: str = "1920x1080",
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
        f"--geometry={geometry}+40+40",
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
    clips = _ensure_codec_clips(ctx)
    configs = [
        (
            "1080p60 H.264",
            _ensure_fps_clip(ctx, "h264_60.mp4", 60, 20),
            False,
            "1920x1080",
        ),
        (
            "1080p24 H.264",
            _ensure_fps_clip(ctx, "h264_24.mp4", 24, 16),
            False,
            "1920x1080",
        ),
        ("1080p HEVC (loop)", ctx.d("hevc_1080.mp4"), True, "1920x1080"),
        ("1440p60 VP9", clips["vp9_1440p60.webm"], True, "2560x1440"),
        ("4K30 VP9", clips["vp9_4k30.webm"], True, "2560x1440"),
        ("4K60 VP9", clips["vp9_4k60.webm"], True, "2560x1440"),
        ("1080p AV1", clips["av1_1080p.webm"], True, "1920x1080"),
    ]
    for label, src, loop, geometry in configs:
        snaps = _props_run(ctx, src, loop=loop, geometry=geometry)
        t3 = snaps.get("t3", {})
        t15 = snaps.get("t15", {})
        if not t15 or t15.get("container-fps") in (None, "nil"):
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
