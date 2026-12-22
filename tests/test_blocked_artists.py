"""Блокировка артиста: чистые функции, фильтр рекомендаций, очередь радио."""

from types import SimpleNamespace

import main


def _song(vid, artists="Artist A"):
    return main.Song(video_id=vid, title=vid, artists=artists, source="youtube")


class _Settings:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def value(self, key, default=None):
        return self.data.get(key, default)

    def setValue(self, key, value):
        self.data[key] = value


def _fake_widget(blocked=None, disliked=()):
    w = main.MusicWidget.__new__(main.MusicWidget)
    w.settings = _Settings(
        {
            "blocked_artists": main.json.dumps(blocked or [], ensure_ascii=False),
        }
    )
    w._disliked_songs = [_song(vid) for vid in disliked]
    w._radio_queue = []
    w.current_song = None
    return w


# --- чистые функции ---


def test_parse_and_keys():
    assert main.parse_blocked_artists("") == []
    assert main.parse_blocked_artists("{broken") == []
    assert main.parse_blocked_artists('["A", "a", 5, ""]') == ["A", "5"]
    assert main.blocked_artist_keys(["Artist A!", "Бас"]) == {"artist a", "бас"}


def test_song_artist_blocked_multi_and_feat():
    song = _song("v", artists="Someone, Artist A feat. X")
    assert main.song_artist_blocked(song, ["Artist A"]) is True
    assert main.song_artist_blocked(song, ["artist a"]) is True
    assert main.song_artist_blocked(song, ["Other"]) is False
    assert main.song_artist_blocked(song, []) is False


def test_filter_blocked_artists():
    songs = [_song("1", "A"), _song("2", "B"), _song("3", "C, A")]
    kept = main.filter_blocked_artists(songs, ["A"])
    assert [s.video_id for s in kept] == ["2"]


def test_toggle_block_unblock_cycle():
    blocked, added = main.toggle_blocked_artist([], "Artist A")
    assert added is True and blocked == ["Artist A"]
    blocked, added = main.toggle_blocked_artist(blocked, "artist a")
    assert added is False and blocked == []
    blocked, added = main.toggle_blocked_artist(blocked, "  ")
    assert added is False and blocked == []


# --- виджет ---


def test_widget_toggle_saves_and_cleans_radio_queue():
    w = _fake_widget()
    blocked_song = _song("bad", "Bad Artist")
    ok_song = _song("ok", "Good Artist")
    w._radio_queue = [blocked_song, ok_song]
    added = main.MusicWidget._toggle_blocked_artist(w, "Bad Artist")
    assert added is True
    assert main.MusicWidget._blocked_artists(w) == ["Bad Artist"]
    assert w._radio_queue == [ok_song]

    added = main.MusicWidget._toggle_blocked_artist(w, "Bad Artist")
    assert added is False
    assert main.MusicWidget._blocked_artists(w) == []


def test_filter_recommendations_combines_disliked_and_blocked():
    w = _fake_widget(blocked=["Bad"], disliked=["d1"])
    songs = [_song("d1", "Good"), _song("b1", "Bad"), _song("k1", "Good")]
    kept = main.MusicWidget._filter_recommendations(w, songs)
    assert [s.video_id for s in kept] == ["k1"]


def test_take_next_from_radio_queue_skips_blocked():
    w = _fake_widget(blocked=["Bad"])
    bad = _song("bad", "Bad")
    good = _song("good", "Good")
    w._radio_queue = [bad, good]
    w.current_song = _song("now", "Good")
    assert main.MusicWidget._take_next_from_radio_queue(w) is good
    assert w._radio_queue == []


def test_row_action_block_artist(qapp):
    w = _fake_widget()
    w.lbl_status = SimpleNamespace(
        text="", setText=lambda t: setattr(w.lbl_status, "text", t)
    )
    w._radio_queue = []
    main.MusicWidget._on_row_action(w, _song("v1", "Bad Artist"), "block_artist")
    assert main.MusicWidget._blocked_artists(w) == ["Bad Artist"]
    assert "заблокирован" in w.lbl_status.text

    main.MusicWidget._on_row_action(w, _song("v2", "Bad Artist"), "block_artist")
    assert main.MusicWidget._blocked_artists(w) == []
    assert "разблокирован" in w.lbl_status.text


def test_menu_wiring_present():
    source = open(main.__file__, encoding="utf-8").read()
    assert "Заблокированные авторы…" in source
    assert '"block_artist"' in source
    assert "_show_blocked_artists" in source
    assert "filter_blocked_artists" in source
