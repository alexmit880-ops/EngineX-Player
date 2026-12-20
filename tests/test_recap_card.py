"""Recap-карточка статистики: рендер PNG 1200x630."""

from PIL import Image

import main


def _summary():
    by_hour = [0] * 24
    by_hour[21] = 3600000
    return {
        "plays": 3,
        "total_ms": 3661000,
        "last7_plays": 1,
        "last7_ms": 600000,
        "last30_plays": 2,
        "last30_ms": 1200000,
        "completions": {"complete": 2, "skip": 1, "play": 0},
        "top_artists_by_time": [
            ("Artist A", 2, 3000000),
            ("Artist B", 1, 600000),
            ("Artist C", 1, 60000),
        ],
        "top_tracks": [
            ("A Very Long Song Title That Keeps Going", "Artist A", 2, 3000000),
            ("Second Track", "Artist B", 1, 600000),
            ("Third Track", "Artist C", 1, 60000),
        ],
        "by_weekday_ms": [0] * 7,
        "by_hour_ms": by_hour,
    }


def test_recap_card_renders_png(tmp_path):
    out = main.build_recap_card(_summary(), tmp_path / "recap.png")
    assert out.exists()
    with Image.open(out) as img:
        assert img.size == (1200, 630)
        assert img.mode == "RGB"
        # не пустой кадр: есть не только фон
        colors = img.getcolors(maxcolors=1000000) or []
        assert len(colors) > 20


def test_recap_card_empty_summary(tmp_path):
    out = main.build_recap_card({}, tmp_path / "empty" / "recap.png")
    assert out.exists()
    with Image.open(out) as img:
        assert img.size == (1200, 630)
