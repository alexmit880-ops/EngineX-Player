"""Регрессия: отдельное аудио в видео идёт через audio-file ДО loadfile,
а свойство обязательно сбрасывается между файлами (иначе следующий клип
подхватывает чужой мёртвый аудиопоток и играет беззвучно)."""

import main


def _engine():
    engine = main.MpvEngine.__new__(main.MpvEngine)
    main.QObject.__init__(engine)
    engine._custom_ua = False
    engine._default_user_agent = ""
    engine._custom_referrer = False
    engine._default_referrer = ""
    sent = []
    engine._send = lambda command, request_id=None: sent.append(command)  # noqa: E731
    return engine, sent


def _audio_file_commands(sent):
    return [cmd for cmd in sent if cmd[:2] == ["set_property", "audio-file"]]


def _loadfile_index(sent):
    return next(i for i, cmd in enumerate(sent) if cmd and cmd[0] == "loadfile")


def test_audio_file_set_before_loadfile_for_separate_audio() -> None:
    engine, sent = _engine()
    engine.load("https://x/video.mp4", "https://x/audio.m4a")
    assert _audio_file_commands(sent) == [
        ["set_property", "audio-file", "https://x/audio.m4a"]
    ]
    set_index = sent.index(["set_property", "audio-file", "https://x/audio.m4a"])
    assert set_index < _loadfile_index(sent)


def test_audio_file_cleared_when_next_clip_has_no_separate_audio() -> None:
    engine, sent = _engine()
    engine.load("https://x/video.m3u8", "https://x/audio.m4a")
    sent.clear()
    engine.load("https://x/muxed.mp4", "")
    assert _audio_file_commands(sent) == [["set_property", "audio-file", ""]]
    clear_index = sent.index(["set_property", "audio-file", ""])
    assert clear_index < _loadfile_index(sent)


def test_audio_file_updated_between_separate_audio_clips() -> None:
    engine, sent = _engine()
    engine.load("https://x/v1.mp4", "https://x/a1.m4a")
    engine.load("https://x/v2.mp4", "https://x/a2.m4a")
    assert _audio_file_commands(sent) == [
        ["set_property", "audio-file", "https://x/a1.m4a"],
        ["set_property", "audio-file", "https://x/a2.m4a"],
    ]
