"""Пункт 7: локальный движок рекомендаций для «Волны» — развитие поверх wave_engine.

Meханики (по референсам FlowNeuro): вкус по времени суток, персональные
оценки 1–5 как сильный сигнал, темы из названий треков, exploration после
серии пропусков подряд.
"""

import sqlite3
import time

import wave_engine


def _ts(hour: int, day: int = 15) -> float:
    import datetime

    return datetime.datetime(2026, 1, day, hour, 0).timestamp()


def _candidate(
    track_id="youtube:x1", artist="Neon Waves", title="Midnight Drive", tags=()
):
    return wave_engine.Candidate(
        track_id=track_id, artist=artist, title=title, tags=tags, kind="music"
    )


# --- вкус по времени суток ---


def test_daypart_bonus_boosts_artist_in_theirusual_hours():
    now = _ts(10)
    profile = wave_engine.TasteProfile(now=now)
    # артист слушается утром с лайками
    for _ in range(3):
        profile.apply("youtube:m1", "Morning Artist", (), "like", _ts(9))
    morning_wave = wave_engine.Wave(profile, [], now=lambda: _ts(10))
    evening_wave = wave_engine.Wave(profile, [], now=lambda: _ts(21))
    cand = _candidate(artist="Morning Artist", title="Sunshine")
    assert morning_wave.score(cand) > evening_wave.score(cand)


def test_daypart_buckets():
    assert wave_engine.daypart_of_ts(_ts(8)) == "morning"
    assert wave_engine.daypart_of_ts(_ts(13)) == "day"
    assert wave_engine.daypart_of_ts(_ts(19)) == "evening"
    assert wave_engine.daypart_of_ts(_ts(2)) == "night"


# --- персональные оценки как сигнал ---


def test_apply_rating_weights_and_clamp():
    now = _ts(12)
    profile = wave_engine.TasteProfile(now=now)
    profile.apply_rating("youtube:r1", "Rated Artist", (), 5, now)
    assert profile.artists["rated artist"] > 2.0
    assert "youtube:r1" in profile.liked

    profile.apply_rating("youtube:r2", "Hated Artist", (), 1, now)
    assert profile.artists["hated artist"] < -2.0

    before = profile.artists["rated artist"]
    profile.apply_rating("youtube:r1", "Rated Artist", (), 0, now)  # снятие — no-op
    profile.apply_rating("youtube:r1", "Rated Artist", (), 99, now)  # clamp до 5
    assert profile.artists["rated artist"] >= before


def test_profile_from_db_includes_track_ratings(tmp_path):
    db_path = tmp_path / "events.db"
    con = sqlite3.connect(db_path)
    con.execute(
        "CREATE TABLE events (track_id TEXT, artist TEXT, tags TEXT, "
        "action TEXT, created_at TEXT, title TEXT)"
    )
    con.execute(
        "INSERT INTO events VALUES ('youtube:r1', 'Rated Artist', '', 'play', "
        "'2026-01-10T10:00:00', 'Some Song')"
    )
    con.execute(
        "CREATE TABLE track_ratings (track_id TEXT PRIMARY KEY, "
        "rating INTEGER NOT NULL, updated_at TEXT NOT NULL DEFAULT '')"
    )
    con.execute(
        "INSERT INTO track_ratings VALUES ('youtube:r1', 5, '2026-01-12T10:00:00')"
    )
    con.commit()
    con.close()

    profile = wave_engine.TasteProfile.from_db(db_path, now=_ts(12, day=15))
    # оценка 5 одного трека сама по себе даёт исполнителю видимый вес
    assert profile.artists.get("rated artist", 0.0) > 1.0


def test_profile_from_db_without_ratings_table_still_works(tmp_path):
    db_path = tmp_path / "events.db"
    con = sqlite3.connect(db_path)
    con.execute(
        "CREATE TABLE events (track_id TEXT, artist TEXT, tags TEXT, "
        "action TEXT, created_at TEXT, title TEXT)"
    )
    con.execute(
        "INSERT INTO events VALUES ('youtube:r1', 'A', '', 'like', "
        "'2026-01-10T10:00:00', 'Song')"
    )
    con.commit()
    con.close()
    profile = wave_engine.TasteProfile.from_db(db_path, now=_ts(12, day=15))
    assert profile.artists.get("a", 0.0) > 0


# --- темы из названий ---


def test_title_words_learn_topics_and_boost_score():
    now = _ts(12)
    profile = wave_engine.TasteProfile(now=now)
    profile.apply(
        "youtube:t1", "Neon Waves", (), "like", now, title="Midnight Neon Drive"
    )
    profile.apply(
        "youtube:t2", "Neon Waves", (), "like", now, title="Neon Skyline Highway"
    )
    # "neon" — слово артиста, его не учим; темы — midnight/drive/skyline
    assert profile.title_words.get("midnight", 0.0) > 0
    wave = wave_engine.Wave(profile, [], now=lambda: now)
    with_topic = _candidate(
        track_id="youtube:c1", artist="Other Artist", title="Midnight Horizon"
    )
    without = _candidate(
        track_id="youtube:c2", artist="Other Artist", title="Quiet Meadow"
    )
    assert wave.score(with_topic) > wave.score(without)
    assert "midnight" in wave.explain(with_topic).lower()


# --- exploration после серии пропусков ---


def test_five_consecutive_skips_raise_exploration():
    now = _ts(12)
    profile = wave_engine.TasteProfile(now=now)
    wave = wave_engine.Wave(
        profile, [], wave_engine.WaveSettings(novelty=0.3), now=lambda: now
    )
    cand = _candidate()
    for _ in range(4):
        wave.feedback(cand, "skip")
    assert wave.effective_novelty() == 0.3
    wave.feedback(cand, "skip")  # пятый подряд
    assert wave.effective_novelty() > 0.3
    wave.feedback(cand, "like")  # серия прервалась
    assert wave.effective_novelty() == 0.3


def test_feedback_rating_updates_profile():
    now = _ts(12)
    profile = wave_engine.TasteProfile(now=now)
    wave = wave_engine.Wave(profile, [], now=lambda: now)
    wave.feedback_rating(_candidate(artist="Rated Artist"), 5)
    assert profile.artists.get("rated artist", 0.0) > 2.0
