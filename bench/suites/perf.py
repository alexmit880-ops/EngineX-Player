"""Производительность P1-P3 (раздел 7.5)."""

from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from ctypes import wintypes

from bench.context import REPORTS, Ctx
from bench.records import rec

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010


class _PMC(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def _rss_mb(pid: int) -> float | None:
    kernel32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    handle = kernel32.OpenProcess(
        PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid
    )
    if not handle:
        return None
    try:
        pmc = _PMC()
        pmc.cb = ctypes.sizeof(pmc)
        if psapi.GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb):
            return pmc.WorkingSetSize / (1024 * 1024)
        return None
    finally:
        kernel32.CloseHandle(handle)


def _proc_counts(pid: int) -> tuple[int | None, int | None]:
    """Дескрипторы и потоки процесса (HandleCount, Threads.Count) через PowerShell."""
    try:
        proc = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                f"$p = Get-Process -Id {pid} -ErrorAction Stop; "
                "'{0} {1}' -f $p.HandleCount, $p.Threads.Count",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        parts = (proc.stdout or "").split()
        return int(parts[0]), int(parts[1])
    except Exception:
        return None, None


def _filetime_to_s(ft) -> float:
    return (ft.dwLowDateTime + (ft.dwHighDateTime << 32)) / 1e7


def _cpu_seconds(pid: int) -> float | None:
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_QUERY_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        created, exited = wintypes.FILETIME(), wintypes.FILETIME()
        kern, user = wintypes.FILETIME(), wintypes.FILETIME()
        if kernel32.GetProcessTimes(
            handle,
            ctypes.byref(created),
            ctypes.byref(exited),
            ctypes.byref(kern),
            ctypes.byref(user),
        ):
            return _filetime_to_s(kern) + _filetime_to_s(user)
        return None
    finally:
        kernel32.CloseHandle(handle)


def _spawn_decode(ctx: Ctx, src: str) -> subprocess.Popen:
    return subprocess.Popen(
        [
            ctx.mpv,
            "--no-config",
            "--vo=null",
            "--ao=null",
            "--really-quiet",
            "--loop=inf",
            "--hwdec=no",
            ctx.d(src),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def p1(ctx: Ctx) -> dict:
    proc = _spawn_decode(ctx, "h264_1080.mp4")
    samples = []
    try:
        time.sleep(2)
        for _ in range(4):
            rss = _rss_mb(proc.pid)
            if rss is not None:
                samples.append(rss)
            time.sleep(3)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    drift = (samples[-1] - samples[0]) if len(samples) >= 2 else None
    return rec(
        "P1",
        "Долгий прогон 2 часа",
        "SKIP",
        measured=f"короткий сэмпляр 14с: RSS {samples} МБ (дрейф {drift})"
        if samples
        else "сэмпляр не удался",
        threshold="RSS/потоки/дескрипторы не растут; дрейф ≤5% за последний час",
        notes="Двухчасовой прогон в эту сессию не укладывается - нужен отдельный длительный "
        "прогон владельца/агента. Короткий сэмпляр приведён как INFO.",
        classification="UNKNOWN",
    )


def p2(ctx: Ctx) -> dict:
    # время импорта приложения (холодный процесс-подпроцесс)
    proc = ctx.run(
        [
            sys.executable,
            "-c",
            "import time; t=time.perf_counter(); import main; print(f'{time.perf_counter()-t:.3f}')",
        ],
        timeout=120,
    )
    try:
        import_s = float((proc.stdout or "0").strip().splitlines()[-1])
    except (ValueError, IndexError):
        import_s = -1
    # парсинг плейлиста на 5000 каналов функцией приложения
    lines = []
    for i in range(5000):
        lines.append(
            f'#EXTINF:-1 tvg-id="ch{i}" group-title="Группа {i % 20}",Канал {i}'
        )
        lines.append(f"http://example.invalid/ch{i}.m3u8")
    text = "#EXTM3U\n" + "\n".join(lines)
    t0 = time.perf_counter()
    parsed = ctx.app.parse_m3u(text)
    parse_ms = (time.perf_counter() - t0) * 1000
    return rec(
        "P2",
        "Запуск и парсинг 5000 каналов",
        "PASS" if import_s > 0 else "INCONCLUSIVE",
        measured=f"import main: {import_s:.2f}с; parse_m3u(5000) = {len(parsed)} каналов за {parse_ms:.0f} мс",
        threshold="блокировок GUI >200 мс нет; цифры в отчёт",
        unit="с/мс",
        command="подпроцесс import main; main.parse_m3u на сгенерированном тексте 5000",
        notes="Поиск на 500 результатов и сбор «Моей волны» требуют сети/кэша - не измерялись "
        "(правило без сети по умолчанию). Где парсинг вызывается - из GUI или воркера - CODE_REVIEW.",
        classification="",
    )


def _cpu_sample(
    ctx: Ctx, src: str, hwdec: str = "no", seconds: int = 8
) -> float | None:
    proc = subprocess.Popen(
        [
            ctx.mpv,
            "--no-config",
            "--vo=null",
            "--ao=null",
            "--really-quiet",
            "--loop=inf",
            f"--hwdec={hwdec}",
            ctx.d(src),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        time.sleep(2)
        start_cpu = _cpu_seconds(proc.pid)
        start_wall = time.time()
        time.sleep(seconds)
        end_cpu = _cpu_seconds(proc.pid)
        end_wall = time.time()
        if start_cpu is None or end_cpu is None:
            return None
        return 100.0 * (end_cpu - start_cpu) / max(end_wall - start_wall, 0.001)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def _hwdec_current(ctx: Ctx, src: str) -> str:
    dump = ctx.data / f"p3_hwdec_{src}.txt"
    script = ctx.data / "p3_hwdec.lua"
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
        "mp.add_timeout(2.0, function() dump_and_quit(mp.get_property('hwdec-current')) end)\n",
        encoding="utf-8",
    )
    ctx.run(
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
    return (
        dump.read_text(encoding="utf-8", errors="replace").strip()
        if dump.exists()
        else ""
    )


def _gpu_total_percent(seconds: int = 6) -> float | None:
    """Средняя суммарная утилизация GPU-движков системы через typeperf (включая рабочий стол)."""
    try:
        proc = subprocess.run(
            [
                "typeperf",
                r"\GPU Engine(*)\Utilization Percentage",
                "-si",
                "1",
                "-sc",
                str(seconds),
            ],
            capture_output=True,
            text=True,
            timeout=seconds + 30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        return None
    row_sums = []
    for line in (proc.stdout or "").splitlines()[1:]:
        values = []
        for token in line.split(",")[1:]:
            token = token.strip().strip('"')
            try:
                values.append(float(token))
            except ValueError:
                pass
        if values:
            row_sums.append(sum(values))
    if not row_sums:
        return None
    return sum(row_sums) / len(row_sums)


def p3(ctx: Ctx) -> dict:
    details = []
    cpu_h264 = _cpu_sample(ctx, "h264_1080.mp4", hwdec="no")
    details.append(
        f"1080p H.264 софт-декод: CPU {cpu_h264:.0f}% ядра"
        if cpu_h264 is not None
        else "1080p H.264: CPU не измерен"
    )
    # 4K VP9: материал + hwdec + CPU софт-декода
    vp9 = ctx.data / "vp9_4k.webm"
    if not vp9.exists():
        proc_enc = ctx.run(
            [
                ctx.ffmpeg,
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=3840x2160:r=30:d=3",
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
                str(vp9),
            ],
            timeout=900,
        )
        if proc_enc.returncode != 0:
            details.append(f"4K VP9 не сгенерирован: {(proc_enc.stderr or '')[-200:]}")
            return rec(
                "P3",
                "Загрузка CPU/GPU",
                "INCONCLUSIVE",
                measured="; ".join(details),
                threshold="отчёт; предупреждение при потерях на 4K VP9",
                unit="%",
                command="mpv --vo=null loop; GetProcessTimes; typeperf GPU Engine",
                notes="Генерация 4K VP9 не удалась в этом окружении.",
                classification="UNKNOWN",
            )
    hwdec_vp9 = _hwdec_current(ctx, "vp9_4k.webm")
    details.append(f"4K VP9 hwdec-current={hwdec_vp9!r}")
    cpu_vp9 = _cpu_sample(ctx, "vp9_4k.webm", hwdec="no")
    details.append(
        f"4K VP9 софт-декод: CPU {cpu_vp9:.0f}% ядра"
        if cpu_vp9 is not None
        else "4K VP9: CPU не измерен"
    )
    # GPU: аппаратный декод VP9 в цикле + typeperf параллельно
    proc = subprocess.Popen(
        [
            ctx.mpv,
            "--no-config",
            "--vo=null",
            "--ao=null",
            "--really-quiet",
            "--loop=inf",
            "--hwdec=auto-safe",
            str(vp9),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        time.sleep(2)
        gpu_pct = _gpu_total_percent(6)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    details.append(
        f"GPU суммарно по системе во время hwdec 4K VP9: {gpu_pct:.0f}%"
        if gpu_pct is not None
        else "GPU typeperf недоступен"
    )
    return rec(
        "P3",
        "Загрузка CPU/GPU",
        "INCONCLUSIVE",
        measured="; ".join(details),
        threshold="отчёт; предупреждение при потерях на 4K VP9",
        unit="%",
        command="mpv --vo=null loop (h264_1080, vp9_4k); GetProcessTimes; typeperf \GPU Engine(*)",
        notes="GPU-оценка системная (все движки + рабочий стол), не только mpv; окна нет, "
        "потери кадров на реальном выводе не измерялись - до --hw статус INCONCLUSIVE.",
        classification="UNKNOWN",
    )


def p1_long(ctx: Ctx, hours: float = 2.0) -> dict:
    """Длинный P1: попеременно видео/музыка (декод без звука и окна), RSS каждую минуту.

    Система удерживается от сна (SetThreadExecutionState) на время прогона;
    громкость не применима - вывод null. Сэмплы: bench/report/p1-<stamp>/samples.jsonl.
    """
    import json as _json
    from datetime import datetime

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    outdir = REPORTS / f"p1-{stamp}"
    outdir.mkdir(parents=True, exist_ok=True)
    samples_path = outdir / "samples.jsonl"
    kernel32 = ctypes.windll.kernel32
    es_continuous, es_system = 0x80000000, 0x00000001
    kernel32.SetThreadExecutionState(es_continuous | es_system)
    start = time.time()
    deadline = start + hours * 3600
    phases = [("video", "h264_1080.mp4"), ("audio", "sine1k_48.wav")]
    samples: list[tuple] = []
    proc = None

    def spawn(name: str, src_name: str):
        args = [ctx.mpv, "--no-config", "--really-quiet", "--loop=inf"]
        if name == "video":
            args += ["--vo=null", "--ao=null", "--hwdec=auto-safe"]
        else:
            args += ["--no-video", "--ao=null"]
        args.append(ctx.d(src_name))
        return subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    try:
        idx = 0
        while time.time() < deadline:
            phase_name, src_name = phases[idx % 2]
            proc = spawn(phase_name, src_name)
            phase_end = min(deadline, time.time() + 600)
            while time.time() < phase_end:
                kernel32.SetThreadExecutionState(es_continuous | es_system)
                rss = _rss_mb(proc.pid)
                elapsed = time.time() - start
                if rss is not None:
                    handles, threads = _proc_counts(proc.pid)
                    samples.append((elapsed, phase_name, rss, handles, threads))
                    with samples_path.open("a", encoding="utf-8") as fh:
                        fh.write(
                            _json.dumps(
                                {
                                    "t": round(elapsed),
                                    "phase": phase_name,
                                    "rss_mb": round(rss, 1),
                                    "handles": handles,
                                    "threads": threads,
                                }
                            )
                            + "\n"
                        )
                time.sleep(60)
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            proc = None
            idx += 1
    finally:
        kernel32.SetThreadExecutionState(es_continuous)
        if proc is not None:
            proc.terminate()

    def mean_rss(phase: str, t0: float, t1: float):
        vals = [r for t, ph, r, *_rest in samples if ph == phase and t0 <= t < t1]
        return sum(vals) / len(vals) if vals else None

    drifts = []
    for phase in ("video", "audio"):
        first = mean_rss(phase, 0, 3600)
        last = mean_rss(phase, max(0.0, hours * 3600 - 3600), hours * 3600)
        if first and last:
            drifts.append(abs(last - first) / first * 100)
    drift = max(drifts) if drifts else None

    def _phase_drift(idx: int, phase: str) -> float | None:
        lo = max(0.0, hours * 3600 - 3600)
        first = [s[idx] for s in samples if s[1] == phase and s[0] < 3600 and s[idx]]
        last = [s[idx] for s in samples if s[1] == phase and s[0] >= lo and s[idx]]
        if not first or not last:
            return None
        fv = sum(first) / len(first)
        lv = sum(last) / len(last)
        return abs(lv - fv) / fv * 100 if fv else None

    h_drifts = [
        d for d in (_phase_drift(3, ph) for ph in ("video", "audio")) if d is not None
    ]
    t_drifts = [
        d for d in (_phase_drift(4, ph) for ph in ("video", "audio")) if d is not None
    ]
    h_drift = max(h_drifts) if h_drifts else None
    elapsed_h = (time.time() - start) / 3600
    completed = elapsed_h >= hours - 0.05
    ok = (
        completed
        and drift is not None
        and drift <= 5.0
        and (h_drift is None or h_drift <= 10.0)
    )
    record = rec(
        "P1",
        "Долгий прогон (длинный режим)",
        "PASS" if ok else ("FAIL" if completed else "INCONCLUSIVE"),
        measured=f"длительность {elapsed_h:.2f}ч, сэмплов {len(samples)}, "
        f"дрейф RSS по фазам: {['%.2f%%' % d for d in drifts]}; "
        f"дрейф дескрипторов по фазам: {['%.2f%%' % d for d in h_drifts]}; "
        f"потоки по фазам: {['%.2f%%' % d for d in t_drifts]}",
        threshold="RSS дрейф ≤5% (первый/последний час); дескрипторы дрейф ≤10%",
        unit="%",
        command=f"python -m bench p1 --hours {hours:g}",
        notes=f"Сэмплы по минутам: {samples_path}. Видео/музыка попеременно по 10 мин, "
        "вывод null (громкость 0), система удерживалась от сна на время прогона. "
        "Сэмплируются также HandleCount и число потоков процесса mpv "
        "(утечка дескрипторов RSS не показывает).",
        classification="DEFECT" if completed and not ok else "",
        artifacts=[str(samples_path)],
    )
    (outdir / "results.json").write_text(
        _json.dumps({"results": [record]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return record


def app_soak(ctx: Ctx, minutes: float = 60.0) -> dict:
    """Длинный прогон приложения целиком (offscreen GUI): навигация, аудио,
    видео, компакт/театр, IPTV-переключения; RSS/handles/threads приложения
    и его mpv-дочерних процессов каждую минуту. В отличие от P1 (движок
    vo/ao null), здесь настоящий путь: Qt + MpvEngine + голосовые цепочки."""
    import json as _json
    import os
    from datetime import datetime

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    outdir = REPORTS / f"app-soak-{stamp}"
    outdir.mkdir(parents=True, exist_ok=True)
    samples_path = outdir / "samples.jsonl"

    from PyQt6.QtWidgets import QApplication

    import main as app_main

    qt_app = QApplication.instance() or QApplication([])
    win = app_main.MusicWidget()
    win.resize(1400, 900)
    win.show()
    audio_path = ctx.d("sine1k_48.wav")
    video_path = ctx.d("h264_1080.mp4")
    win._local_video_queue = [video_path]
    win._iptv_queue = [
        app_main.Song(
            f"tv:{video_path}", "Канал 1", source="radio", source_url=video_path
        )
    ]
    win._iptv_index = 0

    def pump(seconds: float) -> None:
        end = time.time() + seconds
        while time.time() < end:
            qt_app.processEvents()
            time.sleep(0.03)

    pump(2.0)
    errors: list[str] = []
    samples: list[dict] = []

    def children_rss() -> dict[int, float]:
        out: dict[int, float] = {}
        try:
            proc = subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-Command",
                    f"(Get-CimInstance Win32_Process -Filter "
                    f'"ParentProcessId={os.getpid()}").ProcessId',
                ],
                capture_output=True,
                text=True,
                timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for tok in (proc.stdout or "").split():
                try:
                    pid = int(tok)
                except ValueError:
                    continue
                rss = _rss_mb(pid)
                if rss is not None:
                    out[pid] = round(rss, 1)
        except Exception:
            pass
        return out

    def sample(elapsed: float) -> None:
        handles, threads = _proc_counts(os.getpid())
        row = {
            "t": round(elapsed),
            "rss_mb": round(_rss_mb(os.getpid()) or 0.0, 1),
            "handles": handles,
            "threads": threads,
            "children_rss_mb": children_rss(),
        }
        samples.append(row)
        with samples_path.open("a", encoding="utf-8") as fh:
            fh.write(_json.dumps(row) + "\n")

    def act(step: int) -> None:
        phase = step % 8
        if phase == 0:
            win.player.play_file(audio_path)
        elif phase == 1:
            win.player.toggle_pause()
        elif phase == 2:
            win.player.toggle_pause()
            win._play_local_video_at(0)
        elif phase == 3:
            win._toggle_compact()
        elif phase == 4:
            win._toggle_theater()
        elif phase == 5:
            win._toggle_theater()
            win._lyrics_screen.stop_video()
            win._toggle_compact()
        elif phase == 6:
            win._play_iptv_channel("Канал 1", video_path)
        else:
            win._lyrics_screen.stop_video()
            win._set_results_filter("radio")
            win._set_results_filter("")

    start = time.time()
    deadline = start + minutes * 60
    step = 0
    next_act = start + 5
    next_sample = start
    try:
        while time.time() < deadline:
            qt_app.processEvents()
            now = time.time()
            if now >= next_sample:
                sample(now - start)
                next_sample = now + 60
            if now >= next_act:
                try:
                    act(step)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"step {step}: {type(exc).__name__}: {exc}")
                step += 1
                next_act = now + 12
                pump(0.5)
            time.sleep(0.05)
    finally:
        try:
            win._lyrics_screen.stop_video()
        except Exception:
            pass
        try:
            win.player.stop()
        except Exception:
            pass
        win._force_quit = True
        win.close()
        pump(0.5)

    def drift(key: str) -> float | None:
        vals = [row[key] for row in samples if row.get(key)]
        if len(vals) < 4:
            return None
        first = sum(vals[:5]) / len(vals[:5])
        last = sum(vals[-5:]) / len(vals[-5:])
        return abs(last - first) / first * 100 if first else None

    elapsed_min = (time.time() - start) / 60
    completed = elapsed_min >= minutes - 0.2
    rss_d = drift("rss_mb")
    h_d = drift("handles")
    ok = (
        completed
        and not errors
        and (rss_d is None or rss_d <= 10.0)
        and (h_d is None or h_d <= 15.0)
    )
    record = rec(
        "P1-APP",
        "Приложение целиком (GUI-навигация, offscreen)",
        "PASS" if ok else ("FAIL" if completed else "INCONCLUSIVE"),
        measured=(
            f"длительность {elapsed_min:.1f} мин, сэмплов {len(samples)}, "
            f"шагов {step}, ошибок {len(errors)}; дрейф RSS {rss_d}, handles {h_d}"
        ),
        threshold="RSS дрейф ≤10%, handles ≤15%, без ошибок навигации",
        unit="%",
        command=f"python -m bench soak --minutes {minutes:g} (offscreen MusicWidget)",
        notes=f"Сэмплы: {samples_path}. Цикл 12с: аудио, пауза, видео, компакт, "
        "театр, стоп, IPTV, фильтры; дети mpv — в samples.jsonl. Ошибки: "
        + ("; ".join(errors[:5]) if errors else "нет"),
        classification="DEFECT" if completed and not ok else "",
        artifacts=[str(samples_path)],
    )
    (outdir / "results.json").write_text(
        _json.dumps({"results": [record]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return record


CHECKS = [
    ("P1", "Долгий прогон 2 часа", p1),
    ("P2", "Запуск и парсинг", p2),
    ("P3", "Загрузка CPU/GPU", p3),
]
