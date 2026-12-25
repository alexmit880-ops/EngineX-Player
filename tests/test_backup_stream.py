"""Пункт 8: резервный поток при блокировках YouTube.

Acceptance: настройка «Резервный поток» хранится и читается; цепочка
источников меняется (Invidious первым при backup); со второй попытки
восстановления resolve не ждёт льготного окна yt-dlp, а сразу берёт
резерв; worker пробрасывает флаг в resolve.
"""

import time
import types

import main


class _FakeSettings:
    def __init__(self, store):
        self.store = store

    def value(self, key, default=None):
        return self.store.get(key, default)

    def setValue(self, key, value):
        self.store[key] = value


# --- настройка и чистая логика ---


def test_backup_stream_setting_roundtrip(monkeypatch):
    store = {}
    monkeypatch.setattr(main, "QSettings", lambda *a, **k: _FakeSettings(store))
    assert main.backup_stream_enabled() is False  # по умолчанию выключено
    main.set_backup_stream_enabled(True)
    assert store["backup_stream"] == "true"
    assert main.backup_stream_enabled() is True
    main.set_backup_stream_enabled(False)
    assert main.backup_stream_enabled() is False


def test_stream_source_chain_order():
    assert main.stream_source_chain(False) == ("yt-dlp", "invidious")
    assert main.stream_source_chain(True) == ("invidious", "yt-dlp")


def test_backup_preference_escalates_from_second_retry():
    assert main.backup_preference_for_retry(1, enabled=False) is False
    assert main.backup_preference_for_retry(5, enabled=False) is False
    assert main.backup_preference_for_retry(1, enabled=True) is False
    assert main.backup_preference_for_retry(2, enabled=True) is True
    assert main.backup_preference_for_retry(5, enabled=True) is True


# --- resolve: prefer_backup не ждёт yt-dlp ---


def _fake_resolve(monkeypatch, ytdlp_delay=0.4):
    monkeypatch.setattr(main, "_HAS_YTDLP", True)

    def fake_extract(url, opts, cancel_event=None):
        time.sleep(ytdlp_delay)
        return {"formats": [{"url": "x"}]}, "fake"

    monkeypatch.setattr(main, "_extract_with_variants", fake_extract)
    monkeypatch.setattr(
        main,
        "pick_stream_formats",
        lambda formats, max_height=0: ("v-ytdlp", "a-ytdlp", [], ""),
    )
    monkeypatch.setattr(
        main,
        "resolve_via_invidious",
        lambda video_id, max_height=0, cancel_event=None: ("v-inv", "a-inv", [], ""),
    )


def test_resolve_prefer_backup_returns_invidious_without_waiting(monkeypatch):
    _fake_resolve(monkeypatch)
    start = time.monotonic()
    result = main.resolve_stream_urls("vid123", prefer_backup=True)
    elapsed = time.monotonic() - start
    assert result[0] == "v-inv"
    assert elapsed < 0.35  # не ждали медленный yt-dlp (0.4 с)


def test_resolve_normal_prefers_ytdlp_over_fast_invidious(monkeypatch):
    _fake_resolve(monkeypatch)
    result = main.resolve_stream_urls("vid123", prefer_backup=False)
    assert result[0] == "v-ytdlp"


# --- worker и переключатель в меню ---


def test_stream_resolve_worker_keeps_prefer_backup():
    from PyQt6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    worker = main.StreamResolveWorker("vid123", 720, prefer_backup=True)
    assert worker.prefer_backup is True
    worker2 = main.StreamResolveWorker("vid123", 720)
    assert worker2.prefer_backup is False


class _FakeStatus:
    def __init__(self):
        self.text = ""

    def setText(self, text):
        self.text = text


def test_toggle_backup_stream_writes_setting_and_status(monkeypatch):
    store = {}
    monkeypatch.setattr(main, "QSettings", lambda *a, **k: _FakeSettings(store))
    scr = types.SimpleNamespace(lbl_status=_FakeStatus())
    fn = getattr(main.MusicWidget, "_toggle_backup_stream", None)
    assert fn is not None
    scr._toggle_backup_stream = types.MethodType(fn, scr)
    scr._toggle_backup_stream(True)
    assert store["backup_stream"] == "true"
    assert "резерв" in scr.lbl_status.text.lower()
    scr._toggle_backup_stream(False)
    assert store["backup_stream"] == "false"
