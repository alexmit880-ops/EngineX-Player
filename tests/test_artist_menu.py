"""Пункт меню строки «Автор: …»: выбор артиста и воркер его треков."""

from types import SimpleNamespace

from PyQt6.QtCore import QCoreApplication

import main
from main import (
    _ArtistTracksWorker,
    _RutubeArtistWorker,
    first_artist_name,
    pick_artist_match,
)

if QCoreApplication.instance() is None:
    _APP = QCoreApplication([])


class FakeService:
    def __init__(self, artists=None, tracks=None, exc=None):
        self._artists = artists or []
        self._tracks = tracks or []
        self._exc = exc
        self.used_id = None

    def search_artists(self, query, limit=8):
        if self._exc is not None:
            raise self._exc
        return self._artists

    def get_artist_seed_tracks(self, channel_id, limit=20):
        self.used_id = channel_id
        return self._tracks


def test_first_artist_name_splits_and_falls_back():
    assert first_artist_name(SimpleNamespace(artists="A, B", artist="A")) == "A"
    assert first_artist_name(SimpleNamespace(artists="", artist="Solo")) == "Solo"
    assert first_artist_name(SimpleNamespace(artists="  ", artist="")) == ""
    assert first_artist_name(SimpleNamespace(artists="One", artist="One")) == "One"


def test_pick_artist_match_prefers_exact():
    artists = [
        {"name": "Other", "browse_id": "UC1"},
        {"name": "target", "browse_id": "UC2"},
    ]
    assert pick_artist_match(artists, "Target")["browse_id"] == "UC2"


def test_pick_artist_match_fallback_and_skips():
    artists = [
        {"name": "NoId"},
        {"name": "First", "browse_id": "UC9"},
        {"name": "Second", "browse_id": "UC8"},
    ]
    assert pick_artist_match(artists, "Missing")["browse_id"] == "UC9"
    assert pick_artist_match([], "X") is None
    assert pick_artist_match(None, "X") is None


def _run_worker(service, name):
    out = []
    worker = _ArtistTracksWorker(service, name)
    worker.finished.connect(out.append)
    worker.run()
    return out


def test_artist_worker_exact_match_loads_tracks():
    svc = FakeService(
        artists=[
            {"name": "Other", "browse_id": "UC1"},
            {"name": "Target", "browse_id": "UC2"},
        ],
        tracks=["t1", "t2"],
    )
    assert _run_worker(svc, "target") == [("target", ["t1", "t2"])]
    assert svc.used_id == "UC2"


def test_artist_worker_no_match_empty():
    svc = FakeService(artists=[])
    assert _run_worker(svc, "Ghost") == [("Ghost", [])]
    assert svc.used_id is None


def test_artist_worker_exception_passes_through():
    svc = FakeService(exc=RuntimeError("boom"))
    out = _run_worker(svc, "X")
    assert out[0][0] == "X"
    assert isinstance(out[0][1], RuntimeError)


def test_row_menu_has_artist_action():
    # Слой меню: действие «artist» зарегистрировано в SongRow._show_actions
    # (проверка источника — тест не открываетexec-меню).
    assert (
        'menu.addAction(f"Автор: {artist_name}")'
        in open(main.__file__, encoding="utf-8").read()
    )


def test_song_author_sub_sources():
    yt = SimpleNamespace(source="youtube", artists="A, B", artist="A", author_id="")
    assert main.song_author_sub(yt) == {
        "source": "youtube",
        "name": "A",
        "id": "",
    }
    ru = SimpleNamespace(source="rutube", artists="Chan", artist="Chan", author_id="42")
    assert main.song_author_sub(ru) == {
        "source": "rutube",
        "name": "Chan",
        "id": "42",
    }
    none = SimpleNamespace(source="youtube", artists="", artist="", author_id="")
    assert main.song_author_sub(none) is None


def test_toggle_subscription_add_remove():
    sub = {"source": "youtube", "name": "A", "id": ""}
    subs, added = main.toggle_author_subscription([], sub)
    assert added and len(subs) == 1
    subs, added = main.toggle_author_subscription(
        subs, {"source": "youtube", "name": "a", "id": ""}
    )
    assert not added and subs == []


def test_toggle_rutube_matches_by_id_then_name():
    subs = [{"source": "rutube", "name": "Old", "id": "42"}]
    out, added = main.toggle_author_subscription(
        subs, {"source": "rutube", "name": "New", "id": "42"}
    )
    assert not added and out == []
    out, added = main.toggle_author_subscription(
        subs, {"source": "rutube", "name": "old", "id": ""}
    )
    assert not added and out == []
    out, added = main.toggle_author_subscription(
        subs, {"source": "youtube", "name": "Old", "id": ""}
    )
    assert added and len(out) == 2


def test_parse_author_subscriptions_roundtrip_and_garbage():
    import json as _json

    subs = [{"source": "rutube", "name": "C", "id": "1"}]
    assert main.parse_author_subscriptions(_json.dumps(subs)) == subs
    assert main.parse_author_subscriptions("{broken") == []
    assert main.parse_author_subscriptions("") == []
    assert main.parse_author_subscriptions('{"a": 1}') == []
    assert main.parse_author_subscriptions('[{"x": 1}, {"name": "N"}]') == [
        {"name": "N"}
    ]


def test_interleave_author_tracks_round_robin():
    assert main.interleave_author_tracks([[1, 2], [3], [4, 5, 6]]) == [
        1,
        3,
        4,
        2,
        5,
        6,
    ]
    assert main.interleave_author_tracks([[], []]) == []


def test_subscriptions_worker_mixes_sources(monkeypatch):
    svc = FakeService(
        artists=[{"name": "target", "browse_id": "UC2"}],
        tracks=["y1", "y2"],
    )
    monkeypatch.setattr(main, "rutube_author_songs", lambda sid, limit=8: ["r1"])
    subs = [
        {"source": "youtube", "name": "Target", "id": ""},
        {"source": "rutube", "name": "Chan", "id": "42"},
    ]
    out = []
    worker = main._SubscriptionsWorker(svc, subs)
    worker.finished.connect(out.append)
    worker.run()
    assert out == [(["y1", "r1", "y2"], 2)]
    assert svc.used_id == "UC2"


class _FakeList:
    def __init__(self, songs):
        self._songs = list(songs)

    def songs(self):
        return list(self._songs)

    def clear(self):
        self._songs = []

    def add_song(self, s):
        self._songs.append(s)


class _FakeLabel:
    def __init__(self, t):
        self._t = t

    def text(self):
        return self._t

    def setText(self, t):
        self._t = t


def test_results_back_stack_push_pop():
    fake = SimpleNamespace(
        list_results=_FakeList(["a", "b"]), lbl_results=_FakeLabel("Поиск")
    )
    fake._set_results_filter = lambda kind: None
    main.MusicWidget._push_results_back(fake)
    fake.list_results.clear()
    fake.list_results.add_song("c")
    fake.lbl_results.setText("Автор")
    assert main.MusicWidget._pop_results_back(fake) is True
    assert fake.list_results.songs() == ["a", "b"]
    assert fake.lbl_results.text() == "Поиск"
    assert main.MusicWidget._pop_results_back(fake) is False
    # пустой список не пушится
    fake.list_results.clear()
    main.MusicWidget._push_results_back(fake)
    assert main.MusicWidget._pop_results_back(fake) is False


class _FakeResp:
    def __init__(self, payload):
        self._p = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._p


class _FakeSession:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def get(self, url, **kw):
        self.calls.append((url, kw))
        return _FakeResp(self.payload)


def test_parse_rutube_results_carries_author_id():
    data = {
        "results": [
            {
                "id": "v1",
                "title": "T",
                "duration": 5,
                "author": {"id": 777, "name": "Chan"},
            }
        ]
    }
    songs = main.parse_rutube_results(data)
    assert songs[0].author_id == "777"
    assert songs[0].artists == "Chan"


def test_rutube_author_songs_uses_person_endpoint(monkeypatch):
    payload = {
        "results": [
            {
                "id": "v2",
                "title": "T2",
                "duration": 7,
                "author": {"id": 777, "name": "Chan"},
            }
        ]
    }
    sess = _FakeSession(payload)
    monkeypatch.setattr(main, "http_session", lambda: sess)
    songs = main.rutube_author_songs("777", limit=5)
    assert sess.calls[0][0].endswith("/api/video/person/777/")
    assert songs[0].video_id == "v2"
    assert songs[0].author_id == "777"


def test_filter_songs_by_author_name():
    songs = [
        SimpleNamespace(artists="Other"),
        SimpleNamespace(artists="chan"),
        SimpleNamespace(artists="Chan "),
    ]
    exact = main.filter_songs_by_author_name(songs, "Chan")
    assert [s.artists for s in exact] == ["chan", "Chan "]
    assert main.filter_songs_by_author_name(songs, "Nobody") == songs


def test_rutube_worker_by_id(monkeypatch):
    seen = {}

    def fake_author(aid, limit=30):
        seen["aid"] = aid
        return ["s1"]

    monkeypatch.setattr(main, "rutube_author_songs", fake_author)
    out = []
    worker = _RutubeArtistWorker("42", "Chan")
    worker.finished.connect(out.append)
    worker.run()
    assert out == [("Chan", ["s1"])]
    assert seen["aid"] == "42"


def test_rutube_worker_by_name_filters(monkeypatch):
    monkeypatch.setattr(
        main,
        "rutube_search",
        lambda q, limit=15: [
            SimpleNamespace(artists="Other"),
            SimpleNamespace(artists="Chan"),
        ],
    )
    out = []
    worker = _RutubeArtistWorker("", "Chan")
    worker.finished.connect(out.append)
    worker.run()
    assert out[0][0] == "Chan"
    assert [s.artists for s in out[0][1]] == ["Chan"]
