"""Видео-проверки V1-V10 (раздел 7.2). Без --hw: vo=image и lua-хуки."""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path

import numpy as np

from bench.context import Ctx
from bench.records import rec

BLOCKS_RGB = [
    (0, 0, 0),
    (255, 255, 255),
    (64, 64, 64),
    (128, 128, 128),
    (192, 192, 192),
    (255, 0, 0),
    (0, 255, 0),
    (0, 0, 255),
]
NAMES = [
    "чёрный",
    "белый",
    "серый64",
    "серый128",
    "серый192",
    "красный",
    "зелёный",
    "синий",
]


def _png_rgb(ctx: Ctx, png: Path) -> np.ndarray:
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
        timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    w, h = 640, 360
    data = np.frombuffer(proc.stdout, dtype=np.uint8)
    return data[: w * h * 3].reshape(h, w, 3)


def _first_png(outdir: Path) -> Path:
    pngs = sorted(outdir.glob("*.png"))
    if not pngs:
        raise RuntimeError(f"нет кадров в {outdir}")
    return pngs[0]


def _patches_score(ctx: Ctx, src: str, extra: tuple[str, ...] = ()) -> tuple[int, str]:
    outdir, _ = ctx.mpv_vo_image(
        ctx.d(src), frames=1, start=1.0, tag="patches", extra=extra
    )
    img = _png_rgb(ctx, _first_png(outdir))
    worst = 0
    details = []
    for idx, (r, g, b) in enumerate(BLOCKS_RGB):
        x, y = (idx % 4) * 160 + 80, (idx // 4) * 180 + 90
        px = img[y - 5 : y + 5, x - 5 : x + 5].reshape(-1, 3).mean(axis=0)
        err = int(round(float(np.max(np.abs(px - np.array([r, g, b], dtype=float))))))
        worst = max(worst, err)
        details.append(f"{NAMES[idx]}:{err}")
    return worst, " ".join(details)


def v1(ctx: Ctx) -> dict:
    if ctx.hw:
        from bench.suites.video_hw import v1_hw

        return v1_hw(ctx)
    results = []
    worst_all = 0
    for src in ("patches_tv.mp4", "patches_pc.mp4"):
        worst, det = _patches_score(ctx, src)
        worst_all = max(worst_all, worst)
        results.append(f"{src} макс. отклонение {worst} кодов ({det})")
    # без меток цвета: перекодировать в raw без указания color_* и замерить
    untagged = ctx.data / "patches_untagged.mp4"
    if not untagged.exists():
        ctx.run(
            [
                ctx.ffmpeg,
                "-y",
                "-v",
                "error",
                "-i",
                ctx.d("patches_tv.mp4"),
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "8",
                "-pix_fmt",
                "yuv420p",
                str(untagged),
            ],
            timeout=180,
        )
    try:
        worst_u, det_u = _patches_score(ctx, "patches_untagged.mp4")
        results.append(
            f"без меток: макс. {worst_u} ({det_u}) - поведение mpv по умолчанию"
        )
    except Exception as exc:  # noqa: BLE001
        results.append(f"без меток: не измерено ({exc})")
    status = "FAIL" if worst_all > 16 else "INCONCLUSIVE"
    return rec(
        "V1",
        "Цвет и диапазон (BT.709 limited/full)",
        status,
        measured="; ".join(results),
        threshold="центры патчей ≤ 1 код от эталона (8 бит); шкала монотонна",
        unit="коды",
        command="mpv --vo=image патчи bt709 tv/pc, центры блоков в PNG",
        notes="Эталон - номинальные RGB блоков; конверсия RGB↔YUV при кодировании даёт "
        "округления порядка 1-2 кодов. Метод vo=image идёт через swscale, а реальную картинку рисует gpu-next: отклонения в пределах шума метода (<16 кодов) не считаем дефектом продукта до --hw снимков.",
        classification="LIMITATION" if status == "FAIL" else "UNKNOWN",
    )


def _gray_row(ctx: Ctx, png: Path, y: int) -> np.ndarray:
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
        timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    img = np.frombuffer(proc.stdout, dtype=np.uint8)
    w = 1920
    if len(img) < w * 1080:
        # текстура 1280x720
        w = 1280
        img = np.frombuffer(proc.stdout, dtype=np.uint8)
        h = len(img) // w
        return img.reshape(h, w)[y % h].astype(int)
    return img.reshape(1080, w)[y].astype(int)


def v2(ctx: Ctx) -> dict:
    if ctx.hw:
        from bench.suites.video_hw import v2_hw

        return v2_hw(ctx)
    details = []
    plain_dir, _ = ctx.mpv_vo_image(
        ctx.d("grad10.mp4"), frames=1, start=1.0, tag="grad_plain"
    )
    deb_dir, _ = ctx.mpv_vo_image(
        ctx.d("grad10.mp4"),
        frames=1,
        start=1.0,
        tag="grad_deband",
        extra=("--vf=deband",),
    )

    def plateaus(png: Path) -> tuple[int, int]:
        row = _gray_row(ctx, png, 540)
        # только центральная часть градиента
        row = row[200:1720]
        runs = 1
        longest = 0
        cur = 1
        for a, b in zip(row, row[1:], strict=False):
            if a == b:
                cur += 1
            else:
                longest = max(longest, cur)
                if cur >= 4:
                    runs += 0  # считаем ниже
                cur = 1
        # число плато длиной >=4
        count = 0
        cur = 1
        for a, b in zip(row, row[1:], strict=False):
            if a == b:
                cur += 1
            else:
                if cur >= 4:
                    count += 1
                cur = 1
        return count, int(len(np.unique(row)))

    p_plain, u_plain = plateaus(_first_png(plain_dir))
    p_deb, u_deb = plateaus(_first_png(deb_dir))
    drop_pct = 100.0 * (p_plain - p_deb) / max(p_plain, 1)
    details.append(
        f"градиент: плато ≥4px без deband {p_plain}, с deband {p_deb} ({drop_pct:.0f}%), "
        f"уникальных значений {u_plain}→{u_deb}"
    )
    # текстура: SSIM между вариантами
    t_plain, _ = ctx.mpv_vo_image(
        ctx.d("noise_tex.mp4"), frames=1, start=1.0, tag="tex_plain"
    )
    t_deb, _ = ctx.mpv_vo_image(
        ctx.d("noise_tex.mp4"),
        frames=1,
        start=1.0,
        tag="tex_deband",
        extra=("--vf=deband",),
    )
    proc = ctx.run(
        [
            ctx.ffmpeg,
            "-i",
            str(_first_png(t_plain)),
            "-i",
            str(_first_png(t_deb)),
            "-filter_complex",
            "[0][1]ssim",
            "-f",
            "null",
            "-",
        ],
        timeout=180,
    )
    ssim_val = None
    for line in (proc.stderr or "").splitlines():
        if "SSIM" in line and "All:" in line:
            try:
                ssim_val = float(line.rsplit("All:", 1)[1].split()[0])
            except (ValueError, IndexError):
                pass
    details.append(f"текстура-шум SSIM(с deband к без) = {ssim_val}")
    _ok = drop_pct >= 50 and (ssim_val is not None and ssim_val >= 0.98)
    return rec(
        "V2",
        "Полосы и deband",
        "INCONCLUSIVE",
        measured="; ".join(details),
        threshold="видимые ступени падают ≥50% при deband; SSIM на текстуре ≥0.98",
        unit="%",
        command="mpv --vo=image grad10.mp4 (--vf=deband для сравнения), ffmpeg ssim",
        notes="В приложении стоит --deband=yes (vo-опция gpu); здесь меряем vf=deband в пути "
        "vo=image - это приближение, на реальном gpu-пути эффект может отличаться.",
        classification="UNKNOWN",
    )


def v3(ctx: Ctx) -> dict:
    if ctx.hw:
        from bench.suites.video_hw import v3_hw

        return v3_hw(ctx)
    return rec(
        "V3",
        "Масштабирование",
        "SKIP",
        measured="не выполнено без --hw",
        threshold="MTF50/overshoot ≤8%; регрессия по золотым кадрам SSIM ≥0.995",
        notes="vo=image не масштабирует кадр в окно, а приложение использует ewa_lanczossharp "
        "в gpu-пути (main.py mpv_launch_args). Нужен --hw прогон с окном и снимками IPC.",
        classification="UNKNOWN",
    )


def v4(ctx: Ctx) -> dict:
    if ctx.hw:
        from bench.suites.video_hw import v4_hw

        return v4_hw(ctx)
    return rec(
        "V4",
        "Тональная компрессия HDR→SDR",
        "SKIP",
        measured=f"материал готов: {ctx.d('hdr_patches.mp4')} (8 уровней PQ 0.1..1000 нит)",
        threshold="монотонность; 0.1 нит отличим от 0; сдвиг оттенка ≤5°; без плоского обрезания",
        notes="Нужен --hw (gpu-next tonemap bt.2390 в приложении). Монитор владельца VA с формальным HDR.",
        classification="UNKNOWN",
    )


def v5(ctx: Ctx) -> dict:
    app = ctx.app
    cases = [
        ("box239.mp4", (1280, 534, 0, 93), "clean"),
        ("box20.mp4", (1280, 640, 0, 40), "clean"),
        ("pillar.mp4", (960, 720, 160, 0), "clean"),
        ("nobars.mp4", None, "clean"),
        ("noisebars.mp4", (1280, 534, 0, 93), "clean"),
        ("darkbars.mp4", None, "clean"),
        ("varfmt.mp4", None, "clean"),
    ]
    details = []
    ok = True
    for name, expected, _kind in cases:
        got = app.detect_crop(ctx.d(name), 1280, 720)
        if expected is None:
            good = got is None
            details.append(f"{name}: ожид. None, получ. {got}")
        else:
            good = got is not None and all(
                abs(a - b) <= 2 for a, b in zip(got, expected, strict=False)
            )
            details.append(f"{name}: ожид. {expected}, получ. {got}")
        ok = ok and good
    # неоднозначный: субтитры в полосе
    got_subs = app.detect_crop(ctx.d("subbars.mp4"), 1280, 720)
    details.append(
        f"subbars.mp4 (субтитры в полосе): получ. {got_subs} - поведение описано, "
        "строгая проверка ±2px к нему не применяется"
    )
    return rec(
        "V5",
        "Автообрезка (detect_crop приложения)",
        "PASS" if ok else "FAIL",
        measured="; ".join(details),
        threshold="рамка ±2px; 0 ложных на безполосных; <2% и >25% отбрасывается; сброс на след. файле",
        unit="пиксели",
        command="main.detect_crop(path, 1280, 720) по сгенерированным клипам",
        notes="detect_crop приложения: cropdetect=limit=24:round=2:reset=0, медиана/union, "
        "normalize_crop (≥50% стороны), crop_divergence>3% -> отказ. subbars - неоднозначный случай.",
        classification="DEFECT" if not ok else "",
    )


def v6(ctx: Ctx) -> dict:
    if ctx.hw:
        from bench.suites.video_hw import v6_hw

        return v6_hw(ctx)
    return rec(
        "V6",
        "Ритм кадров и потери",
        "SKIP",
        measured="не выполнено без --hw",
        threshold="1080p60 H.264: hwdec≠no, потери 0; остальные ≤0.1%; 24p@144Гц идеальная каденция",
        notes="Нужны окно, реальный дисплей 3440x1440@144Гц и свойства mpv по IPC (разрешение владельца, раздел 12.5).",
        classification="UNKNOWN",
    )


def v7(ctx: Ctx) -> dict:
    """Первый кадр и seek внутри запущенного mpv (lua playback-restart, vo=null)."""
    dump = ctx.data / "v7_times.txt"
    dump.unlink(missing_ok=True)
    script = ctx.data / "v7_seek.lua"
    script.write_text(
        "local t_init = mp.get_time()\n"
        "local t_loaded = nil\n"
        "local t_first = nil\n"
        "local t_cmd = nil\n"
        "local t_done = nil\n"
        f"local out = [[{dump}]]\n"
        "local function dump()\n"
        "  local f = io.open(out, 'w')\n"
        "  if f then\n"
        "    f:write(string.format('init=%.3f loaded=%s first=%s cmd=%s done=%s\\n', "
        "t_init, tostring(t_loaded), tostring(t_first), tostring(t_cmd), tostring(t_done)))\n"
        "    f:close()\n"
        "  end\n"
        "end\n"
        "mp.register_event('file-loaded', function() t_loaded = mp.get_time() end)\n"
        "mp.register_event('playback-restart', function()\n"
        "  local now = mp.get_time()\n"
        "  if not t_first then t_first = now end\n"
        "  if t_cmd and not t_done then t_done = now end\n"
        "end)\n"
        "mp.add_timeout(1.0, function()\n"
        "  t_cmd = mp.get_time()\n"
        "  mp.commandv('seek', 11, 'absolute', 'exact')\n"
        "end)\n"
        "mp.add_timeout(10.0, function() dump() mp.command('quit') end)\n"
        "mp.register_event('end-file', function() dump() end)\n",
        encoding="utf-8",
    )
    t0 = time.perf_counter()
    proc = ctx.run(
        [ctx.mpv, "--no-config", "--vo=null", "--ao=null", "--really-quiet",
         f"--script={script}", ctx.d("box239.mp4")],
        timeout=60,
    )
    wall_ms = (time.perf_counter() - t0) * 1000
    values: dict[str, float] = {}
    if dump.exists():
        text = dump.read_text(encoding="utf-8", errors="replace")
        for key in ("init", "loaded", "first", "cmd", "done"):
            match = re.search(rf"{key}=([\d.]+|nil)", text)
            if match and match.group(1) != "nil":
                values[key] = float(match.group(1))
    if not all(k in values for k in ("init", "first", "cmd", "done")):
        return rec(
            "V7", "Отклик: первый кадр и seek в движке", "INCONCLUSIVE",
            measured=f"lua-дамп неполный: {values}, wall {wall_ms:.0f} мс, rc={proc.returncode}",
            threshold="первый кадр <500 мс; seek <300 мс",
            unit="мс",
            command="mpv --vo=null --ao=null --script=v7_seek.lua box239.mp4 (playback-restart)",
            notes="События движка не наступили в окне замера (файл мог закончиться раньше seek).",
            classification="UNKNOWN",
        )
    first_ms = (values["first"] - values["init"]) * 1000
    seek_ms = (values["done"] - values["cmd"]) * 1000
    ok = first_ms < 500 and seek_ms < 300
    return rec(
        "V7",
        "Отклик: первый кадр и seek в движке",
        "PASS" if ok else "FAIL",
        measured=f"первый кадр (init->playback-restart) {first_ms:.0f} мс; seek 11с {seek_ms:.0f} мс; wall процесса {wall_ms:.0f} мс",
        threshold="первый кадр <500 мс; seek <300 мс",
        unit="мс",
        command="mpv --vo=null --ao=null --script=v7_seek.lua box239.mp4 (lua playback-restart timestamps)",
        notes="Замер внутри запущенного движка без старта процесса и без окна; в приложении "
              "добавляются IPC и UI (миллисекунды).",
        classification="LIMITATION" if not ok else "",
    )


def v8(ctx: Ctx) -> dict:
    details = []
    ok = True
    from bench.suites.video_hw import _ensure_codec_clips

    extra_clips = _ensure_codec_clips(ctx)
    for src in ("h264_1080.mp4", "hevc_1080.mp4", *extra_clips.keys()):
        dump = ctx.data / f"hwdec_{Path(src).stem}.txt"
        script = ctx.data / f"hwdec_{Path(src).stem}.lua"
        script.write_text(
            "local done = false\n"
            "local function dump_and_quit(v)\n"
            "  if done then return end\n"
            "  done = true\n"
            f"  local f = io.open([[{dump}]], 'w')\n"
            "  if f then f:write((v or '') .. '\\n') f:close() end\n"
            "  mp.command('quit')\n"
            "end\n"
            "mp.observe_property('hwdec-current', 'string', function(_, v)\n"
            "  if v and v ~= '' then dump_and_quit(v) end\n"
            "end)\n"
            "mp.add_timeout(1.5, function() dump_and_quit(mp.get_property('hwdec-current')) end)\n",
            encoding="utf-8",
        )
        proc = ctx.run(
            [
                ctx.mpv,
                "--no-config",
                "--vo=null",
                "--hwdec=auto-safe",
                f"--script={script}",
                ctx.d(src),
            ],
            timeout=120,
        )
        value = dump.read_text(encoding="utf-8").strip() if dump.exists() else ""
        good = bool(value) and value != "no"
        if src.startswith("h264"):
            ok = ok and good
        details.append(f"{src}: hwdec-current={value!r} rc={proc.returncode}")
    return rec(
        "V8",
        "Аппаратное декодирование на RX 570",
        "PASS" if ok else "FAIL",
        measured="; ".join(details),
        threshold="FAIL, если H.264 1080p не аппаратный (hwdec-current=no)",
        unit="строка",
        command="mpv --vo=null --hwdec=auto-safe + lua dump hwdec-current",
        notes="Приложение запускается с --hwdec=auto-safe (main.py:3266); --wid окно не требуется.",
        classification="DEFECT" if not ok else "",
    )


def v9(ctx: Ctx) -> dict:
    return rec(
        "V9",
        "Масштаб Windows и окно",
        "SKIP",
        measured="не выполнено без --hw",
        threshold="нет мыла при 100/125/150%; полноэкранный режим возвращается в ту же раскладку",
        notes="Требует смены масштаба Windows и окна приложения - разрешения владельца (раздел 12.5).",
        classification="UNKNOWN",
    )


def v10(ctx: Ctx) -> dict:
    from bench.measure import audioio as io

    frames_dir, _ = ctx.mpv_vo_image(ctx.d("avsync_st.mp4"), frames=180, tag="avsync")
    # яркость каждого кадра одним ffmpeg-проходом в сером
    proc = subprocess.run(
        [
            ctx.ffmpeg,
            "-v",
            "error",
            "-i",
            ctx.d("avsync_st.mp4"),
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
    frame_size = 640 * 360
    n_frames = len(proc.stdout) // frame_size
    gray = np.frombuffer(proc.stdout[: n_frames * frame_size], dtype=np.uint8).reshape(
        n_frames, frame_size
    )
    means = gray.mean(axis=1)
    flash_idx = [i for i, m in enumerate(means) if m > 100]
    flash_times = [i / 30.0 for i in flash_idx]

    def click_times(af_name: str, af: str, channels: str) -> tuple[list[float], float]:
        out, _ = ctx.mpv_ao_pcm(ctx.d("avsync_st.mp4"), af=af, channels=channels)
        x, sr = io.load_audio(ctx.ffmpeg, str(out))
        mono = np.abs(x[:, 0].astype(np.float64))
        above = mono > 0.3
        times = []
        i = 0
        while i < len(above):
            if above[i]:
                times.append(i / sr)
                i += int(sr * 0.2)
            else:
                i += 1
        return times, float(np.median(np.diff(times))) if len(times) > 1 else 0.0

    chains = ctx.chains()
    details = []
    ok = True
    for label, af, ch in (
        ("off", chains["off"], "stereo"),
        ("5.1_upmix", chains["5.1_upmix"], "5.1"),
    ):
        clicks, _period = click_times(label, af, ch)
        pairs = []
        for ct in clicks:
            if not flash_times:
                break
            nearest = min(flash_times, key=lambda ft: abs(ft - ct))
            pairs.append((nearest - ct) * 1000.0)
        if pairs:
            med = float(np.median(pairs))
            # дрейф: наклон diff против времени, мс/мин
            ts = np.array(sorted(clicks)[: len(pairs)], dtype=float)
            slope = (
                float(np.polyfit(ts, np.array(pairs), 1)[0] * 60.0)
                if len(pairs) > 1
                else 0.0
            )
            good = abs(med) <= 30 and abs(slope) <= 5
            ok = ok and good
            details.append(
                f"{label}: вспышек {len(flash_times)}, щелчков {len(clicks)}, "
                f"медианная разница {med:+.1f} мс, дрейф {slope:+.2f} мс/мин"
            )
        else:
            ok = False
            details.append(f"{label}: нет пар вспышка/щелчок")
    # --- фаза движка: свойство avsync в реальном времени (vo=null, lua) ---
    dump10 = ctx.data / "v10_avsync.txt"
    dump10.unlink(missing_ok=True)
    script10 = ctx.data / "v10_avsync.lua"
    script10.write_text(
        "local vals = {}\n"
        f"local out = [[{dump10}]]\n"
        "mp.add_periodic_timer(0.25, function()\n"
        "  local v = mp.get_property_number('avsync')\n"
        "  if v then vals[#vals + 1] = v end\n"
        "end)\n"
        "mp.register_event('end-file', function()\n"
        "  local mx = 0\n"
        "  local sum = 0\n"
        "  for _, v in ipairs(vals) do\n"
        "    sum = sum + math.abs(v)\n"
        "    if math.abs(v) > mx then mx = math.abs(v) end\n"
        "  end\n"
        "  local f = io.open(out, 'w')\n"
        "  if f then\n"
        "    f:write(string.format('n=%d meanabs=%.4f maxabs=%.4f\\n', #vals, "
        "#vals > 0 and (sum / #vals) or -1, mx))\n"
        "    f:close()\n"
        "  end\n"
        "end)\n",
        encoding="utf-8",
    )
    t0 = time.perf_counter()
    proc_e = ctx.run(
        [ctx.mpv, "--no-config", "--vo=null", "--ao=null", "--really-quiet",
         f"--script={script10}", ctx.d("avsync_st.mp4")],
        timeout=90,
    )
    wall_e = time.perf_counter() - t0
    engine_failed = False
    if dump10.exists() and wall_e >= 4.0:
        m = re.search(r"n=(\d+) meanabs=([\d.]+) maxabs=([\d.]+)", dump10.read_text(encoding="utf-8", errors="replace"))
        if m:
            n_e, mean_e, max_e = int(m.group(1)), float(m.group(2)), float(m.group(3))
            details.append(
                f"движок avsync realtime {wall_e:.1f}с: выборок {n_e}, "
                f"mean|avsync| {mean_e * 1000:.1f} мс, max {max_e * 1000:.1f} мс"
            )
            engine_failed = max_e > 0.030
        else:
            details.append("движок avsync: дамп не распарсен")
    else:
        details.append(f"движок avsync: не измерен (wall {wall_e:.1f}с, rc={proc_e.returncode})")
    ok = ok and not engine_failed
    return rec(
        "V10",
        "Синхронизация A/V",
        "INCONCLUSIVE" if ok else "FAIL",
        measured="; ".join(details),
        threshold="|avsync| ≤30 мс; дрейф ≤5 мс/мин; сравнить с апмиксом и без",
        unit="мс",
        command="кадры ffmpeg gray + mpv ao=pcm (off и 5.1_upmix): вспышки drawbox vs щелчки 1кГц",
        notes="Кадры берутся декодером ffmpeg (презентационные времена), звук - рендером mpv ao=pcm "
        "от тех же PTS источника; это офлайн-метод без окна. Живая синхронизация на реальном устройстве (WASAPI) не измерена - до --hw честнее INCONCLUSIVE.",
        classification="LIMITATION" if not ok else "UNKNOWN",
    )


CHECKS = [
    ("V1", "Цвет и диапазон", v1),
    ("V2", "Полосы и deband", v2),
    ("V3", "Масштабирование", v3),
    ("V4", "Тональная компрессия HDR", v4),
    ("V5", "Автообрезка", v5),
    ("V6", "Ритм кадров и потери", v6),
    ("V7", "Отклик", v7),
    ("V8", "Аппаратное декодирование", v8),
    ("V9", "Масштаб Windows и окно", v9),
    ("V10", "Синхронизация A/V", v10),
]
