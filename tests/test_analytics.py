"""Приёмочные проверки расширенной аналитики: диапазон дат и карточка артиста."""

import datetime

import main


def _row(ts, ms=60000, artist="A", title="Song", track_id="t1", action="play"):
    return {
        "created_at": ts,
        "played_ms": ms,
        "artist": artist,
        "title": title,
        "track_id": track_id,
        "source": "youtube",
        "action": action,
    }


def test_filter_listening_rows_inclusive_and_invalid():
    rows = [
        _row("2025-12-31T23:59:59"),
        _row("2026-01-01T00:00:00"),
        _row("2026-01-10T12:00:00"),
        _row("2026-02-01T00:00:01"),
        _row("garbage"),
    ]
    assert len(main.filter_listening_rows(rows)) == 5
    jan = main.filter_listening_rows(rows, "2026-01-01", "2026-01-10")
    assert jan == rows[1:3]
    # границы включительно, нечитаемая дата отбрасывается
    assert main.filter_listening_rows(rows, datetime.date(2026, 1, 10)) == [
        rows[2],
        rows[3],
    ]
    assert main.filter_listening_rows(rows, end_date="2026-01-01") == rows[:2]
    # перепутанные местами границы нормализуются
    assert main.filter_listening_rows(rows, "2026-01-10", "2026-01-01") == rows[1:3]
    assert main.filter_listening_rows(rows, "2030-01-01", "2030-01-02") == []
    assert main.listening_date_bounds(rows) == (
        datetime.date(2025, 12, 31),
        datetime.date(2026, 2, 1),
    )
    assert main.listening_date_bounds([_row("garbage")]) == (None, None)


def test_summarize_artist_first_played_total_and_top_track():
    rows = [
        _row("2026-01-01T10:00:00", 120000, artist="A", title="Song One"),
        _row("2026-01-03T12:00:00", 180000, artist="a", title="Song One"),
        _row("2026-01-05T09:00:00", 30000, artist="A", title="Song Two"),
        _row("2026-01-06T09:00:00", 999999, artist="B", title="Other"),
        _row("garbage", 999999, artist="A", title="Broken"),
    ]
    stats = main.summarize_artist(rows, "A")
    assert stats["artist"] == "A"
    assert stats["plays"] == 3
    assert stats["total_ms"] == 330000
    assert stats["first_at"] == datetime.datetime(2026, 1, 1, 10, 0, 0)
    assert stats["last_at"] == datetime.datetime(2026, 1, 5, 9, 0, 0)
    assert stats["unique_tracks"] == 2
    assert stats["top_track"] == ("Song One", 2, 300000)
    assert [t[0] for t in stats["tracks"]] == ["Song One", "Song Two"]

    empty = main.summarize_artist(rows, "Nobody")
    assert empty["plays"] == 0
    assert empty["total_ms"] == 0
    assert empty["first_at"] is None
    assert empty["unique_tracks"] == 0
    assert empty["top_track"] is None
    assert main.format_event_date(stats["first_at"]) == "01.01.2026"
    assert main.format_event_date(None) == "—"


def test_stats_dialog_date_range_and_artist_card(monkeypatch):
    from PyQt6.QtCore import QDate
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])  # noqa: F841
    now = datetime.datetime(2026, 1, 20, 12, 0)
    rows = [
        _row("2026-01-01T10:00:00", 60000, artist="A", title="Song One"),
        _row("2026-01-03T10:00:00", 120000, artist="A", title="Song Two"),
        _row("2026-01-18T10:00:00", 30000, artist="B", title="Song Three"),
        _row("2026-01-20T10:00:00", 40000, artist="B", title="Song Four"),
    ]
    dialog = main.StatsDialog(rows, now=now)
    assert dialog._summary["plays"] == 4
    assert dialog._artists_table.rowCount() == 2
    assert not dialog.date_from.isEnabled()

    # «Последние 7 дней» = 14.01–20.01
    dialog.range_combo.setCurrentIndex(1)
    assert dialog._summary["plays"] == 2
    assert dialog._artists_table.item(0, 0).text() == "B"
    assert dialog.date_from.date() == QDate(2026, 1, 14)
    assert dialog.date_to.date() == QDate(2026, 1, 20)

    # произвольный период 01.01–05.01
    dialog.range_combo.setCurrentIndex(5)
    assert dialog.date_from.isEnabled()
    dialog.date_from.setDate(QDate(2026, 1, 1))
    dialog.date_to.setDate(QDate(2026, 1, 5))
    assert dialog._summary["plays"] == 2
    assert dialog._summary["total_ms"] == 180000
    assert dialog._summary["top_artists_by_time"][0][0] == "A"

    # карточка артиста получает всё время и статистику за выбранный период
    captured = []
    dialog_cls = main.ArtistStatsDialog

    class FakeArtistDialog:
        def __init__(self, stats, parent=None, lifetime=None, period_label=""):
            captured.append((stats, lifetime, period_label))

        def exec(self):
            return 0

    monkeypatch.setattr(main, "ArtistStatsDialog", FakeArtistDialog)
    dialog._on_artist_row_activated(0)
    assert len(captured) == 1
    period, lifetime, label = captured[0]
    assert lifetime["plays"] == 2
    assert lifetime["total_ms"] == 180000
    assert lifetime["first_at"] == datetime.datetime(2026, 1, 1, 10, 0, 0)
    # у обоих треков по одному прослушиванию — выше тот, что дольше звучал
    assert lifetime["top_track"] == ("Song Two", 1, 120000)
    assert period["plays"] == 2
    assert label == "01.01.2026 — 05.01.2026"

    # реальный диалог карточки строится без ошибок
    real = dialog_cls(period, lifetime=lifetime, period_label=label)
    assert "A" in real.windowTitle()
