"""Пункт меню строки «Автор: …»: выбор артиста и воркер его треков."""

from types import SimpleNamespace

from PyQt6.QtCore import QCoreApplication

import main
from main import _ArtistTracksWorker, first_artist_name, pick_artist_match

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
