"""Режим «Только загруженные»: соседи по кэшу и маршруты плеера."""

from types import SimpleNamespace

import main


def _song(vid, source="youtube"):
    return main.Song(video_id=vid, title=vid, artists="A", source=source)


class _Settings:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def value(self, key, default=None):
        return self.data.get(key, default)

    def setValue(self, key, value):
        self.data[key] = value


class _Label:
    def __init__(self):
        self.text = ""

    def setText(self, text):
        self.text = text


def _fake_widget(songs, current, enabled=True):
    w = main.MusicWidget.__new__(main.MusicWidget)
    w.settings = _Settings({"downloaded_only": "true" if enabled else "false"})
    w.current_song = current
    w._events = SimpleNamespace(path=None)
    w.lbl_status = _Label()
    w.played = []
    w.icons = []
    w._play_song = lambda song, _push_back=True, _from_radio=False: w.played.append(
        (song, _push_back, _from_radio)
    )
    w._set_play_icon = lambda playing: w.icons.append(playing)
    w._clear_prefetch = lambda: None
    w._repeat = 1
    w._iptv_step = lambda delta: False
    w._station_step = lambda delta: False
    w._local_step = lambda delta: False
    w._radio_queue = []
    w._songs = songs
    return w


def _patch(monkeypatch, songs):
    monkeypatch.setattr(
        main,
        "downloaded_songs",
        lambda cache_dir=None, events_db=None: list(songs),
    )


# --- чистый сосед ---


def test_neighbor_forward_backward_and_ends():
    a, b, c = _song("a"), _song("b"), _song("c")
    songs = [a, b, c]
    assert main.downloaded_neighbor(songs, a, 1) is b
    assert main.downloaded_neighbor(songs, b, -1) is a
    assert main.downloaded_neighbor(songs, c, 1) is None
    assert main.downloaded_neighbor(songs, a, -1) is None


def test_neighbor_current_not_in_list():
    a, b = _song("a"), _song("b")
    outsider = _song("zzz")
    assert main.downloaded_neighbor([a, b], outsider, 1) is a
    assert main.downloaded_neighbor([a, b], outsider, -1) is b
    assert main.downloaded_neighbor([], outsider, 1) is None
    assert main.downloaded_neighbor([a], None, 1) is None


def test_neighbor_matches_by_track_id_then_video():
    a = _song("a", source="youtube")
    twin = main.Song(video_id="a", title="A", source="soundcloud")
    # track_id различается (youtube:a vs soundcloud:a) — матч по video_id
    assert main.downloaded_neighbor([twin, _song("b")], a, 1).video_id == "b"


# --- виджет ---


def test_enabled_parsing(monkeypatch):
    w = _fake_widget([], None)
    assert main.MusicWidget._downloaded_only_enabled(w) is True
    w.settings = _Settings({"downloaded_only": "false"})
    assert main.MusicWidget._downloaded_only_enabled(w) is False
    w.settings = _Settings({})
    assert main.MusicWidget._downloaded_only_enabled(w) is False


def test_step_plays_neighbor_and_end_status(monkeypatch):
    a, b, c = _song("a"), _song("b"), _song("c")
    songs = [a, b, c]
    _patch(monkeypatch, songs)
    w = _fake_widget(songs, a)
    assert main.MusicWidget._downloaded_step(w, 1) is True
    assert w.played == [(b, False, True)]

    w.current_song = c
    w.played.clear()
    assert main.MusicWidget._downloaded_step(w, 1, stopped=True) is True
    assert w.played == []
    assert "закончились" in w.lbl_status.text
    assert w.icons == [False]


def test_next_diverts_to_downloaded(monkeypatch):
    a, b = _song("a"), _song("b")
    _patch(monkeypatch, [a, b])
    w = _fake_widget([a, b], a)
    main.MusicWidget._next(w)
    assert [p[0] for p in w.played] == [b]


def test_prev_diverts_to_downloaded(monkeypatch):
    a, b = _song("a"), _song("b")
    _patch(monkeypatch, [a, b])
    w = _fake_widget([a, b], b)
    main.MusicWidget._prev(w)
    assert [p[0] for p in w.played] == [a]


def test_play_next_radio_downloaded_and_end(monkeypatch):
    a, b = _song("a"), _song("b")
    _patch(monkeypatch, [a, b])
    w = _fake_widget([a, b], a)
    main.MusicWidget._play_next_radio(w)
    assert [p[0] for p in w.played] == [b]

    w.current_song = b
    w.played.clear()
    main.MusicWidget._play_next_radio(w)
    assert w.played == []
    assert w.icons == [False]


def test_set_downloaded_only_status_and_setting(monkeypatch):
    a, b = _song("a"), _song("b")
    _patch(monkeypatch, [a, b])
    w = _fake_widget([a, b], a, enabled=False)
    main.MusicWidget._set_downloaded_only(w, True)
    assert w.settings.data["downloaded_only"] == "true"
    assert "2 треков" in w.lbl_status.text
    main.MusicWidget._set_downloaded_only(w, False)
    assert w.settings.data["downloaded_only"] == "false"
    assert "выключен" in w.lbl_status.text


def test_menu_and_wiring_present():
    source = open(main.__file__, encoding="utf-8").read()
    assert 'menu.addAction("Только загруженные")' in source
    assert "downloaded_step(1, stopped=True)" in source
    assert "downloaded_neighbor" in source
