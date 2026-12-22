"""Приёмочные проверки источников текста: KRC (KuGou), lrc.red, порядок фолбэков."""

import base64
import zlib
from urllib.parse import parse_qs, urlparse

import main

KRC_KEY = bytes([64, 71, 97, 119, 94, 50, 116, 71, 81, 54, 49, 45, 206, 210, 110, 105])


def _krc_blob(text: str) -> str:
    body = bytearray(zlib.compress(text.encode("utf-8")))
    for i in range(len(body)):
        body[i] ^= KRC_KEY[i % 16]
    return base64.b64encode(b"krc1" + bytes(body)).decode("ascii")


def test_krc_roundtrip_and_parse_words():
    krc = (
        "[ti:Song]\n"
        "[ar:Artist]\n"
        "[language:eyJ9]\n"
        "[1000,2500]<0,500,0>Привет<500,500,0> <1000,500,0>мир<1500,500,0>!"
        "<2000,500,0> <2500,500,0>Да\n"
        "[4000,1200]<0,600,0>Вторая<600,600,0> строка\n"
    )
    text = main.krc_decrypt(_krc_blob(krc))
    assert "[ti:Song]" in text
    lines, words = main.parse_krc(text)
    assert [text for _, text in lines] == ["Привет мир! Да", "Вторая строка"]
    assert lines[0][0] == 1.0 and lines[1][0] == 4.0
    first = words[0]
    assert [w[2] for w in first] == ["Привет", " ", "мир", "!", " ", "Да"]
    assert first[0] == (1.0, 1.5, "Привет")
    assert first[2] == (2.0, 2.5, "мир")
    assert first[-1] == (3.5, 4.0, "Да")
    assert words[1][-1][2] == " строка"
    assert words[1][-1][1] == 5.2


def test_krc_plain_base64_and_metadata_only():
    # contenttype=2: base64 обычного LRC, без KRC-шапки
    plain_lrc = "[00:01.00]Обычная строка\n"
    blob = base64.b64encode(plain_lrc.encode("utf-8")).decode("ascii")
    assert main.krc_decrypt(blob) == plain_lrc
    assert main.parse_krc("[ti:Only meta]\n[ar:Nobody]\n") == ([], [])


def test_parse_lrcred_lrc_words_and_trailing_end():
    lrc = (
        "[ti:Creep]\n"
        "[00:19.76]<00:19.76>When <00:20.11>you were <00:20.33>here <00:20.61>before <00:21.90>\n"
        "[00:24.59]<00:24.59>Couldn't <00:25.03>look <00:25.36>you <00:25.59>in "
        "<00:25.70>the <00:25.81>eye <00:26.90>\n"
        "[00:29.86]Plain line\n"
    )
    lines, words = main.parse_lrcred_lrc(lrc)
    assert [text for _, text in lines] == [
        "When you were here before",
        "Couldn't look you in the eye",
        "Plain line",
    ]
    assert lines[0][0] == 19.76 and lines[2][0] == 29.86
    first = words[0]
    assert [w[2] for w in first] == ["When ", "you were ", "here ", "before "]
    assert first[0] == (19.76, 20.11, "When ")
    assert first[-1] == (20.61, 21.90, "before ")
    second = words[1]
    assert second[-1] == (25.81, 26.90, "eye ")
    assert words[2] == []
    # строка без закрывающего тега заканчивается на начале следующей
    lines2, words2 = main.parse_lrcred_lrc(
        "[00:01.00]<00:01.00>Раз два\n[00:03.00]Три\n"
    )
    assert words2[0][-1][1] == 3.0


def test_lrcred_accepts_only_matching_hit_and_returns_words():
    requests_seen = []

    def fake_json(url):
        requests_seen.append(url)
        q = parse_qs(urlparse(url).query).get("q", [""])[0]
        if "Song" not in q:
            return {"hits": []}
        return {
            "hits": [
                {"title": "Song", "artist": "Other", "isrc": "BAD1", "duration": 182},
                {
                    "title": "Song",
                    "artist": "The Artist",
                    "isrc": "TOO_LONG",
                    "duration": 250,
                },
                {
                    "title": "Song",
                    "artist": "The Artist",
                    "isrc": "GOOD",
                    "duration": 180,
                },
            ]
        }

    def fake_text(url):
        requests_seen.append(url)
        assert url == "https://lrc.red/s/GOOD.lrc"
        return "[00:01.00]<00:01.00>Hello <00:01.50>world <00:02.00>\n"

    res = main.lookup_lrcred(
        "The Artist", "Song", 182, get_json=fake_json, get_text=fake_text
    )
    assert res.source == "lrc.red"
    assert res.lines == [(1.0, "Hello world")]
    assert res.words and res.words[0][0] == (1.0, 1.5, "Hello ")
    assert any("Song" in u for u in requests_seen)

    # нет подходящего по длительности/исполнителю - пусто
    bad = main.lookup_lrcred(
        "The Artist",
        "Song",
        182,
        get_json=lambda _u: {
            "hits": [
                {"title": "Song", "artist": "The Artist", "isrc": "X", "duration": 300}
            ]
        },
        get_text=lambda _u: (_ for _ in ()).throw(AssertionError("не должен качать")),
    )
    assert not bad.lines and not bad.words

    def boom(_u):
        raise RuntimeError("net")

    empty = main.lookup_lrcred("The Artist", "Song", 182, get_json=boom, get_text=boom)
    assert not empty.lines and not empty.words
    assert not main.lookup_lrcred("", "Song", 182).lines


def test_kugou_matches_candidate_downloads_and_decrypts():
    seen = []
    krc = "[500,2000]<0,500,0>Hello<500,500,0> <1000,500,0>world\n"

    def fake_json(url):
        seen.append(url)
        if "lyrics.kugou.com/search" in url:
            return {
                "candidates": [
                    {
                        "id": "1",
                        "accesskey": "K1",
                        "song": "Other",
                        "singer": "X",
                        "duration": 182000,
                    },
                    {
                        "id": "2",
                        "accesskey": "K2",
                        "song": "Song",
                        "singer": "The Artist",
                        "duration": 182000,
                    },
                ]
            }
        if "lyrics.kugou.com/download" in url:
            return {"content": _krc_blob(krc), "contenttype": 0}
        raise AssertionError(url)

    res = main.lookup_kugou("The Artist", "Song", 182, get_json=fake_json)
    assert res.source == "kugou"
    assert res.lines == [(0.5, "Hello world")]
    assert res.words and res.words[0][0] == (0.5, 1.0, "Hello")
    assert any("id=2" in u and "accesskey=K2" in u for u in seen)

    # длительность далеко - кандидат отклоняется, скачивания нет
    calls = []

    def mismatch(url):
        calls.append(url)
        return {
            "candidates": [
                {
                    "id": "9",
                    "accesskey": "K9",
                    "song": "Song",
                    "singer": "The Artist",
                    "duration": 300000,
                }
            ]
        }

    bad = main.lookup_kugou("The Artist", "Song", 182, get_json=mismatch)
    assert not bad.lines and len(calls) == 1

    def boom(_u):
        raise RuntimeError("net")

    assert not main.lookup_kugou("The Artist", "Song", 182, get_json=boom).lines


def test_collect_lyrics_prefers_word_sync_over_line_sync():
    lrclib_calls = []
    lrcred_calls = []
    kugou_calls = []

    def lrclib(artist, title, duration):
        lrclib_calls.append(title)
        return [(1.0, "line sync")]

    def lrcred(artist, title, duration):
        lrcred_calls.append(title)
        return main.LyricResult(
            lines=[(1.0, "word sync")],
            words=[[(1.0, 1.5, "word "), (1.5, 2.0, "sync")]],
            source="lrc.red",
        )

    def kugou(artist, title, duration):
        kugou_calls.append(title)
        return main.LyricResult()

    got = main.collect_lyrics(
        "A",
        "T",
        100,
        lrclib_lookup=lrclib,
        lrcred_lookup=lrcred,
        kugou_lookup=kugou,
        plain_lookup=lambda *a: "",
    )
    assert got.source == "lrc.red"
    assert got.words and got.lines == [(1.0, "word sync")]
    assert lrclib_calls == ["T"] and lrcred_calls == ["T"] and not kugou_calls


def test_collect_lyrics_kugou_after_lrcred_and_keeps_lrclib_lines():
    word = main.LyricResult(
        lines=[(2.0, "kugou line")],
        words=[[(2.0, 2.5, "kugou"), (2.5, 3.0, " line")]],
        source="kugou",
    )
    lrclib = lambda *a: [(1.0, "lrclib line")]
    no = main.LyricResult()
    kugou_called = []

    def kugou(artist, title, duration):
        kugou_called.append(1)
        return word

    got = main.collect_lyrics(
        "A",
        "T",
        100,
        lrclib_lookup=lrclib,
        lrcred_lookup=lambda *a: no,
        kugou_lookup=kugou,
        plain_lookup=lambda *a: "",
    )
    assert got.source == "kugou" and got.words and kugou_called == [1]

    # оба запасных источника дали только строчную синхронизацию - остаётся LRCLIB
    line_only = main.LyricResult(lines=[(1.0, "other line")], source="kugou")
    got2 = main.collect_lyrics(
        "A",
        "T",
        100,
        lrclib_lookup=lrclib,
        lrcred_lookup=lambda *a: main.LyricResult(lines=[(1.0, "x")], source="lrc.red"),
        kugou_lookup=lambda *a: line_only,
        plain_lookup=lambda *a: "",
    )
    assert got2.source == "lrclib" and got2.lines == [(1.0, "lrclib line")]


def test_collect_lyrics_plain_fallback_and_empty():
    empty = main.LyricResult()
    got = main.collect_lyrics(
        "A",
        "T",
        100,
        allow_plain=True,
        lrclib_lookup=lambda *a: [],
        lrcred_lookup=lambda *a: empty,
        kugou_lookup=lambda *a: empty,
        plain_lookup=lambda artist, title, duration: "plain text",
    )
    assert got.lines == [] and got.plain == "plain text"

    got2 = main.collect_lyrics(
        "A",
        "T",
        100,
        allow_plain=False,
        lrclib_lookup=lambda *a: [],
        lrcred_lookup=lambda *a: empty,
        kugou_lookup=lambda *a: empty,
        plain_lookup=lambda *a: (_ for _ in ()).throw(AssertionError("не должен")),
    )
    assert not got2.lines and not got2.plain and not got2.words


def test_collect_lyrics_words_only_ignores_line_sync():
    """Апгрейд уже показанного строчного текста не откатывает его на другой строчный."""
    word = main.LyricResult(
        lines=[(5.0, "word line")],
        words=[[(5.0, 5.5, "word "), (5.5, 6.0, "line")]],
        source="kugou",
    )
    line_only = main.LyricResult(lines=[(1.0, "line only")], source="lrc.red")
    lrclib_called = []

    def lrclib(*args):
        lrclib_called.append(1)
        return [(1.0, "lrclib line")]

    empty = main.LyricResult()
    got = main.collect_lyrics(
        "A",
        "T",
        100,
        words_only=True,
        lrclib_lookup=lrclib,
        lrcred_lookup=lambda *a: line_only,
        kugou_lookup=lambda *a: word,
        plain_lookup=lambda *a: "plain",
    )
    assert not lrclib_called
    assert got.source == "kugou" and got.words and got.lines == [(5.0, "word line")]

    got_none = main.collect_lyrics(
        "A",
        "T",
        100,
        allow_plain=True,
        words_only=True,
        lrclib_lookup=lrclib,
        lrcred_lookup=lambda *a: line_only,
        kugou_lookup=lambda *a: empty,
        plain_lookup=lambda *a: "plain",
    )
    assert not got_none.lines and not got_none.words and not got_none.plain


def test_word_line_layout_and_active_word_state():
    text, ranges = main.word_line_layout([(0.0, 0.5, " Привет "), (0.5, 1.0, "мир")])
    assert text == "Привет мир"
    # ведущий пробел срезан, диапазоны сдвинуты на видимый текст
    assert ranges[0][0] == 0 and ranges[0][1] == 7
    assert ranges[1][0] == 7 and ranges[1][1] == 10
    assert main.lyrics_word_state(ranges, 0.2) == (0, 0)
    assert main.lyrics_word_state(ranges, 0.6) == (1, 1)
    assert main.lyrics_word_state(ranges, 1.2) == (2, -1)


def test_lyrics_screen_word_sync_state_and_credit():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])  # noqa: F841
    screen = main.LyricsScreen(lambda: 0)
    words = [[(1.0, 1.5, "Hello "), (1.5, 2.0, "world")]]
    screen.set_lyrics(
        "Hello world",
        [(1.0, "Hello world")],
        words=words,
        source="lrc.red",
    )
    assert screen.list_lyrics.item(0).text() == "Hello world"
    assert screen._word_ranges[0]
    assert "lrc.red" in screen.lbl_lyrics_credit.text()
    assert not screen.lbl_lyrics_credit.isHidden()
    screen._position = lambda: 1200
    screen._tick()
    assert screen._last_position_ms == 1200
    assert screen._active == 0
    assert screen._word_state == (0, 0)
    screen._position = lambda: 1600
    screen._tick()
    assert screen._word_state == (1, 1)
    screen.set_text_enabled(False)
    assert screen.lbl_lyrics_credit.isHidden()
    screen.set_text_enabled(True)
    assert not screen.lbl_lyrics_credit.isHidden()
    screen.close()
