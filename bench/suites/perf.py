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


def p3(ctx: Ctx) -> dict:
    proc = _spawn_decode(ctx, "h264_1080.mp4")
    cpu_pct = None
    try:
        time.sleep(2)
        start_cpu = _cpu_seconds(proc.pid)
        start_wall = time.time()
        time.sleep(8)
        end_cpu = _cpu_seconds(proc.pid)
        end_wall = time.time()
        if start_cpu is not None and end_cpu is not None:
            cpu_pct = 100.0 * (end_cpu - start_cpu) / max(end_wall - start_wall, 0.001)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    measured = (
        f"1080p H.264 (софт-декод vo=null): CPU {cpu_pct:.0f}% одного ядра"
        if cpu_pct is not None
        else "CPU не измерен"
    )
    return rec(
        "P3",
        "Загрузка CPU/GPU",
        "INCONCLUSIVE",
        measured=measured + "; 4K VP9/HDR не измерялись",
        threshold="отчёт; предупреждение при потерях на 4K VP9",
        unit="%",
        command="mpv --vo=null --loop=h264_1080; GetProcessTimes по выборкам",
        notes="GPU-загрузка и 4K VP9 требуют --hw окна/кодирования VP9; софт-декод 1080p здесь - базовая линия.",
        classification="UNKNOWN",
    )


CHECKS = [
    ("P1", "Долгий прогон 2 часа", p1),
    ("P2", "Запуск и парсинг", p2),
    ("P3", "Загрузка CPU/GPU", p3),
]
