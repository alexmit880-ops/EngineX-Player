"""Acceptance checks for IPTV: search by name, full library, favorites/recent,
working mirror selection, channel zapping in player, and Tricolor/Zhivi seed.

Written before implementation; these checks describe user-visible behavior.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication

import main


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


class FakeSettings:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


def _channels_650():
    channels = [
        {
            "name": f"Архивный канал {i:04d}",
            "group": "AAA Архив",
            "url": f"http://example.test/old/{i}",
            "alive": True,
            "checked_at": "2026-12-28T10:00",
            "probe_v": main.PROBE_VERSION,
        }
        for i in range(650)
    ]
    channels += [
        {
            "name": "Живи! (Спортивный)",
            "group": "Спортивные",
            "tvg_id": "zhivi",
            "url": "http://live.test/zhivi",
            "alive": True,
            "checked_at": "2026-12-28T10:00",
            "probe_v": main.PROBE_VERSION,
        },
        {
            "name": "Живи Активно",
            "group": "Познавательные",
            "tvg_id": "zhivi_active",
            "url": "http://live.test/zhivi-active",
            "alive": True,
            "checked_at": "2026-12-28T10:00",
            "probe_v": main.PROBE_VERSION,
        },
        {
            "name": "Матч ТВ HD",
            "group": "Спортивные",
            "tvg_id": "matchtv",
            "url": "http://live.test/match",
            "alive": True,
            "checked_at": "2026-12-28T10:00",
            "probe_v": main.PROBE_VERSION,
        },
        {
            "name": "Обычный",
            "group": "Живи",
            "url": "http://live.test/ordinary",
            "alive": True,
            "checked_at": "2026-12-28T10:00",
            "probe_v": main.PROBE_VERSION,
        },
    ]
    return channels


def _seedless_settings(extra=None):
    """Settings already on the current builtin version, so the seed does not
    alter controlled test fixtures."""
    values = {"iptv_builtin_version": getattr(main, "IPTV_BUILTIN_VERSION", "")}
    values.update(extra or {})
    return FakeSettings(values)


def test_name_search_finds_channels_and_shows_more_than_500(
    qapp, tmp_path, monkeypatch
):
    monkeypatch.setattr(main, "_app_data_dir", lambda: tmp_path)
    main.save_iptv_library(_channels_650())
    dialog = main.IptvDialog(_seedless_settings())
    try:
        # library must not be cut at 500 entries: late groups stay reachable
        assert dialog.list.count() > 500
        texts = [dialog.list.item(i).text() for i in range(dialog.list.count())]
        assert any("Живи! (Спортивный)" in text for text in texts)
        assert any("Матч ТВ HD" in text for text in texts)

        # search is strictly by channel name, not by group
        dialog.ed_search.setText("живи")
        QTest.qWait(300)  # дебаунс поиска 220 мс
        assert dialog.list.count() >= 2
        texts = [dialog.list.item(i).text() for i in range(dialog.list.count())]
        assert all("живи" in text.casefold() for text in texts)
        assert any("Живи! (Спортивный)" in text for text in texts)
        assert any("Живи Активно" in text for text in texts)
        assert not any("Обычный" in text for text in texts)

        # multi-word query works regardless of punctuation/case
        dialog.ed_search.setText("ЖИВИ СПОРТИВНЫЙ")
        QTest.qWait(300)
        assert dialog.list.count() == 1
        assert "Живи! (Спортивный)" in dialog.list.item(0).text()

        dialog.ed_search.setText("нет такого канала")
        QTest.qWait(300)
        assert dialog.list.count() == 0
        assert (
            "ничего" in dialog.lbl_info.text().casefold()
            or "0" in dialog.lbl_info.text()
        )
    finally:
        dialog.close()


def test_favorites_recent_and_live_mirror_selection(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(main, "_app_data_dir", lambda: tmp_path)
    channels = [
        {
            "name": "Живи! (Спортивный)",
            "group": "Спортивные",
            "tvg_id": "zhivi",
            "url": "http://dead.test/zhivi",
            "alive": False,
            "fails": 1,
            "headers": ["User-Agent: DeadUA"],
        },
        {
            "name": "Живи! (Спортивный)",
            "group": "Спортивные",
            "tvg_id": "zhivi",
            "url": "http://live.test/zhivi",
            "alive": True,
            "headers": ["User-Agent: LiveUA"],
            "checked_at": "2026-12-28T10:00",
            "probe_v": main.PROBE_VERSION,
        },
        {
            "name": "Волейбол",
            "group": "Спортивные",
            "tvg_id": "volleyball",
            "url": "http://live.test/volleyball",
            "alive": True,
            "checked_at": "2026-12-28T10:00",
            "probe_v": main.PROBE_VERSION,
        },
    ]
    main.save_iptv_library(channels)
    settings = _seedless_settings()
    dialog = main.IptvDialog(settings)
    try:
        assert dialog.list.count() == 2
        item = next(
            dialog.list.item(i)
            for i in range(dialog.list.count())
            if "Живи" in dialog.list.item(i).text()
        )
        # dead mirror must not win over live one
        assert item.data(Qt.ItemDataRole.UserRole) == "http://live.test/zhivi"
        assert item.data(Qt.ItemDataRole.UserRole + 1) == ["User-Agent: LiveUA"]
        # grouped mirrors shown as one channel with 2 sources
        assert "2 ист." in item.text()

        dialog.list.setCurrentItem(item)
        dialog._toggle_favorite()
        assert "zhivi" in str(settings.value("iptv_favorites", "")).casefold()
        assert "★" in item.text()

        # favorites filter
        fav_index = dialog.cmb_group.findData("__fav__")
        assert fav_index >= 0
        dialog.cmb_group.setCurrentIndex(fav_index)
        qapp.processEvents()
        assert dialog.list.count() == 1
        assert "Живи" in dialog.list.item(0).text()

        # queue uses one primary source per visible channel
        playable = dialog.playable_channels()
        assert len(playable) == 1
        assert playable[0]["url"] == "http://live.test/zhivi"

        # playing emits the live mirror, not the dead one, and saves last_played
        got = []
        dialog.channel_selected.connect(lambda *args: got.append(args))
        dialog._play_item(dialog.list.item(0))
        assert got and got[0][0] == "Живи! (Спортивный)"
        assert got[0][1] == "http://live.test/zhivi"
        assert got[0][2] == ["User-Agent: LiveUA"]
        assert got[0][3] == "zhivi"
        saved = {c["url"]: c for c in main.load_iptv_library()}
        assert saved["http://live.test/zhivi"].get("last_played")
        assert "last_played" not in saved["http://dead.test/zhivi"]
    finally:
        dialog.close()

    # reopen: favorite and recent survive, default list shows star
    dialog2 = main.IptvDialog(settings)
    try:
        texts = [dialog2.list.item(i).text() for i in range(dialog2.list.count())]
        fav_text = next(t for t in texts if "Живи" in t)
        assert "★" in fav_text
        recent_index = dialog2.cmb_group.findData("__recent__")
        assert recent_index >= 0
        dialog2.cmb_group.setCurrentIndex(recent_index)
        qapp.processEvents()
        assert dialog2.list.count() == 1
        assert "Живи" in dialog2.list.item(0).text()
        dialog2.list.setCurrentRow(0)
        assert dialog2.btn_fav.isChecked()
    finally:
        dialog2.close()


def test_check_worker_keeps_all_targets_and_selected_check_uses_mirrors(
    qapp, tmp_path, monkeypatch
):
    channels = [
        {
            "name": f"Канал {i}",
            "url": f"http://example.test/{i}",
            "alive": i % 2 == 0,
        }
        for i in range(605)
    ]
    worker = main.IptvCheckWorker(channels)
    assert len(worker._targets) == 605

    monkeypatch.setattr(main, "_app_data_dir", lambda: tmp_path)
    main.save_iptv_library(
        [
            {
                "name": "Живи! (Спортивный)",
                "group": "Спортивные",
                "tvg_id": "zhivi",
                "url": "http://live.test/zhivi",
                "alive": True,
            },
            {
                "name": "Живи! (Спортивный)",
                "group": "Спортивные",
                "tvg_id": "zhivi",
                "url": "http://backup.test/zhivi",
                "alive": True,
            },
            {
                "name": "Волейбол",
                "group": "Спортивные",
                "tvg_id": "volleyball",
                "url": "http://live.test/volleyball",
                "alive": True,
            },
        ]
    )
    dialog = main.IptvDialog(_seedless_settings())
    try:
        captured = []
        dialog._check_channels = lambda channels=None: captured.append(channels)
        item = next(
            dialog.list.item(i)
            for i in range(dialog.list.count())
            if "Живи" in dialog.list.item(i).text()
        )
        dialog.list.setCurrentItem(item)
        dialog._check_selected()
        assert captured and len(captured[0]) == 2
        assert {c["url"] for c in captured[0]} == {
            "http://live.test/zhivi",
            "http://backup.test/zhivi",
        }
    finally:
        dialog.close()


def test_player_arrow_keys_switch_channels_and_show_osd(qapp):
    screen = main.LyricsScreen(lambda: 0)
    try:
        screen._video_active = True
        screen.set_iptv_mode(True)
        steps = []
        opened = []
        screen.channel_step.connect(steps.append)
        screen.iptv_requested.connect(lambda: opened.append(True))

        seeks = []
        screen._seek_by = lambda ms: seeks.append(ms)
        left = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier
        )
        screen.keyPressEvent(left)
        right = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier
        )
        screen.keyPressEvent(right)
        assert steps == [-1, 1]
        assert seeks == []

        screen.show_channel_osd("Живи! (Спортивный)", "1 / 2")
        assert "Живи!" in screen.lbl_channel_osd.text()
        assert not screen.lbl_channel_osd.isHidden()

        # кнопки «ТВ» на полосе больше нет (её сменила кнопка дорожек):
        # список каналов по-прежнему открывается клавишей I
        assert hasattr(screen, "btn_audio_tracks")
        i_event = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_I, Qt.KeyboardModifier.NoModifier
        )
        screen.keyPressEvent(i_event)
        assert opened == [True]

        # normal video (not IPTV) keeps seek behaviour
        screen.set_iptv_mode(False)
        screen.keyPressEvent(left)
        assert seeks == [-5000]
        assert steps == [-1, 1]
    finally:
        screen.close()


def test_iptv_step_cycles_filtered_queue(qapp):
    class Stub:
        def __init__(self):
            self._iptv_queue = [
                main.Song(
                    "tv:http://a", "Первый", source="radio", source_url="http://a"
                ),
                main.Song(
                    "tv:http://b", "Второй", source="radio", source_url="http://b"
                ),
            ]
            self._iptv_index = 0
            self.current_song = self._iptv_queue[0]
            self.calls = []

        def _play_iptv_channel(self, name, url, headers, tvg_id, _auto=False):
            self.calls.append((name, url))

    stub = Stub()
    assert main.MusicWidget._iptv_step(stub, 1) is True
    assert stub._iptv_index == 1
    assert stub.calls[-1] == ("Второй", "http://b")
    assert main.MusicWidget._iptv_step(stub, 1) is True
    assert stub._iptv_index == 0 and stub.calls[-1] == ("Первый", "http://a")
    assert main.MusicWidget._iptv_step(stub, -1) is True
    assert stub._iptv_index == 1 and stub.calls[-1] == ("Второй", "http://b")


def test_release_ships_no_builtin_channels(qapp, tmp_path, monkeypatch):
    """В релизе нет встроенных каналов: пользователь добавляет плейлист сам."""
    repo_asset = Path(main.__file__).parent / "assets" / "iptv_builtin.json"
    assert not repo_asset.exists()
    assert not hasattr(main, "ensure_iptv_builtin")
    assert not hasattr(main, "load_iptv_builtin")
    monkeypatch.setattr(main, "_app_data_dir", lambda: tmp_path)
    main.save_iptv_library(
        [{"name": "Мой канал", "url": "http://live.test/mine", "alive": True}]
    )
    dialog = main.IptvDialog(FakeSettings())
    try:
        assert dialog.list.count() == 1
        assert "Мой канал" in dialog.list.item(0).text()
    finally:
        dialog.close()


def test_queue_index_resolves_by_channel_key_for_mirror_urls(qapp):
    """Рабочий источник-зеркало сохраняет позицию канала в очереди."""

    class Stub:
        _iptv_queue = [
            main.Song(
                "tv:http://live.test/one",
                "Первый",
                source="radio",
                source_url="http://live.test/one",
                tvg_id="one",
            ),
            main.Song(
                "tv:http://live.test/zhivi",
                "Живи! (Спортивный)",
                source="radio",
                source_url="http://live.test/zhivi",
                tvg_id="zhivi",
            ),
        ]

    stub = Stub()
    # точный URL основного источника
    assert (
        main.MusicWidget._iptv_index_for(
            stub, "Живи! (Спортивный)", "zhivi", "http://live.test/zhivi"
        )
        == 1
    )
    # зеркало рабочего источника: URL другой, канал тот же
    assert (
        main.MusicWidget._iptv_index_for(
            stub, "Живи! (Спортивный)", "zhivi", "http://backup.test/zhivi"
        )
        == 1
    )
    # старое название исторического трека тоже ведёт на тот же канал
    assert (
        main.MusicWidget._iptv_index_for(stub, "Живи", "", "http://backup.test/z") == 1
    )
    assert (
        main.MusicWidget._iptv_index_for(stub, "Нет такого", "nope", "http://x") == -1
    )


def test_dialog_done_stops_check_worker_on_accept(qapp, tmp_path, monkeypatch):
    """Запуск канала (accept) не оставляет фоновую проверку работать."""
    monkeypatch.setattr(main, "_app_data_dir", lambda: tmp_path)
    main.save_iptv_library(_channels_650()[:3])
    dialog = main.IptvDialog(_seedless_settings())
    try:
        calls = []

        class FakeWorker:
            def isRunning(self):  # noqa: N802 - Qt API name
                return True

            def stop(self):
                calls.append("stop")

            def wait(self, _ms):
                calls.append("wait")

        dialog._check_worker = FakeWorker()
        dialog.accept()
        assert calls == ["stop", "wait"]
    finally:
        dialog.close()


def test_save_failure_returns_false(tmp_path, monkeypatch):
    """Неудавшаяся запись библиотеки честно возвращает False."""
    monkeypatch.setattr(main, "_app_data_dir", lambda: tmp_path)

    def boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(main.os, "replace", boom)
    assert main.save_iptv_library([{"url": "http://x"}]) is False


class _FakeStreamEngine:
    def __init__(self):
        self.props = {}

    def set_property(self, name, value):
        self.props[name] = value


def test_live_stream_buffering_tuned_against_stalls():
    """IPTV нарочно отстаёт от эфира с запасом: без этого поток едет по краю
    и картинка замирает на каждом джиттере сети."""
    live = _FakeStreamEngine()
    main.apply_stream_buffering(live, live=True)
    assert live.props["cache-secs"] == 30
    assert live.props["demuxer-readahead-secs"] == 30
    assert live.props["cache-pause"] is True
    assert live.props["cache-pause-wait"] == 5
    assert live.props["network-timeout"] == 30
    assert "reconnect_at_eof=1" in live.props["stream-lavf-o"]
    assert live.props["demuxer-max-back-bytes"] == "8MiB"
    assert live.props["video-sync"] == "audio"

    plain = _FakeStreamEngine()
    main.apply_stream_buffering(plain, live=False)
    assert plain.props["cache-secs"] == 40
    assert plain.props["demuxer-readahead-secs"] == 40
    assert plain.props["cache-pause"] is False  # не таскать live-паузу в обычные потоки
    assert plain.props["video-sync"] == "display-resample"

    # потолок демюксерного кэша должен держать запас вперёд и на UHD-битрейтах
    args = main.mpv_launch_args("mpv.exe", None, "pipe", weak_gpu=True)
    assert "--demuxer-max-bytes=256MiB" in args


def test_i_key_opens_iptv_and_t_no_longer_does(qapp):
    """I открывает список IPTV; T в плеере IPTV больше не открывает его
    (T остаётся клавишей театрального режима главного окна)."""
    screen = main.LyricsScreen(lambda: 0)
    try:
        screen._video_active = True
        screen.set_iptv_mode(True)
        opened = []
        screen.iptv_requested.connect(lambda: opened.append(True))

        i_event = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_I, Qt.KeyboardModifier.NoModifier
        )
        screen.keyPressEvent(i_event)
        assert opened == [True]

        t_event = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_T, Qt.KeyboardModifier.NoModifier
        )
        screen.keyPressEvent(t_event)
        assert opened == [True]  # T список IPTV не открывает
    finally:
        screen.close()


def test_channel_key_unifies_provider_local_ids():
    """Источники одного канала с провайдерскими id (ch023, домен) - один канал."""
    by_number = main.iptv_channel_key("Звезда", "ch023")
    by_name = main.iptv_channel_key("Звезда", "")
    by_domain = main.iptv_channel_key("Ani", "ani.ru")
    assert by_number == by_name
    assert by_domain == main.iptv_channel_key("Ani", "")
    # содержательные id и канонические каналы ключ не теряют
    assert main.iptv_channel_key("X", "ID9") == "id:id9"
    assert main.iptv_channel_key("Живи! (Спортивный)", "ch999") == "id:zhivi"
    assert main.iptv_channel_key("Живи", "") == "id:zhivi"


def test_fill_list_rebuilds_with_updates_disabled(qapp, tmp_path, monkeypatch):
    """Перестройка списка на видимом диалоге не дёргает перерисовку по каждому пункту."""
    monkeypatch.setattr(main, "_app_data_dir", lambda: tmp_path)
    main.save_iptv_library(_channels_650())
    calls: list[bool] = []
    orig = main.QListWidget.setUpdatesEnabled

    def spy(self, enabled):
        calls.append(bool(enabled))
        return orig(self, enabled)

    monkeypatch.setattr(main.QListWidget, "setUpdatesEnabled", spy)
    dialog = main.IptvDialog(_seedless_settings())
    try:
        dialog.show()
        calls.clear()
        dialog._fill_list()
        assert False in calls  # выключили на время пересборки
        assert calls[-1] is True  # и включили обратно
        assert dialog.list.count() > 500
    finally:
        dialog.close()


def test_search_input_is_debounced(qapp, tmp_path, monkeypatch):
    """Каждая буква поиска не пересобирает весь список: дебаунс-таймер."""
    monkeypatch.setattr(main, "_app_data_dir", lambda: tmp_path)
    main.save_iptv_library(_channels_650())
    dialog = main.IptvDialog(_seedless_settings())
    try:
        timer = dialog._search_debounce
        assert timer.isSingleShot()
        assert timer.interval() >= 150
        dialog.ed_search.setText("zzz-no-match")
        assert timer.isActive()
        QTest.qWait(50)
        assert dialog.list.count() > 500  # ещё не перестроился
        QTest.qWait(400)
        assert dialog.list.count() == 0  # после паузы перестроился
    finally:
        dialog.close()
