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


class _FakeSettings:
    def __init__(self, values):
        self._values = values

    def value(self, key, default=None):
        return self._values.get(key, default)


class _FakeEngine:
    def __init__(self):
        self.props = {}

    def set_property(self, name, value):
        self.props[name] = value

    def audio_codec(self):
        return "aac"

    def set_audio_filter(self, _chain):
        pass

    def set_audio_channels(self, _channels):
        pass


def _apply(values):
    engine = _FakeEngine()
    main.apply_mpv_audio(engine, _FakeSettings(values), 2)
    return engine.props


def test_headphones_profile_keeps_valid_downmix_flag() -> None:
    # mpv принимает у audio-normalize-downmix только yes/no; binaural был ошибкой
    props = _apply({"audio_profile": "headphones"})
    assert props.get("audio-normalize-downmix") == "no"
    assert props.get("ad-spdif") == ""


def test_stereo_profile_no_binaural_downmix() -> None:
    props = _apply({"audio_profile": "stereo"})
    assert props.get("audio-normalize-downmix") == "no"


def test_headphones_with_surround_keeps_direct_51() -> None:
    props = _apply({"audio_profile": "headphones", "mpv_51": "true"})
    assert props.get("audio-normalize-downmix") == "no"


def test_spdif_passthrough_property() -> None:
    props = _apply({"audio_profile": "cinema", "spdif_passthrough": "true"})
    assert props.get("ad-spdif") == "ac3,dts,eac3,truehd"


def test_dead_audio_host_marking() -> None:
    main._DEAD_AUDIO_HOSTS.clear()
    assert not main._audio_host_dead("https://rr1---sn-x.googlevideo.com/a")
    main.note_dead_audio_host("https://rr1---sn-x.googlevideo.com/a")
    assert main._audio_host_dead("https://rr1---sn-x.googlevideo.com/b")
    assert not main._audio_host_dead("https://rr2---sn-y.googlevideo.com/a")
    assert not main._audio_host_dead("")
    main._DEAD_AUDIO_HOSTS.clear()


def test_load_with_separate_audio_holds_pause() -> None:
    engine, sent = _engine()
    engine.load("https://x/video.mp4", "https://x/audio.m4a")
    assert ["set_property", "pause", True] in sent
    assert sent.index(["set_property", "pause", True]) < _loadfile_index(sent)
    assert engine._await_audio_start is True


def test_load_muxed_does_not_hold_pause() -> None:
    engine, sent = _engine()
    engine.load("https://x/muxed.mp4", "")
    assert ["set_property", "pause", True] not in sent
    assert engine._await_audio_start is False


def test_append_updates_audio_file_for_gapless_next_track() -> None:
    engine, sent = _engine()
    engine.load("https://x/v1.mp4", "https://x/a1.m4a")
    sent.clear()
    engine.load("https://x/v2.mp4", "https://x/a2.m4a", append=True)
    assert _audio_file_commands(sent) == [
        ["set_property", "audio-file", "https://x/a2.m4a"]
    ]
    set_index = sent.index(["set_property", "audio-file", "https://x/a2.m4a"])
    assert set_index < _loadfile_index(sent)


def test_append_clears_audio_file_for_muxed_next_track() -> None:
    engine, sent = _engine()
    engine.load("https://x/v1.m3u8", "https://x/a1.m4a")
    sent.clear()
    engine.load("https://x/local.mp4", "", append=True)
    assert _audio_file_commands(sent) == [["set_property", "audio-file", ""]]
