"""Звуковые профили: bs2b для наушников и SOFA HRTF (sofalizer) для 5.1.

Папка assets/sofa должна содержать MIT KEMAR SOFA (свободная лицензия,
атрибуция в THIRD_PARTY_LICENSES); ffmpeg-цепочки остаются на crossfeed,
потому что системный ffmpeg без bs2b/sofalizer, а mpv — с ними.
"""

from pathlib import Path

import main


class _FakeSettings:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=None):
        return self.values.get(key, default)


class _FakeEngine:
    def __init__(self, codec="ac3"):
        self.props = {}
        self.af = None
        self.channels = None
        self.codec = codec

    def set_property(self, name, value):
        self.props[name] = value

    def set_audio_filter(self, name):
        self.af = name

    def set_audio_channels(self, channels):
        self.channels = channels

    def audio_codec(self):
        return self.codec


def _apply(values, codec="ac3", music=False):
    engine = _FakeEngine(codec=codec)
    main.apply_mpv_audio(
        engine,
        _FakeSettings(values),
        2,
        music=music,
    )
    return engine


def test_sofa_asset_bundled_and_filter_ready():
    path = main.sofa_hrtf_path()
    assert path and Path(path).is_file()
    assert Path(path).name == "mit_kemar_normal_pinna.sofa"
    flt = main.mpv_hrtf_filter()
    assert flt.startswith("sofalizer=sofa=")
    assert flt.endswith(":gain=1.0")
    assert "\\:" in flt  # двоеточие диска экранировано для lavfi-графа


def test_sofa_custom_setting_overrides_bundled(tmp_path):
    custom = tmp_path / "my sofa.sofa"
    custom.write_bytes(b"x")
    settings = _FakeSettings({"sofa_hrtf": str(custom)})
    assert Path(main.sofa_hrtf_path(settings)) == custom
    flt = main.mpv_hrtf_filter(settings)
    expected = str(custom).replace("\\", "/").replace(":", "\\\\:")
    assert f"sofalizer=sofa={expected}:gain=1.0" == flt


def test_headphones_profile_uses_bs2b_in_mpv():
    assert main.mpv_audio_filter("headphones") == "bs2b=profile=cmoy"
    assert main.mpv_audio_filter("binaural") == "bs2b=profile=cmoy"
    # ffmpeg-сборка без bs2b: скачивание/ffplay остаются на crossfeed
    ff = main.build_audio_filters(profile="headphones")
    assert "crossfeed=strength" in ff and "bs2b" not in ff
    chain = main.mpv_music_chain("headphones", False, 2)
    assert "bs2b=profile=cmoy" in chain and "crossfeed" not in chain


def test_binaural_video_chain_orders_upmix_before_sofalizer():
    sofa = main.mpv_hrtf_filter()
    chain = main.mpv_audio_chain(False, 2, "", hrtf_filter=sofa)
    assert chain.startswith("lavfi=[")
    assert "surround,aformat=channel_layouts=5.1," + sofa in chain
    assert chain.index("surround") < chain.index("sofalizer") < chain.index("alimiter")
    assert "stereowiden" not in chain
    # настоящий 5.1 не апмиксится, а сразу идёт в HRTF
    src51 = main.mpv_audio_chain(False, 6, "", hrtf_filter=sofa)
    assert "surround" not in src51 and "aformat=channel_layouts=5.1," + sofa in src51
    # upmix off: без surround, но sofalizer всё равно виртуализирует
    off = main.mpv_audio_chain(False, 2, "", hrtf_filter=sofa, upmix_mode="off")
    assert "surround" not in off and "sofalizer" in off


def test_binaural_music_chain_keeps_eq_norm_and_spatializes():
    sofa = main.mpv_hrtf_filter()
    chain = main.mpv_music_chain(
        "binaural",
        False,
        2,
        normalize="loudnorm",
        hrtf_filter=sofa,
    )
    assert "equalizer=" in chain and "loudnorm=" in chain
    assert "surround" in chain and "sofalizer" in chain
    assert "stereowiden" not in chain and "crossfeed" not in chain
    assert chain.index("loudnorm") < chain.index("sofalizer") < chain.index("alimiter")


def test_apply_headphones_uses_valid_downmix_flag_and_bs2b():
    engine = _apply({"audio_profile": "headphones", "mpv_51": "false"})
    assert engine.props.get("audio-normalize-downmix") == "no"
    assert engine.af == "bs2b=profile=cmoy"
    assert engine.channels == "auto"


def test_apply_binaural_overrides_surround_and_outputs_stereo_chain():
    engine = _apply({"audio_profile": "binaural", "mpv_51": "true"})
    assert engine.props.get("audio-normalize-downmix") == "no"
    assert engine.channels == "auto"
    assert engine.af.startswith("lavfi=[")
    assert "surround" in engine.af and "sofalizer" in engine.af
    assert "stereowiden" not in engine.af


def test_apply_binaural_music_uses_sofalizer():
    engine = _apply(
        {"audio_profile": "binaural", "mpv_51": "false"},
        music=True,
    )
    assert engine.channels == "auto"
    assert "sofalizer" in engine.af and "loudnorm=" in engine.af


def test_apply_binaural_falls_back_to_bs2b_without_sofa(monkeypatch):
    monkeypatch.setattr(main, "sofa_hrtf_path", lambda *_a, **_k: "")
    engine = _apply({"audio_profile": "binaural", "mpv_51": "false"})
    assert engine.af == "bs2b=profile=cmoy"
    assert engine.channels == "auto"
    assert engine.props.get("audio-normalize-downmix") == "no"


def test_audio_profile_choices_cover_all_modes():
    for key in ("stereo", "cinema", "headphones", "binaural"):
        assert key in main.AUDIO_PROFILE_FILTERS
        assert key in main.AUDIO_PROFILE_LABELS


def test_release_bundles_assets_directory():
    """Установленный exe должен видеть shaders и sofa (раньше assets терялись)."""
    root = Path(__file__).resolve().parents[1]
    release = (root / "release.ps1").read_text(encoding="utf-8")
    spec = (root / "EngineX Player.spec").read_text(encoding="utf-8")
    assert "--add-data" in release and "assets;assets" in release
    assert "assets" in spec
