"""Bundled-конфиг mpv: контекстное меню по правой кнопке (только видео-движок)."""

import main


def test_mpv_config_dir_creates_files(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "_app_data_dir", lambda: tmp_path / "appdata")
    folder = main.mpv_config_dir()
    assert folder == str(tmp_path / "appdata" / "mpv")
    menu = (tmp_path / "appdata" / "mpv" / "menu.conf").read_text(encoding="utf-8")
    assert "Пауза" in menu and "$tracks" in menu and "Скорость" in menu
    inp = (tmp_path / "appdata" / "mpv" / "input.conf").read_text(encoding="utf-8")
    assert "MBTN_RIGHT script-binding select/context-menu" in inp


def test_mpv_config_dir_does_not_overwrite(tmp_path, monkeypatch):
    folder = tmp_path / "appdata" / "mpv"
    folder.mkdir(parents=True)
    sentinel = folder / "menu.conf"
    sentinel.write_text("user edited", encoding="utf-8")
    monkeypatch.setattr(main, "_app_data_dir", lambda: tmp_path / "appdata")
    main.mpv_config_dir()
    assert sentinel.read_text(encoding="utf-8") == "user edited"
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
