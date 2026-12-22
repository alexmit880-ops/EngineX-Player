"""Таймер сна по трекам и до конца очереди."""

from types import SimpleNamespace

import main


class _Timer:
    def __init__(self):
        self.running = False

    def start(self):
        self.running = True

    def stop(self):
        self.running = False


class _Player:
    def __init__(self):
        self.is_playing = True
        self.paused = False
        self.volume = 80
        self.stopped = False
        self.toggled = 0

    def set_volume(self, volume):
        self.volume = volume

    def toggle_pause(self):
        self.toggled += 1
        self.paused = True

    def stop(self):
        self.stopped = True
        self.is_playing = False

    def duration_ms(self):
        return 0

    def position_ms(self):
        return 0


class _Label:
    def __init__(self):
        self.text = ""
        self.tooltip = ""

    def setText(self, text):
        self.text = text

    def setToolTip(self, text):
        self.tooltip = text


def _fake_widget():
    w = main.MusicWidget.__new__(main.MusicWidget)
    w._sleep_preset_min = 0
    w._sleep_mode = ""
    w._sleep_songs_left = 0
    w._sleep_deadline = 0.0
    w._sleep_start_volume = 80
    w._sleep_warned = False
    w._sleep_ramped = False
    w._sleep_timer = _Timer()
    w._volume = 80
    w.player = _Player()
    w.btn_settings = _Label()
    w.lbl_status = _Label()
    w._lyrics_screen = None
    w._video_active = False
    w.current_song = main.Song(video_id="v1", title="T", source="youtube")
    w._set_play_icon = lambda playing: None
    w._clear_prefetch = lambda: None
    w._finish_play_log = lambda *a, **k: None
    return w


def test_format_sleep_songs_plural():
    assert main.format_sleep_songs(1) == "1 трек"
    assert main.format_sleep_songs(2) == "2 трека"
    assert main.format_sleep_songs(5) == "5 треков"
    assert main.format_sleep_songs(11) == "11 треков"
    assert main.format_sleep_songs(21) == "21 трек"
    assert main.format_sleep_songs(0) == "0 треков"


def test_sleep_tooltip_modes():
    assert "конца очереди" in main.sleep_tooltip("queue")
    assert "3 трека" in main.sleep_tooltip("songs", songs_left=3)
    assert "14:32" in main.sleep_tooltip("minutes", preset_min=15, remaining_s=872)
    assert main.sleep_tooltip("") == ""


def test_set_songs_arms_and_counts_completions():
    w = _fake_widget()
    main.MusicWidget._set_sleep_songs(w, 2)
    assert w._sleep_mode == "songs"
    assert w._sleep_songs_left == 2
    assert w._sleep_timer.running
    assert "2 трека" in w.lbl_status.text

    assert main.MusicWidget._sleep_track_completed(w) is False
    assert w._sleep_songs_left == 1
    assert "1 трек" in w.btn_settings.tooltip

    assert main.MusicWidget._sleep_track_completed(w) is True
    assert w._sleep_songs_left == 0


def test_set_minutes_clears_songs_mode():
    w = _fake_widget()
    main.MusicWidget._set_sleep_songs(w, 3)
    main.MusicWidget._set_sleep_timer(w, 10)
    assert w._sleep_mode == "minutes"
    assert w._sleep_preset_min == 10
    assert w._sleep_songs_left == 0


def test_cancel_sleep_clears_all_modes():
    w = _fake_widget()
    main.MusicWidget._set_sleep_to_queue_end(w)
    assert w._sleep_mode == "queue"
    main.MusicWidget._cancel_sleep(w)
    assert w._sleep_mode == "" and w._sleep_preset_min == 0
    assert not w._sleep_timer.running
    assert w.lbl_status.text == "Таймер сна: выключен"


def test_expire_clears_songs_mode():
    w = _fake_widget()
    main.MusicWidget._set_sleep_songs(w, 1)
    main.MusicWidget._expire_sleep_timer(w)
    assert w._sleep_mode == "" and w._sleep_songs_left == 0
    assert w.player.toggled == 1  # играл -> поставлен на паузу


def test_completed_is_noop_outside_songs_mode():
    w = _fake_widget()
    main.MusicWidget._set_sleep_timer(w, 10)
    assert main.MusicWidget._sleep_track_completed(w) is False
    assert w._sleep_mode == "minutes"


def test_has_finite_next_context_and_radio_queue():
    w = _fake_widget()
    w._play_context_songs = [w.current_song, main.Song(video_id="v2", title="T2")]
    w._radio_queue = []
    w._local_queue = []
    w._local_video_queue = []
    w.list_similar = SimpleNamespace(count=lambda: 0)
    assert main.MusicWidget._sleep_has_finite_next(w) is True

    w._play_context_songs = [w.current_song]  # текущий — последний
    assert main.MusicWidget._sleep_has_finite_next(w) is False

    w._radio_queue = [main.Song(video_id="v3", title="T3")]
    assert main.MusicWidget._sleep_has_finite_next(w) is True


def test_has_finite_next_local_queue_no_wrap():
    w = _fake_widget()
    a = main.Song(video_id="l1", title="A", source="local")
    b = main.Song(video_id="l2", title="B", source="local")
    w.current_song = a
    w._local_queue = [a, b]
    w._local_index = 0
    w._local_video_queue = []
    w._play_context_songs = []
    w._radio_queue = []
    w.list_similar = SimpleNamespace(count=lambda: 0)
    assert main.MusicWidget._sleep_has_finite_next(w) is True
    w._local_index = 1
    assert main.MusicWidget._sleep_has_finite_next(w) is False


def test_tick_songs_last_track_fades():
    w = _fake_widget()
    main.MusicWidget._set_sleep_songs(w, 1)
    w._sleep_current_remaining_s = lambda: 15.0
    main.MusicWidget._on_sleep_tick(w)
    assert w._sleep_ramped is True
    assert w.player.volume == 40  # 80 * 15/30


def test_tick_songs_not_last_no_fade():
    w = _fake_widget()
    main.MusicWidget._set_sleep_songs(w, 3)
    w._sleep_current_remaining_s = lambda: 15.0
    main.MusicWidget._on_sleep_tick(w)
    assert w._sleep_ramped is False
    assert w.player.volume == 80


def test_menu_has_song_and_queue_actions():
    source = open(main.__file__, encoding="utf-8").read()
    assert "После этого трека" in source
    assert "В конце очереди" in source
    assert "_set_sleep_songs" in source
    assert "_set_sleep_to_queue_end" in source
