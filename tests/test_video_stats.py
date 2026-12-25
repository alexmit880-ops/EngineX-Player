"""Пункт 4: панель «Статистика видео» + сравнение «до/после» для апскейлеров.

Проверяем поведение, видимое пользователю: что показывает панель (источник,
вывод, активное улучшение, декодер, потери кадров, порог governor), и что
переключатель «до/после» временно снимает шейдеры/vf и потом возвращает их,
не меняя настроек пользователя.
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


class _FakeVideo:
    def width(self):
        return 2560

    def height(self):
        return 1440

    def devicePixelRatioF(self):
        return 1.0


class _FakeMpv:
    def __init__(self, w=1920, h=1080, hwdec="d3d11va", drops=12, frames=2400):
        self._w, self._h = w, h
        self._hwdec = hwdec
        self._drops, self._frames = drops, frames
        self.props = {}

    def set_property(self, name, value):
        self.props[name] = value

    def video_size(self):
        return (self._w, self._h)

    def hwdec_current(self):
        return self._hwdec

    def frame_stats(self):
        return (self._drops, self._frames)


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
    "_video_stats_snapshot",
    "_set_before_after",
    "_toggle_before_after",
    "_before_after_available",
)


def _screen(store, mpv, monkeypatch):
    monkeypatch.setattr(main, "QSettings", lambda *a, **k: _FakeSettings(store))
    scr = types.SimpleNamespace(
        _mpv=mpv,
        _video_active=True,
        _enhance_shaders="",
        _rtx_vf_sent=None,
        _mpv_hwdec_value="d3d11va",
        video=_FakeVideo(),
        _gov_reset=lambda: None,
        _gov_step=2,
        _rtx_supported=True,
    )
    for name in _SCREEN_METHODS:
        fn = getattr(main.LyricsScreen, name, None)
        assert fn is not None, f"LyricsScreen.{name} отсутствует"
        setattr(scr, name, types.MethodType(fn, scr))
    return scr


def _rows_dict(rows):
    return dict(rows)


# --- чистые helpers ---


def test_enhance_mode_label_names_each_active_pipeline():
    assert main.enhance_mode_label("off") == "Выкл"
    assert main.enhance_mode_label("") == "Выкл"
    assert main.enhance_mode_label("nope") == "Выкл"
    assert "FSR" in main.enhance_mode_label("fsr")
    assert "Sharpen" in main.enhance_mode_label("sharpen")
    assert "Anime4K" in main.enhance_mode_label("anime4k")
    assert "RIFE" in main.enhance_mode_label("rife")
    assert "VSR" in main.enhance_mode_label("off", rtx_vsr=True)
    assert "HDR" in main.enhance_mode_label("off", rtx_hdr=True)
    both = main.enhance_mode_label("off", rtx_vsr=True, rtx_hdr=True)
    assert "VSR" in both and "HDR" in both


def test_before_after_available_only_when_something_is_applied():
    assert main.before_after_applied("anime4k") is True
    assert main.before_after_applied("rife") is True
    assert main.before_after_applied("off", rtx_vsr=True) is True
    assert main.before_after_applied("off", rtx_hdr=True) is True
    assert main.before_after_applied("off") is False
    assert main.before_after_applied("") is False
    assert main.before_after_applied("nope") is False


def test_build_video_stats_reports_source_output_decoder_and_drops():
    rows = main.build_video_stats(
        src_w=1920,
        src_h=1080,
        out_w=2560,
        out_h=1440,
        hwdec="d3d11va",
        dropped=48,
        frames=2400,
        mode_label="Anime4K",
        vf="vapoursynth=...",
        gov_step=2,
        quality="1080p",
    )
    text = main.format_video_stats(rows)
    assert "1920×1080" in text  # источник
    assert "2560×1440" in text  # вывод
    assert "Anime4K" in text
    assert "d3d11va" in text
    assert "48" in text and "2400" in text  # потери/всего кадров
    assert "2.0%" in text  # доля потерь
    assert "1080p" in text  # выбранное качество потока


def test_build_video_stats_handles_missing_video_and_zero_frames():
    rows = main.build_video_stats(
        src_w=0,
        src_h=0,
        out_w=0,
        out_h=0,
        hwdec="",
        dropped=0,
        frames=0,
        mode_label="Выкл",
        vf="",
        gov_step=0,
        quality="",
    )
    text = main.format_video_stats(rows)
    assert "—" in text  # нет видео -> прочерк, а не 0×0 / деление на ноль


# --- снимок с экрана (fake mpv/settings) ---


def test_video_stats_snapshot_reflects_current_pipeline(monkeypatch):
    store = {"video_enhance": "anime4k", "rtx_vsr": "false", "rtx_hdr": "false"}
    mpv = _FakeMpv()
    scr = _screen(store, mpv, monkeypatch)
    scr._apply_enhancement()
    rows = _rows_dict(scr._video_stats_snapshot())
    text = main.format_video_stats(list(rows.items()))
    assert "1920×1080" in text
    assert "2560×1440" in text
    assert "Anime4K" in text
    assert "d3d11va" in text


def test_video_stats_snapshot_shows_rtx_vsr_when_enabled(monkeypatch):
    store = {"video_enhance": "off", "rtx_vsr": "true", "rtx_hdr": "false"}
    mpv = _FakeMpv(hwdec="d3d11va")
    scr = _screen(store, mpv, monkeypatch)
    rows = _rows_dict(scr._video_stats_snapshot())
    assert "VSR" in rows["Улучшение"]


# --- «до/после»: снятие и возврат enhancement без смены настроек ---


def test_before_after_strips_shaders_and_restores_them(monkeypatch):
    store = {"video_enhance": "anime4k", "rtx_vsr": "false", "rtx_hdr": "false"}
    mpv = _FakeMpv()
    scr = _screen(store, mpv, monkeypatch)
    scr._apply_enhancement()
    applied = mpv.props["glsl-shaders"]
    assert "Anime4K" in applied

    scr._set_before_after(True)
    assert mpv.props["glsl-shaders"] == ""
    assert mpv.props["vf"] == ""
    # настройки пользователя не тронуты: режим остался anime4k
    assert store["video_enhance"] == "anime4k"

    scr._set_before_after(False)
    assert mpv.props["glsl-shaders"] == applied


def test_before_after_restores_rtx_vf(monkeypatch):
    store = {"video_enhance": "off", "rtx_vsr": "true", "rtx_hdr": "false"}
    mpv = _FakeMpv(hwdec="d3d11va")
    scr = _screen(store, mpv, monkeypatch)
    scr._gov_step = 0  # обычное воспроизведение, не перегрузка governor
    scr._apply_rtx_vsr()
    applied_vf = mpv.props.get("vf", "")
    assert applied_vf  # RTX-фильтр реально применён

    scr._set_before_after(True)
    assert mpv.props["vf"] == ""

    scr._set_before_after(False)
    assert mpv.props["vf"] == applied_vf
    assert store["rtx_vsr"] == "true"


def test_before_after_is_noop_when_nothing_applied(monkeypatch):
    store = {"video_enhance": "off", "rtx_vsr": "false", "rtx_hdr": "false"}
    mpv = _FakeMpv()
    scr = _screen(store, mpv, monkeypatch)
    assert scr._before_after_available() is False
    scr._set_before_after(True)
    # ничего не снимали - и нечего снимать: свойства не трогаем
    assert "glsl-shaders" not in mpv.props
    assert getattr(scr, "_before_after", False) is False


def test_toggle_before_after_from_on_to_off_restores(monkeypatch):
    store = {"video_enhance": "sharpen", "rtx_vsr": "false", "rtx_hdr": "false"}
    mpv = _FakeMpv()
    scr = _screen(store, mpv, monkeypatch)
    scr._apply_enhancement()
    applied = mpv.props["glsl-shaders"]
    scr._toggle_before_after(True)
    assert mpv.props["glsl-shaders"] == ""
    scr._toggle_before_after(False)
    assert mpv.props["glsl-shaders"] == applied


# --- governor: перегрузка должна снимать и RIFE (vf), а не только шейдеры ---


def test_governor_step2_strips_rife_vf_and_step0_restores(monkeypatch):
    store = {"video_enhance": "rife", "rtx_vsr": "false", "rtx_hdr": "false"}
    mpv = _FakeMpv()
    scr = _screen(store, mpv, monkeypatch)
    scr._rtx_vf_sent = 'vapoursynth="/x/rife.vpy"'
    scr._gov_base = {
        "interpolation": "no",
        "glsl-shaders": "",
        "scale": "bilinear",
        "cscale": "bilinear",
        "dscale": "bilinear",
    }
    apply_step = getattr(main.LyricsScreen, "_apply_governor_step", None)
    assert apply_step is not None
    scr._apply_governor_step = types.MethodType(apply_step, scr)

    scr._gov_step = 2  # перегрузка: RIFE обязан сняться
    scr._apply_governor_step()
    assert mpv.props["vf"] == ""

    scr._gov_step = 0  # нагрузка ушла: RIFE возвращается
    scr._apply_governor_step()
    assert mpv.props["vf"] == 'vapoursynth="/x/rife.vpy"'


# --- диалог: текст и кнопка сравнения ---


def test_video_stats_dialog_shows_rows_and_before_after_button(qtbot=None):
    from PyQt6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    rows = main.build_video_stats(
        src_w=1280,
        src_h=720,
        out_w=1920,
        out_h=1080,
        hwdec="d3d11va",
        dropped=0,
        frames=100,
        mode_label="FSR 1.0 + Adaptive Sharpen",
        vf="",
        gov_step=0,
        quality="720p",
    )
    dlg = main.VideoStatsDialog(rows)
    assert "1280×720" in dlg.lbl_stats.text()
    assert "1920×1080" in dlg.lbl_stats.text()
    assert dlg.btn_before_after.isCheckable()
    dlg.close()
