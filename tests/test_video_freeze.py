"""Застывание картинки при живом аудио: детектор по концу кэша видео-демuxer-а.

Зонд на живом mpv (403 на Range после обрыва): time-pos растёт по аудио,
cache-end застывает, paused-for-cache=False — сторожок по time-pos молчит.
"""

import time

import main


def test_parse_video_cache_end_top_level():
    state = {"cache-end": 10.83, "seekable-ranges": []}
    assert main.parse_video_cache_end(state) == 10.83


def test_parse_video_cache_end_ts_per_stream_fallback():
    state = {"ts-per-stream": [{"cache-end": 42.5, "cache-duration": 0.0}]}
    assert main.parse_video_cache_end(state) == 42.5


def test_parse_video_cache_end_unavailable():
    assert main.parse_video_cache_end(None) is None
    assert main.parse_video_cache_end({}) is None
    assert main.parse_video_cache_end({"ts-per-stream": []}) is None
    assert main.parse_video_cache_end({"cache-end": "x"}) is None


def test_video_stalled_probe_scenario():
    # как в зонде: позиция 27 с, кэш кончился на 10.83 уже 16 с назад
    assert main.video_stalled(27.0, 10.83, 16.0) is True


def test_video_stalled_not_yet_and_healthy():
    assert main.video_stalled(27.0, 10.83, 3.0) is False  # кэш ещё свеж
    assert main.video_stalled(11.0, 10.83, 16.0) is False  # отставание в норме
    assert main.video_stalled(27.0, 29.0, 16.0) is False  # кэш впереди позиции


def test_video_stalled_paused_buffering_no_data():
    assert main.video_stalled(27.0, 10.83, 16.0, paused=True) is False
    assert main.video_stalled(27.0, 10.83, 16.0, buffering=True) is False
    assert main.video_stalled(None, 10.83, 16.0) is False
    assert main.video_stalled(27.0, None, 16.0) is False


def test_engine_poll_requests_cache_state_and_parses():
    engine = main.MpvEngine.__new__(main.MpvEngine)
    sent = []
    engine._send = lambda cmd, request_id=None: sent.append((cmd, request_id))
    engine._video_cache_end = None
    engine._request_status()
    assert (["get_property", "demuxer-cache-state"], 22) in sent

    engine._handle(
        {
            "request_id": 22,
            "data": {"cache-end": 10.83, "ts-per-stream": [{"cache-end": 10.83}]},
        }
    )
    assert engine.video_cache_end() == 10.83
    engine._handle({"request_id": 22, "data": {"ts-per-stream": [{"cache-end": 12.0}]}})
    assert engine.video_cache_end() == 12.0
    engine._handle({"request_id": 22, "data": None})
    assert engine.video_cache_end() is None


def test_freeze_watch_resets_when_cache_unavailable():
    scr = main.LyricsScreen.__new__(main.LyricsScreen)
    scr._stream_live = False
    scr._video_active = True
    scr._buffering = False

    class Mpv:
        paused = False

        def video_cache_end(self):
            return None

        def position_ms(self):
            return 50000

    scr._mpv = Mpv()
    scr._video_cache_seen = 10.0
    scr._video_cache_seen_at = time.monotonic() - 100
    assert scr._video_is_frozen() is False
    assert (
        scr._video_cache_seen is None
    )  # старый watch сброшен, ложного срабатывания нет


def test_engine_on_connected_requests_warn_logs():
    engine = main.MpvEngine.__new__(main.MpvEngine)
    engine._queue = []
    sent = []
    engine._send = lambda cmd, request_id=None: sent.append(cmd)
    engine._default_user_agent = ""
    engine._poll = type(
        "P",
        (),
        {"start": staticmethod(lambda: None), "isActive": staticmethod(lambda: True)},
    )()
    engine._on_connected()
    assert ["request_log_messages", "warn"] in sent
