"""Приёмка ускорения старта видео (1.2.66).

Проверки сформулированы по-пользовательски: один клик — один resolve и один
play_video; прямой googlevideo важнее быстрого Invidious; мёртвый Invidious-хост
не выбирается повторно; субтитры не задерживают старт; префетч знает следующий
трек из радио/волны/контекста; mpv получает прямой HTTPS вместо HLS; audio-add
не ретраится до file-loaded.
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import main


class _FakeSettings:
    def __init__(self, values=None):
        self.values = dict(values or {})
        self.removed = []

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value

    def remove(self, key):
        self.removed.append(key)
        self.values.pop(key, None)


def test_one_click_starts_single_stream_resolve(monkeypatch):
    """Один клик по видео не должен запускать два параллельных resolve."""
    import threading

    gate = threading.Event()
    starts = []

    class _FakeWorker:
        finished = SimpleNamespace(connect=lambda *a, **k: None)

        def __init__(self, video_id, max_height=0, prefer_backup=False):
            self.video_id = video_id
            self.max_height = max_height

        def isRunning(self):
            return not gate.is_set()

        def start(self):
            starts.append((self.video_id, self.max_height))

    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    monkeypatch.setattr(main, "StreamResolveWorker", _FakeWorker)
    monkeypatch.setattr(main, "_find_mpv", lambda: "mpv.exe")

    w = main.MusicWidget.__new__(main.MusicWidget)
    w._video_enabled = True
    w._video_pending_id = None
    w._video_worker = None
    w._stream_video = True
    w._stream_url_cache = {}
    w._video_quality = "Максимум"
    monkeypatch.setattr(w, "_video_quality_params", lambda: (0, False))
    w._set_play_icon = lambda playing: None
    w.lbl_status = SimpleNamespace(setText=lambda t: None)
    w._lyrics_screen = SimpleNamespace(begin_video_load=lambda: None)
    song = main.Song(video_id="abc12345678", title="T", source="youtube")

    w._start_video_download(song)
    w._start_video_download(song)
    assert starts == [("abc12345678", 0)]


def test_resolve_prefers_direct_ytdlp_over_fast_invidious(monkeypatch):
    """Прямой поток yt-dlp (googlevideo) важнее быстрого ответа Invidious."""

    def fake_extract(url, opts, cancel_event=None):
        time.sleep(0.05)
        return (
            {
                "formats": [
                    {
                        "url": "https://rr1---sn-x.googlevideo.com/videoplayback?v=1",
                        "vcodec": "avc1.640028",
                        "acodec": "none",
                        "height": 1080,
                        "protocol": "https",
                    },
                    {
                        "url": "https://rr1---sn-x.googlevideo.com/videoplayback?a=1",
                        "vcodec": "none",
                        "acodec": "opus",
                        "protocol": "https",
                    },
                ],
                "http_headers": {"User-Agent": "UA"},
            },
            "none",
        )

    monkeypatch.setattr(main, "_extract_with_variants", fake_extract)
    monkeypatch.setattr(
        main,
        "resolve_via_invidious",
        lambda *a, **k: (
            "https://yt.bad.example/videoplayback?video",
            "https://yt.bad.example/videoplayback?audio",
            ["User-Agent: UA"],
        ),
    )
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)

    video_url, audio_url, _headers, _captions = main.resolve_stream_urls(
        "vid00000001", 1080
    )
    assert "rr1---sn-x.googlevideo.com" in video_url
    assert "rr1---sn-x.googlevideo.com" in audio_url
    assert "yt.bad.example" not in video_url


def test_dead_invidious_host_is_skipped_and_persisted_good_cleared(monkeypatch):
    """403 на медиа помечает Invidious-хост мёртвым и убирает его из приоритета."""
    fake = _FakeSettings(
        {"invidious_good": "https://yt.bad.example", "invidious_dead": ""}
    )
    monkeypatch.setattr(main, "QSettings", lambda *a, **k: fake)
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    monkeypatch.setattr(main, "_INVIDIOUS_GOOD", "https://yt.bad.example")
    monkeypatch.setattr(main, "_INVIDIOUS_HOSTS_CACHE", [])
    monkeypatch.setattr(main, "_INVIDIOUS_DEAD", {})
    monkeypatch.setattr(main, "_DEAD_AUDIO_HOSTS", {})

    main.note_dead_invidious_host("https://yt.bad.example/videoplayback?x=1")
    assert main._audio_host_dead("https://yt.bad.example/videoplayback?x=1")
    assert main._invidious_host_dead("https://yt.bad.example")
    assert main._INVIDIOUS_GOOD is None
    assert "invidious_good" in fake.removed
    assert fake.values.get("invidious_good") in (None, "")
    assert "https://yt.bad.example" not in main._invidious_hosts()
    saved = json.loads(fake.values.get("invidious_dead") or "{}")
    assert "yt.bad.example" in saved


def test_captions_do_not_block_stream_resolve(monkeypatch):
    """resolve возвращает потоки, не дожидаясь загрузки субтитров."""
    fetched = []

    def fake_get(url, *a, **k):
        fetched.append(url)
        raise RuntimeError("must not fetch captions before play")

    class _Resp:
        pass

    def fake_extract(url, opts, cancel_event=None):
        return (
            {
                "formats": [
                    {
                        "url": "https://rr1---sn-x.googlevideo.com/videoplayback?v=1",
                        "vcodec": "avc1.640028",
                        "acodec": "none",
                        "height": 1080,
                    },
                    {
                        "url": "https://rr1---sn-x.googlevideo.com/videoplayback?a=1",
                        "vcodec": "none",
                        "acodec": "opus",
                    },
                ],
                "subtitles": {
                    "ru": [{"ext": "vtt", "url": "http://captions.example/ru.vtt"}]
                },
                "http_headers": {"User-Agent": "UA"},
            },
            "none",
        )

    monkeypatch.setattr(main, "_extract_with_variants", fake_extract)
    monkeypatch.setattr(
        main,
        "resolve_via_invidious",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no inv")),
    )
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    monkeypatch.setattr(main, "_CAPTIONS_COOLDOWN_UNTIL", 0.0)
    monkeypatch.setattr(main, "http_session", lambda: SimpleNamespace(get=fake_get))

    started = time.monotonic()
    video_url, _audio, _headers, captions = main.resolve_stream_urls(
        "vid00000002", 1080
    )
    elapsed = time.monotonic() - started
    assert video_url.startswith("https://rr1---sn-x.googlevideo.com/")
    assert fetched == []
    assert captions == ""
    assert elapsed < 1.0


def test_cached_captions_are_reused_without_network(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "_video_cache_dir", lambda: tmp_path)
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    target = tmp_path / "vid00000003.captions.ass"
    target.write_text("[Script Info]\n", encoding="utf-8")
    monkeypatch.setattr(
        main,
        "http_session",
        lambda: SimpleNamespace(
            get=lambda *a, **k: (_ for _ in ()).throw(AssertionError("network"))
        ),
    )
    assert main._prepare_captions({}, "vid00000003") == str(target)


def test_prefetch_next_from_radio_queue(monkeypatch):
    """Префетч берёт следующий трек из радио/волны, даже если его нет в list_results."""
    starts = []

    class _FakeWorker:
        finished = SimpleNamespace(connect=lambda *a, **k: None)

        def __init__(self, video_id, max_height=0, prefer_backup=False):
            self.video_id = video_id
            self.max_height = max_height

        def isRunning(self):
            return False

        def start(self):
            starts.append(self.video_id)

    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    monkeypatch.setattr(main, "StreamResolveWorker", _FakeWorker)

    cur = main.Song(video_id="current0001", title="C", source="youtube")
    nxt = main.Song(video_id="next0000001", title="N", source="youtube")
    w = main.MusicWidget.__new__(main.MusicWidget)
    w.current_song = cur
    w._stream_video = True
    w._radio_enabled = True
    w._radio_queue = [nxt]
    w._stream_url_cache = {}
    w._video_quality = "Максимум"
    w._play_context_songs = []
    w._shuffle = False
    w.list_results = SimpleNamespace(songs=list)
    w.list_similar = SimpleNamespace(count=lambda: 0, item=lambda i: None)
    monkeypatch.setattr(w, "_video_quality_params", lambda: (0, False))
    monkeypatch.setattr(w, "_downloaded_only_enabled", lambda: False)
    w._track_worker = lambda worker: None

    w._schedule_stream_prefetch()
    assert starts == ["next0000001"]


def test_prefetch_next_from_launch_context(monkeypatch):
    """Префетч идёт по _play_context_songs, даже если список результатов уже другой."""
    starts = []

    class _FakeWorker:
        finished = SimpleNamespace(connect=lambda *a, **k: None)

        def __init__(self, video_id, max_height=0, prefer_backup=False):
            self.video_id = video_id
            self.max_height = max_height

        def isRunning(self):
            return False

        def start(self):
            starts.append(self.video_id)

    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    monkeypatch.setattr(main, "StreamResolveWorker", _FakeWorker)
    cur = main.Song(video_id="current0002", title="C", source="youtube")
    nxt = main.Song(video_id="next0000002", title="N", source="youtube")
    w = main.MusicWidget.__new__(main.MusicWidget)
    w.current_song = cur
    w._stream_video = True
    w._radio_enabled = False
    w._radio_queue = []
    w._play_context_songs = [cur, nxt]
    w._stream_url_cache = {}
    w._video_quality = "Максимум"
    w._shuffle = False
    w.list_results = SimpleNamespace(songs=list)
    w.list_similar = SimpleNamespace(count=lambda: 0, item=lambda i: None)
    monkeypatch.setattr(w, "_video_quality_params", lambda: (0, False))
    monkeypatch.setattr(w, "_downloaded_only_enabled", lambda: False)
    w._track_worker = lambda worker: None

    w._schedule_stream_prefetch()
    assert starts == ["next0000002"]


def test_retry_marks_invidious_media_host_dead(monkeypatch):
    """Оборвавшийся поток с хоста Invidious помечает хост мёртвым и чистит good."""
    fake = _FakeSettings(
        {"invidious_good": "https://yt.bad.example", "invidious_dead": ""}
    )
    monkeypatch.setattr(main, "QSettings", lambda *a, **k: fake)
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    monkeypatch.setattr(main, "has_network", lambda: True)
    monkeypatch.setattr(main, "_INVIDIOUS_GOOD", "https://yt.bad.example")
    monkeypatch.setattr(main, "_INVIDIOUS_DEAD", {})
    monkeypatch.setattr(main, "_DEAD_AUDIO_HOSTS", {})
    w = main.MusicWidget.__new__(main.MusicWidget)
    w.current_song = main.Song(video_id="vid9", title="T", source="youtube")
    w._stream_url_cache = {}
    w._lyrics_screen = SimpleNamespace(
        _current_path="https://yt.bad.example/videoplayback?x=1", _mpv=None
    )
    w.lbl_status = SimpleNamespace(setText=lambda t: None)
    started = []
    w._start_video_download = lambda song, allow_stream=True: started.append(
        allow_stream
    )
    w._on_video_stream_retry(0)
    assert main._invidious_host_dead("https://yt.bad.example")
    assert "invidious_good" in fake.removed
    assert "yt.bad.example" in json.loads(fake.values["invidious_dead"])
    assert started == [True]


def test_async_captions_worker_attaches_after_start(monkeypatch):
    """Субтитры, загруженные фоном после старта, подключаются на лету."""
    started = []

    class _FakeCaptionsWorker:
        finished = SimpleNamespace(connect=lambda *a, **k: None)

        def __init__(self, video_id):
            self.video_id = video_id

        def isRunning(self):
            return False

        def start(self):
            started.append(self.video_id)

    monkeypatch.setattr(main, "CaptionsWorker", _FakeCaptionsWorker)
    vid = "vid00000044"
    main.stash_captions_info(vid, {"subtitles": {"ru": [{"ext": "vtt"}]}})
    w = main.MusicWidget.__new__(main.MusicWidget)
    w.current_song = main.Song(video_id=vid, title="T", source="youtube")
    attached = []
    w._lyrics_screen = SimpleNamespace(set_stream_subtitle=attached.append)
    w._captions_worker = None
    w._track_worker = lambda worker: None

    w._start_captions_worker(vid)
    assert started == [vid]
    w._on_captions_resolved((vid, "C:/cache/subs.ass"))
    assert attached == ["C:/cache/subs.ass"]


def test_mpv_prefers_direct_https_over_hls_same_quality():
    formats = [
        {
            "url": "https://manifest.googlevideo.com/api/manifest/hls_playlist/x",
            "vcodec": "avc1.640028",
            "acodec": "none",
            "height": 1080,
            "protocol": "m3u8_native",
        },
        {
            "url": "https://rr1---sn-x.googlevideo.com/videoplayback?v=1",
            "vcodec": "avc1.640028",
            "acodec": "none",
            "height": 1080,
            "protocol": "https",
        },
        {
            "url": "https://rr1---sn-x.googlevideo.com/videoplayback?a=1",
            "vcodec": "none",
            "acodec": "opus",
            "protocol": "https",
        },
    ]
    picked = main.pick_stream_formats(formats, 1080)
    assert picked is not None
    assert picked[0] == "https://rr1---sn-x.googlevideo.com/videoplayback?v=1"


def test_ensure_audio_waits_for_file_loaded(monkeypatch):
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    eng = main.MpvEngine.__new__(main.MpvEngine)
    sent = []
    eng._send = lambda cmd, request_id=None: sent.append((cmd, request_id))
    eng._pending_audio = "https://rr1---sn-x.googlevideo.com/audio"
    eng._audio_ok = False
    eng._audio_verify_last = 0.0
    eng._load_pending = True
    eng._audio_gen = 1
    eng.ensure_audio()
    assert sent == []


def test_resolve_prefers_ytdlp_when_both_finish_in_same_batch(monkeypatch):
    """Оба future готовы в одном wait(): всё равно отдаём прямой поток yt-dlp."""
    import concurrent.futures

    original_wait = concurrent.futures.wait

    def wait_both(fs, timeout=None, return_when=None):
        return original_wait(
            fs, timeout=5, return_when=concurrent.futures.ALL_COMPLETED
        )

    def fake_extract(url, opts, cancel_event=None):
        return (
            {
                "formats": [
                    {
                        "url": "https://rr2---sn-y.googlevideo.com/videoplayback?v=1",
                        "vcodec": "avc1.640028",
                        "acodec": "none",
                        "height": 1080,
                        "protocol": "https",
                    },
                    {
                        "url": "https://rr2---sn-y.googlevideo.com/videoplayback?a=1",
                        "vcodec": "none",
                        "acodec": "opus",
                        "protocol": "https",
                    },
                ],
                "http_headers": {"User-Agent": "UA"},
            },
            "none",
        )

    monkeypatch.setattr(main, "_extract_with_variants", fake_extract)
    monkeypatch.setattr(
        main,
        "resolve_via_invidious",
        lambda *a, **k: (
            "https://yt.fast.example/videoplayback?video",
            "https://yt.fast.example/videoplayback?audio",
            ["User-Agent: UA"],
        ),
    )
    monkeypatch.setattr(concurrent.futures, "wait", wait_both)
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    monkeypatch.setattr(main, "_DEAD_AUDIO_HOSTS", {})
    monkeypatch.setattr(main, "_INVIDIOUS_DEAD", {})

    video_url, audio_url, _headers, _captions = main.resolve_stream_urls(
        "vid00000010", 1080
    )
    assert "rr2---sn-y.googlevideo.com" in video_url
    assert "rr2---sn-y.googlevideo.com" in audio_url
    assert "yt.fast.example" not in video_url


def test_invidious_request_honors_cancel_before_network(monkeypatch):
    """Проигравший поток не продолжает опрос инстансов после отмены."""
    import threading

    called = []
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    monkeypatch.setattr(main, "_invidious_hosts", lambda: ["https://yt.bad.example"])
    monkeypatch.setattr(
        main,
        "http_session",
        lambda: SimpleNamespace(
            get=lambda *a, **k: (
                called.append(a) or (_ for _ in ()).throw(AssertionError("network"))
            )
        ),
    )
    cancel = threading.Event()
    cancel.set()
    assert main._invidious_data("vid00000011", cancel_event=cancel) == (None, None)
    assert called == []
    assert main.resolve_via_invidious("vid00000011", 1080, cancel_event=cancel) is None


def test_googlevideo_dead_marker_does_not_reject_fresh_stream(monkeypatch):
    """Протухшая ссылка googlevideo не должна блокировать свежий resolve."""
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    monkeypatch.setattr(main, "_DEAD_AUDIO_HOSTS", {})
    monkeypatch.setattr(main, "_INVIDIOUS_DEAD", {})
    url = "https://rr3---sn-z.googlevideo.com/videoplayback?x=1"
    main._mark_dead_media_host(url)
    assert main._audio_host_dead(url) is False
    result = (url + "v", url + "a", [], "")
    assert main._stream_host_dead(result) is False


def test_stale_stream_result_by_request_key_restarts_without_playing(monkeypatch):
    """Ответ для старого качества не играет и не сбрасывает ключ нового запроса."""
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    w = main.MusicWidget.__new__(main.MusicWidget)
    w.current_song = main.Song(video_id="abc123", title="T", source="youtube")
    w._video_quality = "1080p"
    w._video_quality_params = lambda: (1080, False)
    w._stream_request_key = ("abc123", 1080)
    starts = []
    w._start_video_download = lambda song, allow_stream=True: starts.append(
        song.video_id
    )
    calls = []
    w._lyrics_screen = SimpleNamespace(play_stream=lambda *a, **k: calls.append("play"))
    result = ("abc123", "http://v", "http://a", [], "", "")
    w._on_stream_resolved(result, ("abc123", 720))
    assert starts == ["abc123"]
    assert calls == []
    assert w._stream_request_key == ("abc123", 1080)


def test_prefetch_callback_uses_worker_key_and_chains_when_track_switched(monkeypatch):
    """Префетч кэширует под своим max_height и готовит следующий для нового трека."""
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    cur = main.Song(video_id="next0000001", title="N", source="youtube")
    third = main.Song(video_id="after000001", title="A", source="youtube")
    w = main.MusicWidget.__new__(main.MusicWidget)
    w.current_song = cur
    w._stream_video = True
    w._radio_enabled = False
    w._radio_queue = []
    w._play_context_songs = [cur, third]
    w._stream_url_cache = {}
    w._shuffle = False
    w.list_results = SimpleNamespace(songs=list)
    w.list_similar = SimpleNamespace(count=lambda: 0, item=lambda i: None)
    worker = SimpleNamespace(max_height=720)
    w._stream_prefetch_worker = worker
    calls = []
    w._schedule_stream_prefetch = lambda ahead=1: calls.append(ahead)
    result = ("next0000001", "http://v", "http://a", [], "", "")
    w._on_prefetch_resolved(result, worker)
    assert ("next0000001", 720) in w._stream_url_cache
    assert calls == [1]
    assert w._stream_prefetch_worker is None


def test_captions_worker_not_blocked_by_previous_video_worker(monkeypatch):
    """Смена трека запускает воркер субтитров, даже если старый ещё качает."""
    started = []

    class _FakeCaptionsWorker:
        finished = SimpleNamespace(connect=lambda *a, **k: None)

        def __init__(self, video_id):
            self.video_id = video_id

        def start(self):
            started.append(self.video_id)

    monkeypatch.setattr(main, "CaptionsWorker", _FakeCaptionsWorker)
    vid = "vid00000055"
    main.stash_captions_info(vid, {"subtitles": {"ru": [{"ext": "vtt"}]}})
    w = main.MusicWidget.__new__(main.MusicWidget)
    w._captions_worker = SimpleNamespace(video_id="oldvid", isRunning=lambda: True)
    w._track_worker = lambda worker: None
    w._start_captions_worker(vid)
    assert started == [vid]


def test_ensure_audio_entry_pending_failsafe_after_timeout(monkeypatch):
    """Зависший _entry_pending не отключает аудио-сторожок навсегда."""
    eng = main.MpvEngine.__new__(main.MpvEngine)
    sent = []
    eng._send = lambda cmd, request_id=None: sent.append((cmd, request_id))
    eng._pending_audio = "https://rr1---sn-x.googlevideo.com/audio"
    eng._audio_ok = False
    eng._audio_verify_last = 0.0
    eng._load_pending = False
    eng._entry_pending = True
    eng._entry_pending_at = time.monotonic() - 10.0
    eng._audio_gen = 1
    eng.ensure_audio()
    assert sent == [(["get_property", "track-list"], 81)]
    assert eng._entry_pending is False


def test_mpv_queue_preserves_request_id_for_loadfile():
    """Очередь команд до подключения IPC не теряет request_id ответа loadfile."""
    eng = main.MpvEngine.__new__(main.MpvEngine)
    eng._socket = None
    eng._queue = []
    eng._queue_requests = []
    command = ["loadfile", "http://x", "replace"]
    eng._send(command, request_id=30)
    eng._send(["set_property", "pause", True])
    assert eng._queue == [command, ["set_property", "pause", True]]
    assert eng._queue_requests == [30, None]


def _fresh_audio_widget(monkeypatch, current_path, fresh_video, fresh_audio):
    """Виджет, у которого аудиокомпаньон мёртв: worker сразу отдаёт свежий resolve."""
    calls = {}

    class _FakeWorker:
        finished = SimpleNamespace(connect=lambda cb: calls.update(cb=cb))

        def __init__(self, video_id, max_height=0, prefer_backup=False):
            self.video_id = video_id
            self.max_height = max_height

        def start(self):
            calls["cb"](
                (
                    self.video_id,
                    fresh_video,
                    fresh_audio,
                    ["User-Agent: UA"],
                    None,
                    "",
                )
            )

    monkeypatch.setattr(main, "StreamResolveWorker", _FakeWorker)
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    fake = _FakeSettings({"invidious_good": "", "invidious_dead": ""})
    monkeypatch.setattr(main, "QSettings", lambda *a, **k: fake)
    monkeypatch.setattr(main, "_INVIDIOUS_GOOD", None)
    monkeypatch.setattr(main, "_INVIDIOUS_DEAD", {})
    monkeypatch.setattr(main, "_DEAD_AUDIO_HOSTS", {})
    monkeypatch.setattr(main, "_YT_INFO_CACHE", {})

    played = []
    applied = []
    ls = SimpleNamespace(
        _current_path=current_path,
        _video_active=True,
        _video_position_ms=lambda: 42000,
        _mpv=SimpleNamespace(paused=False),
        play_stream=lambda *a, **k: played.append((a, k)),
        _pending_seek_ms=0,
        _pending_paused=False,
    )
    w = main.MusicWidget.__new__(main.MusicWidget)
    w.current_song = main.Song(video_id="vidfresh001", title="T", source="youtube")
    w._video_active = True
    w._video_quality = "720p"
    w._quality_request = None
    w._prefetch_gen = 0
    w._stream_video = False
    w._stream_url_cache = {}
    w.lbl_status = SimpleNamespace(setText=lambda t: None)
    w.player = SimpleNamespace(stop=lambda: None, clear_playlist=lambda: None)
    w._lyrics_screen = ls
    w._video_quality_params = lambda: (720, False)
    w._track_worker = lambda worker: None
    w._mark_playing_kind = lambda kind: None
    return w, ls, played, applied


def test_fresh_audio_restarts_video_when_video_host_is_dead_audiocompanion(monkeypatch):
    """Аудио с мёртвого Invidious-хоста: видео с того же хоста не оставляем — замерзнет."""
    w, ls, played, applied = _fresh_audio_widget(
        monkeypatch,
        "https://yt.bad.example/videoplayback?v=old",
        "https://rr9---sn-z.googlevideo.com/videoplayback?v=new",
        "https://rr9---sn-z.googlevideo.com/videoplayback?a=new",
    )
    w._resolve_fresh_audio(
        w.current_song,
        applied.append,
        dead_url="https://yt.bad.example/videoplayback?a=old",
    )
    assert applied == []  # одного audio-add мало: видео сидит на мёртвом хосте
    assert len(played) == 1
    assert "rr9---sn-z.googlevideo.com" in played[0][0][0]
    assert "rr9---sn-z.googlevideo.com" in played[0][0][1]
    assert ls._pending_seek_ms == 42000  # рестарт продолжил с текущей секунды


def test_fresh_audio_only_refreshes_when_video_host_is_googlevideo(monkeypatch):
    """Видео на googlevideo живо: свежий аудиопоток применяем без рестарта видео."""
    w, _ls, played, applied = _fresh_audio_widget(
        monkeypatch,
        "https://rr1---sn-a.googlevideo.com/videoplayback?v=old",
        "https://rr2---sn-b.googlevideo.com/videoplayback?v=new",
        "https://rr2---sn-b.googlevideo.com/videoplayback?a=new",
    )
    w._resolve_fresh_audio(
        w.current_song,
        applied.append,
        dead_url="https://rr1---sn-a.googlevideo.com/videoplayback?a=old",
    )
    assert applied == ["https://rr2---sn-b.googlevideo.com/videoplayback?a=new"]
    assert played == []


def _buffering_widget(monkeypatch, quality, buffering=True, live=False, since_ago=13.0):
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    w = main.MusicWidget.__new__(main.MusicWidget)
    w.current_song = main.Song(video_id="vidbuf00001", title="T", source="youtube")
    w._video_active = True
    w._video_quality = quality
    w._lyrics_screen = SimpleNamespace(_buffering=buffering, _stream_live=live)
    now = time.monotonic()
    w._buffering_since = now - since_ago if since_ago is not None else None
    w._buffering_downgrade_vid = "vidbuf00001"
    calls = []
    w._on_quality_changed = calls.append
    return w, calls, now


def test_long_buffering_downgrades_stream_quality(monkeypatch):
    """Буферизация дольше ~12 с на 1080p — шаг вниз, а не ждать мёртвым потоком."""
    w, calls, now = _buffering_widget(monkeypatch, "1080p")
    assert w._maybe_downgrade_stream_quality(now) is True
    assert calls == ["720p"]


def test_short_buffering_keeps_quality(monkeypatch):
    w, calls, now = _buffering_widget(monkeypatch, "1080p", since_ago=5.0)
    assert w._maybe_downgrade_stream_quality(now) is False
    assert calls == []


def test_buffering_end_resets_timer(monkeypatch):
    w, calls, now = _buffering_widget(monkeypatch, "1080p", buffering=False)
    assert w._maybe_downgrade_stream_quality(now) is False
    assert w.__dict__["_buffering_since"] is None
    assert calls == []


def test_lowest_quality_and_live_stream_not_downgraded(monkeypatch):
    w, calls, now = _buffering_widget(monkeypatch, "360p")
    assert w._maybe_downgrade_stream_quality(now) is False
    assert calls == []
    w2, calls2, now2 = _buffering_widget(monkeypatch, "1080p", live=True)
    assert w2._maybe_downgrade_stream_quality(now2) is False
    assert calls2 == []


def test_cache_folder_stats_and_clear_only_that_folder(tmp_path):
    """Очистка кэша удаляет файлы только выбранной папки и возвращает объём."""
    thumbs = tmp_path / "thumb_cache"
    audio = tmp_path / "audio_cache"
    thumbs.mkdir()
    audio.mkdir()
    (thumbs / "a.jpg").write_bytes(b"x" * 100)
    (thumbs / "b.jpg").write_bytes(b"y" * 50)
    (audio / "song.opus").write_bytes(b"z" * 1000)

    total, count = main.cache_folder_stats(thumbs)
    assert (total, count) == (150, 2)
    assert main.format_cache_bytes(150) == "150 Б"

    removed, freed = main.clear_cache_folder(thumbs)
    assert (removed, freed) == (2, 150)
    assert list(thumbs.iterdir()) == []
    assert (audio / "song.opus").exists()  # загруженные не тронуты


def test_cache_dialog_entry_in_settings_menu_source():
    """Пункт «Кэш» в меню настроек ведёт в диалог размера/очистки."""
    import inspect

    src = inspect.getsource(main.MusicWidget._show_main_menu)
    assert "Кэш: размер и очистка" in src
    assert "_show_cache_dialog" in src
    assert callable(getattr(main.MusicWidget, "_show_cache_dialog", None))


def test_crossfade_ramp_helper():
    """Линейная рампа: fade-out к концу трека и fade-in от его начала."""
    assert main.crossfade_ramp_volume(80, remaining_s=10.0, fade_s=2.0) == 80
    assert main.crossfade_ramp_volume(80, remaining_s=1.0, fade_s=2.0) == 40
    assert main.crossfade_ramp_volume(80, remaining_s=0.0, fade_s=2.0) == 0
    assert main.crossfade_ramp_volume(80, elapsed_s=0.0, fade_s=2.0) == 0
    assert main.crossfade_ramp_volume(80, elapsed_s=1.0, fade_s=2.0) == 40
    assert main.crossfade_ramp_volume(80, elapsed_s=2.0, fade_s=2.0) == 80
    assert main.crossfade_ramp_volume(80, elapsed_s=0.0, fade_s=0.0) == 80


def _crossfade_widget(monkeypatch, pos_ms, dur_ms, fade=2, volume=80):
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    sent = []
    player = SimpleNamespace(
        position_ms=lambda: pos_ms,
        duration_ms=lambda: dur_ms,
        set_volume=sent.append,
        _volume=volume,
        paused=False,
    )
    w = main.MusicWidget.__new__(main.MusicWidget)
    w.current_song = main.Song(video_id="vidfade0001", title="T", source="youtube")
    w._video_active = False
    w._lyrics_screen = None
    w.player = player
    w._crossfade_s = fade
    w._sleep_ramped = False
    w._crossfade_in_started = None
    w._crossfade_in_vid = ""
    w._crossfade_in_done_vid = ""
    w._crossfade_out_active = False
    w._crossfade_out_vid = ""
    return w, sent


def test_crossfade_fades_out_at_track_end(monkeypatch):
    """За 2 с до конца громкость уходит к нулю от запомненной пользовательской."""
    w, sent = _crossfade_widget(monkeypatch, pos_ms=179_000, dur_ms=180_000, volume=90)
    now = time.monotonic()
    w._crossfade_tick(now)
    assert sent and sent[-1] == 45  # осталось 1 с из 2 -> половина от 90
    w.player.position_ms = lambda: 180_000
    w._crossfade_tick(now + 0.2)
    assert sent[-1] == 0


def test_crossfade_fades_in_at_track_start(monkeypatch):
    """Новый трек стартует с нуля и возвращается к пользовательской громкости."""
    w, sent = _crossfade_widget(monkeypatch, pos_ms=0, dur_ms=180_000, volume=80)
    now = time.monotonic()
    w._crossfade_tick(now)
    assert sent[-1] == 0
    w.player.position_ms = lambda: 1000
    w._crossfade_tick(now + 1.0)
    assert sent[-1] == 40
    w._crossfade_tick(now + 2.5)
    assert sent[-1] == 80  # рампа завершена, громкость восстановлена


def test_crossfade_disabled_or_sleep_fade_does_not_touch_volume(monkeypatch):
    w, sent = _crossfade_widget(monkeypatch, pos_ms=179_500, dur_ms=180_000, fade=0)
    w._crossfade_tick(time.monotonic())
    assert sent == []
    w2, sent2 = _crossfade_widget(monkeypatch, pos_ms=179_500, dur_ms=180_000, fade=2)
    w2._sleep_ramped = True  # таймер сна владеет громкостью
    w2._crossfade_tick(time.monotonic())
    assert sent2 == []


def test_log_redacts_signed_stream_urls(tmp_path, monkeypatch):
    """video.log не должен хранить подписи/параметры подписанных URL потоков."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    secret_url = (
        "https://rr1---sn-x.googlevideo.com/videoplayback"
        "?expire=1&sig=SECRETTOKEN&lsig=OTHERSECRET&id=o-ABC"
    )
    redacted = main._redact_signed_urls(f"Failed to open {secret_url} retry")
    assert "SECRETTOKEN" not in redacted
    assert "OTHERSECRET" not in redacted
    assert "sig=" not in redacted
    assert "rr1---sn-x.googlevideo.com/videoplayback" in redacted

    main.log_video(f"mpv: Failed to open {secret_url}")
    written = (tmp_path / "SubQ" / "YouTubeMusicWidget" / "video.log").read_text(
        encoding="utf-8"
    )
    assert "SECRETTOKEN" not in written
    assert "sig=" not in written


def test_winget_manifest_matches_current_release():
    """Winget-манифест в репозитории соответствует последнему релизу."""
    import hashlib
    import re
    from pathlib import Path

    root = Path(main.__file__).resolve().parent / "winget" / "SubQ.EngineXPlayer"
    versions = sorted(p.name for p in root.iterdir() if p.is_dir())
    assert versions, "no winget manifest versions"
    latest = versions[-1]
    assert latest == "1.2.79"
    folder = root / latest
    texts = {p.name: p.read_text(encoding="utf-8") for p in folder.glob("*.yaml")}
    assert len(texts) == 3
    for text in texts.values():
        assert f"PackageVersion: {latest}" in text
    installer = texts[next(n for n in texts if n.endswith(".installer.yaml"))]
    assert f"/download/v{latest}/EngineX-Player-Setup.exe" in installer
    match = re.search(r"InstallerSha256:\s*([0-9A-Fa-f]{64})", installer)
    assert match, "InstallerSha256 missing"
    setup = Path(main.__file__).resolve().parent / "dist" / "EngineX-Player-Setup.exe"
    if setup.is_file():
        digest = hashlib.sha256(setup.read_bytes()).hexdigest()
        assert match.group(1).lower() == digest


def _ensure_app():
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_artist_worker_prefers_exact_channel_over_same_named_singer():
    """«Tilka Play» — игровой канал: его видео, а не песни одноимённого певца."""
    _ensure_app()
    gta = main.Song(
        video_id="s6f0VKP3iHE",
        title="GTA 6 #32",
        artists="Tilka Play",
        source="youtube",
    )
    indian = main.Song(
        video_id="N6AovNUrLcw", title="Dhun Laagi", artists="Tilka", source="youtube"
    )
    service = SimpleNamespace(
        search_channels=lambda name, limit=6: [
            main.Song(
                video_id="channel:UCtilka123",
                title="Tilka Play",
                source="youtube",
            )
        ],
        channel_videos=lambda uc, limit=50: [gta] if uc == "UCtilka123" else [],
        search_artists=lambda name, limit=8: [
            {"browse_id": "UCsinger", "name": "Tilka"}
        ],
        get_artist_seed_tracks=lambda browse_id, limit=20: [indian],
    )
    captured = []
    worker = main._ArtistTracksWorker(service, "Tilka Play")
    worker.finished.connect(captured.append)
    worker.run()
    assert captured == [("Tilka Play", [gta])]


def test_artist_worker_falls_back_to_artist_when_no_exact_channel():
    """Точного канала по имени нет — прежний путь через артиста YT Music."""
    _ensure_app()
    indian = main.Song(
        video_id="N6AovNUrLcw", title="Dhun Laagi", artists="Tilka", source="youtube"
    )
    service = SimpleNamespace(
        search_channels=lambda name, limit=6: [],
        channel_videos=lambda uc, limit=50: [],
        search_artists=lambda name, limit=8: [
            {"browse_id": "UCsinger", "name": "Tilka"}
        ],
        get_artist_seed_tracks=lambda browse_id, limit=20: [indian],
    )
    captured = []
    worker = main._ArtistTracksWorker(service, "Tilka")
    worker.finished.connect(captured.append)
    worker.run()
    assert captured == [("Tilka", [indian])]


def test_subscriptions_worker_prefers_exact_channel():
    """Подписка «Tilka Play» в библиотеке тянет видео канала, а не певца-тёзку."""
    _ensure_app()
    gta = main.Song(
        video_id="s6f0VKP3iHE",
        title="GTA 6 #32",
        artists="Tilka Play",
        source="youtube",
    )
    indian = main.Song(
        video_id="N6AovNUrLcw", title="Dhun Laagi", artists="Tilka", source="youtube"
    )
    service = SimpleNamespace(
        search_channels=lambda name, limit=6: [
            main.Song(
                video_id="channel:UCtilka123", title="Tilka Play", source="youtube"
            )
        ],
        channel_videos=lambda uc, limit=50: [gta] if uc == "UCtilka123" else [],
        search_artists=lambda name, limit=8: [
            {"browse_id": "UCsinger", "name": "Tilka"}
        ],
        get_artist_seed_tracks=lambda browse_id, limit=20: [indian],
    )
    worker = main._SubscriptionsWorker(
        service, [{"name": "Tilka Play", "source": "youtube", "id": ""}]
    )
    assert worker._fetch({"name": "Tilka Play", "source": "youtube", "id": ""}) == [gta]


def _channel_video(vid, title):
    return {
        "videoId": vid,
        "title": title,
        "author": "Tilka Play",
        "lengthSeconds": 600,
        "videoThumbnails": [],
    }


def test_invidious_channel_videos_pages_by_continuation(monkeypatch):
    """Видео канала листаются по continuation, а не только первая страница."""
    pages = {
        None: {
            "videos": [_channel_video("v1", "A"), _channel_video("v2", "B")],
            "continuation": "tok2",
        },
        "tok2": {"videos": [_channel_video("v2", "B dup"), _channel_video("v3", "C")]},
    }
    calls = []

    def fake_get(path, params):
        calls.append((path, dict(params)))
        return "https://yt.example", pages.get(params.get("continuation"))

    monkeypatch.setattr(main, "_invidious_get", fake_get)
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    songs = main.invidious_channel_videos("UCtilka123", limit=10)
    assert [s.video_id for s in songs] == ["v1", "v2", "v3"]
    assert calls[1][1].get("continuation") == "tok2"


def test_author_subscribe_state_label():
    """Пункт меню показывает подписку/отписку по фактическому состоянию."""
    song = main.Song(video_id="s6f0VKP3iHE", title="GTA", artists="Tilka Play")
    subs = [{"source": "youtube", "name": "Tilka Play", "id": ""}]
    assert main.is_author_subscribed(song, subs) is True
    assert main.is_author_subscribed(song, []) is False
    assert main.author_subscribe_label(song, subs).startswith("Отписаться")
    assert main.author_subscribe_label(song, []).startswith("Подписаться")


def test_subscriptions_worker_merges_rutube_and_youtube(monkeypatch):
    """«Подписки» — одна смешанная лента Rutube и YouTube, как раньше задумано."""
    _ensure_app()
    gta = main.Song(video_id="s6f0VKP3iHE", title="GTA 6", artists="Tilka Play")
    rut = main.Song(
        video_id="rut1", title="Rutube video", artists="The OktaWin", source="rutube"
    )
    service = SimpleNamespace(
        search_channels=lambda name, limit=6: [
            main.Song(video_id="channel:UCtilka123", title="Tilka Play")
        ],
        channel_videos=lambda uc, limit=50: [gta],
        search_artists=lambda name, limit=8: [],
        get_artist_seed_tracks=lambda sid, limit=20: [],
    )
    monkeypatch.setattr(
        main,
        "rutube_author_songs",
        lambda sid, limit=8: [rut] if sid == "8389886" else [],
    )
    captured = []
    worker = main._SubscriptionsWorker(
        service,
        [
            {"source": "rutube", "name": "The OktaWin", "id": "8389886"},
            {"source": "youtube", "name": "Tilka Play", "id": ""},
        ],
    )
    worker.finished.connect(captured.append)
    worker.run()
    tracks, ok = captured[0]
    assert ok == 2
    assert {s.video_id for s in tracks} == {"s6f0VKP3iHE", "rut1"}


def test_invidious_hosts_never_empty_when_all_marked_dead(monkeypatch):
    """Все инстансы помечены мёртвыми для медиа — API-пул всё равно непуст."""
    import time as _time

    now = _time.time()
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    monkeypatch.setattr(main, "_INVIDIOUS_GOOD", "https://good.example")
    monkeypatch.setattr(main, "_INVIDIOUS_HOSTS_CACHE", ["https://a.example"])
    monkeypatch.setattr(
        main,
        "_INVIDIOUS_DEAD",
        {"good.example": now, "a.example": now, "yt.chocolatemoo53.com": now},
    )
    monkeypatch.setattr(main, "_DEAD_AUDIO_HOSTS", {})
    hosts = main._invidious_hosts()
    assert hosts  # непустой пул: API-запросы ещё возможны
    assert hosts[0] == "https://good.example"


def test_invidious_get_direct_fallback_when_pool_empty(monkeypatch):
    """Пул пуст — API-запрос уходит напрямую на проверенный фолбэк-инстанс."""
    calls = []

    class _Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"ok": True}

    def fake_get(url, **kwargs):
        calls.append(url)
        return _Resp()

    monkeypatch.setattr(main, "_invidious_hosts", list)
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    monkeypatch.setattr(main, "http_session", lambda: SimpleNamespace(get=fake_get))
    _host, data = main._invidious_get("channels/UCx/videos", {"sort_by": "newest"})
    assert data == {"ok": True}
    assert calls and "yt.chocolatemoo53.com" in calls[0]


def test_get_artist_seed_tracks_survives_non_music_channel():
    """get_artist на игровом канале бросает KeyError — метод возвращает пусто."""

    class _FakeYT:
        def get_artist(self, browse_id):
            raise KeyError("musicImmersiveHeaderRenderer")

    svc = main.YTMusicService.__new__(main.YTMusicService)
    svc.yt = _FakeYT()
    assert svc.get_artist_seed_tracks("UCiln3t3qx2yA44IHPqdGnrw") == []


def test_subscriptions_fetch_uc_id_goes_straight_to_channel_videos():
    """Подписка с UC-id: видео канала напрямую, без поиска артиста по имени."""
    _ensure_app()
    gta = main.Song(video_id="s6f0VKP3iHE", title="GTA 6", artists="Tilka Play")
    indian = main.Song(video_id="N6AovNUrLcw", title="Dhun Laagi", artists="Tilka")
    service = SimpleNamespace(
        search_channels=lambda name, limit=6: [],
        channel_videos=lambda uc, limit=50: [gta] if uc == "UCtilka123" else [],
        search_artists=lambda name, limit=8: [
            {"browse_id": "UCsinger", "name": "Tilka"}
        ],
        get_artist_seed_tracks=lambda sid, limit=20: [indian],
    )
    worker = main._SubscriptionsWorker(service, [])
    sub = {"name": "Tilka Play", "source": "youtube", "id": "UCtilka123"}
    assert worker._fetch(sub) == [gta]


def test_parse_invidious_playlists():
    """Плейлисты канала из ответа Invidious: id/название/превью, мусор отсеян."""
    data = {
        "playlists": [
            {
                "title": "Инди игра",
                "playlistId": "PLmi289QuqutIxUyO6l-K8x48XsYWc-3Vh",
                "playlistThumbnail": "https://i.ytimg.com/vi/x/hqdefault.jpg",
            },
            {"title": "", "playlistId": "PLempty"},
            {"title": "Без id"},
            "garbage",
        ]
    }
    out = main.parse_invidious_playlists(data)
    assert out == [
        {
            "id": "PLmi289QuqutIxUyO6l-K8x48XsYWc-3Vh",
            "title": "Инди игра",
            "thumbnail": "https://i.ytimg.com/vi/x/hqdefault.jpg",
        }
    ]


def test_invidious_channel_playlists_pages_by_continuation(monkeypatch):
    """Плейлисты канала листаются по continuation до лимита."""
    pages = {
        None: {
            "playlists": [
                {"title": "A", "playlistId": "PL1", "playlistThumbnail": None},
                {"title": "B", "playlistId": "PL2", "playlistThumbnail": None},
            ],
            "continuation": "tok9",
        },
        "tok9": {
            "playlists": [
                {"title": "C", "playlistId": "PL3", "playlistThumbnail": None}
            ]
        },
    }

    def fake_get(path, params):
        return "https://yt.example", pages.get(params.get("continuation"))

    monkeypatch.setattr(main, "_invidious_get", fake_get)
    monkeypatch.setattr(main, "log_video", lambda *a, **k: None)
    out = main.invidious_channel_playlists("UCtilka123", limit=10)
    assert [p["id"] for p in out] == ["PL1", "PL2", "PL3"]


def test_author_playlists_worker_prefers_exact_channel(monkeypatch):
    """Плитки плейлистов автора берутся у точного канала, а не у певца-тёзки."""
    _ensure_app()
    monkeypatch.setattr(
        main,
        "invidious_channel_playlists",
        lambda uc, limit=30: (
            [{"id": "PL1", "title": "Инди игра", "thumbnail": None}]
            if uc == "UCtilka123"
            else []
        ),
    )
    service = SimpleNamespace(
        search_channels=lambda name, limit=6: [
            main.Song(video_id="channel:UCtilka123", title="Tilka Play")
        ],
        search_artists=lambda name, limit=8: [
            {"browse_id": "UCsinger", "name": "Tilka"}
        ],
        get_artist_playlists=lambda browse_id: [
            {"id": "BAD", "title": "Чужие песни", "thumbnail": None}
        ],
    )
    captured = []
    worker = main._AuthorPlaylistsWorker(service, "Tilka Play")
    worker.finished.connect(captured.append)
    worker.run()
    assert captured == [
        ("Tilka Play", [{"id": "PL1", "title": "Инди игра", "thumbnail": None}])
    ]


def test_author_playlists_bar_wired_over_results():
    """Над списком результатов есть бар плиток плейлистов; автор его запускает."""
    import inspect

    build_src = inspect.getsource(main.MusicWidget._build_ui)
    assert "_author_playlists_scroll" in build_src
    assert callable(getattr(main.MusicWidget, "_show_author_playlists", None))
    artist_src = inspect.getsource(main.MusicWidget._on_artist_tracks)
    assert "_AuthorPlaylistsWorker" in artist_src
    assert callable(getattr(main.MusicWidget, "_open_author_playlist", None))


def test_library_filter_field_wired_to_list():
    """В библиотеке есть поле «Найти» над списком, подключённое к фильтру."""
    import inspect

    src = inspect.getsource(main.MusicWidget._build_ui)
    assert "ed_lib_filter" in src
    assert "set_text_filter" in src


def test_subs_author_chips_wired_in_library():
    """В «Подписках» чипсы авторов строятся в библиотеке и ведут в фильтр."""
    import inspect

    build_src = inspect.getsource(main.MusicWidget._build_ui)
    assert "_subs_chips_scroll" in build_src
    assert "_subs_chip_buttons" in build_src
    show_src = inspect.getsource(main.MusicWidget._show_library)
    assert "_refresh_subs_chips" in show_src
    assert callable(getattr(main.MusicWidget, "_pick_subs_author", None))


def test_library_quick_sections_removed_and_rutube_wave_on_home():
    """Радио/сервисы одним кликом убраны; Волна Rutube — на главной у «Моей волны»."""
    import inspect

    src = inspect.getsource(main.MusicWidget._build_ui)
    assert "Радио одним кликом" not in src
    assert "Сервисы: откройте и скопируйте ссылку" not in src
    assert "quick_scroll" not in src
    assert '"rutube_wave"' not in src  # плитка в библиотеке убрана
    assert "btn_wave_rutube" in src
    assert '_start_wave({"rutube"})' in src
