"""RTX Video Super Resolution / RTX Video HDR через mpv d3d11vpp.

Проверяем: масштаб VSR покрывает область видео (обычный режим и «Заполнить
экран»), строку фильтра d3d11vpp, выбор hwdec при запуске mpv, применение
фильтра только на нативном d3d11va, взаимоисключение с Anime4K и пересчёт
при смене размера окна.
"""

import types

import pytest

import main


class _FakeSettings:
    def __init__(self, store: dict):
        self.store = store

    def value(self, key, default=None):
        return self.store.get(key, default)

    def setValue(self, key, value):
        self.store[key] = value


class _FakeVideo:
    def __init__(self, w: int, h: int, dpr: float = 1.0):
        self._w = w
        self._h = h
        self._dpr = dpr

    def width(self):
        return self._w

    def height(self):
        return self._h

    def devicePixelRatioF(self):
        return self._dpr


class _FakeMpv:
    def __init__(self, w: int = 1920, h: int = 1080, hwdec: str = "d3d11va"):
        self._w = w
        self._h = h
        self._hwdec = hwdec
        self.props: dict = {}

    def set_property(self, name, value):
        self.props[name] = value

    def video_size(self):
        return (self._w, self._h)

    def hwdec_current(self):
        return self._hwdec


_SCREEN_METHODS = (
    "_toggle_rtx_vsr",
    "_toggle_rtx_hdr",
    "_rtx_enabled_changed",
    "_ensure_rtx_hwdec",
    "_hwdec_is_native",
    "_rtx_target_pixels",
    "_rtx_enabled",
    "_apply_rtx_vsr",
    "_on_mpv_hwdec",
    "_apply_enhancement",
    "_set_enhance_mode",
    "_toggle_enhancement",
    "_video_fill_enabled",
)


def _widget(monkeypatch, store=None, *, mpv=None, video=(3440, 1440), active=True):
    """Простой объект с методами LyricsScreen без инициализации QObject."""
    store = store if store is not None else {}
    monkeypatch.setattr(main, "QSettings", lambda *a, **k: _FakeSettings(store))
    scr = types.SimpleNamespace(
        _mpv=mpv,
        _video_active=active,
        _enhance_shaders="",
        video=_FakeVideo(*video),
        _gov_reset=lambda: None,
    )
    for name in _SCREEN_METHODS:
        fn = getattr(main.LyricsScreen, name, None)
        if fn is not None:
            setattr(scr, name, types.MethodType(fn, scr))
    return scr, store


def test_rtx_vsr_scale_covers_target_area():
    scale = main.rtx_vsr_scale(1920, 1080, 3440, 1440)
    assert scale == pytest.approx(1.34)
    assert 1080 * scale >= 1440  # увеличенный кадр покрывает высоту 1440p
    assert main.rtx_vsr_scale(1280, 720, 3440, 1440) == pytest.approx(2.0)
    # «Заполнить экран»: масштаб по большей стороне, чтобы закрыть полосы
    assert main.rtx_vsr_scale(1920, 1080, 3440, 1440, fill=True) == pytest.approx(1.80)
    assert main.rtx_vsr_scale(1280, 720, 3440, 1440, fill=True) == pytest.approx(2.69)
    # источник уже не меньше цели - апскейл не нужен
    assert main.rtx_vsr_scale(3840, 2160, 3440, 1440) == 0.0
    assert main.rtx_vsr_scale(1920, 1080, 1900, 1000) == 0.0
    # предел RTX VSR - 4x, мусорные размеры - без фильтра
    assert main.rtx_vsr_scale(320, 240, 3440, 1440) == 4.0
    assert main.rtx_vsr_scale(0, 0, 3440, 1440) == 0.0
    assert main.rtx_vsr_scale(1920, 1080, 0, 1440) == 0.0


def test_rtx_vf_string():
    assert main.rtx_vf_string(0.0, hdr=False) == ""
    assert main.rtx_vf_string(1.0, hdr=False) == ""
    assert (
        main.rtx_vf_string(1.34, hdr=False) == "d3d11vpp=scaling-mode=nvidia:scale=1.34"
    )
    assert (
        main.rtx_vf_string(2.0, hdr=True)
        == "d3d11vpp=scaling-mode=nvidia:scale=2.00:nvidia-true-hdr"
    )
    assert (
        main.rtx_vf_string(0.0, hdr=True)
        == "d3d11vpp=scaling-mode=nvidia:nvidia-true-hdr"
    )


def test_mpv_launch_args_rtx_hwdec(monkeypatch):
    monkeypatch.setattr(main, "_system_http_proxy", lambda: "")
    rtx = main.mpv_launch_args("mpv.exe", 42, r"\\.\pipe\a", rtx=True)
    assert "--hwdec=d3d11va" in rtx
    assert "--hwdec=auto-safe" not in rtx
    off = main.mpv_launch_args("mpv.exe", 42, r"\\.\pipe\a")
    assert "--hwdec=auto-safe" in off
    audio = main.mpv_launch_args("mpv.exe", None, r"\\.\pipe\a", rtx=True)
    assert "--hwdec=auto-safe" in audio
    assert "--hwdec=d3d11va" not in audio


def test_toggle_rtx_vsr_applies_filter_and_disables_anime4k(monkeypatch):
    mpv = _FakeMpv(1920, 1080, "d3d11va")
    scr, store = _widget(
        monkeypatch, {"video_enhance": "anime4k"}, mpv=mpv, video=(3440, 1440)
    )
    scr._toggle_rtx_vsr(True)
    assert store["rtx_vsr"] == "true"
    assert store["video_enhance"] == "off"
    assert mpv.props["glsl-shaders"] == ""
    assert mpv.props["vf"] == "d3d11vpp=scaling-mode=nvidia:scale=1.34"
    scr._toggle_rtx_vsr(False)
    assert mpv.props["vf"] == ""


def test_toggle_rtx_hdr_adds_true_hdr_flag(monkeypatch):
    mpv = _FakeMpv(1920, 1080, "d3d11va")
    scr, store = _widget(monkeypatch, mpv=mpv, video=(3440, 1440))
    scr._toggle_rtx_hdr(True)
    assert store["rtx_hdr"] == "true"
    assert store["video_enhance"] == "off"
    assert mpv.props["vf"] == "d3d11vpp=scaling-mode=nvidia:nvidia-true-hdr"
    scr._toggle_rtx_vsr(True)
    assert mpv.props["vf"] == "d3d11vpp=scaling-mode=nvidia:scale=1.34:nvidia-true-hdr"
    scr._toggle_rtx_hdr(False)
    assert mpv.props["vf"] == "d3d11vpp=scaling-mode=nvidia:scale=1.34"


def test_rtx_skipped_without_native_d3d11va(monkeypatch):
    mpv = _FakeMpv(1920, 1080, "d3d11va-copy")
    scr, store = _widget(monkeypatch, mpv=mpv, video=(3440, 1440))
    scr._toggle_rtx_vsr(True)
    assert mpv.props.get("vf", "") == ""
    # пытаемся переключить декодер на нативный d3d11va
    assert mpv.props.get("hwdec") == "d3d11va"
    # пришёл ответ hwdec-current=d3d11va - фильтр применился
    mpv._hwdec = "d3d11va"
    scr._on_mpv_hwdec("d3d11va")
    assert mpv.props["vf"] == "d3d11vpp=scaling-mode=nvidia:scale=1.34"


def test_toggle_anime4k_disables_rtx(monkeypatch):
    mpv = _FakeMpv(1920, 1080, "d3d11va")
    scr, store = _widget(
        monkeypatch,
        {"rtx_vsr": "true", "rtx_hdr": "true"},
        mpv=mpv,
        video=(3440, 1440),
    )
    scr._toggle_enhancement(True)
    assert store["video_enhance"] == "anime4k"
    assert store["rtx_vsr"] == "false"
    assert store["rtx_hdr"] == "false"
    assert mpv.props["glsl-shaders"].endswith("Anime4K_Upscale_CNN_x2_M.glsl")
    assert mpv.props["vf"] == ""


def test_rtx_scale_recomputed_on_window_size(monkeypatch):
    mpv = _FakeMpv(1920, 1080, "d3d11va")
    scr, store = _widget(monkeypatch, {"rtx_vsr": "true"}, mpv=mpv, video=(2560, 1440))
    scr._apply_rtx_vsr()
    assert mpv.props["vf"].endswith("scale=1.34")
    scr.video = _FakeVideo(3840, 2160)
    scr._apply_rtx_vsr()
    assert mpv.props["vf"].endswith("scale=2.00")
    scr.video = _FakeVideo(1280, 720)
    scr._apply_rtx_vsr()
    assert mpv.props["vf"] == ""


def test_engine_hwdec_current_and_video_size(qapp):
    engine = main.MpvEngine(None)
    seen = []
    engine.hwdec_changed.connect(seen.append)
    engine._handle({"request_id": 12, "data": "d3d11va"})
    assert engine.hwdec_current() == "d3d11va"
    engine._handle({"request_id": 6, "data": {"w": 1920, "h": 1080}})
    assert engine.video_size() == (1920, 1080)
    assert seen == ["d3d11va"]
