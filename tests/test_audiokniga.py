"""Аудиокниги: парсинг листинга/страницы книги/плейлиста и прогресс."""

import main

LISTING_HTML = """
<div id='dle-content'><div class="short-item">
  <a class="short-img img-fit" href="https://audiokniga-online.ru/popadancy/2334-hozjain-stuzhi-tom-5.html">
    <img data-src="/uploads/posts/2026-12/1797519354_10.jpg">
    <div class="short-label">Попаданцы, Фантастика</div></a>
  <div class="short-desc">
    <a class="short-title fx-1" href="https://audiokniga-online.ru/popadancy/2334-hozjain-stuzhi-tom-5.html">Хозяин Стужи. Том 5</a>
    <div class="short-meta">
      <div class="short-meta-item"><span class="fa fa-clock-o"></span>07:55:53</div>
      <div class="short-meta-item"><span class="fa fa-pencil"></span><a href="https://audiokniga-online.ru/xfsearch/avtor/%D0%9C/">Максим Петров</a></div>
      <div class="short-meta-item"><span class="fa fa-microphone"></span><a href="https://audiokniga-online.ru/xfsearch/ispolnitel/%D0%94/">Денис Офицеров</a></div>
    </div>
  </div>
</div>
<div class="short-item">
  <a class="short-title fx-1" href="https://audiokniga-online.ru/fjentezi/9-drugaya.html">Другая книга</a>
  <div class="short-meta-item"><span class="fa fa-clock-o"></span>02:03:04</div>
</div>
"""

BOOK_PAGE_HTML = """
<img data-src="/uploads/posts/sidebar-popular.jpg">
<h1 class="short-title">Убивать, чтобы жить. Текст заголовка</h1>
<div class="fimg"><img data-src="/uploads/posts/x.jpg"></div>
<div class="finfo">
  <div><span>Жанр:</span> <a href="/fjentezi/">Фэнтези</a></div>
  <div><span>Время:</span> 25:14:10</div>
  <div><span>Автор:</span> <a href="/a1/">Борис Винокуров</a></div>
  <div><span>Читает:</span> <a href="/narr/">Игорь Князев</a></div>
  <div><span>Цикл:</span> <a href="/c1/">Убивать, чтобы жить</a></div>
</div>
<script>var player = new Playerjs({file:"/f/audiobooks123/Bor/playlist.txt.php", poster:""});</script>
"""


def test_parse_ak_listing_extracts_books():
    songs = main.parse_ak_listing(LISTING_HTML)
    assert len(songs) == 2
    first = songs[0]
    assert first.title == "Хозяин Стужи. Том 5"
    assert first.artists == "Максим Петров"
    assert first.album == "Денис Офицеров"
    assert first.duration == "07:55:53"
    assert first.video_id.startswith("akbook:https://audiokniga-online.ru/popadancy/")
    assert first.source == "audiokniga"
    assert (
        first.thumbnail
        == "https://audiokniga-online.ru/uploads/posts/2026-12/1797519354_10.jpg"
    )
    assert songs[1].title == "Другая книга"
    assert songs[1].thumbnail is None


def test_parse_ak_listing_empty_and_limit():
    assert main.parse_ak_listing("") == []
    assert len(main.parse_ak_listing(LISTING_HTML, limit=1)) == 1


def test_parse_ak_book_page_fields():
    meta = main.parse_ak_book_page(BOOK_PAGE_HTML)
    assert meta is not None
    assert meta["title"].startswith("Убивать, чтобы жить")
    assert meta["playlist_url"] == (
        "https://audiokniga-online.ru/f/audiobooks123/Bor/playlist.txt.php"
    )
    assert meta["author"] == "Борис Винокуров"
    assert meta["narrator"] == "Игорь Князев"
    assert meta["duration"] == "25:14:10"
    assert meta["genres"] == "Фэнтези"
    assert meta["series"] == "Убивать, чтобы жить"
    assert meta["cover"] == "https://audiokniga-online.ru/uploads/posts/x.jpg"


def test_parse_ak_book_page_without_player_is_none():
    assert main.parse_ak_book_page("<html><h1>Нет плеера</h1></html>") is None
    assert main.parse_ak_book_page("") is None


def test_parse_ak_playlist_json_and_garbage():
    text = '[{"title":"Глава 1","file":"https://ak/f/1.mp3"},{"file":"/f/2.mp3"},{"title":"NoFile"}]'
    out = main.parse_ak_playlist(text)
    assert [c["title"] for c in out] == ["Глава 1", "Глава 2"]
    assert out[0]["file"] == "https://ak/f/1.mp3"
    assert out[1]["file"] == "https://audiokniga-online.ru/f/2.mp3"
    assert main.parse_ak_playlist("not json") == []
    assert main.parse_ak_playlist("{}") == []


def test_ak_book_chapters_builds_songs(monkeypatch):
    pages = {
        "https://audiokniga-online.ru/book.html": BOOK_PAGE_HTML,
        "https://audiokniga-online.ru/f/audiobooks123/Bor/playlist.txt.php": (
            '[{"title":"Глава 1","file":"https://ak/f/1.mp3"},'
            '{"title":"Глава 2","file":"https://ak/f/2.mp3"}]'
        ),
    }
    monkeypatch.setattr(main, "ak_fetch_text", lambda url: pages[url])
    meta, songs = main.ak_book_chapters("https://audiokniga-online.ru/book.html")
    assert meta["author"] == "Борис Винокуров"
    assert [s.title for s in songs] == ["Глава 1", "Глава 2"]
    assert all(s.source == "audiokniga" for s in songs)
    assert songs[0].video_id == "https://ak/f/1.mp3"
    assert songs[0].source_url == "https://ak/f/1.mp3"
    assert songs[0].album == meta["title"]


def test_ak_listing_songs_via_fetch(monkeypatch):
    monkeypatch.setattr(main, "ak_fetch_text", lambda url: LISTING_HTML)
    songs = main.ak_listing_songs("https://audiokniga-online.ru/fjentezi/")
    assert len(songs) == 2


def test_ak_progress_roundtrip_and_cap():
    assert main.parse_ak_progress("") == {}
    assert main.parse_ak_progress("{bad") == {}
    assert main.parse_ak_progress("[1,2]") == {}
    prog = main.ak_progress_update({}, "book1", 2, 12345, ts=777, title="Книга")
    assert prog == {"book1": [2, 12345, 777, "Книга"]}
    prog = main.ak_progress_update(prog, "book1", 3, 999, ts=888)
    assert prog["book1"][:3] == [3, 999, 888]
    # легаси-формат из двух элементов нормализуется
    legacy = main.parse_ak_progress('{"b": [1, 2000]}')
    assert legacy == {"b": [1, 2000, 0, ""]}
    big = {f"b{i}": [0, 0, i, ""] for i in range(25)}
    capped = main.ak_progress_update(big, "new", 0, 1, cap=20)
    assert len(capped) == 20
    assert "new" in capped


def test_merge_ak_progress_lww_by_ts():
    local = {"b1": [1, 1000, 1000, "К"], "b2": [0, 300, 3000, "Д"]}
    remote = {"b1": [2, 5000, 2000, "К"], "b3": [4, 100, 500, "Т"]}
    merged = main.merge_ak_progress(local, remote)
    assert merged["b1"] == [2, 5000, 2000, "К"]  # remote свежее
    assert merged["b2"] == [0, 300, 3000, "Д"]  # только локальная
    assert merged["b3"][0] == 4  # только удалённая
    # равная метка — выигрывает большая позиция
    tie = main.merge_ak_progress({"b": [0, 9000, 100, ""]}, {"b": [0, 1000, 100, ""]})
    assert tie["b"][1] == 9000


def test_sync_library_once_merges_books(tmp_path):
    import json as _json

    folder = tmp_path
    (folder / main.SYNC_FILE_NAME).write_text(
        _json.dumps(
            {"version": 1, "likes": {}, "books": {"book1": [2, 5000, 2000, "Книга"]}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    events = main.EventLog(folder / "events.db")
    result = main.sync_library_once(
        events,
        sync_dir=folder,
        ak_progress={
            "book1": [1, 1000, 1000, "Книга"],
            "book2": [0, 300, 3000, "Другая"],
        },
    )
    assert result["ok"]
    assert result["books"]["book1"] == [2, 5000, 2000, "Книга"]
    assert result["books"]["book2"][:2] == [0, 300]
    on_disk = _json.loads((folder / main.SYNC_FILE_NAME).read_text(encoding="utf-8"))
    assert on_disk["books"]["book1"][1] == 5000
    assert on_disk["books"]["book2"][1] == 300


def test_ak_sections_cover_genres_and_collections():
    urls = {u for _t, u in main.AK_SECTIONS}
    assert "/fjentezi/" in urls
    assert "/podborki/stalker/" in urls
    assert len(main.AK_SECTIONS) == len(main.AK_GENRES) + len(main.AK_COLLECTIONS)


def test_ak_search_songs_merges_author_and_fulltext(monkeypatch):
    pages = {}

    def fake_fetch(url):
        if "xfsearch/avtor" in url:
            return LISTING_HTML
        if "story=" in url:
            # дубликат первой книги + новая (с другим URL)
            return LISTING_HTML.replace("Другая книга", "Третья книга").replace(
                "9-drugaya", "9-tretya"
            )
        raise AssertionError(url)

    monkeypatch.setattr(main, "ak_fetch_text", fake_fetch)
    songs = main.ak_search_songs("Максим Петров")
    titles = [s.title for s in songs]
    assert titles[0] == "Хозяин Стужи. Том 5"  # авторское поле первым
    assert "Другая книга" in titles
    assert "Третья книга" in titles
    assert len(titles) == len(set(titles))  # дедуп по URL книги


def test_ak_search_songs_tolerates_first_source_error(monkeypatch):
    def fake_fetch(url):
        if "xfsearch/avtor" in url:
            raise RuntimeError("404")
        return LISTING_HTML

    monkeypatch.setattr(main, "ak_fetch_text", fake_fetch)
    songs = main.ak_search_songs("Петров")
    assert songs and songs[0].title == "Хозяин Стужи. Том 5"


def test_ak_search_songs_empty_query():
    assert main.ak_search_songs("   ") == []
    assert main.ak_search_songs("") == []
