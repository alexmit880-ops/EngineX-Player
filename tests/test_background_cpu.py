"""Фоновая гигиена CPU: один loudnorm за раз, без промежуточного mp3,
лёгкий профиль mpv, системный прокси для mpv."""

import threading
import time
import types

import main


def test_mpv_launch_args_light_profile_and_timeout(monkeypatch):
    monkeypatch.setattr(main, "_system_http_proxy", lambda: "")
    # сильный/неизвестный GPU: spline36; слабый роняет в bilinear (см. test_audio_underrun)
    args = main.mpv_launch_args("mpv.exe", 42, r"\\.\pipe\a", weak_gpu=False)
    assert "--profile=high-quality" not in args
    assert not any("ewa_lanczossharp" in a for a in args)
    assert "--scale=spline36" in args and "--cscale=spline36" in args
    assert "--interpolation=no" in args
    assert "--deband=no" in args
    assert "--hdr-compute-peak=no" in args
    assert "--icc-profile-auto=no" in args
    assert "--network-timeout=15" in args
    assert "--hwdec=auto-safe" in args


def test_mpv_launch_args_adds_system_proxy(monkeypatch):
    monkeypatch.setattr(main, "_system_http_proxy", lambda: "http://127.0.0.1:8080")
    args = main.mpv_launch_args("mpv.exe", 42, r"\\.\pipe\a")
    assert "--http-proxy=http://127.0.0.1:8080" in args


def test_measure_loudnorm_single_thread_low_priority(monkeypatch):
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return types.SimpleNamespace(
            stderr=b'{"input_i": "-20.0", "input_tp": "-1.0", "input_lra": "5.0", '
            b'"input_thresh": "-30.0", "target_offset": "3.0"}'
        )

    monkeypatch.setattr(main, "_ffmpeg_exe", lambda: "ffmpeg.exe")
    monkeypatch.setattr(main.subprocess, "run", fake_run)
    result = main.measure_loudnorm("movie.mkv")
    assert result is not None
    cmd = captured["cmd"]
    assert cmd[cmd.index("-threads") + 1] == "1"
    assert cmd[cmd.index("-filter_threads") + 1] == "1"
    assert captured["kwargs"]["creationflags"] & 0x00004000  # BELOW_NORMAL


def test_measure_loudnorm_serialized(monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        entered.set()
        assert release.wait(5)
        return types.SimpleNamespace(
            stderr=b'{"input_i": "-20.0", "input_tp": "-1.0", "input_lra": "5.0", '
            b'"input_thresh": "-30.0", "target_offset": "3.0"}'
        )

    monkeypatch.setattr(main, "_ffmpeg_exe", lambda: "ffmpeg.exe")
    monkeypatch.setattr(main.subprocess, "run", fake_run)

    results = []
    t1 = threading.Thread(target=lambda: results.append(main.measure_loudnorm("a.mkv")))
    t1.start()
    assert entered.wait(3)
    t2 = threading.Thread(target=lambda: results.append(main.measure_loudnorm("b.mkv")))
    t2.start()
    time.sleep(0.4)
    assert len(calls) == 1  # второй замер ждёт, а не идёт параллельно
    release.set()
    t1.join(5)
    t2.join(5)
    assert len(calls) == 2
    assert len(results) == 2


class _FakeLoudWorker:
    instances = []

    def __init__(self, paths, has_video=False):
        self.paths = list(paths)
        self.has_video = has_video
        self._running = True
        self.done = _FakeSignal()
        _FakeLoudWorker.instances.append(self)

    def isRunning(self):
        return self._running

    def start(self):
        pass


class _FakeSignal:
    def __init__(self):
        self._fn = None

    def connect(self, fn):
        self._fn = fn


def test_queue_loudness_measure_single_worker(monkeypatch):
    _FakeLoudWorker.instances.clear()
    monkeypatch.setattr(main, "LocalLoudnessWorker", _FakeLoudWorker)
    owner = types.SimpleNamespace()
    main._queue_loudness_measure(owner, "a.mkv", True)
    main._queue_loudness_measure(owner, "b.mkv", True)
    main._queue_loudness_measure(owner, "a.mkv", True)  # дубль — игнор
    assert len(_FakeLoudWorker.instances) == 1
    assert owner._loud_backlog == [("b.mkv", True)]
    # воркер завершился — следующий батч стартует автоматически
    worker = _FakeLoudWorker.instances[0]
    worker._running = False
    worker.done._fn({})
    assert len(_FakeLoudWorker.instances) == 2
    assert _FakeLoudWorker.instances[1].paths == ["b.mkv"]


def test_download_audio_local_video_no_mp3_extraction(tmp_path, monkeypatch):
    clip = tmp_path / "movie.mkv"
    clip.write_bytes(b"x" * 2048)
    monkeypatch.setattr(main, "has_video_stream", lambda p: True)

    def boom(*a, **k):
        raise AssertionError("ffmpeg не должен запускаться для локального видео")

    monkeypatch.setattr(main, "_find_ffmpeg", boom)
    assert main.download_audio("localvideo:x", str(tmp_path / "out"), str(clip)) == str(
        clip
    )
