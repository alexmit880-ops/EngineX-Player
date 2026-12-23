"""Лёгкие шейдеры улучшения видео: FSR 1.0, adaptive-sharpen и Anime4K.

Проверяем выбор шейдеров по режиму video_enhance, взаимоисключение с RTX,
настройку glsl-shaders в mpv и сохранение старого переключателя Anime4K.
"""

import types

import pytest

import main


class _FakeSettings:
    def __init__(self, store):
        self.store = store

    def value(self, key, default=None):
        return self.store.get(key, default)

    def setValue(self, key, value):
        self.store[key] = value


class _FakeMpv:
    def __init__(self):
        self.props = {}

    def set_property(self, name, value):
        self.props[name] = value


def _screen(store, mpv):
    scr = types.SimpleNamespace(
        _mpv=mpv,
        _enhance_shaders="",
        _gov_reset=lambda: None,
        _apply_rtx_vsr=lambda: None,
    )
    for name in ("_apply_enhancement", "_set_enhance_mode", "_toggle_enhancement"):
        fn = getattr(main.LyricsScreen, name, None)
        if fn is not None:
            setattr(scr, name, types.MethodType(fn, scr))
    return scr


def test_fsr_shader_files_bundled():
    paths = main.enhance_shader_paths("fsr")
    assert len(paths) == 2
    assert paths[0].endswith("FSR.glsl") and paths[1].endswith("adaptive-sharpen.glsl")
    for path in paths:
        assert main.Path(path).is_file()
    fsr = main.Path(paths[0]).read_text(encoding="utf-8")
    assert "//!HOOK" in fsr and "EASU" in fsr and "RCAS" in fsr


def test_sharpen_only_and_anime4k_and_off_modes():
    sharp = main.enhance_shader_paths("sharpen")
    assert len(sharp) == 1 and sharp[0].endswith("adaptive-sharpen.glsl")
    anime = main.enhance_shader_paths("anime4k")
    assert len(anime) == 1 and anime[0].endswith("Anime4K_Upscale_CNN_x2_M.glsl")
    assert main.enhance_shader_paths("off") == []
    assert main.enhance_shader_paths("") == []
    assert main.enhance_shader_paths("nope") == []


def test_set_enhance_mode_fsr_applies_shaders_and_disables_rtx(monkeypatch):
    store = {"rtx_vsr": "true", "rtx_hdr": "false", "video_enhance": "off"}
    settings = _FakeSettings(store)
    monkeypatch.setattr(main, "QSettings", lambda *_a, **_k: settings)
    mpv = _FakeMpv()
    scr = _screen(store, mpv)
    scr._set_enhance_mode("fsr")
    assert store["video_enhance"] == "fsr"
    assert store["rtx_vsr"] == "false" and store["rtx_hdr"] == "false"
    shaders = mpv.props["glsl-shaders"]
    assert "FSR.glsl" in shaders and "adaptive-sharpen.glsl" in shaders
    assert scr._enhance_shaders == shaders


def test_set_enhance_mode_off_clears_shaders(monkeypatch):
    store = {"video_enhance": "sharpen"}
    settings = _FakeSettings(store)
    monkeypatch.setattr(main, "QSettings", lambda *_a, **_k: settings)
    mpv = _FakeMpv()
    scr = _screen(store, mpv)
    scr._apply_enhancement()
    assert mpv.props["glsl-shaders"].endswith("adaptive-sharpen.glsl")
    scr._set_enhance_mode("off")
    assert store["video_enhance"] == "off"
    assert mpv.props["glsl-shaders"] == ""


def test_toggle_enhancement_compat_sets_anime4k(monkeypatch):
    store = {"rtx_vsr": "false", "rtx_hdr": "false", "video_enhance": "off"}
    settings = _FakeSettings(store)
    monkeypatch.setattr(main, "QSettings", lambda *_a, **_k: settings)
    mpv = _FakeMpv()
    scr = _screen(store, mpv)
    scr._toggle_enhancement(True)
    assert store["video_enhance"] == "anime4k"
    assert mpv.props["glsl-shaders"].endswith("Anime4K_Upscale_CNN_x2_M.glsl")
    scr._toggle_enhancement(False)
    assert store["video_enhance"] == "off"
    assert mpv.props["glsl-shaders"] == ""


@pytest.mark.parametrize("mode", ["fsr", "sharpen", "anime4k"])
def test_unknown_or_bad_enhance_mode_is_ignored(monkeypatch, mode):
    store = {"video_enhance": mode}
    settings = _FakeSettings(store)
    monkeypatch.setattr(main, "QSettings", lambda *_a, **_k: settings)
    mpv = _FakeMpv()
    scr = _screen(store, mpv)
    scr._apply_enhancement()
    assert mpv.props["glsl-shaders"]
    scr._set_enhance_mode("bad-mode")
    assert store["video_enhance"] == mode
