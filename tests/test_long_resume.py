"""Возобновление длинных записей (>=10 мин) с места остановки."""

import time
from types import SimpleNamespace

import main


def _song(duration="25:00", source="youtube", video_id="podcast1"):
    return main.Song(
        video_id=video_id,
        title="Long Podcast",
        artists="Host",
        duration=duration,
        source=source,
    )


class _Settings:
    def __init__(self):
        self.data = {}

    def value(self, key, default=None):
        return self.data.get(key, default)

    def setValue(self, key, value):
        self.data[key] = value


class _Player:
    def __init__(self, duration_ms=0):
        self._duration = duration_ms
        self.position = 0
        self.seeks = []

    def duration_ms(self):
        return self._duration

    def position_ms(self):
        return self.position

    def seek(self, seconds):
        self.seeks.append(seconds)
        self.position = int(seconds * 1000)


def _fake_widget(settings=None, player=None):
    w = main.MusicWidget.__new__(main.MusicWidget)
    w.settings = settings or _Settings()
    w.player = player or _Player()
    w.current_song = None
    w._video_active = False
    w._lyrics_screen = None
    w._resume_position_ms = 0
    w._long_resume_pending_ms = 0
    w._play_event_id = 0
    w._play_log_song = None
    w._user_switched = False
    w._wave_candidates = {}
    w._events = SimpleNamespace(start=lambda *a, **k: 7, finish=lambda *a, **k: None)
    w._scrobble_now_playing = lambda song: None
    w._maybe_fetch_ryd = lambda song: None
    w._wave_feedback = lambda kind: None
    w._maybe_scrobble_listen = lambda *a: None
    return w


# --- чистые функции ---


def test_key_and_eligibility():
    assert main.long_resume_key(_song()) == "youtube:podcast1"
    assert main.is_long_resume_track(_song())
    assert not main.is_long_resume_track(_song(duration="3:45"))
    assert not main.is_long_resume_track(_song(duration="9:59"))
    assert main.is_long_resume_track(_song(duration="10:00"))
    assert main.long_resume_key(_song(source="audiokniga", video_id="akbook:1")) == ""
    assert main.long_resume_key(_song(source="radio", video_id="radio:1")) == ""
    assert main.long_resume_key(_song(video_id="tv:http://x")) == ""
    assert main.long_resume_key(None) == ""


def test_update_and_lookup_roundtrip():
    now = int(time.time())
    progress = main.long_resume_update({}, "k", 300_000, 1_500_000, stamp=now)
    assert main.long_resume_for(progress, "k", 1_500_000, now=now) == 300_000
    assert main.long_resume_for(progress, "missing", 1_500_000, now=now) == 0


def test_update_clears_tail_and_start():
    progress = main.long_resume_update({}, "k", 300_000, 1_500_000)
    # последние 45 с — дослушано
    progress = main.long_resume_update(progress, "k", 1_500_000 - 10_000, 1_500_000)
    assert "k" not in progress
    progress = main.long_resume_update(
        {"k": [300_000, 1_500_000, 1]}, "k", 5_000, 1_500_000
    )
    assert "k" not in progress


def test_lookup_rejects_stale_and_other_version():
    now = int(time.time())
    progress = {"k": [300_000, 1_500_000, now - main.LONG_RESUME_MAX_AGE_S - 1]}
    assert main.long_resume_for(progress, "k", 1_500_000, now=now) == 0
    progress = {"k": [300_000, 1_500_000, now]}
    assert (
        main.long_resume_for(progress, "k", 900_000, now=now) == 0
    )  # другая длительность
    assert main.long_resume_for(progress, "k", 1_500_000, now=now) == 300_000
    assert (
        main.long_resume_for(progress, "k", 0, now=now) == 300_000
    )  # длительность неизвестна


def test_parse_long_resume_garbage():
    assert main.parse_long_resume("") == {}
    assert main.parse_long_resume("{broken") == {}
    assert main.parse_long_resume('{"k": [1000, 2000, 3], "bad": "x"}') == {
        "k": [1000, 2000, 3]
    }


# --- виджет ---


def test_save_and_lookup_via_widget():
    w = _fake_widget()
    song = _song()
    w._save_long_resume(song, 420_000, 1_500_000)
    assert w._long_resume_position_for(song) == 420_000
    # короткий трек не запоминается
    short = _song(duration="3:00", video_id="short1")
    w._save_long_resume(short, 100_000, 180_000)
    assert w._long_resume_position_for(short) == 0
    # clear после дослушивания
    w._save_long_resume(song, 0, 1_500_000, clear=True)
    assert w._long_resume_position_for(song) == 0


def test_finish_log_saves_position_and_complete_clears():
    w = _fake_widget()
    song = _song()
    w._save_long_resume(song, 420_000, 1_500_000)
    assert w._long_resume_position_for(song) == 420_000

    w._play_log_song = song
    w._play_event_id = 5
    w.player.position = 500_000
    main.MusicWidget._finish_play_log(w)
    assert w._long_resume_position_for(song) == 500_000

    w._play_log_song = song
    w._play_event_id = 6
    main.MusicWidget._finish_play_log(w, complete=True)
    assert w._long_resume_position_for(song) == 0


def test_begin_play_log_sets_pending(qapp):
    w = _fake_widget()
    song = _song()
    w._save_long_resume(song, 420_000, 1_500_000)
    main.MusicWidget._begin_play_log(w, song)
    assert w._resume_position_ms == 420_000
    assert w._long_resume_pending_ms == 420_000


def test_apply_long_resume_audio_seeks_player():
    player = _Player()
    w = _fake_widget(player=player)
    w.current_song = _song()
    w._long_resume_pending_ms = 420_000
    applied = w._apply_long_resume_audio()
    assert applied == 420_000
    assert player.seeks == [420.0]
    assert w._long_resume_pending_ms == 0
    # повторно применять нечего
    assert w._apply_long_resume_audio() == 0


def test_local_video_key_and_lookup_without_duration():
    song = _song(duration="", video_id="localvideo:C:/films/movie.mkv")
    assert main.long_resume_key(song)
    w = _fake_widget()
    w._save_long_resume(song, 1_800_000, 7_200_000)
    # длительность в Song пуста (её знает только экран) — верим сохранённой
    assert w._long_resume_position_for(song) == 1_800_000


def test_local_video_resume_saved_from_screen():
    screen_player = _Player(duration_ms=7_200_000)
    screen_player.position = 2_400_000
    screen = SimpleNamespace(
        _mpv=SimpleNamespace(
            duration_ms=lambda: 7_200_000,
            position_ms=lambda: 2_400_000,
        ),
        _player=None,
        _video_position_ms=lambda: 2_400_000,
    )
    w = _fake_widget()
    w._lyrics_screen = screen
    w._video_active = True
    song = _song(duration="", video_id="localvideo:C:/films/movie.mkv")
    w.current_song = song
    main.MusicWidget._save_current_local_video_resume(w)
    assert w._long_resume_position_for(song) == 2_400_000


def test_periodic_save_uses_current_position():
    player = _Player()
    w = _fake_widget(player=player)
    song = _song()
    w.current_song = song
    player.position = 330_000
    main.MusicWidget._save_long_resume_periodic(w)
    assert w._long_resume_position_for(song) == 330_000
