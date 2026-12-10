"""Проверки субтитров S1-S5 (раздел 7.3): функции приложения + дымовой рендер."""

from __future__ import annotations

import re
import subprocess
import time

import numpy as np

from bench.context import Ctx
from bench.records import rec


def _dialogues(ass: str) -> list[str]:
    return [ln for ln in ass.splitlines() if ln.startswith("Dialogue:")]


def _dialogue_text(line: str) -> str:
    marker = "0,0,0,,"
    idx = line.find(marker)
    return line[idx + len(marker) :] if idx >= 0 else line


def s1(ctx: Ctx) -> dict:
    app = ctx.app
    cues = app.normalize_cues([(1.0, "Первая строка"), (2.5, "Вторая строка")])
    ass = app.build_ass(cues, 1280, 720, karaoke=False)
    lines = _dialogues(ass)
    exact = (
        len(lines) == 2
        and "0:00:01.00" in lines[0]
        and "0:00:02.50" in lines[1]
        and "{\\fad(150,150)}" in lines[0]
    )
    # дымовой рендер: кадр внутри реплики против кадра вне её
    smoke_cues = [(1.0, 2.0, "Timed line")]
    smoke_path = ctx.data / "s1_smoke.ass"
    smoke_path.write_text(
        app.build_ass(smoke_cues, 640, 360, karaoke=False), encoding="utf-8"
    )

    def bright_at(start: float) -> int:
        outdir, _ = ctx.mpv_vo_image(
            ctx.d("black30.mp4"),
            frames=1,
            start=start,
            tag="s1smoke",
            extra=(f"--sub-file={smoke_path}",),
        )
        pngs = sorted(outdir.glob("*.png"))
        if not pngs:
            return -1
        proc = subprocess.run(
            [
                ctx.ffmpeg,
                "-v",
                "error",
                "-i",
                str(pngs[0]),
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
        if len(img) < 640 * 360:
            return -1
        img = img[: 640 * 360].reshape(360, 640)
        return int(np.sum(img[240:, :] > 100))

    inside = bright_at(1.5)
    outside = bright_at(0.3)
    smoke_ok = inside > 0 and outside == 0
    ok = exact and smoke_ok
    return rec(
        "S1",
        "Тайминги субтитров",
        "PASS" if ok else "FAIL",
        measured=f"ASS-строки точны: {exact}; дымовой рендер: внутри реплики ярких пикселей снизу {inside}, вне {outside}",
        threshold="появление/исчезновение ±40 мс (здесь: точность строк + присутствие в кадре)",
        unit="мс",
        command="main.normalize_cues + main.build_ass; mpv --vo=image --sub-file на границах",
        notes="Точность ±40 мс на границах проверяем присутствием текста в кадрах до/внутри реплики; "
        "по-кадровая граница fade (150 мс) - визуальный профиль ASS-тегов \\fad.",
        classification="DEFECT" if not ok else "",
    )


NASTY = [
    "{\\an8}верхний текст",
    "фигурные {скобки} в тексте",
    "обратная черта в конце\\",
    "\\N литеральный перед ней",
    "эмодзи 🎵 и нота 𝄞",
    "иврит שלום עולם справа налево",
    "японский こんにちは世界",
    "очень " + "длинная " * 40 + "строка",
    "",
    "{\\pos(10,10)}подмена позиции",
]


def s2(ctx: Ctx) -> dict:
    app = ctx.app
    allowed = re.compile(r"\{\\(fad\([^)]*\)|kf\d+)\}")
    problems = []
    for karaoke in (False, True):
        cues = [
            (float(i), float(i) + 0.9, text) for i, text in enumerate(NASTY) if text
        ]
        ass = app.build_ass(cues, 1280, 720, karaoke=karaoke)
        for line in _dialogues(ass):
            text = _dialogue_text(line)
            stripped = allowed.sub("", text)
            if "{" in stripped or "}" in stripped:
                problems.append(f"karaoke={karaoke}: {stripped[:60]!r}")
    # рендер на настоящем libass: экранированный текст обязан остаться видимым
    smoke_path = ctx.data / "s2_smoke.ass"
    smoke_path.write_text(
        app.build_ass(
            [(1.0, 2.0, "a{b}c {\\pos(10,10)}WORD")], 640, 360, karaoke=False
        ),
        encoding="utf-8",
    )
    outdir, _ = ctx.mpv_vo_image(
        ctx.d("black30.mp4"),
        frames=1,
        start=1.5,
        tag="s2smoke",
        extra=(f"--sub-file={smoke_path}",),
    )
    pngs = sorted(outdir.glob("*.png"))
    bright = -1
    if pngs:
        proc = subprocess.run(
            [
                ctx.ffmpeg,
                "-v",
                "error",
                "-i",
                str(pngs[0]),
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
        if len(img) >= 640 * 360:
            bright = int(np.sum(img[: 640 * 360].reshape(360, 640)[240:, :] > 100))
    # 1000 строк: время сборки и отсутствие падений
    big = [(float(i), float(i) + 0.5, f"строка номер {i}") for i in range(1000)]
    t0 = time.perf_counter()
    ass_big = app.build_ass(big, 1920, 1080)
    build_ms = (time.perf_counter() - t0) * 1000
    n_lines = len(_dialogues(ass_big))
    ok = not problems and n_lines == 1000 and bright > 0
    return rec(
        "S2",
        "Экранирование опасных текстов",
        "PASS" if ok else "FAIL",
        measured=(
            f"внедрение override-тегов найдено: {problems or 'нет'}; "
            f"рендер libass: ярких пикселей текста {bright}; "
            f"1000 реплик собрано за {build_ms:.0f} мс (строк {n_lines})"
        ),
        threshold="нет внедрения тегов; нет падений; { } \\ из текста не становятся ASS-управлением; текст виден в рендере",
        unit="-",
        command="main.build_ass по набору враждебных строк (karaoke вкл/выкл) + mpv --vo=image --sub-file",
        notes="main._escape_ass_text заменяет { } \\ полноширинными глифами (｛｝＼) до сборки; "
        "служебные \\fad/\\kf и ASS-разрывы строк не затронуты.",
        classification="DEFECT" if not ok else "",
    )


def s3(ctx: Ctx) -> dict:
    app = ctx.app
    # синтетические «накатывающиеся» автосубтитры: каждая реплика добавляет слово
    words = [f"слово{i}" for i in range(60)]
    cues = []
    for i in range(len(words)):
        text = " ".join(words[: i + 1])
        cues.append((i * 1.0, i * 1.0 + 0.95, text))
    merged = app.merge_rolling_captions(cues)
    merged_words = " ".join(t for _s, _e, t in merged).split()
    preserved = len(set(merged_words) & set(words)) / len(words) * 100
    dupes = sum(1 for a, b in zip(merged, merged[1:], strict=False) if a[2] == b[2])
    overlaps = sum(
        1 for a, b in zip(merged, merged[1:], strict=False) if a[1] > b[0] + 1e-9
    )
    # финальный ASS (путь субтитров ролика, без караоке): строки после \N
    ass = app.build_ass(merged, 1280, 720, karaoke=False)
    long_lines = 0
    multi = 0
    for line in _dialogues(ass):
        parts = _dialogue_text(line).split("\\N")
        if len(parts) > 2:
            multi += 1
        if any(len(p) > 42 for p in parts):
            long_lines += 1
    ok = (
        preserved >= 98
        and dupes == 0
        and overlaps == 0
        and long_lines == 0
        and multi == 0
    )
    return rec(
        "S3",
        "Нормализатор автосубтитров",
        "PASS" if ok else "FAIL",
        measured=f"сохранено слов {preserved:.1f}%, дублей {dupes}, пересечений {overlaps}, "
        f"реплик длиннее 42 символов {long_lines}, реплик >2 строк {multi}",
        threshold="нет дублей/пересечений; ≤2 строк по ≤42 символа; ≥98% слов",
        unit="%",
        command="main.merge_rolling_captions на синтетических накатывающихся субтитрах + build_ass",
        notes="Путь текста песни (normalize_cues) переносит по 42 символа (_wrap_ass), а путь "
        "субтитров ролика (merge_rolling_captions -> build_ass karaoke=False) переноса не делает.",
        classification="DEFECT" if not ok else "",
    )


def s4(ctx: Ctx) -> dict:
    """Фикстуры без сети: подменяем requests.get, гоняем настоящий lookup_lrclib."""
    app = ctx.app

    class Resp:
        def __init__(self, items):
            self._items = items

        def raise_for_status(self):
            return None

        def json(self):
            return self._items

    def run_case(first_items, second_items, artist, title, duration_s):
        def fake_get(*a, **k):
            params = k.get("params") or {}
            return Resp(first_items if "artist_name" in params else second_items)

        original = app.requests.get
        app.requests.get = fake_get
        try:
            return app.lookup_lrclib(artist, title, duration_s)
        finally:
            app.requests.get = original

    def item(duration, artist_name="Artist", track="Song", moment="00:10.00", line="Строка"):
        return {
            "syncedLyrics": f"[{moment}]{line}",
            "artistName": artist_name,
            "trackName": track,
            "duration": duration,
        }

    cases = [
        ("точное совпадение", [item(201)], [], "Artist", "Song", 200, [(10.0, "Строка")]),
        ("длительность +60с", [item(260)], [item(260)], "Artist", "Song", 200, []),
        ("чужой артист", [item(200, "Other")], [item(200, "Other")], "Artist", "Song", 200, []),
        ("чужое название", [item(200, track="Other Song")], [item(200, track="Other Song")], "Artist", "Song", 200, []),
        ("спасение по названию", [], [item(199)], "Artist", "Song", 200, [(10.0, "Строка")]),
        ("slowed x1.5", [item(200)], [], "Artist", "Song (Slowed Down)", 300, [(15.0, "Строка")]),
        ("sped x0.5", [item(200)], [], "Artist", "Song (Sped Up)", 100, [(5.0, "Строка")]),
        ("slowed абсурд x4.5", [item(200)], [item(200)], "Artist", "Song (Slowed Down)", 900, []),
        ("без длительности у трека артист ок", [item(200)], [], "Artist", "Song", 0, [(10.0, "Строка")]),
    ]
    details = []
    ok = True
    for name, first_items, second_items, artist, title, duration_s, expected in cases:
        got = run_case(first_items, second_items, artist, title, duration_s)
        good = got == expected
        ok = ok and good
        details.append(f"{name}: {'OK' if good else f'ОЖИД {expected} ПОЛУЧ {got}'}")
    return rec(
        "S4",
        "Правила приёма текстов LRCLIB",
        "PASS" if ok else "FAIL",
        level="MEASURED",
        measured="; ".join(details),
        threshold="отброс при расхождении длительности >3с или чужом артисте/названии; slowed/sped - пересчёт по отношению длительностей или отказ",
        unit="-",
        command="фикстуры с подменой requests.get -> main.lookup_lrclib (без сети)",
        notes="Запрос по одному названию остался запасным, но проходит ту же строгую валидацию.",
        classification="DEFECT" if not ok else "",
    )


def s5(ctx: Ctx) -> dict:
    app = ctx.app
    rows = []
    ok = True
    for h in (360, 720, 1080, 1440, 2160):
        cues = [(0.0, 1.0, "Проверка")]
        ass = app.build_ass(cues, 1280, h, karaoke=False)
        m = re.search(r"Default,Arial,(\d+),", ass)
        font = int(m.group(1)) if m else -1
        pct = 100.0 * font / h
        margin_pct = 100.0 * 48 / h
        good = 4.0 <= pct <= 5.0
        ok = ok and good
        rows.append(
            f"высота {h}: шрифт {font}px = {pct:.2f}%, MarginV 48 = {margin_pct:.1f}% высоты"
        )
    return rec(
        "S5",
        "Положение и масштаб субтитров",
        "PASS" if ok else "FAIL",
        level="MEASURED",
        measured="; ".join(rows),
        threshold="шрифт ~4–5% высоты кадра; внутри безопасной зоны 5%",
        unit="%",
        command="main.build_ass для высот 360..2160 (функция, без рендера)",
        notes="PlayResX/Y = размер видео из аргументов build_ass, поэтому libass масштабирует "
        "пропорционально кадру в любом окне (включая компакт). MarginV фиксирован 48 в единицах "
        "PlayRes - его доля растёт на малых кадрах.",
        classification="LIMITATION" if not ok else "",
    )


CHECKS = [
    ("S1", "Тайминги субтитров", s1),
    ("S2", "Экранирование текстов", s2),
    ("S3", "Нормализатор автосубтитров", s3),
    ("S4", "Правила приёма LRCLIB", s4),
    ("S5", "Положение и масштаб", s5),
]
