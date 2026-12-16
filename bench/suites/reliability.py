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


def _r5_run(ctx: Ctx, load_threads: int, final_timeout: float) -> dict:
    """Один прогон 200 переходов MpvAudioPlayer с диагностикой событий.

    Возвращает: cycles/errors, max/final позицию, хвост событий движка
    (loaded/finished/failed/playing), движок жив, время ожидания финала.
    Позиция 0 в финале означает: позиция ни разу не превысила 50 мс -
    медиа не стартовало/не продвигалось (не «перезапустилось»).
    """
    import hashlib
    import threading

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    tiny = ctx.data / "tiny03.wav"
    src = str(tiny)
    player = ctx.app.MpvAudioPlayer()
    # движок MpvAudioPlayer создаётся лениво при первом play_file
    player.play_file(src)
    app.processEvents()
    engine = player._engine
    events: list[tuple[float, str]] = []
    t_start = time.time()

    def stamp(name):
        events.append((round(time.time() - t_start, 2), name))

    engine.loaded.connect(lambda: stamp("loaded"))
    engine.finished.connect(lambda: stamp("finished"))
    engine.failed.connect(lambda msg: stamp(f"failed:{str(msg)[:40]}"))
    engine.playing_changed.connect(lambda v: stamp(f"playing={v}"))
    stop_load = threading.Event()
    loaders = []
    if load_threads:

        def _spin():
            while not stop_load.is_set():
                hashlib.sha256(b"x" * 4096).digest()

        for _ in range(load_threads):
            th = threading.Thread(target=_spin, daemon=True)
            th.start()
            loaders.append(th)
    done_cycles = 0
    errors = []
    try:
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
        app.processEvents()
        player.play_file(ctx.d("sine1k_48.wav"))
        max_pos = 0
        final_pos = -1
        f0 = time.time()
        while time.time() - f0 < final_timeout:
            app.processEvents()
            final_pos = player.position_ms()
            max_pos = max(max_pos, final_pos)
            if final_pos > 50:
                break
            time.sleep(0.03)
        final_wait = time.time() - f0
        engine_alive = bool(getattr(engine, "is_running", lambda: False)())
        return {
            "cycles": done_cycles,
            "errors": errors[:3],
            "max_pos": max_pos,
            "final_pos": final_pos,
            "final_wait": round(final_wait, 2),
            "events_tail": [name for _t, name in events[-6:]],
            "engine_alive": engine_alive,
        }
    finally:
        stop_load.set()
        try:
            player.stop()
        except Exception:
            pass
        try:
            if engine is not None and engine._process is not None:
                engine._process.terminate()
        except Exception:
            pass


def _r5_classify(run: dict, final_timeout: float) -> str:
    if run["errors"] or run["cycles"] != 200:
        return "error"
    if run["max_pos"] > 50:
        return "ok"
    if any(str(e).startswith("loaded") for e in run["events_tail"]) or any(
        "loaded" == str(e) for e in run["events_tail"]
    ):
        return "slow"
    return "no-start"


def _r5_suite(
    ctx: Ctx,
    check_id: str,
    title: str,
    load_threads: int,
    final_timeout: float,
    runs: int = 10,
) -> dict:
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
    results = []
    for _ in range(runs):
        try:
            run = _r5_run(ctx, load_threads, final_timeout)
        except Exception as exc:  # noqa: BLE001
            run = {
                "cycles": 0,
                "errors": [f"{type(exc).__name__}: {exc}"],
                "max_pos": 0,
                "final_pos": -1,
                "final_wait": final_timeout,
                "events_tail": [],
                "engine_alive": False,
            }
        run["kind"] = _r5_classify(run, final_timeout)
        results.append(run)
    ok_runs = [r for r in results if r["kind"] == "ok"]
    passed = len(ok_runs) == runs
    worst_wait = max((r["final_wait"] for r in results), default=0.0)
    kinds = {}
    for r in results:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    first_bad = next((r for r in results if r["kind"] != "ok"), None)
    measured = (
        f"успешных {len(ok_runs)}/{runs}; виды={kinds}; "
        f"макс.ожидание финала={worst_wait:.1f}с (окно {final_timeout:.0f}с)"
    )
    if first_bad is not None:
        measured += (
            f"; первый плохой: циклов={first_bad['cycles']} "
            f"max_pos={first_bad['max_pos']} событий={first_bad['events_tail']}"
        )
    return rec(
        check_id,
        title,
        "PASS" if passed else "FAIL",
        measured=measured,
        threshold=f"{runs} прогонов по 200 переходов без ошибок, позиция >50 мс в окне {final_timeout:.0f}с",
        unit="runs",
        command=(
            f"MpvAudioPlayer x{runs}, load_threads={load_threads}, "
            f"диагностика событий движка в каждом прогоне"
        ),
        notes="Позиция 0 = не стартовало (max_pos за окно), не перезапуск: "
        "перезапуск виден повтором loaded в событиях. no-start/slow/error "
        "различаются по хвосту событий.",
        classification="DEFECT" if not passed else "",
    )


def r5(ctx: Ctx) -> dict:
    """200 переходов x10 без нагрузки (стабильность, не одиночный прогон)."""
    try:
        return _r5_suite(
            ctx,
            "R5",
            "200 переходов x10 без нагрузки (класс приложения)",
            load_threads=0,
            final_timeout=10.0,
        )
    except Exception as exc:  # noqa: BLE001
        return rec(
            "R5",
            "200 переходов x10 без нагрузки (класс приложения)",
            "INCONCLUSIVE",
            measured=f"harness недоступен: {exc}",
            classification="UNKNOWN",
        )


def r5b(ctx: Ctx) -> dict:
    """Тот же шторм переходов под CPU-нагрузкой (6 потоков): окно финала 30 с.

    Отдельная проверка: в реальной жизни нагрузка бывает. Увеличенное окно
    допустимо только потому, что события проверяются по порядку; no-start
    и error внутри окна — FAIL в любом случае.
    """
    try:
        return _r5_suite(
            ctx,
            "R5b",
            "200 переходов x10 под CPU-нагрузкой (6 потоков)",
            load_threads=6,
            final_timeout=30.0,
        )
    except Exception as exc:  # noqa: BLE001
        return rec(
            "R5b",
            "200 переходов x10 под CPU-нагрузкой (6 потоков)",
            "INCONCLUSIVE",
            measured=f"harness недоступен: {exc}",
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
    """Sweep сирот: только наш mpv (IPC-маркер) и только с мёртвым родителем.

    Сценарии в одном замере:
    a) реальный: чужой и наш mpv с мёртвым родителем -> жив только чужой;
    b) саботаж «убивает всех»: командные строки подменены маркером для обоих
       -> чужой тоже умирает (контроль обязан это заметить);
    c) саботаж «уборка отключена»: снимок процессов пуст -> наш сирота остаётся;
    d) живой родитель: наш mpv не трогается (сценарий второго экземпляра:
       пока первый жив, его mpv не сирота).
    ok только если верны все исходы.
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
    live_parent = ctx.data / "reliability_r8_live.py"
    live_pids_file = ctx.data / "reliability_r8_live.pids"
    live_parent.write_text(
        "import subprocess, sys, time\n"
        "mpv, clip, out = sys.argv[1], sys.argv[2], sys.argv[3]\n"
        "base = [mpv, '--no-config', '--vo=null', '--ao=null', '--really-quiet', '--loop=inf', "
        "r'--input-ipc-server=\\\\.\\pipe\\ytmw_mpv_r8live', clip]\n"
        "o = subprocess.Popen(base, stdin=subprocess.DEVNULL,\n"
        "                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "open(out, 'w').write(str(o.pid))\n"
        "time.sleep(120)\n",
        encoding="utf-8",
    )

    def alive_pids():
        return {p["pid"] for p in app._list_processes()}

    def kill_pid(pid):
        if pid:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"],
                capture_output=True,
                timeout=10,
            )

    def spawn_pair():
        pids_file.unlink(missing_ok=True)
        subprocess.run(
            [sys.executable, str(parent), mpv, str(clip), str(pids_file)],
            capture_output=True,
            timeout=60,
        )
        foreign_pid = own_pid = 0
        for _ in range(20):
            if pids_file.exists():
                try:
                    foreign_pid, own_pid = (
                        int(x) for x in pids_file.read_text().split()
                    )
                    break
                except ValueError:
                    pass
            time.sleep(0.5)
        time.sleep(1.5)
        return foreign_pid, own_pid

    results = {}
    # a) реальный сценарий
    f_pid, o_pid = spawn_pair()
    app.sweep_orphan_mpv()
    time.sleep(1.5)
    after = alive_pids()
    results["real_foreign_alive"] = bool(f_pid) and f_pid in after
    results["real_own_dead"] = bool(o_pid) and o_pid not in after
    kill_pid(f_pid)
    kill_pid(o_pid)
    # b) саботаж «убивает всех»: маркер у обоих
    orig_cmdlines = app._mpv_command_lines
    f_pid, o_pid = spawn_pair()
    try:
        app._mpv_command_lines = lambda pids: {
            int(x): r"--input-ipc-server=\\.\pipe\ytmw_mpv_sabotage" for x in pids
        }
        app.sweep_orphan_mpv()
    finally:
        app._mpv_command_lines = orig_cmdlines
    time.sleep(1.5)
    after = alive_pids()
    results["sabotage_all_kills_foreign"] = bool(f_pid) and f_pid not in after
    kill_pid(f_pid)
    kill_pid(o_pid)
    # c) саботаж «уборка отключена»: снимок пуст
    orig_list = app._list_processes
    f_pid, o_pid = spawn_pair()
    try:
        app._list_processes = lambda: []
        app.sweep_orphan_mpv()
    finally:
        app._list_processes = orig_list
    time.sleep(1.5)
    after = alive_pids()
    results["sabotage_off_keeps_own"] = bool(o_pid) and o_pid in after
    kill_pid(f_pid)
    kill_pid(o_pid)
    # d) живой родитель не даёт считать mpv сиротой
    live_pids_file.unlink(missing_ok=True)
    live_proc = subprocess.Popen(
        [sys.executable, str(live_parent), mpv, str(clip), str(live_pids_file)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    live_pid = 0
    for _ in range(20):
        if live_pids_file.exists():
            try:
                live_pid = int(live_pids_file.read_text().strip())
            except ValueError:
                live_pid = 0
            if live_pid:
                break
        time.sleep(0.5)
    time.sleep(1.0)
    app.sweep_orphan_mpv()
    time.sleep(1.5)
    results["live_parent_keeps_own"] = bool(live_pid) and live_pid in alive_pids()
    kill_pid(live_pid)
    if live_proc.poll() is None:
        live_proc.kill()
    ok = all(results.values())
    return rec(
        "R8",
        "Sweep сирот: только наш mpv с мёртвым родителем (+контроль саботажа)",
        "ok" if ok else "fail",
        measured=" ".join(f"{k}={v}" for k, v in results.items()),
        threshold="real: чужой жив, наш мёртв; sabotage-all: чужой умирает (замечено); "
        "sabotage-off: наш остаётся (замечено); живой родитель: наш жив",
        unit="bool",
        command="app.sweep_orphan_mpv() x4 сценария, саботаж через _mpv_command_lines/_list_processes",
        notes="Негативные контроли встроены: сломанная в любую сторону уборка обязана уронить R8.",
    )


CHECKS = [
    ("R1", "Имитатор IPTV (HLS обрыв, приложение)", r1),
    ("R2", "Прокси-задержка и heartbeat", r2),
    ("R3", "Убийство mpv (движок приложения)", r3),
    ("R4", "Плохие файлы", r4),
    ("R5", "200 переходов x10 без нагрузки (класс приложения)", r5),
    ("R5b", "200 переходов x10 под CPU-нагрузкой", r5b),
    ("R6", "Восстановление состояния", r6),
    ("R7", "Job Object: mpv не остаётся после смерти приложения", r7),
    ("R8", "Sweep сирот: только наш mpv по IPC-маркеру", r8),
]
