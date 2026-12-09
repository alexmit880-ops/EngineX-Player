"""Расширенный аудит всех режимов EngineX Player (временный скрипт)."""

from __future__ import annotations

import os
import subprocess
import time
import traceback
from pathlib import Path

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication

import main

FFMPEG = r"C:\ffmpeg\bin\ffmpeg.exe"
TEMP = Path(os.environ["TEMP"])
VIDEO = TEMP / "audit_video.mp4"
VIDEO2 = TEMP / "audit_video2.mp4"
AUDIO = TEMP / "audit_audio.wav"
results: list[str] = []


def check(name: str, func) -> None:
    try:
        ok, detail = func()
        results.append(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
    except Exception as exc:
        results.append(f"ERROR {name}  {type(exc).__name__}: {exc}")
        results.append(traceback.format_exc(limit=3))


app = QApplication([])
win = main.MusicWidget()
win.resize(1400, 900)
win.show()


def pump(seconds: float) -> None:
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.03)


def wait(condition, seconds: float) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if condition():
            return True
        app.processEvents()
        time.sleep(0.05)
    return condition()


def setup_media() -> None:
    subprocess.run(
        [
            FFMPEG,
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=640x360:rate=24:duration=12",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=12",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            str(VIDEO),
        ],
        check=True,
    )
    subprocess.run(
        [
            FFMPEG,
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=640x360:rate=24:duration=12",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=550:duration=12",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            str(VIDEO2),
        ],
        check=True,
    )
    subprocess.run(
        [
            FFMPEG,
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=330:duration=20",
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(AUDIO),
        ],
        check=True,
    )


setup_media()
pump(1.0)
screen = win._lyrics_screen


# ---------------------------------------------------------------- видео и очередь
def video_queue():
    win._local_video_queue = [str(VIDEO), str(VIDEO2)]
    win._play_local_video_at(0)
    ok = wait(
        lambda: screen._video_active and screen._mpv and screen._mpv.position_ms() > 0,
        15,
    )
    first = win.current_song.title if win.current_song else None
    win._next()
    pump(1.0)
    second = win.current_song.title if win.current_song else None
    win._prev()
    pump(1.0)
    back = win.current_song.title if win.current_song else None
    return (
        ok
        and first == "audit_video"
        and second == "audit_video2"
        and back == "audit_video",
        (f"{first}->{second}->{back}"),
    )


check("видео: очередь папки и стрелки", video_queue)


def video_stop():
    win._lyrics_screen.stop_video()
    pump(0.5)
    return not screen._video_active, f"active={screen._video_active}"


check("видео: остановка", video_stop)


def audio_play():
    player = win.player
    ok = player.play_file(str(AUDIO))
    pump(2.5)
    pos1 = player.position_ms()
    pump(1.2)
    pos2 = player.position_ms()
    player.toggle_pause()
    pump(0.6)
    paused1 = player.position_ms()
    pump(1.0)
    paused2 = player.position_ms()
    player.toggle_pause()
    pump(0.5)
    player.stop()
    return (
        ok and pos2 > pos1 and abs(paused2 - paused1) < 400,
        f"advance {pos1}->{pos2}, paused {paused1}->{paused2}",
    )


check("звук: играет, пауза держит позицию", audio_play)


def source_switch():
    """Песня -> видео: музыка должна остановиться."""
    player = win.player
    player.play_file(str(AUDIO))
    pump(1.5)
    before = player.is_playing
    win._local_video_queue = [str(VIDEO)]
    win._play_local_video_at(0)
    wait(lambda: screen._video_active, 15)
    pump(0.5)
    after = player.is_playing
    win._lyrics_screen.stop_video()
    pump(0.4)
    return before and not after, f"music {before} -> {after}"


check("смена источника: музыка глохнет под видео", source_switch)


def video_process_alive():
    """После стопа видео процесс mpv не убивается (иначе следующий ролик без звука)."""
    win._local_video_queue = [str(VIDEO)]
    win._play_local_video_at(0)
    wait(lambda: screen._video_active, 15)
    pid1 = screen._mpv._process.pid if screen._mpv and screen._mpv._process else None
    win._lyrics_screen.stop_video()
    pump(0.5)
    win._play_local_video_at(0)
    wait(lambda: screen._video_active, 15)
    pid2 = screen._mpv._process.pid if screen._mpv and screen._mpv._process else None
    win._lyrics_screen.stop_video()
    pump(0.4)
    return pid1 is not None and pid1 == pid2, f"pid {pid1} -> {pid2}"


check("видео: процесс mpv переиспользуется", video_process_alive)


# ---------------------------------------------------------------- компакт и театр
def compact_cycles():
    sizes = []
    for _ in range(6):
        win._toggle_compact()
        pump(0.4)
        sizes.append((win.width(), win.height()))
        win._toggle_compact()
        pump(0.4)
        sizes.append((win.width(), win.height()))
    compact = {s for s in sizes[0::2]}
    full = {s for s in sizes[1::2]}
    return len(compact) == 1 and len(full) == 1, f"compact={compact} full={full}"


check("компакт: 6 циклов без дрейфа", compact_cycles)


def compact_video():
    win._local_video_queue = [str(VIDEO)]
    win._play_local_video_at(0)
    wait(lambda: screen._video_active, 15)
    win._toggle_compact()
    pump(1.2)
    size_video = (win.width(), win.height())
    win._toggle_compact()
    pump(0.6)
    win._lyrics_screen.stop_video()
    pump(0.6)
    win._toggle_compact()
    pump(0.8)
    size_audio = (win.width(), win.height())
    win._toggle_compact()
    pump(0.6)
    return size_video[1] == 360 and size_audio[
        1
    ] == 200, f"video={size_video} audio={size_audio}"


check("компакт: размеры под видео и звук", compact_video)


def theater():
    win._local_video_queue = [str(VIDEO)]
    win._play_local_video_at(0)
    wait(lambda: screen._video_active, 15)
    win._toggle_compact()
    pump(0.8)
    win._toggle_theater()
    pump(1.8)
    entered = win.isFullScreen()
    win._toggle_theater()
    pump(1.2)
    exited = not win.isFullScreen()
    win._lyrics_screen.stop_video()
    pump(0.4)
    return entered and exited, f"entered={entered} exited={exited}"


check("театр: из компакта и обратно", theater)


# ---------------------------------------------------------------- радио, IPTV
def stations():
    win._station_queue = [
        main.Song(
            f"radio:s{i}",
            f"Станция {i}",
            source="radio",
            source_url=f"https://ice1.somafm.com/lush-128-mp3",
        )
        for i in range(3)
    ]
    win._station_index = 0
    win.current_song = win._station_queue[0]
    win._next()
    pump(0.3)
    a = win._station_index
    win._prev()
    pump(0.3)
    b = win._station_index
    win.player.stop()
    return a == 1 and b == 0, f"next idx={a}, prev idx={b}"


check("радио: переключение станций", stations)


def iptv_step():
    win._iptv_queue = [
        main.Song(f"tv:{VIDEO}", "Канал 1", source="radio", source_url=str(VIDEO)),
        main.Song(f"tv:{VIDEO2}", "Канал 2", source="radio", source_url=str(VIDEO2)),
    ]
    win._iptv_index = 0
    win._play_iptv_channel("Канал 1", str(VIDEO))
    wait(lambda: screen._video_active, 15)
    win._next()
    pump(1.2)
    index = win._iptv_index
    title = win.current_song.title if win.current_song else None
    win._lyrics_screen.stop_video()
    pump(0.4)
    return index == 1 and title == "Канал 2", f"index={index} title={title}"


check("IPTV: стрелки по каналам", iptv_step)


# ---------------------------------------------------------------- списки
def filters():
    view = win.list_results
    view.clear()
    view.add_song(main.Song("m1", "Музыка"))
    view.add_song(main.Song("r1", "Радио", source="radio"))
    win._set_results_filter("radio")
    count_radio = view.count()
    win._set_results_filter("tv")
    placeholder = view.item(0).text() if view.count() else ""
    view._on_item_clicked(view.item(0)) if view.count() else None
    win._set_results_filter("")
    count_all = view.count()
    return (
        count_radio == 1 and "ничего не найдено" in placeholder and count_all == 2,
        f"radio={count_radio}, placeholder={placeholder[:24]!r}, all={count_all}",
    )


check("списки: фильтр типа и заглушка", filters)


def sorting():
    view = win.list_results
    view.clear()
    for title in ("Zebra", "Alpha", "Middle"):
        view.add_song(main.Song(title, title))
    view.set_sort("title")
    order = [view.itemWidget(view.item(i)).title.text() for i in range(view.count())]
    view.set_sort("")
    return order == ["Alpha", "Middle", "Zebra"], f"{order}"


check("списки: сортировка А-Я", sorting)


# ---------------------------------------------------------------- журнал и сохранение
def event_log():
    song = main.Song("audit-log", "Запись", artists="Аудит")
    event_id = win._events.start(song, 1000, via="artist:Аудит")
    win._events.finish(event_id, 200)
    counts = win._events.counts()
    return counts.get("skip", 0) >= 1, f"counts={counts}"


check("журнал: запись с via", event_log)


def save_media():
    import shutil
    import tempfile

    folder = Path(tempfile.mkdtemp())
    source = folder / "source.mp3"
    source.write_bytes(b"data")
    target = folder / "saved.mp3"
    main.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(target), ""))
    win._current_file = str(source)
    win.current_song = main.Song("save-1", "Сохранение")
    win._save_current_media()
    app.processEvents()
    ok = target.exists() and target.read_bytes() == b"data"
    shutil.rmtree(folder, ignore_errors=True)
    return ok, f"saved={ok}"


check("сохранение: локальный файл копируется", save_media)


# ---------------------------------------------------------------- субтитры
def subtitles():
    cues = main.normalize_cues([(1.0, "Первая строка"), (4.0, "Вторая")])
    ass = main.build_ass(cues, 1280, 720)
    return (
        ass.count("Dialogue:") == 2 and "\\kf" in ass,
        f"cues={len(cues)} dialogues={ass.count('Dialogue:')}",
    )


check("субтитры: ASS собирается", subtitles)

# ---------------------------------------------------------------- итоги
win._lyrics_screen.stop_video()
win.player.stop()
if hasattr(win.player, "close"):
    win.player.close()
win._force_quit = True
win.close()
pump(0.3)
lines = [line for line in results if line.startswith(("PASS", "FAIL", "ERROR"))]
Path("audit_report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("\n".join(lines))
