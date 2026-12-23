"""RIFE 4.6 (ncnn/Vulkan) для mpv: ассеты, env, vf и интеграция в «Улучшение видео»."""

import os
import types
from pathlib import Path

import main


class _FakeSettings:
    def __init__(self, store):
        self.store = store

    def value(self, key, default=None):
        return self.store.get(key, default)

    def setValue(self, key, value):
        self.store[key] = value


class _FakeVideo:
    def width(self):
        return 2560

    def height(self):
        return 1440

    def devicePixelRatioF(self):
        return 1.0


class _FakeMpv:
    def __init__(self):
        self.props = {}

    def set_property(self, name, value):
        self.props[name] = value

    def hwdec_current(self):
        return "d3d11va"

    def video_size(self):
        return (1920, 1080)


_SCREEN_METHODS = (
    "_apply_enhancement",
    "_set_enhance_mode",
    "_apply_rtx_vsr",
    "_rtx_enabled",
    "_rtx_enabled_changed",
    "_ensure_rtx_hwdec",
    "_hwdec_is_native",
    "_rtx_target_pixels",
    "_toggle_rtx_vsr",
    "_video_fill_enabled",
)


def _screen(store, mpv, active=True):
    scr = types.SimpleNamespace(
        _mpv=mpv,
        _video_active=active,
        _enhance_shaders="",
        _rtx_vf_sent=None,
        _mpv_hwdec_value="d3d11va",
        video=_FakeVideo(),
        _gov_reset=lambda: None,
    )
    for name in _SCREEN_METHODS:
        fn = getattr(main.LyricsScreen, name, None)
        if fn is not None:
            setattr(scr, name, types.MethodType(fn, scr))
    return scr


def test_rife_runtime_assets_bundled():
    root = Path(main.rife_asset_dir())
    assert root.is_dir()
    assert root.name == "rife"
    for rel in (
        "rife.vpy",
        "librife.dll",
        "python.exe",
        "python3.dll",
        "python312.dll",
        "python312.zip",
        "python312._pth",
        "_ctypes.pyd",
        "libffi-8.dll",
        "rife-v4.6/flownet.bin",
        "rife-v4.6/flownet.param",
        "Lib/site-packages/vapoursynth/__init__.py",
        "Lib/site-packages/vapoursynth/_shell.py",
        "Lib/site-packages/vapoursynth/vapoursynth.pyd",
        "Lib/site-packages/vapoursynth/libvapoursynth.dll",
        "Lib/site-packages/vapoursynth/libvapoursynthfilters.dll",
        "Lib/site-packages/vapoursynth/vsscript.dll",
        "Lib/site-packages/vapoursynth/plugins/miscfilters.dll",
    ):
        assert (root / rel).is_file(), rel
    assert "python312.zip" in (root / "python312._pth").read_text(encoding="utf-8")
    assert "vapoursynth" in (
        root / "Lib/site-packages/vapoursynth/__init__.py"
    ).read_text(encoding="utf-8")


def test_rife_runtime_env_prepends_path_and_sets_vsscript():
    env = main.rife_runtime_env({"PATH": r"C:\Windows\System32", "KEEP": "1"})
    assert env is not None
    root = main.rife_asset_dir()
    assert env["PATH"] == root + os.pathsep + r"C:\Windows\System32"
    assert env["KEEP"] == "1"
    assert env["VSSCRIPT_PATH"] == str(
        Path(root) / "Lib" / "site-packages" / "vapoursynth" / "vsscript.dll"
    )
    assert Path(env["VSSCRIPT_PATH"]).is_file()
    assert env["YTMW_RIFE_DIR"] == root


def test_rife_runtime_env_none_without_assets(monkeypatch):
    monkeypatch.setattr(main, "rife_asset_dir", lambda: "")
    assert main.rife_runtime_env({"PATH": "x"}) is None
    assert main.rife_vf_string() == ""
    assert main.rife_vf_string(r"C:\nonexistent\rife.vpy") == ""


def test_rife_vf_string_quoted_posix_path():
    vf = main.rife_vf_string()
    root = main.rife_asset_dir()
    expected = (Path(root) / "rife.vpy").resolve().as_posix()
    assert vf == f'vapoursynth="{expected}"'
    assert "\\" not in vf and vf.startswith('vapoursynth="') and vf.endswith('.vpy"')


def test_rife_shader_mode_has_no_glsl_and_is_in_modes():
    assert "rife" in main.ENHANCE_MODES
    assert main.enhance_shader_paths("rife") == []


def test_set_enhance_mode_rife_sets_vf_and_clears_shaders(monkeypatch):
    store = {"rtx_vsr": "true", "rtx_hdr": "true", "video_enhance": "off"}
    settings = _FakeSettings(store)
    monkeypatch.setattr(main, "QSettings", lambda *_a, **_k: settings)
    mpv = _FakeMpv()
    scr = _screen(store, mpv)
    scr._set_enhance_mode("rife")
    assert store["video_enhance"] == "rife"
    assert store["rtx_vsr"] == "false" and store["rtx_hdr"] == "false"
    assert mpv.props["glsl-shaders"] == ""
    assert mpv.props["vf"] == main.rife_vf_string()


def test_rife_only_applies_when_video_active(monkeypatch):
    store = {"video_enhance": "rife"}
    settings = _FakeSettings(store)
    monkeypatch.setattr(main, "QSettings", lambda *_a, **_k: settings)
    mpv = _FakeMpv()
    scr = _screen(store, mpv, active=False)
    scr._apply_rtx_vsr()
    assert mpv.props["vf"] == ""
    scr._video_active = True
    scr._apply_rtx_vsr()
    assert mpv.props["vf"] == main.rife_vf_string()


def test_rife_switches_to_rtx_and_back(monkeypatch):
    store = {"video_enhance": "rife"}
    settings = _FakeSettings(store)
    monkeypatch.setattr(main, "QSettings", lambda *_a, **_k: settings)
    mpv = _FakeMpv()
    scr = _screen(store, mpv)
    scr._apply_rtx_vsr()
    assert mpv.props["vf"] == main.rife_vf_string()
    scr._toggle_rtx_vsr(True)
    assert store["rtx_vsr"] == "true"
    assert store["video_enhance"] == "off"
    assert mpv.props["vf"] == "d3d11vpp=scaling-mode=nvidia:scale=1.34"
    scr._set_enhance_mode("rife")
    assert store["video_enhance"] == "rife"
    assert store["rtx_vsr"] == "false"
    assert mpv.props["vf"] == main.rife_vf_string()
    scr._set_enhance_mode("fsr")
    assert mpv.props["vf"] == ""
    assert "FSR.glsl" in mpv.props["glsl-shaders"]
    scr._set_enhance_mode("off")
    assert mpv.props["vf"] == "" and mpv.props["glsl-shaders"] == ""


def test_engine_start_passes_rife_env(monkeypatch, qapp):
    captured = {}

    class _FakeProc:
        pid = 4321

        def poll(self):
            return None

    def _fake_popen(args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return _FakeProc()

    env = {"PATH": r"C:\rife", "VSSCRIPT_PATH": r"C:\rife\vsscript.dll"}
    monkeypatch.setattr(main, "_find_mpv", lambda: "mpv.exe")
    monkeypatch.setattr(main.subprocess, "Popen", _fake_popen)
    monkeypatch.setattr(main, "rife_runtime_env", lambda: env)
    monkeypatch.setattr(main, "_assign_to_job_object", lambda _pid: None)
    monkeypatch.setattr(main, "_hidden_process_flags", lambda: 0)
    monkeypatch.setattr(main, "rtx_prefs_enabled", lambda: False)
    engine = main.MpvEngine(None)
    monkeypatch.setattr(engine, "_try_connect", lambda: None)
    try:
        assert engine.start() is True
        assert captured["kwargs"]["env"] == env
    finally:
        engine._process_watch.stop()
        engine._process = None
