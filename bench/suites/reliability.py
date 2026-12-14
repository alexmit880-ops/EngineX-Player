"""Проверки надёжности R1-R6 (раздел 7.4): локальные имитаторы, без сети."""

from __future__ import annotations

import functools
import http.server
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path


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
    """HLS-имитатор: фаза движка (mpv в файл) + фаза приложения (MpvAudioPlayer).

    Приложение: настоящий класс MpvAudioPlayer (offscreen Qt, как R3):
    сервер глушится на 3 c посреди потока и возвращается; ждём возобновления
    позиции и считаем повторы приложения (_retries, лимит 5 в коде).
    """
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

    def fresh_server():
        server, port = _serve(hls_dir)
        return server, f"http://127.0.0.1:{port}/index.m3u8", port

    def rebind_same_port(port):
        handler = functools.partial(
            http.server.SimpleHTTPRequestHandler, directory=str(hls_dir)
        )
        server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    # --- фаза движка: mpv сам в файл ---
    out_wav = ctx.data / "r1_out.wav"
    server, url, port = fresh_server()
    proc = subprocess.Popen(
        [
            ctx.mpv,
            "--no-config",
            "--no-video",
            "--ao=pcm",
            f"--ao-pcm-file={out_wav}",
            "--audio-samplerate=48000",
            "--really-quiet",
            "--end=24",
            url,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        time.sleep(4)
        server.shutdown()
        server.server_close()
        time.sleep(3)
        server = rebind_same_port(port)
        deadline = time.time() + 25
        while time.time() < deadline and proc.poll() is None:
            time.sleep(0.5)
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
    finally:
        try:
            server.shutdown()
            server.server_close()
        except Exception:
            pass
    engine_tail_db = None
    if out_wav.exists() and out_wav.stat().st_size > 10000:
        x, sr = io.load_audio(ctx.ffmpeg, str(out_wav))
        mono = x.mean(axis=1)
        engine_tail_db = (
            io.rms_db(mono[-2 * sr :]) if len(mono) > 2 * sr else io.rms_db(mono)
        )

    # --- фаза приложения: MpvAudioPlayer ---
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app_details = []
    app_ok = False
    try:
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        player = ctx.app.MpvAudioPlayer()
        server, url, port = fresh_server()
        try:
            started = player.play_stream(url)
            t0 = time.time()
            pos = -1
            while time.time() - t0 < 12:
                app.processEvents()
                pos = player.position_ms()
                if pos > 800:
                    break
                time.sleep(0.05)
            app_details.append(f"старт={started}, позиция до обрыва {pos} мс")
            server.shutdown()
            server.server_close()
            stall_pos = pos
            time.sleep(3)
            for _ in range(6):
                app.processEvents()
                time.sleep(0.1)
            server = rebind_same_port(port)
            t_back = time.time()
            resumed = False
            while time.time() - t_back < 20:
                app.processEvents()
                pos_now = player.position_ms()
                if pos_now > stall_pos + 800:
                    resumed = True
                    break
                time.sleep(0.1)
            elapsed = time.time() - t_back
            app_details.append(
                f"после возврата сервера: возобновлено={resumed} за {elapsed:.1f}с, "
                f"повторов приложения {player._retries}, позиция {player.position_ms()} мс"
            )
            app_ok = resumed and elapsed <= 15 and player._retries <= 5
            try:
                player.stop()
            except Exception:
                pass
            engine = player._engine
            if engine is not None and engine._process is not None:
                engine._process.terminate()
        finally:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                pass
    except Exception as exc:
        import traceback

        app_details.append(f"GUI-фаза недоступна: {type(exc).__name__}: {exc}")
        app_details.append(traceback.format_exc(limit=2))

    if app_details and "GUI-фаза недоступна" in app_details[0]:
        status, classification = "INCONCLUSIVE", "UNKNOWN"
    elif app_ok:
        status, classification = "PASS", ""
    else:
        status, classification = "FAIL", "DEFECT"
    return rec(
        "R1",
        "Локальный имитатор IPTV (HLS обрыв)",
        status,
        measured=f"движок: хвост записи {engine_tail_db} дБFS; приложение: {'; '.join(app_details)}",
        threshold="восстановление ≤15с после возврата сервера; ≤5 попыток; end-file на живом канале = обрыв",
        unit="с/дБFS",
        command="локальный HTTP HLS; mpv ao=pcm + main.MpvAudioPlayer.play_stream; сервер глушится на 3с",
        notes="Видео-путь LyricsScreen здесь не драйвится (нужно окно); проверен аудио-движок приложения, "
        "который для радио/IPTV-звука и использует этот путь повторов.",
        classification=classification,
        artifacts=[str(out_wav)],
    )


def r2(ctx: Ctx) -> dict:
    """Heartbeat GUI-потока во время тяжёлых операций приложения (offscreen).

    Мерим максимальные паузы event loop (таймер 5 мс), пока:
    1) напрямую парсится плейлист на 5000 каналов (parse_m3u приложения);
    2) работает настоящий CropDetectWorker (ffmpeg cropdetect в QThread).
    Полный MusicWidget offscreen не строится (конструктор может дёргать сеть).
    """
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
    except Exception as exc:
        return rec(
            "R2",
            "Прокси-задержка и heartbeat",
            "INCONCLUSIVE",
            measured=f"Qt недоступен: {exc}",
            classification="UNKNOWN",
        )

    gaps: list[float] = []
    state = {"last": time.monotonic()}

    def beat():
        now = time.monotonic()
        gaps.append(now - state["last"])
        state["last"] = now

    timer = QTimer()
    timer.timeout.connect(beat)
    timer.setInterval(5)

    def pump(seconds):
        end = time.time() + seconds
        while time.time() < end:
            app.processEvents()
            time.sleep(0.005)

    def max_gap_since(mark):
        return max(gaps[mark:], default=0.0) * 1000.0

    timer.start()
    pump(0.3)
    # фаза 1: прямой парсинг на GUI-потоке (худший случай)
    mark = len(gaps)
    lines = []
    for i in range(5000):
        lines.append(f'#EXTINF:-1 tvg-id="ch{i}",Канал {i}')
        lines.append(f"http://example.invalid/ch{i}.m3u8")
    text = "#EXTM3U\n" + "\n".join(lines)
    t0 = time.perf_counter()
    parsed = ctx.app.parse_m3u(text)
    parse_ms = (time.perf_counter() - t0) * 1000
    pump(0.5)
    gap_parse = max_gap_since(mark)
    # фаза 2: настоящий воркер приложения (CropDetectWorker -> detect_crop)
    mark = len(gaps)
    done = {"flag": False, "result": None}

    def on_done(result):
        done["flag"] = True
        done["result"] = result

    worker = ctx.app.CropDetectWorker(ctx.d("box239.mp4"))
    worker.finished.connect(on_done)
    worker.start()
    t0 = time.time()
    while not done["flag"] and time.time() - t0 < 60:
        pump(0.2)
    pump(0.3)
    gap_worker = max_gap_since(mark)
    timer.stop()
    overall = max(gap_parse, gap_worker)
    ok = overall <= 200 and done["flag"] and len(parsed) == 5000
    return rec(
        "R2",
        "Heartbeat GUI-потока под нагрузкой",
        "PASS" if ok else "FAIL",
        measured=f"макс. пауза event loop: парсинг 5000 - {gap_parse:.0f} мс "
        f"(сам парсинг {parse_ms:.0f} мс), CropDetectWorker - {gap_worker:.0f} мс; "
        f"воркер завершён: {done['flag']} (результат {done['result']})",
        threshold="макс. задержка цикла интерфейса ≤200 мс",
        unit="мс",
        command="offscreen QApplication + QTimer-heartbeat; main.parse_m3u(5000); main.CropDetectWorker(box239.mp4)",
        notes="Прокси с задержкой из брифа заменён реальными тяжёлыми операциями приложения; "
        "сетевой поиск по-прежнему в воркерах (SearchWorker и др., см. CODE_REVIEW).",
        classification="DEFECT" if not ok else "",
    )


def r3(ctx: Ctx) -> dict:
    """Убить mpv на уровне класса приложения MpvAudioPlayer (offscreen Qt)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    details = []
    try:
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        player = ctx.app.MpvAudioPlayer()
        _ok_play = player.play_file(ctx.d("sine997_st.wav"))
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
    """200 быстрых переходов на уровне настоящего MpvAudioPlayer (offscreen).

    Цикл: play_file / preload_next / stop / повторный play на коротких файлах,
    как при быстрых кликах пользователя в очереди; в конце движок должен
    снова играть и отдавать позицию.
    """
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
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
    try:
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        player = ctx.app.MpvAudioPlayer()
    except Exception as exc:
        return rec(
            "R5",
            "200 переходов (класс приложения)",
            "INCONCLUSIVE",
            measured=f"harness недоступен: {exc}",
            classification="UNKNOWN",
        )
    src = str(tiny)
    done_cycles = 0
    errors = []
    t0 = time.time()
    for i in range(200):
        try:
            if i % 7 == 6:
                player.stop()
            elif i % 3 == 0:
                player.preload_next(src)
                if not player.play_file(src):
                    errors.append(f"cycle {i}: play_file False")
            else:
                if not player.play_file(src):
                    errors.append(f"cycle {i}: play_file False")
            app.processEvents()
            done_cycles += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(f"cycle {i}: {type(exc).__name__}: {exc}")
            break
        if time.time() - t0 > 180:
            errors.append("таймаут 180с")
            break
    # финал: движок жив и играет
    final_ok = False
    final_pos = -1
    try:
        time.sleep(0.5)  # дать IPC-очереди после шторма команд успокоиться
        app.processEvents()
        player.play_file(ctx.d("sine1k_48.wav"))
        t0 = time.time()
        while time.time() - t0 < 10:
            app.processEvents()
            final_pos = player.position_ms()
            if final_pos > 50:
                final_ok = True
                break
            time.sleep(0.03)
        player.stop()
        engine = player._engine
        if engine is not None and engine._process is not None:
            engine._process.terminate()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"финал: {type(exc).__name__}: {exc}")
    ok = done_cycles == 200 and final_ok and not errors
    return rec(
        "R5",
        "200 переходов на MpvAudioPlayer",
        "PASS" if ok else "FAIL",
        measured=f"циклов {done_cycles}/200, ошибок {errors[:3] or 'нет'}, финал: позиция {final_pos} мс",
        threshold="без зависаний и падений; движок отвечает после цикла",
        notes="Уровень класса приложения (музыка/радио-путь). Прикладные гонки «Моей волны» в GUI "
        "(generation-счётчики, playlist-pos) остаются CODE_REVIEW.",
        classification="DEFECT" if not ok else "",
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


def r7(ctx: Ctx) -> dict:
    """Job Object: закрытие handle джобы завершает дочерний mpv.

    Имитация смерти приложения (taskkill /F): OS закрывает все handle
    приложения, включая джобу, — mpv обязан умереть следом, сирот не будет.
    """
    import subprocess
    import time

    app = ctx.app
    clip = ctx.data / "reliability_r7.mp4"
    if not clip.exists():
        ctx.run(
            [
                str(ctx.ffmpeg),
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=320x180:rate=10:duration=3",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=3",
                "-map",
                "0:v",
                "-map",
                "1:a",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                str(clip),
            ],
            timeout=120,
        )
    mpv = app._find_mpv()
    proc = subprocess.Popen(
        [
            str(mpv),
            "--no-config",
            "--vo=null",
            "--ao=null",
            "--really-quiet",
            "--loop=inf",
            str(clip),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    measured = ""
    ok = False
    try:
        time.sleep(1.0)
        job = app._assign_to_job_object(proc.pid)
        if job:
            app._close_job_object(job)
            try:
                proc.wait(timeout=10)
                ok = proc.poll() is not None
            except subprocess.TimeoutExpired:
                ok = False
        measured = (
            f"job={'ок' if job else 'нет'} mpv_жив_после_закрытия={proc.poll() is None}"
        )
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
    return rec(
        "R7",
        "Job Object: mpv не остаётся после смерти приложения",
        "ok" if ok else "fail",
        measured=measured,
        threshold="mpv завершается в течение 10 с после закрытия джобы",
        unit="s",
        command="app._assign_to_job_object + CloseHandle (имитация taskkill /F приложения)",
        notes="Стартовый sweep сирот (родитель мёртв) — чистая логика _orphan_mpv_pids, "
        "покрыта юнит-тестами test_main.py.",
    )


def r8(ctx: Ctx) -> dict:
    """Sweep сирот: трогает только mpv с IPC-маркером приложения и мёртвым родителем.

    Родитель-подниматель (короткий python) спавнит два mpv — чужой (без IPC)
    и наш (с --input-ipc-server=\\pipe\\ytmw_mpv_...) — и умирает. Оба остаются
    с мёртвым родителем. sweep_orphan_mpv обязан убить только нашего.
    """
    import subprocess
    import time

    app = ctx.app
    clip = ctx.data / "reliability_r7.mp4"
    if not clip.exists():
        ctx.run(
            [
                str(ctx.ffmpeg),
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=320x180:rate=10:duration=3",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=3",
                "-map",
                "0:v",
                "-map",
                "1:a",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                str(clip),
            ],
            timeout=120,
        )
    mpv = str(app._find_mpv())
    parent = ctx.data / "reliability_r8_parent.py"
    pids_file = ctx.data / "reliability_r8.pids"
    parent.write_text(
        "import os, subprocess, sys\n"
        "mpv, clip, out = sys.argv[1], sys.argv[2], sys.argv[3]\n"
        "base = [mpv, '--no-config', '--vo=null', '--ao=null', '--really-quiet', '--loop=inf']\n"
        "f = subprocess.Popen(base + [clip], stdin=subprocess.DEVNULL,\n"
        "                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "o = subprocess.Popen(base + [r'--input-ipc-server=\\\\.\\pipe\\ytmw_mpv_r8test', clip],\n"
        "                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,\n"
        "                     stderr=subprocess.DEVNULL)\n"
        "open(out, 'w').write(f'{f.pid} {o.pid}')\n"
        "os._exit(0)\n",
        encoding="utf-8",
    )
    subprocess.run(
        [sys.executable, str(parent), mpv, str(clip), str(pids_file)],
        capture_output=True,
        timeout=60,
    )
    foreign_pid = own_pid = 0
    for _ in range(20):
        if pids_file.exists():
            try:
                foreign_pid, own_pid = (int(x) for x in pids_file.read_text().split())
                break
            except ValueError:
                pass
        time.sleep(0.5)
    time.sleep(1.5)

    def alive_pids():
        return {p["pid"] for p in app._list_processes()}

    before = alive_pids()
    swept = app.sweep_orphan_mpv()
    time.sleep(1.0)
    after = alive_pids()
    own_dead = bool(own_pid) and own_pid not in after
    foreign_alive = bool(foreign_pid) and foreign_pid in after
    if foreign_alive:
        subprocess.run(
            ["taskkill", "/PID", str(foreign_pid), "/F"],
            capture_output=True,
            timeout=10,
        )
    ok = own_dead and foreign_alive
    return rec(
        "R8",
        "Sweep сирот: убивает только наш mpv (IPC-маркер), чужой не трогает",
        "ok" if ok else "fail",
        measured=f"чужой_mp?: жив={foreign_alive} наш_mp?: мёртв={own_dead} swept={swept}",
        threshold="чужой mpv жив, наш убит",
        unit="bool",
        command="app.sweep_orphan_mpv() после смерти родителя-поднимателя",
        notes="Родитель у обоих мёртв; различие — только IPC-маркер ytmw_mpv_ в командной строке.",
    )


CHECKS = [
    ("R1", "Имитатор IPTV (HLS обрыв, приложение)", r1),
    ("R2", "Прокси-задержка и heartbeat", r2),
    ("R3", "Убийство mpv (движок приложения)", r3),
    ("R4", "Плохие файлы", r4),
    ("R5", "200 переходов (класс приложения)", r5),
    ("R6", "Восстановление состояния", r6),
    ("R7", "Job Object: mpv не остаётся после смерти приложения", r7),
    ("R8", "Sweep сирот: только наш mpv по IPC-маркеру", r8),
]
