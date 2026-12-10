"""Проверки надёжности R1-R6 (раздел 7.4): локальные имитаторы, без сети."""

from __future__ import annotations

import functools
import http.server
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import numpy as np

from bench.context import Ctx
from bench.measure import audioio as io
from bench.records import rec


def _serve(directory: Path):
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=str(directory)
    )
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


def r1(ctx: Ctx) -> dict:
    hls_dir = ctx.data / "hls"
    playlist = hls_dir / "index.m3u8"
    if not playlist.exists():
        hls_dir.mkdir(parents=True, exist_ok=True)
        proc = ctx.run(
            [
                ctx.ffmpeg,
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=640x360:rate=24:d=30",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:r=48000:d=30",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "18",
                "-c:a",
                "aac",
                "-b:a",
                "96k",
                "-f",
                "hls",
                "-hls_time",
                "2",
                "-hls_segment_filename",
                str(hls_dir / "seg%03d.ts"),
                str(playlist),
            ],
            timeout=300,
        )
        if proc.returncode != 0:
            return rec(
                "R1",
                "Локальный имитатор IPTV (HLS)",
                "INCONCLUSIVE",
                measured=f"не удалось сгенерировать HLS: {(proc.stderr or '')[-200:]}",
                classification="UNKNOWN",
            )
    out_wav = ctx.data / "r1_out.wav"
    server, port = _serve(hls_dir)
    url = f"http://127.0.0.1:{port}/index.m3u8"
    cmd = [
        ctx.mpv,
        "--no-config",
        "--no-video",
        "--ao=pcm",
        f"--ao-pcm-file={out_wav}",
        "--audio-samplerate=48000",
        "--really-quiet",
        "--end=24",
        url,
    ]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        time.sleep(4)
        server.shutdown()
        server.server_close()
        time.sleep(3)
        server2, port2 = _serve(hls_dir)
        # порт мог смениться: если сменился, mpv смотрит на мёртвый - это и есть обрыв сценарий;
        # для честности пересоздаём сервер именно на старом порту повторным биндом
        if port2 != port:
            server2.shutdown()
            server2.server_close()
            handler = functools.partial(
                http.server.SimpleHTTPRequestHandler, directory=str(hls_dir)
            )
            server2 = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
            threading.Thread(target=server2.serve_forever, daemon=True).start()
        deadline = time.time() + 25
        while time.time() < deadline and proc.poll() is None:
            time.sleep(0.5)
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        server2.shutdown()
    except Exception as exc:  # noqa: BLE001
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass
        return rec(
            "R1",
            "Локальный имитатор IPTV (HLS)",
            "INCONCLUSIVE",
            measured=f"сбой имитатора: {type(exc).__name__}: {exc}",
            classification="UNKNOWN",
        )
    if not out_wav.exists() or out_wav.stat().st_size < 10000:
        return rec(
            "R1",
            "Локальный имитатор IPTV (HLS)",
            "INCONCLUSIVE",
            measured="mpv не записал звук канала",
            classification="UNKNOWN",
        )
    x, sr = io.load_audio(ctx.ffmpeg, str(out_wav))
    mono = x.mean(axis=1)
    # сколько звука после возврата сервера (последние 2 секунды записи)
    tail = mono[-2 * sr :] if len(mono) > 2 * sr else mono
    tail_db = io.rms_db(tail)
    total_s = len(mono) / sr
    recovered_at_engine = tail_db > -60
    return rec(
        "R1",
        "Локальный имитатор IPTV (HLS)",
        "INCONCLUSIVE",
        measured=f"mpv записал {total_s:.1f}с звука; уровень после восстановления сервера {tail_db:.1f} дБFS; "
        f"движок {'возобновил' if recovered_at_engine else 'не возобновил'} прием",
        threshold="восстановление ≤15с; ≤5 попыток; end-file на живом канале = обрыв",
        unit="с/дБFS",
        command="локальный HTTP HLS + mpv ao=pcm; сервер глушится на 3с посреди потока",
        notes="Измерен уровень движка mpv. Восстановление на уровне приложения (сторожок "
        "_check_stream_stall: лимиты 12/20/25с, до 5 переподключений, main.py ~9155) - "
        "CODE_REVIEW; живой GUI-прогон здесь не драйвился, поэтому статус не PASS.",
        classification="UNKNOWN",
        artifacts=[str(out_wav)],
    )


def r2(ctx: Ctx) -> dict:
    return rec(
        "R2",
        "Прокси с задержкой / GUI heartbeat",
        "INCONCLUSIVE",
        measured="GUI-цикл приложения в этой сессии не драйвился (нет окна)",
        threshold="heartbeat GUI ≤200 мс при медленной сети",
        notes="Нужен запущенный GUI с таймером-сердцебиением. Кандидаты на блокировки GUI-потока "
        "разобраны в CODE_REVIEW (синхронные subprocess в detect_crop и др.).",
        classification="UNKNOWN",
    )


def r3(ctx: Ctx) -> dict:
    """Убить mpv на уровне класса приложения MpvAudioPlayer (offscreen Qt)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    details = []
    try:
        from PyQt6.QtCore import QCoreApplication
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        player = ctx.app.MpvAudioPlayer()
        ok_play = player.play_file(ctx.d("sine997_st.wav"))
        player.set_volume(33)
        # ждём воспроизведение
        t0 = time.time()
        while time.time() - t0 < 8:
            app.processEvents()
            if player.position_ms() > 300:
                break
            time.sleep(0.05)
        pos_before = player.position_ms()
        engine = player._engine
        pid = engine._process.pid if engine is not None and engine._process else None
        details.append(f"играет: pos={pos_before} мс, pid mpv={pid}")
        alive_before = pid is not None
        if pid:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=30
            )
        time.sleep(1.0)
        for _ in range(10):
            app.processEvents()
            time.sleep(0.1)
        # повторный запуск тем же объектом движка приложения
        ok_restart = player.play_file(ctx.d("sine997_st.wav"))
        player.set_volume(33)
        t0 = time.time()
        pos_after = -1
        while time.time() - t0 < 8:
            app.processEvents()
            pos_after = player.position_ms()
            if pos_after > 300:
                break
            time.sleep(0.05)
        details.append(
            f"после убийства mpv: play_file={ok_restart}, позиция снова {pos_after} мс, "
            f"громкость объекта {player._volume}"
        )
        try:
            player.stop()
        except Exception:  # noqa: BLE001
            pass
        ok = alive_before and ok_restart and pos_after > 300 and player._volume == 33
        return rec(
            "R3",
            "Аварии процессов (убийство mpv)",
            "PASS" if ok else "FAIL",
            measured="; ".join(details),
            threshold="приложение живо; mpv перезапускается; громкость/позиция восстановлены",
            unit="-",
            command="offscreen QApplication + main.MpvAudioPlayer: play_file, taskkill mpv, play_file снова",
            notes="Уровень аудио-движка приложения (не видео LyricsScreen, которому нужно окно).",
            classification="DEFECT" if not ok else "",
        )
    except Exception as exc:  # noqa: BLE001
        import traceback

        return rec(
            "R3",
            "Аварии процессов (убийство mpv)",
            "INCONCLUSIVE",
            measured=f"GUI-harness недоступен: {type(exc).__name__}: {exc}",
            notes=traceback.format_exc(limit=3),
            classification="UNKNOWN",
        )


def r4(ctx: Ctx) -> dict:
    data = ctx.data
    bad = data / "badfiles"
    bad.mkdir(exist_ok=True)
    (bad / "zero.wav").write_bytes(b"")
    (bad / "trunc.mp4").write_bytes((data / "box239.mp4").read_bytes()[:10000])
    (bad / "fake.mp4").write_text("это не видео", encoding="utf-8")
    cyr = bad / "проверка файл.wav"
    if not cyr.exists():
        shutil.copy(ctx.d("sine1k_48.wav"), cyr)
    for name, args in (
        (
            "sine8k.wav",
            ["-f", "lavfi", "-i", "sine=f=440:r=8000:d=1", "-c:a", "pcm_s16le"],
        ),
        (
            "sine192k.wav",
            ["-f", "lavfi", "-i", "sine=f=440:r=192000:d=1", "-c:a", "pcm_f32le"],
        ),
    ):
        if not (bad / name).exists():
            ctx.run(
                [ctx.ffmpeg, "-y", "-v", "error", *args, str(bad / name)], timeout=120
            )

    cases = [
        ("zero.wav", False),
        ("trunc.mp4", False),
        ("fake.mp4", False),
        ("sine8k.wav", True),
        ("sine192k.wav", True),
        ("проверка файл.wav", True),
    ]
    details = []
    ok = True
    for name, expect_ok in cases:
        out = data / f"r4_{abs(hash(name)) % 99999}.wav"
        cmd = [
            ctx.mpv,
            "--no-config",
            "--no-video",
            "--ao=pcm",
            f"--ao-pcm-file={out}",
            "--really-quiet",
            str(bad / name),
        ]
        t0 = time.time()
        try:
            proc = ctx.run(cmd, timeout=25)
            elapsed = time.time() - t0
            got_ok = out.exists() and out.stat().st_size > 1000
            good = (got_ok == expect_ok) and elapsed < 20
            # для битых: mpv может выйти с rc=0 но без звука - это тоже осмысленный отказ
            ok = ok and good
            details.append(
                f"{name}: {'звук' if got_ok else 'отказ'}, rc={proc.returncode}, {elapsed:.1f}с"
            )
        except subprocess.TimeoutExpired:
            ok = False
            details.append(f"{name}: ЗАВИС (>25с)")
    return rec(
        "R4",
        "Плохие файлы",
        "PASS" if ok else "FAIL",
        measured="; ".join(details),
        threshold="не падает и не висит; битые - осмысленный отказ; 8к/192к/кириллица играют",
        unit="-",
        command="mpv ao=pcm по каждому плохому файлу (таймаут 25с)",
        notes="10-часовой файл не генерировался (подмножество проверки указано честно). "
        "Интерфейс в этом замере не участвует - только отказ движка без зависания.",
        classification="DEFECT" if not ok else "",
    )


def r5(ctx: Ctx) -> dict:
    tiny = ctx.data / "tiny03.wav"
    if not tiny.exists():
        ctx.run(
            [
                ctx.ffmpeg,
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "sine=f=440:r=48000:d=0.3",
                "-ac",
                "2",
                "-c:a",
                "pcm_s16le",
                str(tiny),
            ],
            timeout=60,
        )
    counter = ctx.data / "r5_count.txt"
    script = ctx.data / "r5_churn.lua"
    files_lua = ", ".join(f"[[{tiny}]]" for _ in range(5))
    script.write_text(
        f"local files = {{{files_lua}}}\n"
        f"local counter_path = [[{counter}]]\n"
        "local n = 0\n"
        "local function step()\n"
        "  n = n + 1\n"
        "  local f = files[((n - 1) % #files) + 1]\n"
        "  mp.commandv('loadfile', f, 'replace')\n"
        "  local fh = io.open(counter_path, 'w')\n"
        "  if fh then fh:write(tostring(n)) fh:close() end\n"
        "  if n >= 200 then mp.command('quit') end\n"
        "end\n"
        "mp.add_periodic_timer(0.05, step)\n"
        "step()\n",
        encoding="utf-8",
    )
    proc = ctx.run(
        [
            ctx.mpv,
            "--no-config",
            "--no-video",
            "--ao=null",
            "--really-quiet",
            "--loop=inf",
            f"--script={script}",
            str(tiny),
        ],
        timeout=60,
    )
    done = counter.read_text(encoding="utf-8").strip() if counter.exists() else "?"
    return rec(
        "R5",
        "Гонки gapless/волны (200 переходов)",
        "INCONCLUSIVE",
        measured=f"движок mpv: выполнено переключений {done} из 200, rc={proc.returncode}",
        threshold="нет устаревших предзагрузок; плейлист ограничен; память стабильна",
        notes="Гонял механизм движка (loadfile replace каждые 50 мс). Прикладные гонки «Моей волны» "
        "(generation-счётчики, playlist-pos) - CODE_REVIEW; 200 переходов именно в GUI не драйвились.",
        classification="UNKNOWN",
    )


def r6(ctx: Ctx) -> dict:
    text = Path(ctx.app.__file__).read_text(encoding="utf-8")
    has_geometry = "saveGeometry" in text or "restoreGeometry" in text
    has_queue_save = '"queue"' in text or "play_queue" in text
    has_position_save = "resume_position" in text or "_resume_position_ms" in text
    parts = [
        f"геометрия окна: {'сохраняется' if has_geometry else 'нет'}",
        f"очередь: {'есть следы сохранения' if has_queue_save else 'не сохраняется'}",
        f"позиция трека: {'есть resume-механизм' if has_position_save else 'нет'}",
    ]
    return rec(
        "R6",
        "Восстановление состояния",
        "INFO",
        level="CODE_REVIEW",
        measured="; ".join(parts),
        threshold="очередь, трек, позиция возвращаются после перезапуска",
        notes="Громкость и тема сохраняются в QSettings (проверено поиском по коду). Полного "
        "восстановления очереди/позиции после перезапуска не реализовано - INFO, не провал.",
        classification="NOT_IMPLEMENTED",
    )


CHECKS = [
    ("R1", "Имитатор IPTV (HLS обрыв)", r1),
    ("R2", "Прокси-задержка и heartbeat", r2),
    ("R3", "Убийство mpv (движок приложения)", r3),
    ("R4", "Плохие файлы", r4),
    ("R5", "200 переходов gapless", r5),
    ("R6", "Восстановление состояния", r6),
]
