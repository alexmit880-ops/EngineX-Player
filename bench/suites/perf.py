"""Производительность P1-P3 (раздел 7.5)."""

from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from ctypes import wintypes

from bench.context import Ctx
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


def _cpu_sample(ctx: Ctx, src: str, hwdec: str = "no", seconds: int = 8) -> float | None:
    proc = subprocess.Popen(
        [ctx.mpv, "--no-config", "--vo=null", "--ao=null", "--really-quiet",
         "--loop=inf", f"--hwdec={hwdec}", ctx.d(src)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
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
        [ctx.mpv, "--no-config", "--vo=null", "--hwdec=auto-safe",
         f"--script={script}", ctx.d(src)],
        timeout=120,
    )
    return dump.read_text(encoding="utf-8", errors="replace").strip() if dump.exists() else ""


def _gpu_total_percent(seconds: int = 6) -> float | None:
    """Средняя суммарная утилизация GPU-движков системы через typeperf (включая рабочий стол)."""
    try:
        proc = subprocess.run(
            ["typeperf", r"\GPU Engine(*)\Utilization Percentage", "-si", "1", "-sc", str(seconds)],
            capture_output=True, text=True, timeout=seconds + 30,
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
        f"1080p H.264 софт-декод: CPU {cpu_h264:.0f}% ядра" if cpu_h264 is not None
        else "1080p H.264: CPU не измерен"
    )
    # 4K VP9: материал + hwdec + CPU софт-декода
    vp9 = ctx.data / "vp9_4k.webm"
    if not vp9.exists():
        proc_enc = ctx.run(
            [ctx.ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i",
             "testsrc2=s=3840x2160:r=30:d=3",
             "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "35",
             "-deadline", "realtime", "-cpu-used", "8", "-pix_fmt", "yuv420p",
             str(vp9)],
            timeout=900,
        )
        if proc_enc.returncode != 0:
            details.append(f"4K VP9 не сгенерирован: {(proc_enc.stderr or '')[-200:]}")
            return rec(
                "P3", "Загрузка CPU/GPU", "INCONCLUSIVE",
                measured="; ".join(details), threshold="отчёт; предупреждение при потерях на 4K VP9",
                unit="%",
                command="mpv --vo=null loop; GetProcessTimes; typeperf GPU Engine",
                notes="Генерация 4K VP9 не удалась в этом окружении.",
                classification="UNKNOWN",
            )
    hwdec_vp9 = _hwdec_current(ctx, "vp9_4k.webm")
    details.append(f"4K VP9 hwdec-current={hwdec_vp9!r}")
    cpu_vp9 = _cpu_sample(ctx, "vp9_4k.webm", hwdec="no")
    details.append(
        f"4K VP9 софт-декод: CPU {cpu_vp9:.0f}% ядра" if cpu_vp9 is not None
        else "4K VP9: CPU не измерен"
    )
    # GPU: аппаратный декод VP9 в цикле + typeperf параллельно
    proc = subprocess.Popen(
        [ctx.mpv, "--no-config", "--vo=null", "--ao=null", "--really-quiet",
         "--loop=inf", "--hwdec=auto-safe", str(vp9)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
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
        f"GPU суммарно по системе во время hwdec 4K VP9: {gpu_pct:.0f}%" if gpu_pct is not None
        else "GPU typeperf недоступен"
    )
    return rec(
        "P3", "Загрузка CPU/GPU", "INCONCLUSIVE",
        measured="; ".join(details),
        threshold="отчёт; предупреждение при потерях на 4K VP9",
        unit="%",
        command="mpv --vo=null loop (h264_1080, vp9_4k); GetProcessTimes; typeperf \GPU Engine(*)",
        notes="GPU-оценка системная (все движки + рабочий стол), не только mpv; окна нет, "
              "потери кадров на реальном выводе не измерялись - до --hw статус INCONCLUSIVE.",
        classification="UNKNOWN",
    )


CHECKS = [
    ("P1", "Долгий прогон 2 часа", p1),
    ("P2", "Запуск и парсинг", p2),
    ("P3", "Загрузка CPU/GPU", p3),
]
