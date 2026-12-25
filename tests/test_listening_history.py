"""Пункт 5: история прослушиваний — серии дней, самый загруженный день,
персональные оценки треков (1–5) и экспорт истории в CSV/JSON.
"""

import csv
import datetime
import json
import sqlite3
import types

import main


def _row(ts, ms=60000, artist="A", title="Song", track_id="t1", action="play", **extra):
    row = {
        "created_at": ts,
        "played_ms": ms,
        "artist": artist,
        "title": title,
        "track_id": track_id,
        "source": "youtube",
        "action": action,
    }
    row.update(extra)
    return row


# --- серии и самый загруженный день в summarize_listening ---


def test_summarize_listening_reports_streaks_and_busiest_day():
    now = datetime.datetime(2026, 1, 6, 12, 0)
    rows = [
        _row("2026-01-01T10:00:00", 60000),
        _row("2026-01-02T10:00:00", 300000),
        _row("2026-01-02T11:00:00", 300000),
        _row("2026-01-03T10:00:00", 60000),
        _row("2026-01-05T10:00:00", 60000),
        _row("2026-01-06T09:00:00", 60000),
        _row("garbage", 999999),
    ]
    summary = main.summarize_listening(rows, now=now)
    assert summary["longest_streak_days"] == 3  # 01–03 января
    assert summary["current_streak_days"] == 2  # 05–06 января (сегодня включён)
    assert summary["busiest_day"] == ("2026-01-02", 2, 600000)


def test_summarize_listening_current_streak_survives_until_today_ends():
    # сегодня ещё ничего не слушали, но вчера серия жива
    now = datetime.datetime(2026, 1, 7, 9, 0)
    rows = [_row("2026-01-05T10:00:00"), _row("2026-01-06T10:00:00")]
    summary = main.summarize_listening(rows, now=now)
    assert summary["current_streak_days"] == 2
    assert summary["longest_streak_days"] == 2


def test_summarize_listening_empty_history_has_no_streak():
    summary = main.summarize_listening([], now=datetime.datetime(2026, 1, 6))
    assert summary["longest_streak_days"] == 0
    assert summary["current_streak_days"] == 0
    assert summary["busiest_day"] is None


# --- экспорт CSV/JSON ---


def test_export_listening_csv_roundtrip(tmp_path):
    rows = [
        _row("2026-01-01T10:00:00", 60000, title="Song, With Comma", track_id="t1"),
        _row(
            "2026-01-02T10:00:00",
            30000,
            title="Кириллица 🎵",
            track_id="t2",
            action="skip",
        ),
    ]
    out = tmp_path / "history.csv"
    written = main.export_listening_csv(rows, out, ratings={"t1": 5})
    assert written == 2
    with open(out, newline="", encoding="utf-8-sig") as f:
        parsed = list(csv.DictReader(f))
    assert parsed[0]["title"] == "Song, With Comma"
    assert parsed[0]["rating"] == "5"
    assert parsed[1]["title"] == "Кириллица 🎵"
    assert parsed[1]["action"] == "skip"
    assert parsed[1]["rating"] == ""  # оценки нет -> пусто, не 0


def test_export_listening_json_and_empty(tmp_path):
    rows = [_row("2026-01-01T10:00:00", 60000, track_id="t1")]
    out = tmp_path / "history.json"
    assert main.export_listening_json(rows, out, ratings={"t1": 4}) == 1
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data[0]["track_id"] == "t1"
    assert data[0]["rating"] == 4

    empty = tmp_path / "empty.json"
    assert main.export_listening_json([], empty) == 0
    assert json.loads(empty.read_text(encoding="utf-8")) == []


# --- персональные оценки в EventLog ---


def test_track_ratings_survive_reopen_and_clamp(tmp_path):
    db = tmp_path / "events.db"
    log = main.EventLog(db)
    log.set_track_rating("t1", 5)
    log.set_track_rating("t2", 99)  # выше максимума -> 5
    log.set_track_rating("t3", -3)  # ниже минимума -> снята (её и не было)
    assert log.track_ratings() == {"t1": 5, "t2": 5}

    reopened = main.EventLog(db)
    assert reopened.track_ratings() == {"t1": 5, "t2": 5}

    reopened.set_track_rating("t1", 0)  # 0 снимает оценку
    assert reopened.track_ratings() == {"t2": 5}
    assert reopened.track_rating("t1") == 0
    assert reopened.track_rating("missing") == 0


def test_track_ratings_migrate_old_database(tmp_path):
    db = tmp_path / "events.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE events (id INTEGER PRIMARY KEY, track_id TEXT, "
        "action TEXT, played_ms INTEGER, created_at TEXT)"
    )
    conn.commit()
    conn.close()
    log = main.EventLog(db)  # старая база без таблицы оценок не должна падать
    log.set_track_rating("t1", 3)
    assert log.track_rating("t1") == 3


def test_parse_rating_action():
    assert main.parse_rating_action("rate_1") == 1
    assert main.parse_rating_action("rate_5") == 5
    assert main.parse_rating_action("rate_0") == 0
    assert main.parse_rating_action("rate_9") is None
    assert main.parse_rating_action("like") is None
    assert main.parse_rating_action("") is None


# --- действие «оценить» из меню строки (>=) ---


class _FakeEvents:
    def __init__(self):
        self.ratings = {}

    def set_track_rating(self, track_id, rating):
        self.ratings[track_id] = rating


class _FakeStatus:
    def __init__(self):
        self.text = ""

    def setText(self, text):
        self.text = text


def test_on_row_action_rate_stores_rating(monkeypatch):
    scr = types.SimpleNamespace(
        _events=_FakeEvents(),
        lbl_status=_FakeStatus(),
    )
    fn = getattr(main.MusicWidget, "_on_row_action", None)
    assert fn is not None
    scr._on_row_action = types.MethodType(fn, scr)
    song = types.SimpleNamespace(track_id="t42", liked=False)
    scr._on_row_action(song, "rate_4")
    assert scr._events.ratings == {"t42": 4}
    assert "4" in scr.lbl_status.text


# --- StatsDialog: серия, кнопки экспорта, экспорт текущего периода ---


def test_stats_dialog_shows_streak_and_exports_filtered_rows(tmp_path):
    from PyQt6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    now = datetime.datetime(2026, 1, 6, 12, 0)
    rows = [
        _row("2025-12-20T10:00:00"),
        _row("2026-01-02T10:00:00"),
        _row("2026-01-06T10:00:00"),
        _row("2025-01-06T10:00:00"),
    ]
    dlg = main.StatsDialog(rows, now=now, ratings={"t1": 3})
    assert dlg.lbl_streak.text()  # непустая подпись про серию/день
    assert dlg.btn_export_csv is not None
    assert dlg.btn_export_json is not None

    # последние 7 дней от 06.01.2026: строки 02.01 и 06.01.2026 (не 2025)
    dlg.range_combo.setCurrentIndex(1)
    out = tmp_path / "week.csv"
    written = dlg.export_history("csv", out)
    assert written == 2
    with open(out, newline="", encoding="utf-8-sig") as f:
        parsed = list(csv.DictReader(f))
    assert all("rating" in row for row in parsed)

    out_json = tmp_path / "week.json"
    assert dlg.export_history("json", out_json) == 2
    assert len(json.loads(out_json.read_text(encoding="utf-8"))) == 2
    dlg.close()
