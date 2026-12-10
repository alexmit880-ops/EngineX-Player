"""Измерения звука: загрузка через ffmpeg в float32 + numpy-анализ.

Стандартный модуль wave не читает float32-WAV, поэтому декодируем ffmpeg
в сырой f32le (правило 7 брифа).
"""

from __future__ import annotations

import subprocess

import numpy as np


def probe_audio(ffmpeg_dir: str, path: str) -> tuple[int, int]:
    """(каналов, Гц) через ffprobe рядом с ffmpeg."""
    exe = ffmpeg_dir.replace("ffmpeg.EXE", "ffprobe.exe").replace(
        "ffmpeg.exe", "ffprobe.exe"
    )
    proc = subprocess.run(
        [
            exe,
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=channels,sample_rate",
            "-of",
            "default=noprint_wrappers=1",
            path,
        ],
        capture_output=True,
        text=True,
        timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    fields = {}
    for line in (proc.stdout or "").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            fields[key.strip()] = value.strip()
    try:
        return int(fields["channels"]), int(float(fields["sample_rate"]))
    except (ValueError, KeyError):
        return 0, 0


def load_audio(ffmpeg: str, path: str) -> tuple[np.ndarray, int]:
    """float32 массив (сэмплы x каналы), частота."""
    channels, sr = probe_audio(ffmpeg, path)
    if channels <= 0:
        raise ValueError(f"нет аудио в {path}")
    proc = subprocess.run(
        [ffmpeg, "-v", "error", "-i", path, "-f", "f32le", "-ac", str(channels), "-"],
        capture_output=True,
        timeout=300,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    data = np.frombuffer(proc.stdout, dtype="<f4")
    usable = (len(data) // channels) * channels
    return data[:usable].reshape(-1, channels).copy(), sr


def db(x: float) -> float:
    return 20.0 * np.log10(max(abs(x), 1e-12))


def rms_db(x: np.ndarray) -> float:
    if x.size == 0:
        return -240.0
    return db(float(np.sqrt(np.mean(x.astype(np.float64) ** 2))))


def peak_db(x: np.ndarray) -> float:
    if x.size == 0:
        return -240.0
    return db(float(np.max(np.abs(x))))


def channel_rms_db(x: np.ndarray) -> list[float]:
    return [rms_db(x[:, c]) for c in range(x.shape[1])]


def spectrum(x: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray]:
    """|FFT| моно-сигнала с окном Ханна."""
    mono = x if x.ndim == 1 else x.mean(axis=1)
    window = np.hanning(len(mono))
    mag = np.abs(np.fft.rfft(mono.astype(np.float64) * window))
    freqs = np.fft.rfftfreq(len(mono), 1.0 / sr)
    return freqs, mag


def power_at(
    freqs: np.ndarray, mag: np.ndarray, target: float, tol_hz: float = 2.0
) -> float:
    mask = np.abs(freqs - target) <= tol_hz
    if not mask.any():
        return 0.0
    return float(np.sum(mag[mask] ** 2))


def dominant_freq(
    x: np.ndarray, sr: int, lo: float = 20.0, hi: float = 8000.0
) -> float:
    freqs, mag = spectrum(x, sr)
    mask = (freqs >= lo) & (freqs <= hi)
    if not mask.any():
        return 0.0
    return float(freqs[mask][int(np.argmax(mag[mask]))])


def band_energy_ratio_db(x: np.ndarray, sr: int, lo: float, hi: float) -> float:
    """Энергия полосы к полной энергии, дБ."""
    freqs, mag = spectrum(x, sr)
    total = float(np.sum(mag**2)) or 1e-24
    mask = (freqs >= lo) & (freqs <= hi)
    return db(float(np.sum(mag[mask] ** 2)) / total)


def thd_db(x: np.ndarray, sr: int, f0: float, harmonics: int = 8) -> float:
    """THD+N относительно основного тона, дБ (все не-гармоники считаем шумом)."""
    freqs, mag = spectrum(x, sr)
    p = mag**2

    # считаем через мощности вокруг тонов
    def around(f: float) -> float:
        m = np.abs(freqs - f) <= 3.0
        return float(np.sum(p[m]))

    main = around(f0)
    others = 0.0
    for k in range(2, harmonics + 1):
        others += around(f0 * k)
    mask_total = (freqs >= 10) & (freqs <= sr / 2 - 10)
    total = float(np.sum(p[mask_total]))
    return db((others + max(total - main - others, 0.0)) / max(main, 1e-24))


def xcorr_lag(ref: np.ndarray, sig: np.ndarray, max_lag: int) -> int:
    """Лаг sig относительно ref (сэмплы): положительный - sig позже."""
    n = min(len(ref), len(sig), 48000 * 3)
    a = ref[:n].astype(np.float64)
    b = sig[:n].astype(np.float64)
    a -= a.mean()
    b -= b.mean()
    size = 1 << int(np.ceil(np.log2(2 * n)))
    fa = np.fft.rfft(a, size)
    fb = np.fft.rfft(b, size)
    corr = np.fft.irfft(fa * np.conj(fb), size)
    lags = np.concatenate([np.arange(0, max_lag + 1), np.arange(-max_lag, 0)])
    vals = np.concatenate([corr[: max_lag + 1], corr[-max_lag:]])
    return int(lags[int(np.argmax(vals))])


def align_residual_db(
    ref: np.ndarray, out: np.ndarray, sr: int, max_lag: int | None = None
) -> tuple[float, int]:
    """Остаток (дБFS относительно ref) после выравнивания моно-миксов."""
    ref_m = ref.mean(axis=1) if ref.ndim > 1 else ref
    out_m = out.mean(axis=1) if out.ndim > 1 else out
    lag0 = xcorr_lag(
        ref_m, out_m, sr if max_lag is None else max_lag
    )  # кандидат; знак проверяем оба - у синусов корреляция периодична

    def residual(lag: int) -> tuple[float, int]:
        if lag >= 0:
            a, b = ref_m[: len(ref_m) - lag], out_m[lag:]
        else:
            a, b = ref_m[-lag:], out_m[: len(out_m) + lag]
        n = min(len(a), len(b))
        a, b = a[:n], b[:n]
        resid = b - a
        return (
            db(
                float(np.sqrt(np.mean(resid.astype(np.float64) ** 2)))
                / max(float(np.sqrt(np.mean(a.astype(np.float64) ** 2))), 1e-12)
            ),
            lag,
        )

    return min(residual(lag0), residual(-lag0))


def window_rms_db(x: np.ndarray, sr: int, win_ms: float = 5.0) -> np.ndarray:
    mono = x if x.ndim == 1 else x.mean(axis=1)
    w = max(1, int(sr * win_ms / 1000.0))
    n = len(mono) // w
    blocks = mono[: n * w].reshape(n, w).astype(np.float64)
    return 20.0 * np.log10(np.sqrt(np.mean(blocks**2, axis=1)) + 1e-12)
