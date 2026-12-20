"""Bundled-конфиг mpv: контекстное меню по правой кнопке (только видео-движок)."""

import main


def test_mpv_config_dir_creates_files(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "_app_data_dir", lambda: tmp_path / "appdata")
    folder = main.mpv_config_dir()
    assert folder == str(tmp_path / "appdata" / "mpv")
    menu = (tmp_path / "appdata" / "mpv" / "menu.conf").read_text(encoding="utf-8")
    assert "Пауза" in menu and "$tracks" in menu and "Скорость" in menu
    # «Стоп» из меню убран: он останавливал mpv в обход состояния плеера
    assert "Стоп" not in menu
    assert "Заполнить экран" in menu and "panscan" in menu
    inp = (tmp_path / "appdata" / "mpv" / "input.conf").read_text(encoding="utf-8")
    assert "MBTN_RIGHT script-binding select/context-menu" in inp


def test_mpv_stop_reason_is_not_end_of_file(qapp):
    """Ручной stop (в т.ч. из старого menu.conf) не даёт автопереход."""
    engine = main.MpvEngine(None)
    events = []
    engine.finished.connect(lambda: events.append("finished"))
    engine.stopped.connect(lambda: events.append("stopped"))
    engine._duration_ms = 120000
    engine._position_ms = 50000
    engine._handle({"event": "end-file", "reason": "stop"})
    assert events == ["stopped"]
    assert engine._duration_ms == 0 and engine._position_ms == 0
    # последующий idle не должен считаться концом файла
    engine._handle({"event": "idle"})
    assert events == ["stopped"]


def test_mpv_loadfile_replace_stop_does_not_signal_stopped(qapp):
    """loadfile replace останавливает старый файл с reason=stop — это не ручной стоп."""
    engine = main.MpvEngine(None)
    events = []
    engine.stopped.connect(lambda: events.append("stopped"))
    engine._load_pending = True
    engine._has_media = True
    engine._duration_ms = 5000
    engine._handle({"event": "end-file", "reason": "stop"})
    assert events == []
    assert engine._has_media is True  # idle-таймер не запущен, новый файл грузится
    assert engine._duration_ms == 0


def test_mpv_own_stop_media_does_not_signal_stopped(qapp):
    engine = main.MpvEngine(None)
    events = []
    engine.stopped.connect(lambda: events.append("stopped"))
    engine._queue = []
    engine.stop_media()
    engine._handle({"event": "end-file", "reason": "stop"})
    assert events == []
    assert engine._stopping is False


def test_stale_end_file_from_previous_stream_ignored(qapp):
    """Таймаут старого URL, пришедший после загрузки нового файла, игнорируется."""
    engine = main.MpvEngine(None)
    events = []
    engine.failed.connect(lambda msg: events.append("failed"))
    engine.finished.connect(lambda: events.append("finished"))
    engine._handle({"request_id": 30, "data": {"playlist_entry_id": 7}})
    assert engine._entry_id == 7
    engine._handle({"event": "end-file", "reason": "error", "playlist_entry_id": 3})
    assert events == [] and engine._ended is False
    engine._handle({"event": "end-file", "reason": "error", "playlist_entry_id": 7})
    assert events == ["failed"]


def test_file_loaded_updates_entry_id(qapp):
    engine = main.MpvEngine(None)
    engine._handle({"event": "file-loaded", "playlist_entry_id": 11})
    assert engine._entry_id == 11 and engine._entry_pending is False
    assert engine._is_stale_entry(5) is True
    assert engine._is_stale_entry(11) is False
    assert engine._is_stale_entry(None) is False


def test_end_file_without_entry_id_still_processed(qapp):
    """mpv без playlist_entry_id (старые события/тесты) обрабатывается как раньше."""
    engine = main.MpvEngine(None)
    events = []
    engine.finished.connect(lambda: events.append("finished"))
    engine._handle({"event": "end-file", "reason": "eof"})
    assert events == ["finished"]


def test_mpv_poll_emits_playing_changed_on_external_pause(qapp):
    """Пауза, переключённая из меню mpv, обновляет иконку play/pause."""
    engine = main.MpvEngine(None)
    playing = []
    engine.playing_changed.connect(playing.append)
    engine._handle({"request_id": 3, "data": True})
    engine._handle({"request_id": 3, "data": True})  # без изменений — без дубля
    engine._handle({"request_id": 3, "data": False})
    assert playing == [False, True]


def test_panscan_for_fill_values():
    assert main.panscan_for_fill(True) == 1.0
    assert main.panscan_for_fill(False) == 0.0


def test_fill_menu_item_migrated_into_existing_conf(tmp_path):
    menu = tmp_path / "menu.conf"
    menu.write_text("Пауза\tcycle pause\n", encoding="utf-8")
    main._ensure_fill_menu_item(menu)
    text = menu.read_text(encoding="utf-8")
    assert "Пауза" in text and "Заполнить экран" in text and "panscan" in text
    # повторно пункт не дублируется
    main._ensure_fill_menu_item(menu)
    assert menu.read_text(encoding="utf-8").count("Заполнить экран") == 1


def test_mpv_config_dir_does_not_overwrite(tmp_path, monkeypatch):
    folder = tmp_path / "appdata" / "mpv"
    folder.mkdir(parents=True)
    sentinel = folder / "menu.conf"
    sentinel.write_text("user edited", encoding="utf-8")
    monkeypatch.setattr(main, "_app_data_dir", lambda: tmp_path / "appdata")
    main.mpv_config_dir()
    # пользовательский текст сохранён; лишь дописан штатный пункт «Заполнить экран»
    migrated = sentinel.read_text(encoding="utf-8")
    assert migrated.startswith("user edited")
    assert "Заполнить экран" in migrated
    # input.conf при этом создаётся
    assert (folder / "input.conf").exists()


def test_video_engine_start_passes_config_dir(monkeypatch):
    import main as m

    captured = {}

    class FakeProc:
        pid = 424242

        def poll(self):
            return None

    def fake_popen(args, **kwargs):
        captured["args"] = list(args)
        return FakeProc()

    monkeypatch.setattr(m.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(m, "_assign_to_job_object", lambda pid: None)
    monkeypatch.setattr(m, "_find_mpv", lambda: r"C:\fake\mpv.exe")

    engine = m.MpvEngine.__new__(m.MpvEngine)
    engine._config_dir = r"C:\cfg\mpv"
    engine._process = None
    engine._job = None
    engine._volume = 80
    engine._target = type("T", (), {"winId": staticmethod(lambda: 123)})()
    engine._retries = 0
    engine._process_watch = type("W", (), {"start": staticmethod(lambda: None)})()
    engine._try_connect = lambda: None

    assert engine.start() is True
    assert any(a == r"--config-dir=C:\cfg\mpv" for a in captured["args"])
