"""Карточки для шаринга картинкой: рендер PNG, payload'и, маршруты меню."""

from io import BytesIO

from PIL import Image

import main


def _png_bytes(size=(200, 200), color=(200, 40, 90)):
    out = BytesIO()
    Image.new("RGB", size, color).save(out, format="PNG")
    return out.getvalue()


def _song():
    return main.Song(
        video_id="abc123",
        title="A Great Song Title That Is Quite Long Indeed Yes",
        artists="Artist One, Artist Two",
        album="The Album",
        duration="3:45",
        thumbnail="https://example.invalid/cover.jpg",
        source="youtube",
    )


def test_share_card_renders_with_cover_bytes(tmp_path):
    payload = main.share_card_payload(_song(), "song")
    payload["cover"] = _png_bytes()
    out = main.build_share_card(payload, tmp_path / "card.png")
    assert out.exists()
    with Image.open(out) as img:
        assert img.size == main.SHARE_CARD_SIZE == (1200, 630)
        assert img.mode == "RGB"
        colors = img.getcolors(maxcolors=1000000) or []
        assert len(colors) > 20
        # розовая обложка слева попала в кадр
        assert img.getpixel((200, 300)) == (200, 40, 90)


def test_share_card_without_cover_uses_placeholder(tmp_path):
    payload = main.share_card_payload(_song(), "album")
    assert payload["kind"] == "album"
    assert payload["title"] == "The Album"
    out = main.build_share_card({**payload, "cover": None}, tmp_path / "a.png")
    with Image.open(out) as img:
        assert img.size == (1200, 630)
        colors = img.getcolors(maxcolors=1000000) or []
        assert len(colors) > 20


def test_share_card_bad_cover_falls_back(tmp_path):
    payload = {
        "kind": "artist",
        "title": "Solo Artist",
        "subtitle": "Артист",
        "lines": ["Прослушиваний: 5"],
        "cover": "https://example.invalid/gone.jpg",
    }
    out = main.build_share_card(payload, tmp_path / "b.png")
    assert out.exists()
    with Image.open(out) as img:
        assert img.size == (1200, 630)


def test_share_card_long_text_clipped(tmp_path):
    payload = {
        "kind": "song",
        "title": "Слово" * 80,
        "subtitle": "Очень длинный подзаголовок " * 10,
        "lines": ["Длинная строка " * 30, "Ещё одна", "Третья", "Четвёртая лишняя"],
        "cover": _png_bytes((50, 50)),
    }
    out = main.build_share_card(payload, tmp_path / "c.png")
    with Image.open(out) as img:
        assert img.size == (1200, 630)


def test_share_payload_song_links_and_lines():
    payload = main.share_card_payload(_song(), "song")
    assert payload["title"].startswith("A Great Song")
    assert payload["subtitle"] == "Artist One, Artist Two"
    assert "Альбом: The Album" in payload["lines"]
    assert "https://music.youtube.com/watch?v=abc123" in payload["lines"]
    assert payload["cover"]


def test_share_payload_artist_from_song():
    payload = main.share_card_payload(_song(), "artist")
    assert payload["title"] == "Artist One"
    assert payload["kind"] == "artist"


def test_share_payload_from_pick():
    payload = main.share_card_payload_from_pick(
        {
            "id": "PL123",
            "title": "Morning Mix",
            "byline": "YouTube Music",
            "source": "youtube",
            "thumbnail": "https://example.invalid/t.jpg",
        }
    )
    assert payload["kind"] == "playlist"
    assert payload["title"] == "Morning Mix"
    assert "https://music.youtube.com/playlist?list=PL123" in payload["lines"]
    assert payload["cover"]


def test_share_payload_artist_stats():
    import datetime

    payload = main.share_card_payload_artist_stats(
        "Artist One",
        {
            "artist": "Artist One",
            "plays": 42,
            "total_ms": 3600000,
            "first_at": datetime.datetime(2025, 5, 4, 12, 0),
            "top_track": ("Fav", 9, 2000000),
        },
    )
    assert payload["kind"] == "artist"
    assert any("42" in line for line in payload["lines"])
    assert any("Fav" in line for line in payload["lines"])


def test_share_card_default_name_sanitizes():
    name = main.share_card_default_name("song", 'Bad<>:"/Title')
    assert "<" not in name and "/" not in name and name.endswith(".png")
    assert main.share_card_default_name("weird", "").endswith("карточка.png")


def test_share_worker_writes_file(tmp_path):
    payload = {
        "kind": "song",
        "title": "Worker Song",
        "subtitle": "Artist",
        "lines": [],
        "cover": None,
    }
    out_path = tmp_path / "w.png"
    results = []
    worker = main.ShareCardWorker(payload, str(out_path))
    worker.finished.connect(results.append)
    worker.run()
    assert results == [(str(out_path), "")]
    assert out_path.exists()


def test_row_action_share_routes_to_save(monkeypatch):
    """_on_row_action share_* зовёт _save_share_card с нужным payload'ем."""
    from PyQt6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    calls = []

    w = main.MusicWidget.__new__(main.MusicWidget)
    w._save_share_card = calls.append
    song = _song()
    main.MusicWidget._on_row_action(w, song, "share_album")
    main.MusicWidget._on_row_action(w, song, "share_artist")
    main.MusicWidget._on_row_action(w, song, "share_song")
    assert [c["kind"] for c in calls] == ["album", "artist", "song"]
    assert calls[0]["title"] == "The Album"
    assert calls[1]["title"] == "Artist One"


def test_artist_dialog_has_share_payload(qapp):
    dialog = main.ArtistStatsDialog(
        {
            "artist": "Artist One",
            "plays": 3,
            "total_ms": 180000,
            "first_at": None,
            "top_track": ("Fav", 2, 120000),
            "tracks": [("Fav", 2, 120000)],
            "unique_tracks": 1,
        }
    )
    assert dialog.btn_share.text().startswith("Поделиться")
    assert dialog._share_payload["kind"] == "artist"
    assert dialog._share_payload["title"] == "Artist One"
    dialog.close()


def test_menus_reference_share_actions():
    source = open(main.__file__, encoding="utf-8").read()
    assert 'menu.addMenu("Поделиться картинкой")' in source
    assert '"share_album"' in source or "'share_album'" in source
    assert "Поделиться картинкой…" in source
    assert "share_card_payload_from_pick" in source
