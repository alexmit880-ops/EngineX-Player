"""Запасной аудиокомпаньон: при exhaust основного потока движок сразу
пробует предзагруженный URL с другого хоста, без свежего резолва."""

import main


def _engine():
    engine = main.MpvEngine.__new__(main.MpvEngine)
    main.QObject.__init__(engine)
    engine._custom_ua = False
    engine._default_user_agent = ""
    engine._custom_referrer = False
    engine._default_referrer = ""
    engine._audio_gen = 1
    engine._audio_verify_gen = 1
    engine._audio_retries = 0
    engine._audio_refreshes = 0
    engine._audio_ok = False
    engine._await_audio_start = False
    engine._pending_audio = "https://dead.example/audio.m4a"
    sent = []
    engine._send = lambda command, request_id=None: sent.append(command)  # noqa: E731
    return engine, sent


def test_set_audio_alts_filters_pending_empty_and_dupes() -> None:
    engine, _sent = _engine()
    engine.set_audio_alts(
        [
            "",
            "https://dead.example/audio.m4a",
            "https://alt.example/a.m4a",
            "https://alt.example/a.m4a",
        ]
    )
    assert engine._audio_alts == ["https://alt.example/a.m4a"]


def test_load_clears_audio_alts() -> None:
    engine, _sent = _engine()
    engine.load("https://x/video.mp4", "https://x/audio.m4a")
    assert engine._audio_alts == []
    engine.set_audio_alts(["https://alt.example/a.m4a"])
    engine.load("https://x/movie.mp4")
    assert engine._audio_alts == []


def test_exhaust_fails_over_to_alt_companion_without_refresh() -> None:
    engine, sent = _engine()
    exhausted = []
    engine.audio_exhausted.connect(lambda gen: exhausted.append(gen))
    engine.set_audio_alts(["https://alt.example/a.m4a", "https://alt2.example/b.m4a"])
    engine._audio_retries = 4
    engine._on_audio_verify_reply([])
    assert ["audio-add", "https://alt.example/a.m4a", "select"] in sent
    assert engine._pending_audio == "https://alt.example/a.m4a"
    assert engine._audio_alts == ["https://alt2.example/b.m4a"]
    assert engine._audio_retries == 0
    assert exhausted == []


def test_exhaust_without_alts_requests_fresh_audio() -> None:
    engine, _sent = _engine()
    exhausted = []
    engine.audio_exhausted.connect(lambda gen: exhausted.append(gen))
    engine.set_audio_alts([])
    engine._audio_retries = 4
    engine._on_audio_verify_reply([])
    assert exhausted == [1]
    assert engine._audio_refreshes == 1


def test_second_exhaust_still_gets_fresh_chance() -> None:
    engine, _sent = _engine()
    exhausted = []
    engine.audio_exhausted.connect(lambda gen: exhausted.append(gen))
    engine._audio_retries = 4
    engine._audio_refreshes = 1
    engine._on_audio_verify_reply([])
    assert exhausted == [1]
    assert engine._audio_refreshes == 2
