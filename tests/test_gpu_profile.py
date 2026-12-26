"""Авто-профиль для слабых GPU: классификация карты, стартовый режим
улучшения и предупреждения при выборе тяжёлых режимов (RIFE/Anime4K)."""

import types

import main


class _FakeSettings:
    def __init__(self, store):
        self.store = store

    def value(self, key, default=None):
        return self.store.get(key, default)

    def setValue(self, key, value):
        self.store[key] = value

    def contains(self, key):
        return key in self.store


# --- классификация GPU ---


def test_gpu_tier_weak_cards():
    assert main.gpu_tier(["Radeon RX 570 Series"]) == "weak"
    assert main.gpu_tier(["Radeon RX 580"]) == "weak"
    assert main.gpu_tier(["NVIDIA GeForce GT 1030"]) == "weak"
    assert main.gpu_tier(["Intel(R) UHD Graphics 620"]) == "weak"
    assert main.gpu_is_weak(["Radeon RX 570 Series"]) is True


def test_gpu_tier_not_weak_for_stronger_cards():
    assert main.gpu_tier(["NVIDIA GeForce RTX 4070"]) == "strong"
    assert main.gpu_tier(["AMD Radeon RX 7700 XT"]) == "strong"
    # RX 5700 — уже Navi, не путать с RX 570 на Polaris
    assert main.gpu_tier(["AMD Radeon RX 5700 XT"]) != "weak"
    assert main.gpu_is_weak(["NVIDIA GeForce RTX 4070"]) is False
    assert main.gpu_tier([]) == "unknown"
    assert main.gpu_tier(["Mystery GC 9000"]) == "unknown"


# --- стартовый режим и предупреждения ---


def test_default_enhance_mode_by_tier():
    assert main.default_enhance_mode(["Radeon RX 570 Series"]) == "sharpen"
    assert main.default_enhance_mode(["NVIDIA GeForce RTX 4070"]) == "off"
    assert main.default_enhance_mode([]) == "off"


def test_enhance_mode_warning_only_heavy_on_weak():
    weak = ["Radeon RX 570 Series"]
    strong = ["NVIDIA GeForce RTX 4070"]
    warn_rife = main.enhance_mode_warning("rife", weak)
    assert warn_rife and "RIFE" in warn_rife
    assert main.enhance_mode_warning("anime4k", weak)
    assert main.enhance_mode_warning("rife", strong) is None
    assert main.enhance_mode_warning("sharpen", weak) is None
    assert main.enhance_mode_warning("fsr", weak) is None
    assert main.enhance_mode_warning("off", weak) is None


def test_seed_initial_enhance_mode_only_for_weak_without_key():
    store = {}
    settings = _FakeSettings(store)
    assert main.seed_initial_enhance_mode(settings, ["Radeon RX 570 Series"]) is True
    assert store["video_enhance"] == "sharpen"

    store2 = {"video_enhance": "rife"}  # пользователь уже выбрал сам
    assert (
        main.seed_initial_enhance_mode(_FakeSettings(store2), ["Radeon RX 570 Series"])
        is False
    )
    assert store2["video_enhance"] == "rife"

    store3 = {}
    assert (
        main.seed_initial_enhance_mode(
            _FakeSettings(store3), ["NVIDIA GeForce RTX 4070"]
        )
        is False
    )
    assert "video_enhance" not in store3


# --- предупреждение при выборе режима на слабом GPU ---


class _FakeMpv:
    def __init__(self):
        self.props = {}

    def set_property(self, name, value):
        self.props[name] = value


def _screen(store, monkeypatch, adapters):
    monkeypatch.setattr(main, "QSettings", lambda *a, **k: _FakeSettings(store))
    monkeypatch.setattr(main, "display_adapter_names", lambda: adapters)
    statuses = []
    scr = types.SimpleNamespace(
        _mpv=_FakeMpv(),
        _enhance_shaders="",
        _gov_reset=lambda: None,
        _apply_rtx_vsr=lambda: None,
        _rtx_supported=False,
        set_video_status=lambda text: statuses.append(text),
        _statuses=statuses,
    )
    for name in ("_apply_enhancement", "_set_enhance_mode"):
        fn = getattr(main.LyricsScreen, name, None)
        assert fn is not None, name
        setattr(scr, name, types.MethodType(fn, scr))
    return scr


def test_set_enhance_mode_warns_on_rife_for_weak_gpu(monkeypatch):
    scr = _screen({}, monkeypatch, ["Radeon RX 570 Series"])
    scr._set_enhance_mode("rife")
    assert any("RIFE" in text for text in scr._statuses)


def test_set_enhance_mode_no_warning_for_sharpen_on_weak(monkeypatch):
    scr = _screen({}, monkeypatch, ["Radeon RX 570 Series"])
    scr._set_enhance_mode("sharpen")
    assert not any("RIFE" in text or "тяж" in text.lower() for text in scr._statuses)


def test_set_enhance_mode_no_warning_on_strong_gpu(monkeypatch):
    scr = _screen({}, monkeypatch, ["NVIDIA GeForce RTX 4070"])
    scr._set_enhance_mode("rife")
    assert scr._statuses == []
