"""Раздел «Загруженные»: файлы аудио-кэша + метаданные из журнала."""

import os
import time

import main


def _touch(path, mtime):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * 16)
    os.utime(path, (mtime, mtime))


def test_downloaded_songs_metadata_order_and_dedupe(tmp_path):
    cache = tmp_path / "audio_cache"
    _touch(cache / "stemA.webm", 1000)
    _touch(cache / "stemA.m4a", 3000)  # новее — должен выиграть
    _touch(cache / "stemB.mp3", 2000)
    _touch(cache / "notes.txt", 4000)  # не медиа — игнор

    events = main.EventLog(tmp_path / "events.db")
    song_b = main.Song(
        video_id="stemB", title="B Song", artists="Artist B", source="youtube"
    )
    events.add(song_b, "complete", played_ms=200000, duration_ms=200000)
    song_a = main.Song(
        video_id="stemA", title="A Song", artists="Artist A", source="rutube"
    )
    events.add(song_a, "play")

    songs = main.downloaded_songs(cache_dir=cache, events_db=events.path)
    assert [s.video_id for s in songs] == ["stemA", "stemB"]  # новые сверху
    a, b = songs
    assert a.title == "A Song" and a.artists == "artist a"
    assert a.source == "url"
    assert a.source_url.endswith("stemA.m4a")  # дедуп: свежий файл стебля
    assert b.title == "B Song" and b.duration == "3:20"
    assert b.source_url.endswith("stemB.mp3")


def test_downloaded_songs_without_db_and_empty_dir(tmp_path):
    cache = tmp_path / "audio_cache"
    assert main.downloaded_songs(cache_dir=cache, events_db=tmp_path / "no.db") == []
    _touch(cache / "orphan1.webm", time.time())
    songs = main.downloaded_songs(cache_dir=cache, events_db=tmp_path / "no.db")
    assert len(songs) == 1
    assert songs[0].video_id == "orphan1"
    assert songs[0].title == "orphan1"
    assert songs[0].source_url.endswith("orphan1.webm")
