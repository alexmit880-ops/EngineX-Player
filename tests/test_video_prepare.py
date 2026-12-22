"""Подготовка локального видео без лишнего перекодирования.

Проверяем: H.264/HEVC копируется, конвертируется только несовместимый звук;
безопасная запись .part -> проверка -> атомарная замена; ключ кэша от
пути+размера+mtime; single-flight (одно кодирование на файл); очистка битых
файлов; порядок локального воспроизведения mpv -> Qt на исходнике -> подготовка.
"""

import io
import os
import threading
import time
from pathlib import Path

import main


# ---------- аргументы ffmpeg ----------


def test_args_h264_ac3_copies_video_converts_audio(monkeypatch):
    monkeypatch.setattr(main, "_find_ffmpeg", lambda: r"C:\ffmpeg\bin")
    args = main.video_transcode_args("h264", "ac3", "film.mkv", "out.mp4")
    assert "-c:v" in args and args[args.index("-c:v") + 1] == "copy"
    assert "-c:a" in args and args[args.index("-c:a") + 1] == "aac"
    assert "libx264" not in args
    assert "-sn" in args


def test_args_hevc_eac3_copies_video_converts_audio(monkeypatch):
    monkeypatch.setattr(main, "_find_ffmpeg", lambda: r"C:\ffmpeg\bin")
    args = main.video_transcode_args("hevc", "eac3", "film.mkv", "out.mp4")
    assert "-c:v" in args and args[args.index("-c:v") + 1] == "copy"
    assert "aac" in args and "libx264" not in args


def test_args_h264_without_audio(monkeypatch):
    monkeypatch.setattr(main, "_find_ffmpeg", lambda: None)
    args = main.video_transcode_args("h264", None, "film.mkv", "out.mp4")
    assert "-c:v" in args and "copy" in args
    assert "-an" in args
    assert "libx264" not in args


def test_args_incompatible_video_full_transcode(monkeypatch):
    monkeypatch.setattr(main, "_find_ffmpeg", lambda: None)
    args = main.video_transcode_args("vp9", "opus", "in.webm", "out.mp4")
    assert "libx264" in args and "aac" in args
    assert "in.webm" in args and "out.mp4" in args


# ---------- прогресс и код возврата ffmpeg ----------


class FakeProc:
    def __init__(self, lines, code):
        self.stdout = io.StringIO("".join(line + "\n" for line in lines))
        self._code = code
        self.returncode = None

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = self._code
        return self.returncode

    def terminate(self):
        self.returncode = -15

    def kill(self):
        self.returncode = -9


def test_run_process_reports_progress_and_nonzero_code(monkeypatch):
    seen = []
    monkeypatch.setattr(
        main.subprocess,
        "Popen",
        lambda *a, **k: FakeProc(
            ["out_time_ms=5000000", "out_time_ms=10000000", "error text"], 0
        ),
    )
    ok, err = main._run_transcode_process(
        ["ffmpeg", "-i", "in", "out"], duration=10.0, progress=seen.append
    )
    assert ok is True and err == ""
    assert seen == [50, 99]

    monkeypatch.setattr(
        main.subprocess, "Popen", lambda *a, **k: FakeProc(["Conversion failed"], 1)
    )
    ok, err = main._run_transcode_process(["ffmpeg", "-i", "in", "out"])
    assert ok is False and "код 1" in err and "Conversion failed" in err


def test_pipe_progress_percent():
    assert main._pipe_progress_percent("out_time_ms=5000000", 10.0) == 50
    assert main._pipe_progress_percent("out_time_ms=20000000", 10.0) == 99
    assert main._pipe_progress_percent("out_time_ms=N/A", 10.0) is None
    assert main._pipe_progress_percent("out_time_ms=1000", 0.0) is None
    assert main._pipe_progress_percent("frame=10", 10.0) is None


# ---------- ensure_playable_video: атомарно, кэш, single-flight ----------


def _fake_source(tmp_path: Path, name: str = "movie.mkv") -> Path:
    source = tmp_path / name
    source.write_bytes(b"v" * 4096)
    return source


def _patch_transcode(monkeypatch, calls, fail=False):
    def fake_run(args, **kwargs):
        calls.append(args)
        if fail:
            return False, "ffmpeg код 1: boom"
        dst = Path(args[-1])
        dst.write_bytes(b"ok" * 2048)
        return True, ""

    monkeypatch.setattr(main, "_run_transcode_process", fake_run)


def test_ensure_playable_writes_atomic_valid_cache(tmp_path, monkeypatch):
    source = _fake_source(tmp_path)
    out_dir = tmp_path / "cache"
    calls = []
    monkeypatch.setattr(main, "probe_media_codecs", lambda p: ("h264", "ac3"))
    monkeypatch.setattr(main, "_find_ffmpeg", lambda: None)
    _patch_transcode(monkeypatch, calls)
    monkeypatch.setattr(
        main,
        "_is_valid_video_file",
        lambda p: Path(p).exists() and Path(p).stat().st_size >= 1024,
    )

    result = main.ensure_playable_video(str(source), str(out_dir))
    assert result is not None
    target = Path(result)
    assert target.exists() and target.name.endswith(".playable.mp4")
    assert ".playable.mp4" in target.name and target.name != "movie.playable.mp4"
    # остатков .part.mp4 нет
    assert not list(out_dir.glob("*.part.mp4"))
    # видео копируется, звук AC3 -> AAC
    args = calls[0]
    assert "-c:v" in args and args[args.index("-c:v") + 1] == "copy"
    assert "-c:a" in args and args[args.index("-c:a") + 1] == "aac"
    assert "libx264" not in args

    # повторный вызов берёт готовый кэш без запуска ffmpeg
    again = main.ensure_playable_video(str(source), str(out_dir))
    assert again == result
    assert len(calls) == 1


def test_ensure_playable_cache_key_tracks_size_and_mtime(tmp_path, monkeypatch):
    source = _fake_source(tmp_path)
    out_dir = tmp_path / "cache"
    calls = []
    monkeypatch.setattr(main, "probe_media_codecs", lambda p: ("h264", "ac3"))
    monkeypatch.setattr(main, "_find_ffmpeg", lambda: None)
    _patch_transcode(monkeypatch, calls)
    monkeypatch.setattr(main, "_is_valid_video_file", lambda p: Path(p).exists())

    first = main.ensure_playable_video(str(source), str(out_dir))
    source.write_bytes(b"w" * 5000)  # размер изменился
    second = main.ensure_playable_video(str(source), str(out_dir))
    assert first != second
    assert len(calls) == 2
    assert Path(first).exists() and Path(second).exists()

    # mtime тоже входит в ключ
    stat = source.stat()
    os.utime(source, (stat.st_atime, stat.st_mtime + 100))
    third = main.ensure_playable_video(str(source), str(out_dir))
    assert third != second
    assert len(calls) == 3


def test_ensure_playable_rejects_broken_cache_and_failed_transcode(
    tmp_path, monkeypatch
):
    source = _fake_source(tmp_path)
    out_dir = tmp_path / "cache"
    out_dir.mkdir()
    target = main._playable_cache_target(str(source), str(out_dir))
    assert target is not None
    target.write_bytes(b"broken-but-exists")  # как старый недокодированный файл
    calls = []
    monkeypatch.setattr(main, "probe_media_codecs", lambda p: ("h264", "ac3"))
    monkeypatch.setattr(main, "_find_ffmpeg", lambda: None)
    _patch_transcode(monkeypatch, calls, fail=True)
    monkeypatch.setattr(main, "_is_valid_video_file", lambda p: False)

    result = main.ensure_playable_video(str(source), str(out_dir))
    # битый кэш удалён, при сбое ffmpeg возвращается исходник, а не мусор
    assert result == str(source)
    assert not target.exists()
    assert not list(out_dir.glob("*.part.mp4"))


def test_ensure_playable_single_flight(tmp_path, monkeypatch):
    source = _fake_source(tmp_path)
    out_dir = tmp_path / "cache"
    calls = []
    started = threading.Event()
    release = threading.Event()

    def fake_run(args, **kwargs):
        calls.append(args)
        started.set()
        assert release.wait(5)
        Path(args[-1]).write_bytes(b"ok" * 2048)
        return True, ""

    monkeypatch.setattr(main, "probe_media_codecs", lambda p: ("h264", "ac3"))
    monkeypatch.setattr(main, "_find_ffmpeg", lambda: None)
    monkeypatch.setattr(main, "_run_transcode_process", fake_run)
    monkeypatch.setattr(main, "_is_valid_video_file", lambda p: Path(p).exists())

    results: list = []

    def run_one():
        results.append(main.ensure_playable_video(str(source), str(out_dir)))

    first = threading.Thread(target=run_one)
    first.start()
    assert started.wait(3)
    second = threading.Thread(target=run_one)
    second.start()
    time.sleep(0.3)  # второй поток встал в ожидание той же задачи
    release.set()
    first.join(5)
    second.join(5)
    assert len(calls) == 1  # одно кодирование на файл
    assert len(results) == 2 and results[0] == results[1]
    assert Path(results[0]).exists()


def test_cleanup_broken_playables(tmp_path, monkeypatch):
    folder = tmp_path / "video_cache"
    folder.mkdir()
    (folder / "movie.abc.part.mp4").write_bytes(b"x")
    (folder / "good.playable.mp4").write_bytes(b"x" * 2000)
    (folder / "bad.playable.mp4").write_bytes(b"x" * 2000)
    (folder / "keep.mp4").write_bytes(b"x")
    monkeypatch.setattr(main, "_is_valid_video_file", lambda p: "good" in Path(p).name)
    removed = main.cleanup_broken_playables(folder)
    assert removed == 2
    assert (folder / "good.playable.mp4").exists()
    assert (folder / "keep.mp4").exists()
    assert not (folder / "bad.playable.mp4").exists()
    assert not (folder / "movie.abc.part.mp4").exists()


def test_find_video_file_skips_and_deletes_broken_playable(tmp_path, monkeypatch):
    (tmp_path / "vid.playable.mp4").write_bytes(b"x")
    monkeypatch.setattr(main, "has_video_stream", lambda p: False)
    monkeypatch.setattr(main, "_is_valid_video_file", lambda p: False)
    assert main._find_video_file(tmp_path, "vid") is None
    assert not (tmp_path / "vid.playable.mp4").exists()


def test_find_video_file_prefers_original_then_valid_prepared(tmp_path, monkeypatch):
    (tmp_path / "vid.123abc.playable.mp4").write_bytes(b"x")
    monkeypatch.setattr(main, "has_video_stream", lambda p: False)
    monkeypatch.setattr(main, "_is_valid_video_file", lambda p: True)
    found = main._find_video_file(tmp_path, "vid")
    assert found is not None and found.name == "vid.123abc.playable.mp4"


# ---------- локальное воспроизведение: mpv -> Qt на исходнике -> подготовка ----------


class FakeLabel:
    def __init__(self):
        self.text = ""

    def setText(self, text):
        self.text = text


class FakeScreen:
    def __init__(self):
        self.played = []
        self.stopped = 0
        self.status = []

    def play_video(self, path):
        self.played.append(path)

    def stop_video(self):
        self.stopped += 1

    def begin_video_load(self):
        pass

    def set_video_status(self, text):
        self.status.append(text)


class FakeWindow:
    _cancel_local_prepare = main.MusicWidget._cancel_local_prepare
    _local_prepare_still_valid = main.MusicWidget._local_prepare_still_valid
    _prepare_local_video = main.MusicWidget._prepare_local_video
    _start_local_video_prepare = main.MusicWidget._start_local_video_prepare
    _on_local_video_prepared = main.MusicWidget._on_local_video_prepared
    _on_video_failed = main.MusicWidget._on_video_failed
    _apply_resume_to_screen = main.MusicWidget._apply_resume_to_screen
    open_external_file = main.MusicWidget.open_external_file


def test_external_file_kind_and_argv(tmp_path):
    video = tmp_path / "movie.mkv"
    video.write_bytes(b"x")
    audio = tmp_path / "song.flac"
    audio.write_bytes(b"x")
    other = tmp_path / "notes.txt"
    other.write_bytes(b"x")
    assert main.external_file_kind(str(video)) == "video"
    assert main.external_file_kind(str(audio)) == "audio"
    assert main.external_file_kind(str(other)) == ""
    assert main.external_file_kind(str(tmp_path / "gone.mp4")) == ""
    assert main.first_external_file(["app"]) == ""
    assert main.first_external_file(["app", "--flag", str(audio)]) == str(audio)
    assert main.first_external_file(["app", str(video), str(audio)]) == str(video)


def test_open_external_file_routes_video_and_audio(tmp_path):
    w = FakeWindow()
    w.lbl_status = FakeLabel()
    opened_video = []
    played = []
    w._open_local_video_path = opened_video.append
    w._play_song = lambda song, _push_back=True, _from_radio=False: played.append(song)
    video = tmp_path / "movie.mp4"
    video.write_bytes(b"x")
    audio = tmp_path / "song.mp3"
    audio.write_bytes(b"x")

    w.open_external_file(str(video))
    assert opened_video == [str(video)]

    w.open_external_file(str(audio))
    assert len(played) == 1
    song = played[0]
    assert song.source == "local"
    assert song.source_url == str(audio)
    assert song.video_id.startswith("local:")
    assert w._local_queue == [song]


def test_open_external_file_unsupported_shows_status(tmp_path):
    w = FakeWindow()
    w.lbl_status = FakeLabel()
    other = tmp_path / "notes.txt"
    other.write_bytes(b"x")
    w.open_external_file(str(other))
    assert "Неподдерживаемый файл" in w.lbl_status.text


def _local_window(tmp_path):
    w = FakeWindow()
    w._lyrics_screen = FakeScreen()
    w.lbl_status = FakeLabel()
    w._video_dir = str(tmp_path)
    w._video_active = False
    w._video_enabled = True
    w._local_recovery_path = ""
    w._local_recovery_tried = False
    w._local_prepare_path = ""
    w._local_prepare_gen = 0
    w._local_video_worker = None
    w.current_song = None
    return w


def _local_song(source: str) -> main.Song:
    return main.Song(
        video_id=f"localvideo:{source}",
        title="film",
        source="local",
        source_url=source,
    )


def test_local_video_without_mpv_tries_qt_on_source(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "_find_mpv", lambda: None)
    w = _local_window(tmp_path)
    source = str(tmp_path / "film.mkv")
    w._prepare_local_video(source)
    assert w._lyrics_screen.played == [source]
    assert w._local_recovery_path == source
    assert w._local_recovery_tried is False
    assert w._video_active is True


def test_local_video_with_mpv_plays_directly(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "_find_mpv", lambda: r"C:\mpv\mpv.exe")
    w = _local_window(tmp_path)
    source = str(tmp_path / "film.mkv")
    w._prepare_local_video(source)
    assert w._lyrics_screen.played == [source]
    # recovery тоже ставим: если mpv/Qt всё же не откроют файл, сработает подготовка
    assert w._local_recovery_path == source


def test_local_video_direct_failure_triggers_prepare(tmp_path, monkeypatch):
    w = _local_window(tmp_path)
    source = str(tmp_path / "film.mkv")
    w._local_recovery_path = source
    w._local_recovery_tried = False
    w.current_song = main.Song(
        video_id=f"localvideo:{source}",
        title="film",
        source="local",
        source_url=source,
    )
    started = []
    w._start_local_video_prepare = started.append
    main.MusicWidget._on_video_failed(w)
    assert started == [source]
    assert w._local_recovery_tried is True


def test_local_prepare_success_plays_prepared(tmp_path):
    w = _local_window(tmp_path)
    source = str(tmp_path / "film.mkv")
    prepared = str(tmp_path / "film.abc.playable.mp4")
    w._local_prepare_path = source
    w.current_song = _local_song(source)
    failed = []
    w._on_video_failed = lambda: failed.append("audio-fallback")
    main.MusicWidget._on_local_video_prepared(w, (source, prepared, None))
    assert w._lyrics_screen.played == [prepared]
    assert w.lbl_status.text == "Видео (подготовлено)"
    assert failed == []


def test_local_prepare_no_new_file_falls_back_to_audio(tmp_path):
    w = _local_window(tmp_path)
    source = str(tmp_path / "film.mkv")
    w._local_prepare_path = source
    w._local_recovery_path = source
    w.current_song = _local_song(source)
    w._video_active = True
    failed = []
    w._on_video_failed = lambda: failed.append("audio-fallback")
    main.MusicWidget._on_local_video_prepared(w, (source, source, None))
    assert w._lyrics_screen.played == []
    assert w._lyrics_screen.stopped == 1
    assert failed == ["audio-fallback"]


def test_local_prepare_result_ignored_after_track_switch(tmp_path):
    """Пользователь переключился на другой трек — результат подготовки не играет."""
    w = _local_window(tmp_path)
    source = str(tmp_path / "film.mkv")
    w._local_prepare_path = source
    w.current_song = main.Song(video_id="yt1", title="Other", source="youtube")
    failed = []
    w._on_video_failed = lambda: failed.append("x")
    main.MusicWidget._on_local_video_prepared(w, (source, source + ".mp4", None))
    assert w._lyrics_screen.played == []
    assert failed == []


def test_local_prepare_result_ignored_after_cancel(tmp_path):
    """_disable_video/_cancel_local_prepare инвалидирует старую подготовку."""
    w = _local_window(tmp_path)
    source = str(tmp_path / "film.mkv")
    w._local_prepare_path = source
    w.current_song = _local_song(source)
    old_gen = w._local_prepare_gen
    w._cancel_local_prepare()
    assert w._local_prepare_path == "" and w._local_prepare_gen > old_gen
    failed = []
    w._on_video_failed = lambda: failed.append("x")
    main.MusicWidget._on_local_video_prepared(
        w, (source, source + ".mp4", None), old_gen + 1
    )
    assert w._lyrics_screen.played == []
    assert failed == []


def test_open_local_video_from_screen_sets_queue(tmp_path):
    clip = tmp_path / "film.mkv"
    clip.write_bytes(b"x")
    w = main.MusicWidget.__new__(main.MusicWidget)
    w._local_video_queue = ["old.mkv"]
    w._local_video_index = 2
    w._showing_local_videos = True
    calls = []
    w._play_local_video_at = calls.append
    main.MusicWidget._open_local_video_from_screen(w, str(clip))
    assert w._local_video_queue == [str(clip)]
    assert w._local_video_index == 0
    assert w._showing_local_videos is False
    assert calls == [0]
    # несуществующий файл игнорируется
    main.MusicWidget._open_local_video_from_screen(w, str(tmp_path / "gone.mkv"))
    assert calls == [0]


def test_single_flight_waiter_does_not_retry_failed_transcode(tmp_path, monkeypatch):
    source = _fake_source(tmp_path)
    out_dir = tmp_path / "cache"
    calls = []
    started = threading.Event()
    release = threading.Event()

    def fake_run(args, **kwargs):
        calls.append(args)
        started.set()
        assert release.wait(5)
        return False, "ffmpeg код 1: boom"

    monkeypatch.setattr(main, "probe_media_codecs", lambda p: ("h264", "ac3"))
    monkeypatch.setattr(main, "_find_ffmpeg", lambda: None)
    monkeypatch.setattr(main, "_run_transcode_process", fake_run)
    monkeypatch.setattr(main, "_is_valid_video_file", lambda p: False)

    results: list = []

    def run_one():
        results.append(main.ensure_playable_video(str(source), str(out_dir)))

    first = threading.Thread(target=run_one)
    first.start()
    assert started.wait(3)
    second = threading.Thread(target=run_one)
    second.start()
    time.sleep(0.3)
    release.set()
    first.join(5)
    second.join(5)
    assert len(calls) == 1  # ожидающий получил тот же отказ, а не запустил ffmpeg снова
    assert results == [str(source), str(source)]


def test_local_prepare_stale_result_ignored(tmp_path):
    w = _local_window(tmp_path)
    source = str(tmp_path / "old.mkv")
    w._local_prepare_path = str(tmp_path / "new.mkv")
    failed = []
    w._on_video_failed = lambda: failed.append("x")
    main.MusicWidget._on_local_video_prepared(w, (source, source + ".mp4", None))
    assert w._lyrics_screen.played == []
    assert failed == []


def test_local_prepare_stale_generation_ignored(tmp_path):
    w = _local_window(tmp_path)
    source = str(tmp_path / "film.mkv")
    w._local_prepare_path = source
    w._local_prepare_gen = 2
    failed = []
    w._on_video_failed = lambda: failed.append("x")
    main.MusicWidget._on_local_video_prepared(w, (source, source + ".mp4", None), 1)
    assert w._lyrics_screen.played == []
    assert failed == []
