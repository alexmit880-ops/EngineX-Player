"""RTX Video VSR/HDR доступны только на NVIDIA RTX.

Проверяем пользовательские последствия: на AMD/Intel/GTX опций нет в меню,
старые сохранённые rtx_vsr/rtx_hdr сбрасываются, mpv не запускается с
RTX-декодером и фильтр d3d11vpp=scaling-mode=nvidia не выставляется;
на NVIDIA RTX опции на месте и настройки работают.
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

    def sync(self):
        pass


class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)


class _FakeAction:
    def __init__(self, text):
        self._text = text
        self.checked = False
        self.checkable = False
        self.triggered = _Signal()
        self.toggled = _Signal()

    def text(self):
        return self._text

    def setCheckable(self, value):
        self.checkable = bool(value)

    def setChecked(self, value):
        self.checked = bool(value)

    def isChecked(self):
        return self.checked

    def setEnabled(self, _value):
        pass


class _FakeMenu:
    created = []

    def __init__(self, parent=None):
        self.parent = parent
        self.actions = []
        self.submenus = {}
        _FakeMenu.created.append(self)

    def addAction(self, text):
        action = _FakeAction(text)
        self.actions.append(action)
        return action

    def addMenu(self, text):
        submenu = _FakeMenu(self)
        self.submenus[text] = submenu
        return submenu

    def addSeparator(self):
        pass

    def exec(self, *args, **kwargs):
        return None


class _FakeVideo:
    def width(self):
        return 3440

    def height(self):
        return 1440

    def devicePixelRatioF(self):
        return 1.0


class _FakeMpv:
    def __init__(self, w=1920, h=1080, hwdec="d3d11va"):
        self._w = w
        self._h = h
        self._hwdec = hwdec
        self.props = {}

    def set_property(self, name, value):
        self.props[name] = value

    def video_size(self):
        return (self._w, self._h)

    def hwdec_current(self):
        return self._hwdec


@pytest.fixture(scope="session")
def qapp():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def _fake_qsettings(monkeypatch, store):
    settings = _FakeSettings(store)
    monkeypatch.setattr(main, "QSettings", lambda *a, **k: settings)
    return settings


def _real_screen(monkeypatch, store, *, supported):
    _fake_qsettings(monkeypatch, store)
    monkeypatch.setattr(
        main, "rtx_hardware_supported", lambda: supported, raising=False
    )
    _FakeMenu.created = []
    monkeypatch.setattr(main, "QMenu", _FakeMenu)
    screen = main.LyricsScreen(lambda: 0)
    return screen


def _top_menu_texts(screen):
    _FakeMenu.created = []
    screen._show_video_menu()
    assert _FakeMenu.created, "меню настроек видео не было построено"
    return [action.text() for action in _FakeMenu.created[0].actions]


_MENU_METHODS = (
    "_rtx_enabled",
    "_apply_rtx_vsr",
    "_toggle_rtx_vsr",
    "_toggle_rtx_hdr",
    "_rtx_enabled_changed",
    "_apply_mpv_hwdec",
    "_hwdec_is_native",
    "_rtx_target_pixels",
    "_video_fill_enabled",
    "_ensure_rtx_hwdec",
)


def _fake_screen(monkeypatch, store, mpv):
    _fake_qsettings(monkeypatch, store)
    scr = types.SimpleNamespace(
        _mpv=mpv,
        _video_active=True,
        _rtx_supported=False,
        _enhance_shaders="",
        video=_FakeVideo(),
        _gov_reset=lambda: None,
    )
    for name in _MENU_METHODS:
        fn = getattr(main.LyricsScreen, name, None)
        if fn is not None:
            setattr(scr, name, types.MethodType(fn, scr))
    return scr


@pytest.mark.parametrize(
    "name, expected",
    [
        ("Radeon RX 570 Series", False),
        ("AMD Radeon RX 6800 XT", False),
        ("Intel(R) UHD Graphics 630", False),
        ("NVIDIA GeForce GTX 1660 SUPER", False),
        ("NVIDIA GeForce GTX 1080 Ti", False),
        ("", False),
        ("NVIDIA GeForce RTX 3060", True),
        ("NVIDIA GeForce RTX 4070 Laptop GPU", True),
        ("NVIDIA RTX A4000", True),
        ("NVIDIA RTX PRO 6000 Blackwell Workstation Edition", True),
        ("Quadro RTX 6000", True),
        ("NVIDIA TITAN RTX", True),
    ],
)
def test_only_nvidia_rtx_adapters_are_supported(name, expected):
    assert main.is_nvidia_rtx_gpu(name) is expected


def test_rtx_hardware_needs_an_rtx_adapter_in_the_machine(monkeypatch):
    monkeypatch.setattr(main, "display_adapter_names", lambda: ["Radeon RX 570 Series"])
    assert main.rtx_hardware_supported() is False

    monkeypatch.setattr(
        main,
        "display_adapter_names",
        lambda: [
            "Intel(R) UHD Graphics",
            "NVIDIA GeForce RTX 4060 Laptop GPU",
        ],
    )
    assert main.rtx_hardware_supported() is True


def test_video_menu_hides_rtx_options_on_non_rtx_gpu(qapp, monkeypatch):
    store = {"rtx_vsr": "true", "rtx_hdr": "true"}
    screen = _real_screen(monkeypatch, store, supported=False)
    texts = _top_menu_texts(screen)
    assert not [t for t in texts if "RTX" in t], texts
    # заодно старые сохранённые настройки RTX сброшены
    assert store["rtx_vsr"] == "false"
    assert store["rtx_hdr"] == "false"
    screen.deleteLater()


def test_video_menu_shows_rtx_options_on_rtx_gpu(qapp, monkeypatch):
    store = {"rtx_vsr": "false", "rtx_hdr": "false"}
    screen = _real_screen(monkeypatch, store, supported=True)
    texts = _top_menu_texts(screen)
    assert any("RTX Video Super Resolution" in t for t in texts), texts
    assert any("RTX Video HDR" in t for t in texts), texts
    screen.deleteLater()


def test_stale_rtx_prefs_are_cleared_at_startup_on_non_rtx(qapp, monkeypatch):
    store = {"rtx_vsr": "true", "rtx_hdr": "true"}
    screen = _real_screen(monkeypatch, store, supported=False)
    assert screen._rtx_supported is False
    assert store["rtx_vsr"] == "false"
    assert store["rtx_hdr"] == "false"
    screen.deleteLater()


def test_non_rtx_never_gets_rtx_filter_or_rtx_decoder(monkeypatch):
    mpv = _FakeMpv()
    store = {"rtx_vsr": "true", "rtx_hdr": "false", "video_enhance": "off"}
    scr = _fake_screen(monkeypatch, store, mpv)

    assert scr._rtx_enabled() is False
    scr._apply_rtx_vsr()
    assert mpv.props.get("vf", "") == ""

    scr._apply_mpv_hwdec()
    assert mpv.props.get("hwdec") == "auto-safe"
    assert mpv.props.get("hwdec") != "d3d11va"

    scr._toggle_rtx_vsr(True)
    assert store["rtx_vsr"] != "true"
    assert mpv.props.get("vf", "") == ""


def test_rtx_settings_have_no_effect_without_rtx_gpu(monkeypatch):
    store = {"rtx_vsr": "true", "rtx_hdr": "true"}
    _fake_qsettings(monkeypatch, store)
    monkeypatch.setattr(main, "rtx_hardware_supported", lambda: False, raising=False)
    assert main.rtx_prefs_enabled() is False

    monkeypatch.setattr(main, "rtx_hardware_supported", lambda: True, raising=False)
    assert main.rtx_prefs_enabled() is True
