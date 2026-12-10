"""Общий контекст прогона bench: пути, инструменты, mpv-рендер в WAV."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "bench"
DATA = BENCH / "data"
REPORTS = BENCH / "report"

# приложение импортируем только ради его функций цепочек (правило 3 брифа)
sys.path.insert(0, str(ROOT))
import main as app_main  # noqa: E402


def find_exe(name: str, candidates: list[str]) -> str:
    found = shutil.which(name)
    if found:
        return found
    for cand in candidates:
        if Path(cand).exists():
            return cand
    return name


class Ctx:
    def __init__(self, quick: bool = False, hw: bool = False) -> None:
        self.quick = quick
        self.hw = hw
        self.data = DATA
        self.data.mkdir(parents=True, exist_ok=True)
        self.out_seq = 0
        self.ffmpeg = find_exe(
            "ffmpeg",
            [r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"],
        )
        self.ffprobe = find_exe(
            "ffprobe",
            [r"C:\ffmpeg\bin\ffprobe.exe", r"C:\Program Files\ffmpeg\bin\ffprobe.exe"],
        )
        self.mpv = find_exe(
            "mpv",
            [r"C:\Program Files\MPV Player\mpv.exe", r"C:\mpv\mpv.exe"],
        )
        # тот же поиск, что у приложения, - сверяем с результатом приложения
        app_mpv = app_main._find_mpv()
        if app_mpv:
            self.mpv = app_mpv
        self.app = app_main

    # ------------------------------------------------------------- процессы
    def run(self, cmd: list[str], timeout: int = 300, cwd: str | None = None):
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd or str(ROOT),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def shell(self, cmd: list[str]) -> str:
        return " ".join(f'"{c}"' if (" " in c or "=" in c) else c for c in cmd)

    # ------------------------------------------------------------- mpv pcm
    def mpv_ao_pcm(
        self,
        source: str,
        af: str = "",
        channels: str = "5.1",
        samplerate: int = 48000,
        extra: tuple[str, ...] = (),
        out_name: str | None = None,
        timeout: int = 300,
        quiet: bool = True,
    ) -> tuple[Path, object]:
        """Рендер звука через настоящий mpv в WAV (ao=pcm), без колонок."""
        self.out_seq += 1
        out = self.data / (out_name or f"render_{self.out_seq:03d}.wav")
        cmd = [
            self.mpv,
            "--no-config",
            "--no-video",
            "--ao=pcm",
            f"--ao-pcm-file={out}",
            f"--audio-samplerate={samplerate}",
            f"--audio-channels={channels}",
        ]
        if quiet:
            cmd.append("--really-quiet")
        if af:
            cmd.append(f"--af={af}")
        cmd.extend(extra)
        cmd.append(source)
        proc = self.run(cmd, timeout=timeout)
        return out, proc

    def mpv_vo_image(
        self,
        source: str,
        frames: int = 1,
        start: float | None = None,
        extra: tuple[str, ...] = (),
        tag: str = "frame",
        timeout: int = 300,
    ) -> tuple[Path, object]:
        """Рендер кадров через mpv vo=image в PNG (каталог на кадр)."""
        self.out_seq += 1
        outdir = self.data / f"{tag}_{self.out_seq:03d}"
        outdir.mkdir(parents=True, exist_ok=True)
        cmd = [
            self.mpv,
            "--no-config",
            "--no-audio",
            "--vo=image",
            "--vo-image-format=png",
            f"--vo-image-outdir={outdir}",
            "--really-quiet",
            f"--frames={frames}",
        ]
        if start is not None:
            cmd.append(f"--start={start}")
        cmd.extend(extra)
        cmd.append(source)
        proc = self.run(cmd, timeout=timeout)
        return outdir, proc

    # ------------------------------------------------------------- громкость
    def loudness(self, path: str, start: float | None = None, dur: float | None = None):
        """Интегральная громкость EBU R128 (LUFS) через ffmpeg ebur128."""
        cmd = [self.ffmpeg, "-hide_banner", "-nostats"]
        if start:
            cmd += ["-ss", str(start)]
        cmd += ["-i", str(path)]
        if dur:
            cmd += ["-t", str(dur)]
        cmd += ["-af", "ebur128=peak=true", "-f", "null", "-"]
        proc = self.run(cmd, timeout=300)
        match = re.search(
            r"Integrated loudness:\s*\n\s*I:\s*(-?[\d.]+|-inf) LUFS", proc.stderr or ""
        )
        if not match:
            return None
        value = match.group(1)
        return float("-inf") if value == "-inf" else float(value)

    # ------------------------------------------------------------- цепочки приложения
    def chains(self) -> dict[str, str]:
        """Именованные конфигурации = строки af из функций самого приложения."""
        a = self.app
        dist = [2.5, 2.5, 2.0, 2.0, 3.5, 3.5]
        trim = [0.0, -1.0, 3.0, 0.0, -2.0, -2.0]
        return {
            "off": "",
            "stereo_plain": a.mpv_audio_chain(False, 2, ""),
            "5.1_plain": a.mpv_audio_chain(True, 6, "", [0.0] * 6, [0.0] * 6, 0.0),
            "5.1_upmix": a.mpv_audio_chain(True, 2, "", [0.0] * 6, [0.0] * 6, 0.0),
            "5.1_calibrated": a.mpv_audio_chain(True, 6, "", dist, trim, 4.0),
            "music_loudnorm": a.mpv_music_chain(
                "stereo", False, 2, normalize="loudnorm"
            ),
            "music_dynaudnorm": a.mpv_music_chain(
                "stereo", False, 2, normalize="dynaudnorm"
            ),
            "music_norm_off": a.mpv_music_chain("stereo", False, 2, normalize="off"),
            "cinema_profile": a.mpv_music_chain("cinema", False, 2, normalize="off"),
            "headphones_crossfeed": a.mpv_music_chain(
                "headphones", False, 2, normalize="off"
            ),
        }

    def d(self, name: str) -> str:
        return str(self.data / name)
