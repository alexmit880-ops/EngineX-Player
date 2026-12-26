"""Порт под macOS (сборка в GitHub Actions на macos-latest): платформенная
логика путей/IPC/поиска движков. На Windows поведение не должно измениться.
"""

from pathlib import Path

import main


def test_mpv_ipc_address_windows_named_pipe():
    addr = main.mpv_ipc_address(1234, 2, platform="win32")
    assert addr == r"\\.\pipe\ytmw_mpv_1234_2"


def test_mpv_ipc_address_unix_socket_on_darwin():
    addr = main.mpv_ipc_address(1234, 2, platform="darwin").replace("\\", "/")
    assert addr.endswith("ytmw_mpv_1234_2.sock")
    assert "\\" not in addr


def test_app_data_dir_path_platforms():
    home = Path("/Users/tester")
    win = main.app_data_dir_path(
        platform="win32",
        home=home,
        environ={"LOCALAPPDATA": "C:/Users/tester/AppData/Local"},
    )
    assert win.name == "YouTubeMusicWidget" and "SubQ" in str(win)

    mac = main.app_data_dir_path(platform="darwin", home=home, environ={})
    assert (
        mac.as_posix()
        == "/Users/tester/Library/Application Support/SubQ/YouTubeMusicWidget"
    )

    linux = main.app_data_dir_path(platform="linux", home=home, environ={})
    assert linux.as_posix() == "/Users/tester/.local/share/SubQ/YouTubeMusicWidget"


def test_mpv_candidates_include_homebrew_and_bundle_on_darwin(monkeypatch):
    monkeypatch.setattr(main.sys, "platform", "darwin")
    cands = [c.as_posix() for c in main._mpv_candidates()]
    assert any(c.endswith("Resources/mpv") for c in cands)
    assert "/opt/homebrew/bin/mpv" in cands
    assert "/usr/local/bin/mpv" in cands


def test_gpu_tier_apple_silicon_not_weak():
    assert main.gpu_tier(["Apple M2 Pro"]) != "weak"
    assert main.gpu_is_weak(["Apple M1"]) is False
    assert main.default_enhance_mode(["Apple M2 Pro"]) == "off"
