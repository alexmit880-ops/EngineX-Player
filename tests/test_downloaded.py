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
    events.add(song_b, "like")  # like без duration не затирает длительность
    song_a = main.Song(
        video_id="stemA", title="A Song", artists="Artist A", source="rutube"
    )
    events.add(song_a, "play")

    songs = main.downloaded_songs(cache_dir=cache, events_db=events.path)
    assert [s.video_id for s in songs] == ["stemA", "stemB"]  # новые сверху
    a, b = songs
    assert a.title == "A Song" and a.artists == "artist a"
    assert a.source == "rutube"  # исходный источник сохранён (как у оригинала)
    assert a.source_url.endswith("stemA.m4a")  # дедуп: свежий файл стебля
    assert b.title == "B Song" and b.duration == "3:20"
    assert b.source == "youtube"
    assert b.source_url.endswith("stemB.mp3")


def test_downloaded_songs_without_db_and_empty_dir(tmp_path):
    cache = tmp_path / "audio_cache"
    assert main.downloaded_songs(cache_dir=cache, events_db=tmp_path / "no.db") == []
    _touch(cache / "orphan1.webm", time.time())
    songs = main.downloaded_songs(cache_dir=cache, events_db=tmp_path / "no.db")
    assert len(songs) == 1
    assert songs[0].video_id == "orphan1"
    assert songs[0].title == "orphan1"
    assert songs[0].source == "local"
    assert songs[0].source_url.endswith("orphan1.webm")


def test_downloaded_songs_uses_full_audio_cache_exts(tmp_path):
    """Мультиплексные mp4/mkv из кэша Rutube тоже видны в «Загруженных»."""
    cache = tmp_path / "audio_cache"
    _touch(cache / "rt1.mp4", 1000)
    events = main.EventLog(tmp_path / "events.db")
    events.add(
        main.Song(video_id="rt1", title="Rutube Song", artists="RT", source="rutube"),
        "complete",
        played_ms=60000,
        duration_ms=60000,
    )
    songs = main.downloaded_songs(cache_dir=cache, events_db=events.path)
    assert [s.video_id for s in songs] == ["rt1"]
    assert songs[0].source == "rutube"
    assert songs[0].source_url.endswith("rt1.mp4")


def test_downloaded_songs_maps_safe_name_with_edge_underscore(tmp_path):
    """safe_name срезает крайние «_»: метаданные всё равно находятся."""
    cache = tmp_path / "audio_cache"
    _touch(cache / "abc123.webm", 1000)
    events = main.EventLog(tmp_path / "events.db")
    events.add(
        main.Song(video_id="_abc123", title="Edge ID", artists="X", source="youtube"),
        "complete",
        duration_ms=95000,
    )
    songs = main.downloaded_songs(cache_dir=cache, events_db=events.path)
    assert len(songs) == 1
    assert songs[0].video_id == "_abc123"  # исходный id сохранён
    assert songs[0].title == "Edge ID"
    assert songs[0].source == "youtube"
    assert songs[0].source_url.endswith("abc123.webm")


def test_download_audio_missing_local_cache_redownloads_by_id(tmp_path, monkeypatch):
    """Если локальный кэш удалён, трек качается заново по id, а не по пути."""
    calls = {}

    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, urls):
            calls["urls"] = list(urls)
            (tmp_path / "vid123.mp3").write_bytes(b"mp3")

    monkeypatch.setattr(main, "_HAS_YTDLP", True)
    monkeypatch.setattr(main.yt_dlp, "YoutubeDL", FakeYDL)
    monkeypatch.setattr(main, "_find_ffmpeg", lambda: None)
    missing = tmp_path / "gone.mkv"
    path = main.download_audio("vid123", str(tmp_path), str(missing), source="rutube")
    assert path == str(tmp_path / "vid123.mp3")
    assert calls["urls"] == ["https://rutube.ru/video/vid123/"]


def test_should_play_video_false_for_local_cached_audio(tmp_path):
    clip = tmp_path / "a.opus"
    clip.write_bytes(b"x")

    class Screen:
        def isVisible(self):
            return True

    w = main.MusicWidget.__new__(main.MusicWidget)
    w._video_enabled = True
    w._lyrics_screen = Screen()
    cached = main.Song(video_id="v1", title="T", source="youtube", source_url=str(clip))
    assert main.MusicWidget._should_play_video(w, cached) is False
    online = main.Song(
        video_id="v1",
        title="T",
        source="youtube",
        source_url="https://music.youtube.com/watch?v=v1",
    )
    assert main.MusicWidget._should_play_video(w, online) is True


def test_is_existing_local_audio_and_default_media_url(tmp_path):
    clip = tmp_path / "a.opus"
    clip.write_bytes(b"x")
    assert main.is_existing_local_audio(str(clip)) is True
    assert main.is_existing_local_audio(str(tmp_path / "missing.opus")) is False
    assert main.is_existing_local_audio("https://example.com/a.opus") is False
    assert main.is_existing_local_audio("") is False
    assert "music.youtube.com/watch?v=v1" in main.default_media_url("v1", "youtube")
    assert main.default_media_url("r1", "rutube") == "https://rutube.ru/video/r1/"
