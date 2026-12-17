import random
import sqlite3
import time
from types import SimpleNamespace

import pytest

import wave_engine as W
from wave_engine import (
    Candidate,
    RadioBrowserSource,
    TasteProfile,
    Wave,
    WaveSettings,
    YouTubeMixSource,
    norm_artist,
)

NOW = 1_800_000_000.0
DAY = 86400.0


@pytest.fixture(autouse=True)
def _clear_extract_cache():
    """Кэш yt-dlp не должен протекать между тестами."""
    W._EXTRACT_CACHE.clear()
    yield
    W._EXTRACT_CACHE.clear()


def make_con(rows):
    con = sqlite3.connect(":memory:")
    con.execute(
        "CREATE TABLE events (track_id TEXT, source TEXT, kind TEXT, title TEXT, artist TEXT, "
        "tags TEXT, action TEXT, played_ms INTEGER, duration_ms INTEGER, created_at REAL)"
    )
    for tid, artist, action, days_ago, tags in rows:
        con.execute(
            "INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                tid,
                tid.split(":")[0],
                "music",
                tid,
                artist,
                tags,
                action,
                0,
                0,
                NOW - days_ago * DAY,
            ),
        )
    return con


def ev(tid, artist, action, days_ago=1.0, tags="music"):
    return (tid, artist, action, days_ago, tags)


class Fake:
    kind = "music"

    def __init__(self, cands, name="fake"):
        self.name, self._c = name, cands

    def fetch(self, seeds, n):
        return list(self._c)


class Boom:
    name, kind = "boom", "music"

    def fetch(self, seeds, n):
        raise RuntimeError("network down")


class Slow:
    name, kind = "slow", "music"

    def fetch(self, seeds, n):
        time.sleep(1.0)
        return [Candidate("slow:1", "x", "slow artist")]


def cand(i, artist, tags=(), kind="music", title=None):
    return Candidate(f"yt:{i}", title or f"song {i}", artist, tags, kind, "yt")


def wave_for(rows, cands, **settings):
    prof = TasteProfile.from_connection(make_con(rows), now=NOW)
    s = WaveSettings(**settings)
    return Wave(prof, [Fake(cands)], s, rng=random.Random(7), now=lambda: NOW)


# --------------------------------------------------------------------------- нормализация
def test_norm_artist():
    assert norm_artist("Artist feat. Someone") == "artist"
    assert norm_artist("Roddy Ricch - Topic") == "roddy ricch"
    assert norm_artist("A.B.C!!") == "a b c"
    assert norm_artist(None) == ""


# --------------------------------------------------------------------------- профиль
def test_decay_recent_like_outweighs_old_like():
    prof = TasteProfile.from_connection(
        make_con([ev("yt:1", "New", "like", 5), ev("yt:2", "Old", "like", 120)]),
        now=NOW,
    )
    assert prof.artists["new"] > prof.artists["old"] * 3


def test_actions_move_scores_in_expected_direction():
    prof = TasteProfile.from_connection(
        make_con(
            [
                ev("yt:1", "A", "complete"),
                ev("yt:2", "B", "skip"),
                ev("yt:3", "C", "like", tags="jazz,music"),
                ev("yt:4", "C", "like", tags="jazz,music"),
                ev("yt:5", "C", "like", tags="jazz,music"),
            ]
        ),
        now=NOW,
    )
    assert prof.artists["a"] > 0 > prof.artists["b"]
    assert (
        prof.tags["jazz"] > 0 and "music" not in prof.tags
    )  # служебный тег не учитывается


def test_dislike_bans_track_then_undislike_and_expiry():
    prof = TasteProfile.from_connection(
        make_con([ev("yt:1", "A", "dislike", 3)]), now=NOW
    )
    assert prof.is_banned("yt:1", "a")
    prof = TasteProfile.from_connection(
        make_con([ev("yt:1", "A", "dislike", 3), ev("yt:1", "A", "undislike", 2)]),
        now=NOW,
    )
    assert not prof.is_banned("yt:1", "a")
    prof = TasteProfile.from_connection(
        make_con([ev("yt:1", "A", "dislike", 90)]), now=NOW
    )
    assert not prof.is_banned("yt:1", "a")  # бан истёк


def test_artist_banned_after_two_dislikes_not_one():
    one = TasteProfile.from_connection(make_con([ev("yt:1", "X", "dislike")]), now=NOW)
    two = TasteProfile.from_connection(
        make_con([ev("yt:1", "X", "dislike"), ev("yt:2", "X", "dislike")]), now=NOW
    )
    assert not one.is_banned("yt:9", "x")
    assert two.is_banned("yt:9", "x")


def test_iso_timestamps_parse():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE events (track_id, artist, tags, action, created_at)")
    con.execute(
        "INSERT INTO events VALUES ('yt:1','A','', 'like', '2027-01-15T10:00:00')"
    )
    prof = TasteProfile.from_connection(con, now=time.time())
    assert "a" in prof.artists


# --------------------------------------------------------------------------- ранжирование
def liked_rows(*artists):
    return [ev(f"yt:L{i}", a, "like") for i, a in enumerate(artists)]


def test_liked_artist_ranks_first_with_zero_novelty():
    w = wave_for(
        liked_rows("Liked"),
        [cand(1, "Stranger"), cand(2, "Liked"), cand(3, "Other")],
        novelty=0.0,
    )
    assert w.pick(w.fetch_candidates(), 1)[0].artist == "Liked"


def test_excludes_banned_recent_and_served():
    rows = [ev("yt:1", "A", "dislike"), ev("yt:2", "B", "complete", 0.5)]
    w = wave_for(rows, [cand(1, "A"), cand(2, "B"), cand(3, "C")], novelty=1.0)
    picks = w.pick(w.fetch_candidates(), 5)
    assert [c.track_id for c in picks] == ["yt:3"]
    assert w.pick(w.fetch_candidates(), 5) == []  # уже выдан в этой сессии


def test_artist_gap_respected():
    artists = ["A"] * 6 + list("BCDEFG")
    cands = [cand(i, a) for i, a in enumerate(artists)]
    w = wave_for(liked_rows("A", *"BCDEFG"), cands, novelty=0.0, artist_gap=5)
    picks = w.pick(w.fetch_candidates(), 6)
    assert len({c.artist_norm for c in picks}) == 6


def test_novelty_extremes():
    fam = [cand(i, f"Fam{i}") for i in range(5)]
    new = [cand(10 + i, f"New{i}") for i in range(5)]
    rows = liked_rows(*[f"Fam{i}" for i in range(5)])
    w0 = wave_for(rows, fam + new, novelty=0.0)
    assert all(c.artist.startswith("Fam") for c in w0.pick(w0.fetch_candidates(), 5))
    w1 = wave_for(rows, fam + new, novelty=1.0)
    assert all(c.artist.startswith("New") for c in w1.pick(w1.fetch_candidates(), 5))


def test_cold_start_falls_back_to_discovery():
    w = wave_for([], [cand(1, "X"), cand(2, "Y")], novelty=0.0)
    assert len(w.pick(w.fetch_candidates(), 2)) == 2


def test_kinds_filter_excludes_radio_by_default():
    w = wave_for([], [cand(1, "X"), cand(2, "Station", kind="radio")])
    assert [c.track_id for c in w.pick(w.fetch_candidates(), 5)] == ["yt:1"]
    w = wave_for(
        [],
        [cand(1, "X"), cand(2, "Station", kind="radio")],
        kinds=frozenset({"music", "radio"}),
    )
    assert len(w.pick(w.fetch_candidates(), 5)) == 2


def test_mood_tag_boost_and_reason():
    w = wave_for(
        [],
        [cand(1, "X", tags=("chill",)), cand(2, "Y", tags=("metal",))],
        novelty=1.0,
        mood_tags=("chill",),
    )
    first = w.pick(w.fetch_candidates(), 2)
    assert {c.track_id for c in first} == {"yt:1", "yt:2"}
    reasons = {c.track_id: c.reason for c in first}
    assert reasons["yt:1"] == "Под настроение"


def test_explain_variants():
    rows = [
        ev("yt:L", "Liked", "like", tags="jazz,music"),
        ev("yt:L2", "Liked", "like", tags="jazz,music"),
        ev("yt:L3", "Liked", "like", tags="jazz,music"),
    ]
    w = wave_for(rows, [])
    assert "Liked" in w.explain(cand(1, "Liked"))
    assert w.explain(cand(2, "Stranger", tags=("jazz",))).startswith(
        "Похоже на ваши любимые: jazz"
    )
    assert w.explain(cand(3, "Stranger")) == "Новое для вас"


# --------------------------------------------------------------------------- устойчивость
def test_failing_source_does_not_break_wave():
    prof = TasteProfile(NOW)
    w = Wave(
        prof, [Boom(), Fake([cand(1, "X")])], rng=random.Random(1), now=lambda: NOW
    )
    assert [c.track_id for c in w.fetch_candidates()] == ["yt:1"]


def test_slow_source_times_out():
    prof = TasteProfile(NOW)
    w = Wave(
        prof,
        [Slow(), Fake([cand(1, "X")])],
        rng=random.Random(1),
        now=lambda: NOW,
        timeout=0.1,
    )
    t0 = time.monotonic()
    got = w.fetch_candidates()
    assert time.monotonic() - t0 < 0.8
    assert [c.track_id for c in got] == ["yt:1"]


def test_dedupe_same_song_across_sources():
    a = Candidate("youtube:1", "Song", "Artist feat. Z", (), "music", "youtube")
    b = Candidate("soundcloud:9", "song", "artist", (), "music", "soundcloud")
    w = Wave(TasteProfile(NOW), [Fake([a], "a"), Fake([b], "b")], now=lambda: NOW)
    assert len(w.fetch_candidates()) == 1


def test_source_filter_by_name():
    w = Wave(
        TasteProfile(NOW),
        [Fake([cand(1, "X")], "a"), Fake([cand(2, "Y")], "b")],
        WaveSettings(sources=frozenset({"b"})),
        now=lambda: NOW,
    )
    assert [c.track_id for c in w.fetch_candidates()] == ["yt:2"]


# --------------------------------------------------------------------------- обратная связь
def test_feedback_dislikes_ban_artist_immediately():
    cands = [cand(1, "X"), cand(2, "X"), cand(3, "X"), cand(4, "Y")]
    w = wave_for([], cands, novelty=1.0, artist_gap=0)
    pool = w.fetch_candidates()
    w.feedback(pool[0], "dislike")
    w.feedback(pool[1], "dislike")
    assert [c.track_id for c in w.pick(w.fetch_candidates(), 5)] == ["yt:4"]


def test_feedback_like_raises_artist_score():
    w = wave_for([], [cand(1, "X")])
    c = w.fetch_candidates()[0]
    before = w.profile.artists.get("x", 0.0)
    w.feedback(c, "like")
    assert w.profile.artists["x"] > before and c.track_id in w.profile.liked


# --------------------------------------------------------------------------- источники
def test_noisy_tags_filtered():
    """Тег одного-двух треков - шум и в профиль не идёт."""
    prof = TasteProfile.from_connection(
        make_con([ev("yt:1", "A", "like", tags="that,music")]), now=NOW
    )
    assert "that" not in prof.tags
    rows = [ev(f"yt:{i}", "A", "like", tags="jazz,music") for i in range(3)]
    prof = TasteProfile.from_connection(make_con(rows), now=NOW)
    assert prof.tags["jazz"] > 0


def test_mood_query_tags_candidates():
    """Трек из запроса по настроению получает этот тег."""

    def fake_extract(url, limit):
        return [{"id": "v1", "title": "x", "channel": "Chan", "duration": 100}]

    src = YouTubeMixSource(extractor=fake_extract)
    out = src.fetch(W.Seeds(mood_tags=["chill"]), 3)
    assert out and any("chill" in c.tags for c in out)


def test_undislike_restores_artist_counter():
    """Отмена дизлайка снимает блокировку исполнителя."""
    prof = TasteProfile(NOW)
    prof.apply("yt:1", "A", (), "dislike", NOW)
    prof.apply("yt:2", "A", (), "dislike", NOW)
    assert prof.is_banned("yt:3", "a", NOW)
    prof.apply("yt:1", "A", (), "undislike", NOW)
    assert not prof.is_banned("yt:3", "a", NOW)


def test_wave_soak_long_session():
    """Долгая сессия: без повторов, пул иссякает - пустой список, не зацикливание."""

    class Bounded:
        name, kind = "bounded", "music"

        def __init__(self, total):
            self.total = total
            self.i = 0

        def fetch(self, seeds, n):
            take = min(n, 10)  # небольшими порциями, чтобы пул кончался
            chunk = [
                Candidate(f"yt:{i}", f"song {i}", f"Artist {i % 15}")
                for i in range(self.i, min(self.total, self.i + take))
            ]
            self.i += take
            return chunk

    w = Wave(
        TasteProfile(NOW),
        [Bounded(25)],
        WaveSettings(),
        rng=random.Random(3),
        now=lambda: NOW,
    )
    sizes, seen = [], []
    for _ in range(4):
        batch = w.next_batch(10)
        sizes.append(len(batch))
        seen += [c.track_id for c in batch]
    assert sizes[:2] == [10, 10]
    assert sizes[-1] == 0
    assert len(seen) == len(set(seen))  # без повторов
    assert len({c.split(":")[1] for c in seen}) == 25


def test_query_rotation_changes_artists():
    """Каждый сбор использует другие запросы - пул не иссякает."""
    urls = []

    def fake_extract(url, limit):
        urls.append(url)
        return [{"id": f"v{len(urls)}", "title": "t", "channel": "c", "duration": 60}]

    src = YouTubeMixSource(extractor=fake_extract)
    seeds = W.Seeds(artists=["A", "B", "C"])
    src.fetch(seeds, 2)
    src.fetch(seeds, 2)
    artist_urls = [u for u in urls if u.startswith("ytsearch") and "music" not in u]
    assert any("A" in u for u in artist_urls[:2])
    assert any("C" in u for u in artist_urls[2:])


def test_unconfident_artist_still_spaced():
    """Без artist_norm разнообразие считает по имени канала."""
    cands = [
        Candidate(f"yt:{i}", f"song {i}", "Same Channel", artist_confident=False)
        for i in range(6)
    ]
    batch = wave_for([], cands).pick(cands, 4)
    assert sum(1 for c in batch if c.artist == "Same Channel") <= 2


def test_via_reason():
    """Подпись говорит, каким запросом найден трек."""
    w = wave_for([], [])
    assert (
        w.explain(Candidate("yt:1", "song", "Someone", via="artist:Someone"))
        == "Похоже на Someone"
    )
    assert (
        w.explain(Candidate("yt:2", "song", "X", via="mix:abc"))
        == "Из микса по вашему треку"
    )


def test_artist_cap_per_batch():
    """Не больше двух треков одного исполнителя в пачке."""
    cands = [cand(i, "Same") for i in range(6)] + [cand(10, "Other")]
    w = wave_for([], cands)
    batch = w.pick(cands, 5)
    assert sum(1 for c in batch if c.artist == "Same") <= 2


def test_channel_artist_not_confident():
    """Исполнитель, угаданный по каналу, не получает вес на уровне артиста."""
    src = YouTubeMixSource()
    c = src._to_candidate(
        {"id": "v1", "title": "Song", "channel": "Some Channel", "duration": 100}
    )
    assert c.artist == "Some Channel"
    assert c.artist_confident is False
    assert c.artist_norm == ""


def test_youtube_source_maps_entries_and_filters():
    entries = [
        {"id": "aaa", "title": "Roddy Ricch - The Box", "duration": 213},
        {"id": "bbb", "title": "Long mix", "duration": 3000},
        {"title": "no id"},
        {
            "id": "ccc",
            "title": "Plain title",
            "channel": "Some Artist - Topic",
            "duration": 100,
        },
    ]
    seen = []
    src = YouTubeMixSource(extractor=lambda url, n: seen.append(url) or entries)
    out = src.fetch(
        W.Seeds(artists=["roddy ricch"], tags=["hip hop"], track_ids=["youtube:zzz"]),
        10,
    )
    ids = {c.track_id for c in out}
    assert "youtube:aaa" in ids and "youtube:ccc" in ids and "youtube:bbb" not in ids
    by_id = {c.track_id: c for c in out}
    assert (
        by_id["youtube:aaa"].artist == "Roddy Ricch"
        and by_id["youtube:aaa"].duration_ms == 213000
    )
    assert by_id["youtube:ccc"].artist == "Some Artist"
    assert any("list=RDzzz" in u for u in seen)  # микс по понравившемуся треку


def test_youtube_source_survives_extractor_errors():
    def bad(url, n):
        raise RuntimeError("boom")

    assert YouTubeMixSource(extractor=bad).fetch(W.Seeds(artists=["a"]), 5) == []


def test_rutube_source_maps_items():
    items = [
        {
            "id": "abc",
            "title": "Трек",
            "duration": 200,
            "author": {"name": "Артист"},
            "video_url": "https://rutube.ru/video/abc/",
            "thumbnail_url": "http://thumb",
        },
        {"id": "", "title": "no id"},
        {"id": "del", "is_deleted": True},
        {"id": "long", "duration": 3000},
    ]
    queries = []
    src = W.RutubeSource(search=lambda q, n: queries.append(q) or items)
    out = src.fetch(W.Seeds(artists=["artist"], tags=["rock"], mood_tags=["chill"]), 5)
    assert {c.track_id for c in out} == {"rutube:abc"}
    assert out[0].artist == "Артист"
    assert out[0].duration_ms == 200000
    assert out[0].url == "https://rutube.ru/video/abc/"
    assert out[0].thumbnail == "http://thumb"
    assert len(queries) >= 2 and any("artist" in q for q in queries)


def test_rutube_source_survives_search_errors():
    def bad(query, n):
        raise RuntimeError("boom")

    assert W.RutubeSource(search=bad).fetch(W.Seeds(artists=["a"]), 5) == []


def test_radio_source_parses_stations():
    data = [
        {
            "name": "Jazz FM",
            "stationuuid": "u1",
            "url_resolved": "http://x/stream",
            "tags": "jazz,smooth",
        },
        {"name": "No id"},
    ]
    src = RadioBrowserSource(http_get_json=lambda url: data)
    out = src.fetch(W.Seeds(tags=["jazz"]), 5)
    assert [c.track_id for c in out] == ["radio:u1"]
    assert (
        out[0].kind == "radio"
        and "jazz" in out[0].tags
        and out[0].url == "http://x/stream"
    )


def test_candidate_from_song():
    song = SimpleNamespace(
        track_id="youtube:abc",
        title="T",
        artist="A feat. B",
        tags="rock,music",
        kind="music",
        duration_ms=1000,
        artist_norm="a",
    )
    c = Candidate.from_song(song)
    assert (
        c.source == "youtube" and c.artist_norm == "a" and c.tags == ("rock", "music")
    )


# ---------------- Контракт волны по свойствам (общий образец contracts/wave_events.sample.json) ----------------


def _contract_profile():
    import json
    import pathlib

    sample = json.loads(
        (
            pathlib.Path(__file__).resolve().parents[1]
            / "contracts"
            / "wave_events.sample.json"
        ).read_text(encoding="utf-8")
    )
    rows = [(r[0], r[1], r[2], r[3], r[4]) for r in sample["rows"]]
    return TasteProfile.from_rows(rows, now=sample["now"]), sample["now"]


def test_wave_contract_bans():
    profile, now = _contract_profile()
    assert profile.is_banned("wave:c1", norm_artist("Gamma"), now=now)
    assert profile.is_banned("wave:other", norm_artist("BadGuy"), now=now)
    assert not profile.is_banned("wave:a1", norm_artist("Alpha"), now=now)
    # снятие дизлайка снимает бан трека (порог исполнителя не достигнут)
    profile.apply("wave:c1", "Gamma", "", "undislike", ts=now)
    assert not profile.is_banned("wave:c1", norm_artist("Gamma"), now=now)


def test_wave_contract_artist_weights_exact():
    profile, now = _contract_profile()

    def decay(days):
        return 0.5 ** (days / W.HALF_LIFE_DAYS)

    expected_alpha = W.ACTION_WEIGHT["like"] * (decay(1) + decay(2) + decay(3))
    assert profile.artists[norm_artist("Alpha")] == pytest.approx(expected_alpha)
    assert profile.artists[norm_artist("Beta")] == pytest.approx(
        W.ACTION_WEIGHT["complete"] * decay(1)
    )
    assert profile.artists[norm_artist("Skipper")] == pytest.approx(
        W.ACTION_WEIGHT["skip"] * decay(1)
    )


def test_wave_contract_seeds_and_tags():
    profile, _now = _contract_profile()
    seeds = profile.seeds()
    assert seeds.artists[0] == norm_artist("Alpha")
    assert "rock" in profile.tags
    assert "jazz" not in profile.tags  # один трек - finalize_tags опускает тег
    assert set(seeds.track_ids) == {"wave:a1", "wave:a2", "wave:a3"}


def test_wave_contract_empty_profile():
    profile = TasteProfile(now=1_800_000_000.0)
    seeds = profile.seeds()
    assert seeds.artists == [] and seeds.tags == [] and seeds.track_ids == []
