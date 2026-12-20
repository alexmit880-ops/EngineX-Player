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
