"""Фикс притормаживания видео: аудио-андераны WASAPI из-за форсированного 5.1.

Acceptance: после серии андеранов движок сам переходит на стерео и не
даёт приложению вернуть 5.1 для этого файла; на слабых GPU запуск mpv
использует дешёвые скейлеры и увеличенный аудиобуфер.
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


class _FakeEngine:
    def __init__(self):
        self.props = {}
        self.channels = None
        self.filter = None
        self._underrun_relief = False

    def set_property(self, name, value):
        self.props[name] = value

    def set_audio_channels(self, channels):
        self.channels = channels

    def set_audio_filter(self, name):
        self.filter = name

    def audio_codec(self):
        return ""

    def audio_source_channels(self):
        return 2


def _engine():
    eng = types.SimpleNamespace(props={})
    eng.set_property = lambda name, value: eng.props.__setitem__(name, value)
    fn = getattr(main.MpvEngine, "_note_audio_underrun", None)
    assert fn is not None
    eng._note_audio_underrun = types.MethodType(fn, eng)
    return eng


def test_underrun_watchdog_switches_to_stereo_after_threshold():
    eng = _engine()
    results = [eng._note_audio_underrun(now=float(i)) for i in range(6)]
    assert results[:5] == [False] * 5
    assert results[5] is True
    assert eng.props["audio-channels"] == "stereo"
    assert eng._underrun_relief is True
    # дальше не срабатывает повторно
    assert eng._note_audio_underrun(now=6.0) is False


def test_underrun_watchdog_forgets_old_events():
    eng = _engine()
    for i in range(5):
        assert eng._note_audio_underrun(now=float(i)) is False
    # все старые события давно вне окна 60 секунд
    assert eng._note_audio_underrun(now=1000.0) is False
    assert getattr(eng, "_underrun_relief", False) is False


def test_apply_mpv_audio_relief_overrides_51_setting():
    settings = _FakeSettings(
        {
            "audio_profile": "cinema",
            "mpv_51": "true",
            "upmix_mode": "auto",
            "audio_fx": "off",
            "ac3_drc": "movie",
            "dialogue_mode": "auto",
        }
    )
    normal = _FakeEngine()
    main.apply_mpv_audio(normal, settings, 2)
    assert normal.channels == "5.1"

    relief = _FakeEngine()
    relief._underrun_relief = True
    main.apply_mpv_audio(relief, settings, 2)
    assert relief.channels != "5.1"


# --- аргументы запуска mpv ---


def test_launch_args_weak_gpu_uses_cheap_scalers():
    args = main.mpv_launch_args("mpv.exe", 1234, "pipe", weak_gpu=True)
    assert "--scale=bilinear" in args
    assert "--scale=spline36" not in args
    assert "--audio-buffer=0.4" in args


def test_launch_args_strong_gpu_keeps_quality_scalers():
    args = main.mpv_launch_args("mpv.exe", 1234, "pipe", weak_gpu=False)
    assert "--scale=spline36" in args
    assert "--audio-buffer=0.4" in args
