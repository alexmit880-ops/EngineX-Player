"""Пункт 9: плавное ухудшение качества при перегрузке.

Acceptance: лестница качества понижается по ступеням; решение принимается
только на максимальной ступени governor и при включённой настройке;
применение понижения меняет качество/настройку и перезапускает поток
не чаще, чем раз в кулдаун.
"""

import types

import main


class _FakeSettings:
    def __init__(self, store):
        self.store = store

    def value(self, key, default=None):
        return self.store.get(key, default)

    def setValue(self, key, value):
        self.store[key] = value


class _FakeStatus:
    def __init__(self):
        self.text = ""

    def setText(self, text):
        self.text = text


# --- лестница и решение ---


def test_quality_step_down_ladder():
    assert main.quality_step_down("Максимум") == "1080p"
    assert main.quality_step_down("1080p") == "720p"
    assert main.quality_step_down("720p") == "480p"
    assert main.quality_step_down("480p") == "360p"
    assert main.quality_step_down("360p") is None  # ниже некуда
    assert main.quality_step_down("auto") == "720p"  # auto = до 1080p
    assert main.quality_step_down("") == "720p"
    assert main.quality_step_down("nope") is None


def test_should_auto_downgrade_only_at_max_governor_step():
    assert main.should_auto_downgrade_quality(2, "720p") is None
    assert main.should_auto_downgrade_quality(3, "720p") == "480p"
    assert main.should_auto_downgrade_quality(3, "720p", enabled=False) is None
    assert main.should_auto_downgrade_quality(3, "360p") is None


def test_auto_quality_downgrade_setting_roundtrip(monkeypatch):
    store = {}
    monkeypatch.setattr(main, "QSettings", lambda *a, **k: _FakeSettings(store))
    assert main.auto_quality_downgrade_enabled() is True  # по умолчанию вкл
    main.set_auto_quality_downgrade_enabled(False)
    assert store["auto_quality_downgrade"] == "false"
    assert main.auto_quality_downgrade_enabled() is False


# --- применение понижения в MusicWidget ---


def _widget(store, monkeypatch, quality="720p"):
    monkeypatch.setattr(main, "QSettings", lambda *a, **k: _FakeSettings(store))
    started = []
    scr = types.SimpleNamespace(
        _video_quality=quality,
        settings=_FakeSettings(store),
        current_song=types.SimpleNamespace(source="youtube", video_id="v1"),
        _video_enabled=True,
        lbl_status=_FakeStatus(),
        _lyrics_screen=None,
        _capture_resume_position=lambda: None,
        _start_video_download=lambda song, allow_stream=True: started.append(song),
        _started=started,
    )
    fn = getattr(main.MusicWidget, "_auto_quality_step_down", None)
    assert fn is not None
    scr._auto_quality_step_down = types.MethodType(fn, scr)
    return scr


def test_auto_quality_step_down_applies_and_cools_down(monkeypatch):
    store = {}
    scr = _widget(store, monkeypatch, "720p")
    assert scr._auto_quality_step_down() is True
    assert scr._video_quality == "480p"
    assert store["video_quality"] == "480p"
    assert len(scr._started) == 1
    assert "480p" in scr.lbl_status.text

    # сразу повторно — кулдаун, второй перезапуск запрещён
    assert scr._auto_quality_step_down() is False
    assert len(scr._started) == 1


def test_auto_quality_step_down_skips_when_disabled_or_at_floor(monkeypatch):
    store = {"auto_quality_downgrade": "false"}
    scr = _widget(store, monkeypatch, "720p")
    assert scr._auto_quality_step_down() is False
    assert scr._video_quality == "720p"
    assert scr._started == []

    store2 = {}
    floor = _widget(store2, monkeypatch, "360p")
    assert floor._auto_quality_step_down() is False
    assert floor._started == []


def test_toggle_auto_quality_downgrade_writes_setting(monkeypatch):
    store = {}
    monkeypatch.setattr(main, "QSettings", lambda *a, **k: _FakeSettings(store))
    scr = types.SimpleNamespace(lbl_status=_FakeStatus())
    fn = getattr(main.MusicWidget, "_toggle_auto_quality_downgrade", None)
    assert fn is not None
    scr._toggle_auto_quality_downgrade = types.MethodType(fn, scr)
    scr._toggle_auto_quality_downgrade(False)
    assert store["auto_quality_downgrade"] == "false"
