"""Генераторы материалов bench/data (раздел 5 брифа).

Все файлы создаются локально ffmpeg/numpy, в репозиторий не попадают
(bench/data под .gitignore). Повторный запуск ничего не пересобирает.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from bench.context import Ctx


def _run(ctx: Ctx, cmd: list[str]) -> None:
    proc = ctx.run(cmd, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(
            f"генерация упала: {cmd[0]} ... {(proc.stderr or '')[-500:]}"
        )


def _ff(ctx: Ctx, args: list[str]) -> None:
    _run(ctx, [ctx.ffmpeg, "-y", "-v", "error", *args])


def _write_f32_wav(ctx: Ctx, path: Path, samples: np.ndarray, sr: int) -> None:
    """samples: (n, ch) float32 -> WAV pcm_f32le через сырой файл."""
    tmp = path.with_suffix(".raw")
    tmp.write_bytes(samples.astype("<f4").tobytes())
    path.unlink(missing_ok=True)
    _ff(
        ctx,
        [
            "-f",
            "f32le",
            "-ar",
            str(sr),
            "-ac",
            str(samples.shape[1]),
            "-i",
            str(tmp),
            "-c:a",
            "pcm_f32le",
            str(path),
        ],
    )
    tmp.unlink(missing_ok=True)


def _pink(ctx: Ctx, seconds: int, seed: int = 7) -> np.ndarray:
    """Стерео розовый шум (фильтрация белой воды в частотной области)."""
    sr = 48000
    n = seconds * sr
    rng = np.random.default_rng(seed)
    out = np.zeros((n, 2), dtype=np.float64)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    shape = np.where(freqs > 0, 1.0 / np.sqrt(np.maximum(freqs, 1.0)), 0.0)
    for c in range(2):
        spec = (
            rng.standard_normal(len(freqs)) + 1j * rng.standard_normal(len(freqs))
        ) * shape
        sig = np.fft.irfft(spec, n)
        sig *= 0.3 / max(float(np.sqrt(np.mean(sig**2))), 1e-9) * 0.316
        out[:, c] = sig
    return out.astype(np.float32)


def _audio(ctx: Ctx) -> None:
    d = ctx.data
    tones = [
        "sine=f=500:r=48000:d=3",
        "sine=f=1000:r=48000:d=3",
        "sine=f=1500:r=48000:d=3",
        "sine=f=60:r=48000:d=3",
        "sine=f=2500:r=48000:d=3",
        "sine=f=3500:r=48000:d=3",
    ]
    ins: list[str] = []
    for _i, src in enumerate(tones):
        ins += ["-f", "lavfi", "-i", src]
    join = "".join(f"[{i}]" for i in range(6))
    if not (d / "tones51.wav").exists():
        _ff(
            ctx,
            [
                *ins,
                "-filter_complex",
                f"{join}join=inputs=6:channel_layout=5.1:map=0.0-FL|1.0-FR|2.0-FC|3.0-LFE|4.0-BL|5.0-BR,volume=-20dB[a]",
                "-map",
                "[a]",
                "-c:a",
                "pcm_f32le",
                str(d / "tones51.wav"),
            ],
        )
    if not (d / "tones51side.wav").exists():
        _ff(
            ctx,
            [
                "-i",
                str(d / "tones51.wav"),
                "-af",
                "channelmap=channel_layout=5.1(side)",
                "-c:a",
                "pcm_f32le",
                str(d / "tones51side.wav"),
            ],
        )
    if not (d / "tones71.wav").exists():
        extra = ["sine=f=2000:r=48000:d=3", "sine=f=3000:r=48000:d=3"]
        ins71: list[str] = []
        for src in tones + extra:
            ins71 += ["-f", "lavfi", "-i", src]
        join71 = "".join(f"[{i}]" for i in range(8))
        _ff(
            ctx,
            [
                *ins71,
                "-filter_complex",
                f"{join71}join=inputs=8:channel_layout=7.1:map=0.0-FL|1.0-FR|2.0-FC|3.0-LFE|4.0-BL|5.0-BR|6.0-SL|7.0-SR,volume=-20dB[a]",
                "-map",
                "[a]",
                "-c:a",
                "pcm_f32le",
                str(d / "tones71.wav"),
            ],
        )
    if not (d / "tones6raw.wav").exists():
        # настоящий 6-канальный WAV без маски раскладки (plain WAVEFORMATEX):
        # ffmpeg wav-muxer сам подставил бы маску 5.1, поэтому пишем через wave
        import wave as _wave

        sr = 48000
        tgrid = np.arange(3 * sr, dtype=np.float64) / sr
        freqs6 = (500, 1000, 1500, 60, 2500, 3500)
        sig6 = np.column_stack([0.1 * np.sin(2 * np.pi * f * tgrid) for f in freqs6])
        s16 = np.clip(sig6 * 32767, -32768, 32767).astype("<i2")
        with _wave.open(str(d / "tones6raw.wav"), "wb") as wf:
            wf.setnchannels(6)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(s16.tobytes())
    if not (d / "sweep_st.wav").exists():
        _ff(
            ctx,
            [
                "-f",
                "lavfi",
                "-i",
                "aevalsrc=0.5*sin(2*PI*(20*10/log(1000))*(exp(t/10*log(1000))-1)):s=48000:d=10",
                "-ac",
                "2",
                "-c:a",
                "pcm_f32le",
                str(d / "sweep_st.wav"),
            ],
        )
    if not (d / "impulse51.wav").exists():
        sr = 48000
        x = np.zeros((sr, 6), dtype="<f4")
        for c in range(6):
            x[4800 * (c + 1), c] = 0.25
        _write_f32_wav(ctx, d / "impulse51.wav", x, sr)
    if not (d / "pink60.wav").exists():
        _write_f32_wav(ctx, d / "pink60.wav", _pink(ctx, 60), 48000)
    # варианты розового шума под целевые LUFS (подбор усиления по измерению)
    base = d / "pink60.wav"
    base_lufs = ctx.loudness(str(base))
    for target, name in (
        (-30, "pink_m30.wav"),
        (-20, "pink_m20.wav"),
        (-10, "pink_m10.wav"),
    ):
        if (d / name).exists() or base_lufs is None or base_lufs == float("-inf"):
            continue
        gain = target - base_lufs
        _ff(
            ctx,
            [
                "-i",
                str(base),
                "-t",
                "45",
                "-af",
                f"volume={gain:.2f}dB",
                "-c:a",
                "pcm_f32le",
                str(d / name),
            ],
        )
    for name, args in (
        ("sine997_st.wav", ["-f", "lavfi", "-i", "sine=f=997:r=48000:d=4", "-ac", "2"]),
        ("sine1k_44.wav", ["-f", "lavfi", "-i", "sine=f=1000:r=44100:d=3", "-ac", "2"]),
        ("sine1k_48.wav", ["-f", "lavfi", "-i", "sine=f=1000:r=48000:d=3", "-ac", "2"]),
        ("sine1k_96.wav", ["-f", "lavfi", "-i", "sine=f=1000:r=96000:d=3", "-ac", "2"]),
        (
            "hot_sine.wav",
            [
                "-f",
                "lavfi",
                "-i",
                "sine=f=997:r=48000:d=3",
                "-ac",
                "2",
                "-af",
                "volume=21dB",
            ],
        ),
        (
            "loud_noise.wav",
            ["-i", str(d / "pink60.wav"), "-t", "5", "-af", "volume=14dB"],
        ),
    ):
        if not (d / name).exists():
            _ff(ctx, [*args, "-c:a", "pcm_f32le", str(d / name)])
    if not (d / "sine_m6.wav").exists():
        # синус с пиком -6 дБFS для A6 (уровень из брифа); lavfi sine сам по себе тихий (~-21 дБFS пик)
        _ff(
            ctx,
            [
                "-i",
                str(d / "sine997_st.wav"),
                "-af",
                "volume=15dB",
                "-c:a",
                "pcm_f32le",
                str(d / "sine_m6.wav"),
            ],
        )
    if not (d / "sine_a.wav").exists():
        _ff(
            ctx,
            [
                "-i",
                str(d / "sine997_st.wav"),
                "-t",
                "2",
                "-c:a",
                "pcm_f32le",
                str(d / "sine_a.wav"),
            ],
        )
    if not (d / "sine_b44.wav").exists():
        _ff(
            ctx,
            [
                "-i",
                str(d / "sine997_st.wav"),
                "-ss",
                "2",
                "-af",
                "aresample=44100",
                "-c:a",
                "pcm_f32le",
                str(d / "sine_b44.wav"),
            ],
        )
    if not (d / "steps.wav").exists():
        sr = 48000
        parts = []
        t = np.arange(sr, dtype=np.float64) / sr
        for dbv in (-60, -54, -48, -42, -36, -30, -24, -18, -12, -6):
            amp = 10 ** (dbv / 20.0)
            seg = (amp * np.sin(2 * np.pi * 1000 * t)).astype("<f4")
            parts.append(np.column_stack([seg, seg]))
        _write_f32_wav(ctx, d / "steps.wav", np.vstack(parts), sr)
    for src, name, codec_args in (
        ("tones51.wav", "tones51.ac3", ["-c:a", "ac3", "-b:a", "448k"]),
        ("tones51.wav", "tones51.eac3", ["-c:a", "eac3", "-b:a", "448k"]),
        ("sine1k_48.wav", "mat_aac.m4a", ["-c:a", "aac", "-b:a", "160k"]),
        ("tones51.wav", "mat_aac51.m4a", ["-c:a", "aac", "-b:a", "320k"]),
        ("sine1k_48.wav", "mat_opus.opus", ["-c:a", "libopus", "-b:a", "128k"]),
        ("sine1k_48.wav", "mat_mp3.mp3", ["-c:a", "libmp3lame", "-b:a", "192k"]),
        ("sine1k_44.wav", "mat_mp3_44.mp3", ["-c:a", "libmp3lame", "-b:a", "192k"]),
        ("sine1k_48.wav", "mat_flac.flac", ["-c:a", "flac", "-sample_fmt", "s16"]),
        ("tones51.wav", "mat_flac51.flac", ["-c:a", "flac", "-sample_fmt", "s16"]),
        ("sine1k_96.wav", "mat_flac96.flac", ["-c:a", "flac"]),
        ("sine1k_48.wav", "mat_vorbis.ogg", ["-c:a", "libvorbis", "-b:a", "160k"]),
    ):
        if not (d / name).exists():
            _ff(ctx, ["-i", str(d / src), *codec_args, str(d / name)])


def _video(ctx: Ctx) -> None:
    d = ctx.data

    def clip(name: str, vf: str, extra: list[str] | None = None, dur: int = 12) -> None:
        if (d / name).exists():
            return
        _ff(
            ctx,
            [
                "-f",
                "lavfi",
                "-i",
                f"testsrc2=s=1280x720:r=24:d={dur}",
                "-vf",
                vf,
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "12",
                "-pix_fmt",
                "yuv420p",
                *(extra or []),
                str(d / name),
            ],
        )

    clip("box239.mp4", "crop=1280:534:0:93,pad=1280:720:0:93:black")
    clip("box20.mp4", "crop=1280:640:0:40,pad=1280:720:0:40:black")
    clip("pillar.mp4", "crop=960:720:160:0,pad=1280:720:160:0:black")
    clip("nobars.mp4", "null")
    clip(
        "darkbars.mp4",
        "crop=1280:534:0:93,pad=1280:720:0:93:black,eq=brightness=-0.30:saturation=0.3",
    )
    clip(
        "noisebars.mp4",
        "crop=1280:534:0:93,pad=1280:720:0:93:black,noise=alls=18:allf=t",
    )
    subs_vf = (
        "crop=1280:534:0:93,pad=1280:720:0:93:black,"
        "drawbox=x=300:y=645:w=90:h=14:color=white:t=fill,"
        "drawbox=x=410:y=645:w=120:h=14:color=white:t=fill,"
        "drawbox=x=550:y=645:w=70:h=14:color=white:t=fill"
    )
    clip("subbars.mp4", subs_vf)
    if not (d / "varfmt.mp4").exists():
        _ff(
            ctx,
            [
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=1280x720:r=24:d=6",
                "-vf",
                "crop=1280:534:0:93,pad=1280:720:0:93:black",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "12",
                "-pix_fmt",
                "yuv420p",
                str(d / "varfmt_half.mp4"),
            ],
        )
        _ff(
            ctx,
            [
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=1280x720:r=24:d=6",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "12",
                "-pix_fmt",
                "yuv420p",
                str(d / "varfmt_full.mp4"),
            ],
        )
        _ff(
            ctx,
            [
                "-i",
                str(d / "varfmt_half.mp4"),
                "-i",
                str(d / "varfmt_full.mp4"),
                "-filter_complex",
                "[0][1]concat=n=2:v=1:a=0[v]",
                "-map",
                "[v]",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "12",
                "-pix_fmt",
                "yuv420p",
                str(d / "varfmt.mp4"),
            ],
        )
        (d / "varfmt_half.mp4").unlink(missing_ok=True)
        (d / "varfmt_full.mp4").unlink(missing_ok=True)
    if not (d / "grad10.mp4").exists():
        _ff(
            ctx,
            [
                "-f",
                "lavfi",
                "-i",
                "gradients=s=1920x1080:c0=0x202020:c1=0x404040:x0=0:y0=0:x1=1920:y1=0:d=2:r=24",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p10le",
                "-crf",
                "10",
                str(d / "grad10.mp4"),
            ],
        )
    if not (d / "noise_tex.mp4").exists():
        _ff(
            ctx,
            [
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=1280x720:r=24:d=3,noise=alls=40:allf=t",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "14",
                "-pix_fmt",
                "yuv420p",
                str(d / "noise_tex.mp4"),
            ],
        )
    av_vf = "drawbox=x=0:y=0:w=640:h=360:color=white:t=fill:enable='lt(mod(t,1),0.034)'"
    if not (d / "avsync.mp4").exists():
        _ff(
            ctx,
            [
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=640x360:r=30:d=6,drawbox=x=0:y=0:w=640:h=360:color=white:t=fill:enable='lt(mod(t,1),0.034)'",
                "-f",
                "lavfi",
                "-i",
                "aevalsrc='if(lt(mod(t,1),0.005),0.8*sin(2*PI*1000*t),0)':s=48000:d=6",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "14",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                str(d / "avsync.mp4"),
            ],
        )
    if not (d / "avsync_st.mp4").exists():
        _ff(
            ctx,
            [
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=640x360:r=30:d=6",
                "-f",
                "lavfi",
                "-i",
                "aevalsrc='if(lt(mod(t,1),0.005),0.8*sin(2*PI*1000*t),0)':s=48000:d=6",
                "-vf",
                av_vf,
                "-ac",
                "2",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "14",
                "-c:a",
                "pcm_s16le",
                str(d / "avsync_st.mp4"),
            ],
        )
    if not (d / "h264_1080.mp4").exists():
        _ff(
            ctx,
            [
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=1920x1080:r=30:d=3",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "16",
                "-pix_fmt",
                "yuv420p",
                str(d / "h264_1080.mp4"),
            ],
        )
    if not (d / "hevc_1080.mp4").exists():
        _ff(
            ctx,
            [
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=1920x1080:r=30:d=3",
                "-c:v",
                "libx265",
                "-preset",
                "ultrafast",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
                "-tag:v",
                "hvc1",
                str(d / "hevc_1080.mp4"),
            ],
        )
    if not (d / "black30.mp4").exists():
        _ff(
            ctx,
            [
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=640x360:r=30:d=4",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "12",
                "-pix_fmt",
                "yuv420p",
                str(d / "black30.mp4"),
            ],
        )

    # цветные патчи 4x2 (для V1): drawbox-блоки поверх чёрного
    blocks = [
        (0, 0, 0),
        (255, 255, 255),
        (64, 64, 64),
        (128, 128, 128),
        (192, 192, 192),
        (255, 0, 0),
        (0, 255, 0),
        (0, 0, 255),
    ]
    for name, rng in (("patches_tv.mp4", "tv"), ("patches_pc.mp4", "pc")):
        if (d / name).exists():
            continue
        vf_parts = []
        for idx, (r, g, b) in enumerate(blocks):
            x, y = (idx % 4) * 160, (idx // 4) * 180
            vf_parts.append(
                f"drawbox=x={x}:y={y}:w=160:h=180:color=0x{r:02x}{g:02x}{b:02x}:t=fill"
            )
        _ff(
            ctx,
            [
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=640x360:r=30:d=2",
                "-vf",
                ",".join(vf_parts),
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "8",
                "-pix_fmt",
                "yuv420p",
                "-color_primaries",
                "bt709",
                "-color_trc",
                "bt709",
                "-colorspace",
                "bt709",
                "-color_range",
                rng,
                str(d / name),
            ],
        )

    # HDR10 PQ-патчи (numpy -> libx265), материал для V4 (--hw)
    if not (d / "hdr_patches.mp4").exists():
        w, h = 640, 360
        nits_list = [0.1, 1, 10, 26, 100, 203, 400, 1000]
        m1, m2 = 0.1593017578125, 78.8437500001
        c1, c2, c3 = 0.8359375, 18.8515625, 18.6875
        frames = []
        fps = 24
        for nits in nits_list:
            lum = nits / 10000.0
            e = ((c1 + c2 * lum**m1) / (1 + c3 * lum**m1)) ** m2
            code = int(round(64 + e * 876))
            y = np.full((h, w), code, dtype=np.uint16)
            u = np.full((h // 2, w // 2), 512, dtype=np.uint16)
            v = u.copy()
            for _ in range(fps // 2):
                frames.append(y.tobytes() + u.tobytes() + v.tobytes())
        raw = d / "hdr_patches.raw"
        raw.write_bytes(b"".join(frames))
        _ff(
            ctx,
            [
                "-f",
                "rawvideo",
                "-pix_fmt",
                "yuv420p10le",
                "-s",
                f"{w}x{h}",
                "-r",
                str(fps),
                "-i",
                str(raw),
                "-c:v",
                "libx265",
                "-preset",
                "ultrafast",
                "-crf",
                "10",
                "-x265-params",
                "colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:range=limited",
                "-color_primaries",
                "bt2020",
                "-color_trc",
                "smpte2084",
                "-colorspace",
                "bt2020nc",
                "-color_range",
                "tv",
                str(d / "hdr_patches.mp4"),
            ],
        )
        raw.unlink(missing_ok=True)


def ensure(ctx: Ctx) -> None:
    _audio(ctx)
    _video(ctx)
