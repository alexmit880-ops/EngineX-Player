"""FxSound-стиль эффектов звука: «Улучшение» и «Ночной режим».

Проверяем состав фильтров (бас/эксайтер/динамический эквалайзер/компрессор),
порядок в цепочках mpv (видео, 5.1, SOFA HRTF, музыка), применение в
apply_mpv_audio, обход при SPDIF pass-through и сохранение настройки из меню.
"""

import types

import main


class _FakeEngine:
    def __init__(self, codec="aac"):
        self.codec = codec
        self.props = {}
        self.af = ""
        self.channels = ""

    def set_property(self, name, value):
        self.props[name] = value

    def audio_codec(self):
        return self.codec

    def set_audio_filter(self, value):
        self.af = value

    def set_audio_channels(self, value):
        self.channels = value


class _FakeSettings:
    def __init__(self, data):
        self.data = data

    def value(self, key, default=None):
        return self.data.get(key, default)

    def setValue(self, key, value):
        self.data[key] = value


class _FakeLabel:
    def __init__(self):
        self.text = ""

    def setText(self, value):
        self.text = value


def test_audio_fx_filter_modes():
    assert main.audio_fx_filter("off") == ""
    assert main.audio_fx_filter("") == ""
    assert main.audio_fx_filter("unknown") == ""

    enhance = main.audio_fx_filter("enhance")
    assert "lowshelf=" in enhance and "g=2.5" in enhance
    assert "aexciter=" in enhance
    assert "adynamicequalizer=" in enhance and "mode=boostbelow" in enhance

    night = main.audio_fx_filter("night")
    assert "acompressor=" in night
    assert "dynaudnorm=" in night
    assert "adynamicequalizer=" in night and "mode=boostbelow" in night


def test_mpv_audio_chain_applies_fx_before_profile_and_limiter():
    fx = main.audio_fx_filter("enhance")
    chain = main.mpv_audio_chain(False, 2, "stereowiden", fx_filter=fx)
    assert chain.startswith("lavfi=[")
    body = chain[len("lavfi=[") : -1]
    assert body.index("lowshelf=") < body.index("stereowiden") < body.index("alimiter=")

    surround = main.mpv_audio_chain(True, 2, "stereowiden", fx_filter=fx)
    assert "lowshelf=" in surround and "surround," in surround
    assert surround.index("lowshelf=") < surround.index("surround,")

    hrtf = main.mpv_audio_chain(
        False, 2, "", fx_filter=fx, hrtf_filter="sofalizer=sofa=test:gain=1.0"
    )
    assert hrtf.index("lowshelf=") < hrtf.index("sofalizer=") < hrtf.index("alimiter=")


def test_mpv_music_chain_includes_fx_after_norm():
    fx = main.audio_fx_filter("night")
    chain = main.mpv_music_chain("cinema", normalize="loudnorm", fx_filter=fx)
    body = chain[len("lavfi=[") : -1]
    assert "loudnorm=" in body and "dynaudnorm=" in body
    assert (
        body.index("loudnorm=") < body.index("dynaudnorm=") < body.index("stereowiden")
    )
    assert "alimiter=" in body


def test_apply_mpv_audio_enhances_video_and_music():
    engine = _FakeEngine("aac")
    main.apply_mpv_audio(
        engine,
        _FakeSettings({"audio_fx": "enhance", "audio_profile": "stereo"}),
        2,
    )
    assert "lowshelf=" in engine.af and "aexciter=" in engine.af
    assert "adynamicequalizer=" in engine.af and engine.channels == "auto"

    # AC-3: компрессор DRC не дублируется, но FxSound-фильтры работают
    engine = _FakeEngine("ac3")
    main.apply_mpv_audio(
        engine,
        _FakeSettings({"audio_fx": "enhance", "audio_profile": "headphones"}),
        2,
    )
    assert "acompressor=" not in engine.af
    assert "lowshelf=" in engine.af and "aexciter=" in engine.af
    assert "bs2b=" in engine.af

    engine = _FakeEngine("aac")
    main.apply_mpv_audio(
        engine,
        _FakeSettings({"audio_fx": "enhance", "audio_profile": "cinema"}),
        2,
        music=True,
    )
    assert "equalizer=" in engine.af and "aexciter=" in engine.af
    assert engine.channels == "auto"


def test_apply_mpv_audio_night_mode_sets_drc_and_dynamic_norm():
    engine = _FakeEngine("ac3")
    main.apply_mpv_audio(
        engine,
        _FakeSettings({"audio_fx": "night", "audio_profile": "stereo"}),
        2,
    )
    assert engine.props["ad-lavc-o"] == "drc_scale=1.0"
    assert "acompressor=" in engine.af and "dynaudnorm=" in engine.af


def test_apply_mpv_audio_skips_fx_for_spdif_passthrough():
    engine = _FakeEngine("ac3")
    main.apply_mpv_audio(
        engine,
        _FakeSettings(
            {
                "audio_fx": "enhance",
                "audio_profile": "stereo",
                "spdif_passthrough": "true",
            }
        ),
        2,
    )
    assert "aexciter" not in engine.af and "lowshelf" not in engine.af
    assert engine.af == main.mpv_audio_filter("stereo")


def test_set_audio_fx_saves_setting_and_updates_status(monkeypatch):
    store = {"audio_fx": "off"}
    monkeypatch.setattr(main, "QSettings", lambda *_a, **_k: _FakeSettings(store))
    screen = types.SimpleNamespace(
        settings=_FakeSettings(store),
        lbl_status=_FakeLabel(),
        _refresh_mpv_audio=lambda: None,
    )
    screen._set_audio_fx = types.MethodType(main.MusicWidget._set_audio_fx, screen)

    screen._set_audio_fx("enhance")
    assert store["audio_fx"] == "enhance"
    assert "Улучшение" in screen.lbl_status.text

    screen._set_audio_fx("night")
    assert store["audio_fx"] == "night"
    assert "Ночной" in screen.lbl_status.text

    screen._set_audio_fx("bogus")
    assert store["audio_fx"] == "night"
