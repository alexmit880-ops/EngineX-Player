from __future__ import annotations

import sys
import os
import datetime
import queue
import hashlib
import threading
import time
import contextlib
import json
import math
import shutil
import subprocess
import tempfile
import webbrowser
from dataclasses import dataclass, field
from typing import Optional
from io import BytesIO
from pathlib import Path

from PyQt6.QtCore import (
    QObject,
    Qt,
    QThread,
    QTimer,
    QEvent,
    QSettings,
    QStringListModel,
    pyqtSignal,
    QPoint,
    QPointF,
    QRect,
    QSize,
    QUrl,
    QRectF,
    QPropertyAnimation,
    QEasingCurve,
    QAbstractAnimation,
)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtGui import (
    QCursor,
    QPalette,
    QPixmap,
    QImage,
    QFont,
    QIcon,
    QPainter,
    QPen,
    QColor,
    QBrush,
    QPainterPath,
    QLinearGradient,
    QRadialGradient,
    QTextDocument,
    QTextCursor,
    QTextCharFormat,
)
from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QGraphicsOpacityEffect,
    QListWidget,
    QListWidgetItem,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QAbstractItemView,
    QCompleter,
    QFrame,
    QMessageBox,
    QMenu,
    QSystemTrayIcon,
    QDialog,
    QTabWidget,
    QComboBox,
    QGroupBox,
    QFileDialog,
    QSlider,
    QSizePolicy,
    QSplitter,
    QGridLayout,
    QDoubleSpinBox,
    QScrollArea,
    QToolButton,
    QTextEdit,
    QCheckBox,
)

try:
    from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink

    _HAS_MULTIMEDIA = True
except Exception:  # pragma: no cover
    _HAS_MULTIMEDIA = False

from PIL import Image
import requests

import wave_engine

# ---------- опциональные зависимости ----------
try:
    from ytmusicapi import YTMusic

    _HAS_YTMUSIC = True
except Exception:  # pragma: no cover
    _HAS_YTMUSIC = False

try:
    import yt_dlp  # type: ignore

    _HAS_YTDLP = True
except Exception:  # pragma: no cover
    _HAS_YTDLP = False

try:
    import pygame  # type: ignore

    _HAS_PYGAME = True
except Exception:  # pragma: no cover
    _HAS_PYGAME = False


SINGLE_INSTANCE_KEY = "SubQ.YouTubeMusicWidget"
APP_TITLE = "EngineX Player"
WINDOW_W = 480
COVER_SIZE = 64
HISTORY_LIMIT = 20
PLAY_HISTORY_LIMIT = 20
REPLAY_MIX_LIMIT = 30
REPLAY_DAYS = 30
RADIO_CANDIDATES_PER_SEED = 25
ENVELOPE_RATE = 8000  # Гц для анализа громкости
ENVELOPE_WINDOW = 0.05  # окно анализа (50 мс)
VIDEO_MAX_HEIGHT = 1080
VIDEO_QUALITY_LEVELS = ("auto", "360p", "480p", "720p", "1080p", "Максимум")
WAVE_MOODS = (
    ("Бодро", "energetic"),
    ("Спокойно", "chill"),
    ("Фокус", "focus"),
    ("Вечеринка", "party"),
    ("Ночь", "night"),
)
VIDEO_OUTPUT_EXTS = (".mp4", ".mkv", ".webm", ".mov")
# видео, которое без потерь кладётся в MP4 (копируем поток, не перекодируем)
VIDEO_MP4_COPY_CODECS = ("h264", "hevc")
# аудио, совместимое с MP4 (тоже копируется без перекодирования)
VIDEO_MP4_AUDIO_COPY_CODECS = ("aac", "mp3")
AUDIO_CACHE_EXTS = (
    ".opus",
    ".webm",
    ".m4a",
    ".mp3",
    ".ogg",
    ".aac",
    ".flac",
    ".wav",
    # Rutube и подобные отдают только мультиплексный mp4 - mpv играет из него звук
    ".mp4",
    ".mkv",
    ".ts",
    ".mov",
)
AUDIO_CACHE_BYTES = 2_000_000_000  # 2 ГБ на оригиналы звука


def is_existing_local_audio(path) -> bool:
    """Существующий локальный аудиофайл (кэш «Загруженных»), а не URL."""
    if not path:
        return False
    text = str(path)
    if text.startswith(("http://", "https://")):
        return False
    try:
        candidate = Path(text)
        return candidate.is_file() and candidate.suffix.lower() in AUDIO_CACHE_EXTS
    except OSError:
        return False


def default_media_url(video_id: str, source: str = "") -> str:
    """Ссылка на исходный трек по id, если локальный кэш уже удалён."""
    if source == "rutube" and not str(video_id).startswith(("http://", "https://")):
        return f"https://rutube.ru/video/{video_id}/"
    return f"https://music.youtube.com/watch?v={video_id}"


# мягкая «кинотеатральная» кривая: чуть больше низа, чище середина, воздух сверху
AUDIO_EQ = (
    "equalizer=f=60:t=q:w=1:g=2,"
    "equalizer=f=250:t=q:w=1:g=-1,"
    "equalizer=f=3000:t=q:w=1:g=1.5,"
    "equalizer=f=12000:t=q:w=1:g=1"
)
AUDIO_LOUDNORM = "loudnorm=I=-16:TP=-1.5:LRA=11"


# профили: ширина сцены без перехода на 5.1 (он будет на mpv)
# binaural в ffmpeg-цепочках — запасной crossfeed (в системном ffmpeg нет sofalizer);
# в mpv профиль строит sofalizer по SOFA HRTF из assets/sofa.
AUDIO_PROFILE_FILTERS = {
    "stereo": "",
    "cinema": "stereowiden=delay=20:feedback=0.3:crossfeed=0.3:drymix=0.8",
    "headphones": "crossfeed=strength=0.35:range=0.6:slope=0.5",
    "binaural": "crossfeed=strength=0.35:range=0.6:slope=0.5",
}
AUDIO_PROFILE_LABELS = {
    "stereo": "Стерео",
    "cinema": "Кино (широкая сцена)",
    "headphones": "Наушники (bs2b)",
    "binaural": "5.1 → наушники (SOFA HRTF)",
}


def build_audio_filters(
    equalizer: bool = True, normalize: bool = True, profile: str = "cinema"
) -> str:
    """Цепочка ffmpeg-фильтров: эквалайзер + профиль сцены + громкость + лимитер."""
    parts: list[str] = [AUDIO_EQ] if equalizer else []
    profile_filter = AUDIO_PROFILE_FILTERS.get(profile, "")
    if profile_filter:
        parts.append(profile_filter)
    if normalize:
        parts.append(AUDIO_LOUDNORM)
    parts.append("alimiter=limit=0.84:level=0:latency=1")
    return ",".join(parts)


def format_ms(ms: int) -> str:
    """Миллисекунды -> "м:сс" (или "ч:мм:сс" для длинных роликов)."""
    try:
        total = max(0, int(ms)) // 1000
    except (TypeError, ValueError):
        return "0:00"
    hours, rest = divmod(total, 3600)
    if hours:
        return f"{hours}:{rest // 60:02d}:{rest % 60:02d}"
    return f"{rest // 60}:{rest % 60:02d}"


def compute_side_position(main_rect: QRect, size: QSize, avail: QRect) -> QPoint:
    """Ставит окно рядом с основным: слева, если места нет - справа."""
    x = main_rect.left() - size.width() - 12
    if x < avail.left():
        x = main_rect.right() + 12
    if x + size.width() > avail.right() + 1:
        x = max(avail.left(), avail.right() - size.width() + 1)
    y = min(
        max(avail.top(), main_rect.top()),
        avail.bottom() - size.height() + 1,
    )
    return QPoint(x, max(avail.top(), y))


def normalize_str_list(value) -> list[str]:
    """QSettings может вернуть строку вместо списка - приводим к списку."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if str(item)]
    return []


def remember_query(
    history: list[str], query: str, limit: int = HISTORY_LIMIT
) -> list[str]:
    """Добавляет запрос в начало истории поиска (без дублей, с ограничением)."""
    query = query.strip()
    if not query:
        return list(history)
    fresh = [h for h in history if h.casefold() != query.casefold()]
    return [query, *fresh][:limit]


def normalize_artist(text: str) -> str:
    """Исполнитель в нормализованном виде: без feat., регистра и лишних знаков."""
    import re

    first = (text or "").split(",")[0]
    first = re.split(r"\b(feat|ft)\b\.?", first, flags=re.IGNORECASE)[0]
    first = first.casefold().strip()
    return re.sub(r"[^a-zа-я0-9]+", " ", first).strip()


def duration_to_ms(text: str) -> int:
    """'3:45' или '1:02:03' -> миллисекунды."""
    try:
        parts = [int(p) for p in str(text or "").split(":") if p.strip()]
    except ValueError:
        return 0
    seconds = 0
    for part in parts:
        seconds = seconds * 60 + part
    return seconds * 1000


LONG_RESUME_MIN_MS = 600_000  # от 10 минут: подкасты, длинные треки/видео
LONG_RESUME_MIN_POS_MS = 20_000  # раньше 20 с продолжать незачем
LONG_RESUME_TAIL_MS = 45_000  # последние 45 с — дослушано, начинать заново
LONG_RESUME_MAX_AGE_S = 180 * 24 * 3600
LONG_RESUME_MAX_ENTRIES = 200


def long_resume_key(song) -> str:
    """Ключ позиции длинного трека; '' — возобновление не применимо."""
    if song is None:
        return ""
    if getattr(song, "source", "") in ("audiokniga", "radio"):
        return ""
    video_id = str(getattr(song, "video_id", "") or "")
    if video_id.startswith(("tv:", "radio:", "channel:", "akbook:")):
        return ""
    return str(getattr(song, "track_id", "") or "") or (
        f"{getattr(song, 'source', '')}:{video_id}" if video_id else ""
    )


def long_resume_duration_ms(song, duration_ms: int = 0) -> int:
    """Длительность из аргумента или из строки длительности трека."""
    known = int(duration_ms or 0)
    if known > 0:
        return known
    return duration_to_ms(str(getattr(song, "duration", "") or ""))


def is_long_resume_track(song, duration_ms: int = 0) -> bool:
    """True для записи от 10 минут, которой положено возобновление."""
    return bool(long_resume_key(song)) and (
        long_resume_duration_ms(song, duration_ms) >= LONG_RESUME_MIN_MS
    )


def parse_long_resume(text) -> dict:
    """{ключ: [позиция_мс, длительность_мс, метка]} из JSON настроек."""
    try:
        data = json.loads(str(text or ""))
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    for key, value in data.items():
        if not isinstance(value, (list, tuple)) or len(value) < 1:
            continue
        try:
            position = max(0, int(value[0]))
            duration = max(0, int(value[1])) if len(value) > 1 else 0
            stamp = int(value[2]) if len(value) > 2 else 0
        except (TypeError, ValueError):
            continue
        out[str(key)] = [position, duration, stamp]
    return out


def long_resume_update(
    progress, key: str, position_ms: int, duration_ms: int = 0, stamp=None
) -> dict:
    """Обновляет карту позиций; позиция в хвосте или <20 с — запись удаляется."""
    out = (
        parse_long_resume(json.dumps(progress or {}))
        if not isinstance(progress, dict)
        else {str(k): list(v) for k, v in (progress or {}).items()}
    )
    position = max(0, int(position_ms or 0))
    duration = max(0, int(duration_ms or 0))
    if not key:
        return out
    if position < LONG_RESUME_MIN_POS_MS or (
        duration > 0 and position >= duration - LONG_RESUME_TAIL_MS
    ):
        out.pop(key, None)
        return out
    now = int(time.time()) if stamp is None else int(stamp)
    out[key] = [position, duration, now]
    # чистка по возрасту и по числу записей (самые свежие остаются)
    out = {
        k: v
        for k, v in out.items()
        if not v[2] or now - int(v[2]) <= LONG_RESUME_MAX_AGE_S
    }
    if len(out) > LONG_RESUME_MAX_ENTRIES:
        out = dict(
            sorted(out.items(), key=lambda item: int(item[1][2] or 0))[
                -LONG_RESUME_MAX_ENTRIES:
            ]
        )
    return out


def long_resume_for(progress, key: str, duration_ms: int = 0, now=None) -> int:
    """Сохранённая позиция для ключа или 0 (устарела/длительность не совпала)."""
    entry = (progress or {}).get(key) if isinstance(progress, dict) else None
    if not entry:
        return 0
    try:
        position = int(entry[0])
        stored_duration = int(entry[1]) if len(entry) > 1 else 0
        stamp = int(entry[2]) if len(entry) > 2 else 0
    except (TypeError, ValueError, IndexError):
        return 0
    moment = int(time.time()) if now is None else int(now)
    if stamp and moment - stamp > LONG_RESUME_MAX_AGE_S:
        return 0
    if position < LONG_RESUME_MIN_POS_MS:
        return 0
    current = int(duration_ms or 0)
    reference = current or stored_duration
    if reference > 0 and position >= reference - LONG_RESUME_TAIL_MS:
        return 0
    if current > 0 and stored_duration > 0:
        # другая версия записи: длительности разошлись больше чем на 10 с
        if abs(current - stored_duration) > 10_000:
            return 0
    return position


@dataclass
class Song:
    video_id: str
    title: str
    artists: str = ""
    album: str = ""
    duration: str = ""
    thumbnail: Optional[str] = None
    liked: bool = False
    disliked: bool = False
    kind_hint: str = ""  # video, если реально играло видео
    stream_url: Optional[str] = None
    source: str = "youtube"  # youtube | soundcloud | local | radio
    source_url: Optional[str] = None
    http_headers: list[str] = field(default_factory=list)  # IPTV: UA/Referer и др.
    tvg_id: str = ""  # IPTV: id канала для группировки зеркал
    author_id: str = ""  # Rutube: id автора (person), YouTube: browse-id канала

    def to_dict(self) -> dict:
        """Данные трека для истории (без одноразовой ссылки на поток)."""
        return {
            "video_id": self.video_id,
            "title": self.title,
            "artists": self.artists,
            "album": self.album,
            "duration": self.duration,
            "thumbnail": self.thumbnail,
            "liked": self.liked,
            "disliked": self.disliked,
            "kind_hint": self.kind_hint,
            "source": self.source,
            "source_url": self.source_url,
            "http_headers": list(self.http_headers),
            "tvg_id": self.tvg_id,
            "author_id": self.author_id,
        }

    @classmethod
    def from_dict(cls, data: dict) -> Song:
        return cls(
            video_id=str(data.get("video_id", "")),
            title=str(data.get("title", "")),
            artists=str(data.get("artists", "")),
            album=str(data.get("album", "")),
            duration=str(data.get("duration", "")),
            thumbnail=data.get("thumbnail"),
            liked=bool(data.get("liked", False)),
            disliked=bool(data.get("disliked", False)),
            kind_hint=str(data.get("kind_hint", "")),
            source=str(data.get("source", "youtube") or "youtube"),
            source_url=data.get("source_url"),
            http_headers=[
                str(header) for header in (data.get("http_headers") or []) if header
            ],
            tvg_id=str(data.get("tvg_id") or ""),
            author_id=str(data.get("author_id") or ""),
        )

    @property
    def track_id(self) -> str:
        """Единый id трека: источник + идентификатор."""
        return f"{self.source}:{self.video_id}"

    @property
    def kind(self) -> str:
        """Тип содержимого: music | video | radio | tv."""
        if self.video_id.startswith("tv:"):
            return "tv"  # IPTV всегда ТВ, даже если старый kind_hint говорил иное
        if self.kind_hint:
            return self.kind_hint
        if self.source == "radio":
            return "radio"
        if self.video_id.startswith("localvideo:"):
            return "video"
        if self.source == "url":
            return "video"  # внешняя ссылка: обычно видео
        if self.source == "rutube":
            return "video"  # Rutube — видеоплатформа (поиск и волна)
        return "music"

    @property
    def artist_norm(self) -> str:
        return normalize_artist(self.artists)

    @property
    def tags(self) -> list[str]:
        """Простые теги для рекомендаций."""
        import re

        out = [self.kind]
        if self.album:
            out.append(self.album.strip().casefold())
        for word in re.findall(r"[a-zа-я0-9]+", self.title.casefold()):
            if len(word) > 3 and word not in out:
                out.append(word)
        return out[:8]


def song_from_yt_item(item: dict) -> Optional[Song]:
    """Превращает элемент ответа ytmusicapi (трек плейлиста) в Song."""
    if not isinstance(item, dict):
        return None
    video_id = item.get("videoId") or ""
    if not video_id:
        return None
    thumbs = item.get("thumbnails") or []
    thumb = thumbs[-1].get("url") if thumbs else None
    artists = ", ".join(a.get("name", "") for a in (item.get("artists") or []))
    album = ""
    if item.get("album"):
        album = (item.get("album") or {}).get("name", "")
    return Song(
        video_id=video_id,
        title=item.get("title", ""),
        artists=artists,
        album=album,
        duration=item.get("duration", ""),
        thumbnail=thumb,
        kind_hint="video" if item.get("resultType") == "video" else "",
    )


def push_played(
    history: list[Song], song: Song, limit: int = PLAY_HISTORY_LIMIT
) -> list[Song]:
    """Добавляет трек в начало истории прослушивания (без дублей)."""
    if not song.video_id:
        return list(history)
    fresh = [s for s in history if s.video_id != song.video_id]
    return [song, *fresh][:limit]


def set_liked_in_list(
    songs: list[Song], song: Song, liked: bool, limit: int = 500
) -> list[Song]:
    """Добавить/убрать трек из списка понравившихся (по video_id)."""
    if not song.video_id:
        return list(songs)
    fresh = [s for s in songs if s.video_id != song.video_id]
    if not liked:
        return fresh[:limit]
    liked_song = Song.from_dict(song.to_dict())
    liked_song.liked = True
    return [liked_song, *fresh][:limit]


def filter_disliked(songs: list[Song], disliked_ids: set[str]) -> list[Song]:
    """Убирает дизлайкнутые треки из рекомендаций и радио."""
    return [s for s in songs if s.video_id not in disliked_ids]


BLOCKED_ARTISTS_MAX = 200


def parse_blocked_artists(text) -> list[str]:
    """Список заблокированных авторов (видимые имена) из JSON настроек."""
    try:
        data = json.loads(str(text or ""))
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in data:
        name = str(item or "").strip()
        key = normalize_artist(name)
        if name and key and key not in seen:
            seen.add(key)
            out.append(name)
    return out[:BLOCKED_ARTISTS_MAX]


def blocked_artist_keys(blocked) -> set[str]:
    """Нормализованные ключи заблокированных авторов."""
    return {
        key
        for key in (normalize_artist(str(name or "")) for name in (blocked or []))
        if key
    }


def song_artist_names(song) -> list[str]:
    """Все имена авторов трека из поля artists (и запасного artist)."""
    raw = str(getattr(song, "artists", "") or "").strip()
    names = [part.strip() for part in raw.split(",") if part.strip()]
    if not names:
        fallback = str(getattr(song, "artist", "") or "").strip()
        if fallback:
            names = [fallback]
    return names


def song_artist_blocked(song, blocked) -> bool:
    """True, если любой автор трека в заблокированных."""
    keys = blocked_artist_keys(blocked)
    if not keys:
        return False
    return any(normalize_artist(name) in keys for name in song_artist_names(song))


def filter_blocked_artists(songs, blocked) -> list:
    """Убирает треки заблокированных авторов из рекомендаций/радио/волны."""
    songs = list(songs or [])
    if not blocked:
        return songs
    return [s for s in songs if not song_artist_blocked(s, blocked)]


def toggle_blocked_artist(blocked, name: str):
    """(новый список, True если заблокировали / False если разблокировали)."""
    display = str(name or "").strip()
    key = normalize_artist(display)
    current = parse_blocked_artists(json.dumps(list(blocked or []), ensure_ascii=False))
    if not key:
        return current, False
    kept = [n for n in current if normalize_artist(n) != key]
    if len(kept) != len(current):
        return kept, False
    return [display, *current][:BLOCKED_ARTISTS_MAX], True


def mark_liked_songs(songs: list[Song], liked_ids: set[str]) -> list[Song]:
    """Проставить liked по списку избранных id (для UI)."""
    out: list[Song] = []
    for song in songs:
        copy = Song.from_dict(song.to_dict())
        copy.liked = song.video_id in liked_ids
        out.append(copy)
    return out


def song_from_wave_candidate(candidate) -> Optional[Song]:
    """Кандидат из wave_engine -> Song приложения."""
    track_id = str(getattr(candidate, "track_id", "") or "")
    if ":" not in track_id:
        return None
    source, media_id = track_id.split(":", 1)
    if not media_id:
        return None
    title = str(getattr(candidate, "title", "") or "Без названия")
    artist = str(getattr(candidate, "artist", "") or "")
    url = getattr(candidate, "url", None) or None
    duration_ms = getattr(candidate, "duration_ms", None)
    if source == "youtube":
        song = Song(media_id, title, artists=artist, source="youtube")
    elif source == "radio":
        song = Song(
            media_id,
            title,
            artists=artist or "Интернет-радио",
            source="radio",
            source_url=url,
        )
    elif source == "rutube":
        song = Song(
            media_id,
            title,
            artists=artist,
            source="rutube",
            source_url=url,
        )
    else:
        song = Song(
            media_id,
            title,
            artists=artist,
            source="url",
            source_url=url,
        )
    thumb = getattr(candidate, "thumbnail", None)
    if thumb:
        song.thumbnail = str(thumb)
    if duration_ms:
        song.duration = format_ms(int(duration_ms))
    return song


def format_listening_minutes(played_ms: int) -> str:
    """Миллисекунды прослушивания -> «45 с», «1 мин», «1 ч 15 мин»."""
    total_seconds = max(0, int(played_ms)) // 1000
    if total_seconds < 60:
        return f"{total_seconds} с"
    total_minutes = total_seconds // 60
    if total_minutes < 60:
        return f"{total_minutes} мин"
    hours, minutes = divmod(total_minutes, 60)
    return f"{hours} ч {minutes} мин"


def summarize_listening(rows, now=None) -> dict:
    """Агрегаты по прослушиваниям: итоги, окна 7/30 дней, топы, распределение по часу/дню недели.

    rows: dict с created_at (ISO), played_ms, artist, title, track_id, source, action.
    Строки с нечитаемым created_at пропускаются.
    """
    import datetime

    if now is None:
        now = datetime.datetime.now()
    plays = 0
    total_ms = 0
    window7_ms = 0
    window7_plays = 0
    window30_ms = 0
    window30_plays = 0
    by_hour_ms = [0] * 24
    by_weekday_ms = [0] * 7
    completions = {"complete": 0, "skip": 0, "play": 0}
    artists: dict[str, list[int]] = {}
    tracks: dict[tuple[str, str], list[int]] = {}
    sources: dict[str, int] = {}
    start7 = now - datetime.timedelta(days=7)
    start30 = now - datetime.timedelta(days=30)
    for row in rows or []:
        try:
            moment = datetime.datetime.fromisoformat(str(row.get("created_at") or ""))
        except ValueError:
            continue
        played_ms = max(0, int(row.get("played_ms") or 0))
        plays += 1
        total_ms += played_ms
        if moment >= start7:
            window7_plays += 1
            window7_ms += played_ms
        if moment >= start30:
            window30_plays += 1
            window30_ms += played_ms
        by_hour_ms[moment.hour] += played_ms
        by_weekday_ms[moment.weekday()] += played_ms
        action = str(row.get("action") or "play")
        if action in completions:
            completions[action] += 1
        artist = str(row.get("artist") or "").strip() or "—"
        title = str(row.get("title") or "").strip() or str(row.get("track_id") or "—")
        agg = artists.setdefault(artist, [0, 0])
        agg[0] += 1
        agg[1] += played_ms
        tagg = tracks.setdefault((title, artist), [0, 0])
        tagg[0] += 1
        tagg[1] += played_ms
        source = str(row.get("source") or "")
        if source:
            sources[source] = sources.get(source, 0) + 1
    top_artists = sorted(
        ((name, counts[0], counts[1]) for name, counts in artists.items()),
        key=lambda item: (-item[1], -item[2], item[0]),
    )[:10]
    top_artists_by_time = sorted(
        ((name, counts[0], counts[1]) for name, counts in artists.items()),
        key=lambda item: (-item[2], -item[1], item[0]),
    )[:10]
    top_tracks = sorted(
        (
            (title, artist, counts[0], counts[1])
            for (title, artist), counts in tracks.items()
        ),
        key=lambda item: (-item[2], -item[3], item[0], item[1]),
    )[:10]
    return {
        "plays": plays,
        "total_ms": total_ms,
        "last7_plays": window7_plays,
        "last7_ms": window7_ms,
        "last30_plays": window30_plays,
        "last30_ms": window30_ms,
        "completions": completions,
        "top_artists": top_artists,
        "top_artists_by_time": top_artists_by_time,
        "top_tracks": top_tracks,
        "by_hour_ms": by_hour_ms,
        "by_weekday_ms": by_weekday_ms,
        "sources": sources,
    }


def parse_event_moment(value) -> "datetime.datetime | None":
    """ISO-метка события журнала -> datetime; нечитаемая строка -> None."""
    import datetime

    try:
        return datetime.datetime.fromisoformat(str(value or ""))
    except (TypeError, ValueError):
        return None


def _as_date(value):
    """date | datetime | ISO-строка -> date (или None)."""
    import datetime

    if value is None:
        return None
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    try:
        return datetime.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def filter_listening_rows(rows, start_date=None, end_date=None) -> list[dict]:
    """Отбирает прослушивания по включительному диапазону дат.

    Строки с нечитаемой датой при заданном диапазоне отбрасываются; без границ
    возвращаются все строки (их всё равно отфильтрует summarize_listening).
    """
    rows = [row for row in (rows or []) if isinstance(row, dict)]
    start = _as_date(start_date)
    end = _as_date(end_date)
    if start is not None and end is not None and start > end:
        start, end = end, start
    if start is None and end is None:
        return rows
    out: list[dict] = []
    for row in rows:
        moment = parse_event_moment(row.get("created_at"))
        if moment is None:
            continue
        moment_date = moment.date()
        if start is not None and moment_date < start:
            continue
        if end is not None and moment_date > end:
            continue
        out.append(row)
    return out


def listening_date_bounds(rows) -> tuple:
    """Самый ранний и самый поздний день прослушиваний: (date|None, date|None)."""
    dates = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        moment = parse_event_moment(row.get("created_at"))
        if moment is not None:
            dates.append(moment.date())
    if not dates:
        return None, None
    return min(dates), max(dates)


def summarize_artist(rows, artist: str) -> dict:
    """Карточка артиста по строкам прослушиваний: первое прослушивание,
    всего времени/прослушиваний, уникальные треки и самый частый трек."""
    key = str(artist or "").strip().casefold()
    plays = 0
    total_ms = 0
    first_at = None
    last_at = None
    tracks: dict[str, list[int]] = {}
    spellings: dict[str, int] = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        display = str(row.get("artist") or "").strip()
        if not display or display.casefold() != key:
            continue
        moment = parse_event_moment(row.get("created_at"))
        if moment is None:
            continue
        played_ms = max(0, int(row.get("played_ms") or 0))
        plays += 1
        total_ms += played_ms
        if first_at is None or moment < first_at:
            first_at = moment
        if last_at is None or moment > last_at:
            last_at = moment
        spellings[display] = spellings.get(display, 0) + 1
        title = str(row.get("title") or "").strip() or str(row.get("track_id") or "—")
        agg = tracks.setdefault(title, [0, 0])
        agg[0] += 1
        agg[1] += played_ms
    if spellings:
        display_name = sorted(spellings.items(), key=lambda item: (-item[1], item[0]))[
            0
        ][0]
    else:
        display_name = str(artist or "").strip() or "—"
    ordered = sorted(
        ((title, counts[0], counts[1]) for title, counts in tracks.items()),
        key=lambda item: (-item[1], -item[2], item[0]),
    )
    return {
        "artist": display_name,
        "plays": plays,
        "total_ms": total_ms,
        "first_at": first_at,
        "last_at": last_at,
        "unique_tracks": len(tracks),
        "top_track": ordered[0] if ordered else None,
        "tracks": ordered[:10],
    }


def format_event_date(moment) -> str:
    """datetime -> «21.12.2026» (для карточки артиста)."""
    if moment is None:
        return "—"
    try:
        return moment.strftime("%d.%m.%Y")
    except (AttributeError, ValueError):
        return "—"


class EventLog:
    """Журнал прослушиваний в SQLite: сигналы для «Моей волны»."""

    def __init__(self, db_path: Path) -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self):
        import sqlite3

        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_db(self) -> None:
        with self._connect() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    track_id TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    artist TEXT NOT NULL DEFAULT '',
                    tags TEXT NOT NULL DEFAULT '',
                    action TEXT NOT NULL,
                    played_ms INTEGER NOT NULL DEFAULT 0,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_track ON events(track_id)"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_created ON events(created_at)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)"
            )
            # миграция старой базы: откуда пришёл трек (mix:/artist:/tag:)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(events)")}
            if "via" not in columns:
                db.execute("ALTER TABLE events ADD COLUMN via TEXT")

    @staticmethod
    def now() -> str:
        import datetime

        return datetime.datetime.now().isoformat(timespec="seconds")

    def _insert(
        self,
        db,
        song: Song,
        action: str,
        played_ms: int,
        duration_ms: int,
        created_at: str,
        via: str = "",
    ) -> int:
        cursor = db.execute(
            """
            INSERT INTO events (track_id, source, kind, title, artist, tags,
                                action, played_ms, duration_ms, created_at, via)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                song.track_id,
                song.source,
                song.kind,
                song.title,
                song.artist_norm,
                ",".join(song.tags),
                action,
                int(played_ms),
                int(duration_ms),
                created_at,
                via or None,
            ),
        )
        return int(cursor.lastrowid or 0)

    def start(self, song: Song, duration_ms: int = 0, via: str = "") -> int:
        """Начало прослушивания: возвращает id события для finish()."""
        with self._connect() as db:
            return self._insert(db, song, "play", 0, duration_ms, self.now(), via)

    def finish(self, event_id: int, played_ms: int, action: str = "") -> None:
        """Итог прослушивания: сколько сыграно и чем закончилось."""
        if not event_id:
            return
        played = max(0, int(played_ms))
        with self._connect() as db:
            row = db.execute(
                "SELECT duration_ms FROM events WHERE id = ?", (event_id,)
            ).fetchone()
            duration = int(row["duration_ms"] if row else 0)
            if not action:
                if duration and played >= duration * 0.9:
                    action = "complete"
                elif played < 30000:
                    action = "skip"
                else:
                    action = "play"
            db.execute(
                "UPDATE events SET played_ms = ?, action = ? WHERE id = ?",
                (played, action, event_id),
            )

    def add(
        self, song: Song, action: str, played_ms: int = 0, duration_ms: int = 0
    ) -> None:
        """Отдельное событие: like, dislike, repeat и т.п."""
        with self._connect() as db:
            self._insert(db, song, action, played_ms, duration_ms, self.now())

    def add_at(self, song: Song, action: str, created_at: str) -> None:
        """Событие с явной меткой времени (слияние синхронизации сохраняет порядок)."""
        with self._connect() as db:
            self._insert(db, song, action, 0, 0, created_at or self.now())

    def counts(self) -> dict[str, int]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT action, COUNT(*) AS n FROM events GROUP BY action"
            ).fetchall()
        return {str(row["action"]): int(row["n"]) for row in rows}

    def listening_rows(self) -> list[dict]:
        """Сырые прослушивания (play/complete/skip) для аналитики."""
        with self._connect() as db:
            rows = db.execute(
                """
                SELECT track_id, source, title, artist, action, played_ms, created_at
                FROM events
                WHERE action IN ('play', 'complete', 'skip')
                ORDER BY created_at
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def import_seed(self, liked: list[Song], history: list[Song]) -> int:
        """Один раз переносит старые лайки и историю в журнал."""
        with self._connect() as db:
            marker = db.execute(
                "SELECT value FROM meta WHERE key = 'seeded'"
            ).fetchone()
            if marker is not None:
                return 0
            stamp = self.now()
            added = 0
            for song in liked:
                self._insert(db, song, "like", 0, 0, stamp)
                added += 1
            for song in history:
                self._insert(db, song, "play", 0, 0, stamp)
                added += 1
            db.execute("INSERT INTO meta (key, value) VALUES ('seeded', ?)", (stamp,))
            return added


def compute_energy_envelope(
    pcm: bytes, sample_rate: int, window_sec: float = ENVELOPE_WINDOW
) -> list[float]:
    """RMS-громкость PCM (s16le, моно) по окнам, нормализованная в 0..1."""
    import array
    import math

    if not pcm or sample_rate <= 0 or window_sec <= 0:
        return []
    samples = array.array("h")
    usable = len(pcm) - (len(pcm) % 2)
    samples.frombytes(pcm[:usable])
    if sys.byteorder == "big":  # pragma: no cover
        samples.byteswap()
    window = max(1, int(sample_rate * window_sec))
    out: list[float] = []
    for start in range(0, len(samples), window):
        chunk = samples[start : start + window]
        if not chunk:
            break
        acc = 0
        for value in chunk:
            acc += value * value
        out.append(math.sqrt(acc / len(chunk)))
    peak = max(out) if out else 0.0
    if peak <= 0:
        return [0.0 for _ in out]
    return [min(1.0, value / peak) for value in out]


def compute_onset_envelope(energy: list[float], decay: float = 0.5) -> list[float]:
    """Фронты громкости (акценты бита): положительный прирост энергии."""
    if not energy:
        return []
    diffs = [
        max(0.0, value - (energy[i - 1] if i else 0.0))
        for i, value in enumerate(energy)
    ]
    peak = max(diffs)
    if peak <= 0:
        return [0.0 for _ in diffs]
    smoothed: list[float] = []
    carry = 0.0
    for value in diffs:
        carry = max(value / peak, carry * decay)
        smoothed.append(carry)
    return smoothed


def envelope_value_at(
    envelope: list[float], position_ms: int, window_sec: float = ENVELOPE_WINDOW
) -> float:
    """Значение огибающей в позиции воспроизведения (мс)."""
    if not envelope or position_ms < 0 or window_sec <= 0:
        return 0.0
    index = int(position_ms / 1000 / window_sec)
    if index < 0 or index >= len(envelope):
        return 0.0
    return envelope[index]


def lyrics_to_lines(data) -> tuple[str, list[tuple[float, str]]]:
    """Разобрать ответ ytmusicapi.get_lyrics в (текст, [(секунды, строка)])."""
    if not isinstance(data, dict):
        return "", []
    raw = data.get("lyrics")
    if isinstance(raw, str):
        return raw.strip(), []
    if not isinstance(raw, list):
        return "", []
    all_lines: list[str] = []
    timed: list[tuple[float, str]] = []
    for line in raw:
        if isinstance(line, dict):
            text = str(line.get("text", ""))
            start = line.get("start_time")
        else:
            text = str(getattr(line, "text", ""))
            start = getattr(line, "start_time", None)
        text = text.strip()
        if not text:
            continue
        all_lines.append(text)
        if start is not None:
            # ytmusicapi отдаёт время в миллисекундах
            timed.append((float(start) / 1000.0, text))
    if timed:
        timed.sort(key=lambda item: item[0])
        return "\n".join(text for _, text in timed), timed
    return "\n".join(all_lines), []


def active_lyric_index(timed: list[tuple[float, str]], position_ms: int) -> int:
    """Индекс текущей строки синхронного текста (-1, если ещё рано)."""
    if not timed or position_ms < 0:
        return -1
    pos = position_ms / 1000.0
    index = -1
    for i, (start, _) in enumerate(timed):
        if start <= pos:
            index = i
        else:
            break
    return index


LOCAL_PLAYABLE = (".mp3", ".ogg", ".wav")
LOCAL_AUDIO_EXTS = {".mp3", ".ogg", ".wav", ".flac", ".m4a", ".opus", ".aac"}


def safe_filename(text: str, limit: int = 120) -> str:
    """Безопасное имя файла, сохраняющее кириллицу и пробелы."""
    import re

    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", text or "").strip(" .")
    return cleaned[:limit] or "media"


def safe_name(text: str, limit: int = 120) -> str:
    """Безопасное имя файла из произвольной строки."""
    import re

    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", text or "").strip("_")
    return cleaned[:limit] or "track"


def splitter_proportions(sizes: list[int]) -> list[float]:
    """Размеры панелей -> доли (чтобы пропорции не зависели от размера окна)."""
    total = sum(max(0, int(x)) for x in sizes)
    if total <= 0:
        return []
    return [round(max(0, int(x)) / total, 4) for x in sizes]


def proportions_to_sizes(proportions: list[float], total: int) -> list[int]:
    """Доли -> размеры панелей под текущую высоту/ширину."""
    if not proportions or total <= 0:
        return []
    sizes = [max(1, int(total * p)) for p in proportions]
    return sizes


_ICON_CACHE: dict[tuple, QPixmap] = {}


def _screen_dpr() -> float:
    """Масштаб экрана Windows (125%, 150%...) для чётких иконок."""
    app = QApplication.instance()
    screen = app.primaryScreen() if app is not None else None
    try:
        return max(1.0, float(screen.devicePixelRatio())) if screen else 1.0
    except Exception:
        return 1.0


def draw_icon(
    kind: str,
    size: int = 20,
    color: str = "#ffffff",
    dpr: Optional[float] = None,
) -> QPixmap:
    """Векторная монохромная иконка (рисуется QPainter-ом вместо эмодзи)."""
    scale = _screen_dpr() if dpr is None else max(1.0, float(dpr))
    key = (kind, size, color, round(scale, 2))
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached
    pm = QPixmap(round(size * scale), round(size * scale))
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    col = QColor(color)
    pen = QPen(col)
    pen.setWidthF(max(1.3, size * scale / 12))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    u = float(size) * scale

    def pt(x: float, y: float) -> QPointF:
        return QPointF(x * u, y * u)

    def poly(points: list[tuple[float, float]], fill: bool = True) -> None:
        if fill:
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon([pt(x, y) for x, y in points])
        if fill:
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)

    if kind in ("play", "pause", "stop"):
        if kind == "play":
            poly([(0.34, 0.22), (0.78, 0.5), (0.34, 0.78)])
        elif kind == "pause":
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(0.3 * u, 0.24 * u, 0.13 * u, 0.52 * u), 2, 2)
            p.drawRoundedRect(QRectF(0.57 * u, 0.24 * u, 0.13 * u, 0.52 * u), 2, 2)
        else:
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(0.3 * u, 0.3 * u, 0.4 * u, 0.4 * u), 2, 2)
    elif kind in ("prev", "next"):
        if kind == "next":
            poly([(0.3, 0.25), (0.64, 0.5), (0.3, 0.75)])
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(0.67 * u, 0.25 * u, 0.07 * u, 0.5 * u), 2, 2)
        else:
            poly([(0.7, 0.25), (0.36, 0.5), (0.7, 0.75)])
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(0.26 * u, 0.25 * u, 0.07 * u, 0.5 * u), 2, 2)
    elif kind in ("heart", "heart_filled"):
        heart = QPainterPath()
        heart.moveTo(pt(0.5, 0.82))
        heart.cubicTo(pt(0.08, 0.56), pt(0.15, 0.16), pt(0.5, 0.35))
        heart.cubicTo(pt(0.85, 0.16), pt(0.92, 0.56), pt(0.5, 0.82))
        if kind == "heart_filled":
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
        p.drawPath(heart)
    elif kind == "book":
        p.setBrush(QBrush(col))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(pt(0.22, 0.18), pt(0.5, 0.82)), 0.03 * u, 0.03 * u)
        p.drawRoundedRect(QRectF(pt(0.5, 0.18), pt(0.78, 0.82)), 0.03 * u, 0.03 * u)
    elif kind == "bell":
        p.setBrush(QBrush(col))
        p.setPen(Qt.PenStyle.NoPen)
        bell = QPainterPath()
        bell.moveTo(pt(0.5, 0.12))
        bell.cubicTo(pt(0.32, 0.16), pt(0.26, 0.34), pt(0.26, 0.52))
        bell.lineTo(pt(0.18, 0.66))
        bell.lineTo(pt(0.82, 0.66))
        bell.lineTo(pt(0.74, 0.52))
        bell.cubicTo(pt(0.74, 0.34), pt(0.68, 0.16), pt(0.5, 0.12))
        bell.closeSubpath()
        p.drawPath(bell)
        p.drawEllipse(QRectF(pt(0.42, 0.7), pt(0.58, 0.84)))
    elif kind == "thumb_down":
        p.drawRoundedRect(QRectF(0.18 * u, 0.22 * u, 0.2 * u, 0.34 * u), 2, 2)
        thumb = QPainterPath()
        thumb.moveTo(pt(0.42, 0.56))
        thumb.lineTo(pt(0.58, 0.82))
        thumb.lineTo(pt(0.72, 0.56))
        thumb.lineTo(pt(0.72, 0.22))
        thumb.lineTo(pt(0.42, 0.22))
        thumb.closeSubpath()
        p.drawPath(thumb)
    elif kind in ("volume", "mute"):
        p.setBrush(QBrush(col))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(
            [
                pt(0.14, 0.38),
                pt(0.3, 0.38),
                pt(0.48, 0.22),
                pt(0.48, 0.78),
                pt(0.3, 0.62),
                pt(0.14, 0.62),
            ]
        )
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if kind == "volume":
            p.drawArc(QRectF(0.4 * u, 0.32 * u, 0.34 * u, 0.36 * u), -60 * 16, 120 * 16)
            p.drawArc(QRectF(0.3 * u, 0.22 * u, 0.54 * u, 0.56 * u), -60 * 16, 120 * 16)
        else:
            p.drawLine(pt(0.62, 0.38), pt(0.82, 0.62))
            p.drawLine(pt(0.82, 0.38), pt(0.62, 0.62))
    elif kind == "cc":
        p.drawRoundedRect(QRectF(0.12 * u, 0.25 * u, 0.76 * u, 0.5 * u), 3, 3)
        font = QFont()
        font.setPixelSize(max(6, int(0.22 * u)))
        font.setBold(True)
        p.setFont(font)
        p.drawText(QRectF(0, 0.25 * u, u, 0.5 * u), Qt.AlignmentFlag.AlignCenter, "CC")
    elif kind == "comment":
        p.drawRoundedRect(QRectF(0.14 * u, 0.16 * u, 0.72 * u, 0.52 * u), 4, 4)
        poly([(0.3, 0.68), (0.3, 0.88), (0.52, 0.68)], fill=False)
        p.drawLine(pt(0.26, 0.34), pt(0.74, 0.34))
        p.drawLine(pt(0.26, 0.5), pt(0.62, 0.5))
    elif kind == "gear":
        import math

        p.drawEllipse(QPointF(0.5 * u, 0.5 * u), 0.13 * u, 0.13 * u)
        for i in range(8):
            ang = i * math.pi / 4
            p.drawLine(
                pt(0.5 + 0.21 * math.cos(ang), 0.5 + 0.21 * math.sin(ang)),
                pt(0.5 + 0.31 * math.cos(ang), 0.5 + 0.31 * math.sin(ang)),
            )
    elif kind in ("expand", "compress"):
        inset = 0.34 if kind == "compress" else 0.16
        sign = -1 if kind == "compress" else 1
        for cx, cy, dx, dy in (
            (inset, inset, 1, 1),
            (1 - inset, inset, -1, 1),
            (inset, 1 - inset, 1, -1),
            (1 - inset, 1 - inset, -1, -1),
        ):
            p.drawLine(pt(cx, cy), pt(cx + sign * dx * 0.18, cy))
            p.drawLine(pt(cx, cy), pt(cx, cy + sign * dy * 0.18))
    elif kind in ("repeat", "repeat_one"):
        # две стрелки по кругу: читается как повтор, а не «C»
        p.drawLine(pt(0.26, 0.34), pt(0.62, 0.34))
        poly([(0.56, 0.26), (0.72, 0.34), (0.56, 0.42)])
        p.drawLine(pt(0.74, 0.66), pt(0.38, 0.66))
        poly([(0.44, 0.58), (0.28, 0.66), (0.44, 0.74)])
        if kind == "repeat_one":
            font = QFont()
            font.setPixelSize(max(6, int(0.28 * u)))
            font.setBold(True)
            p.setFont(font)
            p.drawText(QRectF(0, 0, u, u), Qt.AlignmentFlag.AlignCenter, "1")
    elif kind == "theater":
        # широкий экран и полоса плеера снизу: театр, а не полный экран
        p.drawRoundedRect(QRectF(0.10 * u, 0.16 * u, 0.80 * u, 0.48 * u), 2, 2)
        p.drawLine(pt(0.10, 0.80), pt(0.90, 0.80))
    elif kind == "shuffle":
        # пересекающиеся линии с наконечниками на концах
        p.drawLine(pt(0.2, 0.3), pt(0.56, 0.68))
        poly([(0.48, 0.7), (0.64, 0.72), (0.6, 0.56)])
        p.drawLine(pt(0.2, 0.7), pt(0.56, 0.32))
        poly([(0.48, 0.3), (0.64, 0.28), (0.6, 0.44)])
    elif kind == "mic":
        p.drawRoundedRect(
            QRectF(0.38 * u, 0.16 * u, 0.24 * u, 0.36 * u), 0.12 * u, 0.12 * u
        )
        p.drawArc(QRectF(0.26 * u, 0.32 * u, 0.48 * u, 0.38 * u), 180 * 16, 180 * 16)
        p.drawLine(pt(0.5, 0.7), pt(0.5, 0.84))
    elif kind == "film":
        p.drawRoundedRect(QRectF(0.14 * u, 0.24 * u, 0.72 * u, 0.52 * u), 2, 2)
        p.setBrush(QBrush(col))
        p.setPen(Qt.PenStyle.NoPen)
        for x in (0.2, 0.72):
            for y in (0.3, 0.47, 0.64):
                p.drawRect(QRectF(x * u, y * u, 0.07 * u, 0.07 * u))
    elif kind == "folder":
        folder = QPainterPath()
        folder.moveTo(pt(0.14, 0.3))
        folder.lineTo(pt(0.4, 0.3))
        folder.lineTo(pt(0.46, 0.38))
        folder.lineTo(pt(0.86, 0.38))
        folder.lineTo(pt(0.86, 0.74))
        folder.lineTo(pt(0.14, 0.74))
        folder.closeSubpath()
        p.drawPath(folder)
    elif kind == "radio":
        p.setBrush(QBrush(col))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(0.5 * u, 0.56 * u), 0.09 * u, 0.09 * u)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(0.26 * u, 0.32 * u, 0.48 * u, 0.48 * u), 140 * 16, 260 * 16)
        p.drawArc(QRectF(0.14 * u, 0.2 * u, 0.72 * u, 0.72 * u), 140 * 16, 260 * 16)
        p.drawLine(pt(0.38, 0.3), pt(0.68, 0.16))
    elif kind == "search":
        p.drawEllipse(QPointF(0.44 * u, 0.44 * u), 0.22 * u, 0.22 * u)
        p.drawLine(pt(0.6, 0.6), pt(0.82, 0.82))
    elif kind == "clock":
        p.drawEllipse(QPointF(0.5 * u, 0.5 * u), 0.34 * u, 0.34 * u)
        p.drawLine(pt(0.5, 0.3), pt(0.5, 0.52))
        p.drawLine(pt(0.5, 0.52), pt(0.66, 0.6))
    elif kind == "close":
        p.drawLine(pt(0.3, 0.3), pt(0.7, 0.7))
        p.drawLine(pt(0.7, 0.3), pt(0.3, 0.7))
    elif kind == "minus":
        p.drawLine(pt(0.28, 0.5), pt(0.72, 0.5))
    elif kind == "plus":
        p.drawLine(pt(0.28, 0.5), pt(0.72, 0.5))
        p.drawLine(pt(0.5, 0.28), pt(0.5, 0.72))
    elif kind == "save":
        p.drawLine(pt(0.5, 0.14), pt(0.5, 0.54))
        p.drawLine(pt(0.34, 0.38), pt(0.5, 0.56))
        p.drawLine(pt(0.66, 0.38), pt(0.5, 0.56))
        p.drawLine(pt(0.2, 0.62), pt(0.2, 0.84))
        p.drawLine(pt(0.2, 0.84), pt(0.8, 0.84))
        p.drawLine(pt(0.8, 0.84), pt(0.8, 0.62))
    elif kind == "sliders":
        # три ползунка - понятнее шестерёнки на маленьком размере
        for y, knob in ((0.3, 0.62), (0.5, 0.36), (0.7, 0.54)):
            p.drawLine(pt(0.18, y), pt(0.82, y))
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(knob * u, y * u), 0.07 * u, 0.07 * u)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
    elif kind == "mix":
        p.drawEllipse(QPointF(0.38 * u, 0.5 * u), 0.2 * u, 0.2 * u)
        p.drawEllipse(QPointF(0.62 * u, 0.5 * u), 0.2 * u, 0.2 * u)
    elif kind == "note":
        p.setBrush(QBrush(col))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(0.34 * u, 0.72 * u), 0.12 * u, 0.09 * u)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(pt(0.45, 0.71), pt(0.45, 0.24))
        p.drawLine(pt(0.45, 0.24), pt(0.72, 0.32))
        p.drawLine(pt(0.72, 0.32), pt(0.72, 0.52))
        p.setBrush(QBrush(col))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(0.61 * u, 0.55 * u), 0.11 * u, 0.08 * u)
    elif kind == "info":
        # заливной значок: буква «i» вырезана из круга (виден фон кнопки)
        p.setBrush(QBrush(col))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(0.5 * u, 0.5 * u), 0.34 * u, 0.34 * u)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        p.drawEllipse(QPointF(0.5 * u, 0.28 * u), 0.055 * u, 0.055 * u)
        p.drawRoundedRect(
            QRectF(0.462 * u, 0.41 * u, 0.076 * u, 0.3 * u), 0.03 * u, 0.03 * u
        )
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    elif kind == "dots":
        p.setBrush(QBrush(col))
        p.setPen(Qt.PenStyle.NoPen)
        for x in (0.26, 0.5, 0.74):
            p.drawEllipse(QPointF(x * u, 0.5 * u), 0.07 * u, 0.07 * u)
    elif kind == "youtube":
        p.drawRoundedRect(
            QRectF(0.12 * u, 0.26 * u, 0.76 * u, 0.48 * u), 0.12 * u, 0.12 * u
        )
        poly([(0.42, 0.38), (0.62, 0.5), (0.42, 0.62)])
    elif kind == "home":
        p.drawLine(pt(0.18, 0.5), pt(0.5, 0.2))
        p.drawLine(pt(0.5, 0.2), pt(0.82, 0.5))
        p.drawLine(pt(0.28, 0.46), pt(0.28, 0.8))
        p.drawLine(pt(0.72, 0.46), pt(0.72, 0.8))
        p.drawLine(pt(0.28, 0.8), pt(0.72, 0.8))
        p.drawLine(pt(0.44, 0.8), pt(0.44, 0.6))
        p.drawLine(pt(0.44, 0.6), pt(0.56, 0.6))
        p.drawLine(pt(0.56, 0.6), pt(0.56, 0.8))
    elif kind == "library":
        for x in (0.24, 0.42, 0.6):
            p.drawLine(pt(x, 0.22), pt(x, 0.78))
        p.drawLine(pt(0.72, 0.28), pt(0.84, 0.75))
        p.drawLine(pt(0.2, 0.8), pt(0.86, 0.8))
    p.end()
    _ICON_CACHE[key] = pm
    return pm


_ICON_BUTTONS: dict[int, tuple] = {}


def set_button_icon(
    button: QPushButton, kind: str, size: int, color: str = "#ffffff"
) -> None:
    """Ставит иконку с учётом DPI экрана, на котором находится кнопка."""
    dpr = 1.0
    try:
        screen = button.screen()
        if screen is not None:
            dpr = max(1.0, float(screen.devicePixelRatio()))
    except Exception:
        pass
    button.setIconSize(QSize(size, size))
    effective_color = color
    if _THEME_LIGHT and color.lower() in ("#ffffff", "#fff", "white"):
        css = button.styleSheet()
        if "qlineargradient" not in css and "#f43f5e" not in css:
            effective_color = "#26262e"
    button.setIcon(QIcon(draw_icon(kind, size, effective_color, dpr)))
    _ICON_BUTTONS[id(button)] = (button, kind, size, color)


def refresh_all_icons() -> None:
    """Перерисовывает иконки после смены монитора/масштаба (кэш по DPR)."""
    _ICON_CACHE.clear()
    for key, (button, kind, size, color) in list(_ICON_BUTTONS.items()):
        try:
            set_button_icon(button, kind, size, color)
        except RuntimeError:
            _ICON_BUTTONS.pop(key, None)


class IconButton(QPushButton):
    """Круглая кнопка с векторной иконкой вместо эмодзи."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._icon_size = 18
        self._icon_color = "#ffffff"

    def configure(self, icon_size: int = 18, color: str = "#ffffff") -> "IconButton":
        self._icon_size = icon_size
        self._icon_color = color
        self.setIconSize(QSize(icon_size, icon_size))
        return self

    def set_icon(self, kind: str, color: Optional[str] = None) -> None:
        self.setIcon(QIcon(draw_icon(kind, self._icon_size, color or self._icon_color)))


def style_round_button(
    button: QPushButton,
    diameter: int,
    background: str = "rgba(255,255,255,0.08)",
    hover: str = "rgba(255,255,255,0.20)",
    checked: str = "#ff2d55",
) -> None:
    """Круглая кнопка-иконка в стиле мобильного плеера."""
    button.setFixedSize(diameter, diameter)
    button.setStyleSheet(
        f"""
        QPushButton {{ background: {background}; border: none;
                       border-radius: {diameter // 2}px; padding: 0; }}
        QPushButton:hover {{ background: {hover}; }}
        QPushButton:checked {{ background: {checked}; }}
        """
    )


_THUMB_CACHE_DIR: Optional[Path] = None


def _thumb_cache_dir() -> Path:
    global _THUMB_CACHE_DIR
    if _THUMB_CACHE_DIR is None:
        folder = _app_data_dir() / "thumb_cache"
        folder.mkdir(parents=True, exist_ok=True)
        _THUMB_CACHE_DIR = folder
    return _THUMB_CACHE_DIR


def cover_letter(title: str) -> str:
    """Буква для заглушки обложки (не цифра из начала названия)."""
    for ch in title or "":
        if ch.isalnum() and not ch.isdigit():
            return ch.upper()
    return ((title or "?")[:1].upper()) or "?"


def youtube_thumb_url(song: Song) -> str:
    """Стандартное превью YouTube по id ролика (есть почти всегда)."""
    vid = song.video_id
    if (
        song.source == "youtube"
        and vid
        and not vid.startswith(("url:", "tv:", "radio:", "localvideo:"))
    ):
        return f"https://img.youtube.com/vi/{vid}/mqdefault.jpg"
    return ""


def thumbnail_url(song: Song) -> str:
    """Ссылка на превью: сохранённая у трека или стандартная у YouTube."""
    return song.thumbnail or youtube_thumb_url(song)


LOCAL_COVER_EXTS = (
    ".mp3",
    ".m4a",
    ".flac",
    ".ogg",
    ".opus",
    ".wav",
    ".webm",
    ".mp4",
    ".mkv",
)


def local_thumb_url(song: Song) -> str:
    """Псевдо-URL обложки, вшитой в локальный файл (её достанет ThumbnailLoader)."""
    if song.source != "local" or not song.source_url:
        return ""
    if Path(song.source_url).suffix.lower() not in LOCAL_COVER_EXTS:
        return ""
    return f"file:{song.source_url}"


def rounded_pixmap(image, size: int, radius: int = 8) -> QPixmap:
    """Квадратная обложка со скруглёнными углами."""
    if image is None or image.isNull():
        return QPixmap()
    scaled = QPixmap.fromImage(image).scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, size, size), radius, radius)
    painter.setClipPath(clip)
    painter.drawPixmap(
        (size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled
    )
    painter.end()
    return out


def _extract_embedded_cover(source: str, target: Path) -> QImage:
    """Достаёт вшитую обложку (или первый кадр) локального файла через ffmpeg."""
    exe = _ffmpeg_exe()
    if not exe or not Path(source).exists():
        return QImage()
    temp = target.with_name(target.stem + ".cover.jpg")
    try:
        subprocess.run(
            [
                exe,
                "-y",
                "-v",
                "error",
                "-i",
                source,
                "-map",
                "0:v:0",
                "-frames:v",
                "1",
                str(temp),
            ],
            check=True,
            creationflags=_hidden_process_flags(),
        )
    except Exception:
        return QImage()
    image = QImage(str(temp)) if temp.exists() else QImage()
    if not image.isNull():
        image.save(str(target), "PNG")
    with contextlib.suppress(OSError):
        temp.unlink()
    return image


class ThumbnailLoader(QObject):
    """Фоновая загрузка обложек с дисковым кэшем (одна на приложение)."""

    loaded = pyqtSignal(str, object)  # url, QImage | None

    def __init__(self, enabled: bool = True) -> None:
        super().__init__()
        self._queue: list[str] = []
        self._queued: set[str] = set()
        self._lock = threading.Lock()
        self.enabled = enabled
        if enabled:
            threading.Thread(target=self._run, daemon=True).start()

    def request(self, url: str) -> None:
        if not url or not self.enabled:
            return
        with self._lock:
            if url in self._queued:
                return
            self._queued.add(url)
            self._queue.append(url)

    def _run(self) -> None:
        import hashlib

        while True:
            with self._lock:
                url = self._queue.pop(0) if self._queue else ""
            if not url:
                time.sleep(0.05)
                continue
            image = None
            name = hashlib.sha1(url.encode("utf-8")).hexdigest() + ".png"
            cached = _thumb_cache_dir() / name
            if cached.exists():
                image = QImage(str(cached))
                if image.isNull():
                    cached.unlink(missing_ok=True)  # битый кэш - качаем заново
            if image is None or image.isNull():
                if url.startswith("file:"):
                    # обложка вшита в локальный файл - достаём её ffmpeg
                    image = _extract_embedded_cover(url[5:], cached)
                else:
                    # сеть бывает нестабильной: несколько попыток вместо одной
                    for attempt in range(3):
                        try:
                            response = http_session().get(url, timeout=(5, 10))
                            response.raise_for_status()
                            image = QImage.fromData(response.content)
                            if not image.isNull():
                                # формат задаём явно: по суффиксу Qt его не угадает
                                image.save(str(cached), "PNG")
                                break
                        except Exception:
                            image = None
                        time.sleep(0.4 * (attempt + 1))
            with self._lock:
                self._queued.discard(url)
            try:
                self.loaded.emit(
                    url, image if image is not None and not image.isNull() else None
                )
            except RuntimeError:
                return  # приложение закрывается, Qt-объект уже удалён


_THUMB_LOADER: Optional[ThumbnailLoader] = None


def thumbnail_loader() -> ThumbnailLoader:
    global _THUMB_LOADER
    if _THUMB_LOADER is None:
        # в headless-режиме (тесты) картинки не качаем
        app = QApplication.instance()
        offline = app is not None and app.platformName() == "offscreen"
        _THUMB_LOADER = ThumbnailLoader(enabled=not offline)
    return _THUMB_LOADER


def format_duration(seconds) -> str:
    """Секунды -> "м:сс" (пустая строка, если неизвестно)."""
    try:
        total = int(seconds or 0)
    except (TypeError, ValueError):
        return ""
    if total <= 0:
        return ""
    return f"{total // 60}:{total % 60:02d}"


def parse_radio_stations(raw) -> list[dict]:
    """Нормализует ответ radio-browser в список станций."""
    stations: list[dict] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        url = item.get("url_resolved") or item.get("url")
        name = (item.get("name") or "").strip()
        if not url or not name:
            continue
        try:
            bitrate = int(item.get("bitrate") or 0)
        except (TypeError, ValueError):
            bitrate = 0
        if 0 < bitrate < 64:
            continue
        lowered = url.lower()
        # HLS-плейлисты отсекаем; остальное проверит живая проверка потока
        if ".m3u8" in lowered or "hls" in lowered:
            continue
        stations.append(
            {
                "name": name,
                "url": url,
                "tags": item.get("tags") or "",
                "country": item.get("country") or "",
                "favicon": item.get("favicon") or "",
            }
        )
    return stations


def radio_stations_url(country: str = "", limit: int = 100) -> str:
    """URL каталога radio-browser (без ключей)."""
    base = "https://de1.api.radio-browser.info/json"
    if country:
        country_q = requests.utils.quote(country)
        return (
            f"{base}/stations/bycountry/{country_q}"
            f"?limit={limit}&order=clickcount&reverse=true&hidebroken=true"
        )
    return f"{base}/stations/topclick/{limit}?hidebroken=true"


def fetch_radio_stations(limit: int = 100, country: str = "") -> list[dict]:
    """Бесплатный каталог интернет-радио (radio-browser, без ключей)."""
    resp = http_session().get(
        radio_stations_url(country, limit),
        headers={"User-Agent": "YouTubeMusicWidget/1.0"},
        timeout=15,
    )
    resp.raise_for_status()
    return parse_radio_stations(resp.json())


def merge_stations(*groups) -> list[dict]:
    """Объединяет списки станций без дублей по URL."""
    seen: set[str] = set()
    merged: list[dict] = []
    for group in groups:
        for station in group or []:
            url = station.get("url")
            if not url or url in seen:
                continue
            seen.add(url)
            merged.append(station)
    return merged


def probe_station(url: str, timeout: float = 5) -> bool:
    """Проверяет, что станция реально отдаёт аудио."""
    try:
        direct = resolve_radio_url(url)
        resp = http_session().get(
            direct,
            stream=True,
            timeout=(3, timeout),
            headers={"User-Agent": "YouTubeMusicWidget/1.0"},
        )
        with resp:
            if resp.status_code >= 400:
                return False
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if ctype and not any(
                token in ctype
                for token in ("audio", "mpeg", "ogg", "octet-stream", "aac")
            ):
                return False
            return bool(next(resp.iter_content(2048), b""))
    except Exception:
        return False


def alive_stations(
    stations: list[dict], probe=None, workers: int = 12, limit: int = 0
) -> list[dict]:
    """Оставляет только станции, которые отвечают аудио-потоком.

    limit > 0: останавливается, как только наберется limit живых
    (пробы идут пачками по workers*2, список может быть с запасом).
    """
    if not stations:
        return []
    check = probe or probe_station
    from concurrent.futures import ThreadPoolExecutor

    if limit and limit > 0:
        alive: list[dict] = []
        idx = 0
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            while len(alive) < limit and idx < len(stations):
                chunk = stations[idx : idx + max(1, workers) * 2]
                idx += len(chunk)
                results = list(pool.map(lambda st: check(st.get("url", "")), chunk))
                alive.extend(st for st, ok in zip(chunk, results, strict=False) if ok)
        return alive[:limit]
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        results = list(pool.map(lambda st: check(st.get("url", "")), stations))
    return [st for st, ok in zip(stations, results, strict=False) if ok]


def fetch_station_catalog(limit_world: int = 40, limit_ru: int = 40) -> list[dict]:
    """Лучшие мировые + российские станции, только живые.

    Запрашиваем с запасом 3x и добираем до limit живых в каждой группе,
    иначе мёртвые/низкобитрейтные выедали список (русских оставалось мало).
    """
    groups: list[list[dict]] = []
    for country, limit in (("", limit_world), ("Russia", limit_ru)):
        try:
            fetched = fetch_radio_stations(limit * 3, country)
        except Exception:
            fetched = []
        groups.append(alive_stations(fetched, limit=limit))
    return merge_stations(*groups)


def scan_audio_files(folder: str) -> list[Path]:
    """Все аудиофайлы в папке (рекурсивно)."""
    root = Path(folder)
    if not root.is_dir():
        return []
    return sorted(
        p
        for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() in LOCAL_AUDIO_EXTS
    )


def songs_from_soundcloud_entries(entries, limit: int = 50) -> list["Song"]:
    """Плоские записи yt-dlp (поиск/сет) -> Song со source=soundcloud."""
    songs: list[Song] = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        url = entry.get("webpage_url") or entry.get("url")
        vid = str(entry.get("id") or url or "")
        if not vid:
            continue
        thumbs = entry.get("thumbnails") or []
        thumb = thumbs[-1]["url"] if thumbs else entry.get("thumbnail")
        title = entry.get("title") or "?"
        artists = entry.get("uploader") or entry.get("channel") or ""
        if title == "?" and url:
            # плоские записи без названий: достаём из slug URL
            # (soundcloud.com/<user>/<slug>)
            parts = [p for p in str(url).split("/") if p]
            if len(parts) >= 2:
                title = parts[-1].replace("-", " ").strip().title() or "?"
                if not artists:
                    artists = parts[-2]
        songs.append(
            Song(
                video_id=vid,
                title=title,
                artists=artists,
                duration=format_duration(entry.get("duration")),
                thumbnail=thumb,
                source="soundcloud",
                source_url=url,
            )
        )
        if len(songs) >= limit:
            break
    return songs


def soundcloud_search(query: str, limit: int = 15) -> list["Song"]:
    """Поиск треков на SoundCloud через yt-dlp (без аккаунта)."""
    if not _HAS_YTDLP:
        raise RuntimeError("yt-dlp не установлен")
    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "noprogress": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"scsearch{limit}:{query}", download=False)
    return songs_from_soundcloud_entries(info.get("entries") or [], limit)


def _parse_soundcloud_sets(info: dict, limit: int = 40) -> list[dict]:
    """Flat-выдача soundcloud/sets -> подборки (чистая функция для фикстурных тестов)."""
    picks: list[dict] = []
    for entry in (info or {}).get("entries") or []:
        if not isinstance(entry, dict):
            continue
        url = entry.get("webpage_url") or entry.get("url") or ""
        title = str(entry.get("title") or "").strip()
        if not url or not title:
            continue
        thumbs = entry.get("thumbnails") or []
        thumb = thumbs[-1]["url"] if thumbs else entry.get("thumbnail")
        picks.append(
            {
                "id": f"soundcloud-set:{url}",
                "title": title,
                "thumbnail": thumb,
                "byline": "SoundCloud",
                "source": "soundcloud",
                "load_id": url,
            }
        )
        if len(picks) >= limit:
            break
    return picks


def soundcloud_official_sets(limit: int = 40) -> list[dict]:
    """Официальные подборки SoundCloud: сеты аккаунта soundcloud/sets (yt-dlp).

    При сбое сети/формата отдаётся кэш последнего успешного ответа."""
    cache_path = _app_data_dir() / "picks_cache_soundcloud_sets.json"
    try:
        if not _HAS_YTDLP:
            raise RuntimeError("yt-dlp не установлен")
        opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": True,
            "noprogress": True,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(
                "https://soundcloud.com/soundcloud/sets", download=False
            )
        picks = _parse_soundcloud_sets(info, limit)
        if not picks:
            raise RuntimeError("пустой список сетов SoundCloud")
        try:
            _app_data_dir().mkdir(parents=True, exist_ok=True)
            cache_path.write_text(
                json.dumps(picks, ensure_ascii=False), encoding="utf-8"
            )
        except Exception:
            pass
        return picks
    except Exception as exc:
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            cached = []
        if isinstance(cached, list) and cached:
            log_video(
                f"picks soundcloud: yt-dlp недоступен ({exc}), кэш на {len(cached)}"
            )
            return cached
        raise


def soundcloud_set_songs(url: str, limit: int = 50) -> list["Song"]:
    """Треки одного сета SoundCloud через yt-dlp.

    Полный разбор даёт названия, но падает на DRM-треках сета — поэтому
    ignoreerrors (плохие записи пропускаются). Если полный разбор дал
    пустоту/ошибку — плоский запасной путь (названия доберутся из URL).
    """
    if not _HAS_YTDLP:
        raise RuntimeError("yt-dlp не установлен")
    full_opts = {
        "quiet": True,
        "no_warnings": True,
        "ignoreerrors": True,
        "noprogress": True,
    }
    try:
        with yt_dlp.YoutubeDL(full_opts) as ydl:
            info = ydl.extract_info(url, download=False)
        songs = songs_from_soundcloud_entries(info.get("entries") or [], limit)
        if songs:
            return songs
    except Exception:
        pass
    flat_opts = {**full_opts, "extract_flat": True}
    with yt_dlp.YoutubeDL(flat_opts) as ydl:
        info = ydl.extract_info(url, download=False)
    return songs_from_soundcloud_entries(info.get("entries") or [], limit)


def parse_rutube_results(data, limit: int = 15) -> list["Song"]:
    """Ответ открытого API Rutube -> список треков."""
    songs: list[Song] = []
    items = data.get("results") if isinstance(data, dict) else None
    for item in items or []:
        if not isinstance(item, dict):
            continue
        vid = str(item.get("id") or "")
        if not vid or item.get("is_deleted"):
            continue
        author = item.get("author")
        songs.append(
            Song(
                video_id=vid,
                title=str(item.get("title") or "?"),
                artists=(
                    str(author.get("name") or "")
                    if isinstance(author, dict)
                    else "Rutube"
                ),
                duration=format_duration(item.get("duration")),
                thumbnail=item.get("thumbnail_url"),
                source="rutube",
                source_url=item.get("video_url") or f"https://rutube.ru/video/{vid}/",
                author_id=(
                    str(author.get("id") or "") if isinstance(author, dict) else ""
                ),
            )
        )
        if len(songs) >= limit:
            break
    return songs


def rutube_search(query: str, limit: int = 15) -> list["Song"]:
    """Поиск на Rutube через открытый API (без ключей и аккаунта)."""
    response = http_session().get(
        "https://rutube.ru/api/search/video/",
        params={"query": query, "limit": int(limit)},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=(8, 15),
    )
    response.raise_for_status()
    return parse_rutube_results(response.json(), limit)


def rutube_author_songs(author_id: str, limit: int = 30) -> list["Song"]:
    """Видео автора Rutube: /api/video/person/<id>/ (тот же формат, что поиск)."""
    response = http_session().get(
        f"https://rutube.ru/api/video/person/{author_id}/",
        params={"limit": int(limit)},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=(8, 15),
    )
    response.raise_for_status()
    return parse_rutube_results(response.json(), limit)


def filter_songs_by_author_name(songs: list, name: str) -> list:
    """Точное совпадение автора приоритетнее; иначе весь список как есть."""
    want = name.casefold().strip()
    exact = [
        s
        for s in songs or []
        if str(getattr(s, "artists", "") or "").strip().casefold() == want
    ]
    return exact or list(songs or [])


def parse_rutube_categories(data) -> list[dict]:
    """Ответ /api/video/category/ -> подборки-категории Rutube."""
    picks: list[dict] = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        cid = item.get("id")
        name = str(item.get("name") or "").strip()
        if cid is None or not name:
            continue
        picks.append(
            {
                "id": f"rutube-cat:{cid}",
                "title": name,
                "thumbnail": None,
                "byline": "Rutube",
                "source": "rutube",
                "load_id": str(cid),
            }
        )
    return picks


_RUTUBE_JUNK_CATEGORIES = {
    "недвижимость",
    "строительство и ремонт",
    "сад и огород",
    "религия",
    "эзотерика",
    "охота и рыбалка",
    "бизнес и предпринимательство",
    "техника и оборудование",
    "обзоры и распаковки товаров",
    "дизайн",
    "лайфхаки",
    "политика",
}


def _rutube_balanced_picks(picks: list[dict], limit: int = 30) -> list[dict]:
    """Сбалансированные категории Rutube: музыкальные первыми, мусорные
    (недвижимость, эзотерика, строительство...) выброшены, всего ~30 -
    столько же, сколько подборок YouTube, чтобы меню не тонуло в Rutube.
    Если после фильтра осталось слишком мало (API сменил названия) -
    отдаём исходный список обрезанным до limit.
    """

    def _name(pick: dict) -> str:
        return str(pick.get("title") or "").strip().lower()

    def _music(pick: dict) -> bool:
        name = _name(pick)
        return name == "аудио" or "музык" in name or "клип" in name

    music = [p for p in picks if _music(p)]
    rest = [
        p for p in picks if not _music(p) and _name(p) not in _RUTUBE_JUNK_CATEGORIES
    ]
    balanced = music + rest
    if len(balanced) < 10:
        return picks[:limit]
    return balanced[:limit]


def rutube_categories() -> list[dict]:
    """Все категории Rutube (открытый API, без ключей).

    При сбое сети/формата отдаётся кэш последнего успешного ответа."""
    cache_path = _app_data_dir() / "picks_cache_rutube_categories.json"
    try:
        response = http_session().get(
            "https://rutube.ru/api/video/category/",
            params={"format": "json", "client": "wdp"},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=(8, 15),
        )
        response.raise_for_status()
        data = response.json()
        picks = parse_rutube_categories(data)
        if not picks:
            raise RuntimeError("пустой список категорий Rutube")
        try:
            _app_data_dir().mkdir(parents=True, exist_ok=True)
            cache_path.write_text(
                json.dumps(data, ensure_ascii=False), encoding="utf-8"
            )
        except Exception:
            pass
        return _rutube_balanced_picks(picks)
    except Exception as exc:
        try:
            cached = parse_rutube_categories(
                json.loads(cache_path.read_text(encoding="utf-8"))
            )
        except Exception:
            cached = []
        if cached:
            log_video(f"picks rutube: API недоступен ({exc}), кэш на {len(cached)}")
            return _rutube_balanced_picks(cached)
        raise


def rutube_category_songs(category_id: str, limit: int = 30) -> list["Song"]:
    """Видео одной категории Rutube."""
    response = http_session().get(
        f"https://rutube.ru/api/video/category/{category_id}/",
        params={"format": "json", "client": "wdp", "page": 1},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=(8, 20),
    )
    response.raise_for_status()
    return parse_rutube_results(response.json(), limit)


YOUTUBE_CATEGORY_QUERIES = (
    ("Видеоигры", "видеоигры прохождения"),
    ("Сейчас в эфире", "прямой эфир"),
    ("Подкасты", "подкасты"),
    ("Музыка", "популярные музыкальные клипы"),
    ("Джемы", "джем сессия музыканты"),
    ("Экшен и приключения", "приключенческие фильмы трейлеры"),
    ("Анимация", "анимация мультфильмы"),
    ("Туризм", "туризм путешествия"),
)


def youtube_category_picks() -> list[dict]:
    """Категории главной youtube.com как подборки: видео по темам (поиск).

    Точная персональная лента главной («Новое для вас» и т.п.) без входа в
    аккаунт не отдаётся, поэтому это тематические подборки видео-поиска;
    грузятся через search_videos по load_id=запрос.
    """
    return [
        {
            "id": f"ytcat:{query}",
            "title": label,
            "byline": "Видео по теме",
            "source": "youtube_category",
            "load_id": query,
        }
        for label, query in YOUTUBE_CATEGORY_QUERIES
    ]


PICK_GROUPS = (
    ("youtube", "YouTube Music"),
    ("youtube_category", "YouTube — категории"),
    ("rutube", "Rutube — категории"),
    ("soundcloud", "SoundCloud"),
)


def group_home_picks(picks) -> list[tuple[str, list[dict]]]:
    """Подборки по источникам в фиксированном порядке для меню."""
    grouped: list[tuple[str, list[dict]]] = []
    known = {source for source, _label in PICK_GROUPS}
    for source, label in PICK_GROUPS:
        items = [pick for pick in picks if (pick.get("source") or "youtube") == source]
        if items:
            grouped.append((label, items))
    rest = [pick for pick in picks if (pick.get("source") or "youtube") not in known]
    if rest:
        grouped.append(("Подборки", rest))
    return grouped


def today_key(now: Optional[object] = None) -> str:
    """Ключ дня для кэша дневного микса (YYYY-MM-DD)."""
    import datetime as _dt

    if now is None:
        now = _dt.datetime.now()
    if hasattr(now, "date"):
        return now.date().isoformat()
    return str(now)


def update_play_stats(
    stats: dict, song: "Song", now_iso: str, limit: int = 500
) -> dict:
    """Обновляет статистику прослушиваний (для Replay Mix)."""
    if not song.video_id:
        return dict(stats)
    out = {k: dict(v) for k, v in (stats or {}).items() if isinstance(v, dict)}
    entry = out.get(song.video_id, {})
    entry["count"] = int(entry.get("count", 0) or 0) + 1
    entry["last_played"] = now_iso
    entry["song"] = song.to_dict()
    out[song.video_id] = entry
    # ограничиваем размер, оставляя самые часто/свежие
    if len(out) > limit:
        ranked = sorted(
            out.items(),
            key=lambda kv: (
                int(kv[1].get("count", 0) or 0),
                str(kv[1].get("last_played", "")),
            ),
            reverse=True,
        )
        out = {k: v for k, v in ranked[:limit]}
    return out


def build_replay_mix(
    stats: dict,
    now_iso: str,
    limit: int = REPLAY_MIX_LIMIT,
    days: int = REPLAY_DAYS,
) -> list["Song"]:
    """Строит Replay Mix: самые прослушиваемые треки за последние N дней."""
    import datetime as _dt

    try:
        now = _dt.datetime.fromisoformat(now_iso)
    except Exception:
        now = _dt.datetime.now()
    cutoff = now - _dt.timedelta(days=max(1, days))
    items: list[tuple[int, str, Song]] = []
    for vid, entry in (stats or {}).items():
        if not isinstance(entry, dict):
            continue
        last = str(entry.get("last_played", ""))
        try:
            last_dt = _dt.datetime.fromisoformat(last)
        except Exception:
            continue
        if last_dt < cutoff:
            continue
        song_data = entry.get("song") if isinstance(entry.get("song"), dict) else {}
        song = Song.from_dict(song_data)
        if not song.video_id:
            song.video_id = str(vid)
        count = int(entry.get("count", 0) or 0)
        if song.video_id and count > 0:
            items.append((count, last, song))
    items.sort(key=lambda x: (x[0], x[1]), reverse=True)
    seen: set[str] = set()
    result: list[Song] = []
    for _, _, song in items:
        if song.video_id in seen:
            continue
        seen.add(song.video_id)
        result.append(song)
        if len(result) >= limit:
            break
    return result


@dataclass
class RadioSeed:
    kind: str  # song | artist | genre | playlist
    seed_id: str
    title: str
    subtitle: str = ""
    params: str = ""  # для жанров/mood

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "seed_id": self.seed_id,
            "title": self.title,
            "subtitle": self.subtitle,
            "params": self.params,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "RadioSeed":
        return cls(
            kind=str(data.get("kind", "song")),
            seed_id=str(data.get("seed_id", "")),
            title=str(data.get("title", "")),
            subtitle=str(data.get("subtitle", "")),
            params=str(data.get("params", "")),
        )


def mix_seed_tracks(
    seed_tracks: list[list["Song"]],
    limit: int = 100,
    exclude_ids: Optional[set[str]] = None,
) -> list["Song"]:
    """Смешивает треки от нескольких затравок round-robin, без дублей."""
    exclude = set(exclude_ids or set())
    seen: set[str] = set(exclude)
    result: list[Song] = []
    max_len = max((len(x) for x in seed_tracks), default=0)
    for i in range(max_len):
        for tracks in seed_tracks:
            if i >= len(tracks):
                continue
            song = tracks[i]
            vid = song.video_id
            if not vid or vid in seen:
                continue
            seen.add(vid)
            result.append(song)
            if len(result) >= limit:
                return result
    return result


# --------------------------------------------------------------------------- #
# Сервис YouTube Music
# --------------------------------------------------------------------------- #
class YTMusicService:
    """Обёртка над ytmusicapi: поиск, похожие треки, ссылка на поток."""

    def __init__(self) -> None:
        self.yt = None
        self.init_error: Optional[str] = None
        if _HAS_YTMUSIC:
            try:
                self.yt = YTMusic()
            except Exception as exc:  # например, нет файлов переводов в .exe
                self.init_error = str(exc)
                self.yt = None

    def available(self) -> bool:
        return self.yt is not None

    def search(self, query: str, limit: int = 10) -> list[Song]:
        if not self.yt:
            raise RuntimeError("ytmusicapi не установлен")
        raw = self.yt.search(query, filter="songs", limit=limit)
        songs: list[Song] = []
        for item in raw:
            if item.get("resultType") != "song":
                continue
            thumbs = item.get("thumbnails") or []
            thumb = thumbs[-1]["url"] if thumbs else None
            artists = ", ".join(a.get("name", "") for a in (item.get("artists") or []))
            album = ""
            if item.get("album"):
                album = (item.get("album") or {}).get("name", "")
            songs.append(
                Song(
                    video_id=item.get("videoId", ""),
                    title=item.get("title", ""),
                    artists=artists,
                    album=album,
                    duration=item.get("duration", ""),
                    thumbnail=thumb,
                    liked=bool(item.get("likeStatus")),
                )
            )
        return songs

    def search_videos(self, query: str, limit: int = 30) -> list[Song]:
        """Видео по запросу (категории-подборки): фильтр videos у поиска."""
        if not self.yt:
            raise RuntimeError("ytmusicapi не установлен")
        raw = self.yt.search(query, filter="videos", limit=limit)
        songs: list[Song] = []
        for item in raw or []:
            song = song_from_yt_item(item)
            if song is not None and song.video_id:
                songs.append(song)
        return songs

    def get_related(self, video_id: str, limit: int = 15) -> list[Song]:
        """Похожие треки (аналог «Похожих» в Яндекс Музыке) через watch playlist."""
        if not self.yt:
            raise RuntimeError("ytmusicapi не установлен")
        data = self.yt.get_watch_playlist(video_id, limit=limit)
        songs: list[Song] = []
        # ytmusicapi возвращает очередь в ключе "tracks" (старые версии — "playlist")
        for item in data.get("tracks") or data.get("playlist") or []:
            if not isinstance(item, dict):
                continue
            if item.get("videoId") == video_id:
                continue
            thumbs = item.get("thumbnails") or []
            thumb = thumbs[-1]["url"] if thumbs else None
            artists = ", ".join(a.get("name", "") for a in (item.get("artists") or []))
            album = ""
            if item.get("album"):
                album = (item.get("album") or {}).get("name", "")
            songs.append(
                Song(
                    video_id=item.get("videoId", ""),
                    title=item.get("title", ""),
                    artists=artists,
                    album=album,
                    duration=item.get("duration", ""),
                    thumbnail=thumb,
                )
            )
            if len(songs) >= limit:
                break
        return songs

    def get_playlist_songs(self, playlist_id: str, limit: int = 50) -> list[Song]:
        """Треки подборки/чарта YouTube Music."""
        if not self.yt:
            raise RuntimeError("ytmusicapi не установлен")
        data = self.yt.get_playlist(playlist_id, limit=limit)
        songs: list[Song] = []
        for item in data.get("tracks") or []:
            song = song_from_yt_item(item)
            if song is not None:
                songs.append(song)
        return songs

    def get_charts_overview(self, limit: int = 5) -> tuple[list[Song], list[dict]]:
        """Топ-треки и подборки чартов (RU, при ошибке - мировые)."""
        if not self.yt:
            raise RuntimeError("ytmusicapi не установлен")
        try:
            data = self.yt.get_charts(country="RU")
        except Exception:
            data = self.yt.get_charts()
        playlists: list[dict] = []
        for entry in (data.get("videos") or [])[:limit]:
            playlist_id = entry.get("playlistId")
            if playlist_id:
                playlists.append(
                    {
                        "id": playlist_id,
                        "title": entry.get("title") or "Чарт",
                        "source": "youtube",
                        "load_id": playlist_id,
                    }
                )
        top_songs: list[Song] = []
        if playlists:
            try:
                top_songs = self.get_playlist_songs(playlists[0]["id"], limit=25)
            except Exception:
                top_songs = []
        return top_songs, playlists

    def get_home_playlists(self, limit: int = 30) -> list[dict]:
        """Подборки с главной страницы YouTube Music."""
        if not self.yt:
            raise RuntimeError("ytmusicapi не установлен")
        rows = self.yt.get_home(limit=6)
        picks: list[dict] = []
        seen: set[str] = set()
        for row in rows or []:
            for item in row.get("contents") or []:
                playlist_id = item.get("playlistId") or ""
                if not playlist_id or playlist_id in seen:
                    continue
                seen.add(playlist_id)
                thumbs = item.get("thumbnails") or []
                thumb = thumbs[-1].get("url") if thumbs else None
                picks.append(
                    {
                        "id": playlist_id,
                        "title": item.get("title") or "Подборка",
                        "thumbnail": thumb,
                        "byline": item.get("byline") or "",
                        "source": "youtube",
                        "load_id": playlist_id,
                    }
                )
                if len(picks) >= limit:
                    return picks
        return picks

    def search_artists(self, query: str, limit: int = 8) -> list[dict]:
        """Поиск артистов для радио-конструктора."""
        if not self.yt:
            raise RuntimeError("ytmusicapi не установлен")
        raw = self.yt.search(query, filter="artists", limit=limit)
        items: list[dict] = []
        for item in raw:
            if (
                item.get("resultType") not in ("artist", None)
                and "artist" not in str(item.get("category", "")).lower()
            ):
                # ytmusicapi usually returns resultType artist
                pass
            browse_id = item.get("browseId") or ""
            if not browse_id:
                continue
            thumbs = item.get("thumbnails") or []
            thumb = thumbs[-1]["url"] if thumbs else None
            items.append(
                {
                    "browse_id": browse_id,
                    "name": item.get("artist") or item.get("title") or "",
                    "subtitle": item.get("radioId") or "",
                    "thumbnail": thumb,
                }
            )
        return items

    def search_channels(self, query: str, limit: int = 6) -> list[Song]:
        """Каналы по имени для главного поиска: Invidious, запасной artists-фильтр."""
        channels = invidious_channel_search(query, limit=limit)
        if not channels and self.yt:
            try:
                channels = [
                    {
                        "id": item["browse_id"],
                        "name": item["name"],
                        "subs": None,
                        "thumbnail": item.get("thumbnail"),
                    }
                    for item in self.search_artists(query, limit=limit)
                ]
            except Exception:
                channels = []
        songs: list[Song] = []
        for channel in channels:
            sub_text = _format_subscribers(channel.get("subs"))
            songs.append(
                Song(
                    video_id=f"channel:{channel['id']}",
                    title=channel["name"],
                    artists=(f"Канал · {sub_text}" if sub_text else "Канал"),
                    thumbnail=channel.get("thumbnail"),
                    kind_hint="channel",
                )
            )
        return songs

    def channel_videos(self, channel_id: str, limit: int = 30) -> list[Song]:
        """Видео канала: Invidious; если недоступен - топ-треки артиста YT Music."""
        songs = invidious_channel_videos(channel_id, limit=limit)
        if songs:
            return songs
        return self.get_artist_seed_tracks(channel_id, limit=limit)

    def get_artist_seed_tracks(self, channel_id: str, limit: int = 20) -> list[Song]:
        """Берёт треки артиста (топ-песни / shuffle) как затравку радио."""
        if not self.yt:
            raise RuntimeError("ytmusicapi не установлен")
        data = self.yt.get_artist(channel_id)
        songs: list[Song] = []
        # top songs
        songs_section = data.get("songs") or {}
        results = songs_section.get("results") or []
        browse_id = songs_section.get("browseId")
        params = songs_section.get("params")
        # if there is a "more songs" playlist, fetch it for better variety
        if browse_id and params:
            try:
                more = self.yt.get_playlist(browse_id, limit=limit)
                results = (more.get("tracks") or [])[:limit]
            except Exception:
                pass
        elif browse_id and not params:
            # sometimes browseId is a playlist
            try:
                more = self.yt.get_playlist(browse_id, limit=limit)
                results = (more.get("tracks") or [])[:limit]
            except Exception:
                pass
        for item in results:
            vid = item.get("videoId")
            if not vid:
                continue
            thumbs = item.get("thumbnails") or []
            thumb = thumbs[-1]["url"] if thumbs else None
            artists = ", ".join(a.get("name", "") for a in (item.get("artists") or []))
            if not artists:
                artists = data.get("name", "")
            album = ""
            if item.get("album"):
                album = (item.get("album") or {}).get("name", "")
            songs.append(
                Song(
                    video_id=vid,
                    title=item.get("title", ""),
                    artists=artists,
                    album=album,
                    duration=item.get("duration") or "",
                    thumbnail=thumb,
                )
            )
            if len(songs) >= limit:
                break
        # fallback: radio from artist shuffleId/radioId
        if not songs:
            radio_id = data.get("radioId") or data.get("shuffleId")
            if radio_id:
                try:
                    wp = self.yt.get_watch_playlist(playlistId=radio_id, limit=limit)
                    for item in (wp.get("tracks") or [])[:limit]:
                        vid = item.get("videoId")
                        if not vid:
                            continue
                        thumbs = item.get("thumbnails") or []
                        thumb = thumbs[-1]["url"] if thumbs else None
                        artists = ", ".join(
                            a.get("name", "") for a in (item.get("artists") or [])
                        )
                        album = (
                            (item.get("album") or {}).get("name", "")
                            if item.get("album")
                            else ""
                        )
                        songs.append(
                            Song(
                                video_id=vid,
                                title=item.get("title", ""),
                                artists=artists,
                                album=album,
                                duration=item.get("duration") or "",
                                thumbnail=thumb,
                            )
                        )
                except Exception:
                    pass
        return songs[:limit]

    def get_mood_categories(self) -> dict:
        if not self.yt:
            raise RuntimeError("ytmusicapi не установлен")
        return self.yt.get_mood_categories()

    def get_mood_playlists(self, params: str) -> list[dict]:
        if not self.yt:
            raise RuntimeError("ytmusicapi не установлен")
        return self.yt.get_mood_playlists(params)

    def get_playlist_tracks(self, playlist_id: str, limit: int = 30) -> list[Song]:
        if not self.yt:
            raise RuntimeError("ytmusicapi не установлен")
        data = self.yt.get_playlist(playlist_id, limit=limit)
        songs: list[Song] = []
        for item in (data.get("tracks") or [])[:limit]:
            vid = item.get("videoId")
            if not vid:
                continue
            thumbs = item.get("thumbnails") or []
            thumb = thumbs[-1]["url"] if thumbs else None
            artists = ", ".join(a.get("name", "") for a in (item.get("artists") or []))
            album = (
                (item.get("album") or {}).get("name", "") if item.get("album") else ""
            )
            songs.append(
                Song(
                    video_id=vid,
                    title=item.get("title", ""),
                    artists=artists,
                    album=album,
                    duration=item.get("duration") or item.get("length") or "",
                    thumbnail=thumb,
                )
            )
        return songs

    def get_radio_tracks_for_seed(
        self, seed: "RadioSeed", limit: int = RADIO_CANDIDATES_PER_SEED
    ) -> list[Song]:
        """Возвращает кандидатов для одной затравки радио."""
        kind = seed.kind
        if kind == "song":
            return self.get_related(seed.seed_id, limit=limit)
        if kind == "artist":
            tracks = self.get_artist_seed_tracks(seed.seed_id, limit=limit)
            # enrich with radio from first track for variety
            if tracks:
                try:
                    extra = self.get_watch_playlist_radio(
                        tracks[0].video_id, limit=max(5, limit // 2)
                    )
                    tracks.extend(extra)
                except Exception:
                    pass
            # dedupe
            seen: set[str] = set()
            out: list[Song] = []
            for t in tracks:
                if not t.video_id or t.video_id in seen:
                    continue
                seen.add(t.video_id)
                out.append(t)
                if len(out) >= limit:
                    break
            return out
        if kind in ("genre", "playlist"):
            playlist_id = seed.seed_id
            tracks = self.get_playlist_tracks(playlist_id, limit=limit)
            # if playlist gave few tracks, try to expand via first track radio
            if len(tracks) < 5 and tracks:
                try:
                    tracks.extend(
                        self.get_watch_playlist_radio(
                            tracks[0].video_id, limit=limit - len(tracks)
                        )
                    )
                except Exception:
                    pass
            return tracks[:limit]
        return []

    def find_thumbnail(self, title: str, artists: str = "") -> Optional[str]:
        """Ищет обложку через поиск YouTube Music, если её нет у трека."""
        if not self.yt or not title.strip():
            return None
        query = f"{title} {artists}".strip()
        raw = self.yt.search(query, filter="songs", limit=1)
        for item in raw:
            thumbs = item.get("thumbnails") or []
            if thumbs:
                return thumbs[-1].get("url")
        return None

    def get_lyrics(self, video_id: str) -> Optional[dict]:
        """Текст песни с таймкодами (если доступны)."""
        if not self.yt:
            raise RuntimeError("ytmusicapi не установлен")
        watch = self.yt.get_watch_playlist(videoId=video_id)
        browse_id = watch.get("lyrics")
        if not browse_id:
            return None
        data = self.yt.get_lyrics(browse_id, timestamps=True)
        plain, timed = lyrics_to_lines(data)
        if not plain and not timed:
            return None
        source = data.get("source") if isinstance(data, dict) else None
        return {"plain": plain, "timed": timed, "source": source}

    def get_watch_playlist_radio(self, video_id: str, limit: int = 25) -> list[Song]:
        """Радио-очередь от конкретного трека."""
        if not self.yt:
            raise RuntimeError("ytmusicapi не установлен")
        data = self.yt.get_watch_playlist(videoId=video_id, limit=limit, radio=True)
        songs: list[Song] = []
        for item in data.get("tracks") or data.get("playlist") or []:
            vid = item.get("videoId")
            if not vid or vid == video_id:
                continue
            thumbs = item.get("thumbnails") or []
            thumb = thumbs[-1]["url"] if thumbs else None
            artists = ", ".join(a.get("name", "") for a in (item.get("artists") or []))
            album = (
                (item.get("album") or {}).get("name", "") if item.get("album") else ""
            )
            songs.append(
                Song(
                    video_id=vid,
                    title=item.get("title", ""),
                    artists=artists,
                    album=album,
                    duration=item.get("duration") or "",
                    thumbnail=thumb,
                )
            )
            if len(songs) >= limit:
                break
        return songs

    def build_radio_queue(
        self,
        seeds: list["RadioSeed"],
        limit: int = 60,
        exclude_ids: Optional[set[str]] = None,
    ) -> list[Song]:
        """Строит очередь радио из нескольких затравок (песни/артисты/жанры)."""
        seed_tracks: list[list[Song]] = []
        for seed in seeds:
            try:
                tracks = self.get_radio_tracks_for_seed(
                    seed, limit=RADIO_CANDIDATES_PER_SEED
                )
            except Exception:
                tracks = []
            if tracks:
                seed_tracks.append(tracks)
        return mix_seed_tracks(seed_tracks, limit=limit, exclude_ids=exclude_ids)

    def resolve_stream_url(self, video_id: str) -> Optional[str]:
        """Прямая ссылка на аудиопоток через yt-dlp (для воспроизведения)."""
        if not _HAS_YTDLP:
            return None
        try:
            ydl_opts = {
                "format": "bestaudio/best",
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "noplaylist": True,
            }
            info, _variant = _extract_with_variants(
                f"https://music.youtube.com/watch?v={video_id}", ydl_opts
            )
            return info.get("url")
        except Exception:
            fallback = resolve_via_invidious(video_id, 0)
            if fallback:
                return fallback[1] or fallback[0] or None
            return None


# --------------------------------------------------------------------------- #
# Рабочие потоки (сеть не блокирует интерфейс)
# --------------------------------------------------------------------------- #
class SearchWorker(QThread):
    finished = pyqtSignal(object)  # list[Song] | Exception

    def __init__(
        self, service: YTMusicService, query: str, videos_only: bool = False
    ) -> None:
        super().__init__()
        self.service = service
        self.query = query
        self.videos_only = videos_only

    def run(self) -> None:
        try:
            if self.videos_only:
                # обычные ролики YouTube (не только музыка): без каналов-префиксов
                self.finished.emit((self.query, self.service.search_videos(self.query)))
                return
            songs = self.service.search(self.query)
            try:
                channels = self.service.search_channels(self.query)
            except Exception:
                channels = []
            if not isinstance(channels, list):
                channels = []
            self.finished.emit((self.query, channels + songs))
        except Exception as exc:  # pragma: no cover
            self.finished.emit((self.query, exc))


class PlaylistImportWorker(QThread):
    """Треки плейлиста по ссылке/ID через ytmusicapi."""

    finished = pyqtSignal(object)  # (playlist_id, list[Song] | Exception)

    def __init__(
        self, service: YTMusicService, playlist_id: str, limit: int = 200
    ) -> None:
        super().__init__()
        self.service = service
        self.playlist_id = playlist_id
        self.limit = limit

    def run(self) -> None:
        try:
            songs = self.service.get_playlist_songs(self.playlist_id, limit=self.limit)
            self.finished.emit((self.playlist_id, songs))
        except Exception as exc:  # pragma: no cover
            self.finished.emit((self.playlist_id, exc))


class RadioBuildWorker(QThread):
    """Собирает радио-очередь из нескольких затравок (песни/артисты/жанры)."""

    finished = pyqtSignal(object)  # list[Song] | Exception

    def __init__(
        self,
        service: YTMusicService,
        seeds: list[RadioSeed],
        limit: int = 60,
        exclude_ids: Optional[set[str]] = None,
    ) -> None:
        super().__init__()
        self.service = service
        self.seeds = list(seeds)
        self.limit = limit
        self.exclude_ids = set(exclude_ids or set())

    def run(self) -> None:
        try:
            songs = self.service.build_radio_queue(
                self.seeds, limit=self.limit, exclude_ids=self.exclude_ids
            )
            self.finished.emit(songs)
        except Exception as exc:  # pragma: no cover
            self.finished.emit(exc)


class RelatedWorker(QThread):
    finished = pyqtSignal(object)  # (video_id, list[Song] | Exception)

    def __init__(self, service: YTMusicService, song: "Song") -> None:
        super().__init__()
        self.service = service
        self.song = song
        self.video_id = song.video_id

    def run(self) -> None:
        try:
            query = f"{self.song.title} {self.song.artists}".strip()
            if self.song.source == "rutube":
                # у Rutube нет related-эндпоинта API: похожие ищем поиском
                # по тому же источнику, не уводим пользователя на YouTube
                payload = rutube_search(query, limit=15)
            elif self.song.source == "soundcloud":
                payload = soundcloud_search(query, limit=15)
            else:
                payload = self.service.get_related(self.video_id)
            payload = [s for s in payload if s.video_id != self.video_id]
            self.finished.emit((self.video_id, payload))
        except Exception as exc:  # pragma: no cover
            self.finished.emit((self.video_id, exc))


class CoverLoader(QThread):
    finished = pyqtSignal(object)  # (video_id, QImage | None)

    def __init__(
        self,
        song: Song,
        size: int = COVER_SIZE,
        service: Optional["YTMusicService"] = None,
    ) -> None:
        super().__init__()
        self.song = song
        self.size = size
        self.service = service

    def run(self) -> None:
        urls: list[str] = []
        if self.song.thumbnail:
            urls.append(self.song.thumbnail)
        if not urls and self.service is not None:
            try:
                found = self.service.find_thumbnail(self.song.title, self.song.artists)
                if found:
                    urls.append(found)
            except Exception:  # нет сети и т.п.
                pass
        fallback = youtube_thumb_url(self.song)
        if fallback and fallback not in urls:
            urls.append(fallback)  # сохранённая ссылка могла устареть
        image = None
        for url in urls:
            try:
                resp = http_session().get(url, timeout=8)
                resp.raise_for_status()
                img = Image.open(BytesIO(resp.content)).convert("RGB")
                img = img.resize((self.size, self.size), Image.LANCZOS)
                data = img.tobytes("raw", "RGB")
                # копируем данные: буфер bytes должен жить вместе с изображением
                image = QImage(
                    data, img.width, img.height, QImage.Format.Format_RGB888
                ).copy()
                break
            except Exception:  # pragma: no cover
                image = None
        self.finished.emit((self.song.video_id, image))


# --------------------------------------------------------------------------- #
# Плеер и загрузка трека
# --------------------------------------------------------------------------- #
_FFMPEG_ZIP_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
_FFMPEG_SHA_URL = _FFMPEG_ZIP_URL + ".sha256"


def _ffmpeg_tools_dir() -> Path:
    """Папка для переносного ffmpeg, который скачивает само приложение."""
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / (
        "SubQ/YouTubeMusicWidget/tools"
    )
    return base / "ffmpeg"


_FFMPEG_ENSURE_LOCK = threading.Lock()


def ensure_ffmpeg() -> Optional[str]:
    """Находит ffmpeg и ffprobe; если нет — скачивает и проверяет SHA256.

    Скачивание сериализовано (один поток), временные файлы уникальны и
    подменяются атомарно: параллельные вызовы не портят ffmpeg.exe.
    """
    existing = _find_ffmpeg()
    if existing and _ffprobe_bin():
        return existing
    with _FFMPEG_ENSURE_LOCK:
        existing = _find_ffmpeg()
        if existing and _ffprobe_bin():
            return existing
        folder = _ffmpeg_tools_dir()
        exe_name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
        probe_name = "ffprobe.exe" if sys.platform == "win32" else "ffprobe"
        exe = folder / exe_name
        probe = folder / probe_name
        if exe.exists() and probe.exists():
            return str(folder)
        part = None
        try:
            import zipfile

            folder.mkdir(parents=True, exist_ok=True)
            expected = (
                http_session()
                .get(_FFMPEG_SHA_URL, timeout=(10, 30))
                .text.strip()
                .split()[0]
                .lower()
            )
            part = (
                folder.parent / f"ffmpeg.{os.getpid()}.{threading.get_ident()}.zip.part"
            )
            digest = hashlib.sha256()
            with http_session().get(
                _FFMPEG_ZIP_URL, stream=True, timeout=(10, 60)
            ) as response:
                response.raise_for_status()
                with open(part, "wb") as handle:
                    for chunk in response.iter_content(1024 * 1024):
                        if chunk:
                            handle.write(chunk)
                            digest.update(chunk)
            if digest.hexdigest().lower() != expected:
                part.unlink(missing_ok=True)
                log_video("ffmpeg auto-download: SHA256 не совпал")
                return None
            wanted = {exe_name, probe_name, "ffmpeg", "ffprobe"}
            with zipfile.ZipFile(part) as archive:
                for member in archive.namelist():
                    name = Path(member).name
                    if name not in wanted:
                        continue
                    tmp = folder / (f"{name}.{os.getpid()}.{threading.get_ident()}.tmp")
                    with archive.open(member) as src, open(tmp, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    if sys.platform != "win32":
                        os.chmod(tmp, 0o755)
                    os.replace(tmp, folder / name)
            part.unlink(missing_ok=True)
            log_video(f"ffmpeg auto-download ok: {folder}")
            return str(folder) if exe.exists() and probe.exists() else None
        except Exception as exc:
            log_video(f"ffmpeg auto-download failed: {exc}")
            if part is not None:
                with contextlib.suppress(OSError):
                    part.unlink(missing_ok=True)
            return None


def _find_mpv() -> Optional[str]:
    """Ищет mpv.exe: PATH, типичные места установки, папка tools."""
    exe = shutil.which("mpv")
    if exe:
        return exe
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / (
        "SubQ/YouTubeMusicWidget/tools/mpv"
    )
    candidates = [
        base / "mpv.exe",
        Path(r"C:\Program Files\MPV Player\mpv.exe"),
        Path(r"C:\Program Files\mpv\mpv.exe"),
        Path(r"C:\mpv\mpv.exe"),
        Path.home() / "scoop" / "apps" / "mpv" / "current" / "mpv.exe",
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


def apply_dark_palette(app) -> None:
    """Тёмная палитра для всего приложения (совместимый алиас)."""
    apply_palette_theme(app, light=False)


LIGHT_START_HOUR = 7
LIGHT_END_HOUR = 19

THEME_MODES = ("auto", "content", "dark", "light", "youtube", "rutube", "soundcloud")

# Фирменные темы: палитры сняты с самих сайтов (тёмные варианты).
BRAND_THEMES: dict[str, dict[str, str]] = {
    "youtube": {  # youtube.com dark: #0f0f0f / #212121, акцент красный
        "window": "#0f0f0f",
        "base": "#212121",
        "alt": "#272727",
        "button": "#272727",
        "text": "#f1f1f1",
        "placeholder": "#808080",
        "accent": "#ff0000",
        "accent_rgb": "255,0,0",
    },
    "rutube": {  # rutube.ru dark2021: primary #0c0c0e, menuBg #1c232b, accent #00a1e7
        "window": "#0c0c0e",
        "base": "#1c232b",
        "alt": "#212932",
        "button": "#29333d",
        "text": "#ffffff",
        "placeholder": "#889baf",
        "accent": "#00a1e7",
        "accent_rgb": "0,161,231",
    },
    "soundcloud": {  # soundcloud.com: чёрный фон плеера, фирменный оранжевый #ff5500
        "window": "#111111",
        "base": "#1a1a1a",
        "alt": "#222222",
        "button": "#262626",
        "text": "#f2f2f2",
        "placeholder": "#808080",
        "accent": "#ff5500",
        "accent_rgb": "255,85,0",
    },
}


def resolve_theme(mode: str, hour: Optional[int] = None) -> bool:
    """True - светлая тема. auto: светлая с 07:00 до 19:00."""
    mode = str(mode or "auto").lower()
    if mode == "light":
        return True
    if mode == "dark" or mode == "content" or mode in BRAND_THEMES:
        return False
    if hour is None:
        import datetime

        hour = datetime.datetime.now().hour
    return LIGHT_START_HOUR <= int(hour) < LIGHT_END_HOUR


def brand_for_song(song) -> Optional[str]:
    """Фирменная тема по источнику трека (None - обычная тёмная)."""
    if song is None:
        return None
    source = (getattr(song, "source", "") or "").lower()
    video_id = getattr(song, "video_id", "") or ""
    if source == "rutube" or video_id.startswith("rutube:"):
        return "rutube"
    if source == "soundcloud" or video_id.startswith("soundcloud:"):
        return "soundcloud"
    if source == "youtube":
        return "youtube"
    return None


def apply_palette_theme(app, light: bool, brand: Optional[str] = None) -> None:
    """Палитра приложения: тёмная, светлая или фирменная (без неё виджеты светятся системным)."""
    palette = app.palette()
    brand_colors = BRAND_THEMES.get(brand or "")
    if brand_colors:
        colors = {
            QPalette.ColorRole.Window: brand_colors["window"],
            QPalette.ColorRole.WindowText: brand_colors["text"],
            QPalette.ColorRole.Base: brand_colors["base"],
            QPalette.ColorRole.AlternateBase: brand_colors["alt"],
            QPalette.ColorRole.Text: brand_colors["text"],
            QPalette.ColorRole.Button: brand_colors["button"],
            QPalette.ColorRole.ButtonText: brand_colors["text"],
            QPalette.ColorRole.ToolTipBase: brand_colors["alt"],
            QPalette.ColorRole.ToolTipText: brand_colors["text"],
            QPalette.ColorRole.PlaceholderText: brand_colors["placeholder"],
        }
    elif light:
        colors = {
            QPalette.ColorRole.Window: "#f5f5f7",
            QPalette.ColorRole.WindowText: "#17171c",
            QPalette.ColorRole.Base: "#ffffff",
            QPalette.ColorRole.AlternateBase: "#ececf0",
            QPalette.ColorRole.Text: "#17171c",
            QPalette.ColorRole.Button: "#e7e7ee",
            QPalette.ColorRole.ButtonText: "#17171c",
            QPalette.ColorRole.ToolTipBase: "#ffffff",
            QPalette.ColorRole.ToolTipText: "#17171c",
            QPalette.ColorRole.PlaceholderText: "#8a8a96",
        }
    else:
        colors = {
            QPalette.ColorRole.Window: "#0f0f11",
            QPalette.ColorRole.WindowText: "#f4f4f7",
            QPalette.ColorRole.Base: "#1a1a20",
            QPalette.ColorRole.AlternateBase: "#23232b",
            QPalette.ColorRole.Text: "#f4f4f7",
            QPalette.ColorRole.Button: "#23232b",
            QPalette.ColorRole.ButtonText: "#f4f4f7",
            QPalette.ColorRole.ToolTipBase: "#2d2d38",
            QPalette.ColorRole.ToolTipText: "#f4f4f7",
            QPalette.ColorRole.PlaceholderText: "#70707d",
        }
    for role, value in colors.items():
        palette.setColor(role, QColor(value))
    app.setPalette(palette)


_THEME_ORIGINALS: dict[int, str] = {}
_THEME_LIGHT = False
_THEME_BRAND: Optional[str] = None


def theme_transform_css(
    css: str, light: bool = False, brand: Optional[str] = None
) -> str:
    """Тёмный QSS -> светлый или фирменный. Белый текст на градиентах не трогаем."""
    brand = brand or _THEME_BRAND
    palette = BRAND_THEMES.get(brand or "")
    if palette is not None:
        if not css:
            return css
        replacements = [
            ("#0f0f11", palette["window"]),
            ("#121216", palette["window"]),
            ("#1a1a1e", palette["alt"]),
            ("#1a1a20", palette["base"]),
            ("#23232b", palette["button"]),
            ("#2d2d38", palette["alt"]),
            ("#2e2e39", palette["alt"]),
            ("#3a3a47", palette["button"]),
            ("#f4f4f7", palette["text"]),
            ("#f43f5e", palette["accent"]),
            ("#ff2d55", palette["accent"]),
            ("rgba(244,63,94,", f"rgba({palette['accent_rgb']},"),
        ]
        out = css
        for old, new in replacements:
            out = out.replace(old, new)
        return out
    if not css or not light:
        return css
    keep_white = any(
        token in css for token in ("qlineargradient", "#f43f5e", "#ff2d55")
    )
    replacements = [
        ("#0f0f11", "#f5f5f7"),
        ("#121216", "#f5f5f7"),
        ("#1a1a1e", "#ececf0"),
        ("#1a1a20", "#ffffff"),
        ("#23232b", "#e4e4ea"),
        ("#2d2d38", "#dcdce4"),
        ("#2e2e39", "#d4d4dc"),
        ("#3a3a47", "#c9c9d4"),
        ("#f4f4f7", "#17171c"),
        ("#e8e8ef", "#17171c"),
        ("#cfcfd8", "#26262e"),
        ("#a6a6b3", "#5a5a66"),
        ("#70707d", "#6a6a76"),
        ("#aaaaaa", "#5a5a66"),
        ("#888888", "#5a5a66"),
        ("#808080", "#55555f"),
        ("#222222", "#e8e8ee"),
        ("#222", "#e8e8ee"),
        ("#333", "#dcdce4"),
        ("#666", "#6a6a76"),
        ("#777", "#6a6a76"),
        ("#888", "#6a6a76"),
        ("#aaa", "#5a5a66"),
        ("#bbb", "#3a3a44"),
        ("rgba(255,255,255,", "rgba(0,0,0,"),
    ]
    out = css
    for old, new in replacements:
        out = out.replace(old, new)
    if not keep_white:
        out = out.replace("color:#ffffff", "color:#17171c")
        out = out.replace("color: #ffffff", "color: #17171c")
        out = out.replace("color:#fff", "color:#17171c")
        out = out.replace("color: #fff", "color: #17171c")
        out = out.replace("color:white", "color:#17171c")
    return out


def apply_theme_to_tree(root, light: bool = False, brand: Optional[str] = None) -> None:
    """Применяет тему ко всем виджетам дерева (оригиналы - тёмные стили)."""
    global _THEME_LIGHT, _THEME_BRAND
    _THEME_LIGHT = bool(light)
    if brand is not None:
        _THEME_BRAND = brand if brand in BRAND_THEMES else None
    widgets = [root, *root.findChildren(QWidget)]
    for widget in widgets:
        try:
            current = widget.styleSheet()
        except RuntimeError:
            continue
        if not current:
            continue
        key = id(widget)
        original = _THEME_ORIGINALS.get(key)
        variants = (
            [original, theme_transform_css(original or "", True)]
            + [
                theme_transform_css(original or "", False, name)
                for name in BRAND_THEMES
            ]
            if original
            else []
        )
        if original is None or current not in variants:
            original = current
            _THEME_ORIGINALS[key] = original
        transformed = theme_transform_css(original, light)
        if current != transformed:
            try:
                widget.setStyleSheet(transformed)
            except RuntimeError:
                pass


INFO_USER_AGENT = (
    "EngineXPlayer/1.0 (https://github.com/alexmit880-ops/EngineX-Player; "
    "alexmit880@gmail.com)"
)


_MEDIA_NOISE = None


def clean_media_title(name: str) -> str:
    """'Хроники Риддика (2004) BDRip' -> 'Хроники Риддика' для поиска инфо."""
    import re

    global _MEDIA_NOISE
    if _MEDIA_NOISE is None:
        _MEDIA_NOISE = re.compile(
            r"\b(1080p|720p|480p|2160p|4k|uhd|hdr|bluray|blu-ray|bdrip|brrip"
            r"|webrip|web-dl|webdl|hdtv|dvdrip|dvd|x264|x265|h264|h265|hevc|avc"
            r"|aac|ac3|dts|10bit|8bit|proper|repack|remux)\b",
            re.IGNORECASE,
        )
    text = Path(name).stem if Path(name).suffix else name
    text = re.sub(r"[\._]+", " ", text)
    text = re.sub(r"[\(\[\{].*?[\)\]\}]", " ", text)
    text = _MEDIA_NOISE.sub(" ", text)
    text = re.sub(r"\b(19|20)\d{2}\b", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -_.")
    return text or name


_HTTP_LOCAL = threading.local()


def http_session() -> requests.Session:
    """Сессия на поток: переиспользование соединений убирает повторные
    TLS-рукопожатия и загрузку сертификатов на каждый запрос."""
    sess = getattr(_HTTP_LOCAL, "session", None)
    if sess is None:
        sess = requests.Session()
        adapter = requests.adapters.HTTPAdapter(
            pool_connections=4, pool_maxsize=8, max_retries=0
        )
        sess.mount("https://", adapter)
        sess.mount("http://", adapter)
        _HTTP_LOCAL.session = sess
    return sess


def http_get_json(url: str, headers: Optional[dict] = None):
    """GET JSON с таймаутами (сеть - только в воркерах)."""
    response = http_session().get(url, headers=headers or {}, timeout=(8, 20))
    response.raise_for_status()
    return response.json()


# ---------------- SponsorBlock: пропуск рекламных/служебных отрезков ----------------

SB_API_URL = "https://sponsor.ajay.app/api/skipSegments"
SB_CATEGORIES = (
    "sponsor",
    "selfpromo",
    "interaction",
    "intro",
    "outro",
    "music_offtopic",
    "hook",
)


def sb_segments_url(video_id: str) -> str:
    from urllib.parse import quote

    cats = json.dumps(list(SB_CATEGORIES), separators=(",", ":"))
    return f"{SB_API_URL}?videoID={quote(video_id)}&categories={quote(cats)}"


def parse_sb_segments(payload) -> list[tuple[float, float]]:
    """Сегменты из ответа SponsorBlock: только actionType=skip, сортировка, склейка."""
    if not isinstance(payload, list):
        return []
    out: list[tuple[float, float]] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        if str(item.get("actionType") or "skip") != "skip":
            continue
        seg = item.get("segment")
        if not (isinstance(seg, (list, tuple)) and len(seg) == 2):
            continue
        try:
            start, end = float(seg[0]), float(seg[1])
        except (TypeError, ValueError):
            continue
        if start < 0 or end <= start:
            continue
        out.append((start, end))
    out.sort()
    merged: list[tuple[float, float]] = []
    for start, end in out:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def sb_skip_target(segments, pos: float, skipped=frozenset()) -> Optional[float]:
    """Конец сегмента, если pos внутри него и этот конец ещё не пропускали."""
    for start, end in segments:
        if start <= pos < end and round(end, 3) not in skipped:
            return end
    return None


def is_youtube_video_id(value: str) -> bool:
    """11 символов [A-Za-z0-9_-] - формат id видео YouTube."""
    return len(value or "") == 11 and all(ch.isalnum() or ch in "_-" for ch in value)


def fetch_sb_segments(
    video_id: str, get_json=http_get_json
) -> list[tuple[float, float]]:
    """Сегменты для видео; сеть/404/мусор -> пусто (пропуск необязателен)."""
    vid = str(video_id or "").strip()
    if not vid:
        return []
    try:
        return parse_sb_segments(get_json(sb_segments_url(vid)))
    except Exception:
        return []


def sleep_ramp_volume(
    start_volume: int, remaining_s: float, fade_s: float = 30.0
) -> int:
    """Громкость при затухании таймера сна: полная до fade_s секунд, дальше линейно к 0."""
    start = max(0, int(start_volume))
    if fade_s <= 0 or remaining_s >= fade_s:
        return start
    if remaining_s <= 0:
        return 0
    return max(0, round(start * remaining_s / fade_s))


def format_sleep_remaining(seconds: float) -> str:
    """Остаток таймера: «14:32» или «1:05:09» при часе и больше."""
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def format_sleep_songs(left: int) -> str:
    """«1 трек», «2 трека», «5 треков» — остаток режима «после N треков»."""
    n = max(0, int(left or 0))
    if n % 10 == 1 and n % 100 != 11:
        word = "трек"
    elif n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        word = "трека"
    else:
        word = "треков"
    return f"{n} {word}"


def sleep_tooltip(
    mode: str, preset_min: int = 0, songs_left: int = 0, remaining_s=None
) -> str:
    """Подсказка кнопки настроек о включённом таймере сна."""
    if mode == "queue":
        return "Таймер сна: до конца очереди"
    if mode == "songs":
        return f"Таймер сна: осталось {format_sleep_songs(songs_left)}"
    if mode == "minutes" and preset_min > 0:
        shown = remaining_s if remaining_s is not None else preset_min * 60
        return f"Таймер сна: осталось {format_sleep_remaining(shown)}"
    return ""


# ---------------- Скробблинг: ListenBrainz + Last.fm ----------------

LB_API_URL = "https://api.listenbrainz.org/1/submit-listens"
LASTFM_API_URL = "https://ws.audioscrobbler.com/2.0/"

_KEYRING_SERVICE = "EngineX Player"


def _keyring_get(key: str) -> str:
    """Секрет из Credential Manager (keyring); пусто при недоступности."""
    try:
        import keyring

        return str(keyring.get_password(_KEYRING_SERVICE, key) or "")
    except Exception:
        return ""


def _keyring_set(key: str, value: str) -> bool:
    """Секрет в Credential Manager; пустое значение удаляет запись."""
    try:
        import keyring

        if value:
            keyring.set_password(_KEYRING_SERVICE, key, value)
        else:
            try:
                keyring.delete_password(_KEYRING_SERVICE, key)
            except Exception:
                pass
        return True
    except Exception:
        return False


def scrobble_eligible(played_s: float, duration_s: float) -> bool:
    """Правило скробблинга: сыграно >30 с и (≥50% длительности или ≥240 с)."""
    if played_s <= 30 or duration_s <= 0:
        return False
    return played_s >= duration_s * 0.5 or played_s >= 240


def build_lb_listen(
    event: str,
    artist: str,
    title: str,
    duration_s: int = 0,
    album: str = "",
    listened_at: Optional[int] = None,
) -> dict:
    """Тело запроса submit-listens (playing_now или single)."""
    metadata = {"track_name": title, "artist_name": artist}
    if album:
        metadata["release_name"] = album
    if duration_s and int(duration_s) > 0:
        metadata["additional_info"] = {"duration": int(duration_s)}
    listen = {"track_metadata": metadata}
    if event != "playing_now" and listened_at:
        listen["listened_at"] = int(listened_at)
    return {"listen_type": event, "payload": [listen]}


def submit_lb_listen(token: str, payload: dict, post_json=None) -> bool:
    """POST submit-listens; ошибки глушим (скробблинг необязателен)."""
    if not token:
        return False
    if post_json is None:

        def post_json(url, body, headers):
            return requests.post(url, json=body, headers=headers, timeout=(5, 20))

    try:
        response = post_json(
            LB_API_URL,
            payload,
            {"Authorization": f"Token {token}", "Content-Type": "application/json"},
        )
        return bool(getattr(response, "ok", True))
    except Exception:
        return False


def lastfm_sign(params: dict, secret: str) -> str:
    """Подпись Last.fm: md5 от сортированных k+v (без api_sig/format/callback) + secret."""
    import hashlib

    raw = "".join(
        f"{key}{params[key]}"
        for key in sorted(params)
        if key not in ("api_sig", "format", "callback")
    ) + str(secret)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def build_lastfm_params(
    method: str,
    api_key: str,
    session_key: str,
    artist: str,
    title: str,
    secret: str,
    duration_s: int = 0,
    timestamp: Optional[int] = None,
) -> dict:
    """Подписанные параметры track.scrobble / track.updateNowPlaying."""
    params = {"method": method, "api_key": api_key}
    if session_key:
        params["sk"] = session_key
    params.update({"artist": artist, "track": title})
    if timestamp is not None:
        params["timestamp"] = str(int(timestamp))
    if duration_s and int(duration_s) > 0:
        params["duration"] = str(int(duration_s))
    params["api_sig"] = lastfm_sign(params, secret)
    params["format"] = "json"
    return params


def submit_lastfm_call(params: dict, post_form=None) -> bool:
    """POST в Last.fm API; ошибки глушим."""
    if post_form is None:

        def post_form(url, data):
            return requests.post(url, data=data, timeout=(5, 20))

    try:
        response = post_form(LASTFM_API_URL, params)
        return bool(getattr(response, "ok", True))
    except Exception:
        return False


def parse_lastfm_token(payload) -> str:
    if isinstance(payload, dict):
        return str(payload.get("token") or "")
    import re

    match = re.search(r"<token>([^<]+)</token>", str(payload or ""))
    return match.group(1) if match else ""


def parse_lastfm_session(payload) -> str:
    if isinstance(payload, dict):
        session = payload.get("session") or {}
        return str(session.get("key") or "") if isinstance(session, dict) else ""
    import re

    match = re.search(r"<key>([^<]+)</key>", str(payload or ""))
    return match.group(1) if match else ""


def lastfm_auth_url(api_key: str, token: str) -> str:
    from urllib.parse import quote

    return (
        f"https://www.last.fm/api/auth/?api_key={quote(api_key)}&token={quote(token)}"
    )


def lastfm_get_token(api_key: str, secret: str, get_json=http_get_json) -> str:
    """auth.getToken (подписанный запрос); пусто при ошибке."""
    from urllib.parse import urlencode

    params = {"method": "auth.getToken", "api_key": api_key}
    params["api_sig"] = lastfm_sign(params, secret)
    url = LASTFM_API_URL + "?" + urlencode(params) + "&format=json"
    try:
        return parse_lastfm_token(get_json(url))
    except Exception:
        return ""


def lastfm_get_session(
    api_key: str, secret: str, token: str, get_json=http_get_json
) -> str:
    """auth.getSession после подтверждения пользователем; пусто при ошибке."""
    from urllib.parse import urlencode

    params = {"method": "auth.getSession", "api_key": api_key, "token": token}
    params["api_sig"] = lastfm_sign(params, secret)
    url = LASTFM_API_URL + "?" + urlencode(params) + "&format=json"
    try:
        return parse_lastfm_session(get_json(url))
    except Exception:
        return ""


def extract_playlist_id(text: str) -> str:
    """ID плейлиста из ссылки YouTube/YouTube Music или голого ID; пусто, если не нашлось."""
    import re
    from urllib.parse import parse_qs, urlparse

    raw = str(text or "").strip()
    if not raw:
        return ""
    if re.fullmatch(r"[A-Za-z0-9_-]{10,64}", raw):
        return raw
    try:
        parsed = urlparse(raw if "://" in raw else "https://" + raw)
    except ValueError:
        return ""
    for value in parse_qs(parsed.query).get("list") or []:
        value = str(value).strip()
        if value:
            return value
    return ""


def format_compact_count(value: int) -> str:
    """Компактный счётчик: 999 -> «999», 1500 -> «1.5 тыс.», 2.5 млн -> «2.5 млн»."""
    n = max(0, int(value))
    if n < 1000:
        return str(n)
    if n < 1_000_000:
        return f"{n / 1000:.1f}".rstrip("0").rstrip(".") + " тыс."
    return f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".") + " млн"


RYD_API_URL = "https://returnyoutubedislikeapi.com/votes"


def _nonneg_int(value) -> Optional[int]:
    if isinstance(value, bool):
        return None
    try:
        number = int(float(value)) if isinstance(value, float) else int(value)
    except (TypeError, ValueError):
        return None
    return max(0, number)


def parse_ryd_votes(payload) -> Optional[dict]:
    """Ответ ReturnYouTubeDislike -> {likes, dislikes, rating} или None."""
    if not isinstance(payload, dict):
        return None
    dislikes = _nonneg_int(payload.get("dislikes"))
    if dislikes is None:
        return None
    try:
        rating = float(payload.get("rating") or 0.0)
    except (TypeError, ValueError):
        rating = 0.0
    return {
        "likes": _nonneg_int(payload.get("likes")) or 0,
        "dislikes": dislikes,
        "rating": rating,
    }


def fetch_ryd_votes(video_id: str, get_json=http_get_json) -> Optional[dict]:
    """Счётчики лайков/дизлайков видео; любая ошибка -> None."""
    vid = str(video_id or "").strip()
    if not is_youtube_video_id(vid):
        return None
    try:
        return parse_ryd_votes(get_json(f"{RYD_API_URL}?videoId={vid}"))
    except Exception:
        return None


def strip_html(text: str) -> str:
    """Убирает HTML-теги из описаний API."""
    import re

    cleaned = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", cleaned).strip()


def parse_tvmaze_show(data) -> Optional[dict]:
    """TVmaze: сериал -> карточка (описание, рейтинг, постер)."""
    if isinstance(data, list):
        data = next(
            (entry.get("show") for entry in data if isinstance(entry, dict)),
            None,
        )
    if not isinstance(data, dict) or not data.get("name"):
        return None
    image = (data.get("image") or {}).get("medium") or (data.get("image") or {}).get(
        "original"
    )
    rating = (data.get("rating") or {}).get("average")
    meta = " · ".join(
        str(part)
        for part in (
            (data.get("premiered") or "")[:4],
            ", ".join(data.get("genres") or []) or data.get("type") or "",
            (data.get("network") or {}).get("name", ""),
        )
        if part
    )
    return {
        "title": data["name"],
        "subtitle": data.get("type") or "Сериал",
        "description": strip_html(data.get("summary") or ""),
        "image": image or "",
        "rating": f"{rating}/10" if rating else "",
        "meta": meta,
        "url": data.get("url") or "",
        "source": "TVmaze",
    }


def parse_itunes_result(data) -> Optional[dict]:
    """iTunes Search: фильм -> карточка (жанр, описание, постер)."""
    results = (data or {}).get("results") or []
    for item in results:
        if not isinstance(item, dict):
            continue
        title = item.get("trackName") or item.get("collectionName")
        if not title:
            continue
        artwork = str(item.get("artworkUrl100") or "").replace("100x100", "300x300")
        meta = " · ".join(
            str(part)
            for part in (
                (item.get("releaseDate") or "")[:4],
                item.get("primaryGenreName", ""),
                item.get("artistName", ""),
            )
            if part
        )
        return {
            "title": title,
            "subtitle": item.get("kind") or item.get("wrapperType") or "Фильм",
            "description": item.get("longDescription")
            or item.get("shortDescription")
            or "",
            "image": artwork,
            "rating": "",
            "meta": meta,
            "url": item.get("trackViewUrl") or item.get("collectionViewUrl") or "",
            "source": "iTunes",
        }
    return None


def parse_tvmaze_similar(data, exclude: str = "", limit: int = 6) -> list[dict]:
    """Другие совпадения TVmaze - как «Похожие»."""
    if not isinstance(data, list):
        return []
    items: list[dict] = []
    for entry in data:
        show = entry.get("show") if isinstance(entry, dict) else None
        if not isinstance(show, dict) or not show.get("name"):
            continue
        if show["name"] == exclude:
            continue
        image = (show.get("image") or {}).get("medium") or ""
        items.append(
            {"title": show["name"], "image": image, "url": show.get("url") or ""}
        )
        if len(items) >= limit:
            break
    return items


def parse_itunes_similar(data, exclude: str = "", limit: int = 6) -> list[dict]:
    """Другие результаты iTunes - как «Похожие»."""
    items: list[dict] = []
    for entry in (data or {}).get("results") or []:
        if not isinstance(entry, dict):
            continue
        title = entry.get("trackName") or entry.get("collectionName")
        if not title or title == exclude:
            continue
        artwork = str(entry.get("artworkUrl100") or "").replace("100x100", "300x300")
        items.append(
            {
                "title": title,
                "image": artwork,
                "url": entry.get("trackViewUrl")
                or entry.get("collectionViewUrl")
                or "",
            }
        )
        if len(items) >= limit:
            break
    return items


def parse_musicbrainz(data) -> Optional[dict]:
    """MusicBrainz: исполнитель -> карточка (страна, годы, теги)."""
    artists = (data or {}).get("artists") or []
    artist = next((a for a in artists if isinstance(a, dict)), None)
    if not artist or not artist.get("name"):
        return None
    life = artist.get("life-span") or {}
    tags = [
        str(tag.get("name"))
        for tag in (artist.get("tags") or [])
        if isinstance(tag, dict) and tag.get("name")
    ]
    meta = " · ".join(
        str(part)
        for part in (
            artist.get("country", ""),
            life.get("begin", ""),
            ", ".join(tags[:3]),
        )
        if part
    )
    return {
        "title": artist["name"],
        "subtitle": ", ".join(tags[:2]) or artist.get("type") or "Музыкант",
        "description": artist.get("disambiguation") or "",
        "image": "",
        "rating": "",
        "meta": meta,
        "url": f"https://musicbrainz.org/artist/{artist.get('id', '')}",
        "source": "MusicBrainz",
    }


def lookup_tvmaze(query: str) -> Optional[dict]:
    from urllib.parse import quote

    data = http_get_json(f"https://api.tvmaze.com/search/shows?q={quote(query)}")
    info = parse_tvmaze_show(data)
    if info is not None:
        info["similar"] = parse_tvmaze_similar(data, info["title"])
    return info


def lookup_itunes(query: str) -> Optional[dict]:
    from urllib.parse import quote

    data = http_get_json(
        f"https://itunes.apple.com/search?term={quote(query)}"
        "&media=movie&entity=movie&limit=6"
    )
    info = parse_itunes_result(data)
    if info is not None:
        info["similar"] = parse_itunes_similar(data, info["title"])
    return info


def lookup_musicbrainz(artist: str, title: str = "") -> Optional[dict]:
    from urllib.parse import quote

    query = f"artist:{artist}" if artist else f"recording:{title}"
    data = http_get_json(
        f"https://musicbrainz.org/ws/2/artist/?query={quote(query)}&fmt=json&limit=1",
        headers={"User-Agent": INFO_USER_AGENT},
    )
    return parse_musicbrainz(data)


def parse_wikipedia_page(data) -> Optional[dict]:
    """Wikipedia API (extracts) -> карточка с описанием и картинкой."""
    pages = ((data or {}).get("query") or {}).get("pages") or {}
    page = next((p for p in pages.values() if isinstance(p, dict)), None)
    if not page:
        return None
    extract = (page.get("extract") or "").strip()
    title = page.get("title") or ""
    if not extract or not title:
        return None
    from urllib.parse import quote

    image = ((page.get("thumbnail") or {}).get("source")) or ""
    return {
        "title": title,
        "subtitle": "Википедия",
        "description": extract[:1500],
        "image": image,
        "rating": "",
        "meta": "",
        "url": "https://ru.wikipedia.org/wiki/" + quote(title.replace(" ", "_")),
        "source": "Wikipedia",
        "similar": [],
    }


_STOP_WORDS = frozenset(
    {
        "the",
        "and",
        "of",
        "an",
        "in",
        "on",
        "for",
        "with",
        "и",
        "в",
        "на",
        "с",
        "по",
        "из",
        "о",
    }
)


def _title_matches_query(query: str, title: str) -> bool:
    """Похожа ли найденная страница на запрос (а не случайная тема)."""
    import re

    def words(text: str) -> list[str]:
        return [
            word
            for word in re.findall(r"[\w]+", (text or "").casefold())
            if len(word) > 2 and word not in _STOP_WORDS
        ]

    query_words = words(query)
    title_words = words(title)
    if not query_words or not title_words:
        return False
    for q in query_words:
        for t in title_words:
            if q == t:
                return True
            if len(q) >= 5 and len(t) >= 5 and q[:5] == t[:5]:
                return True
    return False


def lookup_wikipedia(query: str, lang: str = "ru") -> Optional[dict]:
    """Поиск в Википедии: знает и русские названия фильмов."""
    from urllib.parse import quote

    search = http_get_json(
        f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search"
        f"&srsearch={quote(query)}&format=json&srlimit=1",
        headers={"User-Agent": INFO_USER_AGENT},
    )
    hits = ((search or {}).get("query") or {}).get("search") or []
    title = ""
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        candidate = str(hit.get("title") or "")
        if _title_matches_query(query, candidate):
            title = candidate
            break
    if not title:
        return None
    page = http_get_json(
        f"https://{lang}.wikipedia.org/w/api.php?action=query"
        f"&prop=extracts|pageimages&exintro=1&explaintext=1"
        f"&piprop=thumbnail&pthumbsize=300&titles={quote(title)}&format=json",
        headers={"User-Agent": INFO_USER_AGENT},
    )
    return parse_wikipedia_page(page)


def lookup_track_info(title: str, artist: str, kind: str) -> Optional[dict]:
    """Описание трека: фильмы/сериалы - TVmaze или iTunes, музыка - MusicBrainz."""
    if kind == "tv":
        info = lookup_tvmaze(title) or lookup_itunes(title)
    elif kind == "video":
        info = lookup_itunes(title) or lookup_tvmaze(title)
    else:
        info = lookup_musicbrainz(artist, title)
    if info is not None and info.get("description"):
        return info
    # запасной источник: Википедия (знает и русские названия)
    wiki_query = title if kind in ("video", "tv") else f"{title} {artist}".strip()
    try:
        wiki = lookup_wikipedia(wiki_query)
    except Exception:
        wiki = None
    if info is None:
        return wiki
    if wiki is not None:
        if not info.get("description"):
            info["description"] = wiki["description"]
        if not info.get("image"):
            info["image"] = wiki["image"]
        info["url"] = info.get("url") or wiki["url"]
    return info


class InfoLookup(QObject):
    """Фоновый поиск описания (daemon-поток: закрытие диалога безопасно)."""

    finished = pyqtSignal(object)  # dict | None | Exception

    def lookup(self, title: str, artist: str, kind: str) -> None:
        threading.Thread(
            target=self._run, args=(title, artist, kind), daemon=True
        ).start()

    def _run(self, title: str, artist: str, kind: str) -> None:
        time.sleep(1.5)  # описание не пострадает, а старт трека не задержим
        try:
            result = lookup_track_info(title, artist, kind)
        except Exception as exc:
            result = exc
        try:
            self.finished.emit(result)
        except RuntimeError:
            pass  # приложение закрывается


_INFO_LOOKUP: Optional[InfoLookup] = None


def info_lookup() -> InfoLookup:
    global _INFO_LOOKUP
    if _INFO_LOOKUP is None:
        _INFO_LOOKUP = InfoLookup()
    return _INFO_LOOKUP


def _norm_track_name(value: str) -> str:
    """Нормализация имени для сверки: без feat-хвостов, знаков и регистра."""
    import re

    text = re.sub(
        r"\s+(feat\.?|ft\.?|featuring)\b.*$", "", str(value or ""), flags=re.I
    )
    text = re.sub(r"[^\w\s]", " ", text, flags=re.U)
    return " ".join(text.lower().split())


def _titles_match(item_title: str, title: str) -> bool:
    """Совпадает ли название из LRCLIB с названием трека (без скобочных уточнений)."""
    import re

    base = re.sub(r"[\(\[].*?[\)\]]", " ", str(title or ""))
    wanted = _norm_track_name(base)
    got = _norm_track_name(item_title)
    if not wanted or not got:
        return False
    return wanted == got or wanted.startswith(got) or got.startswith(wanted)


def _lrclib_accept(item: dict, artist: str, title: str, duration_s: int) -> float:
    """Принимаем ли synced-текст этого элемента; вернуть масштаб времени (1.0 или темп).

    Строго: совпадение артиста и названия обязательно. Длительность должна
    отличаться не больше чем на 3 с, иначе - только slowed/sped-версии,
    где времена пересчитываются по отношению длительностей.
    """
    import re

    if not _norm_track_name(item.get("artistName") or ""):
        return 0.0
    wanted_artist = _norm_track_name(artist)
    got_artist = _norm_track_name(item.get("artistName") or "")
    artist_ok = (
        wanted_artist == got_artist
        or wanted_artist in got_artist
        or got_artist in wanted_artist
    )
    if not artist_ok:
        return 0.0
    if not _titles_match(item.get("trackName") or "", title):
        return 0.0
    try:
        item_duration = float(item.get("duration") or 0)
    except (TypeError, ValueError):
        item_duration = 0.0
    if duration_s > 0 and item_duration > 0:
        if abs(item_duration - duration_s) <= 3.0:
            return 1.0
        tempo = re.search(r"slow|sped|nightcore|daycore", str(title or ""), re.I)
        if tempo:
            ratio = duration_s / item_duration
            if 0.5 <= ratio <= 2.0:
                return ratio
        return 0.0
    return 1.0


def lookup_lrclib(artist: str, title: str, duration_s: int = 0, get_json=None) -> list:
    """Синхронизированный текст из LRCLIB: [(секунды, строка)].

    Принимается только элемент с совпадающими артистом/названием и длительностью
    (±3 с); для slowed/sped времена масштабируются по отношению длительностей.
    """
    if not artist or not title:
        return []
    # сначала точный хит /api/get - меньше запросов и точнее поиск
    exact = _lrclib_get_exact(artist, title, duration_s, get_json or _lrclib_json)
    exact_synced = exact.get("syncedLyrics") if exact else None
    if exact_synced:
        scale = _lrclib_accept(exact, artist, title, int(duration_s or 0))
        if scale > 0:
            lines = parse_lrc(exact_synced)
            if scale != 1.0:
                lines = [(moment * scale, text) for moment, text in lines]
            return lines
    queries: list[dict] = []
    params = {"artist_name": artist, "track_name": title}
    if duration_s > 0:
        params["duration"] = int(duration_s)
    queries.append(params)
    queries.append({"q": title})
    for params in queries:
        try:
            response = http_session().get(
                "https://lrclib.net/api/search",
                params=params,
                timeout=(8, 20),
                headers={"User-Agent": INFO_USER_AGENT},
            )
            response.raise_for_status()
            items = response.json() or []
        except Exception:
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            synced = item.get("syncedLyrics")
            if not synced:
                continue
            scale = _lrclib_accept(item, artist, title, int(duration_s or 0))
            if scale > 0:
                lines = parse_lrc(synced)
                if scale != 1.0:
                    lines = [(moment * scale, text) for moment, text in lines]
                return lines
    return []


def clean_lyrics_title(title: str) -> str:
    """Название для поисковых запросов: без скобочных уточнений и хвостов типа «- Official Audio»."""
    import re

    text = re.sub(r"[\(\[].*?[\)\]]", " ", str(title or ""))
    text = re.sub(
        r"\s*-\s*(official.*|music video.*|lyric(s)? video.*|hd|4k.*)$",
        "",
        text.strip(),
        flags=re.I,
    )
    return " ".join(text.split()).strip(" -–—|")


def _lrclib_json(url: str):
    return http_get_json(url, headers={"User-Agent": INFO_USER_AGENT})


def _lrclib_get_exact(
    artist: str, title: str, duration_s: int = 0, get_json=None
) -> Optional[dict]:
    """LRCLIB /api/get: запись, точно совпадающая по метаданным (или None)."""
    from urllib.parse import urlencode

    params = {
        "artist_name": artist,
        "track_name": clean_lyrics_title(title) or title,
    }
    if duration_s > 0:
        params["duration"] = int(duration_s)
    try:
        item = (get_json or _lrclib_json)(
            "https://lrclib.net/api/get?" + urlencode(params)
        )
    except Exception:
        return None
    return item if isinstance(item, dict) else None


def _lrclib_plain_accept(item: dict, artist: str, title: str, duration_s: int) -> bool:
    """Принимаем ли plain-текст: артист и название совпали, длительность ±5 с."""
    wanted_artist = _norm_track_name(artist)
    got_artist = _norm_track_name(item.get("artistName") or "")
    if not got_artist or not (
        wanted_artist == got_artist
        or wanted_artist in got_artist
        or got_artist in wanted_artist
    ):
        return False
    if not _titles_match(item.get("trackName") or "", title):
        return False
    try:
        item_duration = float(item.get("duration") or 0)
    except (TypeError, ValueError):
        item_duration = 0.0
    if duration_s > 0 and item_duration > 0 and abs(item_duration - duration_s) > 5.0:
        return False
    return True


def lookup_lrclib_plain(
    artist: str, title: str, duration_s: int = 0, get_json=None
) -> str:
    """Обычный (несинхронизированный) текст из LRCLIB; пусто, если не нашлось."""
    from urllib.parse import urlencode

    if not artist or not title:
        return ""
    getter = get_json or _lrclib_json
    exact = _lrclib_get_exact(artist, title, duration_s, getter)
    if exact and _lrclib_plain_accept(exact, artist, title, int(duration_s or 0)):
        plain = str(exact.get("plainLyrics") or "").strip()
        if plain:
            return plain
    qtitle = clean_lyrics_title(title) or title
    for params in (
        {"artist_name": artist, "track_name": qtitle},
        {"q": qtitle},
    ):
        try:
            items = getter("https://lrclib.net/api/search?" + urlencode(params)) or []
        except Exception:
            continue
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict) and _lrclib_plain_accept(
                item, artist, title, int(duration_s or 0)
            ):
                plain = str(item.get("plainLyrics") or "").strip()
                if plain:
                    return plain
    return ""


LYRICS_OVH_URL = "https://api.lyrics.ovh/v1"


def parse_lyrics_ovh(payload) -> str:
    """Текст из ответа lyrics.ovh (или пусто при ошибке формата)."""
    if not isinstance(payload, dict):
        return ""
    return str(payload.get("lyrics") or "").strip()


def lookup_lyrics_ovh(artist: str, title: str, get_json=http_get_json) -> str:
    """Последний фолбэк: plain-текст с lyrics.ovh по артисту и очищенному названию."""
    from urllib.parse import quote

    artist = str(artist or "").strip()
    title = clean_lyrics_title(title or "")
    if not artist or not title:
        return ""
    url = f"{LYRICS_OVH_URL}/{quote(artist)}/{quote(title)}"
    try:
        return parse_lyrics_ovh(get_json(url))
    except Exception:
        return ""


LYRICS_MATCH_SECONDS = 5.0
KRC_XOR_KEY = bytes(
    [64, 71, 97, 119, 94, 50, 116, 71, 81, 54, 49, 45, 206, 210, 110, 105]
)


@dataclass
class LyricResult:
    """Найденный текст: строки с таймкодами и (опционально) пословные тайминги."""

    lines: list[tuple[float, str]] = field(default_factory=list)
    words: list[list[tuple[float, float, str]]] = field(default_factory=list)
    plain: str = ""
    source: str = ""


def _lyrics_artist_matches(artist: str, candidate: str) -> bool:
    """Совпадает ли исполнитель кандидата (в т.ч. один из перечисленных через запятую)."""
    import re

    wanted = _norm_track_name(artist)
    if not wanted:
        return False
    raw = str(candidate or "")
    parts = [raw] + re.split(
        r"[,&/]|(?:\bfeat\.?|\bft\.?|\bfeaturing)\b", raw, flags=re.I
    )
    for part in parts:
        got = _norm_track_name(part)
        if got and (wanted == got or wanted in got or got in wanted):
            return True
    return False


def _lyrics_hit_distance(
    candidate_artist: str,
    candidate_title: str,
    artist: str,
    title: str,
    duration_s: float,
    candidate_duration_s: float,
) -> Optional[float]:
    """Дистанция по длительности, если кандидат подходит по артисту/названию."""
    if not _lyrics_artist_matches(artist, candidate_artist):
        return None
    if not _titles_match(candidate_title, title):
        return None
    if duration_s > 0 and candidate_duration_s and candidate_duration_s > 0:
        diff = abs(float(candidate_duration_s) - float(duration_s))
        if diff > LYRICS_MATCH_SECONDS:
            return None
        return diff
    return 999.0


def krc_decrypt(content: str) -> str:
    """Декодирует содержимое KuGou (KRC: krc1 + XOR + zlib, либо base64 текста)."""
    import base64
    import zlib

    raw = base64.b64decode(str(content or ""))
    if raw[:4] == b"krc1":
        body = bytearray(raw[4:])
        for index in range(len(body)):
            body[index] ^= KRC_XOR_KEY[index % 16]
        raw = zlib.decompress(bytes(body))
    return raw.decode("utf-8", errors="replace")


_KRC_LINE_RE = __import__("re").compile(r"^\[(\d+),(\d+)\](.*)$")
_KRC_WORD_RE = __import__("re").compile(r"<(-?\d+),(-?\d+),\d+>([^<]*)")
_KRC_CREDIT_RE = __import__("re").compile(
    r"^(lyrics|composed|arranged|produced?|written|mixed|mastered|music|words?|"
    r"lyricist|composer|arranger|producer|vocals?|recorded|engineer(?:ed)?)\b"
    r"[^:：]{0,30}[:：]|^(作词|作曲|编曲|制作人?|监制|演唱|词|曲)\s*[:：]",
    __import__("re").I,
)


def parse_krc(
    text: str,
) -> tuple[list[tuple[float, str]], list[list[tuple[float, float, str]]]]:
    """KRC KuGou -> (строки, пословные тайминги). Времена слов абсолютные, в секундах."""
    import re

    source = str(text or "")
    offset_ms = 0
    offset = re.search(r"^\[offset:(-?\d+)\]", source, re.M)
    if offset:
        offset_ms = int(offset.group(1))
    lines: list[tuple[float, str]] = []
    words_out: list[list[tuple[float, float, str]]] = []
    for raw in source.splitlines():
        match = _KRC_LINE_RE.match(raw.strip())
        if not match:
            continue
        line_start_ms = max(0, int(match.group(1)) + offset_ms)
        chunks: list[tuple[float, float, str]] = []
        joined = ""
        for word_match in _KRC_WORD_RE.finditer(match.group(3)):
            chunk_text = word_match.group(3)
            if not chunk_text:
                continue
            start_s = round(
                (line_start_ms + max(0, int(word_match.group(1)))) / 1000.0, 3
            )
            end_s = round(start_s + max(0, int(word_match.group(2))) / 1000.0, 3)
            if end_s <= start_s:
                end_s = round(start_s + 0.25, 3)
            chunks.append((start_s, end_s, chunk_text))
            joined += chunk_text
        line_text = joined.strip()
        if not line_text or _KRC_CREDIT_RE.match(line_text):
            continue
        lines.append((line_start_ms / 1000.0, line_text))
        words_out.append(chunks)
    return lines, words_out


_LRC_LINE_STAMP_RE = __import__("re").compile(r"\[(\d+):(\d{1,2})(?:[.:](\d+))?\]")
_LRCRED_WORD_TAG_RE = __import__("re").compile(r"<(\d+):(\d{1,2})(?:[.:](\d+))?>")


def _lyric_stamp_seconds(match) -> float:
    fraction = match.group(3) or ""
    extra = float(f"0.{fraction}") if fraction else 0.0
    return int(match.group(1)) * 60 + int(match.group(2)) + extra


def parse_lrcred_lrc(
    text: str,
) -> tuple[list[tuple[float, str]], list[list[tuple[float, float, str]]]]:
    """LRC lrc.red: пословные теги <mm:ss.xx> и обычные строки [mm:ss.xx]."""
    raw_entries: list[tuple[float, list[list], Optional[float]]] = []
    for raw in str(text or "").splitlines():
        row = raw.strip()
        stamp = _LRC_LINE_STAMP_RE.match(row)
        if not stamp:
            continue
        line_start = _lyric_stamp_seconds(stamp)
        body = row[stamp.end() :]
        tags = list(_LRCRED_WORD_TAG_RE.finditer(body))
        if not tags:
            line_text = body.strip()
            if line_text:
                raw_entries.append((line_start, [], line_text))  # type: ignore[arg-type]
            continue
        pieces: list[list] = []
        prefix = body[: tags[0].start()]
        if prefix.strip():
            pieces.append([line_start, prefix])
        trailing_end: Optional[float] = None
        for index, tag in enumerate(tags):
            tag_time = _lyric_stamp_seconds(tag)
            piece_end = tags[index + 1].start() if index + 1 < len(tags) else len(body)
            piece_text = body[tag.end() : piece_end]
            if piece_text:
                pieces.append([tag_time, piece_text])
            else:
                trailing_end = tag_time
        if not pieces:
            continue
        line_text = "".join(str(piece[1]) for piece in pieces).strip()
        if not line_text:
            continue
        raw_entries.append((line_start, pieces, trailing_end, line_text))  # type: ignore[arg-type]
    lines: list[tuple[float, str]] = []
    words_out: list[list[tuple[float, float, str]]] = []
    for index, entry in enumerate(raw_entries):
        line_start = entry[0]
        pieces = entry[1]
        if not pieces:
            lines.append((line_start, str(entry[2])))
            words_out.append([])
            continue
        trailing_end = entry[2]
        line_text = str(entry[3])
        next_start = raw_entries[index + 1][0] if index + 1 < len(raw_entries) else None
        next_line = next_start if next_start and next_start > line_start else None
        chunks: list[tuple[float, float, str]] = []
        for p_index, piece in enumerate(pieces):
            start_s = float(piece[0])
            if p_index + 1 < len(pieces):
                end_s = float(pieces[p_index + 1][0])
            elif trailing_end and trailing_end > start_s:
                end_s = trailing_end
            elif next_line:
                end_s = next_line
            else:
                end_s = start_s + 1.5
            if end_s <= start_s:
                end_s = start_s + 0.25
            if next_line and end_s > next_line:
                end_s = max(start_s + 0.05, next_line)
            chunks.append((start_s, end_s, str(piece[1])))
        lines.append((line_start, line_text))
        words_out.append(chunks)
    return lines, words_out


def _lyrics_json(url: str):
    return http_get_json(url, headers={"User-Agent": INFO_USER_AGENT})


def _lyrics_text(url: str) -> str:
    response = http_session().get(
        url, headers={"User-Agent": INFO_USER_AGENT}, timeout=(8, 20)
    )
    response.raise_for_status()
    return response.text


def lookup_lrcred(
    artist: str,
    title: str,
    duration_s: int = 0,
    get_json=None,
    get_text=None,
) -> LyricResult:
    """Синхронизированный текст с lrc.red (пословный, если он есть у трека)."""
    from urllib.parse import urlencode

    artist = str(artist or "").strip()
    title = str(title or "").strip()
    if not artist or not title:
        return LyricResult()
    get_json = get_json or _lyrics_json
    get_text = get_text or _lyrics_text
    queries: list[str] = []
    for query in (
        f"{title} {artist}",
        f"{clean_lyrics_title(title)} {artist}",
        clean_lyrics_title(title),
    ):
        query = " ".join(str(query or "").split())
        if query and query not in queries:
            queries.append(query)
    candidates: list[tuple[float, str]] = []
    seen: set[str] = set()
    for query in queries:
        try:
            data = get_json("https://lrc.red/search.json?" + urlencode({"q": query}))
        except Exception:
            continue
        hits = data.get("hits") if isinstance(data, dict) else None
        for hit in hits or []:
            if not isinstance(hit, dict):
                continue
            isrc = str(hit.get("isrc") or "").strip()
            if not isrc or isrc in seen:
                continue
            distance = _lyrics_hit_distance(
                hit.get("artist") or "",
                hit.get("title") or "",
                artist,
                title,
                duration_s,
                hit.get("duration") or 0,
            )
            if distance is None:
                continue
            seen.add(isrc)
            candidates.append((distance, isrc))
        if candidates:
            break
    candidates.sort(key=lambda item: item[0])
    for _distance, isrc in candidates[:5]:
        try:
            text = get_text(f"https://lrc.red/s/{isrc}.lrc")
        except Exception:
            continue
        lines, words = parse_lrcred_lrc(text)
        if lines:
            return LyricResult(lines=lines, words=words, source="lrc.red")
    return LyricResult()


def lookup_kugou(
    artist: str,
    title: str,
    duration_s: int = 0,
    get_json=None,
) -> LyricResult:
    """KRC-текст KuGou (пословная синхронизация) по совпавшему кандидату."""
    from urllib.parse import urlencode

    artist = str(artist or "").strip()
    title = str(title or "").strip()
    if not artist or not title:
        return LyricResult()
    get_json = get_json or _lyrics_json
    keyword = f"{artist} - {clean_lyrics_title(title) or title}"
    params = {
        "ver": "1",
        "man": "yes",
        "client": "mobi",
        "keyword": keyword,
        "duration": str(int(duration_s) * 1000) if duration_s > 0 else "",
        "hash": "",
        "album_audio_id": "",
    }
    try:
        data = get_json("https://lyrics.kugou.com/search?" + urlencode(params))
    except Exception:
        return LyricResult()
    raw_candidates = data.get("candidates") if isinstance(data, dict) else None
    candidates: list[tuple[float, int, dict]] = []
    for candidate in raw_candidates or []:
        if not isinstance(candidate, dict):
            continue
        duration_ms = candidate.get("duration") or 0
        try:
            candidate_duration = float(duration_ms) / 1000.0 if duration_ms else 0.0
        except (TypeError, ValueError):
            candidate_duration = 0.0
        distance = _lyrics_hit_distance(
            candidate.get("singer") or "",
            candidate.get("song") or "",
            artist,
            title,
            duration_s,
            candidate_duration,
        )
        if distance is None:
            continue
        try:
            score = int(candidate.get("score") or 0)
        except (TypeError, ValueError):
            score = 0
        candidates.append((distance, -score, candidate))
    candidates.sort(key=lambda item: (item[0], item[1]))
    for _distance, _neg_score, candidate in candidates[:3]:
        lyric_id = candidate.get("id")
        accesskey = candidate.get("accesskey")
        if not lyric_id or not accesskey:
            continue
        download_params = {
            "ver": "1",
            "client": "mobi",
            "id": str(lyric_id),
            "accesskey": str(accesskey),
            "fmt": "krc",
            "charset": "utf8",
        }
        try:
            payload = get_json(
                "https://lyrics.kugou.com/download?" + urlencode(download_params)
            )
            content = payload.get("content") if isinstance(payload, dict) else ""
            if not content:
                continue
            decoded = krc_decrypt(str(content))
        except Exception:
            continue
        lines, words = parse_krc(decoded)
        if not lines:
            lines = parse_lrc(decoded)
            words = []
        if lines:
            return LyricResult(lines=lines, words=words, source="kugou")
    return LyricResult()


def collect_lyrics(
    artist: str,
    title: str,
    duration_s: int = 0,
    allow_plain: bool = False,
    words_only: bool = False,
    lrclib_lookup=None,
    lrcred_lookup=None,
    kugou_lookup=None,
    plain_lookup=None,
) -> LyricResult:
    """Текст из источников по приоритету: LRCLIB, затем lrc.red и KuGou.

    Строчная синхронизация LRCLIB заменяется пословной от lrc.red/KuGou;
    обычный текст берётся только если синхронизации нет и allow_plain=True.
    words_only=True ищет только пословную версию (для апгрейда уже
    показанного строчного текста от YouTube Music).
    """
    artist = str(artist or "").strip()
    title = str(title or "").strip()
    if not artist or not title:
        return LyricResult()
    lrclib_lookup = lrclib_lookup or (lambda a, t, d: lookup_lrclib(a, t, d))
    lrcred_lookup = lrcred_lookup or (lambda a, t, d: lookup_lrcred(a, t, d))
    kugou_lookup = kugou_lookup or (lambda a, t, d: lookup_kugou(a, t, d))
    result = LyricResult()
    if not words_only:
        try:
            base_lines = lrclib_lookup(artist, title, duration_s) or []
        except Exception:
            base_lines = []
        if base_lines:
            result = LyricResult(lines=list(base_lines), source="lrclib")
    for lookup, name in ((lrcred_lookup, "lrc.red"), (kugou_lookup, "kugou")):
        if result.words:
            break
        try:
            found = lookup(artist, title, duration_s)
        except Exception:
            found = None
        if not found or not found.lines:
            continue
        if found.words:
            result = LyricResult(
                lines=list(found.lines),
                words=[list(line) for line in found.words],
                source=found.source or name,
            )
            break
        if not result.lines and not words_only:
            result = LyricResult(
                lines=list(found.lines),
                words=[],
                source=found.source or name,
            )
    if not result.lines and not words_only and allow_plain:
        plain = ""
        if plain_lookup is not None:
            try:
                plain = plain_lookup(artist, title, duration_s) or ""
            except Exception:
                plain = ""
        else:
            try:
                plain = lookup_lrclib_plain(artist, title, duration_s) or ""
            except Exception:
                plain = ""
            if not plain:
                try:
                    plain = lookup_lyrics_ovh(artist, title) or ""
                except Exception:
                    plain = ""
        if plain:
            result.plain = str(plain).strip()
    return result


def word_line_layout(
    words: list[tuple[float, float, str]],
) -> tuple[str, list[tuple[int, int, float, float]]]:
    """Текст строки из пословных кусков и диапазоны символов для подсветки."""
    raw = "".join(str(word[2]) for word in words)
    stripped = raw.strip()
    if not stripped:
        return "", []
    left = len(raw) - len(raw.lstrip())
    right = len(raw.rstrip())
    ranges: list[tuple[int, int, float, float]] = []
    cursor = 0
    for start_s, end_s, chunk in words:
        chunk_text = str(chunk)
        char_start, char_end = cursor, cursor + len(chunk_text)
        cursor = char_end
        visible_start = max(char_start, left)
        visible_end = min(char_end, right)
        if visible_end > visible_start:
            ranges.append(
                (
                    visible_start - left,
                    visible_end - left,
                    float(start_s),
                    float(end_s),
                )
            )
    return stripped, ranges


def lyrics_word_state(
    ranges: list[tuple[int, int, float, float]], position_s: float
) -> tuple[int, int]:
    """Сколько кусков уже пропето и индекс текущего куска (-1, если пауза)."""
    sung = 0
    current = -1
    for index, (_cs, _ce, start_s, end_s) in enumerate(ranges):
        if position_s >= end_s:
            sung += 1
        elif position_s >= start_s:
            current = index
    return sung, current


def has_network(timeout: float = 1.5) -> bool:
    """Быстрая проверка: сеть отвечает (чтобы не дёргать yt-dlp впустую)."""
    import socket

    try:
        socket.create_connection(("1.1.1.1", 53), timeout=timeout).close()
        return True
    except OSError:
        return False


def mpv_audio_filter(profile: str) -> str:
    """Аудио-фильтр mpv под выбранный звуковой профиль.

    Наушники: bs2b (Bauer crossfeed, пресет cmoy) — есть в сборке mpv.
    binaural здесь запасной вариант, если SOFA-файл не найден; обычно
    профиль собирает sofalizer в mpv_music_chain/mpv_audio_chain.
    """
    return {
        "cinema": "stereowiden",
        "headphones": "bs2b=profile=cmoy",
        "binaural": "bs2b=profile=cmoy",
    }.get(profile or "stereo", "")


MPV_CHANNELS = ["FL", "FR", "FC", "LFE", "BL", "BR"]


def load_calibration(settings) -> tuple[list[float], list[float], float]:
    """Читает калибровку 5.1: расстояния (м), уровни (дБ), буст центра (дБ)."""

    def parse(key: str, default: float) -> list[float]:
        raw = str(settings.value(key, "") or "")
        try:
            values = [float(x) for x in raw.split(",") if x.strip()]
        except ValueError:
            values = []
        return (values + [default] * 6)[:6]

    try:
        center = float(settings.value("calib_center", 0.0) or 0.0)
    except (TypeError, ValueError):
        center = 0.0
    return parse("calib_dist", 2.0), parse("calib_trim", 0.0), center


def mpv_audio_chain(
    surround: bool,
    source_channels: int = 0,
    profile_filter: str = "",
    dist_m: Optional[list[float]] = None,
    trim_db: Optional[list[float]] = None,
    center_boost_db: float = 0.0,
    limiter: float = 0.89,
    upmix_mode: str = "auto",
    compressor: str = "",
    pre_gain_db: Optional[float] = None,
    dialogue_boost_db: float = 0.0,
    dialogue_presence_db: float = 0.0,
    hrtf_filter: str = "",
    fx_filter: str = "",
) -> str:
    """Строка af для mpv.

    В 5.1: стерео-источник апмиксуется (surround), для настоящего 5.1 -
    только приведение layout. Затем уровни (pan), задержки (adelay) и лимитер.
    Профили stereowiden/bs2b в 5.1 не применяются: они для стерео/наушников.
    hrtf_filter (sofalizer) превращает 5.1 в бинауральное стерео и имеет
    приоритет над surround: цепочка сама делает апмикс/layout до него.
    fx_filter - эффекты «Улучшение»/«Ночной режим» (бас, эксайтер, динамика).
    """
    gain_filter = f"volume={pre_gain_db:.2f}dB" if pre_gain_db is not None else ""
    dlg = dialogue_graph(source_channels, dialogue_boost_db, dialogue_presence_db)
    dlg_parts = [gg for gg in (dlg, DIALOGUE_COMPRESSOR if dlg else "") if gg]
    # порядок: DRC -> усиление -> FxSound -> диалоги -> апмикс -> калибровка -> лимитер
    if hrtf_filter:
        parts = [pp for pp in (compressor, gain_filter, fx_filter, *dlg_parts) if pp]
        parts += _surround_parts(
            source_channels, upmix_mode, dist_m, trim_db, center_boost_db
        )
        parts.append(hrtf_filter)
        parts.append(f"alimiter=limit={limiter}:level=0:latency=1")
        return "lavfi=[" + ",".join(parts) + "]"
    if not surround:
        if not compressor and not gain_filter and not dlg and not fx_filter:
            return profile_filter
        parts = [compressor, gain_filter, fx_filter, *dlg_parts, profile_filter]
        parts = [pp for pp in parts if pp]
        parts.append(f"alimiter=limit={limiter}:level=0:latency=1")
        return "lavfi=[" + ",".join(parts) + "]"
    parts = [pp for pp in (compressor, gain_filter, fx_filter, *dlg_parts) if pp]
    parts += _surround_parts(
        source_channels, upmix_mode, dist_m, trim_db, center_boost_db
    )
    parts.append(f"alimiter=limit={limiter}:level=0:latency=1")
    return "lavfi=[" + ",".join(parts) + "]"


def _surround_parts(
    source_channels: int,
    upmix_mode: str = "auto",
    dist_m: Optional[list[float]] = None,
    trim_db: Optional[list[float]] = None,
    center_boost_db: float = 0.0,
) -> list[str]:
    """Апмикс при стерео-источнике, layout 5.1, уровни и задержки."""
    parts: list[str] = []
    channels = int(source_channels)
    if upmix_mode != "off" and (
        (0 < channels <= 2) or (channels == 0 and upmix_mode == "always")
    ):
        parts.append("surround")  # стерео -> 5.1 (центр, тыл и LFE)
    parts.append("aformat=channel_layouts=5.1")
    dist = list(dist_m or [0.0] * 6)
    trim = list(trim_db or [0.0] * 6)
    gains = [
        10 ** ((db + (center_boost_db if i == 2 else 0.0)) / 20)
        for i, db in enumerate(trim)
    ]
    if any(abs(g - 1.0) > 0.005 for g in gains):
        pan = "pan=5.1|" + "|".join(
            f"{ch}={gain:.3f}*{ch}"
            for ch, gain in zip(MPV_CHANNELS, gains, strict=False)
        )
        parts.append(pan)
    if dist and max(dist) > 0:
        delays = [round((max(dist) - d) / 343.0 * 1000) for d in dist]
        if any(ms > 0 for ms in delays):
            parts.append("adelay=" + "|".join(str(ms) for ms in delays))
    return parts


def _asset_path(rel: str) -> Path:
    """Путь к ресурсу приложения: PyInstaller (_MEIPASS) или корень репозитория."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / rel
    return Path(__file__).resolve().parent / rel


SOFA_HRTF_ASSET = "assets/sofa/mit_kemar_normal_pinna.sofa"


def _lavfi_escape_path(path: str) -> str:
    """Путь для значения опции в lavfi-графе (Windows: C: -> C\\\\:)."""
    return str(path).replace("\\", "/").replace(":", "\\\\:")


def sofa_hrtf_path(settings=None) -> str:
    """SOFA-файл HRTF: пользовательский sofa_hrtf или встроенный MIT KEMAR."""
    custom = ""
    if settings is not None:
        try:
            custom = str(settings.value("sofa_hrtf", "") or "").strip()
        except Exception:
            custom = ""
    if custom:
        try:
            candidate = Path(custom)
            if candidate.is_file():
                return str(candidate)
        except OSError:
            pass
    asset = _asset_path(SOFA_HRTF_ASSET)
    return str(asset) if asset.is_file() else ""


def mpv_hrtf_filter(settings=None) -> str:
    """Фильтр sofalizer для mpv (5.1 -> бинауральное стерео); '' без SOFA."""
    path = sofa_hrtf_path(settings)
    if not path:
        return ""
    return f"sofalizer=sofa={_lavfi_escape_path(path)}:gain=1.0"


ENHANCE_SHADER_FILES = {
    "fsr": ("fsr/FSR.glsl", "fsr/adaptive-sharpen.glsl"),
    "sharpen": ("fsr/adaptive-sharpen.glsl",),
    "anime4k": ("anime4k/Anime4K_Upscale_CNN_x2_M.glsl",),
}
ENHANCE_MODES = ("off", *ENHANCE_SHADER_FILES, "rife")


def enhance_shader_paths(mode: str) -> list[str]:
    """Шейдеры опции «Улучшение видео»: FSR/Adaptive Sharpen/Anime4K."""
    rels = ENHANCE_SHADER_FILES.get(str(mode or "off"), ())
    paths: list[str] = []
    for rel in rels:
        shader = _asset_path(f"assets/shaders/{rel}")
        if shader.exists():
            paths.append(str(shader))
    return paths


RIFE_ASSET_DIR = "assets/rife"


def rife_asset_dir() -> str:
    """Каталог портативного runtime RIFE (rife.vpy + Python + VapourSynth)."""
    root = _asset_path(RIFE_ASSET_DIR)
    if (root / "rife.vpy").is_file() and (root / "python.exe").is_file():
        return str(root)
    return ""


def rife_runtime_env(
    base: Optional[dict[str, str]] = None,
) -> Optional[dict[str, str]]:
    """Окружение mpv для RIFE: PATH с runtime и VSSCRIPT_PATH; None без ассетов."""
    root = rife_asset_dir()
    if not root:
        return None
    env = dict(os.environ if base is None else base)
    path_key = next((key for key in env if key.upper() == "PATH"), "PATH")
    old_path = env.get(path_key, "")
    env[path_key] = root + (os.pathsep + old_path if old_path else "")
    env["VSSCRIPT_PATH"] = str(
        Path(root) / "Lib" / "site-packages" / "vapoursynth" / "vsscript.dll"
    )
    env["YTMW_RIFE_DIR"] = root
    return env


def rife_vf_string(script_path: str = "") -> str:
    """vf для mpv: vapoursynth="C:/.../rife.vpy"; '' если скрипта нет."""
    if script_path:
        path = Path(script_path)
    else:
        root = rife_asset_dir()
        if not root:
            return ""
        path = Path(root) / "rife.vpy"
    if not path.is_file():
        return ""
    return f'vapoursynth="{path.resolve().as_posix()}"'


RTX_VSR_MAX_SCALE = 4.0
RTX_VSR_MIN_GAIN = 1.05


def rtx_prefs_enabled(settings=None) -> bool:
    """Включён ли RTX-фильтр видео (VSR или HDR) в QSettings."""
    try:
        if settings is None:
            settings = QSettings("SubQ", "YouTubeMusicWidget")
        for key in ("rtx_vsr", "rtx_hdr"):
            if str(settings.value(key, "false") or "false").lower() == "true":
                return True
    except Exception:
        return False
    return False


def rtx_vsr_scale(
    src_w: int, src_h: int, target_w: int, target_h: int, fill: bool = False
) -> float:
    """Множитель RTX VSR, чтобы увеличенный кадр покрыл область видео.

    0.0 - апскейл не нужен (источник не меньше цели или нет размеров).
    VSR работает в диапазоне 1.0-4.0: округляем вверх до 0.01, чтобы кадр
    не оказался чуть меньше цели и VO не дотягивал его обычным масштабом.
    """
    try:
        sw, sh = int(src_w), int(src_h)
        tw, th = int(target_w), int(target_h)
    except (TypeError, ValueError):
        return 0.0
    if sw <= 0 or sh <= 0 or tw <= 0 or th <= 0:
        return 0.0
    rx, ry = tw / sw, th / sh
    ratio = max(rx, ry) if fill else min(rx, ry)
    if ratio <= RTX_VSR_MIN_GAIN:
        return 0.0
    if ratio >= RTX_VSR_MAX_SCALE:
        return RTX_VSR_MAX_SCALE
    return math.ceil(round(ratio * 100, 6)) / 100


def rtx_vf_string(scale: float, hdr: bool = False) -> str:
    """Фильтр mpv d3d11vpp для RTX VSR/HDR; пусто - фильтр не нужен."""
    scale_val = max(0.0, float(scale or 0.0))
    use_scale = scale_val > 1.0
    if not use_scale and not hdr:
        return ""
    parts = ["d3d11vpp=scaling-mode=nvidia"]
    if use_scale:
        parts.append(f"scale={scale_val:.2f}")
    if hdr:
        parts.append("nvidia-true-hdr")
    return ":".join(parts)


GOVERNOR_MAX_STEP = 3


def governor_decide(
    dropped_delta: int, frames_delta: int, step: int, healthy_streak: int
) -> tuple[int, int]:
    """Ступень упрощения рендера по доле потерянных кадров за окно.

    Шаг вверх - сразу при доле > 3% (окно от 100 кадров), шаг вниз -
    после трёх подряд здоровых окон (доля < 0,5%): без дёрганий туда-сюда.
    Ступени: 1 - без интерполяции, 2 - без шейдеров, 3 - лёгкое масштабирование.
    """
    step = max(0, min(GOVERNOR_MAX_STEP, int(step)))
    if frames_delta < 100:
        return step, healthy_streak
    ratio = dropped_delta / frames_delta
    if ratio > 0.03:
        return min(GOVERNOR_MAX_STEP, step + 1), 0
    if ratio < 0.005:
        streak = healthy_streak + 1
        if streak >= 3 and step > 0:
            return step - 1, 0
        return step, streak
    return step, healthy_streak


def parse_video_cache_end(state) -> float | None:
    """Конец буферизации главного (видео) демuxer-а из demuxer-cache-state, секунды.

    При отдельном audio-file внешний аудиодемuxer сюда не входит: если
    видеопоток умер (403/EOF у прокси), cache-end застывает, а time-pos
    продолжает расти по аудио — по одному time-pos зависание не видно.
    """
    if not isinstance(state, dict):
        return None
    value = state.get("cache-end")
    if isinstance(value, (int, float)):
        return float(value)
    ts = state.get("ts-per-stream")
    if isinstance(ts, list) and ts and isinstance(ts[0], dict):
        value = ts[0].get("cache-end")
        if isinstance(value, (int, float)):
            return float(value)
    return None


def video_stalled(
    pos_sec: float | None,
    cache_end_sec: float | None,
    cache_age_sec: float,
    *,
    paused: bool = False,
    buffering: bool = False,
) -> bool:
    """Видео отстало от позиции больше чем на 2.5 с, а конец кэша не движется 6 с."""
    if paused or buffering or pos_sec is None or cache_end_sec is None:
        return False
    return (pos_sec - cache_end_sec > 2.5) and cache_age_sec >= 6.0


# Подобрано замером на «Балерине» (2025): прежние threshold=0.25/ratio=2 давали
# LRA ~19.8 (почти без эффекта). Новые параметры в порядке приложения
# (leveling -> цепочка) дают I~-23 LUFS и LRA ~12 LU; пик до лимитера цепочки
# может превышать 0 dBFS, финальный лимитер приложения режет его к потолку 0.89.
DIALOGUE_COMPRESSOR = (
    "acompressor=threshold=0.02:ratio=4:attack=5:release=300:makeup=1.9:detection=rms"
)


def dialogue_boost_for(rec, mode: str) -> tuple[float, float]:
    """(буст центра дБ, presence дБ) режима «Диалоги» по анализу дорожки.

    auto: только когда анализ помечает «тихие диалоги»; буст 3-6 dB по
    разнице фронт/центр. on: всегда (по разнице, если есть). off: ничего.
    """
    if mode == "off":
        return 0.0, 0.0
    gap = dialogue_gap(rec)
    if mode == "auto" and (rec is None or not quiet_dialogue_flag(rec)):
        return 0.0, 0.0
    boost = 4.0 if gap is None else min(6.0, max(3.0, gap))
    return round(float(boost), 2), 2.5


def dialogue_graph(channels: int, boost_db: float, presence_db: float) -> str:
    """Граф усиления центра: 5.1 - split/join с presence-EQ; стерео - подъём середины."""
    if boost_db <= 0 and presence_db <= 0:
        return ""
    if channels >= 3:
        cen = "pan=mono|c0=c2"
        if presence_db > 0:
            cen += f",equalizer=f=2500:t=q:w=1:g={presence_db:g}"
        cen += f",volume={boost_db:.2f}dB"
        rest = "pan=5.1|FL=FL|FR=FR|FC=0*FC|LFE=LFE|BL=BL|BR=BR"
        join = (
            "join=inputs=2:channel_layout=5.1"
            ":map=1.0-FL|1.1-FR|0.0-FC|1.3-LFE|1.4-BL|1.5-BR"
        )
        return (
            f"asplit=2[dg_main][dg_cen0];[dg_cen0]{cen}[dg_cen];"
            f"[dg_main]{rest}[dg_rest];[dg_cen][dg_rest]{join}"
        )
    gain = 10 ** (boost_db / 20.0)
    a = (gain - 1.0) / 2.0
    return f"pan=stereo|c0={1.0 + a:.4f}*c0+{a:.4f}*c1|c1={a:.4f}*c0+{1.0 + a:.4f}*c1"


AUDIO_FX_LABELS = {
    "off": "выкл",
    "enhance": "Улучшение (бас + детали)",
    "night": "Ночной (тихо и ровно)",
}
AUDIO_FX_MODES = tuple(AUDIO_FX_LABELS)


def audio_fx_filter(mode: str = "off") -> str:
    """FxSound-стиль эффекты ровно для mpv (лёгкие lavfi-фильтры).

    enhance: полка низа + эксайтер верхов + динамическая ясность середины.
    night: мягкий компрессор + dynaudnorm + динамический подъём разборчивости
    на тихих местах (тихий просмотр без скачков громкости).
    """
    mode = str(mode or "off")
    if mode == "enhance":
        return (
            "lowshelf=f=90:t=q:w=0.7:g=2.5,"
            "aexciter=amount=1.3:drive=7.5:freq=6500:ceil=9999:blend=0,"
            "adynamicequalizer=threshold=0.2:dfrequency=700:dqfactor=1:"
            "tfrequency=3000:tqfactor=1.4:attack=15:release=150:"
            "ratio=2:range=1.4:mode=boostbelow"
        )
    if mode == "night":
        return (
            "acompressor=threshold=0.063:ratio=2.5:attack=20:release=350:"
            "makeup=2.0:detection=rms,"
            "dynaudnorm=f=250:g=15:p=0.92:m=20:r=0.2,"
            "adynamicequalizer=threshold=0.25:dfrequency=700:dqfactor=1:"
            "tfrequency=3000:tqfactor=1.2:attack=20:release=200:"
            "ratio=2:range=1.6:mode=boostbelow"
        )
    return ""


def music_norm_filter(mode: str = "loudnorm", gain_db: Optional[float] = None) -> str:
    """Нормализация громкости музыки: '' | loudnorm | dynaudnorm | twopass.

    loudnorm отдаёт 192 кГц - сразу возвращаем 48 кГц через aresample.
    dynaudnorm мягче держит громкость в потоке.
    twopass: фиксированное усиление по измерению локального файла (без компрессии,
    без «дыхания»); без измерения (потоки) - обычный однопроходный loudnorm.
    """
    if mode == "dynaudnorm":
        # параметры подобраны bench A5: целевой RMS даёт интегральную -16 LUFS
        # на входах -30/-20/-10, короткий кадр f=100 - быстрый прогрев без "плавания" в первые секунды
        return "dynaudnorm=f=100:g=31:p=0.95:m=30:r=0.15"
    if mode == "twopass":
        if gain_db is not None:
            return f"volume={gain_db:.2f}dB"
        return AUDIO_LOUDNORM + ",aresample=48000"
    if mode == "loudnorm":
        return AUDIO_LOUDNORM + ",aresample=48000"
    return ""


def _drc_compressor_filter(drc: str) -> str:
    """Компрессор для кодеков без dynrng: AC-3/E-AC-3 идут через drc_scale,
    остальные (AAC, FLAC, Opus с YouTube) без него в «ночь/фильм» ничего не делали."""
    if drc == "night":
        return (
            "acompressor=threshold=0.125:ratio=3:attack=20:"
            "release=400:makeup=2:detection=rms"
        )
    if drc == "movie":
        return (
            "acompressor=threshold=0.125:ratio=2.5:attack=20:"
            "release=300:makeup=1:detection=rms"
        )
    return ""


def mpv_music_chain(
    profile: str = "stereo",
    surround: bool = False,
    source_channels: int = 0,
    dist_m: Optional[list[float]] = None,
    trim_db: Optional[list[float]] = None,
    center_boost_db: float = 0.0,
    normalize: str = "loudnorm",
    compressor: str = "",
    loudness_gain_db: Optional[float] = None,
    dialogue_boost_db: float = 0.0,
    dialogue_presence_db: float = 0.0,
    hrtf_filter: str = "",
    upmix_mode: str = "auto",
    fx_filter: str = "",
) -> str:
    """Цепочка для музыки из оригинала: EQ, нормализация, профиль/5.1, лимитер.

    Нормализация стоит до апмикса: громкость измеряется на стерео-источнике,
    а не на синтезированных каналах 5.1. hrtf_filter (sofalizer) заменяет
    профиль/5.1 и выдаёт бинауральное стерео.
    """
    parts: list[str] = [AUDIO_EQ]
    if compressor:
        parts.append(compressor)  # DRC до усиления: динамика -> уровень -> сцена
    norm = music_norm_filter(normalize, loudness_gain_db)
    if norm:
        parts.append(norm)
    if fx_filter:
        parts.append(fx_filter)  # FxSound-эффекты после нормализации
    dlg = dialogue_graph(
        source_channels if source_channels > 0 else 2,
        dialogue_boost_db,
        dialogue_presence_db,
    )
    if dlg:
        parts.append(dlg)
        parts.append(DIALOGUE_COMPRESSOR)
    if hrtf_filter:
        parts += _surround_parts(
            source_channels, upmix_mode, dist_m, trim_db, center_boost_db
        )
        parts.append(hrtf_filter)
    elif surround:
        parts += _surround_parts(
            source_channels, "auto", dist_m, trim_db, center_boost_db
        )
    else:
        profile_filter = mpv_audio_filter(profile)
        if profile_filter:
            parts.append(profile_filter)
    parts.append("alimiter=limit=0.84:level=0:latency=1")
    return "lavfi=[" + ",".join(parts) + "]"


def apply_mpv_audio(
    engine,
    settings,
    source_channels: int,
    music: bool = False,
    local_path: str = "",
    track_ordinal: Optional[int] = None,
) -> None:
    """Применяет профиль/5.1/калибровку/DRC к mpv-движку (видео или музыке)."""
    profile = str(settings.value("audio_profile", "stereo") or "stereo")
    surround = str(settings.value("mpv_51", "false")).lower() == "true"
    upmix = str(settings.value("upmix_mode", "auto") or "auto")
    hrtf = mpv_hrtf_filter(settings) if profile == "binaural" else ""
    binaural = bool(hrtf)
    audio_fx = str(settings.value("audio_fx", "off") or "off")
    drc = str(settings.value("ac3_drc", "movie") or "movie")
    drc_scale = {"off": 0.0, "movie": 0.5, "night": 1.0}.get(drc, 0.5)
    if audio_fx == "night":
        drc_scale = 1.0  # ночной режим усиливает и встроенный DRC AC-3
    engine.set_property("ad-lavc-o", f"drc_scale={drc_scale}")
    # audio-normalize-downmix — булев флаг mpv (значение binaural он отвергает);
    # объём в наушниках даёт bs2b (стерео) или sofalizer (5.1 -> бинаурально)
    engine.set_property("audio-normalize-downmix", "no")
    # pass-through битстрима на ресивер (HDMI/SPDIF): AC3/DTS/TrueHD без декодирования
    spdif = str(settings.value("spdif_passthrough", "false")).lower() == "true"
    engine.set_property("ad-spdif", "ac3,dts,eac3,truehd" if spdif else "")
    fx_filter = audio_fx_filter(audio_fx) if not spdif else ""
    codec = ""
    try:
        codec = str(engine.audio_codec() or "").lower()
    except Exception:
        codec = ""
    compressor = "" if codec in ("ac3", "eac3") else _drc_compressor_filter(drc)
    dist, trim, center = load_calibration(settings)
    loud_gain: Optional[float] = None
    rec = None
    if (
        local_path
        and not str(local_path).startswith(("http://", "https://"))
        and str(settings.value("loudness_local", "true")).lower() == "true"
    ):
        # двухпроходная нормализация локальных файлов: музыка -16 LUFS,
        # кино -23 LUFS (только выравнивание между файлами, динамика цела)
        target = -16.0 if music else -23.0
        rec = (
            load_track_analysis(str(local_path), track_ordinal)
            if track_ordinal is not None
            else None
        )
        if rec is not None:
            loud_gain = linear_gain_db(rec["integrated"], rec["true_peak"], target)
        else:
            loud_gain = loudness_gain_for(str(local_path), target)
    dlg_boost, dlg_presence = 0.0, 0.0
    if local_path and not str(local_path).startswith(("http://", "https://")):
        dlg_rec = rec
        if dlg_rec is None:
            dlg_rec = best_track_analysis(str(local_path))
        dlg_boost, dlg_presence = dialogue_boost_for(
            dlg_rec, str(settings.value("dialogue_mode", "auto") or "auto")
        )
    if music:
        # оригинал без MP3: EQ/громкость/профиль переносим в mpv
        norm = str(settings.value("music_norm", "loudnorm") or "loudnorm")
        engine.set_audio_filter(
            mpv_music_chain(
                profile,
                surround and not binaural,
                source_channels,
                dist,
                trim,
                center,
                normalize=norm,
                compressor=compressor,
                loudness_gain_db=loud_gain,
                dialogue_boost_db=dlg_boost,
                dialogue_presence_db=dlg_presence,
                hrtf_filter=hrtf,
                upmix_mode=upmix,
                fx_filter=fx_filter,
            )
        )
        engine.set_audio_channels("5.1" if surround and not binaural else "auto")
        return
    if binaural:
        engine.set_audio_filter(
            mpv_audio_chain(
                False,
                source_channels,
                "",
                dist,
                trim,
                center,
                upmix_mode=upmix,
                compressor=compressor,
                pre_gain_db=loud_gain,
                dialogue_boost_db=dlg_boost,
                dialogue_presence_db=dlg_presence,
                hrtf_filter=hrtf,
                fx_filter=fx_filter,
            )
        )
        engine.set_audio_channels("auto")
    elif surround:
        engine.set_audio_filter(
            mpv_audio_chain(
                True,
                source_channels,
                profile,
                dist,
                trim,
                center,
                upmix_mode=upmix,
                compressor=compressor,
                pre_gain_db=loud_gain,
                dialogue_boost_db=dlg_boost,
                dialogue_presence_db=dlg_presence,
                fx_filter=fx_filter,
            )
        )
        engine.set_audio_channels("5.1")
    else:
        # stereowiden/bs2b - только для стерео/наушников
        engine.set_audio_filter(
            mpv_audio_chain(
                False,
                source_channels,
                mpv_audio_filter(profile),
                compressor=compressor,
                pre_gain_db=loud_gain,
                dialogue_boost_db=dlg_boost,
                dialogue_presence_db=dlg_presence,
                fx_filter=fx_filter,
            )
            if compressor or loud_gain is not None or dlg_boost > 0 or fx_filter
            else mpv_audio_filter(profile)
        )
        engine.set_audio_channels("auto")


def normalize_lang(raw) -> str:
    """Язык дорожки -> канонический короткий код (ru/en/...), und -> ""."""
    s = str(raw or "").strip().lower()
    if not s or s in ("und", "unknown", "zxx"):
        return ""
    if s.startswith("ru") or s in ("rus",) or "russian" in s or "русск" in s:
        return "ru"
    if s.startswith("en") or "english" in s:
        return "en"
    return s[:2] if len(s) >= 2 and s[:2].isalpha() else s


def _norm_title(t) -> str:
    return " ".join(str(t or "").lower().split())


def _dub_keywords_score(title) -> int:
    import re

    t = str(title or "").lower()
    score = 0
    if "дубляж" in t or "dub" in t or "лицензи" in t:
        score += 300
    if "многоголос" in t:
        score += 200
    if "одноголос" in t:
        score += 100
    if "описательн" in t or "audio descri" in t or re.search(r"\bad\b", t):
        score -= 500
    if "comment" in t or "коммент" in t:
        score -= 500
    return score


def audio_track_score(track: dict, memory=None) -> int:
    """Рейтинг аудиодорожки: русская озвучка прежде всего."""
    lang = normalize_lang(track.get("lang"))
    title = str(track.get("title") or "")
    score = _dub_keywords_score(title)
    if lang == "ru":
        score += 1000
    elif "русск" in title.lower() or "russian" in title.lower():
        score += 800
    if memory and lang == memory[0] and _norm_title(title) == memory[1] and memory[1]:
        score += 10000
    channels = int(track.get("demux-channel-count") or track.get("channels") or 0)
    if channels > 2:
        score += (channels - 2) * 10
    codec = str(track.get("codec") or "").lower()
    if codec in ("ac3", "eac3"):
        score += 30
    elif codec == "aac":
        score += 10
    if track.get("default"):
        score += 5
    return score


def audio_tracks_from_ffprobe(streams) -> list[dict]:
    """Аудиодорожки из ffprobe streams -> формат audio_track_score."""
    tracks: list[dict] = []
    for st in streams or []:
        if not isinstance(st, dict) or st.get("codec_type") != "audio":
            continue
        tags = st.get("tags") or {}
        channels = int(st.get("channels") or 0)
        tracks.append(
            {
                "lang": str(tags.get("language") or ""),
                "title": str(tags.get("title") or ""),
                "codec": str(st.get("codec_name") or ""),
                "channels": channels,
                "demux-channel-count": channels,
                "default": bool((st.get("disposition") or {}).get("default")),
                "index": int(st.get("index") or -1),
                "ordinal": len(tracks),
            }
        )
    return tracks


def best_ru_audio_track(tracks) -> Optional[dict]:
    """Лучшая русская дорожка по audio_track_score или None."""
    candidates = [
        t
        for t in (tracks or [])
        if normalize_lang(t.get("lang")) == "ru"
        or "русск" in str(t.get("title") or "").lower()
        or "russian" in str(t.get("title") or "").lower()
    ]
    if not candidates:
        return None
    return max(candidates, key=audio_track_score)


def dub_badge(tracks) -> str:
    """Бейдж русской озвучки: 'RU · Дубляж · 5.1' (или '' если RU нет)."""
    best = best_ru_audio_track(tracks)
    if best is None:
        return ""
    title = str(best.get("title") or "").lower()
    if "дубляж" in title or "dub" in title or "лицензи" in title:
        kind = "Дубляж"
    elif "многоголос" in title:
        kind = "многоголосый"
    elif "одноголос" in title:
        kind = "одноголосый"
    else:
        kind = ""
    channels = int(best.get("demux-channel-count") or best.get("channels") or 0)
    ch_label = {6: "5.1", 8: "7.1"}.get(channels, "")
    if not ch_label and channels > 2:
        ch_label = f"{channels} кан."
    parts = ["RU"] + ([kind] if kind else []) + ([ch_label] if ch_label else [])
    return " · ".join(parts)


def probe_audio_tracks(path: str) -> list[dict]:
    """Аудиодорожки файла через ffprobe (пустой список при ошибке)."""
    ffprobe = _ffprobe_bin()
    if not ffprobe:
        return []
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-show_streams", "-of", "json", str(path)],
            capture_output=True,
            timeout=30,
        )
        data = json.loads(proc.stdout.decode("utf-8", "replace") or "{}")
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    return audio_tracks_from_ffprobe(data.get("streams"))


def _local_dub_index_path() -> Path:
    return _app_data_dir() / "local_dub_index.json"


def load_local_dub_index() -> dict:
    try:
        data = json.loads(_local_dub_index_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_local_dub_index(index: dict) -> None:
    _write_json_file(_local_dub_index_path(), index)


def _ffmpeg_exe() -> Optional[str]:
    """Путь к ffmpeg (системный или из типичных мест, как _find_ffmpeg)."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    folder = _find_ffmpeg()
    if folder:
        candidate = Path(folder) / (
            "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
        )
        if candidate.exists():
            return str(candidate)
    return None


def parse_loudnorm_json(text: str) -> Optional[dict]:
    """JSON-блок анализа loudnorm из stderr ffmpeg -> {i,tp,lra,thresh,offset}."""
    raw = str(text or "")
    start, end = raw.rfind("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(raw[start : end + 1])
    except ValueError:
        return None
    out: dict[str, float] = {}
    for src, dst in (
        ("input_i", "i"),
        ("input_tp", "tp"),
        ("input_lra", "lra"),
        ("input_thresh", "thresh"),
        ("target_offset", "offset"),
    ):
        try:
            out[dst] = float(data[src])
        except (KeyError, TypeError, ValueError):
            return None
    if out["i"] <= -60:  # тишина: измерять нечего
        return None
    return out


def linear_gain_db(
    measured_i: float,
    measured_tp: float,
    target_i: float,
    ceiling_db: float = -1.5,
    max_gain_db: float = 12.0,
) -> float:
    """Фиксированное усиление до целевой громкости, обрезанное по пику.

    Эквивалент loudnorm linear=true: если усиление упёрлось бы в потолок
    true-peak, применяем обрезанное значение - динамика при этом цела,
    интегральная громкость лишь немного не дотягивает до цели.
    """
    gain = float(target_i) - float(measured_i)
    gain = min(gain, float(ceiling_db) - float(measured_tp))
    return round(max(-max_gain_db, min(max_gain_db, gain)), 2)


def _loudness_db_path() -> Path:
    return _app_data_dir() / "local_loudness.sqlite3"


def _loudness_connect():
    import sqlite3

    db_path = _loudness_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS local_loudness (
            path TEXT PRIMARY KEY,
            size INTEGER NOT NULL,
            mtime REAL NOT NULL,
            integrated REAL NOT NULL,
            true_peak REAL NOT NULL,
            lra REAL,
            thresh REAL,
            offset REAL,
            has_video INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    return conn


def save_loudness(
    path: str, size: int, mtime: float, meas: dict, has_video: bool
) -> None:
    """Сохраняет измерение в SQLite. Теги в пользовательские файлы не пишем."""
    with _loudness_connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO local_loudness"
            " (path, size, mtime, integrated, true_peak, lra, thresh, offset, has_video)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(path),
                int(size),
                float(mtime),
                float(meas["i"]),
                float(meas["tp"]),
                float(meas.get("lra") or 0.0),
                float(meas.get("thresh") or 0.0),
                float(meas.get("offset") or 0.0),
                1 if has_video else 0,
            ),
        )


def load_loudness(path: str) -> Optional[dict]:
    """Измерение из SQLite; None, если нет записи или файл изменился."""
    try:
        st = Path(path).stat()
    except OSError:
        return None
    with _loudness_connect() as conn:
        row = conn.execute(
            "SELECT * FROM local_loudness WHERE path = ?", (str(path),)
        ).fetchone()
    if (
        row is None
        or row["size"] != st.st_size
        or abs(row["mtime"] - st.st_mtime) > 0.001
    ):
        return None
    return dict(row)


def loudness_gain_for(path: str, target_i: float) -> Optional[float]:
    """Фиксированное усиление (дБ) для файла под целевую громкость LUFS."""
    rec = load_loudness(path)
    if rec is None:
        return None
    return linear_gain_db(rec["integrated"], rec["true_peak"], target_i)


def measure_loudnorm(path: str, timeout: int = 900) -> Optional[dict]:
    """Первый проход loudnorm по файлу: интегральная громкость и пик (вся дорожка)."""
    exe = _ffmpeg_exe()
    if not exe:
        return None
    cmd = [
        exe,
        "-nostdin",
        "-threads",
        "1",
        "-filter_threads",
        "1",
        "-v",
        "info",
        "-i",
        str(path),
        "-vn",
        "-sn",
        "-dn",
        "-af",
        "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json",
        "-f",
        "null",
        "-",
    ]
    if not _LOUDNORM_SEM.acquire(blocking=False):
        # другой замер уже идёт: подождём освобождения, но не вечно
        if not _LOUDNORM_SEM.acquire(timeout=timeout):
            return None
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
            creationflags=_background_process_flags(),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        _LOUDNORM_SEM.release()
    return parse_loudnorm_json(proc.stderr.decode("utf-8", "replace"))


ANALYZER_VERSION = 2
_LOUDNESS_HOLD = threading.Event()
# loudnorm-проходы идут строго по одному: пять параллельных ffmpeg жгли ядра
_LOUDNORM_SEM = threading.Semaphore(1)


def _background_process_flags() -> int:
    """Флаги фонового ffmpeg: без окна и с пониженным приоритетом CPU."""
    flags = _hidden_process_flags()
    if sys.platform == "win32":
        flags |= 0x00004000  # BELOW_NORMAL_PRIORITY_CLASS
    return flags


def _wait_loudness_hold() -> None:
    """Пауза фонового анализа громкости на время видео (флаг установлен)."""
    while _LOUDNESS_HOLD.is_set():
        time.sleep(0.5)


_LOUDNORM_AF = "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json"


def _track_connect():
    import sqlite3

    db_path = _loudness_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS local_track_analysis (
            path TEXT NOT NULL,
            stream_index INTEGER NOT NULL,
            ordinal INTEGER NOT NULL,
            size INTEGER NOT NULL,
            mtime REAL NOT NULL,
            integrated REAL NOT NULL,
            true_peak REAL NOT NULL,
            lra REAL,
            thresh REAL,
            offset REAL,
            center_i REAL,
            fronts_i REAL,
            codec TEXT NOT NULL DEFAULT '',
            channels INTEGER NOT NULL DEFAULT 0,
            lang TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '',
            has_video INTEGER NOT NULL DEFAULT 0,
            analyzer_version INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY (path, stream_index)
        )
        """
    )
    return conn


def _measure_loudnorm_af(path, af, stream_index=None, timeout=900):
    """Один проход loudnorm по конкретной дорожке с заданным фильтром."""
    exe = _ffmpeg_exe()
    if not exe:
        return None
    cmd = [exe, "-nostdin", "-v", "info", "-i", str(path)]
    if stream_index is not None and int(stream_index) >= 0:
        cmd += ["-map", f"0:{int(stream_index)}"]
    cmd += ["-vn", "-sn", "-dn", "-af", af, "-f", "null", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_loudnorm_json(proc.stderr.decode("utf-8", "replace"))


def analyze_track(path, meta, has_video: bool = False) -> Optional[dict]:
    """Измерение дорожки: полный микс + (при >=3 каналах) центр и фронт.

    Ветки меряются отдельными проходами: в одном процессе блоки loudnorm
    печатаются не в порядке выходов (проверено на тестовом 5.1 файле -
    порядок обратный), надёжно разделить их нельзя.
    """
    channels = int(meta.get("channels") or meta.get("demux-channel-count") or 0)
    sidx_raw = int(meta.get("index") or -1)
    sidx = sidx_raw if sidx_raw >= 0 else None
    full = _measure_loudnorm_af(path, _LOUDNORM_AF, sidx)
    if full is None:
        return None
    center_i = fronts_i = None
    if channels >= 3:
        cen = _measure_loudnorm_af(path, "pan=mono|c0=c2," + _LOUDNORM_AF, sidx)
        fr = _measure_loudnorm_af(path, "pan=stereo|c0=c0|c1=c1," + _LOUDNORM_AF, sidx)
        center_i = cen["i"] if cen else None
        fronts_i = fr["i"] if fr else None
    try:
        st = Path(path).stat()
    except OSError:
        return None
    rec = {
        "path": str(path),
        "stream_index": sidx if sidx is not None else -1,
        "ordinal": int(meta.get("ordinal") or 0),
        "size": st.st_size,
        "mtime": st.st_mtime,
        "integrated": full["i"],
        "true_peak": full["tp"],
        "lra": full.get("lra"),
        "thresh": full.get("thresh"),
        "offset": full.get("offset"),
        "center_i": center_i,
        "fronts_i": fronts_i,
        "codec": str(meta.get("codec") or ""),
        "channels": channels,
        "lang": str(meta.get("lang") or ""),
        "title": str(meta.get("title") or ""),
        "has_video": 1 if has_video else 0,
        "analyzer_version": ANALYZER_VERSION,
    }
    with _track_connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO local_track_analysis"
            " (path, stream_index, ordinal, size, mtime, integrated, true_peak,"
            " lra, thresh, offset, center_i, fronts_i, codec, channels, lang,"
            " title, has_video, analyzer_version)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                rec["path"],
                rec["stream_index"],
                rec["ordinal"],
                rec["size"],
                rec["mtime"],
                rec["integrated"],
                rec["true_peak"],
                rec["lra"],
                rec["thresh"],
                rec["offset"],
                rec["center_i"],
                rec["fronts_i"],
                rec["codec"],
                rec["channels"],
                rec["lang"],
                rec["title"],
                rec["has_video"],
                rec["analyzer_version"],
            ),
        )
    return rec


def _track_rec_valid(row, path) -> Optional[dict]:
    if row is None:
        return None
    try:
        st = Path(path).stat()
    except OSError:
        return None
    if row["size"] != st.st_size or abs(row["mtime"] - st.st_mtime) > 0.001:
        return None
    return dict(row)


def load_track_analysis(path: str, ordinal) -> Optional[dict]:
    """Анализ дорожки по её порядковому номеру среди аудиодорожек файла."""
    if ordinal is None:
        return None
    with _track_connect() as conn:
        row = conn.execute(
            "SELECT * FROM local_track_analysis WHERE path = ? AND ordinal = ?"
            " AND analyzer_version = ?",
            (str(path), int(ordinal), ANALYZER_VERSION),
        ).fetchone()
    return _track_rec_valid(row, path)


def best_track_analysis(path: str) -> Optional[dict]:
    """Анализ «главной» дорожки файла (русская в приоритете) для бейджа."""
    with _track_connect() as conn:
        row = conn.execute(
            "SELECT * FROM local_track_analysis WHERE path = ? AND analyzer_version = ?"
            " ORDER BY (lang = 'ru') DESC, ordinal ASC LIMIT 1",
            (str(path), ANALYZER_VERSION),
        ).fetchone()
    return _track_rec_valid(row, path)


def dialogue_gap(rec) -> Optional[float]:
    """Фронт минус центр, дБ: >0 - центр тише фронта (диалоги тонут)."""
    if not rec or rec.get("center_i") is None or rec.get("fronts_i") is None:
        return None
    return float(rec["fronts_i"]) - float(rec["center_i"])


def quiet_dialogue_flag(rec) -> bool:
    """Пометка «тихие диалоги»: центр заметно тише фронта или огромный диапазон."""
    gap = dialogue_gap(rec)
    return bool(
        (gap is not None and gap >= 3.0) or float(rec.get("lra") or 0.0) >= 18.0
    )


def track_badge_for_path(path: str) -> str:
    """Хвост бейджа списка: '-29 LUFS · диапазон 23 LU · тихие диалоги'."""
    rec = best_track_analysis(path)
    if rec is None:
        return ""
    parts = [f"{float(rec['integrated']):.0f} LUFS"]
    if rec.get("lra") is not None:
        parts.append(f"диапазон {float(rec['lra']):.0f} LU")
    gap = dialogue_gap(rec)
    if gap is not None and gap >= 3.0:
        parts.append("тихие диалоги")
    elif float(rec.get("lra") or 0.0) >= 18.0:
        # Диалоги отдельно не измерялись — честно подписываем диапазон.
        parts.append("большой динамический диапазон")
    return " · ".join(parts)


def dub_series_key(source: str) -> str:
    """Ключ памяти выбора дорожки: папка сериала или хост+первый сегмент URL."""
    s = str(source or "")
    if s.startswith(("http://", "https://")):
        try:
            from urllib.parse import urlparse

            parsed = urlparse(s)
            first = parsed.path.split("/")[1] if len(parsed.path.split("/")) > 1 else ""
            return f"{parsed.netloc}/{first}"[:90]
        except Exception:
            return s[:60]
    norm = s.replace("\\", "/")
    return norm.rsplit("/", 2)[0] if "/" in norm else norm


MPV_MENU_CONF = "\n".join(
    [
        "Пауза\tcycle pause",
        "Дорожки\t$tracks",
        "Скорость",
        "\t50%\tset speed 0.5\tchecked=speed == 0.5",
        "\t100%\tset speed 1\tchecked=speed == 1",
        "\t125%\tset speed 1.25\tchecked=speed == 1.25",
        "\t150%\tset speed 1.5\tchecked=speed == 1.5",
        "\t200%\tset speed 2\tchecked=speed == 2",
        "Субтитры (цикл)\tcycle sub",
        "Аудио (цикл)\tcycle audio",
        "Скриншот\tscreenshot",
        'Повтор файла\tcycle-values loop-file inf no\tchecked=loop_file == "inf"',
        "Заполнить экран\tcycle-values panscan 1 0\tchecked=panscan > 0.999",
        "",
    ]
)

MPV_INPUT_CONF = (
    "MBTN_RIGHT script-binding select/context-menu\n"
    "MENU script-binding select/context-menu\n"
    "Shift+F10 script-binding select/context-menu\n"
)


def mpv_config_dir() -> str:
    """Каталог конфига mpv для видео-движка: контекстное меню по правой кнопке (mpv 0.42).

    Файлы создаются один раз и не перезаписываются (правки пользователя сохраняются),
    кроме добавления новых штатных пунктов меню в уже существующий файл.
    Пустая строка при ошибке — движок запускается без --config-dir, как раньше."""
    folder = _app_data_dir() / "mpv"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        menu = folder / "menu.conf"
        if not menu.exists():
            menu.write_text(MPV_MENU_CONF, encoding="utf-8")
        else:
            _ensure_fill_menu_item(menu)
        inp = folder / "input.conf"
        if not inp.exists():
            inp.write_text(MPV_INPUT_CONF, encoding="utf-8")
    except OSError:
        return ""
    return str(folder)


def _ensure_fill_menu_item(menu_path: Path) -> None:
    """Добавляет пункт «Заполнить экран» в существующий menu.conf (миграция)."""
    line = "Заполнить экран\tcycle-values panscan 1 0\tchecked=panscan > 0.999"
    try:
        text = menu_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return
    if "Заполнить экран" in text:
        return
    if text and not text.endswith("\n"):
        text += "\n"
    with contextlib.suppress(OSError):
        menu_path.write_text(text + line + "\n", encoding="utf-8")


def panscan_for_fill(enabled: bool) -> float:
    """panscan mpv: 1.0 — картинка заполняет экран с кропом краёв, 0 — полосы."""
    return 1.0 if enabled else 0.0


def _system_http_proxy() -> str:
    """Системный прокси из реестра Windows (HKCU Internet Settings) или env."""
    try:
        from urllib.request import getproxies

        env_proxy = getproxies().get("http") or getproxies().get("https")
        if env_proxy:
            return str(env_proxy)
    except Exception:
        pass
    if sys.platform != "win32":
        return ""
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        )
        try:
            enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
            server, _ = winreg.QueryValueEx(key, "ProxyServer")
        finally:
            winreg.CloseKey(key)
        if int(enabled or 0) != 1:
            return ""
        server = str(server or "").strip()
        if not server:
            return ""
        # формат реестра может быть «http=host:port;https=host:port»
        for part in server.split(";"):
            part = part.strip()
            if part.lower().startswith(("http=", "https=")) or "=" not in part:
                host = part.split("=", 1)[-1].strip()
                if host:
                    return host if "://" in host else f"http://{host}"
        return ""
    except Exception:
        return ""


def mpv_launch_args(
    exe: str,
    hwnd: Optional[int],
    pipe: str,
    volume: int = 80,
    audio_filter: str = "",
    audio_channels: str = "auto",
    rtx: bool = False,
) -> list[str]:
    """Аргументы запуска mpv: встроен в окно, управление по IPC.

    Профиль рендера намеренно лёгкий: spline36 вместо ewa_lanczossharp,
    без interpolation/deband/динамического tone-mapping — тяжёлый профиль
    на gpu-next давал перекомпиляции шейдеров по 4–14 с и перегруз в fullscreen.
    rtx=True (только для окна): нативное d3d11va-декодирование под d3d11vpp.
    """
    hwdec = "d3d11va" if (rtx and hwnd is not None) else "auto-safe"
    args = [
        exe,
        "--no-terminal",
        "--really-quiet",
        "--idle=yes",
        "--keep-open=no",
        "--force-window=no",
        "--no-osc",
        "--no-osd-bar",
        "--osd-level=0",
        "--no-border",
        "--no-window-dragging",
        f"--input-ipc-server={pipe}",
        f"--volume={int(volume)}",
        f"--audio-channels={audio_channels}",
        "--alang=ru,orig,en",
        "--slang=ru,orig,en",
        "--subs-with-matching-audio=forced",
        f"--hwdec={hwdec}",
        "--cache=yes",
        "--demuxer-max-bytes=64MiB",
        "--demuxer-readahead-secs=30",
        "--network-timeout=15",
        "--audio-samplerate=48000",
        "--scale=spline36",
        "--cscale=spline36",
        "--dscale=mitchell",
        "--video-sync=display-resample",
        "--interpolation=no",
        "--tscale=mitchell",
        "--deband=no",
        "--tone-mapping=bt.2390",
        "--hdr-compute-peak=no",
        "--icc-profile-auto=no",
    ]
    proxy = _system_http_proxy()
    if proxy:
        args.append(f"--http-proxy={proxy}")
    if hwnd is not None:
        args.insert(1, f"--wid={int(hwnd)}")
    else:
        # только звук: ни окна, ни видео-выхода
        args.extend(["--no-video", "--audio-display=no", "--vid=no"])
    if audio_filter:
        args.append(f"--af={audio_filter}")
    return args


def _find_ffmpeg() -> Optional[str]:
    """Ищет ffmpeg в PATH и типичных местах установки. Возвращает папку с exe."""
    exe = shutil.which("ffmpeg")
    if exe:
        return str(Path(exe).parent)
    candidates = [
        str(_ffmpeg_tools_dir()),
        r"C:\ffmpeg\bin",
        r"C:\Program Files\ffmpeg\bin",
        r"C:\Program Files (x86)\ffmpeg\bin",
        str(Path.home() / "ffmpeg" / "bin"),
    ]
    for folder in candidates:
        if Path(folder, "ffmpeg.exe").exists():
            return folder
    return None


_CRASH_LOG_HANDLE = None
_QT_MESSAGE_HANDLER = None


def _install_crash_logging() -> None:
    """Пишет падения (включая нативные) в crash.log для диагностики."""
    global _CRASH_LOG_HANDLE
    import faulthandler
    import traceback

    try:
        folder = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / (
            "SubQ/YouTubeMusicWidget"
        )
        folder.mkdir(parents=True, exist_ok=True)
        _rotate_log(folder / "crash.log")
        _rotate_log(folder / "qt.log")
        _CRASH_LOG_HANDLE = open(folder / "crash.log", "a", encoding="utf-8")
        faulthandler.enable(file=_CRASH_LOG_HANDLE, all_threads=True)

        def hook(exc_type, exc, tb):
            with open(folder / "crash.log", "a", encoding="utf-8") as handle:
                handle.write("".join(traceback.format_exception(exc_type, exc, tb)))
            sys.__excepthook__(exc_type, exc, tb)

        sys.excepthook = hook

        # сообщения Qt (в т.ч. qFatal) тоже в лог - иначе в оконной сборке их не видно
        from PyQt6.QtCore import qInstallMessageHandler

        def handler(mode, context, message):
            try:
                with open(folder / "qt.log", "a", encoding="utf-8") as handle:
                    handle.write(f"{mode}: {message}\n")
            except Exception:
                pass

        global _QT_MESSAGE_HANDLER
        _QT_MESSAGE_HANDLER = handler
        qInstallMessageHandler(handler)
    except Exception:
        pass


def _hidden_process_flags() -> int:
    """Флаги, чтобы дочерние процессы не открывали консольных окон."""
    if sys.platform == "win32":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def _patch_subprocess_hidden() -> None:
    """Прячет консольные окна у всех дочерних процессов (yt-dlp, ffmpeg)."""
    if sys.platform != "win32":
        return
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if not flags or getattr(subprocess.Popen, "_hidden_patched", False):
        return
    original = subprocess.Popen

    class _HiddenPopen(original):
        _hidden_patched = True

        def __init__(self, *args, **kwargs):
            if "creationflags" not in kwargs:
                kwargs["creationflags"] = flags
            super().__init__(*args, **kwargs)

    subprocess.Popen = _HiddenPopen


# ----- жизненный цикл дочерних mpv: Job Object + уборка сирот -----

_JOB_KILL_ON_CLOSE = 0x00002000


def _assign_to_job_object(pid: int):
    """Привязывает процесс к Job Object c KILL_ON_JOB_CLOSE.

    При штатном выходе handle закрывает MpvEngine.stop(); при падении
    или taskkill /F приложения OS закрывает все его handle — и Windows
    завершает mpv вместе с джобой: сирот не остаётся. None при ошибке.
    """
    if sys.platform != "win32" or not pid:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class _BasicLimit(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class _IoCounters(ctypes.Structure):
            _fields_ = [("v", ctypes.c_uint64 * 6)]

        class _ExtendedLimit(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BasicLimit),
                ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        kernel32.SetInformationJobObject.restype = wintypes.BOOL
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = _ExtendedLimit()
        info.BasicLimitInformation.LimitFlags = _JOB_KILL_ON_CLOSE
        if not kernel32.SetInformationJobObject(
            job, 9, ctypes.byref(info), ctypes.sizeof(info)
        ):
            kernel32.CloseHandle(job)
            return None
        proc = kernel32.OpenProcess(
            0x0100 | 0x0001, False, pid
        )  # SET_QUOTA | TERMINATE
        if not proc:
            kernel32.CloseHandle(job)
            return None
        ok = kernel32.AssignProcessToJobObject(job, proc)
        kernel32.CloseHandle(proc)
        if not ok:
            kernel32.CloseHandle(job)
            return None
        return job
    except Exception:
        return None


def _close_job_object(job) -> None:
    if not job:
        return
    try:
        import ctypes

        ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(job)
    except Exception:
        pass


def _list_processes() -> list[dict]:
    """Снимок процессов Windows через Toolhelp32: [{pid, ppid, name}]."""
    if sys.platform != "win32":
        return []
    try:
        import ctypes
        from ctypes import wintypes

        class _ProcessEntry32(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel32.Process32FirstW.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_ProcessEntry32),
        ]
        kernel32.Process32FirstW.restype = wintypes.BOOL
        kernel32.Process32NextW.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_ProcessEntry32),
        ]
        kernel32.Process32NextW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        snap = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
        if not snap or snap == ctypes.c_void_p(-1).value:
            return []
        out = []
        entry = _ProcessEntry32()
        entry.dwSize = ctypes.sizeof(entry)
        try:
            if kernel32.Process32FirstW(snap, ctypes.byref(entry)):
                while True:
                    out.append(
                        {
                            "pid": int(entry.th32ProcessID),
                            "ppid": int(entry.th32ParentProcessID),
                            "name": entry.szExeFile,
                        }
                    )
                    if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                        break
        finally:
            kernel32.CloseHandle(snap)
        return out
    except Exception:
        return []


_OWN_MPV_MARKER = "ytmw_mpv_"
_OWN_MPV_MARKERS = ("ytmw_mpv_", "engx_")
_SWEEP_STATS: dict = {}


def _process_creation_time(pid: int):
    """Время создания процесса (FILETIME int64) или None при ошибке."""
    if sys.platform != "win32" or not pid:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetProcessTimes.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
        ]
        kernel32.GetProcessTimes.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x1000, False, int(pid))  # QUERY_LIMITED
        if not handle:
            return None
        try:
            created = wintypes.FILETIME()
            dummy = wintypes.FILETIME()
            if not kernel32.GetProcessTimes(
                handle,
                ctypes.byref(created),
                ctypes.byref(dummy),
                ctypes.byref(dummy),
                ctypes.byref(dummy),
            ):
                return None
            return (int(created.dwHighDateTime) << 32) | int(created.dwLowDateTime)
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return None


def _parent_is_dead(proc, by_pid, alive_pids) -> bool:
    """Родитель мёртв или PID переиспользован: настоящий родитель создан
    строго раньше ребёнка; иначе по этому PID уже другой процесс."""
    ppid = int(proc.get("ppid") or 0)
    if not ppid:
        return False
    parent = by_pid.get(ppid)
    if parent is None:
        return ppid not in alive_pids
    parent_ctime = parent.get("ctime")
    ctime = proc.get("ctime")
    if parent_ctime is not None and ctime is not None and parent_ctime >= ctime:
        return True
    return False


def _orphan_mpv_pids(processes, alive_pids, own_pid: int) -> list[int]:
    """Наши осиротевшие mpv: командная строка содержит IPC-маркер приложения
    (ytmw_mpv_<pid>_<n>), а родитель уже мёртв и не мы сами.

    Чужие mpv (самостоятельно запущенные пользователем) sweep не трогает,
    даже если их родитель умер; без командной строки тоже не трогаем.
    Живой mpv первого экземпляра защищает живой родитель.
    """
    by_pid = {int(p["pid"]): p for p in processes if p.get("pid") is not None}
    out = []
    for proc in processes:
        if str(proc.get("name", "")).lower() != "mpv.exe":
            continue
        cmdline = str(proc.get("cmdline") or "")
        if not any(marker in cmdline for marker in _OWN_MPV_MARKERS):
            continue
        ppid = int(proc.get("ppid") or 0)
        if not ppid or ppid == own_pid:
            continue
        if _parent_is_dead(proc, by_pid, alive_pids):
            out.append(int(proc["pid"]))
    return out


def _foreign_mpv_pids(processes, alive_pids, own_pid: int) -> list[int]:
    """mpv наших движков чужих экземпляров: IPC-маркер есть, родитель жив и не мы.

    Мёртвый родитель - территория _orphan_mpv_pids; здесь только живые чужие
    экземпляры (например, старый процесс в трее), чтобы их звук не мешал нашему.
    """
    out = []
    for proc in processes:
        if str(proc.get("name", "")).lower() != "mpv.exe":
            continue
        ppid = int(proc.get("ppid") or 0)
        if not ppid or ppid == own_pid or ppid not in alive_pids:
            continue
        cmdline = str(proc.get("cmdline") or "")
        if not any(marker in cmdline for marker in _OWN_MPV_MARKERS):
            continue
        out.append(int(proc["pid"]))
    return out


def _foreign_app_pids(rows, own_pid: int, own_ppid: int) -> list[int]:
    """PID чужих экземпляров приложения: exe или python из папки репозитория.

    Свои pid и родитель (PyInstaller-bootloader) исключаем.
    """
    own = {int(own_pid), int(own_ppid or 0)} - {0}
    out = []
    for row in rows or []:
        pid = int(row.get("pid") or 0)
        if not pid or pid in own:
            continue
        name = str(row.get("name") or "").lower()
        exe = str(row.get("exe") or "").lower()
        if name == "enginex player.exe" or (
            name in ("python.exe", "pythonw.exe") and "youtube_music_widget" in exe
        ):
            out.append(pid)
    return out


def _app_instance_rows() -> list[dict]:
    """Процессы экземпляров приложения через CIM: [{pid, name, exe}]."""
    try:
        r = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_Process -Filter "
                "\"Name='EngineX Player.exe' OR Name='python.exe' OR Name='pythonw.exe'\" "
                "| Select-Object ProcessId,Name,ExecutablePath | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            timeout=20,
        )
        raw = r.stdout.decode("utf-8", "replace").strip()
        if not raw:
            return []
        data = json.loads(raw)
        if isinstance(data, dict):
            data = [data]
        return [
            {
                "pid": int(d["ProcessId"]),
                "name": str(d.get("Name") or ""),
                "exe": str(d.get("ExecutablePath") or ""),
            }
            for d in data
            if d.get("ProcessId") is not None
        ]
    except Exception:
        return []


def _mpv_command_lines(pids) -> dict:
    """Командные строки mpv по pid (CIM). При ошибке — пустой словарь (безопасно)."""
    want = {int(x) for x in pids}
    if not want:
        return {}
    try:
        r = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_Process -Filter \"Name='mpv.exe'\" "
                "| Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            timeout=20,
        )
        raw = r.stdout.decode("utf-8", "replace").strip()
        if not raw:
            return {}
        data = json.loads(raw)
        if isinstance(data, dict):
            data = [data]
        return {
            int(d["ProcessId"]): str(d.get("CommandLine") or "")
            for d in data
            if int(d["ProcessId"]) in want
        }
    except Exception:
        return {}


def sweep_orphan_mpv() -> int:
    """На старте убивает только наших осиротевших mpv (IPC-маркер + мёртвый
    родитель). Чужие mpv не трогает. Возвращает число убитых."""
    procs = _list_processes()
    if not procs:
        return 0
    alive = {p["pid"] for p in procs}
    by_pid_all = {p["pid"]: p for p in procs}
    own_pid = os.getpid()
    mpv_procs = [
        p
        for p in procs
        if str(p.get("name", "")).lower() == "mpv.exe"
        and int(p.get("ppid") or 0)
        and int(p["ppid"]) != own_pid
    ]
    # времена создания — только для mpv и их родителей (парa PID+ctime
    # отличает переиспользованный PID от настоящего живого родителя)
    want_ctime = {int(p["pid"]) for p in mpv_procs} | {
        int(p["ppid"]) for p in mpv_procs if p.get("ppid")
    }
    for pid in want_ctime:
        entry = by_pid_all.get(pid)
        if entry is not None:
            entry["ctime"] = _process_creation_time(pid)
    candidates = [p for p in mpv_procs if _parent_is_dead(p, by_pid_all, alive)]
    if candidates:
        cmds = _mpv_command_lines({p["pid"] for p in candidates})
        for proc in candidates:
            proc["cmdline"] = cmds.get(proc["pid"], "")
    stats = {
        "candidates": len(candidates),
        "killed": 0,
        "skipped_no_cmdline": sum(1 for p in candidates if not p.get("cmdline")),
        "skipped_foreign": sum(
            1
            for p in candidates
            if p.get("cmdline") and not any(m in p["cmdline"] for m in _OWN_MPV_MARKERS)
        ),
    }
    killed = 0
    for pid in _orphan_mpv_pids(procs, alive, own_pid):
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"],
                capture_output=True,
                timeout=10,
            )
            killed += 1
        except Exception:
            pass
    stats["killed"] = killed
    _SWEEP_STATS.clear()
    _SWEEP_STATS.update(stats)
    if candidates or killed:
        log_video(
            f"sweep_orphan_mpv: candidates={stats['candidates']} "
            f"killed={killed} "
            f"skipped_no_cmdline={stats['skipped_no_cmdline']} "
            f"skipped_foreign={stats['skipped_foreign']}"
        )
    return killed


def video_format_selector(max_height: int = VIDEO_MAX_HEIGHT) -> str:
    """Формат yt-dlp: видео до max_height, по возможности H.264 (играет везде).

    max_height <= 0 означает «максимум, без ограничения высоты».
    """
    height = int(max_height)
    if height <= 0:
        return (
            "bestvideo[vcodec^=avc1]+bestaudio[acodec^=mp4a]/bestvideo+bestaudio/best"
        )
    return (
        f"bestvideo[height<={height}][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
        f"bestvideo[height<={height}][vcodec^=avc1]+bestaudio/"
        f"bestvideo[height<={height}]+bestaudio/"
        f"best[height<={height}]/best"
    )


def pick_auto_height(speed_bps: float) -> int:
    """Авто-качество 360..1080 по скорости сети (байт/с)."""
    kbps = max(0.0, float(speed_bps)) / 1024
    if kbps < 400:
        return 360
    if kbps < 800:
        return 480
    if kbps < 1500:
        return 720
    return 1080


def measure_speed_bps(
    url: str,
    headers: Optional[dict] = None,
    duration: float = 2.5,
    max_bytes: int = 3_000_000,
) -> float:
    """Оценивает скорость сети коротким чтением потока (байт/с)."""
    import time

    start = time.monotonic()
    total = 0
    try:
        with http_session().get(
            url, stream=True, timeout=(5, 10), headers=headers or {}
        ) as resp:
            resp.raise_for_status()
            for chunk in resp.iter_content(65536):
                total += len(chunk)
                if time.monotonic() - start >= duration or total >= max_bytes:
                    break
    except Exception:
        return 0.0
    elapsed = max(0.001, time.monotonic() - start)
    return total / elapsed


def _rotate_log(path: Path, max_bytes: int = 1_000_000) -> None:
    """Ограничивает размер лога: старый файл становится .1."""
    try:
        if path.exists() and path.stat().st_size > max_bytes:
            backup = path.with_name(path.name + ".1")
            with contextlib.suppress(OSError):
                backup.unlink()
            path.rename(backup)
    except OSError:
        pass


def log_video(message: str) -> None:
    """Пишет шаги видео-конвейера в файл для диагностики."""
    try:
        folder = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / (
            "SubQ/YouTubeMusicWidget"
        )
        folder.mkdir(parents=True, exist_ok=True)
        _rotate_log(folder / "video.log")
        stamp = __import__("datetime").datetime.now().isoformat(timespec="seconds")
        with open(folder / "video.log", "a", encoding="utf-8") as handle:
            handle.write(f"{stamp} {message}\n")
    except Exception:
        pass


def log_video_stack(message: str, limit: int = 8) -> None:
    """Пишет в лог сообщение и стек вызовов (для поиска багов)."""
    import traceback

    log_video(message + "\n" + "".join(traceback.format_stack(limit=limit)))


WAVE_LOG_MAX_BYTES = 1_500_000
WAVE_LOG_BACKUPS = 3


def log_wave(message: str) -> None:
    """Пишет строку волны в отдельный wave.log (ротация 1.5 МБ × 3)."""
    try:
        folder = _app_data_dir()
        path = folder / "wave.log"
        if path.exists() and path.stat().st_size > WAVE_LOG_MAX_BYTES:
            for index in range(WAVE_LOG_BACKUPS, 1, -1):
                older = folder / f"wave.log.{index - 1}"
                newer = folder / f"wave.log.{index}"
                if older.exists():
                    if newer.exists():
                        newer.unlink()
                    older.rename(newer)
            first = folder / "wave.log.1"
            if first.exists():
                first.unlink()
            path.rename(first)
        stamp = __import__("datetime").datetime.now().isoformat(timespec="seconds")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"{stamp} {message}\n")
    except Exception:
        pass


def parse_lrc(text: str) -> list[tuple[float, str]]:
    """[mm:ss.xx] строка -> [(секунды, текст)] (синхронизированный текст)."""
    import re

    stamp = re.compile(r"\[(\d+):(\d{1,2})(?:[.:](\d+))?\]")
    out: list[tuple[float, str]] = []
    for raw in (text or "").splitlines():
        stamps = list(stamp.finditer(raw))
        if not stamps:
            continue
        line = stamp.sub("", raw).strip()
        if not line:
            continue
        for match in stamps:
            fraction = match.group(3) or ""
            extra = float(f"0.{fraction}") if fraction else 0.0
            out.append((int(match.group(1)) * 60 + int(match.group(2)) + extra, line))
    out.sort()
    return out


def _wrap_ass(text: str, max_chars: int = 42) -> str:
    """Переносит длинную реплику на две строки (ASS-разрыв \\N)."""
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if len(candidate) <= max_chars or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return "\\N".join(lines)


def normalize_cues(
    lines: list[tuple[float, str]],
) -> list[tuple[float, float, str]]:
    """Тайминги -> реплики: по порядку, без дублей, конец - начало следующей."""

    def start_of(item: tuple[float, str]) -> float:
        try:
            return float(item[0])
        except (TypeError, ValueError):
            return 0.0

    cleaned: list[tuple[float, str]] = []
    for start, text in sorted(lines, key=start_of):
        text = " ".join(str(text or "").split())
        if not text:
            continue
        if cleaned and cleaned[-1][1].casefold() == text.casefold():
            continue  # дубль от «накатывающихся» автосубтитров
        cleaned.append((start_of((start, text)), text))
    cues: list[tuple[float, float, str]] = []
    for index, (start, text) in enumerate(cleaned):
        end = cleaned[index + 1][0] if index + 1 < len(cleaned) else start + 4.0
        if end <= start:
            end = start + 1.5
        end = min(end, start + 6.0)  # долгая пауза - реплика кончается раньше
        cues.append((start, end, _wrap_ass(text)))
    return cues


def karaoke_text(text: str, duration_cs: int) -> str:
    """Слова проявляются по очереди (ASS \\kf) - как у YouTube."""
    words = text.replace("\\N", " ").split()
    if not words:
        return text
    weights = [max(1, len(word)) for word in words]
    total = sum(weights)
    parts = []
    for index, (word, weight) in enumerate(zip(words, weights, strict=False)):
        share = max(1, min(150, int(duration_cs * weight / total)))
        tail = " " if index < len(words) - 1 else ""
        parts.append(f"{{\\kf{share}}}{word}{tail}")
    return "".join(parts)


def pick_subtitle(info: dict) -> Optional[dict]:
    """Лучшая дорожка субтитров ролика: ручные ru/en, затем авто ru/en."""
    if not isinstance(info, dict):
        return None

    def choose(tracks: dict) -> Optional[dict]:
        if not isinstance(tracks, dict):
            return None
        for lang in ("ru", "en"):
            for entry in tracks.get(lang) or []:
                if (
                    isinstance(entry, dict)
                    and entry.get("url")
                    and entry.get("ext") == "vtt"
                ):
                    return {"url": entry["url"], "lang": lang}
        for lang, entries in tracks.items():
            for entry in entries or []:
                if (
                    isinstance(entry, dict)
                    and entry.get("url")
                    and entry.get("ext") == "vtt"
                ):
                    return {"url": entry["url"], "lang": lang}
        return None

    manual = choose(info.get("subtitles") or {})
    if manual is not None:
        return {**manual, "auto": False}
    auto = choose(info.get("automatic_captions") or {})
    if auto is not None:
        return {**auto, "auto": True}
    return None


def parse_vtt(text: str) -> list[tuple[float, float, str]]:
    """WebVTT ролика -> [(начало, конец, текст)] без тегов."""
    import re
    from html import unescape

    def to_seconds(stamp: str) -> float:
        parts = stamp.replace(",", ".").split(":")
        if len(parts) == 2:  # MM:SS.mmm
            hours, (minutes, rest) = 0, parts
        elif len(parts) == 3:
            hours, minutes, rest = parts
        else:
            raise ValueError(stamp)
        return int(hours) * 3600 + int(minutes) * 60 + float(rest)

    cues: list[tuple[float, float, str]] = []
    block: list[str] = []
    for raw in (text or "").splitlines() + [""]:
        line = raw.strip()
        if line:
            block.append(line)
            continue
        timing_index = next(
            (index for index, entry in enumerate(block) if "-->" in entry), -1
        )
        if timing_index >= 0 and not block[0].startswith(("NOTE", "STYLE", "REGION")):
            timing = block[timing_index]
            try:
                start_s, end_s = [
                    part.strip().split(" ")[0] for part in timing.split("-->")[:2]
                ]
                start, end = to_seconds(start_s), to_seconds(end_s)
            except (ValueError, IndexError):
                block = []
                continue
            # только строки после тайминга: номер реплики и служебные строки не текст
            body = block[timing_index + 1 :]
            text_line = " ".join(
                unescape(re.sub(r"<[^>]+>", "", entry)).strip() for entry in body
            ).strip()
            if text_line and end > start:
                cues.append((start, end, text_line))
        block = []
    return cues


def merge_rolling_captions(
    cues: list[tuple[float, float, str]],
) -> list[tuple[float, float, str]]:
    """YouTube-автосубтитры «накатываются»: оставляем в реплике только новое."""
    merged: list[tuple[float, float, str]] = []
    previous = ""
    for start, end, text in cues:
        text = " ".join(text.split())
        if previous and text.startswith(previous):
            part = text[len(previous) :].strip()
        else:
            part = text
        previous = text
        if part:
            merged.append((start, end, part))
    return merged


def _escape_ass_text(text: str) -> str:
    """Экранирует текст реплики для ASS: фигурные скобки и обратные черты из текста
    не должны становиться override-тегами libass. Замены полноширинные (｛｝＼) -
    визуально почти те же глифы, синтаксис ASS не затрагивают. Настоящие переводы
    строк и служебные ASS-разрывы (от _wrap_ass) сохраняются как разрывы строк."""
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.replace("\n", "\\N")
    segments = normalized.split("\\N")
    escaped = [
        seg.replace("{", "｛").replace("}", "｝").replace("\\", "＼")
        for seg in segments
    ]
    return "\\N".join(escaped)


def build_ass(
    cues: list[tuple[float, float, str]],
    width: int = 1920,
    height: int = 1080,
    karaoke: bool = True,
) -> str:
    """ASS-файл в стиле YouTube: белый текст на полупрозрачной плашке."""

    def ts(seconds: float) -> str:
        seconds = max(0.0, float(seconds))
        hours = int(seconds // 3600)
        minutes = int(seconds % 3600 // 60)
        rest = seconds % 60
        return f"{hours}:{minutes:02d}:{rest:05.2f}"

    font_size = max(14, int(height * 0.045))
    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {max(320, int(width))}\n"
        f"PlayResY: {max(240, int(height))}\n"
        "ScaledBorderAndShadow: yes\n"
        "WrapStyle: 0\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
        "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding\n"
        # без плашки: белый текст с тонкой обводкой; «непропетые» слова прозрачны
        f"Style: Default,Arial,{font_size},&H00FFFFFF,&H66FFFFFF,&H00000000,"
        "&HFF000000,1,0,0,0,100,100,0,0,1,2,1,2,80,80,48,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n"
    )
    body = []
    for start, end, text in cues:
        duration_cs = max(1, int((end - start) * 100))
        safe = _escape_ass_text(text)
        shown = karaoke_text(safe, duration_cs) if karaoke else safe
        body.append(
            f"Dialogue: 0,{ts(start)},{ts(end)},Default,,0,0,0,,"
            f"{{\\fad(150,150)}}{shown}"
        )
    return header + "\n".join(body) + "\n"


def parse_cropdetect(text: str) -> list[tuple[int, int, int, int]]:
    """Все значения cropdetect из вывода ffmpeg (без пустых кадров)."""
    import re

    values: list[tuple[int, int, int, int]] = []
    for match in re.finditer(r"crop=(\d+):(\d+):(\d+):(\d+)", text or ""):
        w, h, x, y = (int(group) for group in match.groups())
        if w >= 64 and h >= 64:
            values.append((w, h, x, y))
    return values


def union_crop(rects: list[tuple[int, int, int, int]]) -> Optional[tuple]:
    """Наименее агрессивная обрезка: объединение прямоугольников."""
    if not rects:
        return None
    left = min(r[2] for r in rects)
    top = min(r[3] for r in rects)
    right = max(r[2] + r[0] for r in rects)
    bottom = max(r[3] + r[1] for r in rects)
    return right - left, bottom - top, left, top


def filter_crop_outliers(
    rects: list[tuple[int, int, int, int]],
) -> list[tuple[int, int, int, int]]:
    """Отбрасывает тёмные кадры: они дают ложную, слишком сильную обрезку.

    Оставляет прямоугольники, близкие к самому полному из найденных.
    """
    if not rects:
        return []
    max_w = max(r[0] for r in rects)
    max_h = max(r[1] for r in rects)
    kept = [r for r in rects if r[0] >= max_w * 0.97 and r[1] >= max_h * 0.97]
    return kept or rects


def crop_divergence(
    rects: list[tuple[int, int, int, int]], frame_w: int, frame_h: int
) -> float:
    """Максимальное расхождение границ между сценами (доля кадра)."""
    if len(rects) < 2 or frame_w <= 0 or frame_h <= 0:
        return 0.0
    lefts = [r[2] for r in rects]
    tops = [r[3] for r in rects]
    rights = [r[2] + r[0] for r in rects]
    bottoms = [r[3] + r[1] for r in rects]
    horizontal = max(max(lefts) - min(lefts), max(rights) - min(rights)) / frame_w
    vertical = max(max(tops) - min(tops), max(bottoms) - min(bottoms)) / frame_h
    return max(horizontal, vertical)


def normalize_crop(
    crop: Optional[tuple[int, int, int, int]], frame_w: int, frame_h: int
) -> Optional[tuple[int, int, int, int]]:
    """Проверяет обрезку: меньше 2% не нужна, больше 25% с каждой стороны - нет."""
    if not crop or frame_w <= 0 or frame_h <= 0:
        return None
    w, h, x, y = crop
    w = max(16, min(w, frame_w))
    h = max(16, min(h, frame_h))
    x = max(0, min(x, frame_w - w))
    y = max(0, min(y, frame_h - h))
    if w > frame_w * 0.98 and h > frame_h * 0.98:
        return None  # полос практически нет
    if w < frame_w * 0.5 or h < frame_h * 0.5:
        return None  # обрезали бы слишком много - скорее ошибка детектора
    return w - (w % 2), h - (h % 2), x, y


def probe_video_size(path: str) -> tuple[int, int]:
    """Размер кадра видео через ffprobe (0, 0 если не удалось)."""
    ffprobe = _ffprobe_bin()
    if not ffprobe:
        return 0, 0
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "csv=p=0",
                path,
            ],
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=_hidden_process_flags(),
        )
        parts = (proc.stdout or "").strip().split(",")
        if len(parts) >= 2:
            return int(parts[0]), int(parts[1])
    except Exception:
        pass
    return 0, 0


def _bright_crop_rects(
    text: str, min_yavg: float = 48.0
) -> list[tuple[int, int, int, int]]:
    """Прямоугольники cropdetect только с достаточно светлых кадров (signalstats YAVG).

    Тёмные кадры cropdetect ошибочно принимает за чёрные полосы: тёмная сцена
    выглядит как рамка. Порог 48/255 подобран по bench-материалам (нормальные
    клипы YAVG 96-126, затемнённый тест - 38-40) и заведомо консервативен.
    """
    import re

    rects: list[tuple[int, int, int, int]] = []
    pending: list[tuple[int, int, int, int]] = []
    for line in (text or "").splitlines():
        match = re.search(r"crop=(\d+):(\d+):(\d+):(\d+)", line)
        if match:
            w, h, x, y = (int(group) for group in match.groups())
            if w >= 64 and h >= 64:
                pending.append((w, h, x, y))
            continue
        yavg = re.search(r"lavfi\.signalstats\.YAVG=([\d.]+)", line)
        if yavg and pending:
            rect = pending.pop(0)
            if float(yavg.group(1)) >= min_yavg:
                rects.append(rect)
    return rects


def _strip_is_black(ymax: float, yavg: float) -> bool:
    """Полоса по-настоящему чёрная: limited black = 16, шум забитой полосы
    даёт всплески YMAX до ~60 при среднем ~16; яркие детали внутри «полосы»
    (цветы YMAX >100, лампы) означают контент кадра, а не baked bars. Именно
    так cropdetect ошибочно «находил» поля по тёмным углам с растениями на
    реальных записях (bench realworld-autocrop): правая полоса там YMAX=101."""
    return ymax <= 64.0 and yavg <= 30.0


def _strips_are_black(
    path: str,
    positions: list[float],
    frame_w: int,
    frame_h: int,
    crop: tuple[int, int, int, int],
) -> bool:
    import re

    exe = _ffmpeg_exe()
    if not exe:
        return False
    w, h, x, y = crop
    strips: list[tuple[int, int, int, int]] = []
    if x >= 16:
        strips.append((x, h, 0, 0))
    if frame_w - (x + w) >= 16:
        strips.append((frame_w - (x + w), h, x + w, 0))
    if y >= 16:
        strips.append((w, y, x, 0))
    if frame_h - (y + h) >= 16:
        strips.append((w, frame_h - (y + h), x, y + h))
    for sw, sh, sx, sy in strips:
        for position in positions[:2]:
            try:
                proc = subprocess.run(
                    [
                        exe,
                        "-hide_banner",
                        "-v",
                        "info",
                        "-ss",
                        str(position),
                        "-i",
                        path,
                        "-frames:v",
                        "1",
                        "-an",
                        "-vf",
                        f"crop={sw}:{sh}:{sx}:{sy},signalstats,metadata=mode=print",
                        "-f",
                        "null",
                        "-",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    creationflags=_hidden_process_flags(),
                )
            except Exception:
                continue
            text = proc.stderr or ""
            ymax_m = re.search(r"lavfi\.signalstats\.YMAX=([\d.]+)", text)
            yavg_m = re.search(r"lavfi\.signalstats\.YAVG=([\d.]+)", text)
            if not ymax_m or not yavg_m:
                continue
            if not _strip_is_black(float(ymax_m.group(1)), float(yavg_m.group(1))):
                return False
    return True


def detect_crop(
    path: str, frame_w: int, frame_h: int
) -> Optional[tuple[int, int, int, int]]:
    """Ищет запечённые чёрные полосы по нескольким сценам: только светлые кадры,
    объединение прямоугольников; обрезка пропускается при расхождении >3%
    между позициями или если светлых кадров меньше трёх."""
    exe = _ffmpeg_exe()
    if not exe:
        return None
    duration = probe_media_duration(path)
    if duration > 0:
        # проценты длительности: работает и для коротких роликов
        positions = [duration * 0.1, duration * 0.4, duration * 0.7]
    else:
        positions = [5.0, 30.0, 60.0]
    chunks: list[str] = []
    for position in positions:
        try:
            proc = subprocess.run(
                [
                    exe,
                    "-hide_banner",
                    "-v",
                    "info",
                    "-ss",
                    str(position),
                    "-i",
                    path,
                    "-t",
                    "6",
                    "-an",
                    "-vf",
                    "signalstats,cropdetect=limit=24:round=2:reset=0,"
                    "metadata=print:key=lavfi.signalstats.YAVG",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                text=True,
                timeout=120,
                creationflags=_hidden_process_flags(),
            )
            chunks.append(proc.stderr or "")
        except Exception:
            continue
    paired = _bright_crop_rects("\n".join(chunks))
    if len(paired) < 3:
        log_video("autocrop skipped: мало светлых кадров")
        return None
    rects = filter_crop_outliers(paired)
    if not rects:
        return None
    if crop_divergence(rects, frame_w, frame_h) > 0.03:
        log_video("autocrop skipped: формат меняется по сценам")
        return None
    crop = normalize_crop(union_crop(rects), frame_w, frame_h)
    if crop is None:
        return None
    if not _strips_are_black(path, positions, frame_w, frame_h, crop):
        log_video("autocrop skipped: полосы не чёрные (тёмный контент у краёв кадра)")
        return None
    return crop


class MediaSaveWorker(QThread):
    """Скачивает текущий поток в кэш, чтобы его можно было сохранить на диск."""

    finished = pyqtSignal(object)  # (path | None, error | None)

    def __init__(self, song: Song, want_video: bool) -> None:
        super().__init__()
        self.song = song
        self.want_video = want_video

    def run(self) -> None:
        try:
            ensure_ffmpeg()
            if self.want_video:
                path = download_video(
                    self.song.video_id,
                    str(_video_cache_dir()),
                    VIDEO_MAX_HEIGHT,
                    auto_quality=True,
                )
                if path:
                    path = ensure_playable_video(path, str(_video_cache_dir()))
            else:
                path = download_audio_original(
                    self.song.video_id,
                    str(_audio_cache_dir()),
                    self.song.source_url,
                    source=self.song.source,
                )
            self.finished.emit((path, None))
        except Exception as exc:
            self.finished.emit((None, str(exc)))


class CropDetectWorker(QThread):
    """Фоновая автообрезка чёрных полей для файла."""

    finished = pyqtSignal(object)  # (path, crop | None)

    def __init__(self, path: str) -> None:
        super().__init__()
        self.path = path

    def run(self) -> None:
        crop = None
        try:
            width, height = probe_video_size(self.path)
            crop = detect_crop(self.path, width, height)
        except Exception:
            crop = None
        log_video(f"autocrop {self.path}: {crop}")
        self.finished.emit((self.path, crop))


class LocalDubWorker(QThread):
    """Фоновая проба аудиодорожек локальных видео -> {path: badge}."""

    done = pyqtSignal(dict)

    def __init__(self, paths) -> None:
        super().__init__()
        self.paths = list(paths or [])

    def run(self) -> None:
        result: dict[str, str] = {}
        index = load_local_dub_index()
        dirty = False
        for path in self.paths:
            try:
                st = Path(path).stat()
            except OSError:
                continue
            cached = index.get(path)
            if (
                isinstance(cached, dict)
                and cached.get("mtime") == st.st_mtime
                and cached.get("size") == st.st_size
            ):
                result[path] = str(cached.get("badge") or "")
                continue
            badge = dub_badge(probe_audio_tracks(path))
            index[path] = {"mtime": st.st_mtime, "size": st.st_size, "badge": badge}
            dirty = True
            result[path] = badge
        if dirty:
            save_local_dub_index(index)
        self.done.emit(result)


class LocalLoudnessWorker(QThread):
    """Фоновая проба громкости локальных файлов -> SQLite (файлы не правим)."""

    done = pyqtSignal(dict)

    def __init__(self, paths, has_video: bool = False) -> None:
        super().__init__()
        self.paths = list(paths or [])
        self.has_video = bool(has_video)

    def run(self) -> None:
        result: dict[str, float] = {}
        target = -23.0 if self.has_video else -16.0
        for path in self.paths:
            try:
                st = Path(path).stat()
            except OSError:
                continue
            if load_loudness(path) is not None:
                continue
            _wait_loudness_hold()
            meas = measure_loudnorm(path)
            if meas is None:
                log_video(f"loudness measure failed: {path}")
                continue
            save_loudness(path, st.st_size, st.st_mtime, meas, self.has_video)
            result[path] = linear_gain_db(meas["i"], meas["tp"], target)
            log_video(
                f"loudness {path}: I={meas['i']:.1f} TP={meas['tp']:.1f} "
                f"gain={result[path]:.2f} dB (цель {target:.0f} LUFS)"
            )
        self.done.emit(result)


def _queue_loudness_measure(owner, path: str, has_video: bool) -> None:
    """Ленивое измерение громкости при первом проигрывании.

    Один воркер на владельца: пока он работает, пути копятся в очереди и
    обрабатываются последовательно, а не пятью параллельными ffmpeg.
    """
    pending = getattr(owner, "_loud_pending", None)
    if pending is None:
        pending = owner._loud_pending = set()
    if path in pending:
        return
    pending.add(path)
    backlog = owner.__dict__.setdefault("_loud_backlog", [])
    backlog.append((path, has_video))
    worker = owner.__dict__.get("_loud_worker")
    if worker is not None and worker.isRunning():
        return
    _start_next_loudness(owner)


def _start_next_loudness(owner) -> None:
    backlog = owner.__dict__.get("_loud_backlog") or []
    if not backlog:
        return
    batch = list(backlog)
    backlog.clear()
    pending = getattr(owner, "_loud_pending", set())
    worker = LocalLoudnessWorker([p for p, _hv in batch], has_video=bool(batch[0][1]))
    owner._loud_worker = worker

    def _done(_result, _batch=batch, _pending=pending, _owner=owner):
        for p, _hv in _batch:
            _pending.discard(p)
        _start_next_loudness(_owner)

    worker.done.connect(_done)
    worker.start()


class LocalTrackAnalysisWorker(QThread):
    """Фоновая очередь анализа дорожек: выбранная (русская) первой, пауза во время видео."""

    done = pyqtSignal(dict)

    def __init__(self, jobs) -> None:
        super().__init__()
        self.jobs = list(jobs or [])

    def run(self) -> None:
        result: dict[str, dict] = {}
        for job in self.jobs:
            if self.isInterruptionRequested():
                break
            while _LOUDNESS_HOLD.is_set() and not self.isInterruptionRequested():
                # Event.wait() при установленном флаге возвращается сразу же:
                # это был busy-spin на 100% ядра всё время видео, голодавший
                # главный поток. Спим короткими интервалами вместо ожидания.
                time.sleep(0.5)
            path = str(job.get("path") or "")
            try:
                Path(path).stat()
            except OSError:
                continue
            ordinal = job.get("ordinal")
            meta = job.get("meta")
            probed = probe_audio_tracks(path)
            if not probed:
                continue
            if ordinal is None:
                best = best_ru_audio_track(probed) or max(probed, key=audio_track_score)
                ordinal = int(best.get("ordinal") or 0)
                meta = best
            elif meta is None or int(meta.get("index") or -1) < 0:
                if 0 <= int(ordinal) < len(probed):
                    meta = probed[int(ordinal)]
            if meta is None:
                continue
            if load_track_analysis(path, int(ordinal)) is not None:
                continue
            rec = analyze_track(path, meta, bool(job.get("has_video")))
            if rec is not None:
                result[path] = rec
                log_video(
                    f"track analysis {path} ord={ordinal}: I={rec['integrated']:.1f} "
                    f"LRA={float(rec.get('lra') or 0):.1f} center={rec.get('center_i')} "
                    f"fronts={rec.get('fronts_i')}"
                )
        self.done.emit(result)


def has_video_stream(path: str) -> bool:
    """Проверяет, что в файле есть видео-дорожка, а не только звук."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        folder = _find_ffmpeg()
        if folder:
            candidate = Path(folder) / (
                "ffprobe.exe" if sys.platform == "win32" else "ffprobe"
            )
            if candidate.exists():
                ffprobe = str(candidate)
    if not ffprobe:
        return True  # нечем проверить - доверяемся расширению
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=codec_type",
                "-of",
                "csv=p=0",
                path,
            ],
            capture_output=True,
            text=True,
            creationflags=_hidden_process_flags(),
            timeout=30,
        )
        return "video" in (proc.stdout or "").lower()
    except Exception:
        return True


def _find_ffprobe() -> Optional[str]:
    return _ffprobe_bin()


def probe_media_codecs(path: str) -> tuple[Optional[str], Optional[str]]:
    """Возвращает (video_codec, audio_codec) файла через ffprobe."""
    ffprobe = _find_ffprobe()
    if not ffprobe:
        return None, None
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,codec_name",
                "-of",
                "json",
                path,
            ],
            capture_output=True,
            text=True,
            creationflags=_hidden_process_flags(),
            timeout=30,
        )
        import json as _json

        data = _json.loads(proc.stdout or "{}")
    except Exception:
        return None, None
    video = audio = None
    for stream in data.get("streams") or []:
        kind = stream.get("codec_type")
        if kind == "video" and video is None:
            video = stream.get("codec_name")
        elif kind == "audio" and audio is None:
            audio = stream.get("codec_name")
    return video, audio


def video_transcode_args(
    video_codec: Optional[str],
    audio_codec: Optional[str],
    src: str,
    dst: str,
) -> list[str]:
    """Аргументы ffmpeg для подготовки видео к MP4.

    Видео H.264/HEVC совместимо с MP4 — копируем поток как есть; в AAC
    перекодируем только несовместимый звук (AC3/EAC3/DTS/Opus). Полное
    перекодирование в libx264 — только для несовместимого видео (VP9 и т.п.).
    """
    ffmpeg = _find_ffmpeg()
    exe = (
        str(Path(ffmpeg) / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"))
        if ffmpeg
        else "ffmpeg"
    )
    base = [
        exe,
        "-y",
        "-v",
        "error",
        "-i",
        src,
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-sn",
    ]
    if video_codec in VIDEO_MP4_COPY_CODECS:
        if audio_codec is None:
            return base + ["-c:v", "copy", "-an", "-movflags", "+faststart", dst]
        if audio_codec in VIDEO_MP4_AUDIO_COPY_CODECS:
            # уже совместимо: только перепаковка (быстро)
            return base + ["-c", "copy", "-movflags", "+faststart", dst]
        # видео копируем, конвертируем только звук (секунды-минуты)
        return base + [
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            dst,
        ]
    return base + [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        dst,
    ]


def _is_valid_video_file(path) -> bool:
    """Проверка готовности медиафайла через ffprobe: есть видеопоток и длительность.

    Без ffprobe доверяем только ненулевому размеру; недокодированный файл
    (без moov-атома или обрезанный) ffprobe отвергает."""
    candidate = Path(path)
    try:
        if not candidate.is_file() or candidate.stat().st_size < 1024:
            return False
    except OSError:
        return False
    ffprobe = _ffprobe_bin()
    if not ffprobe:
        return True
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type",
                "-of",
                "json",
                str(candidate),
            ],
            capture_output=True,
            text=True,
            creationflags=_hidden_process_flags(),
            timeout=30,
        )
        if proc.returncode != 0:
            return False
        data = json.loads(proc.stdout or "{}")
    except Exception:
        return False
    streams = [s for s in data.get("streams") or [] if isinstance(s, dict)]
    if not any(s.get("codec_type") == "video" for s in streams):
        return False
    raw_duration = (data.get("format") or {}).get("duration")
    if raw_duration is None:
        return True
    try:
        return float(raw_duration) > 0
    except (TypeError, ValueError):
        return False


def _playable_cache_target(path: str, out_dir: str) -> Optional[Path]:
    """Ключ кэша подготовленного видео: путь + размер + mtime исходника."""
    src = Path(path)
    try:
        stat = src.stat()
        resolved = os.path.normcase(str(src.resolve()))
    except OSError:
        return None
    raw = f"{resolved}|{stat.st_size}|{stat.st_mtime_ns}"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
    stem = src.stem[:80] or "video"
    return Path(out_dir) / f"{stem}.{digest}.playable.mp4"


def _pipe_progress_percent(line: str, duration: float) -> Optional[int]:
    """Процент готовности из строки ffmpeg -progress (out_time_ms — микросекунды)."""
    if not duration or duration <= 0 or not line.startswith("out_time_ms="):
        return None
    raw = line.split("=", 1)[1].strip()
    if raw in ("", "N/A", "nan"):
        return None
    try:
        value_us = int(raw)
    except ValueError:
        return None
    if value_us <= 0:
        return 0
    pct = int(min(99.0, (value_us / 1_000_000.0) / duration * 100.0))
    return max(0, pct)


def _run_transcode_process(
    args: list[str],
    *,
    duration: float = 0.0,
    progress=None,
    cancel_event: Optional[threading.Event] = None,
    timeout: float = 14400.0,
) -> tuple[bool, str]:
    """Запуск ffmpeg с прогрессом, отменой и таймаутом. (успех, причина сбоя)."""
    cmd = [args[0], "-progress", "pipe:1", "-nostats", *args[1:]]
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_hidden_process_flags(),
        )
    except OSError as exc:
        return False, f"ffmpeg не запустился: {exc}"
    state = {"cancelled": False, "timed_out": False}
    deadline = time.monotonic() + timeout

    def watchdog() -> None:
        while proc.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                state["cancelled"] = True
                break
            if time.monotonic() > deadline:
                state["timed_out"] = True
                break
            time.sleep(0.2)
        if proc.poll() is None:
            with contextlib.suppress(Exception):
                proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                with contextlib.suppress(Exception):
                    proc.kill()

    threading.Thread(target=watchdog, daemon=True).start()
    tail: list[str] = []
    try:
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.strip()
            if not line:
                continue
            tail.append(line)
            if len(tail) > 40:
                del tail[:-20]
            if progress is not None:
                pct = _pipe_progress_percent(line, duration)
                if pct is not None:
                    with contextlib.suppress(Exception):
                        progress(pct)
        proc.wait(timeout=10)
    except Exception as exc:
        with contextlib.suppress(Exception):
            proc.kill()
        return False, f"ffmpeg прерван: {exc}"
    if state["cancelled"]:
        return False, "cancelled"
    if state["timed_out"]:
        return False, f"превышено время ({int(timeout)} с)"
    if proc.returncode != 0:
        detail = " | ".join(tail[-4:])[:260]
        return False, f"ffmpeg код {proc.returncode}: {detail}"
    return True, ""


_PLAYABLE_GUARD = threading.Lock()
_PLAYABLE_INFLIGHT: dict[str, "_PlayableJob"] = {}
_PLAYABLE_ENCODE_SEM = threading.Semaphore(1)


class _PlayableJob:
    """Одна задача подготовки файла: все ожидающие получают её результат."""

    __slots__ = ("event", "outcome", "result")

    def __init__(self) -> None:
        self.event = threading.Event()
        self.outcome = ""  # done | failed | cancelled
        self.result: Optional[str] = None


def ensure_playable_video(
    path: str,
    out_dir: str,
    *,
    progress=None,
    cancel_event: Optional[threading.Event] = None,
) -> Optional[str]:
    """Готовит видео к воспроизведению без лишнего перекодирования.

    Пишет во временный .part.mp4, проверяет код возврата ffmpeg и результат
    через ffprobe, затем атомарно переименовывает в кэш (путь+размер+mtime
    исходника). Повторные вызовы для того же файла ждут уже идущую задачу и
    получают её результат (ошибка не повторяется каждым ожидающим); проверка
    и удаление общего target делает только владелец задачи. Полное
    перекодирование выполняется не больше одного раза одновременно.
    """
    if path.endswith(".playable.mp4"):
        if _is_valid_video_file(path):
            return path
        log_video(f"invalid prepared video removed: {Path(path).name}")
        with contextlib.suppress(OSError):
            Path(path).unlink(missing_ok=True)
        return None
    video_codec, audio_codec = probe_media_codecs(path)
    log_video(f"codecs video={video_codec} audio={audio_codec}")
    if video_codec is None:
        return path  # не смогли определить - играем как есть
    if (
        video_codec in VIDEO_MP4_COPY_CODECS
        and audio_codec in VIDEO_MP4_AUDIO_COPY_CODECS
        and Path(path).suffix.lower() in (".mp4", ".m4v", ".mov")
    ):
        log_video("already playable - no remux")
        return path
    try:
        Path(out_dir).mkdir(parents=True, exist_ok=True)
    except OSError:
        return path
    target = _playable_cache_target(path, out_dir)
    if target is None:
        return path
    key = os.path.normcase(str(target))
    part = target.with_name(target.stem + ".part.mp4")

    # Один файл готовит одна задача; остальные ждут её результат и не запускают
    # параллельное перекодирование того же фильма.
    while True:
        if cancel_event is not None and cancel_event.is_set():
            return path
        with _PLAYABLE_GUARD:
            existing = _PLAYABLE_INFLIGHT.get(key)
            if existing is None:
                job = _PlayableJob()
                _PLAYABLE_INFLIGHT[key] = job
                break
        if existing.event.wait(timeout=0.5):
            if (
                existing.outcome == "done"
                and existing.result
                and Path(existing.result).exists()
            ):
                return existing.result
            if existing.outcome == "failed":
                return existing.result or path
            # владелец отменил подготовку — попробуем взять задачу на себя
            continue
        if cancel_event is not None and cancel_event.is_set():
            return path

    job.outcome = "cancelled"
    job.result = path
    try:
        if cancel_event is not None and cancel_event.is_set():
            return path
        # target проверяем и удаляем только под ключом inflight: никто другой
        # из ожидающих его не трогает и не получит PermissionError на Windows
        if target.exists():
            if _is_valid_video_file(target):
                job.outcome = "done"
                job.result = str(target)
                return job.result
            log_video(f"stale prepared video removed: {target.name}")
            with contextlib.suppress(OSError):
                target.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            part.unlink(missing_ok=True)
        args = video_transcode_args(video_codec, audio_codec, path, str(part))
        duration = probe_media_duration(path) if progress is not None else 0.0
        full_encode = video_codec not in VIDEO_MP4_COPY_CODECS
        semaphore = _PLAYABLE_ENCODE_SEM if full_encode else contextlib.nullcontext()
        with semaphore:
            ok, error = _run_transcode_process(
                args,
                duration=duration,
                progress=progress,
                cancel_event=cancel_event,
                timeout=14400.0 if full_encode else 900.0,
            )
        if not ok:
            if error != "cancelled":
                log_video(f"prepare video failed: {error}")
                job.outcome = "failed"
            with contextlib.suppress(OSError):
                part.unlink(missing_ok=True)
            return path
        if not _is_valid_video_file(part):
            log_video("prepare video failed: результат не прошёл проверку ffprobe")
            job.outcome = "failed"
            with contextlib.suppress(OSError):
                part.unlink(missing_ok=True)
            return path
        os.replace(part, target)
        log_video(f"video prepared: {target.name}")
        job.outcome = "done"
        job.result = str(target)
        return job.result
    except Exception as exc:
        log_video(f"prepare video error: {exc}")
        job.outcome = "failed"
        with contextlib.suppress(OSError):
            part.unlink(missing_ok=True)
        return path
    finally:
        with _PLAYABLE_GUARD:
            if _PLAYABLE_INFLIGHT.get(key) is job:
                _PLAYABLE_INFLIGHT.pop(key, None)
        job.event.set()


def _find_video_file(out_dir_p: Path, name: str) -> Optional[Path]:
    """Ищет уже готовый видеофайл (yt-dlp может сохранить не только в mp4).

    Подготовленные кэши проверяются ffprobe: битые .playable.mp4 от прошлых
    версий удаляются и не подсовываются плееру как готовые.
    """
    for ext in VIDEO_OUTPUT_EXTS:
        candidate = out_dir_p / f"{name}{ext}"
        if candidate.exists() and has_video_stream(str(candidate)):
            return candidate
    prepared = [out_dir_p / f"{name}.playable.mp4"]
    prepared += sorted(out_dir_p.glob(f"{name}.*.playable.mp4"))
    for candidate in prepared:
        if not candidate.exists():
            continue
        if _is_valid_video_file(candidate):
            return candidate
        log_video(f"broken prepared video removed: {candidate.name}")
        with contextlib.suppress(OSError):
            candidate.unlink(missing_ok=True)
    return None


def cleanup_broken_playables(folder: Path) -> int:
    """Удаляет при старте недокодированные .part.mp4 и невалидные .playable.mp4."""
    removed = 0
    try:
        entries = list(folder.glob("*.mp4"))
    except OSError:
        return 0
    for candidate in entries:
        if candidate.name.endswith(".part.mp4"):
            with contextlib.suppress(OSError):
                candidate.unlink(missing_ok=True)
                removed += 1
            continue
        if not candidate.name.endswith(".playable.mp4"):
            continue
        if _is_valid_video_file(candidate):
            continue
        log_video(f"broken prepared video removed at startup: {candidate.name}")
        with contextlib.suppress(OSError):
            candidate.unlink(missing_ok=True)
            removed += 1
    return removed


_SPEED_CACHE = {"ts": 0.0, "bps": 0.0}
_SPEED_TTL = 300.0  # 5 минут: скорость сети не меняется от трека к треку


def _auto_video_height(video_id: str) -> int:
    """Оценивает скорость сети и выбирает высоту видео 360..1080 (с кэшем)."""
    import time

    now = time.monotonic()
    if _SPEED_CACHE["bps"] and now - _SPEED_CACHE["ts"] < _SPEED_TTL:
        return pick_auto_height(_SPEED_CACHE["bps"])
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True}
    try:
        info, _variant = _extract_with_variants(
            f"https://music.youtube.com/watch?v={video_id}", opts
        )
        formats = [
            f for f in info.get("formats") or [] if f.get("url") and f.get("height")
        ]
        if not formats:
            return 720
        probe = min(formats, key=lambda f: f.get("height") or 9999)
        speed = measure_speed_bps(probe["url"], probe.get("http_headers"))
        _SPEED_CACHE["ts"] = now
        _SPEED_CACHE["bps"] = speed
        return pick_auto_height(speed)
    except Exception:
        return 720


def _ffprobe_bin() -> Optional[str]:
    """Путь к ffprobe: системный, рядом с ffmpeg или в папке tools."""
    found = shutil.which("ffprobe")
    if found:
        return found
    probe_name = "ffprobe.exe" if sys.platform == "win32" else "ffprobe"
    candidates: list[Path] = []
    folder = _find_ffmpeg()
    if folder:
        candidates.append(Path(folder) / probe_name)
    candidates.append(_ffmpeg_tools_dir() / probe_name)
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


def probe_media_duration(path: str) -> float:
    """Длительность файла в секундах (0, если не удалось определить)."""
    ffprobe = _ffprobe_bin()
    if not ffprobe:
        return 0.0
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                path,
            ],
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=_hidden_process_flags(),
        )
        return float((proc.stdout or "0").strip())
    except Exception:
        return 0.0


def video_frame_diffs(frames: list[bytes]) -> list[float]:
    """Средняя разница между соседними кадрами (0 = одна и та же картинка)."""
    diffs: list[float] = []
    for first, second in zip(frames, frames[1:], strict=False):
        if not first or len(first) != len(second):
            continue
        diffs.append(
            round(
                sum(abs(a - b) for a, b in zip(first, second, strict=False))
                / len(first),
                3,
            )
        )
    return diffs


def is_static_video(path: str) -> bool:
    """Определяет art track: во всё время идёт одна и та же обложка."""
    folder = _find_ffmpeg()
    if not folder:
        return False
    ffmpeg = Path(folder) / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    if not ffmpeg.exists():
        return False
    raws: list[bytes] = []
    for timestamp in (2, 6, 12, 25, 50):
        try:
            proc = subprocess.run(
                [
                    str(ffmpeg),
                    "-v",
                    "error",
                    "-ss",
                    str(timestamp),
                    "-i",
                    path,
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=64:64",
                    "-pix_fmt",
                    "gray",
                    "-f",
                    "rawvideo",
                    "pipe:1",
                ],
                capture_output=True,
                timeout=20,
                creationflags=_hidden_process_flags(),
            )
        except Exception:
            continue
        if proc.returncode == 0 and len(proc.stdout) == 64 * 64:
            raws.append(proc.stdout)
    if len(raws) < 3:
        return False  # мало кадров — лучше оставить как есть
    diffs = video_frame_diffs(raws)
    static = bool(diffs) and max(diffs) < 3.0
    log_video(f"static_check path={Path(path).name} diffs={diffs} static={static}")
    return static


def _text_words(text: str) -> set[str]:
    import re

    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def rank_video_candidates(
    entries: list[dict],
    title: str,
    artists: str,
    exclude_id: str,
    target_duration: float = 0.0,
) -> list[tuple[int, str]]:
    """Оценивает результаты YouTube-поиска: настоящий клип выше обложек/лириков."""
    ranked: list[tuple[int, str]] = []
    title_words = _text_words(title) - {
        "the",
        "a",
        "of",
        "feat",
        "ft",
        "with",
        "official",
        "video",
        "music",
    }
    artist = (artists or "").split(",")[0].strip().lower()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        video_id = str(entry.get("id") or "")
        if not video_id or video_id == exclude_id:
            continue
        name = f"{entry.get('title') or ''} {entry.get('channel') or ''}".lower()
        words = _text_words(name)
        score = 3 * len(title_words & words)
        if artist and artist in name:
            score += 4
        if "official" in name:
            score += 4
        if "music video" in name:
            score += 3
        elif "video" in name or "clip" in name or "клип" in name:
            score += 2
        for bad in (
            "lyrics",
            "lyric",
            "live",
            "cover",
            "karaoke",
            "instrumental",
            "remix",
            "slowed",
            "sped",
            "reaction",
            "audio",
            "topic",
            "mashup",
        ):
            if bad in name:
                score -= 5
        duration = float(entry.get("duration") or 0)
        if target_duration > 0 and duration > 0:
            delta = abs(duration - target_duration)
            if delta <= 15:
                score += 4
            elif delta <= 45:
                score += 2
            else:
                score -= 3
        if score >= 4:
            ranked.append((score, video_id))
    ranked.sort(key=lambda item: item[0], reverse=True)
    return ranked


def search_real_video_ids(
    title: str,
    artists: str,
    exclude_id: str,
    target_duration: float = 0.0,
    limit: int = 8,
) -> list[str]:
    """Ищет на YouTube реальный клип вместо статичной обложки YouTube Music."""
    if not _HAS_YTDLP:
        return []
    import re

    artist = (artists or "").split(",")[0].strip()
    clean_title = re.sub(r"\([^)]*\)", " ", title or "").strip()
    query = f"{artist} {clean_title} official video".strip()
    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "skip_download": True,
        "noplaylist": False,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
        entries = list((info or {}).get("entries") or [])
    except Exception as exc:
        log_video(f"clip search failed: {type(exc).__name__}: {exc}")
        return []
    return [
        video_id
        for _score, video_id in rank_video_candidates(
            entries, title, artists, exclude_id, target_duration
        )
    ][:5]


def pick_stream_formats(
    formats: list[dict], max_height: int = 0
) -> Optional[tuple[str, str]]:
    """Выбирает отдельные видео- и аудиопотоки (для мгновенного старта в mpv)."""
    videos = [
        f
        for f in formats
        if f.get("url") and f.get("vcodec") not in (None, "none") and f.get("height")
    ]
    audios = [
        f
        for f in formats
        if f.get("url")
        and f.get("acodec") not in (None, "none")
        and f.get("vcodec") in (None, "none")
    ]
    if not videos or not audios:
        return None
    if max_height and max_height > 0:
        limited = [f for f in videos if int(f["height"]) <= max_height]
        if limited:
            videos = limited
    video = max(
        videos,
        key=lambda f: (
            str(f.get("vcodec") or "").startswith("avc1"),
            int(f.get("height") or 0),
        ),
    )

    def _audio_pick_key(f: dict) -> tuple:
        mapped = {
            "lang": f.get("language") or "",
            "title": f.get("title") or f.get("format_note") or "",
            "codec": f.get("acodec") or "",
            "channels": f.get("audio_channels") or f.get("channels") or 0,
        }
        score = audio_track_score(mapped)
        if str(f.get("format_id") or "").endswith("-drc"):
            score -= 50
        return (score, float(f.get("abr") or 0))

    audio = max(audios, key=_audio_pick_key)
    return str(video["url"]), str(audio["url"])


_CAPTIONS_COOLDOWN_UNTIL = 0.0


def _prepare_captions(info: dict, video_id: str) -> str:
    """Скачивает субтитры ролика и превращает их в чистый ASS.

    После 429 (Too Many Requests) timedtext не долбим 120 секунд:
    субтитры просто пропускаются для следующих роликов.
    """
    global _CAPTIONS_COOLDOWN_UNTIL
    if time.time() < _CAPTIONS_COOLDOWN_UNTIL:
        return ""
    track = pick_subtitle(info)
    if track is None:
        return ""
    try:
        response = http_session().get(
            track["url"],
            headers=info.get("http_headers") or {},
            timeout=(10, 20),
        )
        response.raise_for_status()
        cues = merge_rolling_captions(parse_vtt(response.text))
        if not cues:
            return ""
        target = _video_cache_dir() / f"{safe_name(video_id)}.captions.ass"
        target.write_text(build_ass(cues, karaoke=False), encoding="utf-8")
        log_video(f"captions prepared: {len(cues)} cues ({track['lang']})")
        return str(target)
    except Exception as exc:
        if "429" in str(exc):
            _CAPTIONS_COOLDOWN_UNTIL = time.time() + 120.0
        log_video(f"captions failed: {exc}")
        return ""


# ---------------------------------------------------------------------------
# Устойчивость YouTube: варианты кук браузера + запасной Invidious
# ---------------------------------------------------------------------------
# YouTube всё чаще отвечает yt-dlp «Sign in to confirm you're not a bot»,
# а с куками браузера может не отдать медиаформаты (SABR без PO-токена).
# Поэтому пробуем варианты (без кук / куки Firefox, Chrome, Edge): рабочий
# запоминаем на сессию, мёртвые не повторяем. Если не помогло ничто, берём
# потоки через публичный Invidious-инстанс (local=true проксирует медиа
# через инстанс, поэтому ссылки работают с любого IP).
_YT_GOOD_VARIANT: Optional[str] = (
    QSettings("SubQ", "YouTubeMusicWidget").value("yt_good_variant") or None
)
# Мёртвые варианты с TTL: бот-стена и запертые куки временны, вариант
# нельзя хоронить на всю сессию - через TTL пробуем снова.
_YT_DEAD_VARIANTS: dict[str, float] = {}
_DEAD_AUDIO_HOSTS: dict[str, float] = {}
_DEAD_AUDIO_TTL = 600.0
AUDIO_VERIFY_FIRST_MS = 1200


def _audio_url_host(url: str) -> str:
    from urllib.parse import urlparse

    try:
        return urlparse(url or "").hostname or ""
    except Exception:
        return ""


def note_dead_audio_host(url: str) -> None:
    """Аудиокомпаньон на этом хосте не открылся: не выбираем его повторно."""
    host = _audio_url_host(url)
    if host:
        _DEAD_AUDIO_HOSTS[host] = time.monotonic()


def _audio_host_dead(url: str) -> bool:
    host = _audio_url_host(url)
    if not host:
        return False
    ts = _DEAD_AUDIO_HOSTS.get(host)
    return ts is not None and time.monotonic() - ts < _DEAD_AUDIO_TTL


_YT_DEAD_TTL = 300.0
# Общий кэш extract_info по URL: параллельные пути одного трека
# (стрим-резолв, видео-загрузка, префетч) не должны долбить yt-dlp повторно.
_YT_INFO_CACHE: dict[str, tuple[float, dict]] = {}
_YT_INFO_TTL = 120.0
# Негативный кэш: параллельные пути одного трека не долбят yt-dlp по кругу
# впустую в первые секунды после провала (отложенный повтор при бот-стене
# идёт через 15 с и сюда не попадает).
_YT_FAIL_CACHE: dict[str, tuple[float, str]] = {}
_YT_FAIL_TTL = 10.0
_YT_COOKIE_BROWSERS = ("firefox", "chrome", "edge")
_INVIDIOUS_GOOD: Optional[str] = (
    QSettings("SubQ", "YouTubeMusicWidget").value("invidious_good") or None
)
_INVIDIOUS_HOSTS_CACHE: Optional[list[str]] = None
_YT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _is_bot_wall_error(error) -> bool:
    """Ошибка похожа на антибот-стену/пустые форматы YouTube, а не на сеть."""
    text = str(error or "")
    return (
        "not a bot" in text
        or "Requested format is not available" in text
        or "Sign in to confirm" in text
    )


def _yt_cookie_mode() -> str:
    try:
        mode = str(
            QSettings("SubQ", "YouTubeMusicWidget").value("youtube_cookies", "auto")
            or "auto"
        ).lower()
    except Exception:
        return "auto"
    return mode if mode in ("auto", "off", *_YT_COOKIE_BROWSERS) else "auto"


def _yt_variants(mode: Optional[str] = None) -> list[tuple[str, dict]]:
    """Варианты yt-dlp по порядку: рабочий, выбранный браузер, без кук, остальные."""
    mode = _yt_cookie_mode() if mode is None else mode
    variants: list[tuple[str, dict]] = []

    def add(label: str, extra: dict) -> None:
        dead_ts = _YT_DEAD_VARIANTS.get(label)
        if dead_ts is not None and time.monotonic() - dead_ts < _YT_DEAD_TTL:
            return
        if all(label != item[0] for item in variants):
            variants.append((label, extra))

    if mode != "off":
        good = _YT_GOOD_VARIANT
        if good in _YT_COOKIE_BROWSERS and (mode == "auto" or mode == good):
            add(good, {"cookiesfrombrowser": (good,)})
        if mode in _YT_COOKIE_BROWSERS:
            add(mode, {"cookiesfrombrowser": (mode,)})
    add("none", {})
    if mode == "off":
        return variants
    browsers = (mode,) if mode in _YT_COOKIE_BROWSERS else _YT_COOKIE_BROWSERS
    for browser in browsers:
        add(browser, {"cookiesfrombrowser": (browser,)})
    return variants


def _reset_yt_variants() -> None:
    """Сброс кэша вариантов (смена настройки кук в меню)."""
    global _YT_GOOD_VARIANT
    _YT_GOOD_VARIANT = None
    _YT_DEAD_VARIANTS.clear()


def _best_yt_variant_opts() -> dict:
    """Опции рабочего варианта с куками для скачивания (пусто — без кук)."""
    if _YT_GOOD_VARIANT in _YT_COOKIE_BROWSERS and _yt_cookie_mode() != "off":
        return {"cookiesfrombrowser": (_YT_GOOD_VARIANT,)}
    return {}


def _media_formats(info) -> list[dict]:
    """Форматы с реальным медиа (без storyboard mhtml-заглушек SABR)."""
    if not isinstance(info, dict):
        return []
    out: list[dict] = []
    for fmt in info.get("formats") or []:
        if not isinstance(fmt, dict) or not fmt.get("url"):
            continue
        if fmt.get("protocol") == "mhtml":
            continue
        if fmt.get("vcodec") in (None, "none") and fmt.get("acodec") in (
            None,
            "none",
        ):
            continue
        out.append(fmt)
    return out


def _extract_with_variants(url: str, base_opts: dict, cancel_event=None):
    """extract_info по вариантам кук; успех — есть медиаформаты.

    Возвращает (info, вариант). Бросает последнюю ошибку, если не вышло.
    cancel_event: кооперативная отмена проигравшего потока гонки resolve.
    """
    global _YT_GOOD_VARIANT
    cached = _YT_INFO_CACHE.get(url)
    if cached and time.monotonic() - cached[0] < _YT_INFO_TTL:
        return cached[1], "cache"
    failed = _YT_FAIL_CACHE.get(url)
    if failed and time.monotonic() - failed[0] < _YT_FAIL_TTL:
        raise RuntimeError(failed[1])
    last_exc: Optional[Exception] = None
    for label, extra in _yt_variants():
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("resolve cancelled (race lost)")
        opts = {**base_opts, **extra}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as exc:
            last_exc = exc
            text = str(exc)
            # антибот и детерминированные сбои загрузки кук не повторяем в сессии
            if _is_bot_wall_error(exc) or any(
                marker in text
                for marker in (
                    "Could not copy",
                    "Failed to decrypt",
                    "could not find",
                    "unsupported browser",
                    "cookies database",
                    "Unable to handle request",
                )
            ):
                _YT_DEAD_VARIANTS[label] = time.monotonic()
            log_video(f"yt-dlp variant {label} failed: {str(exc)[:160]}")
            continue
        if _media_formats(info):
            _YT_GOOD_VARIANT = label
            _YT_DEAD_VARIANTS.pop(label, None)
            _YT_INFO_CACHE[url] = (time.monotonic(), info)
            QSettings("SubQ", "YouTubeMusicWidget").setValue("yt_good_variant", label)
            if label != "none":
                log_video(f"yt-dlp works with cookies: {label}")
            return info, label
        _YT_DEAD_VARIANTS[label] = time.monotonic()
        log_video(f"yt-dlp variant {label}: no media formats (SABR/antibot)")
    err_text = (
        str(last_exc)
        if last_exc is not None
        else "YouTube не отдал медиаформаты (антибот/SABR)"
    )
    _YT_FAIL_CACHE[url] = (time.monotonic(), err_text)
    if last_exc is not None:
        raise last_exc
    raise RuntimeError(err_text)


def _invidious_hosts() -> list[str]:
    """Инстансы Invidious: рабочий, проверенный, затем список с api.invidious.io."""
    global _INVIDIOUS_HOSTS_CACHE
    hosts: list[str] = []

    def add(host) -> None:
        host = str(host or "").rstrip("/")
        if host and host not in hosts:
            hosts.append(host)

    add(_INVIDIOUS_GOOD)
    add("https://yt.chocolatemoo53.com")
    if _INVIDIOUS_HOSTS_CACHE is None:
        found: list[str] = []
        try:
            resp = http_session().get(
                "https://api.invidious.io/instances.json",
                headers={"User-Agent": _YT_UA},
                timeout=(5, 10),
            )
            resp.raise_for_status()
            for entry in resp.json():
                if (
                    isinstance(entry, list)
                    and len(entry) > 1
                    and isinstance(entry[1], dict)
                    and entry[1].get("api")
                ):
                    found.append("https://" + str(entry[0]))
        except Exception as exc:
            log_video(f"invidious instances list failed: {exc}")
        _INVIDIOUS_HOSTS_CACHE = found
    for host in _INVIDIOUS_HOSTS_CACHE:
        add(host)
    return hosts


def _localize_invidious_url(url: str, instance_host: str) -> str:
    """Companion-хост инстанса (yt-comp3...) -> основной хост инстанса.

    Companion-ссылки привязаны к IP инстанса и с нашего IP дают 403,
    а через основной хост инстанс проксирует медиа сам.
    """
    from urllib.parse import urlparse, urlunparse

    try:
        parsed = urlparse(url)
        ihost = urlparse(instance_host).netloc or instance_host
        parts = ihost.split(".")
        domain = ".".join(parts[-2:]) if len(parts) >= 2 else ihost
        if parsed.netloc != ihost and (
            parsed.netloc == domain or parsed.netloc.endswith("." + domain)
        ):
            return urlunparse(parsed._replace(netloc=ihost))
    except Exception:
        pass
    return url


def _invidious_get(path: str, params: dict):
    """GET api/v1/<path> первого живого инстанса: (host, json) или (None, None)."""
    for host in _invidious_hosts():
        try:
            resp = http_session().get(
                f"{host}/api/v1/{path}",
                params=params,
                headers={"User-Agent": _YT_UA},
                timeout=(5, 20),
            )
            resp.raise_for_status()
            return host, resp.json()
        except Exception as exc:
            log_video(f"invidious {path} {host} failed: {str(exc)[:100]}")
    return None, None


def _format_subscribers(count) -> str:
    """Число подписчиков по-русски: 1 подписчик / 1,5 тыс. / 10,3 млн подписчиков."""
    try:
        n = int(count)
    except (TypeError, ValueError):
        return ""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}".replace(".", ",") + " млн подписчиков"
    if n >= 1_000:
        return f"{n / 1_000:.1f}".replace(".", ",") + " тыс. подписчиков"
    if n == 1:
        return "1 подписчик"
    if 2 <= n % 10 <= 4 and not 11 <= n % 100 <= 14:
        return f"{n} подписчика"
    return f"{n} подписчиков"


def invidious_channel_search(query: str, limit: int = 6) -> list[dict]:
    """Каналы по имени через Invidious search (type=channel)."""
    _host, data = _invidious_get("search", {"q": query, "type": "channel"})
    out: list[dict] = []
    for item in (data or [])[:limit]:
        if not isinstance(item, dict) or not item.get("authorId"):
            continue
        thumbs = item.get("authorThumbnails") or []
        out.append(
            {
                "id": str(item["authorId"]),
                "name": str(item.get("author") or ""),
                "subs": item.get("subCount"),
                "thumbnail": thumbs[-1].get("url") if thumbs else None,
            }
        )
    return out


def invidious_channel_videos(channel_id: str, limit: int = 30) -> list["Song"]:
    """Последние видео канала через Invidious channels/<id>/videos."""
    _host, data = _invidious_get(f"channels/{channel_id}/videos", {"sort_by": "newest"})
    songs: list[Song] = []
    for video in (data or {}).get("videos") or []:
        if not isinstance(video, dict) or not video.get("videoId"):
            continue
        thumbs = video.get("videoThumbnails") or []
        thumb = next(
            (t.get("url") for t in thumbs if t.get("quality") == "maxres"), None
        ) or (thumbs[-1].get("url") if thumbs else None)
        length = video.get("lengthSeconds")
        duration = (
            f"{int(length) // 60}:{int(length) % 60:02d}"
            if isinstance(length, (int, float)) and length
            else ""
        )
        songs.append(
            Song(
                video_id=str(video["videoId"]),
                title=str(video.get("title") or ""),
                artists=str(video.get("author") or ""),
                duration=duration,
                thumbnail=thumb,
                kind_hint="video",
            )
        )
        if len(songs) >= limit:
            break
    return songs


def _invidious_data(video_id: str, exclude_host: str = ""):
    """(host, json) первого живого инстанса или (None, None)."""
    global _INVIDIOUS_GOOD
    for host in _invidious_hosts():
        if exclude_host and _audio_url_host(host) == exclude_host:
            continue
        data = None
        for attempt in range(3):
            try:
                resp = http_session().get(
                    f"{host}/api/v1/videos/{video_id}",
                    params={"local": "true"},
                    headers={"User-Agent": _YT_UA},
                    timeout=(5, 15),
                )
                resp.raise_for_status()
                data = resp.json()
                break
            except Exception as exc:
                if attempt < 2:
                    time.sleep(1.5)  # инстансы отдают 500 под нагрузкой
                    continue
                log_video(f"invidious {host} failed: {str(exc)[:120]}")
        if not isinstance(data, dict):
            continue
        if isinstance(data, dict) and (
            data.get("adaptiveFormats") or data.get("formatStreams")
        ):
            for key in ("adaptiveFormats", "formatStreams"):
                for fmt in data.get(key) or []:
                    if isinstance(fmt, dict) and fmt.get("url"):
                        fmt["url"] = _localize_invidious_url(str(fmt["url"]), host)
            _INVIDIOUS_GOOD = host
            QSettings("SubQ", "YouTubeMusicWidget").setValue("invidious_good", host)
            return host, data
    return None, None


def _height_of(fmt: dict) -> int:
    height = fmt.get("height")
    if height:
        try:
            return int(height)
        except (TypeError, ValueError):
            pass
    digits = "".join(ch for ch in str(fmt.get("qualityLabel") or "") if ch.isdigit())
    return int(digits) if digits else 0


def _pick_invidious_streams(data, max_height: int = 0):
    """(видео, аудио) URL из ответа Invidious (local=true)."""
    adaptive = [
        f
        for f in (data or {}).get("adaptiveFormats") or []
        if isinstance(f, dict) and f.get("url")
    ]
    muxed = [
        f
        for f in (data or {}).get("formatStreams") or []
        if isinstance(f, dict) and f.get("url")
    ]
    audios = [f for f in adaptive if str(f.get("type") or "").startswith("audio/")]
    videos = [f for f in adaptive if str(f.get("type") or "").startswith("video/")]
    audio_url = (
        str(max(audios, key=lambda f: int(f.get("bitrate") or 0))["url"])
        if audios
        else None
    )

    def under(items: list[dict]):
        if not items:
            return None
        if max_height and max_height > 0:
            fits = [f for f in items if 0 < _height_of(f) <= max_height]
            if fits:
                return max(fits, key=_height_of)
            known = [f for f in items if _height_of(f) > 0]
            return min(known, key=_height_of) if known else items[0]
        return max(items, key=_height_of)

    video_fmt = under(videos)
    if video_fmt is None and muxed:
        video_fmt = under(muxed)
        if video_fmt is not None:
            return str(video_fmt["url"]), audio_url
    if video_fmt is None:
        return None, audio_url
    return str(video_fmt["url"]), audio_url


def resolve_via_invidious(
    video_id: str, max_height: int = 0, exclude_host: str = ""
) -> Optional[tuple[str, str, list[str]]]:
    """Запасной резолвер YouTube через Invidious: (video, audio, headers)."""
    _host, data = _invidious_data(video_id, exclude_host)
    if not data:
        return None
    video_url, audio_url = _pick_invidious_streams(data, max_height)
    if not video_url and not audio_url:
        return None
    log_video(f"stream via invidious fallback: {video_id}")
    return video_url or "", audio_url or "", [f"User-Agent: {_YT_UA}"]


def _download_url_file(url: str, target: Path) -> bool:
    """Скачивает файл по URL (потоки Invidious) с докачкой при обрывах.

    Публичные инстансы рвут соединение на середине (IncompleteRead) —
    продолжаем с Range. При 403 (companion отклонил по IP) начинаем
    заново: повторный запрос часто попадает в другой узел инстанса.
    """
    current = url
    offset = 0
    for _attempt in range(8):
        headers = {"User-Agent": _YT_UA}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        try:
            with http_session().get(
                current,
                headers=headers,
                stream=True,
                timeout=(10, 60),
            ) as resp:
                if resp.status_code == 416 and offset > 0:
                    return True  # Range уже за концом файла — докачано
                resp.raise_for_status()
                expected = int(resp.headers.get("Content-Length") or 0)
                append = bool(offset) and resp.status_code == 206
                if not append:
                    offset = 0
                received = 0
                with open(target, "ab" if append else "wb") as handle:
                    for chunk in resp.iter_content(65536):
                        if chunk:
                            handle.write(chunk)
                            received += len(chunk)
                offset += received
                if expected and received < expected:
                    log_video(f"invidious download short: {received}/{expected} bytes")
                    continue  # докачаем со сдвигом offset
                return target.exists() and target.stat().st_size > 0
        except Exception as exc:
            log_video(f"invidious download interrupted at {offset}: {str(exc)[:140]}")
            if "403" in str(exc):
                offset = 0
                with contextlib.suppress(OSError):
                    target.unlink(missing_ok=True)
            elif target.exists():
                offset = target.stat().st_size
            continue
    with contextlib.suppress(OSError):
        target.unlink(missing_ok=True)
    return False


def _download_via_invidious(
    video_id: str, out_dir_p: Path, name: str, kind: str, max_height: int = 720
) -> Optional[str]:
    """Скачивает аудио/видео через Invidious (запасной путь). Путь или None."""
    _host, data = _invidious_data(video_id)
    if not data:
        return None
    adaptive = [
        f
        for f in data.get("adaptiveFormats") or []
        if isinstance(f, dict) and f.get("url")
    ]
    if kind == "audio":
        audios = [f for f in adaptive if str(f.get("type") or "").startswith("audio/")]
        if not audios:
            return None
        best = max(audios, key=lambda f: int(f.get("bitrate") or 0))
        ext = ".webm" if "webm" in str(best.get("type") or "") else ".m4a"
        target = out_dir_p / f"{name}{ext}"
        return str(target) if _download_url_file(str(best["url"]), target) else None
    muxed = [
        f
        for f in data.get("formatStreams") or []
        if isinstance(f, dict) and f.get("url")
    ]
    if muxed:
        fits = [f for f in muxed if not max_height or _height_of(f) <= max_height]
        best_muxed = max(fits or muxed, key=_height_of)
        target = out_dir_p / f"{name}.mp4"
        if _download_url_file(str(best_muxed["url"]), target):
            return str(target)
    video_url, audio_url = _pick_invidious_streams(
        {**data, "formatStreams": []}, max_height
    )
    if not video_url or not audio_url:
        return None
    # _find_ffmpeg возвращает папку: нужен сам exe (иначе WinError 5)
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        ffmpeg_dir = _find_ffmpeg()
        if ffmpeg_dir:
            candidate = Path(ffmpeg_dir) / "ffmpeg.exe"
            if candidate.exists():
                ffmpeg = str(candidate)
    if not ffmpeg:
        return None
    video_tmp = out_dir_p / f"{name}.video.mp4"
    audio_tmp = out_dir_p / f"{name}.audio.m4a"
    target = out_dir_p / f"{name}.mp4"
    try:
        if not _download_url_file(video_url, video_tmp):
            return None
        if not _download_url_file(audio_url, audio_tmp):
            return None
        proc = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-v",
                "error",
                "-i",
                str(video_tmp),
                "-i",
                str(audio_tmp),
                "-c",
                "copy",
                str(target),
            ],
            capture_output=True,
            timeout=300,
        )
        if proc.returncode == 0 and target.exists() and target.stat().st_size > 0:
            return str(target)
        return None
    except Exception as exc:
        log_video(f"invidious video merge failed: {str(exc)[:160]}")
        return None
    finally:
        for tmp in (video_tmp, audio_tmp):
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)


def parse_yt_comments(info: dict, limit: int = 60) -> list[dict]:
    """Комментарии из yt-dlp info (getcomments): по лайкам, без пустых."""
    out: list[dict] = []
    for entry in (info or {}).get("comments") or []:
        if not isinstance(entry, dict):
            continue
        text = " ".join(str(entry.get("text") or "").split())
        if not text:
            continue
        try:
            likes = int(entry.get("like_count") or 0)
        except (TypeError, ValueError):
            likes = 0
        out.append(
            {
                "author": str(entry.get("author") or "?").strip() or "?",
                "text": text,
                "likes": likes,
                "time_text": str(
                    entry.get("time_text") or entry.get("_time_text") or ""
                ).strip(),
            }
        )
    out.sort(key=lambda c: -c["likes"])
    return out[:limit]


def parse_invidious_comments(data: dict, limit: int = 60) -> list[dict]:
    """Комментарии из Invidious API (fallback, когда yt-dlp упирается в антибот)."""
    out: list[dict] = []
    for entry in (data or {}).get("comments") or []:
        if not isinstance(entry, dict):
            continue
        text = " ".join(
            str(entry.get("content") or entry.get("commentText") or "").split()
        )
        if not text:
            continue
        try:
            likes = int(entry.get("likeCount") or 0)
        except (TypeError, ValueError):
            likes = 0
        out.append(
            {
                "author": str(entry.get("author") or "?").strip() or "?",
                "text": text,
                "likes": likes,
                "time_text": str(
                    entry.get("publishedText")
                    or entry.get("commentedTime")
                    or entry.get("createdText")
                    or ""
                ).strip(),
            }
        )
    out.sort(key=lambda c: -c["likes"])
    return out[:limit]


def youtube_comments(video_id: str, limit: int = 60) -> list[dict]:
    """Топ-комментарии ролика: yt-dlp getcomments, при антиботе — Invidious."""
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "getcomments": True,
        "socket_timeout": 15,
    }
    try:
        info, _variant = _extract_with_variants(
            f"https://music.youtube.com/watch?v={video_id}", opts
        )
        return parse_yt_comments(info, limit)
    except Exception as exc:
        _host, data = _invidious_get(f"comments/{video_id}", {})
        fallback = parse_invidious_comments(data, limit)
        if fallback:
            log_video(f"comments via invidious for {video_id}: {len(fallback)}")
            return fallback
        raise RuntimeError(str(exc)) from exc


def resolve_stream_urls(
    video_id: str, max_height: int = 0
) -> tuple[str, str, list[str], str]:
    """Прямые URL видео и звука для мгновенного старта в mpv.

    yt-dlp (с куками браузера) и Invidious гонятся параллельно — побеждает
    первый успешный. На холодном старте это режет ожидание с суммы попыток
    (~18 с при мёртвых куках и подборе инстанса) до минимума из двух путей,
    а рабочий вариант/хост кэшируются между сессиями в QSettings."""
    if not _HAS_YTDLP:
        raise RuntimeError("yt-dlp не установлен")
    errors: list[str] = []

    def via_ytdlp() -> tuple[str, str, list[str], str]:
        opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "socket_timeout": 10,
        }
        info, _variant = _extract_with_variants(
            f"https://music.youtube.com/watch?v={video_id}",
            opts,
            cancel_event=cancel,
        )
        picked = pick_stream_formats(
            list((info or {}).get("formats") or []), max_height
        )
        if picked is None:
            raise RuntimeError("нет отдельных видео/аудио потоков")
        headers = [
            f"{key}: {value}"
            for key, value in ((info or {}).get("http_headers") or {}).items()
        ]
        captions = _prepare_captions(info or {}, video_id)
        return picked[0], picked[1], headers, captions

    def via_invidious() -> tuple[str, str, list[str], str]:
        fallback = resolve_via_invidious(video_id, max_height)
        if not fallback or not fallback[0]:
            raise RuntimeError("Invidious не отдал потоки")
        return fallback[0], fallback[1], fallback[2], ""

    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

    import threading

    cancel = threading.Event()
    pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="resolve")
    try:
        futures = {
            pool.submit(via_ytdlp): "via_ytdlp",
            pool.submit(via_invidious): "via_invidious",
        }
        pending = set(futures)
        while pending:
            done_futures, pending = wait(
                pending, timeout=30, return_when=FIRST_COMPLETED
            )
            for fut in done_futures:
                try:
                    result = fut.result()
                    if _audio_host_dead(result[1]) and pending:
                        errors.append(f"{futures[fut]}: audio host dead")
                        continue
                    cancel.set()  # проигравший поток останавливается на границе вариантов
                    return result
                except Exception as exc:
                    errors.append(f"{futures[fut]}: {exc}")
            if not pending:
                break
        raise RuntimeError("; ".join(errors) or "не удалось получить потоки")
    finally:
        cancel.set()
        pool.shutdown(wait=False)


def pick_url_media(info: dict) -> Optional[dict]:
    """Из результата yt-dlp для ссылки выбирает поток и данные для интерфейса."""
    if not isinstance(info, dict):
        return None
    if info.get("entries"):
        entries = [entry for entry in info["entries"] if isinstance(entry, dict)]
        if not entries:
            return None
        info = entries[0]
    formats = [f for f in (info.get("formats") or []) if f.get("url")]
    headers = [
        f"{key}: {value}" for key, value in (info.get("http_headers") or {}).items()
    ]
    base = {
        "title": info.get("title") or "Поток",
        "artist": info.get("artist")
        or info.get("uploader")
        or info.get("channel")
        or "",
        "thumb": info.get("thumbnail"),
        "duration": info.get("duration"),
        "headers": headers,
    }
    if not formats:
        url = info.get("url")
        if not url:
            return None
        return {**base, "video_url": None, "audio_url": str(url)}
    videos = [
        f for f in formats if f.get("vcodec") not in (None, "none") and f.get("height")
    ]
    audios = [
        f
        for f in formats
        if f.get("acodec") not in (None, "none") and f.get("vcodec") in (None, "none")
    ]
    video = (
        max(
            videos,
            key=lambda f: (
                str(f.get("vcodec") or "").startswith("avc1"),
                int(f.get("height") or 0),
            ),
        )
        if videos
        else None
    )
    audio = (
        max(
            audios,
            key=lambda f: (
                1 if normalize_lang(f.get("language")) == "ru" else 0,
                0 if str(f.get("format_id") or "").endswith("-drc") else 1,
                float(f.get("abr") or 0),
            ),
        )
        if audios
        else None
    )
    if video is None and audio is None:
        # прогрессивный формат «видео+звук одним потоком»
        best = max(formats, key=lambda f: int(f.get("height") or 0))
        return {**base, "video_url": str(best["url"]), "audio_url": None}
    return {
        **base,
        "video_url": str(video["url"]) if video else None,
        "audio_url": str(audio["url"]) if audio else None,
    }


SERVICES = (
    ("Bandcamp", "https://bandcamp.com/discover", "музыка независимых артистов"),
    ("Mixcloud", "https://www.mixcloud.com/discover/", "DJ-сеты и радиошоу"),
    ("Audius", "https://audius.co/", "децентрализованная музыка"),
    (
        "Internet Archive",
        "https://archive.org/details/audio",
        "концерты и старые записи",
    ),
    ("Jamendo", "https://www.jamendo.com/", "музыка под свободными лицензиями"),
    ("Free Music Archive", "https://freemusicarchive.org/", "свободная музыка"),
    ("NTS Radio", "https://www.nts.live/", "радио с архивом шоу"),
    ("SomaFM", "https://somafm.com/", "радио без рекламы"),
    ("Radio Paradise", "https://radioparadise.com/", "радио, есть FLAC"),
    ("Vimeo", "https://vimeo.com/watch", "видео"),
    ("Dailymotion", "https://www.dailymotion.com/", "видео"),
    ("PeerTube", "https://joinpeertube.org/", "независимые видео-серверы"),
    ("Odysee", "https://odysee.com/", "альтернативная видеоплатформа"),
)

# проверенные прямые потоки: играют сразу, без поиска
QUICK_STATIONS = (
    ("SomaFM Groove Salad", "https://ice1.somafm.com/groovesalad-128-mp3"),
    ("SomaFM Lush", "https://ice1.somafm.com/lush-128-mp3"),
    ("SomaFM Drone Zone", "https://ice1.somafm.com/dronezone-128-mp3"),
    ("SomaFM Deep Space One", "https://ice1.somafm.com/deepspaceone-128-mp3"),
    ("SomaFM Secret Agent", "https://ice1.somafm.com/secretagent-128-mp3"),
    ("SomaFM Indie Pop", "https://ice1.somafm.com/indiepop-128-mp3"),
    ("NTS Radio 1", "https://stream-relay-geo.ntslive.net/stream"),
    ("NTS Radio 2", "https://stream-relay-geo.ntslive.net/stream2"),
)

STATION_LOGOS = {
    "SomaFM Groove Salad": "https://somafm.com/img3/groovesalad-400.jpg",
    "SomaFM Lush": "https://somafm.com/img3/lush-400.jpg",
    "SomaFM Drone Zone": "https://somafm.com/img3/dronezone-400.jpg",
    "SomaFM Deep Space One": "https://somafm.com/img3/deepspaceone-400.jpg",
    "SomaFM Secret Agent": "https://somafm.com/img3/secretagent-400.jpg",
    "SomaFM Indie Pop": "https://somafm.com/img3/indiepop-400.jpg",
    "NTS Radio 1": "https://www.nts.live/favicon.ico",
    "NTS Radio 2": "https://www.nts.live/favicon.ico",
}

SERVICE_ICONS = {
    "Bandcamp": "note",
    "Mixcloud": "mic",
    "Audius": "note",
    "Internet Archive": "folder",
    "Jamendo": "note",
    "Free Music Archive": "note",
    "NTS Radio": "radio",
    "SomaFM": "radio",
    "Radio Paradise": "radio",
    "Vimeo": "film",
    "Dailymotion": "film",
    "PeerTube": "film",
    "Odysee": "film",
}

ARCHIVE_AUDIO_EXTS = (".mp3", ".flac", ".ogg", ".m4a", ".opus", ".wav")
IPTV_SHOW_LIMIT = 500


def iptv_channel_key(title: str, tvg_id: str = "") -> str:
    """Ключ группировки зеркал одного канала: tvg-id или нормализованное имя."""
    tid = str(tvg_id or "").strip().casefold()
    if tid:
        return f"id:{tid}"
    return "name:" + " ".join(str(title or "").casefold().split())


def find_iptv_mirror(songs, current, tried_urls=()) -> Optional["Song"]:
    """Следующий рабочий вариант того же канала (зеркало) или None."""
    if current is None:
        return None
    key = iptv_channel_key(
        getattr(current, "title", ""), getattr(current, "tvg_id", "")
    )
    tried = {str(url) for url in (tried_urls or ())}
    current_url = str(getattr(current, "source_url", "") or "")
    for song in songs or []:
        if song is current:
            continue
        url = str(getattr(song, "source_url", "") or "")
        if not url or url == current_url or url in tried:
            continue
        if iptv_channel_key(song.title, getattr(song, "tvg_id", "")) == key:
            return song
    return None


PROBE_VERSION = 2  # версия алгоритма проверки: старые статусы перепроверяются


def _probe_url(url: str, headers: dict, timeout, depth: int = 0) -> bool:
    """Проверяет поток по цепочке: HLS-плейлист -> вариант -> первый сегмент."""
    from urllib.parse import urljoin

    try:
        response = http_session().get(
            url, headers=headers, timeout=timeout, stream=True
        )
    except Exception:
        return False
    try:
        if response.status_code not in (200, 206):
            return False
        chunk = next(response.iter_content(4096), b"")
        if not chunk:
            return False
        content_type = str(getattr(response, "headers", {}).get("Content-Type") or "")
        text = chunk.decode("utf-8", "ignore")
        if text.lstrip().startswith("#EXTM3U"):
            if depth >= 2:
                return True
            for line in text.splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    # плейлист ссылается на вариант/сегмент: проверяем и его
                    return _probe_url(urljoin(url, line), headers, timeout, depth + 1)
            return False
        if "text/html" in content_type.lower() or chunk.lstrip().startswith(b"<"):
            return False  # заглушка/страница ошибки вместо потока
        return True
    except Exception:
        return False
    finally:
        with contextlib.suppress(Exception):
            response.close()


def probe_stream_url(url: str, headers=None, timeout=(3, 6)) -> bool:
    """Живой ли поток: не только HTTP 200, но и реальная цепочка HLS-сегментов."""
    if not url or not str(url).startswith(("http://", "https://")):
        return False
    hdrs: dict[str, str] = {}
    for header in headers or []:
        name, _, value = str(header).partition(":")
        if name.strip() and value.strip():
            hdrs[name.strip()] = value.strip()
    return _probe_url(str(url), hdrs, timeout)


def iptv_library_path() -> Path:
    """Постоянная библиотека каналов (переживает перезапуски)."""
    return _app_data_dir() / "iptv_library.json"


def load_iptv_library() -> list[dict]:
    try:
        data = json.loads(iptv_library_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict) and item.get("url")]


def save_iptv_library(channels: list[dict]) -> None:
    try:
        iptv_library_path().write_text(
            json.dumps(channels, ensure_ascii=False), encoding="utf-8"
        )
    except OSError:
        pass


def merge_iptv_library(
    existing: list[dict], incoming: list[dict], limit: int = 5000
) -> tuple[list[dict], dict]:
    """Слить каналы в библиотеку: дубли по URL объединяются, статусы сохраняются."""
    merged: dict[str, dict] = {}
    for item in existing or []:
        url = str(item.get("url") or "").strip()
        if url:
            merged[url] = dict(item)
    added = duplicates = 0
    for item in incoming or []:
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        base = merged.get(url)
        if base is None:
            merged[url] = {
                "name": str(item.get("name") or "Канал"),
                "group": str(item.get("group") or ""),
                "logo": str(item.get("logo") or ""),
                "tvg_id": str(item.get("tvg_id") or ""),
                "url": url,
                "headers": [str(h) for h in (item.get("headers") or [])],
                "alive": item.get("alive"),
                "fails": int(item.get("fails") or 0),
                "checked_at": str(item.get("checked_at") or ""),
                "last_played": str(item.get("last_played") or ""),
            }
            added += 1
        else:
            duplicates += 1
            for key in ("name", "group", "logo", "tvg_id"):
                if item.get(key):
                    base[key] = str(item[key])
            if item.get("headers"):
                base["headers"] = [str(h) for h in item["headers"]]
    channels = list(merged.values())[:limit]
    return channels, {
        "added": added,
        "duplicates": duplicates,
        "total": len(channels),
    }


def apply_iptv_check(
    channels: list[dict],
    results: dict[str, bool],
    max_fails: int = 2,
    stamp: str = "",
) -> tuple[list[dict], int]:
    """Статусы после проверки: мёртвый канал удаляется после max_fails подряд."""
    kept: list[dict] = []
    removed = 0
    for item in channels or []:
        channel = dict(item)
        url = str(channel.get("url") or "")
        if url in results:
            ok = bool(results[url])
            channel["alive"] = ok
            channel["checked_at"] = stamp
            channel["probe_v"] = PROBE_VERSION
            channel["fails"] = 0 if ok else int(channel.get("fails") or 0) + 1
            if not ok and channel["fails"] >= max_fails:
                removed += 1
                continue
        kept.append(channel)
    return kept, removed


def iptv_channels_to_check(
    channels: list[dict], max_age_hours: float = 24.0, now=None
) -> list[dict]:
    """Что реально проверять: новые, со старым алгоритмом или старше суток."""
    if not channels:
        return []
    import datetime

    now = now or datetime.datetime.now()
    pending: list[dict] = []
    for channel in channels:
        if channel.get("alive") is None or channel.get("probe_v") != PROBE_VERSION:
            pending.append(channel)
            continue
        stamp = str(channel.get("checked_at") or "")
        try:
            checked = datetime.datetime.fromisoformat(stamp)
        except ValueError:
            pending.append(channel)
            continue
        if (now - checked).total_seconds() > max_age_hours * 3600:
            pending.append(channel)
    return pending


def iptv_check_stale(
    channels: list[dict], max_age_hours: float = 24.0, now=None
) -> bool:
    """Есть ли что проверять (обёртка над iptv_channels_to_check)."""
    return bool(iptv_channels_to_check(channels, max_age_hours, now))


def sort_iptv_channels(channels: list[dict]) -> list[dict]:
    """Сначала по жанру (group), затем по имени; мёртвые - в конце группы."""

    def key(item: dict):
        group = str(item.get("group") or "").strip().casefold() or "яяя"
        name = str(item.get("name") or "").casefold()
        alive = item.get("alive")
        return (group, 0 if alive is not False else 1, name)

    return sorted(channels or [], key=key)


_IPTV_LIBRARY_LOCK = threading.Lock()


def save_iptv_check_results(
    results: dict[str, bool], stamp: str = ""
) -> tuple[list[dict], int]:
    """Применяет результаты проверки к библиотеке на диске (переживает закрытие окна)."""
    with _IPTV_LIBRARY_LOCK:
        channels = load_iptv_library()
        channels, removed = apply_iptv_check(channels, results, stamp=stamp)
        save_iptv_library(channels)
    return channels, removed


def parse_m3u(text: str) -> list[dict]:
    """Разбирает IPTV-плейлист (M3U/M3U8 с #EXTINF) в список каналов."""
    import re

    channels: list[dict] = []
    pending: dict = {}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTINF"):
            attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', line))
            name = line.rsplit(",", 1)[-1].strip() if "," in line else ""
            headers = pending.get("headers")  # EXTVLCOPT может стоять и до EXTINF
            pending = {
                "name": name or attrs.get("tvg-name") or "Канал",
                "group": attrs.get("group-title") or "",
                "logo": attrs.get("tvg-logo") or "",
                "tvg_id": attrs.get("tvg-id") or attrs.get("tvg_id") or "",
            }
            if headers:
                pending["headers"] = headers
            continue
        if line.startswith("#EXTGRP:"):
            pending["group"] = line.split(":", 1)[1].strip()
            continue
        if line.startswith("#EXTVLCOPT:"):
            option = line.split(":", 1)[1].strip()
            key, _, value = option.partition("=")
            key = key.strip().lower()
            value = value.strip()
            if value and key == "http-user-agent":
                pending.setdefault("headers", []).append(f"User-Agent: {value}")
            elif value and key in ("http-referrer", "http-referer"):
                pending.setdefault("headers", []).append(f"Referer: {value}")
            elif value and key == "http-header":
                pending.setdefault("headers", []).append(value)
            continue
        if line.startswith("#EXTHTTP:"):
            try:
                extra = json.loads(line.split(":", 1)[1].strip())
            except ValueError:
                extra = {}
            if isinstance(extra, dict):
                for key, value in extra.items():
                    if key and value:
                        pending.setdefault("headers", []).append(f"{key}: {value}")
            continue
        if line.startswith("#"):
            continue
        if not pending:
            pending = {"name": Path(line).stem or "Поток", "group": "", "logo": ""}
        channels.append({**pending, "url": line})
        pending = {}
    return channels


def archive_search(query: str, limit: int = 15) -> list[dict]:
    """Ищет аудио на Internet Archive: [{identifier, title, creator}]."""
    params = {
        "q": f"{query} AND mediatype:(audio)",
        "fl[]": ["identifier", "title", "creator"],
        "rows": int(limit),
        "page": 1,
        "output": "json",
    }
    response = http_session().get(
        "https://archive.org/advancedsearch.php", params=params, timeout=(10, 20)
    )
    response.raise_for_status()
    docs = ((response.json() or {}).get("response") or {}).get("docs") or []
    results: list[dict] = []
    for doc in docs:
        if not isinstance(doc, dict) or not doc.get("identifier"):
            continue
        creator = doc.get("creator")
        if isinstance(creator, list):
            creator = ", ".join(str(x) for x in creator)
        results.append(
            {
                "identifier": str(doc["identifier"]),
                "title": str(doc.get("title") or doc["identifier"]),
                "creator": str(creator or ""),
            }
        )
    return results


def archive_best_audio(files: list[dict]) -> Optional[str]:
    """Имя самого крупного аудиофайла элемента (mp3/flac/opus...)."""
    best: tuple[int, str] = (0, "")
    for entry in files:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "")
        if not name.lower().endswith(ARCHIVE_AUDIO_EXTS):
            continue
        try:
            size = int(entry.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        if size >= best[0]:
            best = (size, name)
    return best[1] or None


def archive_audio_candidates(files: list[dict]) -> list[str]:
    """Аудиофайлы элемента от крупного к мелкому (запасные, если первый закрыт)."""
    found: list[tuple[int, str]] = []
    seen: set[str] = set()
    for entry in files:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "")
        if not name or name in seen or not name.lower().endswith(ARCHIVE_AUDIO_EXTS):
            continue
        seen.add(name)
        try:
            size = int(entry.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        found.append((size, name))
    found.sort(reverse=True)
    return [name for _size, name in found]


def archive_cover_url(identifier: str) -> str:
    """Обложка элемента Internet Archive: сервис отдаёт готовое превью."""
    from urllib.parse import quote

    return (
        f"https://archive.org/services/img/{quote(str(identifier))}"
        if identifier
        else ""
    )


def song_from_archive_entry(entry: dict) -> Optional[Song]:
    """Элемент поиска Internet Archive -> Song для общего списка."""
    if not isinstance(entry, dict):
        return None
    identifier = str(entry.get("identifier") or "")
    if not identifier:
        return None
    return Song(
        video_id=f"archive:{identifier}",
        title=str(entry.get("title") or identifier),
        artists=str(entry.get("creator") or "Internet Archive"),
        source="archive",
        source_url=f"https://archive.org/details/{identifier}",
        thumbnail=archive_cover_url(identifier) or None,
    )


def archive_item_audio_urls(identifier: str) -> list[str]:
    """Все кандидаты-audio элемента Internet Archive (от крупного к мелкому)."""
    from urllib.parse import quote

    response = http_session().get(
        f"https://archive.org/metadata/{identifier}", timeout=(10, 30)
    )
    response.raise_for_status()
    data = response.json() or {}
    return [
        f"https://archive.org/download/{identifier}/{quote(name)}"
        for name in archive_audio_candidates(list(data.get("files") or []))
    ]


def archive_item_audio_url(identifier: str) -> Optional[str]:
    """Прямая ссылка на аудиофайл элемента Internet Archive."""
    urls = archive_item_audio_urls(identifier)
    return urls[0] if urls else None


def download_video(
    video_id: str,
    out_dir: str,
    max_height: int = VIDEO_MAX_HEIGHT,
    auto_quality: bool = False,
    site: str = "music",
) -> Optional[str]:
    """Скачивает видео (до max_height, авто-качество 360..1080). Путь к файлу."""
    if not _HAS_YTDLP:
        raise RuntimeError("yt-dlp не установлен")
    out_dir_p = Path(out_dir)
    out_dir_p.mkdir(parents=True, exist_ok=True)
    name = safe_name(video_id)
    existing = _find_video_file(out_dir_p, name)
    if existing is not None:
        return str(existing)
    for leftover in out_dir_p.glob(f"{name}.*.part"):
        with contextlib.suppress(OSError):
            leftover.unlink()
    for leftover in out_dir_p.glob(f"{name}.*.ytdl"):
        with contextlib.suppress(OSError):
            leftover.unlink()
    if auto_quality:
        max_height = max(360, min(int(max_height), _auto_video_height(video_id)))
    opts = {
        "format": video_format_selector(max_height),
        "outtmpl": str(out_dir_p / f"{name}.%(ext)s"),
        "merge_output_format": "mp4",
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        # качаем несколько фрагментов одновременно - быстрее на любом канале
        "concurrent_fragment_downloads": 8,
    }
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        opts["ffmpeg_location"] = ffmpeg
    opts.update(_best_yt_variant_opts())
    host = "www.youtube.com" if site == "youtube" else "music.youtube.com"
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([f"https://{host}/watch?v={video_id}"])
    except Exception as exc:
        log_video(f"video download via yt-dlp failed: {str(exc)[:160]}")
        if site in ("youtube", "music"):
            fallback = _download_via_invidious(
                video_id, out_dir_p, name, "video", max_height
            )
            if fallback:
                return fallback
        raise
    found = _find_video_file(out_dir_p, name)
    if found is None and site in ("youtube", "music"):
        return _download_via_invidious(video_id, out_dir_p, name, "video", max_height)
    return str(found) if found is not None else None


def _find_ffplay() -> Optional[str]:
    """Ищет ffplay (надёжнее pygame для интернет-радио)."""
    exe = shutil.which("ffplay")
    if exe:
        return exe
    folder = _find_ffmpeg()
    if folder:
        candidate = Path(folder) / (
            "ffplay.exe" if sys.platform == "win32" else "ffplay"
        )
        if candidate.exists():
            return str(candidate)
    return None


def _create_kill_on_close_job():
    """Job object Windows: дочерние процессы (ffplay) умрут вместе с приложением."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = ctypes.windll.kernel32
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = 0x00002000  # KILL_ON_JOB_CLOSE
    ok = kernel32.SetInformationJobObject(
        job, 9, ctypes.byref(info), ctypes.sizeof(info)
    )
    if not ok:
        kernel32.CloseHandle(job)
        return None
    return job


def _assign_to_job(job, proc) -> None:
    """Добавляет процесс в job (best-effort)."""
    if not job or proc is None:
        return
    import ctypes

    handle = getattr(proc, "_handle", None)
    if handle:
        with contextlib.suppress(Exception):
            ctypes.windll.kernel32.AssignProcessToJobObject(job, int(handle))


def _ffmpeg_exe() -> Optional[str]:
    """Путь к ffmpeg.exe (или None, если его нет)."""
    folder = _find_ffmpeg()
    if not folder:
        return None
    exe = Path(folder) / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    return str(exe) if exe.exists() else None


def apply_audio_filters(path: str, filters: str) -> bool:
    """Применяет ffmpeg-фильтры к аудиофайлу на месте (через временный файл)."""
    exe = _ffmpeg_exe()
    if not exe or not filters:
        return False
    src = Path(path)
    if not src.exists():
        return False
    tmp = src.with_name(f"{src.stem}.fx{src.suffix or '.mp3'}")
    try:
        subprocess.run(
            [
                exe,
                "-y",
                "-v",
                "error",
                "-i",
                str(src),
                "-af",
                filters,
                "-codec:a",
                "libmp3lame",
                "-q:a",
                "2",
                str(tmp),
            ],
            check=True,
            creationflags=_hidden_process_flags(),
        )
        tmp.replace(src)
        log_video(f"audio filters applied: {src.name}")
        return True
    except Exception as exc:
        log_video(f"audio filters failed: {exc}")
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        return False


def download_audio(
    video_id: str,
    out_dir: str,
    source_url: Optional[str] = None,
    profile: str = "cinema",
    source: str = "",
) -> Optional[str]:
    """Скачивает аудио трека и конвертирует в MP3. Возвращает путь к файлу.

    source_url - ссылка на трек (SoundCloud) или локальный файл. Если не задана,
    качаем с YouTube Music. pygame не умеет играть URL и opus/webm, поэтому
    yt-dlp забирает bestaudio, а ffmpeg конвертирует его в MP3.
    """
    local = Path(source_url) if source_url else None
    if local is not None and local.exists() and local.is_file():
        if local.suffix.lower() in LOCAL_PLAYABLE:
            return str(local)
        if has_video_stream(str(local)):
            # локальное видео: звук играет ffplay/mpv прямо из файла,
            # многочасовой mp3 на весь фильм не извлекаем
            return str(local)
        # локальный файл в формате, который pygame не играет - конвертируем
        ffmpeg = _find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("ffmpeg не найден")
        out_dir_p = Path(out_dir)
        out_dir_p.mkdir(parents=True, exist_ok=True)
        mp3 = out_dir_p / f"{safe_name(video_id)}.mp3"
        exe = Path(ffmpeg) / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
        subprocess.run(
            [
                str(exe),
                "-y",
                "-v",
                "error",
                "-i",
                str(local),
                "-af",
                build_audio_filters(profile=profile),
                "-codec:a",
                "libmp3lame",
                "-q:a",
                "2",
                str(mp3),
            ],
            check=True,
            creationflags=_hidden_process_flags(),
        )
        return str(mp3) if mp3.exists() else None
    if source_url and not str(source_url).startswith(("http://", "https://")):
        # локальный файл из кэша удалён — качаем трек заново по id
        source_url = None
    if not _HAS_YTDLP:
        raise RuntimeError("yt-dlp не установлен")
    out_dir_p = Path(out_dir)
    out_dir_p.mkdir(parents=True, exist_ok=True)
    name = safe_name(video_id)
    outtmpl = str(out_dir_p / f"{name}.%(ext)s")
    opts = {
        "format": "bestaudio/best",
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        opts["ffmpeg_location"] = ffmpeg
    target = source_url or default_media_url(video_id, source)
    if "youtube.com" in target:
        # тот же рабочий вариант с куками, что и у остальных путей загрузки
        opts.update(_best_yt_variant_opts())
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([target])
    mp3 = out_dir_p / f"{name}.mp3"
    if mp3.exists():
        apply_audio_filters(str(mp3), build_audio_filters(profile=profile))
        return str(mp3)
    return None


def find_cached_audio(folder: Path, name: str) -> Optional[Path]:
    """Ищет уже скачанный оригинал трека в кэше."""
    for candidate in folder.glob(f"{name}.*"):
        if (
            candidate.suffix.lower() in AUDIO_CACHE_EXTS
            and candidate.stat().st_size > 0
        ):
            return candidate
    return None


def download_audio_original(
    video_id: str,
    out_dir: str,
    source_url: Optional[str] = None,
    source: str = "",
) -> Optional[str]:
    """Скачивает bestaudio как есть (Opus/m4a), без перекодирования в MP3."""
    local = Path(source_url) if source_url else None
    if local is not None and local.exists() and local.is_file():
        return str(local)  # mpv играет локальный файл в любом формате
    if source_url and not str(source_url).startswith(("http://", "https://")):
        # локальный файл из кэша удалён — качаем трек заново по id
        source_url = None
    if not _HAS_YTDLP:
        raise RuntimeError("yt-dlp не установлен")
    out_dir_p = Path(out_dir)
    out_dir_p.mkdir(parents=True, exist_ok=True)
    name = safe_name(video_id)
    cached = find_cached_audio(out_dir_p, name)
    if cached is not None:
        return str(cached)
    for leftover in out_dir_p.glob(f"{name}.*.part"):
        with contextlib.suppress(OSError):
            leftover.unlink()
    opts = {
        # Opus родной для 48 кГц и хорошо склеивается без паузы;
        # если отдельной звуковой дорожки нет (Rutube), берём лёгкий мультиплекс
        "format": "bestaudio[acodec=opus]/bestaudio/best[height<=480]/best",
        "outtmpl": str(out_dir_p / f"{name}.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
    }
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        opts["ffmpeg_location"] = ffmpeg
    opts.update(_best_yt_variant_opts())
    target = source_url or default_media_url(video_id, source)
    is_youtube = "youtube.com" in target
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([target])
    except Exception as exc:
        log_video(f"audio download via yt-dlp failed: {str(exc)[:160]}")
        if is_youtube:
            fallback = _download_via_invidious(video_id, out_dir_p, name, "audio")
            if fallback:
                log_video(f"audio via invidious fallback: {video_id}")
                prune_audio_cache(out_dir_p)
                return fallback
        raise
    found = find_cached_audio(out_dir_p, name)
    if found is None and is_youtube:
        fallback = _download_via_invidious(video_id, out_dir_p, name, "audio")
        if fallback:
            prune_audio_cache(out_dir_p)
            return fallback
    if found is not None:
        log_video(f"audio original cached: {found.name}")
        # не ждём следующего запуска: держим кэш в лимите
        prune_audio_cache(out_dir_p)
    return str(found) if found is not None else None


def decode_pcm(path: str, sample_rate: int = ENVELOPE_RATE) -> bytes:
    """Декодирует аудиофайл в моно PCM s16le (для анализа громкости)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        folder = _find_ffmpeg()
        if folder:
            candidate = Path(folder) / (
                "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
            )
            if candidate.exists():
                ffmpeg = str(candidate)
    if not ffmpeg:
        return b""
    proc = subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-i",
            path,
            "-f",
            "s16le",
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "pipe:1",
        ],
        capture_output=True,
        check=False,
        creationflags=_hidden_process_flags(),
    )
    return proc.stdout or b""


class DownloadWorker(QThread):
    """Фоновое скачивание и конвертация трека в MP3."""

    finished = pyqtSignal(object)  # (video_id: str, path: str|None, error: str|None)

    def __init__(
        self,
        song: Song,
        out_dir: str,
        profile: str = "cinema",
        original: bool = False,
    ) -> None:
        super().__init__()
        self.song = song
        self.out_dir = out_dir
        self.profile = profile
        self.original = original

    def run(self) -> None:
        try:
            if self.original:
                path = download_audio_original(
                    self.song.video_id,
                    self.out_dir,
                    self.song.source_url,
                    source=self.song.source,
                )
            else:
                path = download_audio(
                    self.song.video_id,
                    self.out_dir,
                    self.song.source_url,
                    profile=self.profile,
                    source=self.song.source,
                )
            self.finished.emit((self.song.video_id, path, None))
        except Exception as exc:  # pragma: no cover
            self.finished.emit((self.song.video_id, None, str(exc)))


class SoundCloudSearchWorker(QThread):
    """Поиск треков на SoundCloud (через yt-dlp)."""

    finished = pyqtSignal(object)  # list[Song] | Exception

    def __init__(self, query: str, limit: int = 15) -> None:
        super().__init__()
        self.query = query
        self.limit = limit

    def run(self) -> None:
        try:
            self.finished.emit((self.query, soundcloud_search(self.query, self.limit)))
        except Exception as exc:  # pragma: no cover
            self.finished.emit((self.query, exc))


class RutubeSearchWorker(QThread):
    """Поиск на Rutube через открытый API."""

    finished = pyqtSignal(object)  # (query, list[Song] | Exception)

    def __init__(self, query: str, limit: int = 15) -> None:
        super().__init__()
        self.query = query
        self.limit = limit

    def run(self) -> None:
        try:
            self.finished.emit((self.query, rutube_search(self.query, self.limit)))
        except Exception as exc:  # pragma: no cover
            self.finished.emit((self.query, exc))


class RadioStationsWorker(QThread):
    """Загружает каталог бесплатных интернет-станций."""

    finished = pyqtSignal(object)  # list[dict] | Exception

    def run(self) -> None:
        try:
            self.finished.emit(fetch_station_catalog())
        except Exception as exc:  # pragma: no cover
            self.finished.emit(exc)


class VideoPrepareWorker(QThread):
    """Готовит локальное видео к воспроизведению (ремукс/перекодирование),
    докачивая ffmpeg при нужде. Поддерживает прогресс и отмену."""

    finished = pyqtSignal(object)  # (source, prepared|None, error|None)
    progress = pyqtSignal(str)

    def __init__(self, path: str, out_dir: str) -> None:
        super().__init__()
        self.path = path
        self.out_dir = out_dir
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def _on_progress(self, pct: int) -> None:
        self.progress.emit(f"Подготовка видео… {pct}%")

    def run(self) -> None:
        try:
            if self._cancel.is_set():
                self.finished.emit((self.path, None, "отменено"))
                return
            folder = ensure_ffmpeg()
            if self._cancel.is_set():
                self.finished.emit((self.path, None, "отменено"))
                return
            if not folder:
                self.finished.emit((self.path, None, "ffmpeg не найден"))
                return
            prepared = ensure_playable_video(
                self.path,
                self.out_dir,
                progress=self._on_progress,
                cancel_event=self._cancel,
            )
            if self._cancel.is_set():
                self.finished.emit((self.path, None, "отменено"))
                return
            if not prepared:
                self.finished.emit((self.path, None, "не удалось подготовить видео"))
                return
            self.finished.emit((self.path, prepared, None))
        except Exception as exc:  # pragma: no cover
            self.finished.emit((self.path, None, str(exc)))


class HomeFeedWorker(QThread):
    """Загружает топ-треки и подборки YouTube Music."""

    finished = pyqtSignal(object)  # (songs, playlists) | Exception

    def __init__(self, service: YTMusicService) -> None:
        super().__init__()
        self.service = service

    def run(self) -> None:
        try:
            songs, playlists = self.service.get_charts_overview()
            merged = list(playlists)
            known = {p["id"] for p in merged}
            try:
                for pick in self.service.get_home_playlists():
                    if pick["id"] not in known:
                        merged.append(pick)
                        known.add(pick["id"])
            except Exception as exc:
                log_video(f"picks youtube home failed: {exc}")
            picks = merged[:16]
            try:
                picks = picks + youtube_category_picks()
            except Exception as exc:
                log_video(f"picks youtube categories failed: {exc}")
            try:
                picks = picks + rutube_categories()
            except Exception as exc:
                log_video(f"picks rutube failed: {exc}")
            try:
                picks = picks + soundcloud_official_sets()
            except Exception as exc:
                log_video(f"picks soundcloud failed: {exc}")
            self.finished.emit((songs, picks))
        except Exception as exc:
            self.finished.emit(exc)


class PlaylistTracksWorker(QThread):
    """Загружает треки выбранной подборки."""

    finished = pyqtSignal(object)  # (playlist_id, list[Song] | Exception)

    def __init__(self, service: YTMusicService, playlist_id: str) -> None:
        super().__init__()
        self.service = service
        self.playlist_id = playlist_id

    def run(self) -> None:
        try:
            self.finished.emit(
                (self.playlist_id, self.service.get_playlist_songs(self.playlist_id))
            )
        except Exception as exc:
            self.finished.emit((self.playlist_id, exc))


class HomePickWorker(QThread):
    """Треки выбранной подборки: YouTube, Rutube или SoundCloud."""

    finished = pyqtSignal(object)  # (pick_id, list[Song] | Exception)

    def __init__(self, service: YTMusicService, pick: dict) -> None:
        super().__init__()
        self.service = service
        self.pick = dict(pick)

    def run(self) -> None:
        pick_id = str(self.pick.get("id") or "")
        try:
            source = self.pick.get("source") or "youtube"
            load_id = str(self.pick.get("load_id") or pick_id)
            if source == "rutube":
                songs = rutube_category_songs(load_id)
            elif source == "soundcloud":
                songs = soundcloud_set_songs(load_id)
            elif source == "youtube_category":
                songs = self.service.search_videos(load_id)
            else:
                songs = self.service.get_playlist_songs(load_id)
            self.finished.emit((pick_id, songs))
        except Exception as exc:
            self.finished.emit((pick_id, exc))


class ChannelWorker(QThread):
    """Видео канала по UC-id (Invidious; запасной путь - в сервисе)."""

    finished = pyqtSignal(object)  # (title, list[Song] | Exception)

    def __init__(self, service: YTMusicService, channel_id: str, title: str) -> None:
        super().__init__()
        self.service = service
        self.channel_id = channel_id
        self.title = title

    def run(self) -> None:
        try:
            self.finished.emit(
                (self.title, self.service.channel_videos(self.channel_id))
            )
        except Exception as exc:
            self.finished.emit((self.title, exc))


class IptvLoadWorker(QThread):
    """Загружает M3U-плейлист IPTV из файла или по ссылке."""

    finished = pyqtSignal(object)  # (source, list[dict] | None, error | None)

    def __init__(self, source: str) -> None:
        super().__init__()
        self.source = source

    def run(self) -> None:
        try:
            if self.source.startswith(("http://", "https://")):
                response = http_session().get(self.source, timeout=(10, 30))
                response.raise_for_status()
                text = response.text
            else:
                text = Path(self.source).read_text(encoding="utf-8", errors="replace")
            channels = parse_m3u(text)
            if not channels:
                raise RuntimeError("в плейлисте нет каналов")
            self.finished.emit((self.source, channels, None))
        except Exception as exc:
            self.finished.emit((self.source, None, str(exc)))


class IptvCheckWorker(QThread):
    """Фоновая проверка каналов ограниченным пулом (первые килобайты потока)."""

    progress = pyqtSignal(int, int, int)  # проверено, всего, живых
    finished = pyqtSignal(object)  # {url: bool}

    def __init__(self, channels: list[dict]) -> None:
        super().__init__()
        self._stop = False
        self._results: dict[str, bool] = {}
        self._targets: list[tuple[str, list]] = []
        seen: set[str] = set()
        # сначала перепроверяем то, что считалось живым: именно это открывают
        ordered = sorted(channels, key=lambda c: 0 if c.get("alive") is True else 1)
        for channel in ordered:
            url = str(channel.get("url") or "")
            if url and url not in seen:
                seen.add(url)
                self._targets.append((url, list(channel.get("headers") or [])))
        self._targets = self._targets[:600]

    def stop(self) -> None:
        """Просит завершиться: диалог закрывается, ждать полной проверки не нужно."""
        self._stop = True

    def run(self) -> None:
        from concurrent.futures import ThreadPoolExecutor, as_completed

        results: dict[str, bool] = {}
        total = len(self._targets)
        alive = 0
        done = 0
        pool = ThreadPoolExecutor(max_workers=6)
        try:
            futures = {
                pool.submit(probe_stream_url, url, headers): url
                for url, headers in self._targets
            }
            for future in as_completed(futures):
                if self._stop:
                    break
                url = futures[future]
                try:
                    ok = bool(future.result())
                except Exception:
                    ok = False
                results[url] = ok
                done += 1
                alive += int(ok)
                self.progress.emit(done, total, alive)
        finally:
            # не ждём зависшие пробы: они не трогают Qt-объекты
            pool.shutdown(wait=False, cancel_futures=True)
        import datetime

        # результат сохраняем сами: окно могут закрыть до окончания проверки
        try:
            save_iptv_check_results(
                results, datetime.datetime.now().isoformat(timespec="minutes")
            )
        except Exception:
            pass  # проблемы библиотеки не должны ронять проверку
        self._results = results
        self.finished.emit(results)

    def results(self) -> dict[str, bool]:
        return dict(self._results)


class ArchiveSearchWorker(QThread):
    """Поиск аудио на Internet Archive."""

    finished = pyqtSignal(object)  # (query, list[dict] | Exception)

    def __init__(self, query: str) -> None:
        super().__init__()
        self.query = query

    def run(self) -> None:
        try:
            self.finished.emit((self.query, archive_search(self.query)))
        except Exception as exc:  # сеть, API
            self.finished.emit((self.query, exc))


def archive_audio_error(url: str) -> str:
    """Проверяет доступность файла Archive: 401/403 = нужно войти в аккаунт."""
    try:
        response = http_session().get(
            url, headers={"Range": "bytes=0-0"}, timeout=(5, 10), stream=True
        )
    except Exception:
        return ""  # сеть подведёт - пусть mpv попробует сам
    try:
        if response.status_code in (401, 403):
            return f"файл недоступен ({response.status_code}): нужен вход в Archive"
        if response.status_code >= 400:
            return f"файл недоступен ({response.status_code})"
    finally:
        response.close()
    return ""


class ArchiveItemWorker(QThread):
    """Прямая аудио-ссылка для элемента Internet Archive."""

    finished = pyqtSignal(object)  # (identifier, title, url | None, error | None)

    def __init__(self, identifier: str, title: str) -> None:
        super().__init__()
        self.identifier = identifier
        self.title = title

    def run(self) -> None:
        try:
            urls = archive_item_audio_urls(self.identifier)
            if not urls:
                self.finished.emit(
                    (self.identifier, self.title, None, "нет аудиофайлов")
                )
                return
            last_error = ""
            for url in urls[:4]:
                error = archive_audio_error(url)
                if not error:
                    self.finished.emit((self.identifier, self.title, url, None))
                    return
                last_error = error
            self.finished.emit((self.identifier, self.title, None, last_error))
        except Exception as exc:
            self.finished.emit((self.identifier, self.title, None, str(exc)))


class UrlResolveWorker(QThread):
    """Разбирает ссылку на медиа через yt-dlp (любой поддерживаемый сайт)."""

    finished = pyqtSignal(object)  # (url, info | None, error | None)

    def __init__(self, url: str) -> None:
        super().__init__()
        self.url = url

    def run(self) -> None:
        try:
            if not _HAS_YTDLP:
                raise RuntimeError("yt-dlp не установлен")
            opts = {
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "noprogress": True,
            }
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(self.url, download=False)
            self.finished.emit((self.url, info, None))
        except Exception as exc:
            self.finished.emit((self.url, None, str(exc)))


class WaveSourceWrapper:
    """Приводит исполнителей кандидатов к той же нормализации, что в журнале."""

    def __init__(self, source, normalize) -> None:
        self._source = source
        self._normalize = normalize
        self.name = getattr(source, "name", type(source).__name__)
        self.kind = getattr(source, "kind", "music")

    def fetch(self, seeds, n: int) -> list:
        candidates = self._source.fetch(seeds, n)
        for candidate in candidates:
            if not getattr(candidate, "artist_confident", True):
                continue  # исполнитель угадан по каналу - не трогаем
            try:
                candidate.artist_norm = self._normalize(candidate.artist)
            except Exception:
                continue
        return candidates


class LrcLibWorker(QThread):
    """Ищет текст: LRCLIB, затем lrc.red и KuGou (пословная синхронизация)."""

    finished = pyqtSignal(object)  # (video_id, timed_lines, plain_text, words, source)

    def __init__(
        self,
        video_id: str,
        artist: str,
        title: str,
        duration_s: int,
        allow_plain: bool = False,
        words_only: bool = False,
    ) -> None:
        super().__init__()
        self.video_id = video_id
        self.artist = artist
        self.title = title
        self.duration_s = duration_s
        self.allow_plain = allow_plain
        self.words_only = words_only

    def run(self) -> None:
        result = collect_lyrics(
            self.artist,
            self.title,
            self.duration_s,
            allow_plain=self.allow_plain,
            words_only=self.words_only,
        )
        self.finished.emit(
            (
                self.video_id,
                result.lines,
                result.plain,
                result.words,
                result.source,
            )
        )


class WaveWorker(QThread):
    """Собирает следующую порцию «Моей волны» (сеть в фоне)."""

    finished = pyqtSignal(object)  # list[Candidate] | Exception

    def __init__(self, wave, count: int = 8) -> None:
        super().__init__()
        self.wave = wave
        self.count = count

    def run(self) -> None:
        try:
            self.finished.emit(self.wave.next_batch(self.count))
        except Exception as exc:
            self.finished.emit(exc)


class _AltAudioWorker(QThread):
    """Фоновый запасной аудиокомпаньон с другого инстанса (без ожидания в старт)."""

    finished = pyqtSignal(str)

    def __init__(self, video_id: str, max_height: int, exclude_host: str) -> None:
        super().__init__()
        self._video_id = video_id
        self._max_height = max_height
        self._exclude_host = exclude_host

    def run(self) -> None:
        url = ""
        try:
            got = resolve_via_invidious(
                self._video_id, self._max_height, self._exclude_host
            )
            if got and got[1]:
                url = got[1]
        except Exception:
            url = ""
        self.finished.emit(url)


class StreamResolveWorker(QThread):
    """Получает прямые URL потоков, чтобы mpv начал играть сразу."""

    finished = pyqtSignal(object)  # (video_id, video_url, audio_url, headers, error)

    def __init__(self, video_id: str, max_height: int = 0) -> None:
        super().__init__()
        self.video_id = video_id
        self.max_height = max_height

    def run(self) -> None:
        try:
            video_url, audio_url, headers, captions = resolve_stream_urls(
                self.video_id, self.max_height
            )
            self.finished.emit(
                (self.video_id, video_url, audio_url, headers, None, captions)
            )
        except Exception as exc:
            self.finished.emit((self.video_id, None, None, [], str(exc), ""))


class CommentsWorker(QThread):
    """Комментарии YouTube через yt-dlp (getcomments) в фоне."""

    finished = pyqtSignal(object)  # (video_id, comments, error)

    def __init__(self, video_id: str) -> None:
        super().__init__()
        self.video_id = video_id

    def run(self) -> None:
        try:
            comments = youtube_comments(self.video_id)
            self.finished.emit((self.video_id, comments, None))
        except Exception as exc:
            self.finished.emit((self.video_id, [], str(exc)))


class VideoDownloadWorker(QThread):
    """Фоновое скачивание видео (авто-качество 360..1080)."""

    finished = pyqtSignal(object)  # (video_id, path, error, height, clip_id)
    status = pyqtSignal(str)  # тексты для строки состояния

    def __init__(
        self,
        video_id: str,
        out_dir: str,
        max_height: int = VIDEO_MAX_HEIGHT,
        auto_quality: bool = True,
        title: str = "",
        artists: str = "",
    ) -> None:
        super().__init__()
        self.video_id = video_id
        self.out_dir = out_dir
        self.max_height = max_height
        self.auto_quality = auto_quality
        self.title = title
        self.artists = artists
        self.height = 0
        self.art_track = False

    def run(self) -> None:
        try:
            ensure_ffmpeg()
            if self.auto_quality:
                self.height = max(
                    360, min(self.max_height, _auto_video_height(self.video_id))
                )
            path = download_video(
                self.video_id,
                self.out_dir,
                self.height or self.max_height,
                auto_quality=False,
            )
            if path:
                path = ensure_playable_video(path, self.out_dir)
            clip_id: Optional[str] = None
            if path and self.title and is_static_video(path):
                self.art_track = True
                self.status.emit("Обложка вместо клипа — ищу видео…")
                log_video(f"art track detected id={self.video_id}")
                candidates = search_real_video_ids(
                    self.title,
                    self.artists,
                    self.video_id,
                    probe_media_duration(path),
                )
                for index, candidate in enumerate(candidates, 1):
                    self.status.emit(f"Проверяю клип {index}/{len(candidates)}…")
                    clip = download_video(
                        candidate,
                        self.out_dir,
                        self.height or self.max_height,
                        auto_quality=False,
                        site="youtube",
                    )
                    if clip:
                        clip = ensure_playable_video(clip, self.out_dir)
                    if clip and not is_static_video(clip):
                        path = clip
                        clip_id = candidate
                        log_video(f"real clip found id={candidate} path={clip}")
                        self.status.emit("Нашёл настоящий клип 🎬")
                        break
                    if clip:
                        log_video(f"candidate is static, removing {clip}")
                        with contextlib.suppress(OSError):
                            Path(clip).unlink(missing_ok=True)
                if not clip_id:
                    self.status.emit("Клип не найден — показываю обложку")
            self.finished.emit((self.video_id, path, None, self.height, clip_id))
        except Exception as exc:  # pragma: no cover
            self.finished.emit((self.video_id, None, str(exc), self.height, None))


class LyricsWorker(QThread):
    """Загружает текст песни через ytmusicapi."""

    finished = pyqtSignal(object)  # (video_id, dict | None | Exception)

    def __init__(self, service: YTMusicService, video_id: str) -> None:
        super().__init__()
        self.service = service
        self.video_id = video_id

    def run(self) -> None:
        try:
            self.finished.emit((self.video_id, self.service.get_lyrics(self.video_id)))
        except Exception as exc:  # нет текста, сеть и т.п.
            self.finished.emit((self.video_id, exc))


class EnvelopeWorker(QThread):
    """Считает огибающую громкости для пульсации фона."""

    finished = pyqtSignal(object)  # (video_id, list[float])

    def __init__(self, video_id: str, path: str) -> None:
        super().__init__()
        self.video_id = video_id
        self.path = path

    def run(self) -> None:
        try:
            pcm = decode_pcm(self.path)
            envelope = compute_onset_envelope(
                compute_energy_envelope(pcm, ENVELOPE_RATE, ENVELOPE_WINDOW)
            )
        except Exception:
            envelope = []
        self.finished.emit((self.video_id, envelope))


def resolve_radio_url(url: str) -> str:
    """Разворачивает плейлист станции (.pls/.m3u) в прямой поток."""
    lowered = url.lower()
    if not any(ext in lowered for ext in (".pls", ".m3u")):
        return url
    try:
        text = (
            http_session()
            .get(url, headers={"User-Agent": "YouTubeMusicWidget/1.0"}, timeout=10)
            .text
        )
    except Exception:
        return url
    for line in text.splitlines():
        line = line.strip()
        if line.lower().startswith("file1="):
            return line.split("=", 1)[1].strip()
        if line.startswith("http://") or line.startswith("https://"):
            return line
    return url


class HttpAudioStream:
    """Файловый объект для потокового аудио (интернет-радио)."""

    def __init__(self, url: str) -> None:
        self._resp = http_session().get(
            resolve_radio_url(url),
            stream=True,
            timeout=(10, 30),
            headers={
                "User-Agent": "YouTubeMusicWidget/1.0",
                "Icy-MetaData": "0",
            },
        )
        self._resp.raise_for_status()
        self._chunks = self._resp.iter_content(chunk_size=8192)
        self._buffer = b""

    def read(self, size: int = -1) -> bytes:
        # size < 0 значит "сколько есть": НЕ дочитываем бесконечный поток до конца
        if size is None or size < 0:
            if not self._buffer:
                try:
                    self._buffer = next(self._chunks)
                except StopIteration:
                    return b""
            data, self._buffer = self._buffer, b""
            return data
        while len(self._buffer) < size:
            try:
                chunk = next(self._chunks)
            except StopIteration:
                break
            if not chunk:
                break
            self._buffer += chunk
        data, self._buffer = self._buffer[:size], self._buffer[size:]
        return data

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self._resp.close()


class AudioPlayer:
    """Воспроизведение локального MP3-файла или потока через pygame."""

    def __init__(self) -> None:
        self._mixer = None
        self.audio_profile = "cinema"
        self._current_file: Optional[str] = None
        self._stream: Optional[HttpAudioStream] = None
        self._stream_proc = None  # subprocess.Popen для ffplay
        self._job = _create_kill_on_close_job()
        self._paused = False
        self._volume = 100
        self._muted = False
        if _HAS_PYGAME:
            try:
                pygame.mixer.init()
                self._mixer = pygame.mixer
            except Exception:  # pragma: no cover
                self._mixer = None

    def available(self) -> bool:
        return self._mixer is not None

    def position_ms(self) -> int:
        """Позиция воспроизведения в миллисекундах (-1, если нет плеера)."""
        if not self._mixer:
            return -1
        try:
            return int(self._mixer.music.get_pos())
        except Exception:  # pragma: no cover
            return -1

    def play_file(self, path: str) -> bool:
        # сначала глушим радио-поток, иначе могут играть два источника
        self._stop_stream_proc()
        if self._stream is not None:
            with contextlib.suppress(Exception):
                self._stream.close()
            self._stream = None
        if self._mixer:
            try:
                self._mixer.music.stop()
                self._mixer.music.load(path)
                self._mixer.music.play()
                self._current_file = path
                self._paused = False
                return True
            except Exception:  # pragma: no cover
                pass
        # pygame не открыл файл (локальное видео/экзотический кодек) —
        # играем звук напрямую через ffplay, без промежуточного mp3 на весь фильм
        return self._play_with_ffplay(path)

    def _play_with_ffplay(self, source: str) -> bool:
        if (
            not str(source).startswith(("http://", "https://"))
            and not Path(source).exists()
        ):
            return False  # локального файла нет — играть нечего
        ffplay = _find_ffplay()
        if not ffplay:
            return False
        try:
            flags = 0
            if sys.platform == "win32":
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._stream_proc = subprocess.Popen(
                [
                    ffplay,
                    "-nodisp",
                    "-autoexit",
                    "-loglevel",
                    "quiet",
                    "-af",
                    build_audio_filters(
                        normalize=False,
                        profile=getattr(self, "audio_profile", "cinema"),
                    ),
                    source,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
            _assign_to_job(self._job, self._stream_proc)
            self._current_file = source
            self._paused = False
            return True
        except Exception:  # pragma: no cover
            self._stream_proc = None
            return False

    def play_stream(self, url: str, headers: Optional[list] = None) -> bool:
        """Потоковое воспроизведение (интернет-радио)."""
        self._stop_stream_proc()
        if self._mixer:
            with contextlib.suppress(Exception):
                self._mixer.music.stop()
        if self._stream is not None:
            with contextlib.suppress(Exception):
                self._stream.close()
            self._stream = None
        ffplay = _find_ffplay()
        if ffplay:
            try:
                flags = 0
                if sys.platform == "win32":
                    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                self._stream_proc = subprocess.Popen(
                    [
                        ffplay,
                        "-nodisp",
                        "-autoexit",
                        "-loglevel",
                        "quiet",
                        "-af",
                        build_audio_filters(
                            normalize=False,
                            profile=getattr(self, "audio_profile", "cinema"),
                        ),
                        url,
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                )
                _assign_to_job(self._job, self._stream_proc)
                self._current_file = url
                self._paused = False
                return True
            except Exception:  # pragma: no cover
                self._stream_proc = None
        if not self._mixer:
            return False
        try:
            stream = HttpAudioStream(url)
            self._mixer.music.stop()
            self._mixer.music.load(stream)
            self._mixer.music.play()
            self._stream = stream
            self._current_file = url
            self._paused = False
            return True
        except Exception:  # pragma: no cover
            return False

    def _stop_stream_proc(self) -> None:
        proc = self._stream_proc
        self._stream_proc = None
        if proc is None or proc.poll() is not None:
            return
        with contextlib.suppress(Exception):
            proc.terminate()
        with contextlib.suppress(Exception):
            proc.wait(timeout=2)
        if proc.poll() is None:
            with contextlib.suppress(Exception):
                proc.kill()

    def set_volume(self, value: int) -> None:
        self._volume = max(0, min(100, int(value)))
        if self._mixer:
            with contextlib.suppress(Exception):
                self._mixer.music.set_volume(self._volume / 100)

    def toggle_mute(self) -> bool:
        """Переключает mute. True - теперь без звука."""
        self._muted = not getattr(self, "_muted", False)
        if self._mixer:
            with contextlib.suppress(Exception):
                self._mixer.music.set_volume(0.0 if self._muted else self._volume / 100)
        return self._muted

    def toggle_pause(self) -> None:
        if not self._mixer:
            return
        if self._paused:
            self._mixer.music.unpause()
        else:
            self._mixer.music.pause()
        self._paused = not self._paused

    def stop(self) -> None:
        self._stop_stream_proc()
        if self._mixer:
            self._mixer.music.stop()
        if self._stream is not None:
            self._stream.close()
            self._stream = None
        self._current_file = None
        self._paused = False

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def is_playing(self) -> bool:
        if self._stream_proc is not None:
            return self._stream_proc.poll() is None and not self._paused
        return bool(self._mixer and self._mixer.music.get_busy() and not self._paused)


# --------------------------------------------------------------------------- #
# Список песен с кастомными строками
# --------------------------------------------------------------------------- #
class MpvAudioPlayer(QObject):
    """Аудио-движок на mpv (музыка и радио) с API как у AudioPlayer."""

    metadata_changed = pyqtSignal(str)
    track_started = pyqtSignal(int)  # индекс файла в плейлисте mpv
    audio_exhausted = pyqtSignal(int)  # gen движка: нужен свежий аудиопоток

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.audio_profile = "cinema"
        self._engine: Optional[MpvEngine] = None
        self._paused = False
        self._playing = False
        self._current_file: Optional[str] = None
        # 100 = полная шкала, как у pygame (1.0), чтобы громкость не прыгала
        self._volume = 100
        self._retries = 0
        self._retry_url = ""
        self._pending_end = False
        self._playlist_pos = -1
        self._retry_timer = QTimer(self)
        self._retry_timer.setSingleShot(True)
        self._retry_timer.timeout.connect(self._retry_stream)

    def available(self) -> bool:
        return _find_mpv() is not None

    def _ensure_engine(self) -> Optional[MpvEngine]:
        if self._engine is None:
            self._engine = MpvEngine(None, self)
            self._engine.position_changed.connect(self._on_position)
            self._engine.loaded.connect(self._on_loaded)
            self._engine.finished.connect(self._on_finished)
            self._engine.audio_params_changed.connect(self._on_channels)
            self._engine.failed.connect(self._on_failed)
            self._engine.metadata_changed.connect(self.metadata_changed.emit)
            self._engine.audio_exhausted.connect(self.audio_exhausted.emit)
            self._engine.playlist_pos_changed.connect(self._on_playlist_pos)
        if not self._engine.start():
            return None
        return self._engine

    def ensure_audio(self) -> None:
        if self._engine is not None:
            self._engine.ensure_audio()

    def refresh_audio(self, url: str) -> None:
        if self._engine is not None:
            self._engine.refresh_audio(url)

    def _on_position(self, _ms: int) -> None:
        pass

    def _on_loaded(self) -> None:
        self._playing = True
        self._paused = False
        self._retries = 0

    def _on_finished(self) -> None:
        url = self._current_file or ""
        if url.startswith(("http://", "https://")) and self._retries < 5:
            # живой поток оборвался - переподключаемся
            self._retries += 1
            self._retry_url = url
            delay = min(5000, 1500 * self._retries)
            log_video(f"audio stream ended, retry {self._retries}/5 in {delay} ms")
            self._playing = False
            self._retry_timer.start(delay)
            return
        # на стыке gapless mpv сразу начинает следующий файл: не считаем
        # трек законченным, пока не убедимся, что продолжения не было
        self._pending_end = True
        QTimer.singleShot(600, self._confirm_finished)

    def _confirm_finished(self) -> None:
        if not self._pending_end:
            return
        self._pending_end = False
        self._playing = False

    def _on_playlist_pos(self, index: int) -> None:
        self._pending_end = False
        if index == self._playlist_pos:
            return
        self._playlist_pos = index
        self.track_started.emit(index)

    def _on_failed(self, message: str) -> None:
        log_video(f"mpv audio failed: {message}")
        self._playing = False
        url = self._current_file or ""
        if url.startswith(("http://", "https://")) and self._retries < 5:
            # радио/поток: переподключаемся с нарастающей паузой
            self._retries += 1
            self._retry_url = url
            delay = min(5000, 1500 * self._retries)
            log_video(f"audio stream retry {self._retries}/5 in {delay} ms")
            self._retry_timer.start(delay)

    def _retry_stream(self) -> None:
        url = self._retry_url
        if not url or self._current_file != url or self._playing:
            return
        log_video(f"audio stream reconnect {url[:80]}")
        self.play_stream(url)

    def _on_channels(self, _channels: int) -> None:
        self.apply_audio_settings()

    def apply_audio_settings(self) -> None:
        if self._engine is None or not self._engine.is_running():
            return
        local_path = self._current_file or ""
        if (
            str(local_path).startswith(("http://", "https://"))
            or not Path(local_path).exists()
        ):
            local_path = ""
        if local_path and loudness_gain_for(local_path, -16.0) is None:
            _queue_loudness_measure(self, local_path, has_video=False)
        apply_mpv_audio(
            self._engine,
            QSettings("SubQ", "YouTubeMusicWidget"),
            self._engine.audio_source_channels(),
            music=True,
            local_path=local_path,
            track_ordinal=0,
        )

    # ----- API как у AudioPlayer -----
    def position_ms(self) -> int:
        return self._engine.position_ms() if self._engine else -1

    def duration_ms(self) -> int:
        return self._engine.duration_ms() if self._engine else 0

    def playlist_pos(self) -> int:
        return self._playlist_pos

    def preload_next(self, source: str) -> bool:
        """Ставит следующий трек в плейлист mpv (стык без паузы)."""
        engine = self._ensure_engine()
        if engine is None:
            return False
        engine.load(source, append=True)
        return True

    def clear_playlist(self) -> None:
        if self._engine is not None:
            self._engine.clear_playlist()

    def play_file(self, path: str) -> bool:
        if not path.startswith(("http://", "https://")) and not Path(path).exists():
            return False  # локального файла нет - не делаем вид, что играем
        engine = self._ensure_engine()
        if engine is None:
            return False
        # страховка от «тихого старта»: явно снимаем паузу и mute
        engine.set_property("pause", False)
        engine.set_property("mute", False)
        engine.set_volume(self._volume)
        self.apply_audio_settings()
        engine.load(path)
        self._current_file = path
        self._paused = False
        return True

    def play_stream(self, url: str, headers: Optional[list] = None) -> bool:
        engine = self._ensure_engine()
        if engine is None:
            return False
        # обрывы сети не должны убивать радио-поток
        engine.set_property(
            "stream-lavf-o", "reconnect=1,reconnect_streamed=1,reconnect_delay_max=5"
        )
        engine.set_property("cache-secs", 10)
        engine.set_property("pause", False)
        engine.set_property("mute", False)
        engine.set_volume(self._volume)
        self.apply_audio_settings()
        engine.load(url, headers=headers)
        self._current_file = url
        self._paused = False
        return True

    def set_volume(self, value: int) -> None:
        self._volume = max(0, min(100, int(value)))
        if self._engine is not None:
            self._engine.set_volume(self._volume)

    def toggle_mute(self) -> bool:
        """Переключает mute. True - теперь без звука."""
        self._muted = not getattr(self, "_muted", False)
        if self._engine is not None:
            self._engine.set_property("mute", self._muted)
        return self._muted

    def toggle_pause(self) -> None:
        if self._engine is None:
            return
        playing = self._engine.toggle_pause()
        self._paused = not playing

    def stop(self) -> None:
        self.clear_playlist()
        self._retry_timer.stop()
        self._retry_url = ""
        if self._engine is not None:
            self._engine.stop_media()
        self._playing = False
        self._current_file = None
        self._paused = False

    def close(self) -> None:
        """Завершает процесс mpv при выходе из приложения."""
        if self._engine is not None:
            self._engine.stop()
            self._engine = None

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def is_playing(self) -> bool:
        return bool(
            self._playing
            and not self._paused
            and self._engine is not None
            and self._engine.is_running()
        )


class NoChainList(QListWidget):
    """Список, который не отдаёт колесо родительской прокрутке."""

    def wheelEvent(self, event) -> None:  # type: ignore[override]
        super().wheelEvent(event)
        event.accept()


KIND_LABELS = {
    "music": "Музыка",
    "video": "Видео",
    "radio": "Радио",
    "tv": "ТВ",
    "channel": "Каналы",
}


class SongListWidget(NoChainList):
    song_clicked = pyqtSignal(Song)
    action_requested = pyqtSignal(Song, str)
    show_all_requested = pyqtSignal()
    content_changed = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self._songs: list[Song] = []
        self._kind_filter = ""
        self._sort_key = ""
        self._playing_id: Optional[str] = None
        self._placeholder: Optional[QListWidgetItem] = None
        self.itemClicked.connect(self._on_item_clicked)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet(
            """
            QListWidget { background: transparent; border: none; outline: none; }
            QListWidget::item { border: none; padding: 6px 8px; }
        """
        )

    def songs(self) -> list[Song]:
        return list(self._songs)

    def _delete_rows(self) -> None:
        """Убирает виджеты строк перед очисткой: QListWidget.clear() виджеты из
        setItemWidget не удаляет — каждый rebuild (фильтр/сортировка) иначе
        оставляет сирот-детей во вьюпорте (bench: +320 объектов и +2.3 МБ
        за цикл переключения фильтра). Удаление немедленное (sip.delete)
        после blockSignals: отложенное deleteLater в тестах без event loop
        копит висячие виджеты и дестабилизирует процесс к середине набора."""
        from PyQt6 import sip

        for index in range(self.count()):
            widget = self.itemWidget(self.item(index))
            if widget is not None:
                widget.blockSignals(True)
                widget.hide()
                widget.setParent(None)
                sip.delete(widget)

    def clear(self) -> None:  # type: ignore[override]
        self._songs = []
        self._placeholder = None
        self._delete_rows()
        super().clear()
        self.content_changed.emit()

    def add_song(self, song: Song) -> None:
        self._songs.append(song)
        if self._sort_key:
            self._rebuild()
            return
        if not self._kind_filter or song.kind == self._kind_filter:
            self._add_row(song)
        self.content_changed.emit()

    def _clear_placeholder(self) -> None:
        if self._placeholder is None:
            return
        row = self.row(self._placeholder)
        if row >= 0:
            self.takeItem(row)
        self._placeholder = None

    def _add_row(self, song: Song) -> None:
        self._clear_placeholder()
        item = QListWidgetItem(self)
        w = SongRow(song, alt=bool(self.count() % 2))
        if self._playing_id:
            w.set_playing(w.song.video_id == self._playing_id)
        w.clicked.connect(lambda s=song: self.song_clicked.emit(s))
        w.action_requested.connect(self.action_requested.emit)
        item.setSizeHint(w.sizeHint())
        self.addItem(item)
        self.setItemWidget(item, w)

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        if item is self._placeholder:
            self.show_all_requested.emit()

    def set_kind_filter(self, kind: str) -> None:
        """Показывает только Музыку / Видео / Радио / ТВ (пусто - все)."""
        self._kind_filter = kind or ""
        self._rebuild()

    def set_sort(self, key: str) -> None:
        """Сортировка: пусто - как пришло, title, artist или duration."""
        self._sort_key = key or ""
        self._rebuild()

    def _rebuild(self) -> None:
        """Пересобирает видимые строки из полного набора (фильтр + сортировка)."""
        self._placeholder = None
        self._delete_rows()
        super().clear()
        songs = list(self._songs)
        if self._sort_key == "title":
            songs.sort(key=lambda s: s.title.casefold())
        elif self._sort_key == "artist":
            songs.sort(key=lambda s: (s.artists.casefold(), s.title.casefold()))
        elif self._sort_key == "duration":
            songs.sort(key=lambda s: duration_to_ms(s.duration), reverse=True)
        for song in songs:
            if not self._kind_filter or song.kind == self._kind_filter:
                self._add_row(song)
        if not self.count() and self._songs and self._kind_filter:
            label = KIND_LABELS.get(self._kind_filter, self._kind_filter)
            self._placeholder = QListWidgetItem(
                f"{label}: ничего не найдено  ·  Показать все"
            )
            self._placeholder.setForeground(QColor("#a6a6b3"))
            self.addItem(self._placeholder)
        self.content_changed.emit()

    def set_playing(self, video_id: Optional[str]) -> None:
        """Подсвечивает строку текущего трека."""
        self._playing_id = video_id
        for i in range(self.count()):
            row = self.itemWidget(self.item(i))
            if isinstance(row, SongRow):
                row.set_playing(video_id is not None and row.song.video_id == video_id)


class SongRow(QFrame):
    clicked = pyqtSignal(Song)
    action_requested = pyqtSignal(Song, str)  # (трек, действие)

    def __init__(self, song: Song, alt: bool = False) -> None:
        super().__init__()
        self.song = song
        self._playing = False
        self._alt = alt
        self.setFixedHeight(44)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._set_style(hover=False)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 10, 4)
        lay.setSpacing(10)

        # обложка-заглушка: градиент по названию + первая буква
        import colorsys

        hue = (sum(ord(c) for c in song.title) * 37) % 360
        r1, g1, b1 = colorsys.hls_to_rgb(hue / 360.0, 0.34, 0.5)
        r2, g2, b2 = colorsys.hls_to_rgb(((hue + 40) % 360) / 360.0, 0.22, 0.55)
        self.tile = QLabel(cover_letter(song.title))
        self.tile.setFixedSize(36, 36)
        self.tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tile.setStyleSheet(
            "border-radius:8px; color:#fff; font-weight:700; font-size:14px;"
            "background: qlineargradient(x1:0,y1:0,x2:1,y2:1,"
            f"stop:0 rgb({int(r1 * 255)},{int(g1 * 255)},{int(b1 * 255)}),"
            f"stop:1 rgb({int(r2 * 255)},{int(g2 * 255)},{int(b2 * 255)}));"
        )
        lay.addWidget(self.tile)
        self._thumb_url = thumbnail_url(song) or local_thumb_url(song)
        if self._thumb_url:
            loader = thumbnail_loader()
            loader.loaded.connect(
                self._on_thumb_loaded, Qt.ConnectionType.QueuedConnection
            )
            loader.request(self._thumb_url)

        self.title = QLabel(song.title)
        self.title.setStyleSheet("color: #fff; font-weight: 600; font-size: 13px;")
        self.title.setWordWrap(True)

        self.sub = QLabel(
            f"{song.artists}" + (f" · {song.album}" if song.album else "")
        )
        self.sub.setStyleSheet("color: #aaa; font-size: 11px;")
        self.sub.setWordWrap(True)

        info = QVBoxLayout()
        info.setSpacing(1)
        info.addWidget(self.title)
        info.addWidget(self.sub)
        info.addStretch()

        lay.addLayout(info, 1)
        lay.addStretch()

        dur = QLabel(song.duration or "")
        dur.setStyleSheet("color: #888; font-size: 11px;")
        lay.addWidget(dur)

        # «⋮» появляется только при наведении на строку
        self.btn_more = QPushButton()
        set_button_icon(self.btn_more, "dots", 14)
        self.btn_more.setFixedSize(24, 24)
        self.btn_more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_more.setToolTip("Действия с треком")
        self.btn_more.setStyleSheet(
            "QPushButton { background: transparent; border: none;"
            " border-radius: 12px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.15); }"
        )
        self.btn_more.clicked.connect(self._show_actions)
        self.btn_more.hide()
        lay.addWidget(self.btn_more)
        if _THEME_LIGHT or _THEME_BRAND:
            apply_theme_to_tree(self, _THEME_LIGHT)

    def _show_actions(self) -> None:
        menu = QMenu(self)
        like = menu.addAction(
            "Убрать из понравившихся" if self.song.liked else "Нравится"
        )
        queue = menu.addAction("В очередь")
        artist_name = first_artist_name(self.song)
        artist_act = menu.addAction(f"Автор: {artist_name}") if artist_name else None
        subscribe_act = (
            menu.addAction(f"Подписаться на автора: {artist_name}")
            if artist_name
            else None
        )
        info = menu.addAction("Инфо…")
        download = menu.addAction("Скачать")
        copy = menu.addAction("Скопировать ссылку")
        share_menu = menu.addMenu("Поделиться картинкой")
        share_song = share_menu.addAction("Трек")
        share_album = (
            share_menu.addAction(f"Альбом: {self.song.album}")
            if getattr(self.song, "album", "").strip()
            else None
        )
        share_artist = (
            share_menu.addAction(f"Артист: {artist_name}") if artist_name else None
        )
        block_act = None
        if artist_name:
            try:
                blocked_now = parse_blocked_artists(
                    str(
                        QSettings("SubQ", "YouTubeMusicWidget").value(
                            "blocked_artists", ""
                        )
                        or ""
                    )
                )
            except Exception:
                blocked_now = []
            verb = (
                "Разблокировать"
                if song_artist_blocked(self.song, blocked_now)
                else "Заблокировать"
            )
            block_act = menu.addAction(f"{verb} автора: {artist_name}")
        menu.addSeparator()
        hide = menu.addAction("Скрыть (дизлайк)")
        chosen = menu.exec(
            self.btn_more.mapToGlobal(self.btn_more.rect().bottomRight())
        )
        actions = {
            like: "like",
            queue: "queue",
            info: "info",
            download: "download",
            copy: "copy",
            hide: "hide",
        }
        if artist_act is not None:
            actions[artist_act] = "artist"
        if subscribe_act is not None:
            actions[subscribe_act] = "subscribe"
        actions[share_song] = "share_song"
        if share_album is not None:
            actions[share_album] = "share_album"
        if share_artist is not None:
            actions[share_artist] = "share_artist"
        if block_act is not None:
            actions[block_act] = "block_artist"
        action = actions.get(chosen)
        if action:
            self.action_requested.emit(self.song, action)

    def _set_style(self, hover: bool = False) -> None:
        if self._playing:
            bg = "rgba(244,63,94,0.18)"
        elif hover:
            bg = "rgba(255,255,255,0.10)"
        elif getattr(self, "_alt", False):
            bg = "rgba(255,255,255,0.03)"  # зебра: строки не сливаются
        else:
            bg = "transparent"
        css = f"""
            SongRow {{ background: {bg}; border-radius: 8px; }}
        """
        self.setStyleSheet(theme_transform_css(css, _THEME_LIGHT))

    def _on_thumb_loaded(self, url: str, image) -> None:
        if url != self._thumb_url:
            return
        if image is None:
            # сохранённая ссылка могла устареть - пробуем стандартное превью YouTube
            fallback = youtube_thumb_url(self.song)
            if fallback and fallback != self._thumb_url:
                self._thumb_url = fallback
                thumbnail_loader().request(fallback)
            return
        pixmap = rounded_pixmap(image, self.tile.width())
        if not pixmap.isNull():
            self.tile.setPixmap(pixmap)
            self.tile.setText("")

    def set_playing(self, playing: bool) -> None:
        """Подсветка текущего трека в списке."""
        if playing == self._playing:
            return
        self._playing = playing
        self._set_style(hover=False)
        self.title.setStyleSheet(
            "color: #f43f5e; font-weight: 700; font-size: 13px;"
            if playing
            else "color: #fff; font-weight: 600; font-size: 13px;"
        )

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.song)
        super().mousePressEvent(event)

    def enterEvent(self, event) -> None:  # type: ignore[override]
        self._set_style(hover=True)
        self.btn_more.show()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self._set_style(hover=False)
        self.btn_more.hide()
        super().leaveEvent(event)


# --------------------------------------------------------------------------- #
# Основной виджет
# --------------------------------------------------------------------------- #
class SeedListWidget(QListWidget):
    """Список выбранных затравок радио."""

    def set_seeds(self, seeds: list[RadioSeed]) -> None:
        from PyQt6 import sip

        for index in range(self.count()):
            widget = self.itemWidget(self.item(index))
            if widget is not None:
                widget.blockSignals(True)
                widget.hide()
                widget.setParent(None)
                sip.delete(widget)
        self.clear()
        for seed in seeds:
            kind = {
                "song": "Трек",
                "artist": "Артист",
                "genre": "Жанр",
                "playlist": "Плейлист",
            }.get(seed.kind, seed.kind)
            text = f"[{kind}] {seed.title}"
            if seed.subtitle:
                text += f" — {seed.subtitle}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, seed)
            self.addItem(item)

    def selected_seed(self) -> Optional[RadioSeed]:
        item = self.currentItem()
        if not item:
            return None
        seed = item.data(Qt.ItemDataRole.UserRole)
        return seed if isinstance(seed, RadioSeed) else None


class RadioBuilderDialog(QDialog):
    """Профессиональный конструктор радио: артисты + треки + жанры."""

    def __init__(
        self, service: YTMusicService, seeds: list[RadioSeed], parent=None
    ) -> None:
        super().__init__(parent)
        self.service = service
        self._seeds: list[RadioSeed] = list(seeds)
        self._artist_results: list[dict] = []
        self._song_results: list[Song] = []
        self._mood_categories: dict = {}
        self._mood_playlists: list[dict] = []
        self._artist_worker: Optional[SearchWorker] = None
        self._song_worker: Optional[SearchWorker] = None
        self._mood_worker: Optional[RadioBuildWorker] = (
            None  # not used; use simple threads below
        )
        self._genre_worker = None
        self._playlists_worker = None
        self.setWindowTitle("Радио-конструктор")
        self.resize(760, 560)
        self._build_ui()
        self._refresh_seeds()
        self._load_genres()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        title = QLabel("Соберите своё радио")
        title.setStyleSheet("font-size:18px; font-weight:700;")
        subtitle = QLabel(
            "Выберите артистов, треки и жанры/настроения. Радио будет смешивать похожие треки из всех выбранных затравок."
        )
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("color:#666;")
        lay.addWidget(title)
        lay.addWidget(subtitle)

        top = QHBoxLayout()
        tabs = QTabWidget()
        top.addWidget(tabs, 2)

        # --- Songs tab ---
        songs_tab = QWidget()
        st = QVBoxLayout(songs_tab)
        row = QHBoxLayout()
        self.song_query = QLineEdit()
        self.song_query.setPlaceholderText("Поиск трека...")
        self.song_query.returnPressed.connect(self._search_songs)
        btn = QPushButton("Найти")
        btn.clicked.connect(self._search_songs)
        row.addWidget(self.song_query, 1)
        row.addWidget(btn)
        st.addLayout(row)
        self.song_results = QListWidget()
        self.song_results.itemDoubleClicked.connect(self._add_song_seed)
        st.addWidget(self.song_results, 1)
        add_song = QPushButton("Добавить трек в радио")
        add_song.clicked.connect(self._add_song_seed)
        st.addWidget(add_song)
        tabs.addTab(songs_tab, "Треки")

        # --- Artists tab ---
        artists_tab = QWidget()
        at = QVBoxLayout(artists_tab)
        row = QHBoxLayout()
        self.artist_query = QLineEdit()
        self.artist_query.setPlaceholderText("Поиск артиста...")
        self.artist_query.returnPressed.connect(self._search_artists)
        btn = QPushButton("Найти")
        btn.clicked.connect(self._search_artists)
        row.addWidget(self.artist_query, 1)
        row.addWidget(btn)
        at.addLayout(row)
        self.artist_results = QListWidget()
        self.artist_results.itemDoubleClicked.connect(self._add_artist_seed)
        at.addWidget(self.artist_results, 1)
        add_artist = QPushButton("Добавить артиста в радио")
        add_artist.clicked.connect(self._add_artist_seed)
        at.addWidget(add_artist)
        tabs.addTab(artists_tab, "Артисты")

        # --- Genres tab ---
        genres_tab = QWidget()
        gt = QVBoxLayout(genres_tab)
        gt.addWidget(QLabel("Жанры и настроения (из YouTube Music)"))
        self.genre_category = QComboBox()
        self.genre_category.currentIndexChanged.connect(self._on_genre_category_changed)
        gt.addWidget(self.genre_category)
        self.genre_playlists = QListWidget()
        self.genre_playlists.itemDoubleClicked.connect(self._add_genre_seed)
        gt.addWidget(self.genre_playlists, 1)
        add_genre = QPushButton("Добавить жанр/плейлист в радио")
        add_genre.clicked.connect(self._add_genre_seed)
        gt.addWidget(add_genre)
        tabs.addTab(genres_tab, "Жанры и настроения")

        # --- Selected seeds ---
        right = QGroupBox("Выбранные затравки")
        rl = QVBoxLayout(right)
        self.seed_list = SeedListWidget()
        rl.addWidget(self.seed_list, 1)
        btns = QHBoxLayout()
        remove_btn = QPushButton("Удалить")
        remove_btn.clicked.connect(self._remove_seed)
        clear_btn = QPushButton("Очистить")
        clear_btn.clicked.connect(self._clear_seeds)
        btns.addWidget(remove_btn)
        btns.addWidget(clear_btn)
        rl.addLayout(btns)
        hint = QLabel("Совет: смешайте 2-5 затравок для лучшего результата.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#666; font-size:11px;")
        rl.addWidget(hint)
        top.addWidget(right, 1)
        lay.addLayout(top, 1)

        # bottom buttons
        bottom = QHBoxLayout()
        self.status = QLabel("")
        self.status.setStyleSheet("color:#666;")
        bottom.addWidget(self.status, 1)
        self.start_btn = QPushButton("Запустить радио")
        self.start_btn.setDefault(True)
        self.start_btn.clicked.connect(self.accept)
        cancel = QPushButton("Отмена")
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        bottom.addWidget(self.start_btn)
        lay.addLayout(bottom)

    def seeds(self) -> list[RadioSeed]:
        return list(self._seeds)

    def _refresh_seeds(self) -> None:
        self.seed_list.set_seeds(self._seeds)
        self.start_btn.setEnabled(bool(self._seeds))

    def _add_seed(self, seed: RadioSeed) -> None:
        if not seed.seed_id:
            return
        if any(s.kind == seed.kind and s.seed_id == seed.seed_id for s in self._seeds):
            self.status.setText("Эта затравка уже добавлена")
            return
        self._seeds.append(seed)
        self._refresh_seeds()
        self.status.setText(f"Добавлено: {seed.title}")

    def _remove_seed(self) -> None:
        seed = self.seed_list.selected_seed()
        if not seed:
            return
        self._seeds = [
            s
            for s in self._seeds
            if not (s.kind == seed.kind and s.seed_id == seed.seed_id)
        ]
        self._refresh_seeds()

    def _clear_seeds(self) -> None:
        self._seeds = []
        self._refresh_seeds()

    # songs
    def _search_songs(self) -> None:
        q = self.song_query.text().strip()
        if not q:
            return
        self.status.setText("Ищу треки...")
        self._song_worker = SearchWorker(self.service, q)
        self._song_worker.finished.connect(self._on_songs_found)
        self._song_worker.start()

    def _on_songs_found(self, result) -> None:
        self.song_results.clear()
        self._song_results = []
        if isinstance(result, Exception):
            self.status.setText(f"Ошибка поиска: {result}")
            return
        for song in result:
            if not isinstance(song, Song):
                continue
            self._song_results.append(song)
            text = f"{song.title} — {song.artists}" + (
                f" ({song.duration})" if song.duration else ""
            )
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, song)
            self.song_results.addItem(item)
        self.status.setText(f"Найдено треков: {len(self._song_results)}")

    def _add_song_seed(self) -> None:
        item = self.song_results.currentItem()
        if not item:
            return
        song = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(song, Song):
            return
        self._add_seed(
            RadioSeed(
                kind="song",
                seed_id=song.video_id,
                title=song.title,
                subtitle=song.artists,
            )
        )

    # artists
    def _search_artists(self) -> None:
        q = self.artist_query.text().strip()
        if not q:
            return
        self.status.setText("Ищу артистов...")
        self._artist_worker = _ArtistSearchWorker(self.service, q)
        self._artist_worker.finished.connect(self._on_artists_found)
        self._artist_worker.start()

    def _on_artists_found(self, result) -> None:
        self.artist_results.clear()
        self._artist_results = []
        if isinstance(result, Exception):
            self.status.setText(f"Ошибка поиска: {result}")
            return
        for a in result:
            if not isinstance(a, dict):
                continue
            self._artist_results.append(a)
            name = a.get("name") or "?"
            sub = a.get("subtitle") or "Артист"
            item = QListWidgetItem(f"{name} — {sub}")
            item.setData(Qt.ItemDataRole.UserRole, a)
            self.artist_results.addItem(item)
        self.status.setText(f"Найдено артистов: {len(self._artist_results)}")

    def _add_artist_seed(self) -> None:
        item = self.artist_results.currentItem()
        if not item:
            return
        a = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(a, dict):
            return
        self._add_seed(
            RadioSeed(
                kind="artist",
                seed_id=str(a.get("browse_id", "")),
                title=str(a.get("name", "")),
                subtitle="Артист",
            )
        )

    # genres/moods
    def _load_genres(self) -> None:
        self.status.setText("Загружаю жанры...")
        self._genre_worker = _MoodCategoriesWorker(self.service)
        self._genre_worker.finished.connect(self._on_genres_loaded)
        self._genre_worker.start()

    def _on_genres_loaded(self, result) -> None:
        self.genre_category.clear()
        self._mood_categories = {}
        if isinstance(result, Exception):
            self.status.setText(f"Жанры недоступны: {result}")
            return
        self._mood_categories = result if isinstance(result, dict) else {}
        # flatten categories: section -> list of {title, params}
        for section, items in self._mood_categories.items():
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                title = item.get("title") or "?"
                params = item.get("params") or ""
                if not params:
                    continue
                label = f"{section}: {title}"
                self.genre_category.addItem(
                    label, {"title": title, "params": params, "section": section}
                )
        self.status.setText(
            "Жанры загружены" if self.genre_category.count() else "Жанры не найдены"
        )

    def _on_genre_category_changed(self, _index: int) -> None:
        data = self.genre_category.currentData()
        if not isinstance(data, dict) or not data.get("params"):
            self.genre_playlists.clear()
            return
        params = str(data["params"])
        self.status.setText("Загружаю плейлисты жанра...")
        self._playlists_worker = _MoodPlaylistsWorker(self.service, params)
        self._playlists_worker.finished.connect(self._on_mood_playlists_loaded)
        self._playlists_worker.start()

    def _on_mood_playlists_loaded(self, result) -> None:
        self.genre_playlists.clear()
        self._mood_playlists = []
        if isinstance(result, Exception):
            self.status.setText(f"Ошибка: {result}")
            return
        for p in result if isinstance(result, list) else []:
            if not isinstance(p, dict):
                continue
            pid = p.get("playlistId") or ""
            title = p.get("title") or "?"
            if not pid:
                continue
            self._mood_playlists.append(p)
            item = QListWidgetItem(title)
            item.setData(Qt.ItemDataRole.UserRole, p)
            self.genre_playlists.addItem(item)
        self.status.setText(f"Плейлистов: {len(self._mood_playlists)}")

    def _add_genre_seed(self) -> None:
        item = self.genre_playlists.currentItem()
        cat = self.genre_category.currentData()
        if item is None and isinstance(cat, dict) and cat.get("params"):
            # allow adding category itself? no playlist id; skip
            self.status.setText("Выберите плейлист жанра")
            return
        if not item:
            return
        p = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(p, dict):
            return
        pid = str(p.get("playlistId") or "")
        title = str(p.get("title") or "")
        subtitle = (
            str((cat or {}).get("title") or "Жанр/настроение")
            if isinstance(cat, dict)
            else "Жанр/настроение"
        )
        if not pid:
            return
        self._add_seed(
            RadioSeed(kind="genre", seed_id=pid, title=title, subtitle=subtitle)
        )


def first_artist_name(song) -> str:
    """Первый автор из строки исполнителей («A, B» -> «A»)."""
    raw = str(getattr(song, "artists", "") or getattr(song, "artist", "") or "").strip()
    if not raw:
        return ""
    return raw.split(",")[0].strip()


def pick_artist_match(artists: list, name: str):
    """Точное совпадение имени (без регистра) приоритетнее первого результата."""
    want = name.casefold().strip()
    fallback = None
    for a in artists or []:
        if not isinstance(a, dict) or not a.get("browse_id"):
            continue
        if fallback is None:
            fallback = a
        if str(a.get("name", "")).casefold().strip() == want:
            return a
    return fallback


def subs_match(a: dict, b: dict) -> bool:
    """Одна подписка? Источник тот же, и (id совпали) или (имена совпали)."""
    if str(a.get("source") or "youtube") != str(b.get("source") or "youtube"):
        return False
    ia, ib = str(a.get("id") or "").strip(), str(b.get("id") or "").strip()
    if ia and ib:
        return ia == ib
    return (
        str(a.get("name") or "").strip().casefold()
        == str(b.get("name") or "").strip().casefold()
    )


def song_author_sub(song):
    """Подписка из трека: {source, name, id}; None, если автора нет."""
    name = first_artist_name(song)
    if not name:
        return None
    source = "rutube" if getattr(song, "source", "") == "rutube" else "youtube"
    sid = (
        str(getattr(song, "author_id", "") or "").strip() if source == "rutube" else ""
    )
    return {"source": source, "name": name, "id": sid}


def toggle_author_subscription(subs: list, sub: dict):
    """(новый список, добавлен ли). Повторный вызов тем же автором — отписка."""
    out = []
    removed = False
    for s in subs or []:
        if isinstance(s, dict) and subs_match(s, sub):
            removed = True
            continue
        out.append(s)
    if removed:
        return out, False
    return out + [dict(sub)], True


def parse_author_subscriptions(text) -> list:
    try:
        data = json.loads(text) if text else []
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    return [s for s in data if isinstance(s, dict) and (s.get("name") or s.get("id"))]


def interleave_author_tracks(per_author: list) -> list:
    """Круговая выдача по авторам: 1-й трек каждого, затем 2-й и т.д."""
    out = []
    idx = 0
    active = True
    while active:
        active = False
        for tracks in per_author:
            if idx < len(tracks):
                out.append(tracks[idx])
                active = True
        idx += 1
    return out


class _SubscriptionsWorker(QThread):
    """Свежие треки подписок: по лимиту от каждого автора, вперемешку."""

    finished = pyqtSignal(object)

    def __init__(self, service, subs: list) -> None:
        super().__init__()
        self.service = service
        self.subs = list(subs or [])

    def _fetch(self, sub: dict) -> list:
        name = str(sub.get("name") or "")
        if str(sub.get("source") or "youtube") == "rutube":
            sid = str(sub.get("id") or "").strip()
            if sid:
                return rutube_author_songs(sid, limit=8)
            return filter_songs_by_author_name(rutube_search(name, limit=8), name)
        sid = str(sub.get("id") or "").strip()
        if not sid and self.service is not None:
            match = pick_artist_match(self.service.search_artists(name), name)
            sid = str(match["browse_id"]) if match else ""
        if not sid or self.service is None:
            return []
        return self.service.get_artist_seed_tracks(sid, limit=8)

    def run(self) -> None:
        per_author = []
        ok = 0
        for sub in self.subs:
            try:
                tracks = self._fetch(sub)
            except Exception:
                continue
            if tracks:
                per_author.append(tracks)
                ok += 1
        self.finished.emit((interleave_author_tracks(per_author), ok))


import re

AK_BASE = "https://audiokniga-online.ru"
AK_GENRES = [
    ("Фантастика", "/fantastika/"),
    ("Фэнтези", "/fjentezi/"),
    ("Попаданцы", "/popadancy/"),
    ("Детективы", "/detektivy/"),
    ("Романы", "/roman/"),
    ("Ужасы и мистика", "/uzhasy-mistika/"),
    ("Приключения", "/prikljuchenija/"),
    ("Классика", "/klasika/"),
    ("История", "/istorija/"),
]
AK_COLLECTIONS = [
    ("S.T.A.L.K.E.R.", "/podborki/stalker/"),
    ("S-T-I-K-S", "/stiks/"),
    ("Страшные рассказы", "/podborki/strashnye-rasskazy/"),
    ("Истории про деревню", "/collections/7-istorii-pro-derevnju"),
    ("Постапокалипсис", "/collections/11-postapokalipsis"),
]
AK_SECTIONS = AK_GENRES + AK_COLLECTIONS


def _ak_strip_tags(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()


def _ak_links_text(segment: str) -> str:
    names = [
        _ak_strip_tags(n) for n in re.findall(r"<a[^>]*>(.*?)</a>", segment or "", re.S)
    ]
    return ", ".join(n for n in names if n)


def parse_ak_playlist(text: str, base: str = AK_BASE) -> list:
    from urllib.parse import urljoin

    try:
        data = json.loads(text)
    except Exception:
        return []
    out = []
    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            f = str(item.get("file") or "").strip()
            if not f:
                continue
            out.append(
                {
                    "title": str(item.get("title") or f"Глава {len(out) + 1}"),
                    "file": urljoin(base.rstrip("/") + "/", f),
                }
            )
    return out


def parse_ak_book_page(html: str):
    from urllib.parse import urljoin

    if not html:
        return None
    pl_m = re.search(r"file\s*:\s*[\"']([^\"']*playlist[^\"']*)[\"']", html)
    if not pl_m:
        return None
    title_m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S)

    def meta(label: str) -> str:
        m = re.search(re.escape(label) + r":\s*</span>", html)
        if not m:
            return ""
        rest = html[m.end() :]
        nxt = re.search(r"<span[^>]*>\s*\w+:</span>", rest)
        end = nxt.start() if nxt else len(rest)
        li = rest.find("</li>")
        if 0 <= li < end:
            end = li
        return rest[:end]

    dur_m = re.search(r"Время:\s*</span>\s*([^<\n]+)", html)

    # Обложка книги — первая data-src ПОСЛЕ заголовка: до него в разметке
    # стоит сайдбар «популярное» с чужими обложками.
    cover_m = (
        re.search(r'data-src="(/uploads/[^"]+)"', html[title_m.end() :])
        if title_m
        else None
    )
    return {
        "title": _ak_strip_tags(title_m.group(1)) if title_m else "",
        "playlist_url": urljoin(AK_BASE + "/", pl_m.group(1)),
        "author": _ak_links_text(meta("Автор")) or _ak_strip_tags(meta("Автор")),
        "narrator": _ak_links_text(meta("Читает")) or _ak_strip_tags(meta("Читает")),
        "duration": _ak_strip_tags(dur_m.group(1)) if dur_m else "",
        "genres": _ak_strip_tags(meta("Жанр")),
        "series": _ak_links_text(meta("Цикл")),
        "cover": urljoin(AK_BASE + "/", cover_m.group(1)) if cover_m else "",
    }


def parse_ak_listing(html: str, limit: int = 30) -> list:
    from urllib.parse import urljoin

    songs = []
    for chunk in re.split(r'<div class="short-item">', html or "")[1:]:
        tm = re.search(
            r'<a class="short-title[^"]*" href="([^"]+)">(.*?)</a>', chunk, re.S
        )
        if not tm:
            continue
        url = tm.group(1)
        cm = re.search(r'data-src="([^"]+)"', chunk)
        dm = re.search(r'fa-clock-o"></span>([^<]+)<', chunk)
        am = re.search(r'xfsearch/avtor/[^"]*">(.*?)</a>', chunk, re.S)
        nm = re.search(r'xfsearch/ispolnitel/[^"]*">(.*?)</a>', chunk, re.S)
        songs.append(
            Song(
                video_id=f"akbook:{url}",
                title=_ak_strip_tags(tm.group(2)) or url,
                artists=_ak_strip_tags(am.group(1)) if am else "",
                album=_ak_strip_tags(nm.group(1)) if nm else "",
                duration=_ak_strip_tags(dm.group(1)) if dm else "",
                thumbnail=urljoin(AK_BASE + "/", cm.group(1)) if cm else None,
                source="audiokniga",
                source_url=url,
            )
        )
        if len(songs) >= limit:
            break
    return songs


def ak_fetch_text(url: str) -> str:
    resp = http_session().get(
        url, headers={"User-Agent": "Mozilla/5.0"}, timeout=(8, 20)
    )
    resp.raise_for_status()
    return resp.text


def ak_listing_songs(url: str, limit: int = 30) -> list:
    return parse_ak_listing(ak_fetch_text(url), limit)


def ak_search_songs(query: str, limit: int = 30) -> list:
    """Поиск книг по автору (поле avtor) и по полному тексту; дедуп по URL книги."""
    from urllib.parse import quote

    q = (query or "").strip()
    if not q:
        return []
    enc = quote(q, safe="")
    out = []
    seen = set()
    for url in (
        f"{AK_BASE}/xfsearch/avtor/{enc}/",
        f"{AK_BASE}/index.php?do=search&subaction=search&story={enc}",
    ):
        try:
            songs = parse_ak_listing(ak_fetch_text(url), limit)
        except Exception:
            continue
        for s in songs:
            if s.video_id not in seen:
                seen.add(s.video_id)
                out.append(s)
        if len(out) >= limit:
            break
    return out[:limit]


def ak_book_chapters(url: str):
    meta = parse_ak_book_page(ak_fetch_text(url))
    if meta is None:
        return None, []
    raw = parse_ak_playlist(ak_fetch_text(meta["playlist_url"]), AK_BASE)
    songs = [
        Song(
            video_id=ch["file"],
            title=ch["title"],
            artists=meta["author"],
            album=meta["title"] or url,
            duration="",
            thumbnail=meta["cover"] or None,
            source="audiokniga",
            source_url=ch["file"],
        )
        for ch in raw
    ]
    return meta, songs


def _ak_prog_entry(raw) -> list:
    """[глава, позиция мс, метка времени мс, название книги] из сырого значения."""
    if not isinstance(raw, (list, tuple)):
        return [0, 0, 0, ""]

    def _int(i):
        try:
            return int(raw[i])
        except Exception:
            return 0

    title = str(raw[3]) if len(raw) > 3 else ""
    return [_int(0), _int(1), _int(2), title]


def normalize_ak_progress(data) -> dict:
    if not isinstance(data, dict):
        return {}
    return {str(k): _ak_prog_entry(v) for k, v in data.items()}


def parse_ak_progress(text) -> dict:
    try:
        data = json.loads(text) if text else {}
    except Exception:
        return {}
    return normalize_ak_progress(data)


def ak_progress_update(
    progress: dict,
    book_url: str,
    chapter_idx: int,
    position_ms: int,
    cap: int = 20,
    ts: int = 0,
    title: str = "",
) -> dict:
    out = normalize_ak_progress(progress)
    stamp = int(ts) or int(time.time() * 1000)
    out[book_url] = [int(chapter_idx), int(position_ms), stamp, str(title or "")]
    while len(out) > cap:
        out.pop(next(iter(out)))
    return out


def merge_ak_progress(local, remote) -> dict:
    """LWW по книге: побеждает запись со свежей меткой времени (при равной — большая позиция)."""
    merged = normalize_ak_progress(remote)
    for k, v in normalize_ak_progress(local).items():
        old = merged.get(k)
        if old is None or (v[2], v[1], v[0]) >= (old[2], old[1], old[0]):
            merged[k] = v
    return merged


class _AkListingWorker(QThread):
    finished = pyqtSignal(object)

    def __init__(self, url: str) -> None:
        super().__init__()
        self.url = url

    def run(self) -> None:
        try:
            self.finished.emit((self.url, ak_listing_songs(self.url)))
        except Exception as exc:
            self.finished.emit((self.url, exc))


class _AkBookWorker(QThread):
    finished = pyqtSignal(object)

    def __init__(self, url: str) -> None:
        super().__init__()
        self.url = url

    def run(self) -> None:
        try:
            self.finished.emit((self.url, ak_book_chapters(self.url)))
        except Exception as exc:
            self.finished.emit((self.url, exc))


class _AkSearchWorker(QThread):
    finished = pyqtSignal(object)

    def __init__(self, query: str) -> None:
        super().__init__()
        self.query = query

    def run(self) -> None:
        try:
            self.finished.emit((self.query, ak_search_songs(self.query)))
        except Exception as exc:
            self.finished.emit((self.query, exc))


class _ArtistTracksWorker(QThread):
    """Треки автора по имени: поиск артиста -> browse_id -> get_artist."""

    finished = pyqtSignal(object)

    def __init__(self, service: YTMusicService, name: str) -> None:
        super().__init__()
        self.service = service
        self.name = name

    def run(self) -> None:
        try:
            match = pick_artist_match(self.service.search_artists(self.name), self.name)
            if match is None:
                self.finished.emit((self.name, []))
                return
            tracks = self.service.get_artist_seed_tracks(
                str(match["browse_id"]), limit=50
            )
            self.finished.emit((self.name, tracks))
        except Exception as exc:
            self.finished.emit((self.name, exc))


class _RutubeArtistWorker(QThread):
    """Видео автора Rutube по id (person), без id — поиск по имени с фильтром."""

    finished = pyqtSignal(object)

    def __init__(self, author_id: str, name: str) -> None:
        super().__init__()
        self.author_id = author_id
        self.name = name

    def run(self) -> None:
        try:
            if self.author_id:
                tracks = rutube_author_songs(self.author_id, limit=30)
            else:
                tracks = filter_songs_by_author_name(
                    rutube_search(self.name, limit=30), self.name
                )
            self.finished.emit((self.name, tracks))
        except Exception as exc:
            self.finished.emit((self.name, exc))


class _ArtistSearchWorker(QThread):
    finished = pyqtSignal(object)

    def __init__(self, service: YTMusicService, query: str) -> None:
        super().__init__()
        self.service = service
        self.query = query

    def run(self) -> None:
        try:
            self.finished.emit(self.service.search_artists(self.query))
        except Exception as exc:
            self.finished.emit(exc)


class _MoodCategoriesWorker(QThread):
    finished = pyqtSignal(object)

    def __init__(self, service: YTMusicService) -> None:
        super().__init__()
        self.service = service

    def run(self) -> None:
        try:
            self.finished.emit(self.service.get_mood_categories())
        except Exception as exc:
            self.finished.emit(exc)


class _MoodPlaylistsWorker(QThread):
    finished = pyqtSignal(object)

    def __init__(self, service: YTMusicService, params: str) -> None:
        super().__init__()
        self.service = service
        self.params = params

    def run(self) -> None:
        try:
            self.finished.emit(self.service.get_mood_playlists(self.params))
        except Exception as exc:
            self.finished.emit(exc)


class VideoCanvas(QWidget):
    """Видео-полотно: рисует кадры из QVideoSink через QPainter.

    QVideoWidget в этом окружении получает кадры, но не показывает их на экране.
    Здесь каждый кадр превращается в QImage и рисуется обычным QWidget-ом.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setStyleSheet("VideoCanvas { border: 1px solid rgba(255,255,255,0.12); }")
        self._mpv_target: Optional[QWidget] = None
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(80)
        self._resize_timer.timeout.connect(self._apply_target_geometry)
        self._image = QImage()
        self._frames = 0
        self._aspect = Qt.AspectRatioMode.KeepAspectRatio
        self._sink = QVideoSink() if _HAS_MULTIMEDIA else None
        if self._sink is not None:
            self._sink.videoFrameChanged.connect(self.set_frame)

    def videoSink(self) -> Optional["QVideoSink"]:
        return self._sink

    def setAspectRatioMode(self, mode) -> None:
        self._aspect = mode

    def set_frame(self, frame) -> None:
        try:
            image = frame.toImage()
            if image.isNull():
                return
            self._image = image.copy()
            self._frames += 1
            self.update()
        except Exception as exc:
            log_video(f"video frame error: {type(exc).__name__}: {exc}")

    def clear_frame(self) -> None:
        self._image = QImage()
        self.update()

    def mpv_target(self) -> QWidget:
        """Нативное дочернее окно, в которое mpv выводит картинку."""
        if self._mpv_target is None:
            self._mpv_target = QWidget(self)
            self._mpv_target.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
            self._mpv_target.setStyleSheet("background: black;")
            self._mpv_target.setGeometry(self.rect())
            self._mpv_target.show()
        return self._mpv_target

    def hide_mpv(self) -> None:
        """Ничего не делаем: после hide() Qt не показывает это окно снова.

        Картинку прячет сам VideoCanvas (он скрывается целиком), а окно вывода
        mpv остаётся готовым к следующему запуску.
        """

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        # не дёргаем окно mpv на каждый пиксель анимации разворота
        if self._mpv_target is not None:
            self._resize_timer.start()

    def _apply_target_geometry(self) -> None:
        if self._mpv_target is not None:
            self._mpv_target.setGeometry(self.rect())

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#000000"))
        if not self._image.isNull():
            scaled = self._image.scaled(
                self.size(),
                self._aspect,  # type: ignore[arg-type]
                Qt.TransformationMode.SmoothTransformation,
            )
            painter.drawImage(
                (self.width() - scaled.width()) // 2,
                (self.height() - scaled.height()) // 2,
                scaled,
            )
        painter.end()


class MpvEngine(QObject):
    """Управляет mpv через IPC: встраивает видео в окно и слушает события."""

    position_changed = pyqtSignal(int)
    duration_changed = pyqtSignal(int)
    audio_params_changed = pyqtSignal(int)  # число каналов источника
    playing_changed = pyqtSignal(bool)
    loaded = pyqtSignal()
    finished = pyqtSignal()
    stopped = pyqtSignal()  # ручной stop (меню mpv): не конец файла, без автоперехода
    failed = pyqtSignal(str)
    metadata_changed = pyqtSignal(str)  # icy-title интернет-радио
    surround_unavailable = pyqtSignal(int)  # устройство не дало 6 каналов
    playlist_pos_changed = pyqtSignal(int)  # какой файл плейлиста играет
    buffering_changed = pyqtSignal(bool)  # mpv ждёт данных (paused-for-cache)
    audio_exhausted = pyqtSignal(int)  # gen: аудиопоток мёртв, нужен свежий URL
    hwdec_changed = pyqtSignal(str)  # hwdec-current после file-loaded

    _PIPE_COUNTER = 0

    def __init__(self, target: QWidget, parent=None, config_dir: str = "") -> None:
        super().__init__(parent)
        self._target = target
        self._config_dir = config_dir
        self._process = None
        self._job = None
        self._has_media = False
        self._idle_quitting = False
        self._socket: Optional[QLocalSocket] = None
        self._buffer = b""
        self._pipe = ""
        self._duration_ms = 0
        self._position_ms = 0
        self._video_cache_end: float | None = None
        self._source_channels = 0
        self._audio_codec = ""
        self._video_w = 0
        self._video_h = 0
        self._hwdec_current = ""
        self._requested_channels = ""
        self._pending_audio = ""
        self._audio_gen = 0
        self._audio_retries = 0
        self._audio_verify_gen = -1
        self._audio_via_option = False
        self._default_user_agent = ""
        self._default_referrer = ""
        self._custom_ua = False
        self._custom_referrer = False
        self._paused = False
        self._muted = False
        self._volume = 80
        self._pending = ""
        self._ended = False
        self._load_pending = False  # loadfile replace: end-file stop старого файла
        self._stopping = False  # наш stop_media: end-file stop без сигнала UI
        self._entry_id: Optional[int] = None  # playlist_entry_id текущего файла
        self._entry_pending = False  # loadfile отправлен, ответ с entry id ещё нет
        self._queue: list[list] = []
        self._retries = 0
        self._poll = QTimer(self)
        self._poll.setInterval(500)
        self._poll.timeout.connect(self._request_status)
        self._connect_timer = QTimer(self)
        self._connect_timer.setSingleShot(True)
        self._connect_timer.timeout.connect(self._try_connect)
        self._process_watch = QTimer(self)
        self._process_watch.setInterval(2000)
        self._process_watch.timeout.connect(self._check_process)
        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.setInterval(30000)
        self._idle_timer.timeout.connect(self._on_idle_timeout)

    # ----- жизненный цикл -----
    def start(self) -> bool:
        if self._process is not None:
            if self._process.poll() is None:
                return True
            self._process = None  # процесс умер - запускаем заново
            _close_job_object(getattr(self, "_job", None))
            self._job = None
        exe = _find_mpv()
        if not exe:
            log_video("mpv not found")
            return False
        MpvEngine._PIPE_COUNTER += 1
        self._pipe = f"ytmw_mpv_{os.getpid()}_{MpvEngine._PIPE_COUNTER}"
        hwnd = int(self._target.winId()) if self._target is not None else None
        rtx = hwnd is not None and rtx_prefs_enabled()
        args = mpv_launch_args(
            exe, hwnd, "\\\\.\\pipe\\" + self._pipe, self._volume, rtx=rtx
        )
        if self._config_dir:
            args.append(f"--config-dir={self._config_dir}")
        env = rife_runtime_env()
        try:
            self._process = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                creationflags=_hidden_process_flags(),
            )
        except Exception as exc:
            log_video(f"mpv launch failed: {exc}")
            self._process = None
            return False
        log_video(f"mpv started pid={self._process.pid} pipe={self._pipe}")
        self._job = _assign_to_job_object(self._process.pid)
        self._retries = 0
        self._process_watch.start()
        self._try_connect()
        return True

    def _try_connect(self) -> None:
        if self._process is None:
            return
        if self._socket is not None:
            self._socket.deleteLater()
        self._socket = QLocalSocket(self)
        self._socket.connected.connect(self._on_connected)
        self._socket.readyRead.connect(self._on_ready)
        self._socket.errorOccurred.connect(self._on_socket_error)
        self._socket.connectToServer(self._pipe)
        if not self._socket.waitForConnected(100):
            self._retries += 1
            if self._retries < 50:
                self._connect_timer.start(100)
            else:
                log_video("mpv IPC connect timeout")
                self.failed.emit("mpv IPC не подключился")

    def _on_connected(self) -> None:
        log_video("mpv IPC connected")
        queued, self._queue = self._queue, []
        for command in queued:
            self._send(command)
        self._poll.start()
        # ошибки потоков (403/EOF/реколнект) — в video.log, иначе они невидимы
        self._send(["request_log_messages", "warn"])
        # запоминаем значения по умолчанию, чтобы вернуть их после IPTV-заголовков
        self._send(["get_property", "user-agent"], request_id=20)
        self._send(["get_property", "referrer"], request_id=21)

    def _on_socket_error(self, _error) -> None:
        if self._process is not None and not self._poll.isActive():
            return  # ещё стартуем, ретраи продолжаются
        log_video("mpv IPC socket error")

    def _check_process(self) -> None:
        """Сторожок: mpv мог упасть - сообщаем наверх, чтобы канал перезапустился."""
        process = self._process
        if process is None:
            self._process_watch.stop()
            return
        code = process.poll()
        if code is None:
            return
        log_video(f"mpv process exited code={code}")
        self._process_watch.stop()
        self._poll.stop()
        idle_timer = getattr(self, "_idle_timer", None)
        if idle_timer is not None:
            idle_timer.stop()
        self._process = None
        _close_job_object(getattr(self, "_job", None))
        self._job = None
        if self._socket is not None:
            self._socket.deleteLater()
            self._socket = None
        if getattr(self, "_idle_quitting", False):
            # штатный выход простаивающего движка — не авария
            self._idle_quitting = False
            log_video("mpv idle-quit завершён")
        else:
            self.failed.emit(f"mpv завершился (код {code})")

    def is_running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def stop(self) -> None:
        self._poll.stop()
        self._connect_timer.stop()
        self._process_watch.stop()
        idle_timer = getattr(self, "_idle_timer", None)
        if idle_timer is not None:
            idle_timer.stop()
        if self._socket is not None:
            self._send(["quit"])
            self._socket.flush()
            self._socket.disconnectFromServer()
            self._socket.deleteLater()
            self._socket = None
        if self._process is not None:
            with contextlib.suppress(Exception):
                self._process.terminate()
            with contextlib.suppress(Exception):
                self._process.wait(2000)
            self._process = None
        _close_job_object(getattr(self, "_job", None))
        self._job = None
        self._buffer = b""
        self._duration_ms = 0
        self._position_ms = 0

    def set_subtitles(self, ass_text: str) -> None:
        """Подключает ASS-субтитры: их рисует сам mpv через libass."""
        if not ass_text.strip():
            self.clear_subtitles()
            return
        path = _app_data_dir() / "subtitles.ass"
        try:
            path.write_text(ass_text, encoding="utf-8")
        except OSError:
            return
        self._send(["sub-remove"])
        self._send(["sub-add", str(path), "select"])
        self._send(["set_property", "sub-visibility", True])
        log_video("mpv subtitles loaded")

    def clear_subtitles(self) -> None:
        self._send(["sub-remove"])
        self._send(["set_property", "sub-visibility", False])

    def clear_playlist(self) -> None:
        """Убирает добавленные треки; текущий файл остаётся."""
        self._send(["playlist-clear"])

    def stop_media(self) -> None:
        """Останавливает текущий файл, не завершая процесс mpv."""
        self._stopping = True
        self._load_pending = False
        self._send(["stop"])
        self._position_ms = 0
        self._duration_ms = 0
        self._audio_gen = getattr(self, "_audio_gen", 0) + 1
        self._mark_media_idle()

    def _mark_media_idle(self) -> None:
        """Медиа нет: через 30 с простаивающий процесс завершится сам.

        Аудио- и видео-движки живут отдельно; без этого после сессии
        аудио+видео остаются два mpv (второй простаивает с памятью и
        удерживает устройство). Быстрые переключения успевают за 30 с.
        """
        self._has_media = False
        timer = getattr(self, "_idle_timer", None)
        if timer is not None:
            timer.start()

    def _on_idle_timeout(self) -> None:
        if getattr(self, "_has_media", False) or getattr(self, "_idle_quitting", False):
            return
        process = self._process
        if process is None or process.poll() is not None:
            return
        log_video("mpv idle timeout: quit")
        self._idle_quitting = True
        with contextlib.suppress(Exception):
            process.terminate()

    def _verify_audio(self, gen: int) -> None:
        """Проверка audio-add: дорожка должна появиться в track-list.

        audio-add асинхронна; если внешний аудиопоток не открылся
        (завис/403 у компаньона), раньше это никто не замечал и ролик
        играл без звука до конца. Ответ track-list придёт с id=81.
        """
        if gen != getattr(self, "_audio_gen", 0) or not self._pending_audio:
            return
        self._audio_verify_gen = gen
        self._send(["get_property", "track-list"], request_id=81)

    def _on_audio_verify_reply(self, tracks: list) -> None:
        if getattr(self, "_audio_verify_gen", -1) != getattr(self, "_audio_gen", 0):
            return  # ответ прошлой загрузки
        audios = [t for t in tracks if isinstance(t, dict) and t.get("type") == "audio"]
        if any(t.get("selected") for t in audios):
            self._audio_ok = True
            self._release_audio_start()
            log_video("audio-add verified: audio track present")
            return
        if audios and audios[0].get("id") is not None:
            # дорожка есть, но не выбрана: mpv мог не сделать её выбранной
            log_video("audio track present but not selected: set aid")
            self._send(["set_property", "aid", audios[0].get("id")])
            self._audio_ok = True
            self._release_audio_start()
            return
        if not self._pending_audio:
            return
        retries = int(getattr(self, "_audio_retries", 0))
        if retries < 4:
            self._audio_retries = retries + 1
            log_video(f"audio-add retry {self._audio_retries}/4 (no audio track)")
            self._send(["audio-add", self._pending_audio, "select"])
            gen = getattr(self, "_audio_gen", 0)
            delay = (1800, 2200, 2600, 3000)[min(self._audio_retries - 1, 3)]
            QTimer.singleShot(delay, lambda: self._verify_audio(gen))
            return
        # запасной компаньон с другого хоста (предзагружен в фоне) — сразу, без резолва
        alts = [
            u
            for u in self.__dict__.get("_audio_alts", [])
            if u and u != self._pending_audio
        ]
        if alts:
            alt = alts[0]
            self._audio_alts = alts[1:]
            self._pending_audio = alt
            self._audio_retries = 0
            self._audio_ok = False
            log_video("audio-add alt companion failover")
            self._send(["audio-add", alt, "select"])
            gen = getattr(self, "_audio_gen", 0)
            QTimer.singleShot(1800, lambda: self._verify_audio(gen))
            return
        # URL мог протухнуть (подпись/429): шансы на свежий аудиопоток
        refreshes = int(getattr(self, "_audio_refreshes", 0))
        gen = getattr(self, "_audio_gen", 0)
        if refreshes < 2:
            self._audio_refreshes = refreshes + 1
            self._audio_retries = 0
            log_video("audio-add exhausted: requesting fresh audio URL")
            try:
                sig = getattr(self, "audio_exhausted", None)
                if sig is not None:
                    sig.emit(gen)
            except Exception:
                pass
            QTimer.singleShot(6000, lambda: self._verify_audio(gen))
            return
        if getattr(self, "_audio_failed_gen", -1) == gen:
            return
        self._audio_failed_gen = gen
        self._release_audio_start()
        log_video("audio-add failed: no audio track after retries")
        self.failed.emit("mpv: аудио не загрузилось")

    # ----- команды -----
    def _send(self, command: list, request_id: Optional[int] = None) -> None:
        if (
            self._socket is None
            or not self._socket.isValid()
            or self._socket.state() != QLocalSocket.LocalSocketState.ConnectedState
        ):
            # IPC ещё не поднялся: команды выполним после подключения
            if len(self._queue) < 50:
                self._queue.append(command)
            return
        payload: dict = {"command": command}
        if request_id is not None:
            payload["request_id"] = request_id
        self._socket.write(json.dumps(payload).encode("utf-8") + b"\n")

    def load(
        self,
        source: str,
        audio_source: str = "",
        headers: Optional[list] = None,
        append: bool = False,
    ) -> None:
        self._has_media = True
        idle_timer = getattr(self, "_idle_timer", None)
        if idle_timer is not None:
            idle_timer.stop()
        if not append:
            self._load_pending = True
            self._stopping = False
            self._entry_pending = True
        self._audio_gen = getattr(self, "_audio_gen", 0) + 1
        self._audio_retries = 0
        self._audio_ok = False
        self._audio_refreshes = 0
        self._audio_failed_gen = -1
        self._audio_verify_last = 0.0
        self._video_cache_end = None
        self._audio_via_option = bool(audio_source and not append)
        header_list = [str(header) for header in (headers or [])]
        has_ua = any(h.lower().startswith("user-agent:") for h in header_list)
        has_ref = any(
            h.lower().startswith(("referer:", "referrer:")) for h in header_list
        )
        if not append:
            if not has_ua and self._custom_ua:
                # вернуть UA по умолчанию: заголовки не переезжают на другой канал
                self._send(["set_property", "user-agent", self._default_user_agent])
                self._custom_ua = False
            if not has_ref and self._custom_referrer:
                self._send(["set_property", "referrer", self._default_referrer])
                self._custom_referrer = False
            # глобальное audio-file не должно переезжать на следующий файл:
            # иначе mpv подцепит чужой (уже мёртвый) внешний аудиопоток
            self._send(
                [
                    "set_property",
                    "audio-file",
                    audio_source if self._audio_via_option else "",
                ]
            )
        if header_list:
            extra = []
            for header in header_list:
                name, _, value = header.partition(":")
                name = name.strip().lower()
                value = value.strip()
                if name == "user-agent" and value:
                    self._send(["set_property", "user-agent", value])
                    self._custom_ua = True
                elif name in ("referer", "referrer") and value:
                    self._send(["set_property", "referrer", value])
                    self._custom_referrer = True
                else:
                    extra.append(header)
            if extra or not append:
                self._send(["set_property", "http-header-fields", extra])
        elif not append:
            self._send(["set_property", "http-header-fields", []])
        if not append:
            # новый файл: каналы ещё неизвестны, апмикс решаем заново
            self._source_channels = 0
            self._audio_codec = ""
            self._hwdec_current = ""  # до ответа hwdec-current нового файла
            self._paused = False
            self._frame_drops = 0
            self._est_frames = 0
        # следим за метаданными потока (название трека в радио)
        self._send(["observe_property", 9, "metadata"])
        # источник истины о текущем треке - плейлист mpv
        self._send(["observe_property", 14, "playlist-pos"])
        # каналы меняются и после добавления аудио - слушаем событие
        self._send(["observe_property", 15, "audio-params"])
        # буферизация видна пользователю и не считается «зависанием»
        self._send(["observe_property", 16, "paused-for-cache"])
        self._send(["observe_property", 17, "aid"])
        self._send(["observe_property", 18, "frame-drop-count"])
        self._send(["observe_property", 19, "estimated-frame-count"])
        self._pending_audio = audio_source or ""
        self._audio_alts = []
        self._current_source = source
        # Аудио отдельным потоком всегда идёт через глобальное свойство
        # audio-file, выставленное ДО loadfile (как --audio-file в CLI):
        # audio-add после file-loaded мог молча не подцепиться, а опции
        # loadfile mpv игнорирует. Проверка _verify_audio — страховочная
        # сетка: retry добавит audio-add, если дорожка не появилась.
        if append:
            # свойство применится при загрузке следующего файла плейлиста:
            # обновляем/чистим, чтобы gapless-переход не подцепил чужое аудио
            self._send(["set_property", "audio-file", audio_source or ""])
        # Синхронный старт A/V: при отдельном аудиопотоке держим паузу,
        # пока дорожка не подтвердится (отпуск в _on_audio_verify_reply);
        # дедлайн страхует от вечной паузы при мёртвом компаньоне.
        self._await_audio_start = bool(audio_source and not append)
        if self._await_audio_start:
            self._send(["set_property", "pause", True])
            _gen = self._audio_gen
            try:
                QTimer.singleShot(10000, lambda: self._audio_start_deadline(_gen))
            except Exception:
                pass
        command = ["loadfile", source, "append" if append else "replace"]
        # ответ loadfile несёт playlist_entry_id: по нему отфильтруем
        # устаревшие end-file от предыдущего файла (поздний таймаут старого URL)
        self._send(command, request_id=None if append else 30)

    def _release_audio_start(self) -> None:
        """Аудио готово (или старт принудительно отпущен): снять гейтинг."""
        if getattr(self, "_await_audio_start", False):
            self._await_audio_start = False
            self._send(["set_property", "pause", False])

    def _audio_start_deadline(self, gen: int) -> None:
        """Предохранитель: 10 с без подтверждённого аудио — стартовать как есть."""
        if gen != getattr(self, "_audio_gen", 0) or not getattr(
            self, "_await_audio_start", False
        ):
            return
        log_video("audio start deadline: releasing playback without confirmed audio")
        self._release_audio_start()

    def ensure_audio(self) -> None:
        """Watchdog: пока подтверждённой аудио-дорожки нет — перепроверяем.

        Вызывается из центрального тика раз в 5 с; ответ track-list идёт
        через _on_audio_verify_reply (ретраи/refresh/failed там же)."""
        if not getattr(self, "_pending_audio", "") or getattr(self, "_audio_ok", False):
            return
        now = time.monotonic()
        if now - getattr(self, "_audio_verify_last", 0.0) < 3.0:
            return
        self._audio_verify_last = now
        gen = getattr(self, "_audio_gen", 0)
        self._audio_verify_gen = gen
        self._send(["get_property", "track-list"], request_id=81)

    def set_audio_alts(self, urls) -> None:
        """Запасные аудиопотоки (другие хосты): пробуем при exhaust основного."""
        clean = []
        for url in urls or []:
            if (
                url
                and url != self.__dict__.get("_pending_audio", "")
                and url not in clean
            ):
                clean.append(url)
        self._audio_alts = clean

    def refresh_audio(self, url: str) -> None:
        """Свежий аудиопоток без перезапуска файла: audio-add + проверка."""
        if not url:
            return
        log_video("audio-add refresh with fresh URL")
        self._pending_audio = url
        self._audio_retries = 0
        self._audio_ok = False
        self._audio_gen = getattr(self, "_audio_gen", 0) + 1
        self._send(["audio-add", url, "select"])
        gen = self._audio_gen
        QTimer.singleShot(1500, lambda: self._verify_audio(gen))

    def play(self) -> None:
        # явный play = намерение играть сейчас: гейтинг старта снимаем
        self._await_audio_start = False
        self._send(["set_property", "pause", False])

    def pause(self) -> None:
        self._send(["set_property", "pause", True])

    def toggle_pause(self) -> bool:
        self._paused = not self._paused
        if not self._paused:
            # пользователь принудительно запустил — гейтинг больше не держим
            self._await_audio_start = False
        self._send(["set_property", "pause", self._paused])
        self.playing_changed.emit(not self._paused)
        return not self._paused

    def seek(self, seconds: float) -> None:
        self._send(["seek", max(0.0, float(seconds)), "absolute+exact"])

    def seek_relative(self, seconds: float) -> None:
        self._send(["seek", float(seconds), "relative"])

    def set_volume(self, value: int) -> None:
        self._volume = max(0, min(130, int(value)))
        self._send(["set_property", "volume", self._volume])

    def toggle_mute(self) -> bool:
        self._muted = not self._muted
        self._send(["set_property", "mute", self._muted])
        return self._muted

    def set_speed(self, rate: float) -> None:
        self._send(["set_property", "speed", float(rate)])

    def set_property(self, name: str, value) -> None:
        self._send(["set_property", name, value])

    def set_audio_filter(self, name: str) -> None:
        # af заменяется целиком, а не дописывается к предыдущему
        log_video(f"mpv af={name or '(off)'}")
        self._send(["set_property", "af", name or ""])
        # читаем обратно: видно, принял ли mpv фильтр
        self._send(["get_property", "af"], request_id=10)

    def set_audio_channels(self, channels: str) -> None:
        self._requested_channels = channels
        self._send(["set_property", "audio-channels", channels])
        # проверяем реальный выход устройства, а не только запрос
        self._send(["get_property", "audio-out-params"], request_id=11)

    def position_ms(self) -> int:
        return self._position_ms

    @property
    def paused(self) -> bool:
        return self._paused

    def audio_source_channels(self) -> int:
        return self._source_channels

    def audio_codec(self) -> str:
        return getattr(self, "_audio_codec", "")

    def hwdec_current(self) -> str:
        return str(getattr(self, "_hwdec_current", "") or "")

    def video_size(self) -> tuple[int, int]:
        return (
            int(getattr(self, "_video_w", 0) or 0),
            int(getattr(self, "_video_h", 0) or 0),
        )

    def refresh_hwdec(self) -> None:
        """Перечитать hwdec-current (например, после смены hwdec на лету)."""
        self._send(["get_property", "hwdec-current"], request_id=12)

    def frame_stats(self) -> tuple[int, int]:
        """(потерянные кадры VO, всего кадров по оценке mpv) для регулятора нагрузки."""
        return (
            int(getattr(self, "_frame_drops", 0) or 0),
            int(getattr(self, "_est_frames", 0) or 0),
        )

    def audio_ordinal(self) -> Optional[int]:
        """Порядковый номер выбранной аудиодорожки среди аудиодорожек файла."""
        val = getattr(self, "_dub_pick_ordinal", None)
        return int(val) if val is not None else None

    def video_aspect(self) -> float:
        """Ширина/высота картинки (для вертикальных видео тоже)."""
        if self._video_w > 0 and self._video_h > 0:
            return self._video_w / self._video_h
        return 16 / 9

    def duration_ms(self) -> int:
        return self._duration_ms

    # ----- статус и события -----
    def _dub_memory_get(self):
        try:
            key = dub_series_key(getattr(self, "_current_source", ""))
            raw = QSettings("SubQ", "YouTubeMusicWidget").value(f"dub_mem::{key}", "")
            if raw:
                vals = json.loads(raw)
                if isinstance(vals, list) and len(vals) == 2:
                    return (str(vals[0]), str(vals[1]))
        except Exception:
            pass
        return None

    def _dub_memory_put(self, track, key=None) -> None:
        try:
            if key is None:
                key = dub_series_key(getattr(self, "_current_source", ""))
            val = json.dumps(
                [
                    normalize_lang(track.get("lang")),
                    _norm_title(track.get("title") or ""),
                ],
                ensure_ascii=False,
            )
            QSettings("SubQ", "YouTubeMusicWidget").setValue(f"dub_mem::{key}", val)
        except Exception:
            pass

    def _queue_chosen_track_analysis(self, track, ordinal: int) -> None:
        """Анализ выбранной дорожки локального файла по требованию (если ещё нет)."""
        src = str(getattr(self, "_current_source", "") or "")
        if not src or src.startswith(("http://", "https://")) or not Path(src).exists():
            return
        if load_track_analysis(src, int(ordinal)) is not None:
            return
        meta = {
            "index": -1,
            "ordinal": int(ordinal),
            "lang": str(track.get("lang") or ""),
            "title": str(track.get("title") or ""),
            "codec": str(track.get("codec") or ""),
            "channels": int(track.get("demux-channel-count") or 0),
        }
        worker = LocalTrackAnalysisWorker(
            [{"path": src, "ordinal": int(ordinal), "has_video": True, "meta": meta}]
        )
        self._track_analysis_worker = worker
        worker.start()

    def _apply_dub_preference(self, tracks) -> None:
        try:
            self._last_tracks = tracks
            audios = [t for t in tracks if t.get("type") == "audio"]
            if not audios:
                return
            key = dub_series_key(getattr(self, "_current_source", ""))
            mem = self._dub_memory_get()
            best = max(audios, key=lambda t: audio_track_score(t, mem))
            best_id = best.get("id")
            current = next((t for t in audios if t.get("selected")), None)
            self._dub_pick_id = best_id
            self._dub_pick_ordinal = audios.index(best)
            if best_id is not None and (
                current is None or current.get("id") != best_id
            ):
                log_video(
                    f"mpv dub pick aid={best_id} lang={best.get('lang')} "
                    f"title={best.get('title')}"
                )
                self._send(["set_property", "aid", best_id])
                self._dub_memory_put(best, key)
                self._queue_chosen_track_analysis(best, audios.index(best))
            subs = [t for t in tracks if t.get("type") == "sub"]
            if not subs:
                return
            if any(
                str(t.get("external-filename") or "").lower().endswith((".ass", ".srt"))
                for t in subs
            ):
                return
            ru_subs = [t for t in subs if normalize_lang(t.get("lang")) == "ru"]
            if normalize_lang(best.get("lang")) == "ru":
                forced = [t for t in ru_subs if t.get("forced")]
                self._send(
                    ["set_property", "sid", forced[0].get("id") if forced else "no"]
                )
            elif ru_subs:
                self._send(["set_property", "sid", ru_subs[0].get("id")])
        except Exception as exc:
            log_video(f"dub preference failed: {exc}")

    def _request_status(self) -> None:
        self._send(["get_property", "time-pos"], request_id=1)
        self._send(["get_property", "duration"], request_id=2)
        self._send(["get_property", "pause"], request_id=3)
        # конец буферизации видео-демuxer-а: детектор застывшей картинки
        # при живом отдельном аудиопотоке (time-pos там растёт по аудио)
        self._send(["get_property", "demuxer-cache-state"], request_id=22)

    def video_cache_end(self) -> float | None:
        return getattr(self, "_video_cache_end", None)

    def _on_ready(self) -> None:
        if self._socket is None:
            return
        self._buffer += bytes(self._socket.readAll())
        while b"\n" in self._buffer:
            line, self._buffer = self._buffer.split(b"\n", 1)
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line.decode("utf-8", "replace"))
            except Exception:
                continue
            self._handle(payload)

    def _is_stale_entry(self, entry_id) -> bool:
        """Событие относится к предыдущему файлу плейлиста, а не к текущему."""
        expected = self.__dict__.get("_entry_id")
        return (
            isinstance(entry_id, int)
            and isinstance(expected, int)
            and entry_id != expected
        )

    def _handle_end_file(self, payload: dict) -> None:
        reason = payload.get("reason") or ""
        entry_id = payload.get("playlist_entry_id")
        if self._is_stale_entry(entry_id):
            # поздняя ошибка/конец предыдущего файла (например, таймаут старого
            # URL пришёл, пока mpv уже открывает новый локальный файл):
            # не приписываем её текущему треку
            log_video(
                f"mpv end-file stale ignored reason={reason} entry={entry_id} "
                f"current={self.__dict__.get('_entry_id')}"
            )
            return
        if (
            self.__dict__.get("_entry_pending", False)
            and isinstance(entry_id, int)
            and self.__dict__.get("_entry_id") is None
            and reason in ("error", "eof")
            and int(payload.get("_deferrals", 0)) < 3
        ):
            # ответ loadfile ещё не обработан: через паузу перепроверим по entry id
            saved = dict(payload)
            saved["_deferrals"] = int(payload.get("_deferrals", 0)) + 1
            QTimer.singleShot(1200, lambda: self._handle_end_file(saved))
            return
        log_video(f"mpv end-file reason={reason}")
        # автопереход только на реальный конец файла, не на ручной stop
        if reason in ("eof", ""):
            self._load_pending = False
            self._ended = True
            self._mark_media_idle()
            self.finished.emit()
        elif reason == "error":
            self._load_pending = False
            self._ended = True
            self._mark_media_idle()
            self.failed.emit("mpv: ошибка воспроизведения")
        elif reason == "stop":
            if self.__dict__.get("_load_pending", False):
                # loadfile replace: mpv остановил старый файл, новый уже грузится
                # (idle-таймер не трогаем: иначе mpv завершится посреди нового)
                self._position_ms = 0
                self._duration_ms = 0
            elif self.__dict__.get("_stopping", False):
                # наш stop_media(): состояние и UI уже сброшены вызывающим
                self._stopping = False
                self._mark_media_idle()
            else:
                # ручной stop (в т.ч. из старого menu.conf): не конец файла
                self._ended = True
                self._position_ms = 0
                self._duration_ms = 0
                self._audio_gen = getattr(self, "_audio_gen", 0) + 1
                self._mark_media_idle()
                self.stopped.emit()

    def _handle(self, payload: dict) -> None:
        request = payload.get("request_id")
        if request == 1 and payload.get("data") is not None:
            self._position_ms = int(float(payload["data"]) * 1000)
            self.position_changed.emit(self._position_ms)
        elif request == 2 and payload.get("data") is not None:
            self._duration_ms = int(float(payload["data"]) * 1000)
            self.duration_changed.emit(self._duration_ms)
        elif request == 3 and payload.get("data") is not None:
            paused_now = bool(payload["data"])
            if paused_now != self._paused:
                self._paused = paused_now
                # пауза могла быть переключена из меню mpv (не нашими кнопками)
                if not getattr(self, "_await_audio_start", False):
                    self.playing_changed.emit(not paused_now)
        elif request == 22:
            # mpv может вернуть ошибку/None на время seek — не держим старое значение
            state = payload.get("data")
            self._video_cache_end = (
                parse_video_cache_end(state) if isinstance(state, dict) else None
            )
        elif request == 4:
            log_video(f"mpv vo-configured={payload.get('data')}")
        elif request == 5:
            log_video(f"mpv current-vo={payload.get('data')}")
        elif request == 7 and isinstance(payload.get("data"), dict):
            params = payload["data"]
            self._audio_codec = str(params.get("codec") or "").lower()
            log_video(
                "mpv audio-params "
                f"codec={params.get('codec')} "
                f"format={params.get('format')} "
                f"channels={params.get('channel-count')} "
                f"rate={params.get('samplerate')}"
            )
        elif request == 12:
            hwdec = str(payload.get("data") or "")
            self._hwdec_current = hwdec
            log_video(f"mpv hwdec-current={hwdec}")
            self.hwdec_changed.emit(hwdec)
        elif request == 30 and isinstance(payload.get("data"), dict):
            entry = payload["data"].get("playlist_entry_id")
            if isinstance(entry, int):
                self._entry_id = entry
                self._entry_pending = False
        elif request == 20:
            self._default_user_agent = str(payload.get("data") or "")
        elif request == 21:
            self._default_referrer = str(payload.get("data") or "")
        elif request == 11 and isinstance(payload.get("data"), dict):
            params = payload["data"]
            count = int(params.get("channel-count") or 0)
            log_video(
                "mpv audio-out-params "
                f"channels={count} format={params.get('format')} "
                f"rate={params.get('samplerate')}"
            )
            if self._requested_channels == "5.1" and count not in (0, 6):
                log_video(f"mpv 5.1 недоступно: устройство выдаёт {count} каналов")
                self.surround_unavailable.emit(count)
        elif request == 10:
            log_video(
                f"mpv af accepted={payload.get('data')!r} error={payload.get('error')}"
            )
        elif request == 81 and isinstance(payload.get("data"), list):
            self._on_audio_verify_reply(payload["data"])
        elif request == 8 and isinstance(payload.get("data"), list):
            channels = 0
            for track in payload["data"]:
                kind = track.get("type")
                if kind in ("audio", "sub"):
                    log_video(
                        f"mpv track {kind} id={track.get('id')} "
                        f"selected={track.get('selected')} "
                        f"lang={track.get('lang')} title={track.get('title')} "
                        f"external={track.get('external-filename')}"
                    )
                if kind == "audio" and track.get("selected", True):
                    channels = int(
                        track.get("demux-channel-count") or track.get("channels") or 0
                    )
            self._source_channels = channels
            self._apply_dub_preference(payload["data"])
            log_video(f"mpv source audio channels={channels}")
            self.audio_params_changed.emit(channels)
        elif request == 6 and isinstance(payload.get("data"), dict):
            params = payload["data"]
            self._video_w = int(params.get("w") or 0)
            self._video_h = int(params.get("h") or 0)
            log_video(
                "mpv video-params "
                f"codec={params.get('codec')} {params.get('w')}x{params.get('h')} "
                f"pixfmt={params.get('pixelformat')} hw={params.get('hw-pixelformat')}"
            )
        event = payload.get("event")
        if event == "file-loaded":
            log_video("mpv file-loaded")
            self._ended = False
            self._load_pending = False
            self._stopping = False
            entry = payload.get("playlist_entry_id")
            if isinstance(entry, int):
                self._entry_id = entry
                self._entry_pending = False
            if (
                self._pending_audio
                and not getattr(self, "_audio_ok", False)
                and not getattr(self, "_await_audio_start", False)
            ):
                # gapless-переход со следующим отдельным аудио: держим паузу
                # до подтверждения дорожки (как при обычном старте)
                self._await_audio_start = True
                self._send(["set_property", "pause", True])
                _gen = getattr(self, "_audio_gen", 0)
                try:
                    QTimer.singleShot(10000, lambda: self._audio_start_deadline(_gen))
                except Exception:
                    pass
            if self._pending_audio:
                # добавляем аудио только после готовности файла, иначе
                # на первом холодном запуске команда теряется и нет звука.
                # Страховка поверх audio-file: если свойство не подцепилось
                # (прямые URL/прокси), audio-add добавляет дорожку явно;
                # дубль при рабочем свойстве безвреден (select выбирает новый).
                log_video("audio-add after file-loaded")
                self._send(["audio-add", self._pending_audio, "select"])
                gen = getattr(self, "_audio_gen", 0)
                QTimer.singleShot(
                    AUDIO_VERIFY_FIRST_MS, lambda: self._verify_audio(gen)
                )
            self._send(["get_property", "vo-configured"], request_id=4)
            self._send(["get_property", "current-vo"], request_id=5)
            self._send(["get_property", "video-params"], request_id=6)
            self._send(["get_property", "audio-params"], request_id=7)
            self._send(["get_property", "track-list"], request_id=8)
            self._send(["get_property", "hwdec-current"], request_id=12)
            self.loaded.emit()
        elif event == "end-file":
            self._handle_end_file(payload)
        elif event == "property-change" and payload.get("name") == "paused-for-cache":
            self.buffering_changed.emit(bool(payload.get("data")))
        elif event == "property-change" and payload.get("name") == "audio-params":
            data = payload.get("data") or {}
            if data.get("codec"):
                self._audio_codec = str(data["codec"]).lower()
            channels = int((data or {}).get("channel-count") or 0)
            if channels and channels != self._source_channels:
                self._source_channels = channels
                log_video(f"mpv source audio channels={channels} (event)")
                self.audio_params_changed.emit(channels)
        elif event == "property-change" and payload.get("name") == "playlist-pos":
            value = payload.get("data")
            if value is not None:
                self.playlist_pos_changed.emit(int(value))
        elif event == "property-change" and payload.get("name") == "aid":
            aid_val = payload.get("data")
            if aid_val is not None and aid_val != getattr(self, "_dub_pick_id", None):
                for tr in getattr(self, "_last_tracks", []) or []:
                    if tr.get("id") == aid_val and tr.get("type") == "audio":
                        self._dub_memory_put(tr)
                        break
        elif event == "property-change" and payload.get("name") == "metadata":
            data = payload.get("data") or {}
            title = str(data.get("icy-title") or data.get("StreamTitle") or "").strip()
            if title and title != getattr(self, "_last_metadata", ""):
                self._last_metadata = title
                log_video(f"mpv radio metadata={title}")
                self.metadata_changed.emit(title)
        elif event == "property-change" and payload.get("name") == "frame-drop-count":
            self._frame_drops = int(payload.get("data") or 0)
        elif (
            event == "property-change"
            and payload.get("name") == "estimated-frame-count"
        ):
            self._est_frames = int(payload.get("data") or 0)
        elif event == "idle" and self._duration_ms and not self._ended:
            # end-file уже сообщил о конце: не дублируем событие
            self._mark_media_idle()
            self.finished.emit()
        elif event == "log-message":
            text = payload.get("text") or ""
            if text.strip():
                log_video(f"mpv: {text.strip()}")


def _is_physical_letter(event, letter: str) -> bool:
    """Клавиша буквы по физическому положению, независимо от раскладки.

    В русской раскладке Qt отдаёт для тех же клавиш кириллические коды
    (T -> т, F -> а, K -> л, M -> ь, C -> с, A -> ф), а nativeVirtualKey
    на Windows — виртуальный код клавиши (VK_T=0x54), одинаковый везде.
    """
    if event.key() == getattr(Qt.Key, f"Key_{letter.upper()}", None):
        return True
    try:
        return event.nativeVirtualKey() == ord(letter.upper())
    except Exception:
        return False


class LyricsWordDelegate(QStyledItemDelegate):
    """Активная строка пословного текста: пропето / текущее слово / ещё не спето."""

    def __init__(self, screen) -> None:
        owner = getattr(screen, "list_lyrics", None) or screen
        super().__init__(owner)
        self._screen = screen

    def paint(self, painter, option, index) -> None:  # type: ignore[override]
        screen = self._screen
        row = index.row()
        word_ranges = getattr(screen, "_word_ranges", [])
        ranges = word_ranges[row] if 0 <= row < len(word_ranges) else []
        if row != getattr(screen, "_active", -1) or not ranges:
            super().paint(painter, option, index)
            return
        timed = getattr(screen, "_timed", [])
        text = timed[row][1] if 0 <= row < len(timed) else ""
        if not text:
            super().paint(painter, option, index)
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        font = QFont(opt.font)
        font.setBold(True)
        pos_s = max(0, int(getattr(screen, "_last_position_ms", 0) or 0)) / 1000.0
        colors = ("#ffffff", "#ff5c7a", "#8a8a94")
        char_state = [2] * len(text)
        for char_start, char_end, start_s, end_s in ranges:
            if pos_s >= end_s:
                state = 0
            elif pos_s >= start_s:
                state = 1
            else:
                state = 2
            for char_index in range(max(0, char_start), min(len(text), char_end)):
                char_state[char_index] = state
        width = max(20.0, float(opt.rect.width() - 20))
        doc = QTextDocument()
        doc.setDocumentMargin(0)
        doc.setDefaultFont(font)
        doc.setTextWidth(width)
        cursor = QTextCursor(doc)
        index_char = 0
        while index_char < len(text):
            state = char_state[index_char]
            end_char = index_char + 1
            while end_char < len(text) and char_state[end_char] == state:
                end_char += 1
            text_format = QTextCharFormat()
            text_format.setForeground(QColor(colors[state]))
            text_format.setFont(font)
            cursor.insertText(text[index_char:end_char], text_format)
            index_char = end_char
        painter.save()
        painter.setClipRect(opt.rect)
        painter.translate(opt.rect.left() + 10, opt.rect.top() + 7)
        doc.drawContents(
            painter,
            QRectF(0, 0, width, max(1.0, float(opt.rect.height() - 14))),
        )
        painter.restore()


class LyricsScreen(QWidget):
    """Экран с обложкой/видео, текстом песни и пульсирующим под музыку фоном."""

    video_requested = pyqtSignal()
    video_disabled = pyqtSignal()
    video_finished = pyqtSignal()
    video_failed = pyqtSignal()
    video_stopped = pyqtSignal()  # видео выгружено (смена трека, ручной stop)
    local_video_requested = pyqtSignal(str)
    stream_retry = pyqtSignal(int)  # позиция, с которой продолжить
    quality_changed = pyqtSignal(str)
    text_toggled = pyqtSignal(bool)
    comments_requested = pyqtSignal(str)
    similar_chosen = pyqtSignal(object)  # Song из панели похожих (фулскрин)
    autoplay_changed = pyqtSignal(bool)

    def __init__(self, position_provider, parent=None) -> None:
        super().__init__(parent)
        self._embedded = parent is not None
        self._position = position_provider
        self._drag_pos: Optional[QPoint] = None
        self._pulse = 0.0
        self._breath = 0.0
        self._envelope: list[float] = []
        self._timed: list[tuple[float, str]] = []
        self._words: list[list[tuple[float, float, str]]] = []
        self._word_ranges: list[list[tuple[int, int, float, float]]] = []
        self._word_state: tuple[int, int] = (0, -1)
        self._last_position_ms = -1
        self._lyrics_credit_html = ""
        self._active = -1
        self._video_active = False
        self._video_stopping = False
        self._video_loading = False
        self._text_enabled = True
        self._art_mode = False
        self._stream_source = False
        self._stream_live = False
        self._stream_subtitle_path = ""
        self._comments_video_id = ""
        self._comments_loaded_for = ""
        self._stream_retries = 0
        self._last_crop = None
        self._crop_active = False
        self._lyrics_overlay = False
        self._lyrics_normal_qss = ""
        self._mpv_subtitles = False
        self._pending_seek_ms = 0
        self._pending_paused = False  # после смены качества остаться на паузе
        self._buffering = False
        self._last_progress_ms = -1
        self._last_progress_at = time.monotonic()
        self._video_cache_seen: float | None = None
        self._video_cache_seen_at = time.monotonic()
        self._stall_timer = QTimer(self)
        self._stall_timer.setInterval(2000)
        self._stall_timer.timeout.connect(self._check_stream_stall)
        self._player = None
        self._audio_out = None
        self._mpv: Optional[MpvEngine] = None
        self._engine = "qt"
        if not self._embedded:
            self.setWindowFlags(
                Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
            )
            self.resize(480, 720)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._build_ui()
        if _HAS_MULTIMEDIA:
            self._player = QMediaPlayer(self)
            self._audio_out = QAudioOutput(self)
            self._player.setAudioOutput(self._audio_out)
            self._player.setVideoSink(self.video.videoSink())
            self.video.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
            self.video.setMouseTracking(True)
            self.video.installEventFilter(self)
            self._player.mediaStatusChanged.connect(self._on_media_status)
            self._player.errorOccurred.connect(self._on_media_error)
            self._player.positionChanged.connect(self._on_video_position)
            self._player.durationChanged.connect(self._on_video_duration)
            self._audio_out.setVolume(0.8)
        if self._embedded:
            # встроенная панель: без лишней шапки и большой обложки
            self.btn_close.hide()
            self.btn_video.hide()  # включается кнопкой в нижней панели
            self.lbl_head.hide()
            self.lbl_head_spacer.hide()
            self.lbl_cover.hide()
            self.lbl_title.hide()
            self.lbl_artist.hide()
            self.video.setMinimumHeight(0)
            self.video.setMaximumHeight(16777215)
            self.video.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
            )
            self.setMinimumHeight(200)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._controls_timer = QTimer(self)
        self._controls_timer.setSingleShot(True)
        self._controls_timer.setInterval(3000)
        self._controls_timer.timeout.connect(self._hide_controls_if_fullscreen)
        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.setInterval(3000)
        self._status_timer.timeout.connect(self._auto_hide_status)
        self._speed = 1.0

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 24)
        lay.setSpacing(10)

        head = QHBoxLayout()
        self.lbl_head_spacer = QLabel("")
        head.addWidget(self.lbl_head_spacer)
        self.lbl_head = QLabel("СЕЙЧАС ИГРАЕТ")
        self.lbl_head.setStyleSheet(
            "color:#aaa; font-size:10px; font-weight:600; letter-spacing:2px;"
        )
        head.addWidget(self.lbl_head)
        head.addStretch()
        self.btn_video = QPushButton("🎬")
        self.btn_video.setCheckable(True)
        self.btn_video.setFixedHeight(24)
        self.btn_video.setToolTip(
            "Видео 360-1080p (авто по скорости сети) с субтитрами"
        )
        self.btn_video.setStyleSheet(
            """
            QPushButton { color:#ccc; background:rgba(255,255,255,0.08);
                          border-radius:12px; font-size:11px; border:none;
                          padding: 0 8px; }
            QPushButton:hover { background:rgba(255,255,255,0.18); color:#fff; }
            QPushButton:checked { background:#ff2d55; color:#fff; }
        """
        )
        self.btn_video.setEnabled(_HAS_MULTIMEDIA)
        if not _HAS_MULTIMEDIA:
            self.btn_video.setToolTip("QtMultimedia недоступен")
        self.cmb_quality = QComboBox()
        self.cmb_quality.addItems(VIDEO_QUALITY_LEVELS)
        self.cmb_quality.setFixedHeight(24)
        self.cmb_quality.setFixedWidth(78)
        self.cmb_quality.setToolTip("Качество видео (авто по скорости сети / максимум)")
        self.cmb_quality.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.cmb_quality.setStyleSheet(
            """
            QComboBox { color:#ccc; background:rgba(255,255,255,0.08);
                        border:none; border-radius:12px; font-size:11px;
                        padding:0 6px; }
            QComboBox QAbstractItemView { color:#fff; background:#1a1a1e;
                        selection-background-color:#ff2d55; }
        """
        )
        self.cmb_quality.setParent(self)
        self.cmb_quality.hide()
        self.btn_text = QPushButton("CC")
        self.btn_text.setCheckable(True)
        self.btn_text.setChecked(True)
        self.btn_text.setFixedSize(28, 24)
        self.btn_text.setToolTip("Субтитры и текст песни (C)")
        self.btn_text.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_text.setStyleSheet(
            """
            QPushButton { color:#ccc; background:rgba(255,255,255,0.08);
                          border:none; border-radius:12px; font-size:11px;
                          padding:0 6px; }
            QPushButton:checked { background:#ff2d55; color:#fff; }
        """
        )
        self.btn_video.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_video.toggled.connect(self._on_video_toggled)
        self.cmb_quality.currentIndexChanged.connect(self._on_quality_selected)
        self.btn_text.toggled.connect(self._on_text_toggled)
        self.btn_close = QPushButton("✕")
        self.btn_close.setFixedSize(28, 28)
        self.btn_close.setStyleSheet(
            """
            QPushButton { color:#ccc; background:rgba(255,255,255,0.08);
                          border-radius:14px; font-size:14px; border:none; }
            QPushButton:hover { background:rgba(255,255,255,0.18); color:#fff; }
        """
        )
        self.btn_close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_close.clicked.connect(self.close)
        head.addWidget(self.btn_close)
        head.setContentsMargins(10, 0, 10, 0)
        # векторные иконки вместо эмодзи
        for _button, _kind in (
            (self.btn_video, "film"),
            (self.btn_text, "cc"),
            (self.btn_close, "close"),
        ):
            _button.setText("")
            set_button_icon(_button, _kind, 14)

        self.video = VideoCanvas() if _HAS_MULTIMEDIA else QWidget()
        self.video.setFixedHeight(self._normal_video_height())
        self.video.hide()

        self.lbl_video_status = QLabel("")
        self.lbl_video_status.setStyleSheet("color:#a6a6b3; font-size:11px;")
        self.lbl_video_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_video_status.hide()
        self.lbl_video_status.setParent(self)

        # элементы управления как на YouTube
        self.video_controls = QWidget()
        self.video_controls.setObjectName("videoControls")
        self.video_controls.setStyleSheet(
            """
            #videoControls { background: rgba(18,18,20,0.72); border-radius: 12px; }
            QPushButton { color:#fff; background:transparent; border:none;
                          font-size:13px; padding: 0 4px; }
            QPushButton:hover { color:#ff2d55; }
            QLabel { color: rgba(255,255,255,0.75); font-size:11px; }
            QSlider::groove:horizontal { height:4px; border-radius:2px;
                                         background: rgba(255,255,255,0.18); }
            QSlider::sub-page:horizontal { height:4px; border-radius:2px;
                                           background: #f43f5e; }
            QSlider::handle:horizontal { width:0px; margin:0; background:transparent; }
            QSlider:hover::handle:horizontal { width:12px; height:12px; margin:-4px 0;
                                               border-radius:6px; background:#ffffff; }
            """
        )
        vc = QHBoxLayout()
        vc.setContentsMargins(0, 0, 0, 0)
        vc.setSpacing(6)
        self.btn_vplay = QPushButton("⏸")
        self.btn_vplay.setFixedSize(28, 24)
        self.btn_vplay.clicked.connect(self._toggle_video_play)
        self.btn_vstop = QPushButton("⏹")
        self.btn_vstop.setFixedSize(28, 24)
        self.btn_vstop.setToolTip("Стоп")
        self.btn_vstop.clicked.connect(self._stop_video_playback)
        self.slider_pos = QSlider(Qt.Orientation.Horizontal)
        self.slider_pos.setRange(0, 0)
        self.slider_pos.sliderMoved.connect(self._seek_video)
        self.slider_pos.sliderReleased.connect(
            lambda: self._seek_video(self.slider_pos.value())
        )
        self.slider_pos.installEventFilter(self)
        self.lbl_time = QLabel("0:00")
        self.lbl_time.setStyleSheet("color:#bbb; font-size:10px;")
        self.lbl_time_total = QLabel("0:00")
        self.lbl_time_total.setStyleSheet("color:#888; font-size:10px;")
        self.slider_vol = QSlider(Qt.Orientation.Horizontal)
        self.slider_vol.setRange(0, 100)
        self.slider_vol.setValue(80)
        self.slider_vol.setFixedWidth(60)
        self.slider_vol.valueChanged.connect(self._set_video_volume)
        self.slider_vol.installEventFilter(self)
        self.btn_vmute = QPushButton("🔊")
        self.btn_vmute.setFixedSize(28, 24)
        self.btn_vmute.setToolTip("Без звука (M)")
        self.btn_vmute.clicked.connect(self._toggle_mute)
        self.btn_full = QPushButton("⛶")
        self.btn_full.setFixedSize(28, 24)
        self.btn_full.setToolTip("Полный экран (F, Esc - выйти)")
        self.btn_full.clicked.connect(self._toggle_fullscreen)
        self.btn_autoplay = QPushButton("🔁")
        self.btn_autoplay.setCheckable(True)
        self.btn_autoplay.setChecked(True)
        self.btn_autoplay.setFixedSize(28, 24)
        self.btn_autoplay.setToolTip("Автовоспроизведение следующего трека")
        self.btn_autoplay.toggled.connect(self._on_autoplay_toggled)
        self.btn_settings = QPushButton("⚙")
        self.btn_settings.setFixedSize(28, 24)
        self.btn_settings.setToolTip("Настройки видео: качество, скорость, субтитры")
        self.btn_settings.clicked.connect(self._show_video_menu)
        self.btn_comments = QPushButton("")
        self.btn_comments.setCheckable(True)
        self.btn_comments.setFixedSize(28, 24)
        self.btn_comments.setToolTip("Комментарии YouTube")
        self.btn_comments.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_comments.toggled.connect(self._toggle_comments)
        self.btn_similar = QPushButton("")
        self.btn_similar.setCheckable(True)
        self.btn_similar.setFixedSize(28, 24)
        self.btn_similar.setToolTip(
            "Похожие треки (панель сбоку, можно в полном экране)"
        )
        self.btn_similar.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_similar.toggled.connect(self._toggle_similar)
        self.btn_dialogue = QPushButton("Диалоги")
        self.btn_dialogue.setCheckable(True)
        self.btn_dialogue.setFixedSize(72, 24)
        self.btn_dialogue.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_dialogue.clicked.connect(self._toggle_dialogue)
        self._sync_dialogue_button()
        for b in (
            self.btn_vplay,
            self.btn_vstop,
            self.btn_vmute,
            self.btn_full,
            self.btn_autoplay,
            self.btn_settings,
            self.btn_comments,
            self.btn_similar,
            self.btn_dialogue,
        ):
            b.setStyleSheet(
                """
                QPushButton { color:#fff; background:rgba(255,255,255,0.10);
                              border-radius:6px; border:none; font-size:12px; }
                QPushButton:hover { background:rgba(255,255,255,0.25); }
            """
            )
        for _button, _kind in (
            (self.btn_vplay, "pause"),
            (self.btn_vstop, "stop"),
            (self.btn_vmute, "volume"),
            (self.btn_full, "expand"),
            (self.btn_autoplay, "repeat"),
            (self.btn_settings, "sliders"),
            (self.btn_comments, "comment"),
            (self.btn_similar, "mix"),
        ):
            _button.setText("")
            set_button_icon(_button, _kind, 15)
            style_round_button(_button, 30)
        self.btn_vplay.setToolTip("Играть / пауза")
        vc.addWidget(self.btn_vplay)
        vc.addWidget(self.btn_vstop)
        vc.addWidget(self.btn_vmute)
        vc.addWidget(self.slider_vol)
        vc.addStretch()
        vc.addWidget(self.btn_video)
        vc.addWidget(self.btn_autoplay)
        vc.addWidget(self.btn_text)
        vc.addWidget(self.btn_comments)
        vc.addWidget(self.btn_similar)
        vc.addWidget(self.btn_dialogue)
        vc.addWidget(self.btn_settings)
        vc.addWidget(self.btn_full)
        outer = QVBoxLayout(self.video_controls)
        outer.setContentsMargins(10, 5, 10, 5)
        outer.setSpacing(3)
        progress_row = QHBoxLayout()
        progress_row.setContentsMargins(0, 0, 0, 0)
        progress_row.addWidget(self.lbl_time)
        progress_row.addWidget(self.slider_pos, 1)
        progress_row.addWidget(self.lbl_time_total)
        outer.addLayout(progress_row)
        outer.addLayout(vc)
        self.video_controls.hide()
        self.video_controls.setParent(self)
        self.panel_comments = QWidget(self)
        self.panel_comments.setObjectName("commentsPanel")
        self.panel_comments.setStyleSheet(
            """
            #commentsPanel { background: rgba(18,18,20,0.92); border-radius: 12px; }
            QLabel { color:#fff; font-size:12px; font-weight:700; }
            QListWidget { background:transparent; border:none; color:#ddd;
                          font-size:12px; }
            QListWidget::item { padding:6px 8px; }
            """
        )
        _cpl = QVBoxLayout(self.panel_comments)
        _cpl.setContentsMargins(10, 8, 10, 8)
        _cpl.setSpacing(4)
        self.lbl_comments_head = QLabel("Комментарии")
        _cpl.addWidget(self.lbl_comments_head)
        self.list_comments = QListWidget()
        self.list_comments.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list_comments.setWordWrap(True)
        _cpl.addWidget(self.list_comments, 1)
        self.panel_comments.hide()
        self.panel_comments.setParent(self)
        # панель похожих треков сбоку (работает и в полном экране):
        # выбор трека не выходит из фулскрина
        self.panel_similar = QWidget(self)
        self.panel_similar.setObjectName("similarPanel")
        self.panel_similar.setStyleSheet(
            """
            #similarPanel { background: rgba(18,18,20,0.92); border-radius: 12px; }
            QLabel { color:#fff; font-size:12px; font-weight:700; }
            """
        )
        _spl = QVBoxLayout(self.panel_similar)
        _spl.setContentsMargins(10, 8, 10, 8)
        _spl.setSpacing(4)
        self.lbl_similar_head = QLabel("Похожие треки")
        _spl.addWidget(self.lbl_similar_head)
        self.list_similar_panel = SongListWidget()
        self.list_similar_panel.song_clicked.connect(
            lambda song: self.similar_chosen.emit(song)
        )
        _spl.addWidget(self.list_similar_panel, 1)
        self.panel_similar.hide()
        self.panel_similar.setParent(self)
        self._similar_songs: list[Song] = []
        self._esc_fullscreen = QShortcut(QKeySequence("Escape"), self)
        self._esc_fullscreen.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self._esc_fullscreen.activated.connect(self._exit_fullscreen)
        self._video_shortcuts = []
        for key, handler in (
            ("K", self._toggle_video_play),
            ("M", self._toggle_mute),
            ("C", lambda: self.btn_text.toggle()),
            ("F", self._toggle_fullscreen),
        ):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(handler)
            self._video_shortcuts.append(shortcut)

        self.lbl_subtitle = QLabel("")
        self.lbl_subtitle.setWordWrap(True)
        self.lbl_subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_subtitle.setStyleSheet(
            "color:#fff; font-size:15px; font-weight:600;"
            "background:rgba(0,0,0,0.35); border-radius:8px; padding:6px 10px;"
        )
        self.lbl_subtitle.hide()
        self.lbl_subtitle.setParent(self)
        self._subtitle_effect = QGraphicsOpacityEffect(self.lbl_subtitle)
        self.lbl_subtitle.setGraphicsEffect(self._subtitle_effect)
        self._subtitle_anim = QPropertyAnimation(
            self._subtitle_effect, b"opacity", self
        )
        self._subtitle_anim.setDuration(180)
        lay.addLayout(head)

        self.lbl_cover = QLabel("🎵")
        self.lbl_cover.setFixedSize(220, 220)
        self.lbl_cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_cover.setStyleSheet(
            "background:#222; border-radius:14px; color:#666; font-size:48px;"
        )
        lay.addWidget(self.lbl_cover, 0, Qt.AlignmentFlag.AlignHCenter)

        self.lbl_title = QLabel("")
        self.lbl_title.setStyleSheet("color:#fff; font-size:18px; font-weight:700;")
        self.lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_title.setWordWrap(True)
        lay.addWidget(self.lbl_title)

        self.lbl_artist = QLabel("")
        self.lbl_artist.setStyleSheet("color:#bbb; font-size:13px;")
        self.lbl_artist.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.lbl_artist)

        self.list_lyrics = QListWidget()
        self.list_lyrics.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list_lyrics.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.list_lyrics.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.list_lyrics.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.list_lyrics.setStyleSheet(
            """
            QListWidget { background:transparent; border:none; color:#999; font-size:15px; }
            QListWidget::item { padding:7px 10px; }
        """
        )
        self._lyrics_delegate = LyricsWordDelegate(self)
        self.list_lyrics.setItemDelegate(self._lyrics_delegate)
        # высоту видео и текста можно тянуть мышкой, как в MPC
        self.split_video = QSplitter(Qt.Orientation.Vertical)
        self.split_video.setChildrenCollapsible(False)
        self.split_video.setHandleWidth(4)
        self.split_video.addWidget(self.video)
        self.split_video.addWidget(self.list_lyrics)
        self.split_video.setStretchFactor(0, 3)
        self.split_video.setStretchFactor(1, 1)
        self.split_video.setStyleSheet(
            "QSplitter::handle { background: rgba(255,255,255,0.06); }"
            "QSplitter::handle:hover { background: rgba(244,63,94,0.55); }"
        )
        lay.addWidget(self.split_video, 1)
        self.split_video.setSizes([0, 1] if self._embedded else [300, 160])

        self.lbl_lyrics_credit = QLabel("")
        self.lbl_lyrics_credit.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_lyrics_credit.setOpenExternalLinks(True)
        self.lbl_lyrics_credit.setStyleSheet("color:#666; font-size:10px;")
        self.lbl_lyrics_credit.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.lbl_lyrics_credit.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextBrowserInteraction
        )
        self.lbl_lyrics_credit.hide()
        lay.addWidget(self.lbl_lyrics_credit)
        self.lbl_empty = QLabel("Загружаю текст…")
        self.lbl_empty.setStyleSheet("color:#777; font-size:12px;")
        self.lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.lbl_empty)
        if self._embedded:
            lay.setContentsMargins(0, 8, 0, 8)
            lay.setSpacing(6)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#0f0f11"))
        if self._video_active or self._video_loading:
            # пока играет/грузится видео - никакого пульса и перерисовок
            p.end()
            return
        rect = self.rect().adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), 18, 18)
        p.setClipPath(path)
        bg = QLinearGradient(0, 0, self.width(), self.height())
        bg.setColorAt(0, QColor("#0f0f11"))
        bg.setColorAt(1, QColor("#1a1a1e"))
        p.fillPath(path, QBrush(bg))
        # пульсирующее свечение под обложкой
        pulse = max(0.0, min(1.0, self._pulse))
        radius = min(self.width(), self.height()) * (0.40 + 0.35 * pulse)
        glow = QRadialGradient(self.width() / 2, 250, max(1.0, radius))
        inner = QColor("#ff2d55")
        inner.setAlpha(int(22 + 120 * pulse))
        outer = QColor("#ff2d55")
        outer.setAlpha(0)
        glow.setColorAt(0, inner)
        glow.setColorAt(1, outer)
        p.fillPath(path, QBrush(glow))
        p.end()

    def showEvent(self, event) -> None:  # type: ignore[override]
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._timer.stop()
        super().hideEvent(event)

    def show_song(self, song: Song) -> None:
        self.lbl_title.setText(song.title)
        self.lbl_artist.setText(song.artists or "")
        self.set_lyrics("", [], message="Загружаю текст…")
        self.set_cover(None)
        self._envelope = []
        self._pulse = 0.0
        self.lbl_subtitle.setText("")
        self.lbl_subtitle.hide()

    def set_cover(self, pixmap) -> None:
        if pixmap is not None and not pixmap.isNull():
            self.lbl_cover.setPixmap(pixmap)
            self.lbl_cover.setText("")
            # в панели экрана обложку показывает текстовый блок (не дублируем)
            if self._embedded:
                self.lbl_cover.hide()
        else:
            self.lbl_cover.setPixmap(QPixmap())
            self.lbl_cover.setPixmap(draw_icon("note", 64, "#666"))
            if self._embedded:
                self.lbl_cover.hide()
        if getattr(self, "_art_mode", False):
            self._fill_art_item()
        self._sync_presence()

    def _fill_art_item(self) -> None:
        """Заполняет панель текста обложкой, когда текста нет."""
        self.list_lyrics.clear()
        cover = self.lbl_cover.pixmap()
        if cover is not None and not cover.isNull():
            big = cover.scaled(
                260,
                260,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            icon = QIcon(big)
        else:
            icon = QIcon(draw_icon("note", 200, "#3a3a47"))
        self.list_lyrics.setIconSize(QSize(260, 260))
        item = QListWidgetItem(icon, "")
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.list_lyrics.addItem(item)

    def set_lyrics(
        self,
        plain: str,
        timed: list[tuple[float, str]],
        message: str = "",
        words: Optional[list[list[tuple[float, float, str]]]] = None,
        source: str = "",
    ) -> None:
        """Показывает текст; words - пословные тайминги, выровненные по строкам timed."""
        self._words = [list(line) for line in (words or [])]
        self._word_ranges = []
        timed_lines: list[tuple[float, str]] = []
        for index, item in enumerate(timed):
            start_s, text = float(item[0]), str(item[1])
            word_line = self._words[index] if index < len(self._words) else []
            if word_line:
                layout_text, ranges = word_line_layout(word_line)
                if layout_text:
                    text = layout_text
                self._word_ranges.append(ranges)
            else:
                self._word_ranges.append([])
            timed_lines.append((start_s, text))
        self._timed = timed_lines
        self._active = -1
        self._word_state = (0, -1)
        self._last_position_ms = -1
        self.list_lyrics.clear()
        lines = (
            [text for _, text in self._timed]
            if self._timed
            else [line for line in plain.splitlines() if line.strip()]
        )
        self._art_mode = not lines
        if lines:
            self.list_lyrics.setIconSize(QSize(16, 16))
            for line in lines:
                QListWidgetItem(line, self.list_lyrics)
            self.lbl_empty.hide()
        else:
            # нет текста - показываем крупную обложку, а не надпись
            self._fill_art_item()
            self.lbl_empty.setText(message or "")
            self.lbl_empty.hide()
        self._set_lyrics_credit(source if lines else "")
        self.list_lyrics.scrollToTop()
        self._apply_mpv_subtitles()
        if self._video_active:
            # видео: текст песни не показываем, только субтитры ролика
            self._set_lyrics_overlay(False)
            self.list_lyrics.hide()
            self.lbl_empty.hide()
            self.lbl_subtitle.hide()
        elif not self._text_enabled:
            self.list_lyrics.hide()
            self.lbl_empty.hide()
        self._update_credit_visibility()
        self._sync_presence()

    def _set_lyrics_credit(self, source: str) -> None:
        """Подпись источника текста (lrc.red требует ссылку на сайт)."""
        credit = {
            "lrc.red": (
                'Текст: <a href="https://lrc.red" style="color:#8a8a94; '
                'text-decoration:none;">lrc.red</a>'
            ),
            "lrclib": (
                'Текст: <a href="https://lrclib.net" style="color:#8a8a94; '
                'text-decoration:none;">LRCLIB</a>'
            ),
            "kugou": "Текст: KuGou",
        }.get(str(source or ""), "")
        self._lyrics_credit_html = credit
        label = self.__dict__.get("lbl_lyrics_credit")
        if label is not None:
            label.setText(credit)

    def _update_credit_visibility(self) -> None:
        label = self.__dict__.get("lbl_lyrics_credit")
        if label is None:
            return
        show = bool(self.__dict__.get("_lyrics_credit_html", "")) and bool(
            self.__dict__.get("_timed", [])
        )
        show = show and bool(self.__dict__.get("_text_enabled", False))
        show = show and not bool(self.__dict__.get("_video_active", False))
        show = show and not bool(self.__dict__.get("_video_loading", False))
        label.setVisible(show)

    def set_envelope(self, envelope: list[float]) -> None:
        self._envelope = list(envelope or [])

    def clear_envelope(self) -> None:
        self._envelope = []
        self._pulse = 0.0

    def _tick(self) -> None:
        if self._video_active and self._engine == "mpv" and self._mpv is not None:
            position = self._mpv.position_ms()
        elif self._video_active and self._player is not None:
            position = int(self._player.position())
        else:
            try:
                position = int(self._position())
            except Exception:
                position = -1
        self._last_position_ms = position
        lyric_changed = False
        if self._timed:
            index = active_lyric_index(self._timed, position)
            if index != self._active:
                self._set_active(index)
                lyric_changed = True
            word_ranges = getattr(self, "_word_ranges", [])
            if 0 <= index < len(word_ranges) and word_ranges[index]:
                state = lyrics_word_state(word_ranges[index], max(0, position) / 1000.0)
                if state != getattr(self, "_word_state", (0, -1)):
                    self._word_state = state
                    item = self.list_lyrics.item(index)
                    if item is not None:
                        self.list_lyrics.viewport().update(
                            self.list_lyrics.visualItemRect(item)
                        )
            # при видео текст песни не рисуем: только субтитры ролика (CC)
        if self._video_active or self._video_loading:
            return  # без пульсации, чтобы не мешать видео
        if self._envelope and position >= 0:
            target = envelope_value_at(self._envelope, position, ENVELOPE_WINDOW)
            self._pulse = max(target, self._pulse * 0.86)
        else:
            import math

            self._breath += 0.033
            self._idle_ticks = getattr(self, "_idle_ticks", 0) + 1
            if self._idle_ticks % 3:
                return  # дыхание фона медленное - хватит ~10 кадров/сек
            self._pulse = 0.18 + 0.12 * (1 + math.sin(self._breath * 2.1)) / 2
        painted = getattr(self, "_painted_pulse", -1.0)
        if not lyric_changed and abs(self._pulse - painted) < 0.01:
            return  # пульс визуально тот же — не перерисовываем экран впустую
        self._painted_pulse = self._pulse
        self.update()

    def _set_active(self, index: int) -> None:
        self._word_state = (0, -1)
        if 0 <= self._active < self.list_lyrics.count():
            item = self.list_lyrics.item(self._active)
            font = item.font()
            font.setBold(False)
            item.setFont(font)
            item.setForeground(QBrush(QColor("#999")))
        self._active = index
        if 0 <= index < self.list_lyrics.count():
            item = self.list_lyrics.item(index)
            font = item.font()
            font.setBold(True)
            item.setFont(font)
            item.setForeground(QBrush(QColor("#fff")))
            self.list_lyrics.scrollToItem(
                item, QAbstractItemView.ScrollHint.PositionAtCenter
            )

    # ----- видео -----
    def _show_video_menu(self) -> None:
        """Меню настроек как у YouTube: качество, скорость, субтитры, автовоспр."""
        menu = QMenu(self)
        quality = menu.addMenu("Качество")
        for level in VIDEO_QUALITY_LEVELS:
            action = quality.addAction(level)
            action.setCheckable(True)
            action.setChecked(level == self.cmb_quality.currentText())
            action.triggered.connect(
                lambda _checked=False, lvl=level: self._set_quality(lvl)
            )
        speed = menu.addMenu("Скорость")
        for rate, label in (
            (0.5, "0.5x"),
            (0.75, "0.75x"),
            (1.0, "Обычная"),
            (1.25, "1.25x"),
            (1.5, "1.5x"),
            (2.0, "2x"),
        ):
            action = speed.addAction(label)
            action.setCheckable(True)
            action.setChecked(abs(self._speed - rate) < 0.01)
            action.triggered.connect(lambda _checked=False, r=rate: self._set_speed(r))
        menu.addSeparator()
        subtitles = menu.addAction("Субтитры (C)")
        subtitles.setCheckable(True)
        subtitles.setChecked(self.btn_text.isChecked())
        subtitles.toggled.connect(self.btn_text.setChecked)
        autoplay = menu.addAction("Автовоспроизведение")
        autoplay.setCheckable(True)
        autoplay.setChecked(self.btn_autoplay.isChecked())
        autoplay.toggled.connect(self.btn_autoplay.setChecked)
        fill = menu.addAction("Заполнить экран")
        fill.setCheckable(True)
        fill.setChecked(
            str(
                QSettings("SubQ", "YouTubeMusicWidget").value("video_fill", "false")
                or "false"
            ).lower()
            == "true"
        )
        fill.toggled.connect(self._toggle_video_fill)
        enhance_menu = menu.addMenu("Улучшение видео")
        current_enh = str(
            QSettings("SubQ", "YouTubeMusicWidget").value("video_enhance", "off")
            or "off"
        )
        if current_enh not in ENHANCE_MODES:
            current_enh = "off"
        for key, label in (
            ("off", "Выкл"),
            ("fsr", "FSR 1.0 + Adaptive Sharpen (видео, лёгкий)"),
            ("sharpen", "Adaptive Sharpen (только резкость)"),
            ("anime4k", "Anime4K (мультфильмы, CNN)"),
            ("rife", "RIFE 4.6 (интерполяция 2x, AI / Vulkan)"),
        ):
            action = enhance_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(current_enh == key)
            action.triggered.connect(
                lambda _checked=False, k=key: self._set_enhance_mode(k)
            )
        rtx_vsr = menu.addAction("RTX Video Super Resolution (NVIDIA)")
        rtx_vsr.setCheckable(True)
        rtx_vsr.setChecked(
            str(
                QSettings("SubQ", "YouTubeMusicWidget").value("rtx_vsr", "false")
                or "false"
            ).lower()
            == "true"
        )
        rtx_vsr.toggled.connect(self._toggle_rtx_vsr)
        rtx_hdr = menu.addAction("RTX Video HDR (SDR → HDR, NVIDIA)")
        rtx_hdr.setCheckable(True)
        rtx_hdr.setChecked(
            str(
                QSettings("SubQ", "YouTubeMusicWidget").value("rtx_hdr", "false")
                or "false"
            ).lower()
            == "true"
        )
        rtx_hdr.toggled.connect(self._toggle_rtx_hdr)
        menu.addSeparator()
        autocrop = menu.addAction("Автообрезка чёрных полос")
        autocrop.setCheckable(True)
        crop_settings = QSettings("SubQ", "YouTubeMusicWidget")
        autocrop.setChecked(
            str(crop_settings.value("autocrop", "true")).lower() == "true"
        )

        def _toggle_autocrop(checked: bool) -> None:
            QSettings("SubQ", "YouTubeMusicWidget").setValue(
                "autocrop", "true" if checked else "false"
            )
            if not checked:
                self.apply_autocrop(None)

        autocrop.toggled.connect(_toggle_autocrop)
        local = menu.addAction("Открыть локальное видео…")
        local.triggered.connect(self._open_local_video)
        menu.exec(self.btn_settings.mapToGlobal(self.btn_settings.rect().topLeft()))

    def _set_quality(self, level: str) -> None:
        index = self.cmb_quality.findText(level)
        if index >= 0:
            self.cmb_quality.setCurrentIndex(index)

    def _set_speed(self, rate: float) -> None:
        self._speed = float(rate)
        if self._engine == "mpv" and self._mpv is not None:
            self._mpv.set_speed(self._speed)
        if self._player is not None:
            self._player.setPlaybackRate(self._speed)

    def _on_autoplay_toggled(self, checked: bool) -> None:
        self.autoplay_changed.emit(checked)

    def _on_quality_selected(self, _index: int) -> None:
        self.quality_changed.emit(self.cmb_quality.currentText())

    def _on_text_toggled(self, checked: bool) -> None:
        self.set_text_enabled(checked)
        self.text_toggled.emit(checked)

    def set_text_enabled(self, enabled: bool) -> None:
        """Включает/выключает субтитры и текст песни."""
        self._text_enabled = enabled
        if self._stream_subtitle_path and self._mpv is not None:
            # CC включает и выключает субтитры самого ролика
            self._mpv.set_property("sub-visibility", enabled)
        self._apply_mpv_subtitles()
        self.btn_text.blockSignals(True)
        self.btn_text.setChecked(enabled)
        self.btn_text.blockSignals(False)
        if not enabled:
            self.lbl_subtitle.hide()
            self.list_lyrics.hide()
            self.lbl_empty.hide()
            self._set_lyrics_overlay(False)
            self._update_credit_visibility()
            return
        if self._video_active:
            # При видео кнопка управляет только субтитрами самого ролика
            # (CC выше через sub-visibility); текст песни поверх видео не
            # показываем - он мешает. Текст песни - только в аудио-режиме ниже.
            self._set_lyrics_overlay(False)
            self.list_lyrics.hide()
            self.lbl_empty.hide()
            self.lbl_subtitle.hide()
            self._update_credit_visibility()
            return
        self._set_lyrics_overlay(False)
        self.list_lyrics.show()
        if self._timed or self.list_lyrics.count():
            self.lbl_empty.hide()
        else:
            self.lbl_empty.show()
        self._update_credit_visibility()
        self._sync_presence()
        sizes = self.split_video.sizes()
        if len(sizes) == 2 and sizes[1] < 40:
            total = max(240, self.split_video.height())
            self.split_video.setSizes([int(total * 0.6), int(total * 0.4)])

    def _update_video_text(self) -> None:
        self.btn_video.setToolTip(
            "Видео включено" if self.btn_video.isChecked() else "Видео выключено"
        )

    def _set_vplay_icon(self, playing: bool) -> None:
        set_button_icon(self.btn_vplay, "pause" if playing else "play", 15)

    def _set_vmute_icon(self, muted: bool) -> None:
        set_button_icon(self.btn_vmute, "mute" if muted else "volume", 15)

    def _on_video_toggled(self, checked: bool) -> None:
        import time

        log_video_stack(f"video_toggled checked={checked}")
        now = time.monotonic()
        # двойной клик не должен сразу выключать только что включённое видео
        if not checked and now - getattr(self, "_video_on_at", 0.0) < 0.8:
            self.btn_video.blockSignals(True)
            self.btn_video.setChecked(True)
            self.btn_video.blockSignals(False)
            self._update_video_text()
            return
        if checked:
            self._video_on_at = now
            self.video_requested.emit()
        else:
            self.stop_video()
            self.video_disabled.emit()
        self._update_video_text()

    def play_video(self, path: str) -> None:
        if _find_mpv() and self._play_mpv(path):
            return
        self._play_qmedia(path)

    def _ensure_mpv(self) -> None:
        if self._mpv is not None:
            return
        target = (
            self.video.mpv_target() if hasattr(self.video, "mpv_target") else self.video
        )
        self._mpv = MpvEngine(target, self, config_dir=mpv_config_dir())
        self._mpv.position_changed.connect(self._on_video_position)
        self._mpv.duration_changed.connect(self._on_video_duration)
        self._mpv.playing_changed.connect(self._on_mpv_playing)
        self._mpv.loaded.connect(self._on_mpv_loaded)
        self._mpv.finished.connect(self._on_mpv_finished)
        self._mpv.stopped.connect(self._on_mpv_stopped)
        self._mpv.failed.connect(self._on_mpv_failed)
        self._mpv.audio_exhausted.connect(self._on_mpv_audio_exhausted)
        self._mpv.audio_params_changed.connect(self._on_audio_params)
        self._mpv.surround_unavailable.connect(self._on_surround_unavailable)
        self._mpv.buffering_changed.connect(self._on_buffering)
        self._mpv.hwdec_changed.connect(self._on_mpv_hwdec)

    def play_stream(
        self,
        video_url: str,
        audio_url: str,
        headers: list,
        live: bool = False,
        subtitle_path: str = "",
    ) -> None:
        """Мгновенный старт: mpv играет прямые потоки, пока ничего не скачано.

        live=True для бесконечных потоков (IPTV, радио): конец потока там
        означает обрыв, а не завершение файла.
        """
        self._play_mpv(
            video_url,
            audio_url,
            headers,
            live=live,
            captions=subtitle_path,
        )

    def _play_mpv(
        self,
        path: str,
        audio_source: str = "",
        headers: Optional[list] = None,
        live: bool = False,
        captions: str = "",
    ) -> bool:
        log_video(f"play_video(mpv) path={path[:120]}")
        self._video_stopping = False  # новый запуск отменяет предыдущий stop
        self._stream_live = live
        self._stream_subtitle_path = captions
        self._current_path = path
        self._stream_source = bool(audio_source) or path.startswith(
            ("http://", "https://")
        )
        if self._player is not None:
            self._player.stop()
        self._ensure_mpv()
        assert self._mpv is not None
        self._engine = "mpv"
        self.show()
        self._video_loading = True
        self.update()
        self.set_video_status("Загружаю видео…")
        if not self._mpv.start():
            self._engine = "qt"
            return False
        if self._stream_source:
            # сетевые потоки (IPTV, HLS): переподключение и запас кэша
            self._mpv.set_property(
                "stream-lavf-o",
                "reconnect=1,reconnect_streamed=1,reconnect_delay_max=5",
            )
            self._mpv.set_property("cache-secs", 15)
            self._mpv.set_property("demuxer-readahead-secs", 10)
            self._mpv.set_property("network-timeout", 15)
            # не копим часы просмотра в памяти
            self._mpv.set_property("demuxer-max-back-bytes", "32MiB")
            if live:
                # живой поток: часы вещателя важнее частоты монитора
                self._mpv.set_property("video-sync", "audio")
                self._mpv.set_property("interpolation", "no")
                self._mpv.set_property("cache-pause", True)
                self._mpv.set_property("cache-pause-wait", 2)
                self._mpv.set_property("demuxer-readahead-secs", 20)
            else:
                self._mpv.set_property("video-sync", "display-resample")
                # без генерации промежуточных кадров: греет GPU и даёт перекомпиляции
                self._mpv.set_property("interpolation", "no")
        _LOUDNESS_HOLD.set()  # не мешаем рендеру фоновым анализом
        self._apply_enhancement()
        self._apply_mpv_hwdec()  # d3d11va для RTX, иначе auto-safe
        self._rtx_vf_sent = None  # новый файл: vf применим после hwdec-current
        self._apply_video_fill()  # panscan применяется и к новому файлу
        self._gov_reset()
        self._apply_mpv_audio()
        self._mpv.set_property("pause", False)
        self._mpv.set_property("video-crop", "")  # новая загрузка - без старой обрезки
        self._mpv.set_volume(self.slider_vol.value())
        if self._speed != 1.0:
            self._mpv.set_speed(self._speed)
        self._mpv.load(path, audio_source, headers)
        self._last_progress_ms = -1
        self._last_progress_at = time.monotonic()
        self._video_cache_seen = None
        self._video_cache_seen_at = time.monotonic()
        if self._stream_source:
            self._stall_timer.start()
        else:
            self._stall_timer.stop()
        self.video.show()
        self.video.raise_()
        if hasattr(self.video, "mpv_target"):
            target = self.video.mpv_target()  # окно вывода после stop
            target.setMouseTracking(True)
            target.installEventFilter(self)
        self._layout_video_overlays()
        self.lbl_cover.hide()
        if not getattr(self.window(), "_compact", False):
            self.video_controls.show()
        return True

    def _apply_enhancement(self) -> None:
        """Опция «Улучшение видео»: шейдеры выбранного режима из настроек."""
        if self._mpv is None:
            return
        mode = (
            str(QSettings("SubQ", "YouTubeMusicWidget").value("video_enhance", "off"))
            or "off"
        )
        shaders = enhance_shader_paths(mode)
        self._enhance_shaders = ";".join(shaders)
        self._mpv.set_property("glsl-shaders", self._enhance_shaders)

    def _set_enhance_mode(self, mode: str) -> None:
        mode = str(mode or "off")
        if mode not in ENHANCE_MODES:
            return
        settings = QSettings("SubQ", "YouTubeMusicWidget")
        if mode != "off":
            # RTX VSR/HDR и шейдеры - взаимоисключающие апскейлеры
            settings.setValue("rtx_vsr", "false")
            settings.setValue("rtx_hdr", "false")
        settings.setValue("video_enhance", mode)
        self._apply_enhancement()
        self._apply_rtx_vsr()
        self._gov_reset()  # базовая конфигурация рендера изменилась

    def _toggle_enhancement(self, checked: bool) -> None:
        self._set_enhance_mode("anime4k" if checked else "off")

    # ----- RTX Video Super Resolution / RTX Video HDR (NVIDIA d3d11vpp) -----

    def _rtx_enabled(self) -> bool:
        settings = QSettings("SubQ", "YouTubeMusicWidget")
        for key in ("rtx_vsr", "rtx_hdr"):
            if str(settings.value(key, "false") or "false").lower() == "true":
                return True
        return False

    def _hwdec_is_native(self) -> bool:
        mpv = getattr(self, "_mpv", None)
        getter = getattr(mpv, "hwdec_current", None)
        hwdec = str(getter() or "") if getter is not None else ""
        hwdec = hwdec.lower()
        return hwdec.startswith("d3d11va") and "copy" not in hwdec

    def _rtx_target_pixels(self) -> tuple[int, int]:
        video = getattr(self, "video", None)
        if video is None:
            return 0, 0
        try:
            dpr = float(video.devicePixelRatioF())
        except Exception:
            dpr = 1.0
        return (
            int(round(video.width() * dpr)),
            int(round(video.height() * dpr)),
        )

    def _toggle_rtx_vsr(self, checked: bool) -> None:
        QSettings("SubQ", "YouTubeMusicWidget").setValue(
            "rtx_vsr", "true" if checked else "false"
        )
        self._rtx_enabled_changed(checked)

    def _toggle_rtx_hdr(self, checked: bool) -> None:
        QSettings("SubQ", "YouTubeMusicWidget").setValue(
            "rtx_hdr", "true" if checked else "false"
        )
        self._rtx_enabled_changed(checked)

    def _rtx_enabled_changed(self, enabled: bool) -> None:
        if enabled:
            # RTX-фильтр и Anime4K не накладываем друг на друга
            QSettings("SubQ", "YouTubeMusicWidget").setValue("video_enhance", "off")
            self._enhance_shaders = ""
            if self._mpv is not None:
                self._mpv.set_property("glsl-shaders", "")
            self._ensure_rtx_hwdec()
        self._apply_rtx_vsr()
        if enabled:
            self._gov_reset()

    def _ensure_rtx_hwdec(self) -> None:
        """d3d11vpp живёт только на нативном d3d11va: переключаем декодер."""
        mpv = getattr(self, "_mpv", None)
        if mpv is None or not getattr(self, "_video_active", False):
            return
        if self._hwdec_is_native():
            return
        self._mpv_hwdec_value = "d3d11va"
        mpv.set_property("hwdec", "d3d11va")
        log_video("rtx video: switch hwdec=d3d11va")
        refresh = getattr(mpv, "refresh_hwdec", None)
        if refresh is not None:
            QTimer.singleShot(700, refresh)

    def _apply_mpv_hwdec(self) -> None:
        """hwdec для нового файла: d3d11va при RTX, иначе auto-safe."""
        mpv = getattr(self, "_mpv", None)
        if mpv is None:
            return
        hwdec = "d3d11va" if self._rtx_enabled() else "auto-safe"
        if getattr(self, "_mpv_hwdec_value", "") == hwdec:
            return
        self._mpv_hwdec_value = hwdec
        mpv.set_property("hwdec", hwdec)

    def _on_mpv_hwdec(self, hwdec: str) -> None:
        """mpv ответил hwdec-current: применяем/снимаем RTX-фильтр."""
        self._apply_rtx_vsr()

    def _apply_rtx_vsr(self) -> None:
        """RTX VSR/HDR через d3d11vpp (только нативный d3d11va) или RIFE в vf."""
        mpv = getattr(self, "_mpv", None)
        if mpv is None:
            return
        settings = QSettings("SubQ", "YouTubeMusicWidget")
        mode = str(settings.value("video_enhance", "off") or "off")
        vsr = str(settings.value("rtx_vsr", "false") or "false").lower() == "true"
        hdr = str(settings.value("rtx_hdr", "false") or "false").lower() == "true"
        vf = ""
        active = bool(getattr(self, "_video_active", False))
        if mode == "rife":
            vf = rife_vf_string() if active else ""
        elif (vsr or hdr) and active and self._hwdec_is_native():
            src_w, src_h = 0, 0
            size_getter = getattr(mpv, "video_size", None)
            if size_getter is not None:
                src_w, src_h = size_getter()
            scale = 0.0
            if vsr:
                tw, th = self._rtx_target_pixels()
                scale = rtx_vsr_scale(
                    src_w, src_h, tw, th, fill=self._video_fill_enabled()
                )
            vf = rtx_vf_string(scale, hdr=hdr)
        if getattr(self, "_rtx_vf_sent", None) == vf:
            return
        self._rtx_vf_sent = vf
        mpv.set_property("vf", vf)
        log_video(
            f"video filter: vf={vf!r} (mode={mode} vsr={vsr} hdr={hdr} active={active})"
        )

    def _schedule_rtx_apply(self) -> None:
        """Размер окна сменился: пересчитать масштаб VSR после паузы."""
        if not self._rtx_enabled():
            return
        timer = getattr(self, "_rtx_apply_timer", None)
        if timer is None:
            timer = self._rtx_apply_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._apply_rtx_vsr)
        timer.start(350)

    def _video_fill_enabled(self) -> bool:
        return (
            str(
                QSettings("SubQ", "YouTubeMusicWidget").value("video_fill", "false")
                or "false"
            ).lower()
            == "true"
        )

    def _toggle_video_fill(self, checked: bool) -> None:
        QSettings("SubQ", "YouTubeMusicWidget").setValue(
            "video_fill", "true" if checked else "false"
        )
        self._apply_video_fill()

    def _apply_video_fill(self) -> None:
        """«Заполнить экран»: panscan в mpv, режим канваса в Qt-пути.

        Без него сохраняем пропорции (полосы), с ним — картинка
        тянется под весь экран с обрезкой краёв.
        """
        fill = self._video_fill_enabled()
        if self._mpv is not None:
            self._mpv.set_property("panscan", panscan_for_fill(fill))
        expanding = fill or self.window().isFullScreen()
        self.video.setAspectRatioMode(
            Qt.AspectRatioMode.KeepAspectRatioByExpanding
            if expanding
            else Qt.AspectRatioMode.KeepAspectRatio
        )
        self.video.update()
        self._apply_rtx_vsr()  # «Заполнить экран» меняет требуемый масштаб VSR

    def _gov_reset(self) -> None:
        """Сброс регулятора нагрузки на новый файл: базовая конфигурация рендера."""
        self._gov_step = 0
        self._gov_healthy = 0
        self._gov_last = None
        self._gov_base = {
            "interpolation": "no",
            "glsl-shaders": getattr(self, "_enhance_shaders", ""),
            "scale": getattr(self, "_enhance_scale", "bilinear"),
            "cscale": getattr(self, "_enhance_cscale", "bilinear"),
            "dscale": getattr(self, "_enhance_dscale", "bilinear"),
        }
        timer = getattr(self, "_gov_timer", None)
        if timer is None:
            timer = self._gov_timer = QTimer(self)
            timer.timeout.connect(self._governor_tick)
        timer.start(2000)

    def _governor_tick(self) -> None:
        if self._mpv is None or getattr(self, "_video_stopping", False):
            timer = getattr(self, "_gov_timer", None)
            if timer is not None:
                timer.stop()
            return
        drops, frames = self._mpv.frame_stats()
        last = getattr(self, "_gov_last", None)
        self._gov_last = (drops, frames)
        if last is None:
            return
        dd, df = drops - last[0], frames - last[1]
        if dd < 0 or df < 0:
            return  # seek/перезагрузка: окно недействительно
        new_step, self._gov_healthy = governor_decide(
            dd, df, getattr(self, "_gov_step", 0), getattr(self, "_gov_healthy", 0)
        )
        if new_step != getattr(self, "_gov_step", 0):
            self._gov_step = new_step
            self._apply_governor_step()
            log_video(f"governor: step={new_step} (dropped {dd}/{df})")

    def _apply_governor_step(self) -> None:
        """Ступени: 1 - без интерполяции, 2 - без шейдеров, 3 - bilinear-масштаб."""
        step = getattr(self, "_gov_step", 0)
        base = getattr(self, "_gov_base", {}) or {}
        interp = base.get("interpolation", "no")
        shaders = base.get("glsl-shaders", "")
        scales = {k: base.get(k, "bilinear") for k in ("scale", "cscale", "dscale")}
        if step >= 1:
            interp = "no"
        if step >= 2:
            shaders = ""
        if step >= 3:
            scales = {k: "bilinear" for k in scales}
        self._mpv.set_property("interpolation", interp)
        self._mpv.set_property("glsl-shaders", shaders)
        for key, value in scales.items():
            self._mpv.set_property(key, value)

    def _toggle_dialogue(self) -> None:
        """Быстрый переключатель режима «Диалоги»: auto -> on -> off -> auto."""
        settings = QSettings("SubQ", "YouTubeMusicWidget")
        current = str(settings.value("dialogue_mode", "auto") or "auto")
        settings.setValue(
            "dialogue_mode", {"auto": "on", "on": "off"}.get(current, "auto")
        )
        self._sync_dialogue_button()
        self._apply_mpv_audio()

    def _sync_dialogue_button(self) -> None:
        if not hasattr(self, "btn_dialogue"):
            return
        mode = (
            str(QSettings("SubQ", "YouTubeMusicWidget").value("dialogue_mode", "auto"))
            or "auto"
        )
        self.btn_dialogue.blockSignals(True)
        self.btn_dialogue.setChecked(mode != "off")
        self.btn_dialogue.setText("Диалоги авто" if mode == "auto" else "Диалоги")
        self.btn_dialogue.setToolTip(
            f"Режим «Диалоги» (центр громче, мягкая компрессия): {mode}; клик - переключить"
        )
        self.btn_dialogue.blockSignals(False)

    def _apply_mpv_audio(self) -> None:
        if self._mpv is None:
            return
        local_path = getattr(self, "_current_path", "") or ""
        if self._stream_source or str(local_path).startswith(("http://", "https://")):
            local_path = ""
        if (
            local_path
            and Path(local_path).exists()
            and loudness_gain_for(local_path, -23.0) is None
        ):
            _queue_loudness_measure(self, local_path, has_video=True)
        apply_mpv_audio(
            self._mpv,
            QSettings("SubQ", "YouTubeMusicWidget"),
            self._mpv.audio_source_channels(),
            local_path=local_path,
            track_ordinal=self._mpv.audio_ordinal(),
        )

    def apply_autocrop(self, crop) -> None:
        """Обрезка запечённых чёрных полос (значения от CropDetectWorker)."""
        if self._mpv is None:
            return
        if not crop:
            self._mpv.set_property("video-crop", "")
            self._crop_active = False
            return
        w, h, x, y = crop
        self._mpv.set_property("video-crop", f"{w}x{h}+{x}+{y}")
        self._last_crop = crop
        self._crop_active = True
        log_video(f"autocrop applied {w}x{h}+{x}+{y}")

    def _on_surround_unavailable(self, channels: int) -> None:
        self.set_video_status(f"5.1 недоступно: колонки в режиме {channels} каналов")

    def _on_audio_params(self, _channels: int) -> None:
        settings = QSettings("SubQ", "YouTubeMusicWidget")
        if str(settings.value("mpv_51", "false")).lower() == "true":
            self._apply_mpv_audio()

    def _on_mpv_loaded(self) -> None:
        if self._video_stopping:
            # stop пришёл раньше, чем mpv успел открыть файл: не «оживаем» снова
            if self._mpv is not None:
                self._mpv.stop_media()
            return
        self._video_active = True
        self._video_loading = False
        self._apply_mpv_audio()  # кодек известен: компрессор только для не-AC-3
        if (
            str(
                QSettings("SubQ", "YouTubeMusicWidget").value("video_enhance", "off")
                or "off"
            )
            == "rife"
        ):
            self._apply_rtx_vsr()  # RIFE включаем после появления активного видео
        self._sync_dialogue_button()
        if self._stream_source:
            # счётчик сбрасываем только после устойчивого воспроизведения
            QTimer.singleShot(30000, self._maybe_reset_stream_retries)
        else:
            self._stream_retries = 0
        if self._pending_seek_ms and self._mpv is not None:
            # продолжаем с той же секунды после переподключения/смены качества
            self._mpv.seek(self._pending_seek_ms / 1000.0)
            self._pending_seek_ms = 0
        if getattr(self, "_pending_paused", False):
            self._pending_paused = False
            if self._mpv is not None:
                self._mpv.pause()
                self._set_vplay_icon(False)
        self.video.show()
        self._layout_video_overlays()
        self.lbl_cover.hide()
        self.set_video_status("")
        self._fit_video_pane()
        if self._stream_subtitle_path:
            # у ролика есть свои субтитры - они приоритетнее текста песни
            self._mpv._send(["sub-add", self._stream_subtitle_path, "select"])
            self._mpv.set_property("sub-visibility", bool(self._text_enabled))
            self._mpv_subtitles = True
        else:
            self._apply_mpv_subtitles()
        # при видео текст песни не показываем: только субтитры ролика
        self._set_lyrics_overlay(False)
        self.lbl_subtitle.hide()
        self._sync_presence()
        update_size = getattr(self.window(), "_update_compact_size", None)
        if update_size is not None:
            update_size()
        self._controls_timer.start()

    def _on_mpv_playing(self, playing: bool) -> None:
        self._set_vplay_icon(playing)

    def _on_mpv_stopped(self) -> None:
        """Ручной stop из меню mpv: гасим видео-панель, трек не переключаем."""
        if not (self._video_active or self._video_loading):
            return  # штатный stop_video() уже всё сделал
        log_video("mpv stopped externally -> stop_video")
        self.stop_video()

    def _maybe_reset_stream_retries(self) -> None:
        if self._video_active and self._stream_source:
            self._stream_retries = 0

    def _on_mpv_finished(self) -> None:
        """Конец файла: у живого потока это обрыв - переподключаемся."""
        if self._stream_live and self._stream_retries < 5:
            self._stream_retries += 1
            log_video(f"stream ended, reconnect {self._stream_retries}/5")
            self.set_video_status(f"Переподключаю поток ({self._stream_retries}/5)…")
            self.stream_retry.emit(0)
            return
        self.video_finished.emit()

    def _on_mpv_audio_exhausted(self, _gen: int) -> None:
        """Аудиопоток мёртв: виджет резолвит свежую ссылку только на аудио."""
        handler = getattr(self.window(), "_refresh_video_audio", None)
        if handler is not None:
            handler()

    def _on_mpv_failed(self, message: str) -> None:
        log_video(f"mpv failed: {message}")
        if self._stream_source and self._stream_retries < 5:
            self._stream_retries += 1
            position = self._mpv.position_ms() if self._mpv is not None else 0
            log_video(f"video stream retry {self._stream_retries}/5 at {position} ms")
            self.set_video_status(f"Переподключаю поток ({self._stream_retries}/5)…")
            self.stream_retry.emit(position)
            return
        self.set_video_status("mpv: видео не открылось")
        self.stop_video()
        self.video_failed.emit()

    def _play_qmedia(self, path: str) -> None:
        if self._player is None:
            self.set_video_status("Видео недоступно (QtMultimedia)")
            return
        # как в _play_mpv: новый запуск отменяет предыдущий stop, иначе
        # _on_media_status навсегда проигнорирует LoadedMedia и экран
        # останется в текстовой панели поверх «невидимого» видео
        self._video_stopping = False
        log_video(f"play_video path={path}")
        if hasattr(self.video, "clear_frame"):
            self.video.clear_frame()
        self._video_loading = True
        self.update()
        self.set_video_status("Загружаю видео…")
        self._player.setSource(QUrl.fromLocalFile(path))
        self._player.play()
        self.video_controls.show()
        QTimer.singleShot(0, self._layout_video_overlays)

    def _open_local_video(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Открыть видео",
            "",
            "Видео (*.mp4 *.mkv *.webm *.mov *.avi)",
        )
        if path:
            self.local_video_requested.emit(path)

    def begin_video_load(self) -> None:
        """Сразу показывает видео-область, пока файл качается."""
        if self._player is None:
            return
        self.show()
        self.video.show()
        self.video.raise_()
        self._layout_video_overlays()
        self.lbl_cover.hide()
        self._video_loading = True
        self.update()
        self.set_video_status("Загружаю видео...")

    def set_video_status(self, text: str) -> None:
        if text:
            self.lbl_video_status.setText(text)
            self.lbl_video_status.show()
            if self._video_active:
                self._status_timer.start()
        else:
            self.lbl_video_status.setText("")
            self.lbl_video_status.hide()

    def set_comments_video_id(self, video_id: str) -> None:
        if video_id == self._comments_video_id:
            return
        self._comments_video_id = video_id
        self._comments_loaded_for = ""
        self.list_comments.clear()
        self.lbl_comments_head.setText("Комментарии")
        self.btn_comments.setEnabled(bool(video_id))
        if not video_id and self.panel_comments.isVisible():
            self.panel_comments.hide()
            self.btn_comments.blockSignals(True)
            self.btn_comments.setChecked(False)
            self.btn_comments.blockSignals(False)

    def set_comments_loading(self) -> None:
        self.list_comments.clear()
        self.list_comments.addItem("Загружаю комментарии…")

    def set_comments(self, comments: list) -> None:
        self._comments_loaded_for = self._comments_video_id
        self.list_comments.clear()
        if not comments:
            self.list_comments.addItem("Комментариев нет или они отключены")
            return
        self.lbl_comments_head.setText(f"Комментарии · {len(comments)}")
        for entry in comments:
            head = str(entry.get("author") or "?")
            if entry.get("time_text"):
                head += f" · {entry['time_text']}"
            likes = int(entry.get("likes") or 0)
            if likes:
                head += f" · ♥ {likes}"
            self.list_comments.addItem(
                QListWidgetItem(f"{head}\n{entry.get('text', '')}")
            )

    def set_comments_error(self, message: str) -> None:
        self.list_comments.clear()
        self.list_comments.addItem(f"Комментарии недоступны: {message[:120]}")

    def set_similar_songs(self, songs) -> None:
        """Заполняет панель похожих (музыка/видео по своим источникам)."""
        self._similar_songs = list(songs or [])
        self.list_similar_panel.clear()
        for s in self._similar_songs:
            self.list_similar_panel.add_song(s)

    def _toggle_similar(self, checked: bool) -> None:
        self.panel_similar.setVisible(checked)
        if checked:
            self._layout_video_overlays()
            self.panel_similar.raise_()

    def _toggle_comments(self, checked: bool) -> None:
        self.panel_comments.setVisible(checked)
        if checked:
            self._layout_video_overlays()
            self.panel_comments.raise_()
            vid = self._comments_video_id
            if vid and self._comments_loaded_for != vid:
                self.comments_requested.emit(vid)

    def stop_video(self) -> None:
        self._video_stopping = True  # поздний file-loaded не должен «оживить» видео
        self._pending_seek_ms = 0  # забытая позиция не применяется к следующему видео
        self._pending_paused = False
        _LOUDNESS_HOLD.clear()
        self.panel_comments.hide()
        self.btn_comments.blockSignals(True)
        self.btn_comments.setChecked(False)
        self.btn_comments.blockSignals(False)
        self.panel_similar.hide()
        self.btn_similar.blockSignals(True)
        self.btn_similar.setChecked(False)
        self.btn_similar.blockSignals(False)
        self._stall_timer.stop()
        self._reset_video_cache_watch()
        self._buffering = False
        if self._mpv is not None:
            # процесс mpv не убиваем: иначе следующее видео стартует
            # заново и может остаться без звука (гонка за аудио-устройство)
            self._mpv.stop_media()
        self._engine = "qt"
        if hasattr(self.video, "hide_mpv"):
            self.video.hide_mpv()
        if self._player is not None:
            self._player.stop()
            self._player.setSource(QUrl())
        if hasattr(self.video, "clear_frame"):
            self.video.clear_frame()
        self._video_active = False
        self._video_loading = False
        self._status_timer.stop()
        self.video.hide()
        self.video_controls.hide()
        self.lbl_subtitle.hide()
        if not self._embedded:
            self.lbl_cover.show()
        self.set_video_status("")
        self._apply_mpv_subtitles()
        self._set_lyrics_overlay(False)
        self._fit_video_pane()
        self._sync_presence()
        if getattr(self.window(), "_compact", False):
            update_size = getattr(self.window(), "_update_compact_size", None)
            if update_size is not None:
                update_size()
        self.video_stopped.emit()

    def _fs_pause_for_transition(self) -> None:
        """Ставим mpv на паузу перед resize в/из fullscreen.

        Перестройка VO (новый размер окна, у Anime4K — перекомпиляция шейдеров
        на 4–14 с) блокирует видеопоток: на паузе звук не успевает уйти в
        underrun/desync, а после перехода A/V остаётся синхронным.
        """
        self._fs_was_playing = False
        if self._engine != "mpv" or self._mpv is None or not self._video_active:
            return
        if getattr(self._mpv, "paused", False):
            return
        self._fs_was_playing = True
        self._mpv.set_property("pause", True)

    def _fs_resume_after_transition(self) -> None:
        if not getattr(self, "_fs_was_playing", False):
            return
        self._fs_was_playing = False
        if self._engine == "mpv" and self._mpv is not None and self._video_active:
            self._apply_rtx_vsr()  # применить новый масштаб VSR до снятия паузы
            log_video("fullscreen transition: resume playback")
            self._mpv.set_property("pause", False)

    def toggle_video_pause(self) -> bool:
        """Пауза/продолжение видео. True, если теперь играет."""
        self._fs_was_playing = False  # ручное переключение отменяет авто-возобновление
        if self._engine == "mpv" and self._mpv is not None:
            return self._mpv.toggle_pause()
        if self._player is None:
            return False
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.pause()
            return False
        self._player.play()
        return True

    def _on_media_status(self, status) -> None:
        log_video(f"media_status={status.name}")
        if self._video_stopping:
            return  # после stop поздние статусы не должны снова показать видео
        if status in (
            QMediaPlayer.MediaStatus.LoadedMedia,
            QMediaPlayer.MediaStatus.BufferedMedia,
        ):
            if self._player is not None and self._player.hasVideo():
                self._video_active = True
                self._video_loading = False
                if self.__dict__.get("_pending_seek_ms", 0):
                    self._player.setPosition(int(self._pending_seek_ms))
                    self._pending_seek_ms = 0
                if self.__dict__.get("_pending_paused", False):
                    self._pending_paused = False
                    self._player.pause()
                    self._set_vplay_icon(False)
                self.video.show()
                self.video.raise_()
                self.lbl_cover.hide()
                self._fit_video_pane()
                self._controls_timer.start()
                self.set_video_status("")
                log_video("video sink ready (hasVideo=True)")
            else:
                self.set_video_status("В файле нет видео-дорожки")
                log_video("no video stream in file")
                self.stop_video()
                self.video_failed.emit()
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.video_finished.emit()
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self.set_video_status("Плеер не смог открыть видео")
            log_video("invalid media")
            self.stop_video()
            self.video_failed.emit()
        elif status == QMediaPlayer.MediaStatus.NoMedia:
            position = self._player.position() if self._player is not None else -1
            duration = self._player.duration() if self._player is not None else -1
            log_video(f"NoMedia position={position} duration={duration}")

    def _on_media_error(self, error, error_string: str) -> None:
        log_video(f"player_error={error.name} {error_string}")

    @property
    def video_active(self) -> bool:
        return self._video_active

    def _video_position_ms(self) -> int:
        if self._engine == "mpv" and self._mpv is not None:
            return self._mpv.position_ms()
        return int(self._player.position()) if self._player is not None else 0

    def _on_video_position(self, ms: int) -> None:
        if ms != self._last_progress_ms:
            self._last_progress_ms = ms
            self._last_progress_at = time.monotonic()
        if self._video_active and self.lbl_video_status.text().startswith("Загружаю"):
            # видео уже играет - надпись загрузки больше не нужна
            self.set_video_status("")
        if not self.slider_pos.isSliderDown():
            self.slider_pos.blockSignals(True)
            self.slider_pos.setValue(int(ms))
            self.slider_pos.blockSignals(False)
        self.lbl_time.setText(format_ms(ms))
        self.lbl_time_total.setText(format_ms(self.slider_pos.maximum()))

    def _on_buffering(self, buffering: bool) -> None:
        """mpv ждёт данных: показываем это как буферизацию, а не зависание."""
        self._buffering = bool(buffering)
        if not self._video_active:
            return
        if buffering:
            self.set_video_status("Буферизация…")
        elif self.lbl_video_status.text() == "Буферизация…":
            self.set_video_status("")

    def _reset_video_cache_watch(self) -> None:
        self._video_cache_seen = None
        self._video_cache_seen_at = time.monotonic()

    def _video_is_frozen(self) -> bool:
        """Картинка замерла, а звук идёт: конец кэша видео-демuxer-а не движется,
        хотя позиция (аудиочасы) уходит вперёд. Видеопоток умер (403/EOF прокси),
        отдельный аудиопоток продолжает играть — обычный сторожок по time-pos
        этот случай не видит. Только для VOD-стримов (не live, не локальные)."""
        if self._stream_live or not self._video_active or self._buffering:
            self._reset_video_cache_watch()
            return False
        getter = getattr(self._mpv, "video_cache_end", None)
        if getter is None:
            self._reset_video_cache_watch()
            return False
        try:
            cache_end = getter()
        except Exception:
            self._reset_video_cache_watch()
            return False
        if cache_end is None:
            # кэш временно недоступен (seek/переинициализация): не копим age
            self._reset_video_cache_watch()
            return False
        now = time.monotonic()
        seen = getattr(self, "_video_cache_seen", None)
        if seen is None or abs(cache_end - seen) > 0.05:
            self._video_cache_seen = cache_end
            self._video_cache_seen_at = now
            return False
        age = now - getattr(self, "_video_cache_seen_at", now)
        return video_stalled(
            self._mpv.position_ms() / 1000.0,
            cache_end,
            age,
            paused=getattr(self._mpv, "paused", False),
            buffering=self._buffering,
        )

    def _retry_stream_now(self, position: int, reason: str) -> None:
        """Общий путь восстановления: свежий resolve с текущей позиции (до 5 раз)."""
        log_video(reason)
        self._last_progress_at = time.monotonic()
        self._reset_video_cache_watch()
        if self._stream_retries >= 5:
            self.set_video_status("Канал не отвечает")
            self.video_finished.emit()
            return
        self._stream_retries += 1
        self.set_video_status(
            f"Поток завис — переподключаю ({self._stream_retries}/5)…"
        )
        self.stream_retry.emit(position)

    def _check_stream_stall(self) -> None:
        """Сторожок: позиция не растёт - считаем поток зависшим и переподключаем."""
        if (
            not self._stream_source
            or self._mpv is None
            or self._mpv.paused
            or not (self._video_active or self._video_loading)
        ):
            self._last_progress_at = time.monotonic()
            self._reset_video_cache_watch()
            return
        if self._video_is_frozen():
            position = max(0, self._mpv.position_ms())
            cache_end = self._mpv.video_cache_end()
            self._retry_stream_now(
                position,
                f"video frozen: cache_end={cache_end} at {position} ms "
                f"(audio keeps playing, video stream dead)",
            )
            return
        stalled = time.monotonic() - self._last_progress_at
        limit = 25.0 if self._video_loading else (20.0 if self._buffering else 12.0)
        if stalled < limit:
            return
        position = max(0, self._mpv.position_ms())
        self._retry_stream_now(
            position,
            f"stream stalled {stalled:.1f}s at {position} ms "
            f"buffering={self._buffering}",
        )

    def _on_video_duration(self, ms: int) -> None:
        self.slider_pos.setRange(0, int(ms))
        self._on_video_position(self._video_position_ms())

    def _seek_video(self, value: int) -> None:
        if self._engine == "mpv" and self._mpv is not None:
            self._reset_video_cache_watch()  # seek сбрасывает кэш: не ложное зависание
            self._mpv.seek(value / 1000.0)
            return
        if self._player is not None:
            self._player.setPosition(int(value))

    def _set_video_volume(self, value: int) -> None:
        QSettings("SubQ", "YouTubeMusicWidget").setValue("volume", int(value))
        if self._engine == "mpv" and self._mpv is not None:
            self._mpv.set_volume(value)
        if self._audio_out is not None:
            self._audio_out.setVolume(value / 100)

    def _toggle_video_play(self) -> None:
        playing = self.toggle_video_pause()
        self._set_vplay_icon(playing)

    def _seek_by(self, delta_ms: int) -> None:
        if self._engine == "mpv" and self._mpv is not None:
            self._reset_video_cache_watch()
            self._mpv.seek_relative(delta_ms / 1000.0)
            return
        if self._player is None:
            return
        target = max(
            0, min(self._player.duration(), self._player.position() + delta_ms)
        )
        self._player.setPosition(target)

    def _stop_video_playback(self) -> None:
        if self._engine == "mpv" and self._mpv is not None:
            self._reset_video_cache_watch()
            self._mpv.pause()
            self._mpv.seek(0)
            self._set_vplay_icon(False)
            return
        if self._player is not None:
            self._player.stop()
            self._player.setPosition(0)
        self._set_vplay_icon(False)

    def _toggle_autocrop(self) -> None:
        """A: быстро убрать/вернуть обрезку (вшитые субтитры в полях)."""
        if self._mpv is None:
            return
        if self._crop_active:
            self.apply_autocrop(None)
            self.set_video_status("Автообрезка выключена")
        elif self._last_crop:
            self.apply_autocrop(self._last_crop)
            self.set_video_status("Автообрезка включена")

    def _toggle_mute(self) -> None:
        if self._engine == "mpv" and self._mpv is not None:
            muted = self._mpv.toggle_mute()
            self._set_vmute_icon(muted)
            return
        if self._audio_out is None:
            return
        muted = not self._audio_out.isMuted()
        self._audio_out.setMuted(muted)
        self._set_vmute_icon(muted)

    def _nudge_volume(self, delta: int) -> None:
        """Громкость колесом мыши: -5..+5 за щелчок."""
        value = max(0, min(100, self.slider_vol.value() + delta))
        self.slider_vol.setValue(value)  # valueChanged -> _set_video_volume
        self.set_video_status(f"Громкость {value}%")

    def has_content(self) -> bool:
        """Есть ли что показывать: видео, обложка, текст или субтитры."""
        cover = self.lbl_cover.pixmap()
        has_cover = cover is not None and not cover.isNull()
        return (
            self._video_active
            or has_cover
            or bool(self._timed)
            or self.list_lyrics.count() > 0
        )

    def _sync_presence(self) -> None:
        """Панель скрывается совсем, когда показывать нечего (нет видео и текста)."""
        if getattr(self.window(), "_compact", False) and not self._video_active:
            # в мини-плеере хватает нижней панели с обложкой
            self.setVisible(False)
            return
        has_content = self.has_content()
        update_split = getattr(self.window(), "_update_main_split_visibility", None)
        if update_split is not None:
            update_split()
        main_split = getattr(self.window(), "main_split", None)
        sizes = main_split.sizes() if main_split is not None else []
        total = sum(sizes)
        if has_content:
            self.setVisible(True)
            # панель могла быть показана заранее (для окна mpv): при переходе
            # из «пусто» в «есть контент» выравниваем размер сами
            if (
                not getattr(self, "_was_present", False)
                and main_split is not None
                and total > 0
                and sizes[0] < total * 0.3
            ):
                share = int(total * 0.55)
                main_split.setSizes([share, max(1, total - share)])
            self._was_present = True
            return
        self._was_present = False
        if self.isVisible():
            self.setVisible(False)
        if main_split is not None and total > 0:
            # контент поднимается вверх, серой зоны не остаётся
            main_split.setSizes([0, total])

    def _set_lyrics_overlay(self, on: bool) -> None:
        """Во время видео текст плавает поверх картинки с прозрачной подложкой."""
        if on == self._lyrics_overlay:
            return
        self._lyrics_overlay = on
        if on:
            if not self._lyrics_normal_qss:
                self._lyrics_normal_qss = self.list_lyrics.styleSheet()
            self.list_lyrics.setParent(self)
            self.list_lyrics.setStyleSheet(
                """
                QListWidget { background: rgba(0,0,0,0.35); border-radius: 10px;
                              color:#f4f4f7; font-size: 12px; padding: 8px; }
                QListWidget::item { padding: 3px 6px; }
                """
            )
            self.list_lyrics.show()
        else:
            self.list_lyrics.setParent(self.split_video)
            self.split_video.addWidget(self.list_lyrics)
            if self._lyrics_normal_qss:
                self.list_lyrics.setStyleSheet(self._lyrics_normal_qss)
        self._layout_video_overlays()

    def _apply_mpv_subtitles(self) -> None:
        """При видео субтитры - только CC самого ролика (подключаются в
        _on_mpv_loaded через sub-add и управляются sub-visibility).
        Текст песни поверх видео не показываем: он только мешает.
        Текст песни виден только в аудио-режиме отдельной панелью."""
        if self._mpv is None or self._stream_subtitle_path:
            return
        if self._mpv_subtitles:
            self._mpv.clear_subtitles()
        self._mpv_subtitles = False

    def _fit_video_pane(self) -> None:
        """Видео занимает всю панель; без видео - текст или обложка."""
        if self._video_active:
            # мини-обложка под видео не нужна: она есть в нижней панели
            self.list_lyrics.hide()
            self.split_video.setSizes([1, 0])
        else:
            self.list_lyrics.show()
            self.split_video.setSizes([0, 1])
        # сплиттер переехал - оверлеи (субтитры/текст/управление) пересчитать
        # под новую геометрию видео, иначе они остаются на старом месте и
        # перекрывают видео после перехода к следующему треку/видео
        self._layout_video_overlays()
        self._update_credit_visibility()

    def _normal_video_height(self) -> int:
        return 120 if self._embedded else 220

    def _show_controls_temp(self) -> None:
        """Показывает управление и перезапускает таймер автоскрытия."""
        if getattr(self.window(), "_compact", False):
            return
        if self._video_active:
            self.video_controls.show()
            self.video_controls.raise_()
            if self.lbl_video_status.text():
                self.lbl_video_status.show()
                self.lbl_video_status.raise_()
                self._status_timer.start()
            self._controls_timer.start()
        elif self._video_active:
            self._controls_timer.start()
            if self._mpv is not None:
                self._mpv.set_property("sub-pos", 88)
        self.window().unsetCursor()

    def _auto_hide_status(self) -> None:
        """Прячет строку статуса во время видео, если мышь не на ней."""
        if not self._video_active:
            return
        if self.lbl_video_status.underMouse():
            self._status_timer.start()
            return
        if (
            self._player is not None
            and self._player.playbackState() == QMediaPlayer.PlaybackState.PausedState
        ):
            self._status_timer.start()
            return
        self.lbl_video_status.hide()

    def _pointer_over_controls(self) -> bool:
        """Курсор над панелью управления (включая её дочерние элементы)."""
        cursor = QCursor.pos()
        for widget in (self.video_controls, self.lbl_video_status):
            if not widget.isVisible():
                continue
            if widget.rect().contains(widget.mapFromGlobal(cursor)):
                return True
        return False

    def _hide_controls_if_fullscreen(self) -> None:
        """Прячет управление, когда видео идёт и мышь не рядом (как YouTube)."""
        if not self._video_active:
            return
        # видео в полном экране занимает всё, поэтому underMouse() у него
        # всегда True - учитываем только панель управления и строку статуса
        if self._pointer_over_controls():
            self._controls_timer.start()
            return
        paused = False
        if self._engine == "mpv" and self._mpv is not None:
            paused = self._mpv.paused
        elif self._player is not None:
            paused = (
                self._player.playbackState() == QMediaPlayer.PlaybackState.PausedState
            )
        if paused:
            self._controls_timer.start()
            return
        self.video_controls.hide()
        self.lbl_video_status.hide()
        if self._mpv is not None:
            self._mpv.set_property("sub-pos", 96)
        if self.window().isFullScreen():
            self.window().setCursor(Qt.CursorShape.BlankCursor)

    def _toggle_fullscreen(self) -> None:
        if self.window().isFullScreen():
            self._exit_fullscreen()
        else:
            self._enter_fullscreen()

    def _layout_video_overlays(self) -> None:
        """Располагает управление, статус и субтитры поверх видео."""
        fullscreen = self.window().isFullScreen()
        if fullscreen:
            self.video.lower()
        if not self.video.isVisible():
            if self.panel_comments.isVisible():
                panel_w = max(220, min(320, self.width() - 16))
                self.panel_comments.setGeometry(
                    8,
                    8,
                    panel_w,
                    max(120, self.height() - 16),
                )
                self.panel_comments.raise_()
            return
        top_left = self.video.mapTo(self, QPoint(0, 0))
        video = QRect(top_left, self.video.size())
        if video.width() <= 0 or video.height() <= 0:
            return
        margin = 24 if fullscreen else 8
        controls_h = max(38, self.video_controls.sizeHint().height())
        self.video_controls.setGeometry(
            video.x() + margin,
            video.y() + video.height() - controls_h - margin,
            max(100, video.width() - 2 * margin),
            controls_h,
        )
        self.video_controls.raise_()
        self.lbl_video_status.setGeometry(
            video.x() + margin,
            video.y() + 6,
            max(100, video.width() - 2 * margin),
            16,
        )
        self.lbl_video_status.raise_()
        if self._lyrics_overlay and self.list_lyrics.isVisible():
            height = max(80, min(int(video.height() * 0.26), 150))
            self.list_lyrics.setGeometry(
                video.x() + margin,
                max(
                    video.y() + margin,
                    video.y() + video.height() - controls_h - margin - height - 8,
                ),
                max(120, video.width() - 2 * margin),
                height,
            )
            self.list_lyrics.raise_()
        if self.lbl_subtitle.isVisible():
            hint = self.lbl_subtitle.sizeHint()
            height = max(30, min(72, hint.height()))
            self.lbl_subtitle.setGeometry(
                video.x() + margin,
                video.y() + video.height() - controls_h - margin - height - 8,
                max(100, video.width() - 2 * margin),
                height,
            )
            self.lbl_subtitle.raise_()
        if self.panel_comments.isVisible():
            # комментарии - слева (жест к левому краю), похожие - справа
            panel_w = max(220, min(320, int(video.width() * 0.38)))
            panel_h = max(120, video.height() - controls_h - 2 * margin - 8)
            self.panel_comments.setGeometry(
                video.x() + margin,
                video.y() + margin,
                panel_w,
                panel_h,
            )
            self.panel_comments.raise_()
        if self.panel_similar.isVisible():
            panel_w = max(220, min(320, int(video.width() * 0.38)))
            panel_h = max(120, video.height() - controls_h - 2 * margin - 8)
            self.panel_similar.setGeometry(
                video.x() + video.width() - panel_w - margin,
                video.y() + margin,
                panel_w,
                panel_h,
            )
            self.panel_similar.raise_()

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._layout_video_overlays()

    def _enter_fullscreen(self) -> None:
        if not self._video_active and not getattr(self, "_video_loading", False):
            self.set_video_status("Видео ещё не загрузилось")
            return
        self._fs_pause_for_transition()
        self._saved_geometry = self.window().geometry()
        # без ручек растягивания и перетаскивания окна
        self._fullscreen_grips = []
        for grip in getattr(self.window(), "_grips", []):
            if grip.isVisible():
                grip.hide()
                self._fullscreen_grips.append(grip)
        self._saved_split_handle = self.split_video.handleWidth()
        self._saved_split_sizes = self.split_video.sizes()
        self.split_video.setHandleWidth(0)
        # убираем ВСЁ, кроме видео: ни полей, ни статуса, ни списков
        self._fullscreen_hidden_main: list[QWidget] = []
        central = self.window().centralWidget()
        self._saved_root_style = central.styleSheet() if central is not None else None
        if central is not None:
            # убираем серую рамку/скругление корня
            central.setStyleSheet(
                "#root { background:#000; border:none; border-radius:0; }"
            )
        root_layout = central.layout() if central is not None else None
        self._saved_root_margins = (
            root_layout.contentsMargins() if root_layout is not None else None
        )
        self._saved_root_spacing = (
            root_layout.spacing() if root_layout is not None else 0
        )
        if root_layout is not None:
            root_layout.setContentsMargins(0, 0, 0, 0)
            root_layout.setSpacing(0)
        ancestors: set[int] = set()
        parent = self.parentWidget()
        while parent is not None:
            ancestors.add(id(parent))
            parent = parent.parentWidget()
        if central is not None:
            for child in central.findChildren(
                QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly
            ):
                if (
                    child is not self
                    and id(child) not in ancestors
                    and child.isVisible()
                ):
                    child.hide()
                    self._fullscreen_hidden_main.append(child)
        # видео живёт в главном сплиттере: прячем соседнюю панель, не сам сплиттер
        main_split = getattr(self.window(), "main_split", None)
        if main_split is not None:
            self._saved_main_split_handle = main_split.handleWidth()
            self._saved_main_split_sizes = main_split.sizes()
            main_split.setHandleWidth(0)
            for index in range(main_split.count()):
                pane = main_split.widget(index)
                if (
                    pane is not None
                    and pane is not self
                    and not pane.isAncestorOf(self)
                ):
                    if pane.isVisible():
                        pane.hide()
                        self._fullscreen_hidden_main.append(pane)
        lay = self.layout()
        self._saved_panel_margins = lay.contentsMargins() if lay is not None else None
        self._saved_panel_spacing = lay.spacing() if lay is not None else 0
        if lay is not None:
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(0)
        self._fullscreen_hidden = []
        for widget in (
            self.lbl_head,
            self.btn_video,
            self.btn_close,
            self.lbl_cover,
            self.lbl_title,
            self.lbl_artist,
            self.list_lyrics,
            self.lbl_empty,
            self.lbl_video_status,
            self.lbl_head_spacer,
        ):
            if widget.isVisible():
                self._fullscreen_hidden.append(widget)
                widget.hide()
        # видео, панель управления и субтитры становятся плавающими
        self._fs_overlay_saved: list[tuple[QWidget, int, bool]] = []
        if lay is not None:
            # видео НЕ переприкрепляем: это пересоздаёт нативное окно mpv
            for widget in (self.video_controls, self.lbl_subtitle):
                index = lay.indexOf(widget)
                if index < 0:
                    continue
                visible = widget.isVisible()
                lay.removeWidget(widget)
                widget.setParent(self)
                self._fs_overlay_saved.append((widget, index, visible))
                widget.show()
        self.video.setMinimumHeight(0)
        self.video.setMaximumHeight(16777215)
        self.video.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.window().showFullScreen()
        self._apply_video_fill()  # после showFullScreen: учтёт полноэкранный режим
        set_button_icon(self.btn_full, "compress", 15)
        self.split_video.setSizes([1, 0])
        main_split = getattr(self.window(), "main_split", None)
        if main_split is not None:
            main_split.setSizes([1, 0])
        self._layout_video_overlays()
        self._controls_timer.start()
        QTimer.singleShot(600, self._fs_resume_after_transition)

    def _exit_fullscreen(self) -> None:
        window = self.window()
        if not window.isFullScreen():
            return
        self._fs_pause_for_transition()
        window.showNormal()
        if getattr(self, "_saved_geometry", None) is not None:
            window.setGeometry(self._saved_geometry)
        lay = self.layout()
        for widget, index, visible in getattr(self, "_fs_overlay_saved", []):
            if lay is not None:
                lay.insertWidget(index, widget)
            widget.setVisible(visible)
        self._fs_overlay_saved = []
        if lay is not None:
            lay.invalidate()
            lay.activate()
        window_layout = window.layout()
        if window_layout is not None:
            window_layout.invalidate()
            window_layout.activate()
        self.updateGeometry()
        if lay is not None:
            if getattr(self, "_saved_panel_margins", None) is not None:
                lay.setContentsMargins(self._saved_panel_margins)
            lay.setSpacing(getattr(self, "_saved_panel_spacing", 10))
        central = window.centralWidget()
        root_layout = central.layout() if central is not None else None
        if root_layout is not None:
            if getattr(self, "_saved_root_margins", None) is not None:
                root_layout.setContentsMargins(self._saved_root_margins)
            root_layout.setSpacing(getattr(self, "_saved_root_spacing", 10))
        if self._embedded:
            self.video.setMinimumHeight(0)
            self.video.setMaximumHeight(16777215)
            self.video.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
            )
        else:
            self.video.setFixedHeight(self._normal_video_height())
            self.video.setSizePolicy(
                QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
            )
        self._apply_video_fill()  # вернёт обычный режим, если «Заполнить экран» выключен
        for widget in getattr(self, "_fullscreen_hidden", []):
            widget.show()
        self._fullscreen_hidden = []
        for widget in getattr(self, "_fullscreen_hidden_main", []):
            widget.show()
        self._fullscreen_hidden_main = []
        self.video_controls.show()
        set_button_icon(self.btn_full, "expand", 15)
        self._controls_timer.stop()
        self.window().unsetCursor()
        self.split_video.setHandleWidth(getattr(self, "_saved_split_handle", 8))
        if getattr(self, "_saved_split_sizes", None):
            self.split_video.setSizes(self._saved_split_sizes)
        main_split = getattr(self.window(), "main_split", None)
        if main_split is not None:
            main_split.setHandleWidth(getattr(self, "_saved_main_split_handle", 8))
            if getattr(self, "_saved_main_split_sizes", None):
                main_split.setSizes(self._saved_main_split_sizes)
        for grip in getattr(self, "_fullscreen_grips", []):
            grip.show()
            grip.raise_()
        self._fullscreen_grips = []
        if getattr(self, "_saved_root_style", None) is not None:
            central = window.centralWidget()
            if central is not None:
                central.setStyleSheet(self._saved_root_style)
        if lay is not None:
            lay.invalidate()
            lay.activate()
        self.updateGeometry()
        self.video.updateGeometry()
        if not self._embedded:
            # после плавающего полноэкранного геометрия может остаться старой
            self.video.setGeometry(
                24, 0, max(100, self.width() - 48), self._normal_video_height()
            )
        QTimer.singleShot(600, self._fs_resume_after_transition)

    def eventFilter(self, obj, event) -> bool:  # type: ignore[override]
        if (
            obj is self.slider_pos
            and event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
        ):
            # клик по любой точке полосы -> перемотка туда
            sl = self.slider_pos
            if sl.maximum() > sl.minimum():
                frac = min(max(event.position().x() / max(1, sl.width()), 0.0), 1.0)
                value = round(sl.minimum() + frac * (sl.maximum() - sl.minimum()))
                sl.setValue(value)
                self._seek_video(value)
            return False  # слайдер сам продолжит drag с этой позиции
        surface = obj is self.video or getattr(self.video, "_mpv_target", None) is obj
        if (surface or obj is self.slider_vol) and event.type() == QEvent.Type.Wheel:
            delta = event.angleDelta().y()
            if delta:
                self._nudge_volume(5 if delta > 0 else -5)
            return True
        if surface and event.type() == QEvent.Type.MouseButtonDblClick:
            self._toggle_fullscreen()
            return True
        if surface and event.type() in (
            QEvent.Type.MouseMove,
            QEvent.Type.KeyPress,
        ):
            self._show_controls_temp()
        if obj is self.video and event.type() == QEvent.Type.Resize:
            self._layout_video_overlays()
            self._schedule_rtx_apply()
        return super().eventFilter(obj, event)

    def mouseDoubleClickEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._toggle_fullscreen()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        self._show_controls_temp()
        key = event.key()
        if key == Qt.Key.Key_Escape and self.window().isFullScreen():
            self._exit_fullscreen()
            return
        if self._video_active and self._player is not None:
            if _is_physical_letter(event, "A"):
                self._toggle_autocrop()
                return
            if key == Qt.Key.Key_Space:
                self._toggle_video_play()
                return
            if key == Qt.Key.Key_Left:
                self._seek_by(-5000)
                return
            if key == Qt.Key.Key_Right:
                self._seek_by(5000)
                return
            if key == Qt.Key.Key_Up:
                self.slider_vol.setValue(self.slider_vol.value() + 5)
                return
            if key == Qt.Key.Key_Down:
                self.slider_vol.setValue(self.slider_vol.value() - 5)
                return
            if _is_physical_letter(event, "F") or key in (
                Qt.Key.Key_Return,
                Qt.Key.Key_Enter,
            ):
                self._toggle_fullscreen()
                return
            if _is_physical_letter(event, "M"):
                self._toggle_mute()
                return
            # K/C дублируют QShortcut: в русской раскладке шорткат не срабатывает
            if _is_physical_letter(event, "K"):
                self._toggle_video_play()
                return
            if _is_physical_letter(event, "C"):
                self.btn_text.toggle()
                return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:  # type: ignore[override]
        was_video = self._video_active
        self.stop_video()
        if self.isFullScreen():
            self.showNormal()
        if was_video:
            self.video_disabled.emit()
        super().closeEvent(event)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        # окно не тащится за экран: иначе картинка «ползёт» при любом клике
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = None
            self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
            event.ignore()
            super().mousePressEvent(event)
            return
        super().mousePressEvent(event)

    def _edge_panel_gesture(self, x: float) -> None:
        """Жест у краёв экрана в полном экране: влево - комментарии,
        вправо до конца - похожие треки. Панели потом закрываются
        повторным нажатием их кнопок в панели управления."""
        if not self.window().isFullScreen() or not self._video_active:
            return
        width = self.width()
        if x <= 6:
            if not self.panel_comments.isVisible():
                self.btn_comments.setChecked(True)
        elif x >= width - 6:
            if not self.panel_similar.isVisible():
                self.btn_similar.setChecked(True)

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        # экран неподвижен: движение мыши только для управления, не для перетаскивания
        self._drag_pos = None
        try:
            self._edge_panel_gesture(event.position().x())
        except Exception:
            pass
        super().mouseMoveEvent(event)


class RadioStationsDialog(QDialog):
    """Список бесплатных интернет-станций (radio-browser)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._stations: list[dict] = []
        self._station: Optional[dict] = None
        self._worker: Optional[RadioStationsWorker] = None
        self.setWindowTitle("Интернет-радио")
        self.resize(520, 480)
        lay = QVBoxLayout(self)
        self.ed_filter = QLineEdit()
        self.ed_filter.setPlaceholderText("Фильтр станций…")
        self.ed_filter.textChanged.connect(self._apply_filter)
        lay.addWidget(self.ed_filter)
        self.list_stations = QListWidget()
        self.list_stations.itemDoubleClicked.connect(self._choose)
        lay.addWidget(self.list_stations, 1)
        self.lbl_status = QLabel("Загружаю станции…")
        self.lbl_status.setStyleSheet("color:#888;")
        lay.addWidget(self.lbl_status)
        btns = QHBoxLayout()
        btns.addStretch()
        self.btn_play = QPushButton("Включить")
        self.btn_play.clicked.connect(self._choose)
        self.btn_play.setEnabled(False)
        cancel = QPushButton("Закрыть")
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        btns.addWidget(self.btn_play)
        lay.addLayout(btns)
        cached = self._load_cache()
        if cached:
            self._stations = cached
            self.lbl_status.setText(f"Станций: {len(cached)} (из кэша)")
            self._apply_filter()
        else:
            self._worker = RadioStationsWorker()
            self._worker.finished.connect(self._on_loaded)
            self._worker.start()

    def _cache_settings(self):
        from PyQt6.QtCore import QSettings

        return QSettings("SubQ", "YouTubeMusicWidget")

    def _load_cache(self) -> list[dict]:
        import json

        raw = self._cache_settings().value("radio_catalog_cache", "")
        if not raw:
            return []
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return []
        if not isinstance(data, dict) or data.get("date") != today_key():
            return []
        stations = data.get("stations")
        return stations if isinstance(stations, list) else []

    def _save_cache(self, stations: list[dict]) -> None:
        import json

        self._cache_settings().setValue(
            "radio_catalog_cache",
            json.dumps({"date": today_key(), "stations": stations}, ensure_ascii=False),
        )

    def _on_loaded(self, result) -> None:
        if isinstance(result, Exception):
            self.lbl_status.setText(f"Не удалось загрузить станции: {result}")
            return
        self._stations = result
        self._save_cache(self._stations)
        self.lbl_status.setText(f"Станций: {len(self._stations)}")
        self._apply_filter()

    def _apply_filter(self) -> None:
        text = self.ed_filter.text().strip().casefold()
        self.list_stations.clear()
        for station in self._stations:
            haystack = (
                f"{station['name']} {station['tags']} {station['country']}"
            ).casefold()
            if text and text not in haystack:
                continue
            details = " · ".join(
                part
                for part in (station.get("country", ""), station.get("tags", ""))
                if part
            )
            label = station["name"] + (f"  ({details})" if details else "")
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, station)
            self.list_stations.addItem(item)
        self.btn_play.setEnabled(self.list_stations.count() > 0)

    def _choose(self) -> None:
        item = self.list_stations.currentItem()
        if item is None:
            return
        self._station = item.data(Qt.ItemDataRole.UserRole)
        self.accept()

    def station(self) -> Optional[dict]:
        return self._station

    def stations(self) -> list[dict]:
        return list(self._stations)


def resize_edge_flags(edges: str):
    """'tl' -> Qt.Edge.LeftEdge | Qt.Edge.TopEdge (для startSystemResize)."""
    mapping = {
        "l": Qt.Edge.LeftEdge,
        "r": Qt.Edge.RightEdge,
        "t": Qt.Edge.TopEdge,
        "b": Qt.Edge.BottomEdge,
    }
    flags = None
    for char in str(edges or ""):
        edge = mapping.get(char)
        if edge is not None:
            flags = edge if flags is None else flags | edge
    return flags


class ResizeGrip(QWidget):
    """Невидимая ручка на краю окна: тянется мышкой, как рамка обычного окна."""

    def __init__(self, edges: str, parent) -> None:
        super().__init__(parent)
        self.edges = edges
        self._start_pos = None
        self._start_geo = None
        cursors = {
            "l": Qt.CursorShape.SizeHorCursor,
            "r": Qt.CursorShape.SizeHorCursor,
            "t": Qt.CursorShape.SizeVerCursor,
            "b": Qt.CursorShape.SizeVerCursor,
            "tl": Qt.CursorShape.SizeFDiagCursor,
            "br": Qt.CursorShape.SizeFDiagCursor,
            "tr": Qt.CursorShape.SizeBDiagCursor,
            "bl": Qt.CursorShape.SizeBDiagCursor,
        }
        self.setCursor(cursors.get(edges, Qt.CursorShape.ArrowCursor))
        self.setStyleSheet("background: transparent;")

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            edges = resize_edge_flags(self.edges)
            if handle is not None and edges and handle.startSystemResize(edges):
                # нативное изменение размера: ОС сама тянет рамку, без лагов
                event.accept()
                return
            self._start_pos = event.globalPosition().toPoint()
            self._start_geo = self.window().geometry()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._start_pos is None or self._start_geo is None:
            return
        if not event.buttons() & Qt.MouseButton.LeftButton:
            return
        delta = event.globalPosition().toPoint() - self._start_pos
        geo = self._start_geo
        min_w = self.window().minimumWidth()
        min_h = self.window().minimumHeight()
        left, top = geo.left(), geo.top()
        right, bottom = geo.right(), geo.bottom()
        if "l" in self.edges:
            left = min(left + delta.x(), right - min_w)
        if "r" in self.edges:
            right = max(right + delta.x(), left + min_w)
        if "t" in self.edges:
            top = min(top + delta.y(), bottom - min_h)
        if "b" in self.edges:
            bottom = max(bottom + delta.y(), top + min_h)
        self.window().setGeometry(left, top, right - left + 1, bottom - top + 1)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        self._start_pos = None
        self._start_geo = None
        super().mouseReleaseEvent(event)


class InfoDialog(QDialog):
    """Краткая информация о треке или фильме: описание, рейтинг, ссылка."""

    def __init__(self, song: Song, parent=None) -> None:
        super().__init__(parent)
        self.song = song
        self._url = ""
        self._image_url = ""
        self.setWindowTitle(f"Инфо · {song.title}")
        self.resize(460, 400)
        lay = QVBoxLayout(self)

        head = QHBoxLayout()
        self.cover = QLabel()
        self.cover.setFixedSize(96, 96)
        self.cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover.setStyleSheet(
            "border-radius:10px; background:rgba(255,255,255,0.06);"
        )
        self.cover.setPixmap(draw_icon("note", 40, "#666"))
        head.addWidget(self.cover)
        text = QVBoxLayout()
        self.lbl_title = QLabel(song.title)
        self.lbl_title.setStyleSheet("color:#fff; font-size:16px; font-weight:700;")
        self.lbl_title.setWordWrap(True)
        self.lbl_sub = QLabel(song.artists or "")
        self.lbl_sub.setStyleSheet("color:#a6a6b3; font-size:12px;")
        self.lbl_meta = QLabel("")
        self.lbl_meta.setStyleSheet("color:#70707d; font-size:11px;")
        text.addWidget(self.lbl_title)
        text.addWidget(self.lbl_sub)
        text.addWidget(self.lbl_meta)
        text.addStretch()
        head.addLayout(text, 1)
        lay.addLayout(head)

        self.lbl_rating = QLabel("")
        self.lbl_rating.setStyleSheet("color:#f4b400; font-size:12px; font-weight:700;")
        lay.addWidget(self.lbl_rating)

        self.lbl_desc = QLabel("Ищу описание…")
        self.lbl_desc.setWordWrap(True)
        self.lbl_desc.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.lbl_desc.setMinimumHeight(130)
        self.lbl_desc.setStyleSheet("color:#cfcfd8; font-size:12px;")
        lay.addWidget(self.lbl_desc, 1)
        self.lbl_similar = QLabel("Похожие")
        self.lbl_similar.setStyleSheet(
            "color:#cfcfd8; font-size:13px; font-weight:700;"
        )
        self.lbl_similar.hide()
        lay.addWidget(self.lbl_similar)
        self._similar_wrap = QWidget()
        self.similar_row = QHBoxLayout(self._similar_wrap)
        self.similar_row.setContentsMargins(0, 0, 0, 0)
        self.similar_row.setSpacing(6)
        self._similar_wrap.hide()
        lay.addWidget(self._similar_wrap)

        bottom = QHBoxLayout()
        self.lbl_source = QLabel("")
        self.lbl_source.setStyleSheet("color:#70707d; font-size:10px;")
        self.btn_open = QPushButton("Открыть страницу")
        self.btn_open.clicked.connect(self._open_page)
        self.btn_open.hide()
        close = QPushButton("Закрыть")
        close.clicked.connect(self.reject)
        bottom.addWidget(self.lbl_source, 1)
        bottom.addWidget(self.btn_open)
        bottom.addWidget(close)
        lay.addLayout(bottom)

        self._lookup = InfoLookup(self)
        self._lookup.finished.connect(self._on_info)
        # из имени файла убираем год, разрешение и кодеки
        self._lookup.lookup(
            clean_media_title(song.title), song.artists or "", song.kind
        )

    def _on_info(self, result) -> None:
        if isinstance(result, Exception):
            self.lbl_desc.setText(f"Не удалось получить описание: {result}")
            return
        if not result:
            self.lbl_desc.setText("Описание не найдено.")
            return
        self.lbl_title.setText(result.get("title") or self.song.title)
        self.lbl_sub.setText(result.get("subtitle") or self.song.artists)
        self.lbl_meta.setText(result.get("meta") or "")
        self.lbl_rating.setText(result.get("rating") or "")
        self.lbl_desc.setText(result.get("description") or "Описание не найдено.")
        self.lbl_source.setText(f"Источник: {result.get('source', '')}")
        self._url = result.get("url") or ""
        self.btn_open.setVisible(bool(self._url))
        image = result.get("image") or ""
        if image:
            self._image_url = image
            loader = thumbnail_loader()
            loader.loaded.connect(self._on_image, Qt.ConnectionType.QueuedConnection)
            loader.request(image)
        self._fill_similar(result.get("similar") or [])

    def _fill_similar(self, items: list[dict]) -> None:
        """Похожие фильмы/сериалы - плитками, клик ищет заново."""
        while self.similar_row.count():
            entry = self.similar_row.takeAt(0)
            widget = entry.widget()
            if widget is not None:
                widget.deleteLater()
        self.lbl_similar.setVisible(bool(items))
        self._similar_wrap.setVisible(bool(items))
        for item in items[:4]:
            title = str(item.get("title") or "")
            button = QToolButton()
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            button.setFixedSize(100, 78)
            button.setText(
                button.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, 92)
            )
            button.setToolTip(title)
            button.setStyleSheet(
                "QToolButton { background: rgba(255,255,255,0.05); color:#e8e8ef;"
                " border: 1px solid rgba(255,255,255,0.08); border-radius: 10px;"
                " font-size: 10px; }"
                "QToolButton:hover { border-color: #f43f5e; }"
            )
            set_button_icon(button, "film", 18)
            image_url = item.get("image") or ""
            if image_url:
                loader = thumbnail_loader()
                loader.loaded.connect(
                    lambda url, image, b=button, wanted=image_url: (
                        self._on_similar_image(b, wanted, url, image)
                    ),
                    Qt.ConnectionType.QueuedConnection,
                )
                loader.request(image_url)
            button.clicked.connect(lambda _checked=False, t=title: self._relookup(t))
            self.similar_row.addWidget(button)
        self.similar_row.addStretch(1)

    def _on_similar_image(self, button, wanted, url, image) -> None:
        if url != wanted or image is None:
            return
        pixmap = rounded_pixmap(image, 32, 8)
        if not pixmap.isNull():
            button.setIcon(QIcon(pixmap))

    def _relookup(self, title: str) -> None:
        """Ищет заново по названию из «Похожих»."""
        self.lbl_title.setText(title)
        self.lbl_sub.setText("")
        self.lbl_meta.setText("")
        self.lbl_rating.setText("")
        self.lbl_desc.setText("Ищу описание…")
        self.lbl_source.setText("")
        self._url = ""
        self.btn_open.hide()
        self._lookup.lookup(title, "", self.song.kind)

    def _on_image(self, url: str, image) -> None:
        if url != self._image_url or image is None:
            return
        pixmap = rounded_pixmap(image, 96, 10)
        if not pixmap.isNull():
            self.cover.setPixmap(pixmap)

    def _open_page(self) -> None:
        if self._url:
            webbrowser.open(self._url)


_IPTV_CHECKERS: set = set()  # бегущие проверки живут, пока не закончатся


class IptvDialog(QDialog):
    """IPTV: M3U-плейлист из файла или ссылки, фильтр и запуск канала."""

    channel_selected = pyqtSignal(
        str, str, list, str
    )  # название, url, заголовки, tvg-id

    def __init__(self, settings, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._channels: list[dict] = []
        self._source = ""
        self._workers: list[IptvLoadWorker] = []
        self.setWindowTitle("IPTV каналы")
        self.resize(560, 540)
        lay = QVBoxLayout(self)

        source_row = QHBoxLayout()
        self.btn_file = QPushButton("Открыть файл…")
        self.btn_file.clicked.connect(self._open_file)
        self.ed_url = QLineEdit()
        self.ed_url.setPlaceholderText("Ссылка на M3U/M3U8-плейлист каналов")
        self.btn_load = QPushButton("Загрузить")
        self.btn_load.clicked.connect(self._load_url)
        source_row.addWidget(self.btn_file)
        source_row.addWidget(self.ed_url, 1)
        source_row.addWidget(self.btn_load)
        lay.addLayout(source_row)

        saved_row = QHBoxLayout()
        saved_label = QLabel("Мои плейлисты:")
        saved_label.setStyleSheet("color:#a6a6b3; font-size:11px;")
        self.cmb_saved = QComboBox()
        self.btn_saved_open = QPushButton("Открыть")
        self.btn_saved_open.clicked.connect(self._load_saved)
        self.btn_saved_save = QPushButton("Сохранить текущий")
        self.btn_saved_save.clicked.connect(self._save_current)
        self.btn_saved_del = QPushButton("Удалить")
        self.btn_saved_del.clicked.connect(self._delete_saved)
        saved_row.addWidget(saved_label)
        saved_row.addWidget(self.cmb_saved, 1)
        saved_row.addWidget(self.btn_saved_open)
        saved_row.addWidget(self.btn_saved_save)
        saved_row.addWidget(self.btn_saved_del)
        lay.addLayout(saved_row)

        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("Фильтр по названию или группе…")
        self.ed_search.textChanged.connect(self._fill_list)
        lay.addWidget(self.ed_search)

        filter_row = QHBoxLayout()
        self.cmb_group = QComboBox()
        self.cmb_group.addItem("Все жанры", "")
        self.cmb_group.currentIndexChanged.connect(self._fill_list)
        self.chk_dead = QCheckBox("Показывать без сигнала")
        self.chk_dead.toggled.connect(self._fill_list)
        filter_row.addWidget(self.cmb_group, 1)
        filter_row.addWidget(self.chk_dead)
        lay.addLayout(filter_row)

        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(self._play_item)
        lay.addWidget(self.list, 1)

        bottom = QHBoxLayout()
        self.lbl_info = QLabel("Плейлист не загружен")
        self.lbl_info.setStyleSheet("color:#a6a6b3; font-size:11px;")
        self.btn_check = QPushButton("Проверить каналы")
        self.btn_check.setToolTip(
            "Фоновая проверка: жив ли каждый канал (первые килобайты потока)"
        )
        self.btn_check.clicked.connect(lambda: self._check_channels())
        self.btn_clean = QPushButton("Удалить без сигнала")
        self.btn_clean.setToolTip("Убрать из библиотеки каналы, не прошедшие проверку")
        self.btn_clean.clicked.connect(self._remove_dead)
        play = QPushButton("Смотреть")
        play.clicked.connect(lambda: self._play_item(self.list.currentItem()))
        close = QPushButton("Закрыть")
        close.clicked.connect(self.reject)
        bottom.addWidget(self.lbl_info, 1)
        bottom.addWidget(self.btn_clean)
        bottom.addWidget(self.btn_check)
        bottom.addWidget(play)
        bottom.addWidget(close)
        lay.addLayout(bottom)
        self._refresh_saved()
        self._load_cache()

    def channels(self) -> list[dict]:
        return list(self._channels)

    def _saved_playlists(self) -> list[dict]:
        raw = str(self.settings.value("iptv_playlists", "") or "")
        try:
            data = json.loads(raw)
        except ValueError:
            return []
        if not isinstance(data, list):
            return []
        return [item for item in data if isinstance(item, dict) and item.get("source")]

    def _store_playlists(self, items: list[dict]) -> None:
        self.settings.setValue("iptv_playlists", json.dumps(items, ensure_ascii=False))
        self._refresh_saved()

    def _refresh_saved(self) -> None:
        self.cmb_saved.clear()
        for item in self._saved_playlists():
            self.cmb_saved.addItem(item.get("name") or item["source"], item["source"])

    def _remember_source(self, source: str) -> None:
        """Плейлист запоминается сам, без напоминаний и кнопки сохранения."""
        source = str(source or "")
        if not source:
            return
        items = self._saved_playlists()
        if any(str(item.get("source")) == source for item in items):
            return
        name = (
            Path(source).stem if not source.startswith("http") else source.split("/")[2]
        )
        items.insert(0, {"name": name, "source": source})
        self._store_playlists(items)

    def _save_current(self) -> None:
        if not self._source:
            self.lbl_info.setText("Сначала загрузите плейлист")
            return
        source = self._source
        name = (
            Path(source).stem if not source.startswith("http") else source.split("/")[2]
        )
        items = [i for i in self._saved_playlists() if i.get("source") != source]
        items.insert(0, {"name": name, "source": source})
        self._store_playlists(items)
        self.lbl_info.setText(f"Сохранено: {name}")

    def _load_saved(self) -> None:
        source = self.cmb_saved.currentData()
        if source:
            self.ed_url.setText(source)
            self._load_source(source)

    def _delete_saved(self) -> None:
        source = self.cmb_saved.currentData()
        if not source:
            return
        self._store_playlists(
            [i for i in self._saved_playlists() if i.get("source") != source]
        )

    def _cache_path(self) -> Path:
        folder = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / (
            "SubQ/YouTubeMusicWidget"
        )
        folder.mkdir(parents=True, exist_ok=True)
        return folder / "iptv_cache.json"

    def _load_cache(self) -> None:
        source = str(self.settings.value("iptv_source", "") or "")
        if source:
            self.ed_url.setText(source)
            self._remember_source(source)
        self._channels = load_iptv_library()
        if not self._channels:
            # переносим старый разовый кэш в постоянную библиотеку
            try:
                data = json.loads(self._cache_path().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = []
            if isinstance(data, list):
                self._channels, _stats = merge_iptv_library(
                    [], [c for c in data if isinstance(c, dict)]
                )
                if self._channels:
                    save_iptv_library(self._channels)
        self._refresh_group_filter()
        self._fill_list()
        # автосканирование убрано: проверка каналов — только по кнопке,
        # иначе диалог при открытии сразу уходит в долгое сканирование

    def reject(self) -> None:
        worker = getattr(self, "_check_worker", None)
        if worker is not None and worker.isRunning():
            worker.stop()
            worker.wait(3000)
        super().reject()

    def _save_cache(self, source: str) -> None:
        self.settings.setValue("iptv_source", source)
        save_iptv_library(self._channels)

    def _refresh_group_filter(self) -> None:
        current = self.cmb_group.currentData() or ""
        groups = sorted(
            {str(c.get("group") or "") for c in self._channels if c.get("group")},
            key=str.casefold,
        )
        self.cmb_group.blockSignals(True)
        self.cmb_group.clear()
        self.cmb_group.addItem("Все жанры", "")
        for group in groups:
            self.cmb_group.addItem(group, group)
        self.cmb_group.setCurrentIndex(max(0, self.cmb_group.findData(current)))
        self.cmb_group.blockSignals(False)

    def _open_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Открыть M3U",
            "",
            "Плейлист (*.m3u *.m3u8 *.txt);;Все файлы (*)",
        )
        if path:
            self._load_source(path)

    def _load_url(self) -> None:
        url = self.ed_url.text().strip()
        if url:
            self._load_source(url)

    def _load_source(self, source: str) -> None:
        self._source = source
        self.lbl_info.setText("Загружаю плейлист…")
        worker = IptvLoadWorker(source)
        worker.finished.connect(self._on_loaded)
        self._workers.append(worker)
        worker.start()

    def _on_loaded(self, result) -> None:
        source, channels, error = result
        if error or not channels:
            self.lbl_info.setText(f"Ошибка: {error or 'пусто'}")
            return
        self._channels, stats = merge_iptv_library(self._channels, channels)
        self._source = source
        self._remember_source(source)
        self._save_cache(source)
        self._refresh_group_filter()
        self._fill_list()
        self.lbl_info.setText(
            f"{self.lbl_info.text()} · +{stats['added']} новых, "
            f"{stats['duplicates']} повторов"
        )
        pending = iptv_channels_to_check(self._channels)
        if pending:
            self.lbl_info.setText(
                f"{self.lbl_info.text()} · к проверке новых: {len(pending)} "
                "(кнопка «Проверить каналы»)"
            )

    def _fill_list(self) -> None:
        query = self.ed_search.text().strip().lower()
        group_filter = str(self.cmb_group.currentData() or "")
        show_dead = self.chk_dead.isChecked()
        grouped: dict[str, list[dict]] = {}
        for channel in sort_iptv_channels(self._channels):
            name = str(channel.get("name") or "")
            group = str(channel.get("group") or "")
            if group_filter and group != group_filter:
                continue
            if not show_dead and channel.get("alive") is False:
                continue
            if query and query not in name.lower() and query not in group.lower():
                continue
            grouped.setdefault(
                iptv_channel_key(name, str(channel.get("tvg_id") or "")), []
            ).append(channel)
        self.list.clear()
        shown = 0
        for items in grouped.values():
            if shown >= IPTV_SHOW_LIMIT:
                break
            primary = next((c for c in items if c.get("alive") is not False), items[0])
            name = str(primary.get("name") or "")
            group = str(primary.get("group") or "")
            text = name + (f"  ·  {group}" if group else "")
            if len(items) > 1:
                text += f"  ·  {len(items)} ист."
            if primary.get("alive") is False:
                text += "  ·  нет сигнала"
            elif primary.get("alive") is True:
                stamp = str(primary.get("checked_at") or "")
                short = stamp[11:16] if len(stamp) >= 16 else stamp
                if short:
                    text += f"  ·  живой {short}"
            item = QListWidgetItem(text)
            if primary.get("alive") is False:
                item.setForeground(QColor("#70707d"))
            item.setData(Qt.ItemDataRole.UserRole, primary.get("url"))
            item.setData(
                Qt.ItemDataRole.UserRole + 1, list(primary.get("headers") or [])
            )
            item.setData(Qt.ItemDataRole.UserRole + 2, str(primary.get("tvg_id") or ""))
            self.list.addItem(item)
            shown += 1
        total = len(self._channels)
        if not total:
            self.lbl_info.setText("Библиотека пуста: загрузите M3U")
            return
        alive = sum(1 for c in self._channels if c.get("alive") is True)
        dead = sum(1 for c in self._channels if c.get("alive") is False)
        text = f"Библиотека: {total}"
        if alive:
            text += f" · живых {alive}"
        if dead and not show_dead:
            text += f" · скрыто без сигнала {dead}"
        if shown != total:
            text += f" · показано {shown}"
        self.lbl_info.setText(text)

    def _play_item(self, item) -> None:
        if item is None:
            return
        url = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not url:
            return
        import datetime

        stamp = datetime.datetime.now().isoformat(timespec="seconds")
        for channel in self._channels:
            if str(channel.get("url") or "") == url:
                channel["last_played"] = stamp
                break
        save_iptv_library(self._channels)
        headers = item.data(Qt.ItemDataRole.UserRole + 1) or []
        tvg_id = str(item.data(Qt.ItemDataRole.UserRole + 2) or "")
        self.channel_selected.emit(
            item.text().split("  ·  ")[0],
            url,
            [str(h) for h in headers],
            tvg_id,
        )
        self.accept()

    def _remove_dead(self) -> None:
        """Убирает из библиотеки каналы, помеченные как без сигнала."""
        before = len(self._channels)
        self._channels = [c for c in self._channels if c.get("alive") is not False]
        removed = before - len(self._channels)
        self._save_cache(str(self.settings.value("iptv_source", "") or ""))
        self._refresh_group_filter()
        self._fill_list()
        self.lbl_info.setText(f"Удалено без сигнала: {removed}")

    def _check_channels(self, channels=None) -> None:
        """Проверяет только новые/устаревшие каналы, если список не задан явно."""
        targets = (
            list(channels)
            if isinstance(channels, list)
            else iptv_channels_to_check(self._channels)
        )
        if not targets:
            self.lbl_info.setText("Все каналы проверены недавно")
            return
        if (
            getattr(self, "_check_worker", None) is not None
            and self._check_worker.isRunning()
        ):
            return
        self.btn_check.setEnabled(False)
        self._check_before = len(self._channels)
        worker = IptvCheckWorker(targets)
        self._check_worker = worker
        _IPTV_CHECKERS.add(worker)
        worker.finished.connect(lambda _r, w=worker: _IPTV_CHECKERS.discard(w))
        worker.progress.connect(self._on_check_progress)
        worker.finished.connect(self._on_check_finished)
        worker.start()

    def _on_check_progress(self, done: int, total: int, alive: int) -> None:
        self.lbl_info.setText(f"Проверка каналов: {done}/{total} · живых {alive}…")

    def _on_check_finished(self, results: dict) -> None:
        # воркер уже применил и сохранил результаты - подхватываем с диска
        self._channels = load_iptv_library()
        before = getattr(self, "_check_before", len(self._channels))
        removed = max(0, before - len(self._channels))
        self.btn_check.setEnabled(True)
        self._refresh_group_filter()
        self._fill_list()
        alive_count = sum(1 for c in self._channels if c.get("alive") is True)
        self.lbl_info.setText(
            f"Проверка: живых {alive_count} · удалено {removed} · "
            f"всего {len(self._channels)}"
        )


SHARE_CARD_SIZE = (1200, 630)
SHARE_KIND_LABELS = {
    "song": "ТРЕК",
    "album": "АЛЬБОМ",
    "artist": "АРТИСТ",
    "playlist": "ПЛЕЙЛИСТ",
}


def share_card_default_name(kind: str, title: str) -> str:
    """Безопасное имя PNG по умолчанию (кириллица сохраняется)."""
    import re

    labels = {
        "song": "трек",
        "album": "альбом",
        "artist": "артист",
        "playlist": "подборка",
    }
    label = labels.get(str(kind or ""), "карточка")
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(title or ""))
    clean = re.sub(r"\s+", " ", clean).strip(" .")[:50].strip(" .")
    return f"EngineX {label} - {clean or 'карточка'}.png"


def share_card_payload(song: Song, kind: str = "song") -> dict:
    """Данные карточки трека/альбома/артиста из Song."""
    kind = kind if kind in ("song", "album", "artist") else "song"
    artist = first_artist_name(song) or str(getattr(song, "artists", "") or "").strip()
    artists = str(getattr(song, "artists", "") or "").strip() or artist
    album = str(getattr(song, "album", "") or "").strip()
    title = str(getattr(song, "title", "") or "").strip()
    lines: list[str] = []
    if kind == "song":
        card_title = title or "Без названия"
        subtitle = artists
        if album:
            lines.append(f"Альбом: {album}")
        if getattr(song, "duration", ""):
            lines.append(f"Длительность: {song.duration}")
        link = str(getattr(song, "source_url", "") or "")
        if not link and getattr(song, "source", "") == "youtube":
            vid = str(getattr(song, "video_id", "") or "")
            if vid and not vid.startswith(("url:", "tv:", "radio:", "localvideo:")):
                link = f"https://music.youtube.com/watch?v={vid}"
        if link.startswith(("http://", "https://")):
            lines.append(link)
    elif kind == "album":
        card_title = album or title or "Альбом"
        subtitle = artists
        if title:
            lines.append(f"Трек: {title}")
        if getattr(song, "duration", ""):
            lines.append(f"Длительность: {song.duration}")
    else:
        card_title = artist or artists or "Артист"
        subtitle = "Артист"
        if title:
            lines.append(f"Трек: {title}")
        if album:
            lines.append(f"Альбом: {album}")
    return {
        "kind": kind,
        "title": card_title,
        "subtitle": subtitle,
        "lines": [str(line) for line in lines if line],
        "cover": thumbnail_url(song) or None,
    }


def share_card_payload_from_pick(pick: dict) -> dict:
    """Данные карточки подборки из элемента меню «Подборки»."""
    pick = dict(pick or {})
    title = str(pick.get("title") or "Подборка").strip() or "Подборка"
    byline = str(pick.get("byline") or "").strip()
    source = str(pick.get("source") or "")
    source_label = {
        "youtube": "YouTube Music",
        "ytcat": "YouTube",
        "rutube": "Rutube",
        "soundcloud": "SoundCloud",
    }.get(source, "")
    subtitle = "Плейлист" + (f" · {byline}" if byline else "")
    lines: list[str] = []
    if source_label:
        lines.append(f"Источник: {source_label}")
    pid = str(pick.get("id") or pick.get("load_id") or "")
    if source == "youtube" and pid.startswith("PL"):
        lines.append(f"https://music.youtube.com/playlist?list={pid}")
    return {
        "kind": "playlist",
        "title": title,
        "subtitle": subtitle,
        "lines": lines,
        "cover": str(pick.get("thumbnail") or "") or None,
    }


def share_card_payload_artist_stats(artist: str, stats: dict) -> dict:
    """Данные карточки артиста из статистики прослушиваний."""
    stats = dict(stats or {})
    name = str(artist or stats.get("artist") or "Артист").strip() or "Артист"
    lines: list[str] = []
    first_at = stats.get("first_at")
    if first_at:
        lines.append(f"Впервые прослушан: {format_event_date(first_at)}")
    lines.append(
        f"Прослушиваний: {int(stats.get('plays', 0) or 0)}"
        f" · {format_listening_minutes(int(stats.get('total_ms', 0) or 0))}"
    )
    top = stats.get("top_track")
    if top:
        lines.append(f"Любимый трек: {top[0]}")
    return {
        "kind": "artist",
        "title": name,
        "subtitle": "Артист",
        "lines": lines,
        "cover": None,
    }


def _share_font(size: int, bold: bool = True):
    from PIL import ImageFont

    names = (
        ("arialbd.ttf", "segoeuib.ttf", "arial.ttf")
        if bold
        else ("arial.ttf", "segoeui.ttf")
    )
    for name in names:
        for folder in (r"C:\Windows\Fonts", "/usr/share/fonts/truetype/dejavu"):
            path = Path(folder) / name
            if path.exists():
                try:
                    return ImageFont.truetype(str(path), size)
                except OSError:
                    continue
    return ImageFont.load_default()


def _share_wrap(text: str, font, max_width: int, max_lines: int) -> list[str]:
    words = str(text or "").split()
    if not words:
        return []
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if not current or font.getlength(trial) <= max_width:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and font.getlength(last + "…") > max_width:
            last = last[:-1]
        lines[-1] = last + "…"
    # одно длинное слово без пробелов тоже обрезаем
    out: list[str] = []
    for line in lines:
        while line and font.getlength(line) > max_width:
            line = line[:-1]
        out.append(line)
    return out


def _load_share_cover(cover):
    """Загружает обложку для карточки (URL/путь/bytes/PIL Image); None при сбое."""
    if cover is None:
        return None
    try:
        if isinstance(cover, Image.Image):
            return cover.convert("RGB").copy()
        if isinstance(cover, (bytes, bytearray)):
            data = bytes(cover)
        else:
            value = str(cover)
            if value.startswith(("http://", "https://")):
                response = http_session().get(value, timeout=(4, 8))
                response.raise_for_status()
                data = response.content
            elif value.startswith("file:"):
                data = Path(value[5:]).read_bytes()
            elif Path(value).exists():
                data = Path(value).read_bytes()
            else:
                return None
        return Image.open(BytesIO(data)).convert("RGB")
    except Exception:
        return None


def _share_placeholder_cover(size: int, title: str):
    """Градиентная обложка-заглушка с первой буквой названия."""
    from PIL import ImageDraw

    digest = hashlib.sha1((title or "?").encode("utf-8")).digest()
    c1 = (80 + digest[0] % 110, 30 + digest[1] % 80, 80 + digest[2] % 120)
    c2 = (24, 24, 34)
    img = Image.new("RGB", (size, size), c2)
    draw = ImageDraw.Draw(img)
    for y in range(size):
        t = y / max(1, size - 1)
        draw.line(
            [(0, y), (size, y)],
            fill=tuple(int(c2[i] * (1 - t) + c1[i] * t) for i in range(3)),
        )
    draw.text(
        (size // 2, size // 2),
        cover_letter(title),
        font=_share_font(170),
        fill=(245, 245, 250),
        anchor="mm",
    )
    return img


def build_share_card(payload: dict, out_path) -> Path:
    """PNG-карточка 1200x630 для шаринга трека/альбома/артиста/плейлиста."""
    from PIL import ImageDraw, ImageOps

    payload = dict(payload or {})
    kind = str(payload.get("kind") or "song")
    if kind not in SHARE_KIND_LABELS:
        kind = "song"
    title = str(payload.get("title") or "Без названия").strip() or "Без названия"
    subtitle = str(payload.get("subtitle") or "").strip()
    lines = [str(x) for x in (payload.get("lines") or []) if str(x).strip()]
    width, height = SHARE_CARD_SIZE
    accent = (244, 63, 126)
    gray = (155, 160, 172)
    white = (245, 245, 250)
    img = Image.new("RGB", (width, height), (13, 13, 18))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, width, 10], fill=accent)

    # обложка слева или градиентная заглушка с буквой
    side = 360
    left, top = 64, 135
    cover = _load_share_cover(payload.get("cover"))
    if cover is not None:
        try:
            cover = ImageOps.fit(cover, (side, side), centering=(0.5, 0.5))
        except Exception:
            cover = None
    if cover is None:
        cover = _share_placeholder_cover(side, title)
    mask = Image.new("L", (side, side), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, side - 1, side - 1], radius=28, fill=255
    )
    img.paste(cover, (left, top), mask)

    right_x = 480
    right_w = width - right_x - 64
    d.text((right_x, 58), "EngineX Player", font=_share_font(34), fill=white)
    kind_label = SHARE_KIND_LABELS.get(kind, "КАРТОЧКА")
    kind_font = _share_font(21)
    pill_w = int(kind_font.getlength(kind_label)) + 32
    d.rounded_rectangle(
        [right_x, 112, right_x + pill_w, 148], radius=18, fill=(58, 24, 42)
    )
    d.text((right_x + 16, 119), kind_label, font=kind_font, fill=accent)

    title_len = len(title)
    title_size = 60 if title_len <= 30 else (50 if title_len <= 60 else 42)
    title_font = _share_font(title_size)
    title_lines = _share_wrap(title, title_font, right_w, 3)
    y = 174
    line_h = int(title_size * 1.18)
    for line in title_lines:
        d.text((right_x, y), line, font=title_font, fill=white)
        y += line_h
    if subtitle:
        sub_font = _share_font(27, bold=False)
        sub_lines = _share_wrap(subtitle, sub_font, right_w, 2)
        y += 4
        for line in sub_lines:
            d.text((right_x, y), line, font=sub_font, fill=gray)
            y += 36
    y += 10
    detail_font = _share_font(22, bold=False)
    max_details = max(0, min(3, (560 - y) // 32))
    for index, line in enumerate(lines[:max_details]):
        text = f"• {line}"
        while text and detail_font.getlength(text) > right_w:
            text = text[:-2] + "…" if len(text) > 2 else text[:-1]
        d.text((right_x, y), text, font=detail_font, fill=white)
        y += 32
    d.text(
        (left, 590),
        "EngineX Player · поделиться музыкой",
        font=_share_font(20, bold=False),
        fill=gray,
    )
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


class ShareCardWorker(QThread):
    """Фоновая загрузка обложки и рендер PNG-карточки (не тормозит плеер)."""

    finished = pyqtSignal(object)  # (путь | "", ошибка | "")

    def __init__(self, payload: dict, out_path: str) -> None:
        super().__init__()
        self.payload = dict(payload or {})
        self.out_path = out_path

    def run(self) -> None:
        try:
            out = build_share_card(self.payload, self.out_path)
            self.finished.emit((str(out), ""))
        except Exception as exc:
            self.finished.emit(("", str(exc)))


def build_recap_card(summary: dict, out_path) -> Path:
    """PNG-карточка статистики 1200x630 для шаринга («год в музыке»)."""
    from PIL import Image, ImageDraw, ImageFont

    width, height = 1200, 630
    img = Image.new("RGB", (width, height), (13, 13, 18))
    d = ImageDraw.Draw(img)

    def font(size: int):
        for path in (
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\arial.ttf",
            r"C:\Windows\Fonts\segoeuib.ttf",
        ):
            if Path(path).exists():
                return ImageFont.truetype(path, size)
        return ImageFont.load_default()

    def trunc(text: str, limit: int) -> str:
        text = str(text or "")
        return text if len(text) <= limit else text[: limit - 1] + "…"

    accent = (244, 63, 126)
    gray = (150, 155, 165)
    white = (245, 245, 250)
    d.rectangle([0, 0, width, 10], fill=accent)
    d.text((64, 48), "EngineX Player", font=font(44), fill=white)
    d.text((66, 112), "Мой год в музыке", font=font(30), fill=accent)
    total = format_listening_minutes(int(summary.get("total_ms", 0) or 0))
    d.text((64, 186), total, font=font(88), fill=white)
    d.text((66, 298), "в музыке за всё время", font=font(25), fill=gray)

    by_hour = summary.get("by_hour_ms") or []
    peak = (
        max(range(24), key=lambda h: by_hour[h])
        if len(by_hour) == 24 and max(by_hour) > 0
        else None
    )
    stats = [
        (str(summary.get("plays", 0)), "прослушиваний"),
        (format_listening_minutes(summary.get("last30_ms", 0)), "за 30 дней"),
        (f"{peak:02d}:00" if peak is not None else "—", "любимый час"),
    ]
    x = 64
    for value, label in stats:
        d.text((x, 368), value, font=font(38), fill=white)
        d.text((x + 2, 420), label, font=font(22), fill=gray)
        x += 360

    def column(title, lines, x0):
        d.text((x0, 462), title, font=font(26), fill=accent)
        y = 498
        for line in lines:
            d.text((x0, y), line, font=font(22), fill=white)
            y += 28

    artists = [
        f"{i}. {trunc(name, 26)} — {format_listening_minutes(ms)}"
        for i, (name, _plays, ms) in enumerate(
            summary.get("top_artists_by_time", [])[:3], 1
        )
    ]
    tracks = [
        f"{i}. {trunc(title, 30)}"
        for i, (title, _artist, _plays, _ms) in enumerate(
            summary.get("top_tracks", [])[:3], 1
        )
    ]
    column("Топ артистов", artists or ["—"], 64)
    column("Топ треков", tracks or ["—"], 640)
    d.text(
        (64, 602),
        "EngineX Player · посчитано по журналу прослушиваний",
        font=font(18),
        fill=gray,
    )
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


class ArtistStatsDialog(QDialog):
    """Карточка артиста: когда впервые слушали, сколько всего и любимый трек."""

    def __init__(
        self,
        stats: dict,
        parent=None,
        lifetime: dict | None = None,
        period_label: str = "",
    ) -> None:
        super().__init__(parent)
        from PyQt6.QtWidgets import (
            QHeaderView,
            QPushButton,
            QTableWidget,
            QTableWidgetItem,
            QVBoxLayout,
        )

        base = lifetime or stats
        self.setWindowTitle(f"Артист: {base.get('artist', '—')}")
        self.resize(520, 420)
        layout = QVBoxLayout(self)
        title = QLabel(str(base.get("artist", "—")))
        title.setStyleSheet("font-size: 16px; font-weight: 600;")
        layout.addWidget(title)

        for line in (
            f"Впервые прослушан: {format_event_date(base.get('first_at'))}",
            f"Всего: {base.get('plays', 0)} прослушиваний"
            f" · {format_listening_minutes(base.get('total_ms', 0))}"
            f" · треков: {base.get('unique_tracks', 0)}",
        ):
            layout.addWidget(QLabel(line))

        top = base.get("top_track")
        if top:
            top_title, top_plays, top_ms = top
            top_line = (
                f"Самый частый трек: {top_title} — {top_plays} прослушиваний"
                f" · {format_listening_minutes(top_ms)}"
            )
        else:
            top_line = "Самый частый трек: —"
        layout.addWidget(QLabel(top_line))

        if stats is not base and (
            stats.get("plays", 0),
            stats.get("total_ms", 0),
        ) != (base.get("plays", 0), base.get("total_ms", 0)):
            suffix = f" ({period_label})" if period_label else ""
            layout.addWidget(
                QLabel(
                    f"За выбранный период{suffix}: {stats.get('plays', 0)}"
                    f" · {format_listening_minutes(stats.get('total_ms', 0))}"
                )
            )

        layout.addWidget(QLabel("Топ треков артиста"))
        tracks = base.get("tracks") or []
        widget = QTableWidget(len(tracks), 3)
        widget.setHorizontalHeaderLabels(["Трек", "Прослушиваний", "Время"])
        widget.verticalHeader().setVisible(False)
        for r, (track_title, plays, ms) in enumerate(tracks):
            widget.setItem(r, 0, QTableWidgetItem(str(track_title)))
            widget.setItem(r, 1, QTableWidgetItem(str(plays)))
            widget.setItem(r, 2, QTableWidgetItem(format_listening_minutes(ms)))
        widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        widget.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(widget)

        self._share_payload = share_card_payload_artist_stats(
            str(base.get("artist", "")), base
        )
        self.btn_share = QPushButton("Поделиться картинкой (PNG)")
        self.btn_share.clicked.connect(self._save_share_card)
        layout.addWidget(self.btn_share)

        close_btn = QPushButton("Закрыть")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)

    def _save_share_card(self) -> bool:
        """Сохраняет PNG-карточку артиста (без обложки — рендер мгновенный)."""
        from PyQt6.QtWidgets import QFileDialog, QMessageBox

        payload = getattr(self, "_share_payload", {}) or {}
        default = str(
            Path.home()
            / "Documents"
            / share_card_default_name("artist", str(payload.get("title") or ""))
        )
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Сохранить карточку артиста", default, "PNG (*.png)"
        )
        if not chosen:
            return False
        try:
            out = build_share_card(payload, chosen)
        except Exception as exc:
            QMessageBox.critical(self, "Карточка артиста", str(exc))
            return False
        QMessageBox.information(self, "Карточка артиста", f"Сохранено:\n{out}")
        return True


class StatsDialog(QDialog):
    """Статистика прослушиваний из журнала events.db с выбором периода."""

    RANGE_PRESETS = [
        ("Всё время", "all"),
        ("Последние 7 дней", "7"),
        ("Последние 30 дней", "30"),
        ("Последние 90 дней", "90"),
        ("Этот год", "year"),
        ("Произвольный период", "custom"),
    ]

    def __init__(self, rows, parent=None, now=None) -> None:
        super().__init__(parent)
        import datetime

        from PyQt6.QtCore import QDate
        from PyQt6.QtWidgets import QDateEdit

        self.setWindowTitle("Статистика прослушивания")
        self.resize(640, 760)
        self._rows = [dict(row) for row in (rows or []) if isinstance(row, dict)]
        self._now = now or datetime.datetime.now()
        self._today = self._now.date()
        min_date, max_date = listening_date_bounds(self._rows)
        self._min_date = min_date or self._today
        self._max_date = max_date or self._today
        self._filtered_rows = list(self._rows)
        self._summary = summarize_listening(self._rows, now=self._now)
        self._all_summary = self._summary

        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Период:"))
        self.range_combo = QComboBox()
        for label, key in self.RANGE_PRESETS:
            self.range_combo.addItem(label, key)
        controls.addWidget(self.range_combo)
        self.date_from = QDateEdit()
        self.date_to = QDateEdit()
        min_qdate = QDate(1970, 1, 1)
        max_qdate = QDate(self._today.year + 1, 12, 31)

        def to_qdate(value):
            return QDate(value.year, value.month, value.day)

        for edit in (self.date_from, self.date_to):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("dd.MM.yyyy")
            edit.setDateRange(min_qdate, max_qdate)
        self.date_from.setDate(to_qdate(self._min_date))
        self.date_to.setDate(to_qdate(self._max_date))
        self.date_from.setEnabled(False)
        self.date_to.setEnabled(False)
        controls.addWidget(self.date_from)
        controls.addWidget(QLabel("—"))
        controls.addWidget(self.date_to)
        controls.addStretch(1)
        layout.addLayout(controls)

        self._content = QWidget(self)
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._content, 1)

        self.range_combo.currentIndexChanged.connect(self._on_range_changed)
        self.date_from.dateChanged.connect(self._on_custom_date_changed)
        self.date_to.dateChanged.connect(self._on_custom_date_changed)
        self._on_range_changed()

    def _range_key(self) -> str:
        return str(self.range_combo.currentData() or "all")

    def _preset_dates(self, key: str):
        import datetime

        today = self._today
        if key == "all":
            return self._min_date, self._max_date
        if key == "7":
            return today - datetime.timedelta(days=6), today
        if key == "30":
            return today - datetime.timedelta(days=29), today
        if key == "90":
            return today - datetime.timedelta(days=89), today
        if key == "year":
            return datetime.date(today.year, 1, 1), today
        return None, None

    def _current_dates(self):
        key = self._range_key()
        if key == "custom":
            start = self.date_from.date().toPyDate()
            end = self.date_to.date().toPyDate()
            if start > end:
                start, end = end, start
            return start, end
        return self._preset_dates(key)

    def _range_label(self) -> str:
        key = self._range_key()
        if key == "all":
            return "всё время"
        if key == "year":
            return "этот год"
        start, end = self._current_dates()
        if start is None or end is None:
            return ""
        return f"{start.strftime('%d.%m.%Y')} — {end.strftime('%d.%m.%Y')}"

    def _on_range_changed(self, *_args) -> None:
        from PyQt6.QtCore import QDate

        key = self._range_key()
        if key != "custom":
            start, end = self._preset_dates(key)
            start = start or self._min_date
            end = end or self._max_date
            if start > end:
                start = end
            for edit, value in ((self.date_from, start), (self.date_to, end)):
                edit.blockSignals(True)
                edit.setDate(QDate(value.year, value.month, value.day))
                edit.blockSignals(False)
        custom = key == "custom"
        self.date_from.setEnabled(custom)
        self.date_to.setEnabled(custom)
        self._rebuild()

    def _on_custom_date_changed(self, *_args) -> None:
        if self._range_key() == "custom":
            self._rebuild()

    def _make_table(self, title: str, headers: list[str], data_rows) -> object:
        from PyQt6.QtWidgets import (
            QHeaderView,
            QTableWidget,
            QTableWidgetItem,
        )

        self._content_layout.addWidget(QLabel(title))
        widget = QTableWidget(len(data_rows), len(headers))
        widget.setHorizontalHeaderLabels(headers)
        widget.verticalHeader().setVisible(False)
        for r, row in enumerate(data_rows):
            for c, value in enumerate(row):
                widget.setItem(r, c, QTableWidgetItem(str(value)))
        widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        widget.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._content_layout.addWidget(widget)
        return widget

    def _rebuild(self) -> None:
        from PyQt6.QtWidgets import QPushButton

        while self._content_layout.count():
            item = self._content_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        start, end = self._current_dates()
        filtered = filter_listening_rows(self._rows, start, end)
        summary = summarize_listening(filtered, now=self._now)
        self._filtered_rows = filtered
        self._summary = summary
        key = self._range_key()
        label = self._range_label()
        completions = summary.get("completions", {})
        if key == "all":
            header = (
                f"Всего прослушиваний: {summary.get('plays', 0)}"
                f" · Время: {format_listening_minutes(summary.get('total_ms', 0))}\n"
                f"За 7 дней: {summary.get('last7_plays', 0)}"
                f" · {format_listening_minutes(summary.get('last7_ms', 0))}"
                f"   За 30 дней: {summary.get('last30_plays', 0)}"
                f" · {format_listening_minutes(summary.get('last30_ms', 0))}\n"
                f"Полностью: {completions.get('complete', 0)}"
                f" · Частично: {completions.get('play', 0)}"
                f" · Пропущено: {completions.get('skip', 0)}"
            )
        else:
            header = (
                f"За период ({label}): прослушиваний {summary.get('plays', 0)}"
                f" · время {format_listening_minutes(summary.get('total_ms', 0))}\n"
                f"Полностью: {completions.get('complete', 0)}"
                f" · Частично: {completions.get('play', 0)}"
                f" · Пропущено: {completions.get('skip', 0)}"
            )
        header_label = QLabel(header)
        header_label.setWordWrap(True)
        self._content_layout.addWidget(header_label)

        self._artists_table = self._make_table(
            "Топ артистов по времени",
            ["Артист", "Прослушиваний", "Время"],
            [
                (name, plays, format_listening_minutes(ms))
                for name, plays, ms in summary.get("top_artists_by_time", [])
            ],
        )
        self._artists_table.cellDoubleClicked.connect(self._on_artist_row_activated)
        hint = QLabel(
            "Двойной клик по артисту — карточка: когда впервые слушали, "
            "сколько всего и самый частый трек."
        )
        hint.setWordWrap(True)
        self._content_layout.addWidget(hint)
        artist_btn = QPushButton("Карточка выбранного артиста")
        artist_btn.clicked.connect(self._open_selected_artist)
        self._content_layout.addWidget(artist_btn)

        self._make_table(
            "Топ треков",
            ["Трек", "Артист", "Прослушиваний", "Время"],
            [
                (title, artist, plays, format_listening_minutes(ms))
                for title, artist, plays, ms in summary.get("top_tracks", [])
            ],
        )

        weekday_names = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
        weekday_text = " · ".join(
            f"{name} {format_listening_minutes(ms)}"
            for name, ms in zip(weekday_names, summary.get("by_weekday_ms", []))
        )
        weekday_label = QLabel(f"По дням недели: {weekday_text}")
        weekday_label.setWordWrap(True)
        self._content_layout.addWidget(weekday_label)
        by_hour = summary.get("by_hour_ms", [])
        if by_hour and max(by_hour) > 0:
            peak = max(range(24), key=lambda h: by_hour[h])
            self._content_layout.addWidget(
                QLabel(
                    f"Чаще всего слушаете в {peak:02d}:00"
                    f" ({format_listening_minutes(by_hour[peak])})"
                )
            )

        def save_card() -> None:
            from PyQt6.QtWidgets import QFileDialog, QMessageBox

            default = str(Path.home() / "Documents" / "EngineX-Recap.png")
            chosen, _ = QFileDialog.getSaveFileName(
                self, "Сохранить карточку года", default, "PNG (*.png)"
            )
            if not chosen:
                return
            try:
                out = build_recap_card(self._all_summary, chosen)
            except Exception as exc:
                QMessageBox.critical(self, "Карточка года", str(exc))
                return
            QMessageBox.information(self, "Карточка года", f"Сохранено:\n{out}")

        card_btn = QPushButton("Карточка года (PNG)")
        card_btn.clicked.connect(save_card)
        self._content_layout.addWidget(card_btn)
        self._content_layout.addStretch(1)

    def _on_artist_row_activated(self, row: int, _column: int = 0) -> None:
        artists = self._summary.get("top_artists_by_time", [])
        if 0 <= row < len(artists):
            self._open_artist_card(artists[row][0])

    def _open_selected_artist(self) -> None:
        table = getattr(self, "_artists_table", None)
        row = table.currentRow() if table is not None else -1
        if row >= 0:
            self._on_artist_row_activated(row)

    def _open_artist_card(self, artist: str) -> None:
        if not artist:
            return
        lifetime = summarize_artist(self._rows, artist)
        period = summarize_artist(self._filtered_rows, artist)
        label = "" if self._range_key() == "all" else self._range_label()
        dialog = ArtistStatsDialog(period, self, lifetime=lifetime, period_label=label)
        dialog.exec()


class MpvCalibrationDialog(QDialog):
    """Калибровка 5.1: расстояния до колонок, уровни, центр и DRC."""

    NAMES = [
        "FL левый",
        "FR правый",
        "FC центр",
        "LFE сабвуфер",
        "BL тыл левый",
        "BR тыл правый",
    ]

    def __init__(self, settings, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Калибровка звука 5.1")
        self.resize(440, 460)
        lay = QVBoxLayout(self)

        info = QLabel(
            "Измерьте рулеткой расстояние от места прослушивания до каждой "
            "колонки. Уровни задаются по шумомеру (или на слух) в дБ. "
            "Задержки компенсируют разницу расстояний."
        )
        info.setWordWrap(True)
        lay.addWidget(info)

        dist, trim, center = load_calibration(settings)
        grid = QGridLayout()
        grid.addWidget(QLabel("Канал"), 0, 0)
        grid.addWidget(QLabel("Расстояние"), 0, 1)
        grid.addWidget(QLabel("Уровень"), 0, 2)
        self.dist_spins: list[QDoubleSpinBox] = []
        self.trim_spins: list[QDoubleSpinBox] = []
        for i, name in enumerate(self.NAMES):
            grid.addWidget(QLabel(name), i + 1, 0)
            distance = QDoubleSpinBox()
            distance.setRange(0.3, 15.0)
            distance.setDecimals(2)
            distance.setSingleStep(0.1)
            distance.setSuffix(" м")
            distance.setValue(dist[i])
            level = QDoubleSpinBox()
            level.setRange(-12.0, 12.0)
            level.setDecimals(1)
            level.setSingleStep(0.5)
            level.setSuffix(" дБ")
            level.setValue(trim[i])
            grid.addWidget(distance, i + 1, 1)
            grid.addWidget(level, i + 1, 2)
            self.dist_spins.append(distance)
            self.trim_spins.append(level)
        lay.addLayout(grid)

        row = QHBoxLayout()
        row.addWidget(QLabel("Буст центра:"))
        self.center_spin = QDoubleSpinBox()
        self.center_spin.setRange(-12.0, 12.0)
        self.center_spin.setDecimals(1)
        self.center_spin.setSingleStep(0.5)
        self.center_spin.setSuffix(" дБ")
        self.center_spin.setValue(center)
        row.addWidget(self.center_spin)
        row.addWidget(QLabel("DRC:"))
        self.drc_combo = QComboBox()
        self.drc_combo.addItems(["off", "movie", "night"])
        current = str(settings.value("ac3_drc", "movie") or "movie")
        self.drc_combo.setCurrentText(
            current if current in ("off", "movie", "night") else "movie"
        )
        row.addWidget(self.drc_combo)
        row.addStretch()
        lay.addLayout(row)
        lay.addStretch()

        buttons = QHBoxLayout()
        reset = QPushButton("Сброс")
        reset.clicked.connect(self._reset)
        cancel = QPushButton("Отмена")
        cancel.clicked.connect(self.reject)
        apply_button = QPushButton("Применить")
        apply_button.clicked.connect(self.accept)
        buttons.addWidget(reset)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(apply_button)
        lay.addLayout(buttons)

    def _reset(self) -> None:
        for spin in self.dist_spins:
            spin.setValue(2.0)
        for spin in self.trim_spins:
            spin.setValue(0.0)
        self.center_spin.setValue(0.0)
        self.drc_combo.setCurrentText("movie")

    def save(self) -> None:
        self.settings.setValue(
            "calib_dist", ",".join(f"{s.value():.2f}" for s in self.dist_spins)
        )
        self.settings.setValue(
            "calib_trim", ",".join(f"{s.value():.1f}" for s in self.trim_spins)
        )
        self.settings.setValue("calib_center", self.center_spin.value())
        self.settings.setValue("ac3_drc", self.drc_combo.currentText())


def _initial_video_enabled(settings) -> bool:
    """Видео включено по умолчанию.

    Старые версии при одном сбое писали video_enabled=false навсегда —
    одноразовая миграция (ключ video_enabled_default_v2) возвращает true.
    Ручное отключение пользователем после миграции уважается.
    """
    if not settings.contains("video_enabled_default_v2"):
        settings.setValue("video_enabled", "true")
        settings.setValue("video_enabled_default_v2", "true")
    return str(settings.value("video_enabled", "true") or "true").lower() == "true"


def _liked_from_events_db(db_path) -> tuple[list[Song], list[Song]]:
    """Восстановление избранного из журнала событий.

    Состояние трека — последнее действие like/unlike/dislike по нему;
    порядок — от самого свежего лайка. Используется, только если списки
    избранного пусты (ключ реестра уже пропадал без следа).
    """
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT track_id, source, kind, title, artist, action, "
            "duration_ms, created_at FROM events "
            "WHERE action IN ('like','unlike','dislike','undislike') ORDER BY id"
        ).fetchall()
    finally:
        conn.close()
    last: dict[str, tuple] = {}
    for row in rows:
        last[row[0]] = row

    def build(row: tuple, liked: bool) -> Song:
        track_id, source, kind, title, artist, _action, dur_ms, _ts = row
        if ":" in str(track_id):
            src, vid = str(track_id).split(":", 1)
        else:
            src, vid = (source or "youtube"), str(track_id)
        dur = ""
        if dur_ms:
            sec = int(dur_ms) // 1000
            dur = f"{sec // 60}:{sec % 60:02d}"
        return Song(
            video_id=vid,
            title=title or "",
            artists=artist or "",
            duration=dur,
            liked=liked,
            disliked=not liked,
            kind_hint="video" if kind == "video" else "",
            source=src or source or "youtube",
        )

    liked_rows = [r for r in last.values() if r[5] == "like"]
    disliked_rows = [r for r in last.values() if r[5] == "dislike"]
    liked_rows.sort(key=lambda r: r[7] or "", reverse=True)
    disliked_rows.sort(key=lambda r: r[7] or "", reverse=True)
    return (
        [build(r, True) for r in liked_rows],
        [build(r, False) for r in disliked_rows],
    )


# ---------------- синхронизация библиотеки через OneDrive ----------------

SYNC_FILE_NAME = "enginex_library.json"
SYNC_VERSION = 1
SYNC_STATES = ("like", "dislike", "none")


def default_sync_dir() -> Optional[Path]:
    """Папка OneDrive: переменные окружения, затем ~/OneDrive."""
    import os

    for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        value = os.environ.get(key, "")
        if value and Path(value).is_dir():
            return Path(value)
    fallback = Path.home() / "OneDrive"
    return fallback if fallback.is_dir() else None


def _clean_sync_entry(entry) -> Optional[dict]:
    """Известные поля + валидное состояние; неизвестные скалярные поля сохраняем
    (старая версия приложения не должна стирать поля будущих версий)."""
    if not isinstance(entry, dict):
        return None
    state = str(entry.get("state") or "")
    if state not in SYNC_STATES:
        return None
    cleaned = {
        "state": state,
        "ts": str(entry.get("ts") or ""),
        "title": str(entry.get("title") or ""),
        "artist": str(entry.get("artist") or ""),
        "source": str(entry.get("source") or ""),
        "kind": str(entry.get("kind") or ""),
        "tags": str(entry.get("tags") or ""),
    }
    for key, value in entry.items():
        if key not in cleaned and isinstance(value, (str, int, float, bool)):
            cleaned[str(key)] = value
    return cleaned


SYNC_BACKUP_NAME = SYNC_FILE_NAME + ".bak"


def _read_sync_file(path) -> Optional[dict]:
    """Очищенное содержимое файла синхронизации или None, если файл негоден."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != SYNC_VERSION:
        return None
    likes = data.get("likes")
    if not isinstance(likes, dict):
        return None
    cleaned = {}
    for track_id, entry in likes.items():
        item = _clean_sync_entry(entry)
        if item is not None and track_id:
            cleaned[str(track_id)] = item
    subs = {"ts": 0, "items": []}
    subs_raw = data.get("subs")
    if isinstance(subs_raw, dict):
        try:
            subs_ts = int(subs_raw.get("ts") or 0)
        except (TypeError, ValueError):
            subs_ts = 0
        subs_items = []
        for item in subs_raw.get("items") or []:
            if isinstance(item, dict):
                nm = str(item.get("name") or "")
                iid = str(item.get("id") or "")
                if nm or iid:
                    subs_items.append(
                        {
                            "source": str(item.get("source") or "youtube"),
                            "name": nm,
                            "id": iid,
                        }
                    )
        subs = {"ts": subs_ts, "items": subs_items}
    return {
        "version": SYNC_VERSION,
        "likes": cleaned,
        "subs": subs,
        "books": normalize_ak_progress(data.get("books")),
    }


def read_sync_library(path) -> dict:
    """Читает файл синхронизации. Нет файла/битый JSON/чужой формат -> пробуем
    резервную копию .bak; если и её нет - пусто."""
    empty = {
        "version": SYNC_VERSION,
        "likes": {},
        "subs": {"ts": 0, "items": []},
        "books": {},
    }
    data = _read_sync_file(path)
    if data is not None:
        return data
    backup = Path(path).with_name(SYNC_BACKUP_NAME)
    if str(path) != str(backup):
        data = _read_sync_file(backup)
        if data is not None:
            return data
    return empty


def write_sync_library(path, payload: dict) -> None:
    """Атомарная запись: временный файл рядом с целевым + replace.

    Перед заменой годный текущий файл копируется в .bak (страховка от порчи).
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if _read_sync_file(path) is not None:
        try:
            shutil.copy2(path, path.with_name(SYNC_BACKUP_NAME))
        except OSError:
            pass
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True),
        encoding="utf-8",
    )
    tmp.replace(path)


def library_state_from_db(db_path) -> dict[str, dict]:
    """Последнее like/dislike-состояние каждого трека из журнала событий."""
    import sqlite3

    if not Path(db_path).exists():
        return {}
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT track_id, source, kind, title, artist, action, tags, created_at "
            "FROM events WHERE action IN ('like','unlike','dislike','undislike') "
            "ORDER BY id"
        ).fetchall()
    except sqlite3.Error:
        return {}
    finally:
        conn.close()
    state: dict[str, dict] = {}
    for track_id, source, kind, title, artist, action, tags, ts in rows:
        state[str(track_id)] = {
            "state": {
                "like": "like",
                "dislike": "dislike",
            }.get(str(action), "none"),
            "ts": str(ts or ""),
            "title": str(title or ""),
            "artist": str(artist or ""),
            "source": str(source or ""),
            "kind": str(kind or ""),
            "tags": str(tags or ""),
        }
    return state


def _clamp_future_ts(ts: str, now_dt) -> str:
    """Метку из далёкого будущего (сильно рассинхронизированные часы) поджимаем к now,
    иначе одно skew-устройство навсегда выигрывало бы все слияния. Срабатывание логируем."""
    import datetime

    try:
        moment = datetime.datetime.fromisoformat(str(ts or ""))
    except ValueError:
        return ts
    if moment > now_dt + datetime.timedelta(days=1):
        clamped = now_dt.isoformat(timespec="seconds")
        log_video(f"sync: clamped future ts {ts} -> {clamped}")
        return clamped
    return ts


def _sync_entry_rank(entry: dict) -> tuple:
    """Детерминированный ранг записи для ничьих по времени: кортеж не зависит
    от того, локальная запись или удалённая, поэтому оба устройства выберут
    одинаковую запись при равных метках."""
    rank = {"none": 0, "dislike": 1, "like": 2}.get(str(entry.get("state") or ""), 0)
    return (
        str(entry.get("ts") or ""),
        rank,
        str(entry.get("title") or ""),
        str(entry.get("artist") or ""),
        str(entry.get("source") or ""),
        str(entry.get("kind") or ""),
        str(entry.get("tags") or ""),
    )


def merge_library(local: dict, remote: dict) -> dict[str, dict]:
    """Слияние по времени записи (LWW): побеждает более свежее состояние.

    При равных метках времени решает детерминированный ранг записи
    (_sync_entry_rank), одинаковый на всех устройствах, — без расхождений копий.
    """
    import datetime

    now_dt = datetime.datetime.now()
    merged: dict[str, dict] = {}
    for entries in (remote, local):
        for track_id, raw in entries.items():
            item = _clean_sync_entry(raw)
            if item is None or not track_id:
                continue
            item["ts"] = _clamp_future_ts(item["ts"], now_dt)
            old = merged.get(str(track_id))
            if old is None or _sync_entry_rank(item) >= _sync_entry_rank(old):
                merged[str(track_id)] = item
    return merged


def read_sync_conflicts(folder) -> tuple[dict, int]:
    """Конфликтные копии OneDrive рядом с основным файлом: сливаем все.

    OneDrive создаёт файлы вида «enginex_library-DESKTOP-XXXX.json» или
    «enginex_library (1).json» при одновременной правке с двух устройств.
    Возвращает (слитые likes, число учтённых копий). Основной файл и .bak не трогаем.
    """
    folder = Path(folder)
    merged: dict = {}
    count = 0
    try:
        candidates = sorted(folder.glob("enginex_library*.json"))
    except OSError:
        return {}, 0
    for candidate in candidates:
        if candidate.name in (SYNC_FILE_NAME, SYNC_BACKUP_NAME):
            continue
        likes = read_sync_library(candidate)["likes"]
        if likes:
            merged = merge_library(merged, likes)
            count += 1
    return merged, count


def read_sync_conflict_books(folder) -> dict:
    """Закладки книг из конфликтных копий файла синхронизации (LWW-слияние)."""
    folder = Path(folder)
    merged: dict = {}
    try:
        candidates = sorted(folder.glob("enginex_library*.json"))
    except OSError:
        return {}
    for candidate in candidates:
        if candidate.name in (SYNC_FILE_NAME, SYNC_BACKUP_NAME):
            continue
        books = normalize_ak_progress(read_sync_library(candidate).get("books"))
        if books:
            merged = merge_ak_progress(merged, books)
    return merged


def _song_from_sync_entry(track_id: str, entry: dict) -> Song:
    source = str(entry.get("source") or "")
    if ":" in track_id:
        src, video_id = track_id.split(":", 1)
        source = source or src
    else:
        video_id = track_id
    return Song(
        video_id=video_id,
        title=str(entry.get("title") or ""),
        artists=str(entry.get("artist") or ""),
        source=source or "youtube",
        kind_hint="video" if entry.get("kind") == "video" else "",
    )


def apply_library_state(events: "EventLog", merged: dict[str, dict]) -> int:
    """Пишет в журнал недостающие like/dislike-события. Возвращает число записей."""
    current = library_state_from_db(events.path)
    applied = 0
    for track_id, entry in merged.items():
        if current.get(track_id, {}).get("state") == entry["state"]:
            continue
        action = {"like": "like", "dislike": "dislike"}.get(entry["state"], "unlike")
        events.add_at(_song_from_sync_entry(track_id, entry), action, entry["ts"])
        applied += 1
    return applied


def _sync_file_version(path) -> Optional[int]:
    """Версия формата в файле синхронизации (None - файла нет или он не читается)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and isinstance(data.get("version"), int):
        return int(data["version"])
    return None


def sync_library_once(events: "EventLog", sync_dir=None, ak_progress=None) -> dict:
    """Сливает локальное избранное с общим файлом в папке OneDrive."""
    folder = Path(sync_dir) if sync_dir else default_sync_dir()
    if folder is None:
        return {"ok": False, "reason": "onedrive не найден", "applied": 0, "likes": 0}
    path = folder / SYNC_FILE_NAME
    # Файл будущей версии формата не трогаем вообще: ни чтения слиянием, ни перезаписи.
    future_version = _sync_file_version(path)
    if future_version is not None and future_version > SYNC_VERSION:
        return {
            "ok": False,
            "reason": f"файл синхронизации версии {future_version}: обновите приложение",
            "applied": 0,
            "likes": 0,
            "conflicts": 0,
        }
    remote = read_sync_library(path)
    conflict_likes, conflict_count = read_sync_conflicts(folder)
    if conflict_likes:
        remote = {
            "version": SYNC_VERSION,
            "likes": merge_library(remote["likes"], conflict_likes),
            "subs": remote.get("subs", {"ts": 0, "items": []}),
        }
    local = library_state_from_db(events.path)
    merged = merge_library(local, remote["likes"])
    applied = apply_library_state(events, merged)
    remote_books = normalize_ak_progress(remote.get("books"))
    conflict_books = read_sync_conflict_books(folder)
    if conflict_books:
        remote_books = merge_ak_progress(remote_books, conflict_books)
    merged_books = merge_ak_progress(normalize_ak_progress(ak_progress), remote_books)
    write_sync_library(
        path,
        {
            "version": SYNC_VERSION,
            "updated_at": EventLog.now(),
            "likes": merged,
            "subs": remote.get("subs", {"ts": 0, "items": []}),
            "books": merged_books,
        },
    )
    return {
        "ok": True,
        "path": str(path),
        "applied": applied,
        "likes": len(merged),
        "merged": merged,
        "books": merged_books,
        "conflicts": conflict_count,
    }


class MusicWidget(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.service = YTMusicService()
        _prefs = QSettings("SubQ", "YouTubeMusicWidget")
        # mpv - основной аудио-движок; pygame остаётся запасным без mpv
        self._mpv_audio = (
            str(_prefs.value("mpv_audio", "true")).lower() == "true"
            and _find_mpv() is not None
        )
        self.player = MpvAudioPlayer(self) if self._mpv_audio else AudioPlayer()
        try:
            self._volume = max(0, min(100, int(_prefs.value("volume", 80) or 80)))
        except (TypeError, ValueError):
            self._volume = 80
        if hasattr(self.player, "set_volume"):
            self.player.set_volume(self._volume)
        self.current_song: Optional[Song] = None
        self._drag_pos: Optional[QPoint] = None
        self._search_worker: Optional[SearchWorker] = None
        self._related_worker: Optional[RelatedWorker] = None
        self._cover_loader: Optional[CoverLoader] = None
        self._compact_anim: Optional[QPropertyAnimation] = None
        self._download_worker: Optional[DownloadWorker] = None
        self._current_file: Optional[str] = None
        self._current_video_file: Optional[str] = None
        self._temp_dir = tempfile.mkdtemp(prefix="ytmusic_widget_")
        self._tray: Optional[QSystemTrayIcon] = None
        self._force_quit = False
        self.settings = QSettings("SubQ", "YouTubeMusicWidget")
        self._history: list[str] = normalize_str_list(
            self.settings.value("search_history", [])
        )
        self._history_model = QStringListModel(self._history, self)
        self._last_search_query = ""
        self._back_stack: list[Song] = []
        self._play_history: list[Song] = self._load_play_history()
        self._liked_songs: list[Song] = self._load_liked_songs()
        self._disliked_songs: list[Song] = self._load_disliked_songs()
        self._recover_favorites_if_empty()
        # журнал прослушиваний (SQLite): сигналы для будущей «Моей волны»
        self._events = EventLog(_app_data_dir() / "events.db")
        self._events.import_seed(self._liked_songs, self._play_history)
        # общий файл избранного в OneDrive: телефон и компьютер видят одни лайки
        if str(self.settings.value("sync_onedrive", "on") or "on") != "off":
            self._sync_library(silent=True)
        # периодическая автосинхронизация + debounce после лайков/дизлайков
        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(5 * 60 * 1000)
        self._sync_timer.timeout.connect(self._on_sync_timer)
        self._sync_timer.start()
        self._sync_debounce = QTimer(self)
        self._sync_debounce.setSingleShot(True)
        self._sync_debounce.setInterval(2000)
        self._sync_debounce.timeout.connect(lambda: self._sync_library(silent=True))
        # SponsorBlock: сегменты текущего видео + очередь результатов фоновой загрузки
        self._sb_segments: list[tuple[float, float]] = []
        self._sb_video_id = ""
        self._sb_skipped: set[float] = set()
        self._sb_queue: queue.Queue = queue.Queue()
        # ReturnYouTubeDislike: очередь результатов + кэш «видео -> текст счётчика»
        self._ryd_queue: queue.Queue = queue.Queue()
        self._ryd_cache: dict[str, str] = {}
        self._foreign_guard_last = 0.0
        # таймер сна: обратный отсчёт на монотонных часах + затухание в последние 30 с;
        # режимы songs/queue считают завершения треков, а не минуты
        self._sleep_preset_min = 0
        self._sleep_mode = ""
        self._sleep_songs_left = 0
        self._sleep_deadline = 0.0
        self._sleep_start_volume = 0
        self._sleep_warned = False
        self._sleep_ramped = False
        self._sleep_timer = QTimer(self)
        self._sleep_timer.setInterval(1000)
        self._sleep_timer.timeout.connect(self._on_sleep_tick)
        self._play_event_id = 0
        self._play_log_song: Optional[Song] = None
        self._user_switched = False
        # возобновление длинных записей (>=10 мин) с места остановки
        self._long_resume_pending_ms = 0
        self._long_resume_timer = QTimer(self)
        self._long_resume_timer.setInterval(20_000)
        self._long_resume_timer.timeout.connect(self._save_long_resume_periodic)
        self._long_resume_timer.start()
        # короткое описание текущего трека прямо в нижней панели
        self._inline_info = InfoLookup(self)
        self._inline_info.finished.connect(self._on_inline_info)
        self._inline_desc: dict[str, str] = {}
        self._inline_pending = ""
        self._undo_action = None
        self._undo_timer = QTimer(self)
        self._undo_timer.setSingleShot(True)
        self._undo_timer.setInterval(6000)
        self._undo_timer.timeout.connect(self._hide_undo)
        self._view = "search"
        self._library_category = "liked"
        self._home_loaded = False
        self._home_playlists: list[dict] = []
        self._home_worker = None
        self._home_playlist_worker = None
        self._showing_liked = False
        self._play_stats: dict = self._load_play_stats()
        self._radio_seeds: list[RadioSeed] = self._load_radio_seeds()
        self._radio_queue: list[Song] = []
        self._radio_enabled = False
        self._radio_waiting = False
        self._was_playing = False
        self._replay_mix: list[Song] = []
        self._replay_mix_date: str = str(
            self.settings.value("replay_mix_date", "") or ""
        )
        self._bg_workers: list = []
        self._lyrics_screen: Optional[LyricsScreen] = None
        self._lyrics_worker: Optional[LyricsWorker] = None
        self._lrclib_worker: Optional[LrcLibWorker] = None
        self._envelope_worker: Optional[EnvelopeWorker] = None
        self._screen_cover_loader: Optional[CoverLoader] = None
        self._video_enabled = _initial_video_enabled(self.settings)
        self._stream_video = (
            str(self.settings.value("stream_video", "true")).lower() == "true"
        )
        self._video_quality = str(
            self.settings.value("video_quality", "auto") or "auto"
        )
        if self._video_quality not in VIDEO_QUALITY_LEVELS:
            self._video_quality = "auto"
        self._text_enabled = (
            str(self.settings.value("show_text", "true")).lower() == "true"
        )
        self._autoplay = str(self.settings.value("autoplay", "true")).lower() == "true"
        self._audio_profile = str(
            self.settings.value("audio_profile", "cinema") or "cinema"
        )
        if self._audio_profile not in AUDIO_PROFILE_FILTERS:
            self._audio_profile = "cinema"
        self.player.audio_profile = self._audio_profile
        self._video_active = False
        self._video_worker: Optional[VideoDownloadWorker] = None
        self._stream_worker: Optional[StreamResolveWorker] = None
        self._stream_url_cache: dict[tuple[str, int], tuple] = {}
        self._prefetch_worker: Optional[StreamResolveWorker] = None
        self._comments_cache: dict[str, list] = {}
        self._comments_worker: Optional[CommentsWorker] = None
        self._url_worker: Optional[UrlResolveWorker] = None
        self._rutube_video_worker: Optional[UrlResolveWorker] = None
        self._archive_search_worker: Optional[ArchiveSearchWorker] = None
        self._archive_play_worker: Optional[ArchiveItemWorker] = None
        self._resume_position_ms = 0
        # локальные папки: следующие/предыдущие идут только из выбранной папки
        self._iptv_queue: list[Song] = []
        self._iptv_index = 0
        self._iptv_current_url = ""
        self._iptv_tried: set[str] = set()
        self._dl_retry_tried: set[str] = set()
        self._direct_fallback_tried: set[str] = set()
        try:
            _working = json.loads(str(self.settings.value("iptv_working", "") or ""))
        except ValueError:
            _working = {}
        self._iptv_working: dict[str, str] = (
            {str(k): str(v) for k, v in _working.items() if v}
            if isinstance(_working, dict)
            else {}
        )
        self._station_queue: list[Song] = []
        self._station_index = 0
        self._local_queue: list[Song] = []
        self._play_context_songs: list[Song] = []
        self._local_index = 0
        self._local_video_queue: list[str] = []
        self._local_video_index = 0
        self._shuffle = False
        self._repeat = 0  # 0 выкл, 1 весь список, 2 один трек
        self._prefetched_song: Optional[Song] = None
        self._prefetched_file: Optional[str] = None
        self._prefetch_worker: Optional[DownloadWorker] = None
        self._prefetch_gen = 0
        # «Моя волна»: профиль вкуса и очередь из wave_engine
        self._wave = None
        self._wave_worker: Optional[WaveWorker] = None
        self._wave_enabled = False
        self._wave_candidates: dict = {}
        self._crop_cache: dict = _read_json_file(
            _app_data_dir() / "crop_cache.json", {}
        )
        self._fallback_cycle: list[str] = []
        self._wave_novelty = float(self.settings.value("wave_novelty", 0.3) or 0.3)
        self._wave_mood = [
            tag
            for tag in str(self.settings.value("wave_mood", "") or "").split(",")
            if tag
        ]
        self._local_video_worker: Optional[VideoPrepareWorker] = None
        # локальное видео: исходник, который пробуем во встроенном Qt, и признак
        # уже выполненной подготовки (fallback: Qt на исходнике -> ремукс)
        self._local_recovery_path = ""
        self._local_recovery_tried = False
        self._local_prepare_path = ""
        self._video_pending_id: Optional[str] = None
        self._audio_dir = str(Path(self._temp_dir) / "audio")
        self._video_dir = str(_video_cache_dir())

        self._build_ui()
        _app = QApplication.instance()
        if _app is not None:
            # стрелки влево/вправо - переключение треков
            _app.installEventFilter(self)
        if hasattr(self.player, "metadata_changed"):
            self.player.metadata_changed.connect(self._on_stream_metadata)
        if hasattr(self.player, "track_started"):
            self.player.track_started.connect(self._on_mpv_track_started)
        if hasattr(self.player, "audio_exhausted"):
            self.player.audio_exhausted.connect(self._refresh_player_audio)
        self._lyrics_screen.slider_vol.setValue(self._volume)
        self._theme_mode = str(
            self.settings.value("theme_mode", "auto") or "auto"
        ).lower()
        if self._theme_mode not in THEME_MODES:
            self._theme_mode = "auto"
        self._theme_light = resolve_theme(self._theme_mode)
        self._apply_theme(
            self._theme_light,
            self._theme_mode if self._theme_mode in BRAND_THEMES else None,
        )
        self._theme_timer = QTimer(self)
        self._theme_timer.setInterval(60_000)
        self._theme_timer.timeout.connect(self._check_theme_auto)
        self._theme_timer.start()
        saved_geometry = self.settings.value("window_geometry")
        if saved_geometry is not None:
            self.restoreGeometry(saved_geometry)
        self._layout_save_timer = QTimer(self)
        self._layout_save_timer.setSingleShot(True)
        self._layout_save_timer.setInterval(800)
        self._layout_save_timer.timeout.connect(self._save_layout_state)
        self.main_split.splitterMoved.connect(
            lambda *_: self._layout_save_timer.start()
        )
        if self._lyrics_screen is not None:
            self._lyrics_screen.split_video.splitterMoved.connect(
                lambda *_: (
                    self._lyrics_screen._layout_video_overlays(),
                    self._layout_save_timer.start(),
                )
            )
        # пропорции применяем после show(): до него у сплиттеров нет размера
        QTimer.singleShot(0, self._restore_splitter_proportions)
        self._log_ui_metrics()
        # при запуске нет ни видео, ни текста - панель не должна занимать место
        QTimer.singleShot(0, self._lyrics_screen._sync_presence)
        self._build_tray()
        self._check_dependencies()
        self._show_history()
        # радио: следим за окончанием трека
        self._radio_timer = QTimer(self)
        self._radio_timer.setInterval(1000)
        self._radio_timer.timeout.connect(self._check_track_end)
        self._radio_timer.start()

    # ----- UI -----
    def _build_ui(self) -> None:
        self.setWindowTitle(APP_TITLE)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        # WA_TranslucentBackground НЕ ставим: он ломает отрисовку QVideoWidget
        width, height = WINDOW_W, 920
        screen = QApplication.primaryScreen()
        if screen is not None:
            # при масштабе 125-150% окно не должно вылезать за экран
            available = screen.availableGeometry()
            width = min(width, max(360, available.width() - 80))
            height = min(height, max(300, available.height() - 80))
        self.resize(width, height)
        self.setMinimumSize(360, 200)

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)

        lay = QVBoxLayout(root)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        # шапка целиком (заголовок, поиск, инструменты): в театре скрывается
        self.header_box = QWidget()
        header_lay = QVBoxLayout(self.header_box)
        header_lay.setContentsMargins(0, 0, 0, 0)
        header_lay.setSpacing(10)

        # заголовок
        head = QHBoxLayout()
        self.lbl_title = QLabel(APP_TITLE)
        self.lbl_title.setStyleSheet("color:#fff; font-size:16px; font-weight:700;")
        self.btn_settings = QPushButton("⚙")
        self.btn_settings.setFixedSize(28, 28)
        self.btn_settings.clicked.connect(self._show_main_menu)
        self.btn_hide = QPushButton("─")
        self.btn_hide.setFixedSize(28, 28)
        self.btn_hide.setToolTip("Скрыть в трей — музыка продолжит играть")
        self.btn_hide.clicked.connect(self._hide_to_tray)
        self.btn_close = QPushButton("✕")
        self.btn_close.setFixedSize(28, 28)
        self.btn_close.clicked.connect(self.close)
        for b in (self.btn_settings, self.btn_hide, self.btn_close):
            b.setStyleSheet(
                """
                QPushButton { color:#ccc; background:rgba(255,255,255,0.08);
                              border-radius:14px; font-size:14px; }
                QPushButton:hover { background:rgba(255,255,255,0.18); color:#fff; }
            """
            )
        head.addWidget(self.lbl_title)
        head.addStretch()
        head.addWidget(self.btn_settings)
        head.addWidget(self.btn_hide)
        head.addWidget(self.btn_close)
        for _button, _kind, _tip in (
            (self.btn_settings, "sliders", "Настройки"),
            (self.btn_hide, "minus", "Свернуть в трей"),
            (self.btn_close, "close", "Закрыть"),
        ):
            _button.setText("")
            set_button_icon(_button, _kind, 13)
            _button.setToolTip(_tip)
        header_lay.addLayout(head)

        # поиск
        search_lay = QHBoxLayout()
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("Поиск песен, артистов или ссылка…")
        self.ed_search.returnPressed.connect(self._submit_search)
        self.ed_search.installEventFilter(self)
        self._completer = QCompleter(self._history_model, self)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self._completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.ed_search.setCompleter(self._completer)
        self.btn_search = QPushButton("Искать")
        self.btn_search.clicked.connect(self._do_search)
        self.btn_search.setFixedWidth(90)
        self.btn_search.setStyleSheet(
            """
            QPushButton { background:#f43f5e; color:#fff; border:none;
                          border-radius:16px; font-size:12px; font-weight:600; }
            QPushButton:hover { background:#fb5873; }
            """
        )
        self.btn_history = QPushButton("🕘")
        self.btn_history.setFixedWidth(34)
        self.btn_history.setToolTip("История прослушиваний")
        self.btn_history.clicked.connect(self._show_history)
        self.btn_liked = QPushButton("❤")
        self.btn_liked.setFixedWidth(34)
        self.btn_liked.setToolTip("Понравившиеся треки")
        self.btn_liked.clicked.connect(self._show_liked)
        self.btn_replay = QPushButton("↺")
        self.btn_replay.setFixedWidth(34)
        self.btn_replay.setToolTip("Replay Mix: треки, которые вы слушаете чаще всего")
        self.btn_replay.clicked.connect(self._play_replay_mix)
        self.btn_radio_builder = QPushButton("📻+")
        self.btn_radio_builder.setFixedWidth(44)
        self.btn_radio_builder.setToolTip("Радио-конструктор: артисты, треки, жанры")
        self.btn_radio_builder.clicked.connect(self._open_radio_builder)
        self.btn_local = QPushButton("📂")
        self.btn_local.setFixedWidth(34)
        self.btn_local.setToolTip("Открыть папку с музыкой")
        self.btn_local.clicked.connect(self._open_local_folder)
        self.btn_stations = QPushButton("📡")
        self.btn_stations.setFixedWidth(34)
        self.btn_stations.setToolTip("Интернет-радио (бесплатные станции)")
        self.btn_stations.clicked.connect(self._open_radio_stations)
        self.btn_iptv = QPushButton()
        self.btn_iptv.setToolTip("IPTV каналы")
        self.btn_iptv.clicked.connect(self._open_iptv)
        self.btn_open_video = QPushButton()
        self.btn_open_video.setToolTip("Открыть локальное видео")
        self.btn_open_video.clicked.connect(self._open_local_video_file)
        # один стиль и одна высота у всех инструментов
        for _button, _kind in (
            (self.btn_history, "clock"),
            (self.btn_liked, "heart_filled"),
            (self.btn_replay, "repeat"),
            (self.btn_radio_builder, "mix"),
            (self.btn_local, "folder"),
            (self.btn_stations, "radio"),
            (self.btn_iptv, "film"),
            (self.btn_open_video, "film"),
        ):
            _button.setText("")
            set_button_icon(
                _button,
                _kind,
                18,
                "#ff2d55" if _button is self.btn_liked else "#ffffff",
            )
            style_round_button(_button, 32)
            _button.setFixedHeight(32)
        self.cmb_source = QComboBox()
        self.cmb_source.addItem("YouTube", "youtube")
        self.cmb_source.addItem("Видео YouTube", "youtube_video")
        self.cmb_source.addItem("SoundCloud", "soundcloud")
        self.cmb_source.addItem("Rutube", "rutube")
        self.cmb_source.addItem("Internet Archive", "archive")
        self.cmb_source.setFixedWidth(96)
        self.cmb_source.setFixedHeight(32)
        self.cmb_source.setStyleSheet(
            """
            QComboBox { color:#fff; background:rgba(255,255,255,0.10);
                        border:1px solid rgba(255,255,255,0.18); border-radius:10px;
                        padding:4px 8px; font-size:12px; }
            QComboBox QAbstractItemView { color:#fff; background:#1a1a1e;
                        selection-background-color:#ff2d55; }
        """
        )
        self.ed_search.setStyleSheet(
            """
            QLineEdit { color:#fff; background:rgba(255,255,255,0.10);
                        border:1px solid rgba(255,255,255,0.18); border-radius:10px;
                        padding:6px 10px; font-size:13px; }
            QLineEdit:focus { border-color:#ff0; }
        """
        )
        # строка поиска и кнопка - той же высоты, что и инструменты
        self.ed_search.setFixedHeight(32)
        self.btn_search.setFixedHeight(32)
        search_lay.addWidget(self.ed_search)
        search_lay.addWidget(self.btn_search)
        header_lay.addLayout(search_lay)

        tools_lay = QHBoxLayout()
        tools_lay.setSpacing(6)
        tools_lay.addWidget(self.cmb_source)
        tools_lay.addWidget(self.btn_history)
        tools_lay.addWidget(self.btn_liked)
        tools_lay.addWidget(self.btn_replay)
        tools_lay.addWidget(self.btn_radio_builder)
        tools_lay.addWidget(self.btn_local)
        tools_lay.addWidget(self.btn_stations)
        tools_lay.addWidget(self.btn_iptv)
        tools_lay.addWidget(self.btn_open_video)
        tools_lay.addStretch()
        header_lay.addLayout(tools_lay)
        lay.addWidget(self.header_box)

        # постоянная панель видео/текста - без отдельного окна
        self._lyrics_screen = LyricsScreen(self.player.position_ms, self)
        self._lyrics_screen.video_requested.connect(self._request_video)
        self._lyrics_screen.video_disabled.connect(self._disable_video)
        self._lyrics_screen.video_finished.connect(self._on_video_finished)
        self._lyrics_screen.video_failed.connect(self._on_video_failed)
        self._lyrics_screen.similar_chosen.connect(self._play_song)
        self._lyrics_screen.video_stopped.connect(self._on_video_stopped)
        self._lyrics_screen.local_video_requested.connect(
            self._open_local_video_from_screen
        )
        self._lyrics_screen.comments_requested.connect(self._on_comments_requested)
        self._lyrics_screen.stream_retry.connect(self._on_video_stream_retry)
        self._lyrics_screen.quality_changed.connect(self._on_quality_changed)
        self._lyrics_screen.text_toggled.connect(self._on_text_toggled)
        self._lyrics_screen.cmb_quality.blockSignals(True)
        index = self._lyrics_screen.cmb_quality.findText(self._video_quality)
        self._lyrics_screen.cmb_quality.setCurrentIndex(max(0, index))
        self._lyrics_screen.cmb_quality.blockSignals(False)
        self._lyrics_screen.set_text_enabled(self._text_enabled)
        saved_split = self.settings.value("video_split")
        if saved_split:
            try:
                sizes = [int(value) for value in saved_split]
                if len(sizes) == 2 and sum(sizes) > 0:
                    self._lyrics_screen.split_video.setSizes(sizes)
            except (TypeError, ValueError):
                pass
        self._lyrics_screen.split_video.splitterMoved.connect(
            self._on_video_split_moved
        )
        self._lyrics_screen.autoplay_changed.connect(self._on_autoplay_toggled)
        self._lyrics_screen.btn_autoplay.blockSignals(True)
        self._lyrics_screen.btn_autoplay.setChecked(self._autoplay)
        self._lyrics_screen.btn_autoplay.blockSignals(False)
        # видео-панель попадёт в главный сплиттер ниже (вместе со списками)

        # результаты поиска
        self.lbl_results = QLabel("Результаты поиска")
        self.lbl_results.setStyleSheet(
            "color:#cfcfd8; font-size:13px; font-weight:700;"
        )
        self.lbl_results.setContentsMargins(0, 6, 0, 2)
        self.lbl_results.setText("Результаты поиска")

        self.list_results = SongListWidget()
        self.list_results.song_clicked.connect(self._play_song)

        # === сейчас играет ===
        self.frame_now = QFrame()
        self.frame_now.setObjectName("now")
        self.frame_now.setFixedHeight(84)
        now_lay = QHBoxLayout(self.frame_now)
        now_lay.setContentsMargins(12, 10, 12, 10)
        now_lay.setSpacing(12)

        self.lbl_cover = QLabel()
        self.lbl_cover.setFixedSize(COVER_SIZE, COVER_SIZE)
        self.lbl_cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_cover.setPixmap(draw_icon("note", 28, "#666"))
        self.lbl_cover.setStyleSheet("border-radius:8px; background:#222;")
        self.lbl_cover.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lbl_cover.mousePressEvent = lambda e: self._open_current_in_browser()
        now_lay.addWidget(self.lbl_cover)

        info_lay = QVBoxLayout()
        info_lay.setSpacing(2)
        self.lbl_now_title = QLabel("Ничего не воспроизводится")
        self.lbl_now_title.setStyleSheet(
            "color:#ffffff; font-weight:600; font-size:14px;"
        )
        self.lbl_now_title.setWordWrap(True)
        self.lbl_now_artists = QLabel("Выберите трек в списке")
        self.lbl_now_artists.setStyleSheet(
            "color:rgba(255,255,255,0.85); font-size:12px;"
        )
        self.lbl_now_album = QLabel("")
        self.lbl_now_album.setStyleSheet("color:rgba(255,255,255,0.7); font-size:10px;")
        info_lay.addWidget(self.lbl_now_title)
        info_lay.addWidget(self.lbl_now_artists)
        info_lay.addWidget(self.lbl_now_album)
        info_lay.addStretch()
        now_lay.addLayout(info_lay, 1)

        # управления
        ctrl_lay = QHBoxLayout()
        ctrl_lay.setSpacing(10)
        self.btn_prev = QPushButton("⏮")
        self.btn_play = QPushButton("▶")
        self.btn_next = QPushButton("⏭")
        self.btn_like = QPushButton("♡")
        self.btn_dislike = QPushButton("👎")
        self.btn_dislike.setCheckable(True)
        self.btn_dislike.setToolTip("Дизлайк: не рекомендовать этот трек")
        for _button, _kind, _diameter in (
            (self.btn_prev, "prev", 38),
            (self.btn_play, "play", 54),
            (self.btn_next, "next", 38),
            (self.btn_like, "heart", 36),
            (self.btn_dislike, "thumb_down", 36),
        ):
            _button.setText("")
            icon_size = 26 if _diameter >= 50 else 18
            icon_color = "#111111" if _button is self.btn_play else "#ffffff"
            set_button_icon(_button, _kind, icon_size, icon_color)
            if _diameter >= 50:
                style_round_button(
                    _button,
                    _diameter,
                    background="#ffffff",
                    hover="#e6e6e6",
                )
            else:
                style_round_button(_button, _diameter)
        set_button_icon(self.btn_play, "play", 26, "#111111")
        self.btn_shuffle = QPushButton()
        self.btn_shuffle.setCheckable(True)
        self.btn_shuffle.setToolTip("Перемешать")
        self.btn_shuffle.toggled.connect(self._toggle_shuffle)
        style_round_button(self.btn_shuffle, 30)
        set_button_icon(self.btn_shuffle, "shuffle", 14)
        self.btn_repeat = QPushButton()
        self.btn_repeat.setCheckable(True)
        self.btn_repeat.setToolTip("Повтор: выкл / список / один трек")
        self.btn_repeat.clicked.connect(self._cycle_repeat)
        style_round_button(self.btn_repeat, 30)
        set_button_icon(self.btn_repeat, "repeat", 14)
        for _button, _tip in (
            (self.btn_prev, "Предыдущий трек"),
            (self.btn_play, "Играть / пауза"),
            (self.btn_next, "Следующий трек"),
            (self.btn_like, "Нравится"),
        ):
            _button.setToolTip(_tip)
        self.btn_prev.clicked.connect(self._prev)
        self.btn_play.clicked.connect(self._toggle_play)
        self.btn_next.clicked.connect(self._next)
        self.btn_like.clicked.connect(self._toggle_like)
        self.btn_dislike.clicked.connect(self._toggle_dislike)
        self.btn_dislike.setStyleSheet(
            """
            QPushButton { background: rgba(255,255,255,0.08); border:none;
                          border-radius: 18px; }
            QPushButton:hover { background: rgba(255,255,255,0.20); }
            QPushButton:checked { background:#2f3542; }
        """
        )
        self.btn_radio = QPushButton("📻")
        self.btn_radio.setCheckable(True)
        self.btn_radio.setFixedSize(34, 34)
        self.btn_radio.setToolTip("Радио: после трека автоматически играть похожий")
        self.btn_radio.setStyleSheet(
            """
            QPushButton { color:#fff; font-size:16px; border-radius:17px;
                          background:rgba(255,255,255,0.10); }
            QPushButton:hover { background:rgba(255,255,255,0.25); }
            QPushButton:checked { background:#ff2d55; }
        """
        )
        self.btn_radio.toggled.connect(self._toggle_radio)
        self.btn_lyrics = QPushButton("🎤")
        self.btn_lyrics.setFixedSize(34, 34)
        self.btn_lyrics.setToolTip("Экран с обложкой и текстом песни")
        self.btn_lyrics.setStyleSheet(
            """
            QPushButton { color:#fff; font-size:16px; border-radius:17px;
                          background:rgba(255,255,255,0.10); }
            QPushButton:hover { background:rgba(255,255,255,0.25); }
        """
        )
        self.btn_lyrics.clicked.connect(self._open_lyrics_screen)
        self.btn_video_main = QPushButton("🎬")
        self.btn_video_main.setFixedSize(34, 34)
        self.btn_video_main.setToolTip("Открыть видео текущего трека")
        self.btn_video_main.setStyleSheet(
            """
            QPushButton { color:#fff; font-size:16px; border-radius:17px;
                          background:rgba(255,255,255,0.10); }
            QPushButton:hover { background:rgba(255,255,255,0.25); }
        """
        )
        self.btn_video_main.clicked.connect(self._open_video_from_main)
        self.btn_save = QPushButton("💾")
        self.btn_save.setFixedSize(34, 34)
        self.btn_save.setToolTip("Сохранить трек или видео на диск")
        self.btn_save.setStyleSheet(
            """
            QPushButton { color:#fff; font-size:16px; border-radius:17px;
                          background:rgba(255,255,255,0.10); }
            QPushButton:hover { background:rgba(255,255,255,0.25); }
        """
        )
        self.btn_save.clicked.connect(self._save_current_media)
        for _button, _kind in (
            (self.btn_radio, "radio"),
            (self.btn_lyrics, "mic"),
            (self.btn_video_main, "film"),
            (self.btn_save, "save"),
        ):
            _button.setText("")
            set_button_icon(_button, _kind, 16)
            style_round_button(_button, 34)
        ctrl_lay.addWidget(self.btn_save)
        ctrl_lay.addWidget(self.btn_shuffle)
        ctrl_lay.addWidget(self.btn_prev)
        ctrl_lay.addWidget(self.btn_play)
        ctrl_lay.addWidget(self.btn_next)
        ctrl_lay.addWidget(self.btn_repeat)
        ctrl_lay.addWidget(self.btn_radio)
        ctrl_lay.addWidget(self.btn_lyrics)
        ctrl_lay.addWidget(self.btn_video_main)
        ctrl_lay.addStretch()
        ctrl_lay.addWidget(self.btn_like)
        ctrl_lay.addWidget(self.btn_dislike)
        # громкость: иконка + ползунок вместо текста «Громкость: 70%»
        self._volume_save_timer = QTimer(self)
        self._volume_save_timer.setSingleShot(True)
        self._volume_save_timer.setInterval(600)
        self._volume_save_timer.timeout.connect(
            lambda: self.settings.setValue("volume", self._volume)
        )
        self.btn_main_mute = QPushButton()
        set_button_icon(self.btn_main_mute, "volume", 14)
        style_round_button(self.btn_main_mute, 26)
        self.btn_main_mute.setToolTip("Без звука")
        self.btn_main_mute.clicked.connect(self._toggle_main_mute)
        self.slider_main_vol = QSlider(Qt.Orientation.Horizontal)
        self.slider_main_vol.setRange(0, 100)
        self.slider_main_vol.setValue(self._volume)
        self.slider_main_vol.setFixedWidth(70)
        self.slider_main_vol.setToolTip("Громкость")
        self.slider_main_vol.valueChanged.connect(self._set_main_volume)
        ctrl_lay.addWidget(self.btn_main_mute)
        ctrl_lay.addWidget(self.slider_main_vol)
        now_lay.addLayout(ctrl_lay)

        self.lbl_status = QLabel("")
        self.lbl_status.setStyleSheet("color:#a6a6b3; font-size:11px;")
        now_lay.addWidget(self.lbl_status, 0, Qt.AlignmentFlag.AlignBottom)
        self.btn_undo = QPushButton("Отменить")
        self.btn_undo.setFixedHeight(22)
        self.btn_undo.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.10); color:#e8e8ef;"
            " border:none; border-radius:11px; font-size:11px; padding: 0 10px; }"
            "QPushButton:hover { background: rgba(244,63,94,0.30); }"
        )
        self.btn_undo.clicked.connect(self._run_undo)
        self.btn_undo.hide()
        now_lay.addWidget(self.btn_undo, 0, Qt.AlignmentFlag.AlignBottom)

        # === похожие треки ===
        self.lbl_similar = QLabel("Похожие треки")
        self.lbl_similar.setStyleSheet(
            "color:#cfcfd8; font-size:13px; font-weight:700;"
        )

        self.list_similar = SongListWidget()
        self.list_similar.song_clicked.connect(self._play_song)

        # нижняя область (списки + сейчас играет) в одном сплиттере с видео:
        # границы тянутся мышкой, пропорции сохраняются
        self.lower_panel = QWidget()
        lower_lay = QVBoxLayout(self.lower_panel)
        lower_lay.setContentsMargins(0, 0, 0, 0)
        lower_lay.setSpacing(8)
        lower_lay.addWidget(self.lbl_results)
        # фильтр результатов по типам: Музыка / Видео / Радио / ТВ
        self.filter_bar = QWidget()
        self.filter_bar.setObjectName("filterBar")
        self.filter_bar.setStyleSheet(
            "#filterBar { border-bottom: 1px solid rgba(255,255,255,0.08); }"
        )
        filter_row = QHBoxLayout(self.filter_bar)
        filter_row.setContentsMargins(0, 0, 0, 4)
        filter_row.setSpacing(6)
        self._filter_buttons: dict[str, QPushButton] = {}
        self._filter_labels = {"": "Все", **KIND_LABELS}
        self._results_filter = ""
        self._filter_allowed = True
        for label, kind in (
            ("Все", ""),
            ("Музыка", "music"),
            ("Видео", "video"),
            ("Радио", "radio"),
            ("ТВ", "tv"),
            ("Каналы", "channel"),
        ):
            chip = QPushButton(label)
            chip.setCheckable(True)
            chip.setChecked(kind == "")
            chip.setFixedHeight(22)
            chip.setStyleSheet(
                "QPushButton { color:#a6a6b3; background:rgba(255,255,255,0.06);"
                " border:1px solid rgba(255,255,255,0.10); border-radius:11px;"
                " font-size:11px; padding: 0 10px; }"
                "QPushButton:checked { color:#fff; background:rgba(244,63,94,0.25);"
                " border-color:#f43f5e; }"
                'QPushButton[empty="true"] { color:#55555f;'
                " border-color:rgba(255,255,255,0.05); }"
            )
            chip.clicked.connect(
                lambda _checked=False, k=kind: self._set_results_filter(k)
            )
            self._filter_buttons[kind] = chip
            filter_row.addWidget(chip)
        self.btn_dub_only = QPushButton("Только с русской озвучкой")
        self.btn_dub_only.setCheckable(True)
        self.btn_dub_only.setFixedHeight(22)
        self.btn_dub_only.setStyleSheet(
            "QPushButton { color:#a6a6b3; background:rgba(255,255,255,0.06);"
            " border:1px solid rgba(255,255,255,0.10); border-radius:11px;"
            " font-size:11px; padding: 0 10px; }"
            "QPushButton:checked { color:#fff; background:rgba(244,63,94,0.25);"
            " border-color:#f43f5e; }"
        )
        self.btn_dub_only.clicked.connect(
            lambda _checked=False: self._render_local_video_list()
        )
        self.btn_dub_only.setVisible(False)
        filter_row.addWidget(self.btn_dub_only)
        filter_row.addStretch()
        self.cmb_sort = QComboBox()
        for label, key in (
            ("Сортировка", ""),
            ("А-Я", "title"),
            ("Артист", "artist"),
            ("Длительность", "duration"),
        ):
            self.cmb_sort.addItem(label, key)
        self.cmb_sort.setFixedHeight(22)
        self.cmb_sort.setFixedWidth(112)
        self.cmb_sort.setStyleSheet(
            "QComboBox { color:#a6a6b3; background:rgba(255,255,255,0.06);"
            " border:1px solid rgba(255,255,255,0.10); border-radius:11px;"
            " font-size:11px; padding: 0 8px; }"
            "QComboBox QAbstractItemView { color:#f4f4f7; background:#23232b; }"
        )
        self.cmb_sort.currentIndexChanged.connect(
            lambda _index: self.list_results.set_sort(self.cmb_sort.currentData())
        )
        filter_row.addWidget(self.cmb_sort)
        lower_lay.addWidget(self.filter_bar)
        lower_lay.addWidget(self.list_results, 3)
        self.list_results.show_all_requested.connect(
            lambda: self._set_results_filter("")
        )
        self.list_results.content_changed.connect(self._update_filter_counts)
        self._update_filter_counts()
        # панель плеера добавим внизу окна (над навигацией), см. ниже
        lower_lay.addSpacing(16)
        lower_lay.addWidget(self._section_line())
        lower_lay.addWidget(self.lbl_similar)
        lower_lay.addWidget(self.list_similar, 2)

        self.main_split = QSplitter(Qt.Orientation.Vertical)
        self.main_split.setChildrenCollapsible(False)
        self.main_split.setHandleWidth(4)
        self.main_split.setStyleSheet(
            "QSplitter::handle { background: rgba(255,255,255,0.06); }"
            "QSplitter::handle:hover { background: rgba(244,63,94,0.55); }"
        )
        self.main_split.addWidget(self._lyrics_screen)
        self.main_split.addWidget(self.lower_panel)
        self.main_split.setStretchFactor(0, 3)
        self.main_split.setStretchFactor(1, 1)
        lay.addWidget(self.main_split, 3)

        # === библиотека: понравившиеся, дизлайки, история, replay ===
        self.library_panel = QWidget()
        lib_lay = QVBoxLayout(self.library_panel)
        lib_lay.setContentsMargins(0, 4, 0, 0)
        lib_lay.setSpacing(8)
        lib_head = QLabel("Библиотека")
        lib_head.setStyleSheet("color:#fff; font-size:18px; font-weight:800;")
        lib_lay.addWidget(lib_head)
        tiles = QGridLayout()
        tiles.setSpacing(8)
        tile_defs = (
            ("Любимые", "heart_filled", "#ff2d55", "liked"),
            ("Аудиокниги", "book", "#f59e0b", "books"),
            ("Подписки", "bell", "#a78bfa", "subs"),
            ("Загруженные", "download", "#38bdf8", "downloaded"),
            ("История", "clock", "#22d3ee", "history"),
            ("Replay", "repeat", "#7cfc5a", "replay"),
            ("Волна Rutube", "play", "#f97316", "rutube_wave"),
        )
        self._library_tiles: dict[str, QToolButton] = {}
        for index, (text, kind, color, category) in enumerate(tile_defs):
            button = QToolButton()
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            button.setText(text)
            button.setFixedHeight(46)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            set_button_icon(button, kind, 14, color)
            button.setStyleSheet(
                "QToolButton { background: rgba(255,255,255,0.05);"
                " color:#f4f4f7; border:1px solid rgba(255,255,255,0.08);"
                " border-radius:10px; font-weight:600; font-size:9px;"
                " padding: 2px; }"
                "QToolButton:hover { background: rgba(244,63,94,0.14);"
                " border-color: #f43f5e; }"
            )
            button.clicked.connect(
                lambda _checked=False, cat=category: self._show_library(cat)
            )
            self._library_tiles[category] = button
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            tiles.setColumnStretch(index, 1)
            tiles.addWidget(button, 0, index)
        lib_lay.addLayout(tiles)

        self.books_panel = QWidget()
        books_grid = QGridLayout(self.books_panel)
        books_grid.setSpacing(8)
        self.btn_ak_continue = QPushButton("")
        self.btn_ak_continue.clicked.connect(self._ak_continue_play)
        self.btn_ak_continue.setVisible(False)
        books_grid.addWidget(self.btn_ak_continue, 0, 0, 1, 3)
        for idx, (sec_title, sec_url) in enumerate(AK_SECTIONS):
            btn = QToolButton()
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            btn.setText(sec_title)
            btn.setFixedHeight(46)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            set_button_icon(btn, "book", 14, "#f59e0b")
            btn.setStyleSheet(
                "QToolButton { background: rgba(255,255,255,0.05);"
                " color:#f4f4f7; border:1px solid rgba(255,255,255,0.08);"
                " border-radius:10px; font-weight:600; font-size:9px;"
                " padding: 2px; }"
                "QToolButton:hover { background: rgba(244,63,94,0.14);"
                " border-color: #f43f5e; }"
            )
            btn.clicked.connect(
                lambda _checked=False, t=sec_title, u=sec_url: self._open_ak_category(
                    t, u
                )
            )
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            books_grid.addWidget(btn, idx // 3 + 1, idx % 3)
        ak_search_box = QWidget()
        ak_search_lay = QHBoxLayout(ak_search_box)
        ak_search_lay.setContentsMargins(0, 0, 0, 0)
        ak_search_lay.setSpacing(6)
        self.ed_ak_search = QLineEdit()
        self.ed_ak_search.setPlaceholderText("Поиск по автору или названию…")
        self.ed_ak_search.setFixedHeight(46)
        self.ed_ak_search.setStyleSheet(
            "QLineEdit { background: rgba(255,255,255,0.05);"
            " color:#f4f4f7; border:1px solid rgba(255,255,255,0.08);"
            " border-radius:10px; font-weight:600; font-size:12px;"
            " padding: 2px 10px; }"
        )
        self.ed_ak_search.returnPressed.connect(self._ak_search_submit)
        ak_search_lay.addWidget(self.ed_ak_search, 1)
        ak_search_btn = QPushButton("Найти")
        ak_search_btn.setFixedHeight(46)
        ak_search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ak_search_btn.setStyleSheet(
            "QPushButton { background: rgba(245,158,11,0.18);"
            " color:#f4f4f7; border:1px solid rgba(245,158,11,0.35);"
            " border-radius:10px; font-weight:600; font-size:12px; }"
            "QPushButton:hover { background: rgba(245,158,11,0.30); }"
        )
        ak_search_btn.clicked.connect(self._ak_search_submit)
        ak_search_lay.addWidget(ak_search_btn)
        books_grid.addWidget(
            ak_search_box, len(AK_SECTIONS) // 3 + 1, len(AK_SECTIONS) % 3
        )
        self.books_panel.setVisible(False)
        lib_lay.addWidget(self.books_panel)
        self.btn_ak_back = QPushButton("← Разделы аудиокниг")
        self.btn_ak_back.clicked.connect(self._ak_back)
        self.btn_ak_back.setVisible(False)
        lib_lay.addWidget(self.btn_ak_back)

        lib_lay.addSpacing(8)
        self.lbl_lib_title = QLabel("")
        self.lbl_lib_title.setStyleSheet(
            "color:#cfcfd8; font-size:13px; font-weight:700;"
        )
        lib_lay.addWidget(self.lbl_lib_title)
        self.lib_list = SongListWidget()
        self.lib_list.song_clicked.connect(self._play_song)
        self.lib_list.setMinimumHeight(320)
        lib_lay.addWidget(self.lib_list, 1)

        # радио и сервисы: крупные плитки, удобно нажимать
        section_style = "color:#cfcfd8; font-size:13px; font-weight:700;"
        self.quick_scroll = QScrollArea()
        self.quick_scroll.setWidgetResizable(True)
        self.quick_scroll.setFixedHeight(150)
        self.quick_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.quick_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
        )
        quick_inner = QWidget()
        quick_inner.setStyleSheet("background: transparent;")
        quick_grid = QGridLayout(quick_inner)
        quick_grid.setContentsMargins(0, 0, 6, 0)
        quick_grid.setSpacing(6)
        quick_row = 0
        stations_head = QLabel("Радио одним кликом")
        stations_head.setStyleSheet(section_style)
        quick_grid.addWidget(stations_head, quick_row, 0, 1, 2)
        quick_row += 1
        for index, (name, url) in enumerate(QUICK_STATIONS):
            button = self._make_tile(name, "radio", url)
            button.setMinimumHeight(56)
            set_button_icon(button, "radio", 34)
            button.clicked.connect(
                lambda _=False, n=name, u=url: self._play_quick_station(n, u)
            )
            logo = STATION_LOGOS.get(name)
            if logo:
                self._request_station_logo(button, logo)
            quick_grid.addWidget(button, quick_row + index // 2, index % 2)
        quick_row += (len(QUICK_STATIONS) + 1) // 2
        services_head = QLabel("Сервисы: откройте и скопируйте ссылку")
        services_head.setStyleSheet(section_style)
        quick_grid.addWidget(services_head, quick_row, 0, 1, 2)
        quick_row += 1
        for index, (name, url, hint) in enumerate(SERVICES):
            button = self._make_tile(name, SERVICE_ICONS.get(name, "note"), hint)
            button.clicked.connect(lambda _=False, u=url: self._open_service(u))
            quick_grid.addWidget(button, quick_row + index // 2, index % 2)
        quick_grid.setRowStretch(quick_row + (len(SERVICES) + 1) // 2, 1)
        self.quick_scroll.setWidget(quick_inner)
        lib_lay.addWidget(self.quick_scroll)
        self.library_scroll = QScrollArea()
        self.library_scroll.setWidgetResizable(True)
        self.library_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.library_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.library_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
        )
        self.library_scroll.setWidget(self.library_panel)
        self.library_scroll.hide()
        lower_lay.addWidget(self.library_scroll)

        # === главная: рекомендации и чарты YouTube Music ===
        self.home_panel = QWidget()
        home_lay = QVBoxLayout(self.home_panel)
        home_lay.setContentsMargins(0, 0, 6, 6)
        home_lay.setSpacing(8)
        home_head = QHBoxLayout()
        home_title = QLabel("Главная")
        home_title.setStyleSheet("color:#fff; font-size:18px; font-weight:800;")
        self.btn_home_refresh = QPushButton()
        self.btn_home_refresh.setToolTip("Обновить рекомендации YouTube Music")
        set_button_icon(self.btn_home_refresh, "repeat", 14)
        style_round_button(self.btn_home_refresh, 28)
        self.btn_home_refresh.clicked.connect(lambda: self._load_home_feed(True))
        home_head.addWidget(home_title)
        home_head.addStretch()
        home_head.addWidget(self.btn_home_refresh)
        home_lay.addLayout(home_head)

        self.wave_box = QFrame()
        self.wave_box.setObjectName("waveBox")
        self.wave_box.setStyleSheet(
            "#waveBox { background: rgba(255,255,255,0.04);"
            " border: 1px solid rgba(255,255,255,0.07); border-radius: 14px; }"
        )
        wave_lay = QVBoxLayout(self.wave_box)
        wave_lay.setContentsMargins(10, 10, 10, 10)
        wave_lay.setSpacing(8)
        wave_row = QHBoxLayout()
        wave_row.setContentsMargins(0, 0, 0, 0)
        mood_title = QLabel("Моя волна")
        mood_title.setStyleSheet("color:#fff; font-size:13px; font-weight:700;")
        wave_row.addWidget(mood_title)
        wave_row.addStretch(1)
        self.btn_wave = QPushButton(" Моя волна")
        set_button_icon(self.btn_wave, "play", 18, "#ffffff")
        self.btn_wave.setFixedSize(44, 44)
        self.btn_wave.setText("")
        self.btn_wave.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_wave.setToolTip("Моя волна — бесконечный поток по вашим вкусам")
        self.btn_wave.setStyleSheet(
            "QPushButton { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,"
            " stop:0 #f43f5e, stop:1 #7c3aed); color:#fff; border:none;"
            " border-radius:22px; font-weight:700; font-size:12px; }"
            "QPushButton:hover { background:#fb5873; }"
        )
        self.btn_wave.clicked.connect(lambda: self._start_wave())
        wave_row.addWidget(self.btn_wave)
        wave_lay.addLayout(wave_row)

        # настроение и новизна волны
        mood_row = QHBoxLayout()
        mood_row.setSpacing(6)
        self._mood_buttons: dict = {}
        for label, tag in WAVE_MOODS:
            chip = QPushButton(label)
            chip.setCheckable(True)
            chip.setChecked(tag in self._wave_mood)
            chip.setFixedHeight(24)
            chip.setStyleSheet(
                "QPushButton { color:#a6a6b3; background:rgba(255,255,255,0.06);"
                " border:1px solid rgba(255,255,255,0.10); border-radius:12px;"
                " font-size:11px; padding: 0 10px; }"
                "QPushButton:checked { color:#fff; background:rgba(244,63,94,0.25);"
                " border-color:#f43f5e; }"
            )
            chip.toggled.connect(lambda on, t=tag: self._toggle_wave_mood(t, on))
            self._mood_buttons[tag] = chip
            mood_row.addWidget(chip)
        mood_row.addStretch()
        self.slider_novelty = QSlider(Qt.Orientation.Horizontal)
        self.slider_novelty.setRange(0, 100)
        self.slider_novelty.setValue(int(self._wave_novelty * 100))
        self.slider_novelty.setFixedWidth(80)
        self.slider_novelty.setToolTip("Новизна: правее — больше новых треков")
        self.slider_novelty.valueChanged.connect(self._on_novelty_changed)
        mood_row.addWidget(self.slider_novelty)
        wave_lay.addLayout(mood_row)
        home_lay.addWidget(self.wave_box)

        # список подборок: компактная кнопка-меню над списком
        picks_row = QHBoxLayout()
        picks_row.setContentsMargins(0, 0, 0, 0)
        picks_row.addWidget(QLabel("Подборки"))
        self.btn_home_picks = QPushButton("Выбрать подборку ▾")
        self.btn_home_picks.setFixedHeight(26)
        self.btn_home_picks.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_home_picks.setToolTip("Подборки YouTube, Rutube и SoundCloud")
        self.btn_home_picks.setStyleSheet(
            "QPushButton { color:#f4f4f7; background:rgba(255,255,255,0.07);"
            " border:1px solid rgba(255,255,255,0.12); border-radius:13px;"
            " font-size:11px; font-weight:600; padding: 0 12px; }"
            "QPushButton:hover { background:rgba(255,255,255,0.14); }"
        )
        self.btn_home_picks.clicked.connect(self._show_home_picks_menu)
        picks_row.addWidget(self.btn_home_picks)
        picks_row.addStretch()
        home_lay.addLayout(picks_row)

        # топ-треки: список ниже волны, без линии-разделителя
        self.lbl_home_top = QLabel("Топ треки")
        self.lbl_home_top.setStyleSheet(
            "color:#cfcfd8; font-size:13px; font-weight:700;"
        )
        home_lay.addWidget(self.lbl_home_top)
        self.home_list = SongListWidget()
        self.home_list.song_clicked.connect(self._play_song)
        self.home_list.setMinimumHeight(400)
        home_lay.addWidget(self.home_list, 1)
        # Главная прокручивается: блоки больше не наезжают друг на друга
        self.home_scroll = QScrollArea()
        self.home_scroll.setWidgetResizable(True)
        self.home_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.home_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.home_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
        )
        self.home_scroll.setWidget(self.home_panel)
        self.home_scroll.hide()
        lower_lay.addWidget(self.home_scroll)

        # нижняя навигация как в Spotify
        self.nav_bar = QWidget()
        nav_lay = QHBoxLayout(self.nav_bar)
        nav_lay.setContentsMargins(0, 2, 0, 2)
        nav_lay.setSpacing(4)
        self.btn_nav_home = QPushButton(" Главная")
        self.btn_nav_search = QPushButton(" Поиск")
        self.btn_nav_library = QPushButton(" Библиотека")
        for button, kind in (
            (self.btn_nav_home, "home"),
            (self.btn_nav_search, "search"),
            (self.btn_nav_library, "library"),
        ):
            button.setCheckable(True)
            button.setFixedHeight(34)
            set_button_icon(button, kind, 15)
            button.setStyleSheet(
                """
                QPushButton { color:#999; background:transparent; border:none;
                              font-size:12px; border-radius:17px; }
                QPushButton:hover { color:#fff; background:rgba(255,255,255,0.08); }
                QPushButton:checked { color:#fff; background:rgba(255,45,85,0.22); }
                """
            )
            nav_lay.addWidget(button, 1)
        self.btn_nav_home.clicked.connect(lambda: self._set_view("home"))
        self.btn_nav_search.clicked.connect(lambda: self._set_view("search"))
        self.btn_nav_library.clicked.connect(lambda: self._set_view("library"))
        self.btn_nav_search.setChecked(True)
        lay.addWidget(self.frame_now)  # плеер закреплён над навигацией
        lay.addWidget(self.nav_bar)

        # компактный режим - иконка в шапке, а не внизу
        self.btn_compact = QPushButton()
        self.btn_compact.setFixedSize(28, 28)
        self.btn_compact.setToolTip("Компактный режим")
        self.btn_compact.setStyleSheet(
            """
            QPushButton { color:#ccc; background:rgba(255,255,255,0.08);
                          border-radius:14px; border:none; }
            QPushButton:hover { background:rgba(255,255,255,0.18); color:#fff; }
        """
        )
        set_button_icon(self.btn_compact, "compress", 13)
        self.btn_compact.clicked.connect(self._toggle_compact)
        # театральный режим: видео на весь экран, управление по наведению
        self.btn_theater = QPushButton()
        self.btn_theater.setFixedSize(28, 28)
        self.btn_theater.setToolTip("Театральный режим: экран на всё окно (T)")
        self.btn_theater.setStyleSheet(
            """
            QPushButton { color:#ccc; background:rgba(255,255,255,0.08);
                          border-radius:14px; border:none; }
            QPushButton:hover { background:rgba(255,255,255,0.18); color:#fff; }
        """
        )
        set_button_icon(self.btn_theater, "theater", 13)
        self.btn_theater.clicked.connect(self._toggle_theater)
        head.insertWidget(2, self.btn_theater)
        head.insertWidget(3, self.btn_compact)  # перед настройками

        self._compact = False
        self._theater_pending = False
        self._theater = False
        self._theater_split_sizes = None
        self._theater_screen_visible = True
        self._narrow = False
        self._wide_layout = False
        self._full_height = 700
        # мини-плеер: шапка, экран 180 и транспорт
        self._compact_height = 340

        for _song_list in (self.list_results, self.list_similar, self.lib_list):
            _song_list.action_requested.connect(self._on_row_action)

        # невидимые ручки по краям: окно растягивается мышкой, как в MPC
        self._grips: list[ResizeGrip] = []
        for edges in ("l", "r", "t", "b", "tl", "tr", "bl", "br"):
            grip = ResizeGrip(edges, self)
            grip.show()
            grip.raise_()
            self._grips.append(grip)
        self._position_grips()

    def _position_grips(self) -> None:
        thickness = 8
        corner = 18
        w, h = self.width(), self.height()
        boxes = {
            "l": (0, corner, thickness, max(1, h - 2 * corner)),
            "r": (w - thickness, corner, thickness, max(1, h - 2 * corner)),
            "t": (corner, 0, max(1, w - 2 * corner), thickness),
            "b": (corner, h - thickness, max(1, w - 2 * corner), thickness),
            "tl": (0, 0, corner, corner),
            "tr": (w - corner, 0, corner, corner),
            "bl": (0, h - corner, corner, corner),
            "br": (w - corner, h - corner, corner, corner),
        }
        for grip in getattr(self, "_grips", []):
            grip.setGeometry(*boxes[grip.edges])
            grip.raise_()

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._position_grips()
        self._apply_responsive_layout()

    def _update_main_split_visibility(self) -> None:
        """Сплиттер всегда виден: в нём и видео, и страницы разделов."""
        if hasattr(self, "main_split"):
            self.main_split.show()

    def _update_transport_buttons(self) -> None:
        """На узком окне и в компакте прячем второстепенный транспорт."""
        if not hasattr(self, "btn_save"):
            return
        show_extra = not self._compact and not self._narrow
        for _button in (
            self.btn_save,
            self.btn_shuffle,
            self.btn_repeat,
            self.btn_radio,
            self.btn_lyrics,
            self.btn_video_main,
        ):
            _button.setVisible(show_extra)
        if hasattr(self, "slider_main_vol"):
            self.slider_main_vol.setVisible(self.width() >= 560 or not self._compact)

    def _apply_responsive_layout(self) -> None:
        """Адаптив: на широком окне видео слева, списки справа.

        Меняем только ориентацию существующего сплиттера: видео-виджет
        не перепривязывается (нативное окно mpv этого не любит).
        Гистерезис 60 px, чтобы раскладка не мигала на границе.
        """
        if not hasattr(self, "main_split"):
            return
        width = self.width()
        narrow = width < 700
        if narrow != self._narrow:
            self._narrow = narrow
            self._update_transport_buttons()
        if not self._wide_layout and width >= 1100:
            self._wide_layout = True
            self.main_split.setOrientation(Qt.Orientation.Horizontal)
            self.main_split.setSizes([int(width * 0.6), int(width * 0.4)])
            log_video(f"ui wide layout on ({width}px)")
        elif self._wide_layout and width < 1040:
            self._wide_layout = False
            self.main_split.setOrientation(Qt.Orientation.Vertical)
            self.main_split.setSizes(
                [int(self.height() * 0.6), int(self.height() * 0.4)]
            )
            log_video(f"ui wide layout off ({width}px)")

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        handle = self.windowHandle()
        if handle is not None and not getattr(self, "_screen_hooked", False):
            handle.screenChanged.connect(self._on_screen_changed)
            self._screen_hooked = True

    def _on_screen_changed(self, _screen) -> None:
        # другой монитор = другой DPI: перерисовываем иконки заново
        refresh_all_icons()
        self._log_ui_metrics()

    def _splitter_pairs(self) -> list[tuple[str, QSplitter]]:
        pairs = [("main_split_ratio", self.main_split)]
        if self._lyrics_screen is not None:
            pairs.append(("video_split_ratio", self._lyrics_screen.split_video))
        return pairs

    def _restore_splitter_proportions(self) -> None:
        for key, splitter in self._splitter_pairs():
            raw = str(self.settings.value(key, "") or "")
            try:
                proportions = [float(x) for x in raw.split(",") if x.strip()]
            except ValueError:
                continue
            if proportions:
                splitter.setSizes(
                    proportions_to_sizes(proportions, max(1, splitter.height()))
                )

    def _save_layout_state(self) -> None:
        if self._compact:
            return  # в компакте пропорции не те
        for key, splitter in self._splitter_pairs():
            proportions = splitter_proportions(splitter.sizes())
            if proportions:
                self.settings.setValue(key, ",".join(f"{p:.4f}" for p in proportions))

    def _log_ui_metrics(self) -> None:
        screen = self.screen() or QApplication.primaryScreen()
        dpr = screen.devicePixelRatio() if screen is not None else 1.0
        dpi = screen.logicalDotsPerInch() if screen is not None else 0
        log_video(
            f"ui dpr={dpr} logical_dpi={dpi} window={self.width()}x{self.height()}"
        )

    def _apply_theme(self, light: bool, brand: Optional[str] = None) -> None:
        """Применяет тёмную/светлую/фирменную тему ко всему окну."""
        self._theme_light = bool(light)
        self._theme_brand = brand if brand in BRAND_THEMES else None
        app = QApplication.instance()
        if app is not None:
            apply_palette_theme(app, self._theme_light, self._theme_brand)
        self._apply_style()
        # "" вместо None: в apply_theme_to_tree None значит «бренд не задан, сохранить»
        apply_theme_to_tree(self, self._theme_light, self._theme_brand or "")
        refresh_all_icons()
        # Подписи нижней панели: светлые на тёмном фоне, тёмные в светлой теме.
        if getattr(self, "lbl_now_title", None) is not None:
            size = 12 if getattr(self, "_compact", False) else 14
            if getattr(self, "_theme_light", False):
                title_color, sub_color = "#17171c", "rgba(23,23,28,0.72)"
            else:
                title_color, sub_color = "#ffffff", "rgba(255,255,255,0.82)"
            self.lbl_now_title.setStyleSheet(
                f"color:{title_color}; font-weight:700; font-size:{size}px;"
            )
            self.lbl_now_artists.setStyleSheet(f"color:{sub_color}; font-size:12px;")
            self.lbl_now_album.setStyleSheet(f"color:{sub_color}; font-size:10px;")

    def _cycle_theme(self) -> None:
        """Ctrl+Shift+T: следующая тема по кругу (выбор сохраняется)."""
        order = (
            "auto",
            "content",
            "dark",
            "youtube",
            "rutube",
            "soundcloud",
            "light",
        )
        current = getattr(self, "_theme_mode", "auto")
        try:
            nxt = order[(order.index(current) + 1) % len(order)]
        except ValueError:
            nxt = "dark"
        self._set_theme_mode(nxt)

    def _check_theme_auto(self) -> None:
        """Раз в минуту: авто-тема по часу + дорисовка новых виджетов."""
        desired = resolve_theme(getattr(self, "_theme_mode", "auto"))
        if desired != getattr(self, "_theme_light", False):
            self._apply_theme(desired)
            self.lbl_status.setText("Светлая тема" if desired else "Тёмная тема")
        else:
            apply_theme_to_tree(self, self._theme_light)

    def _set_theme_mode(self, mode: str) -> None:
        self._theme_mode = mode
        self.settings.setValue("theme_mode", mode)
        self._apply_theme(resolve_theme(mode), mode if mode in BRAND_THEMES else None)
        labels = {
            "auto": "Авто (07–19 светлая)",
            "content": "Авто по контенту",
            "dark": "Тёмная",
            "light": "Светлая",
            "youtube": "YouTube",
            "rutube": "Rutube",
            "soundcloud": "SoundCloud",
        }
        self.lbl_status.setText(f"Тема: {labels.get(mode, mode)}")
        if mode == "content":
            self._apply_content_theme()

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow { background:#0f0f11; }
            #root { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
                        stop:0 #0f0f11, stop:1 #1a1a1e);
                    border-radius: 16px; border: 1px solid rgba(255,255,255,0.08); }
            #now { background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                         stop:0 #2d2d38, stop:1 #1a1a20);
                   border-radius: 14px;
                   border: 1px solid #3a3a47; }

            /* тонкие тёмные скроллбары вместо светлых системных */
            QScrollBar:vertical { background: transparent; width: 6px; margin: 3px; }
            QScrollBar::handle:vertical { background: rgba(255,255,255,0.10);
                                         border-radius: 2px; min-height: 36px; }
            QScrollBar::handle:vertical:hover { background: rgba(255,255,255,0.24); }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
                background: transparent; }
            QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
            QScrollBar::handle:horizontal { background: rgba(255,255,255,0.16);
                                           border-radius: 3px; min-width: 32px; }
            QScrollBar::handle:horizontal:hover { background: rgba(255,255,255,0.30); }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
            QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
                background: transparent; }

            QMenu { background:#23232b; color:#f4f4f7; border:1px solid #3a3a47;
                    border-radius:10px; padding:6px; }
            QMenu::item { padding:7px 18px; border-radius:6px; }
            QMenu::item:selected { background: rgba(244,63,94,0.24); color:#ffffff; }
            QMenu::item:disabled { color:#70707d; }
            QMenu::separator { height:1px; background:#3a3a47; margin:6px 8px; }
            QComboBox QAbstractItemView { color:#f4f4f7; background:#23232b;
                    border:1px solid #3a3a47; outline:0; }
            QToolTip { background:#2d2d38; color:#f4f4f7; border:1px solid #2e2e39;
                       padding:4px 8px; }

            /* общий тёмный вид для виджетов без своего стиля */
            QLineEdit { background:#1a1a20; color:#f4f4f7;
                        border:1px solid #2e2e39; border-radius:16px;
                        padding: 4px 12px;
                        selection-background-color:#f43f5e; }
            QLineEdit:focus { border-color:#f43f5e; }
            QPushButton { background:#23232b; color:#f4f4f7;
                          border:1px solid #2e2e39; border-radius:16px;
                          padding: 5px 14px; }
            QPushButton:hover { background:#2d2d38; }
            QPushButton:disabled { color:#70707d; }
            QDialog { background:#121216; }
        """
        )

    # ----- трей и показ окна -----
    def _make_icon(self) -> QIcon:
        pm = QPixmap(64, 64)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("#ff2d55"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(2, 2, 60, 60)
        p.setPen(QColor("#ffffff"))
        f = p.font()
        f.setPointSize(30)
        f.setBold(True)
        p.setFont(f)
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "♪")
        p.end()
        return QIcon(pm)

    def _build_tray(self) -> None:
        self.setWindowIcon(self._make_icon())
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        app = QApplication.instance()
        if app is not None:
            app.setQuitOnLastWindowClosed(False)
        tray = QSystemTrayIcon(self._make_icon(), self)
        tray.setToolTip(APP_TITLE)
        menu = QMenu()
        act_toggle = menu.addAction("Скрыть / показать")
        act_toggle.triggered.connect(self._toggle_visibility)
        act_play = menu.addAction("Играть / пауза")
        act_play.triggered.connect(self._toggle_play)
        act_next = menu.addAction("Следующий трек")
        act_next.triggered.connect(self._next)
        menu.addSeparator()
        act_quit = menu.addAction("Выход")
        act_quit.triggered.connect(self._quit_app)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray
        self._tray_hint_shown = False

    def _on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._toggle_visibility()

    def _toggle_visibility(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.show_and_raise()

    def _hide_to_tray(self) -> None:
        """Скрывает окно, не останавливая музыку."""
        if self._tray is None:
            # без трея прятать некуда — сворачиваем в панель задач
            self.showMinimized()
            return
        self.hide()
        if not getattr(self, "_tray_hint_shown", False):
            self._tray.showMessage(
                APP_TITLE,
                "Окно скрыто, музыка играет. Иконка ♪ в трее вернёт виджет.",
            )
            self._tray_hint_shown = True

    def show_and_raise(self) -> None:
        self._place_on_screen()
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _place_on_screen(self) -> None:
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        # если окно уже целиком на экране — не двигаем
        if avail.contains(self.frameGeometry()):
            return
        x = avail.right() - self.width() - 24
        y = avail.bottom() - self.height() - 24
        self.move(max(avail.left(), x), max(avail.top(), y))

    def _quit_app(self) -> None:
        self._force_quit = True
        self.close()
        QApplication.quit()

    # ----- зависимости / проверка -----
    def _check_dependencies(self) -> None:
        missing = []
        if not _HAS_YTMUSIC:
            missing.append("ytmusicapi")
        if not _HAS_YTDLP:
            missing.append("yt-dlp")
        if not _HAS_PYGAME:
            missing.append("pygame")
        if missing:
            self.lbl_status.setText(
                "Установите: pip install " + " ".join(missing) + "  (аудио ограничено)"
            )
            self.lbl_status.setStyleSheet("color:#f66; font-size:11px;")
            QMessageBox.information(
                self,
                "Зависимости",
                "Для полной работы установите:\n  uv add " + " ".join(missing) + "\n\n"
                "Без ytmusicapi поиск и похожие треки недоступны.\n"
                "Без yt-dlp/pygame аудиопоток не Plays (откроется в браузере).",
            )
        elif _HAS_YTMUSIC and not self.service.available():
            # ytmusicapi установлен, но не инициализировался (например, в .exe
            # не попали файлы переводов locales/*/LC_MESSAGES/base.mo)
            self.lbl_status.setText(
                "ytmusicapi не инициализировался: " + (self.service.init_error or "?")
            )
            self.lbl_status.setStyleSheet("color:#f66; font-size:11px;")
        elif not _find_ffmpeg():
            self.lbl_status.setText("ffmpeg не найден — звук откроется в браузере")
            self.lbl_status.setStyleSheet("color:#f66; font-size:11px;")

    # ----- история прослушивания -----
    # ----- история прослушиваний / статистика -----
    def _load_play_history(self) -> list[Song]:
        raw = self.settings.value("play_history", "")
        if not raw:
            return []
        try:
            items = json.loads(raw)
        except (TypeError, ValueError):
            return []
        history: list[Song] = []
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                song = Song.from_dict(item)
                if song.video_id:
                    history.append(song)
        return history[:PLAY_HISTORY_LIMIT]

    def _save_play_history(self) -> None:
        self.settings.setValue(
            "play_history",
            json.dumps([s.to_dict() for s in self._play_history], ensure_ascii=False),
        )

    def _load_liked_songs(self) -> list[Song]:
        raw = self.settings.value("liked_songs", "")
        if not raw:
            return []
        try:
            items = json.loads(raw)
        except (TypeError, ValueError):
            return []
        liked: list[Song] = []
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                song = Song.from_dict(item)
                if song.video_id:
                    song.liked = True
                    liked.append(song)
        return liked

    def _save_liked_songs(self) -> None:
        self.settings.setValue(
            "liked_songs",
            json.dumps([s.to_dict() for s in self._liked_songs], ensure_ascii=False),
        )

    def _liked_ids(self) -> set[str]:
        return {s.video_id for s in self._liked_songs}

    def _load_disliked_songs(self) -> list[Song]:
        raw = self.settings.value("disliked_songs", "")
        if not raw:
            return []
        try:
            items = json.loads(raw)
        except (TypeError, ValueError):
            return []
        disliked: list[Song] = []
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                song = Song.from_dict(item)
                if song.video_id:
                    song.disliked = True
                    disliked.append(song)
        return disliked

    def _save_disliked_songs(self) -> None:
        self.settings.setValue(
            "disliked_songs",
            json.dumps([s.to_dict() for s in self._disliked_songs], ensure_ascii=False),
        )

    def _disliked_ids(self) -> set[str]:
        return {s.video_id for s in self._disliked_songs}

    def _blocked_artists(self) -> list[str]:
        """Заблокированные авторы из настроек (fail-open: пустой список при сбое)."""
        try:
            return parse_blocked_artists(
                str(self.settings.value("blocked_artists", "") or "")
            )
        except Exception:
            return []

    def _save_blocked_artists(self, blocked: list[str]) -> None:
        self.settings.setValue(
            "blocked_artists", json.dumps(list(blocked or []), ensure_ascii=False)
        )

    def _artist_blocked(self, song) -> bool:
        return song_artist_blocked(song, self._blocked_artists())

    def _filter_recommendations(self, songs) -> list:
        """Дизлайки + заблокированные авторы — для ленты, радио, волны, похожих."""
        return filter_blocked_artists(
            filter_disliked(list(songs or []), self._disliked_ids()),
            self._blocked_artists(),
        )

    def _toggle_blocked_artist(self, name: str) -> bool:
        """Блокирует/разблокировывает автора; возвращает новое состояние."""
        updated, added = toggle_blocked_artist(self._blocked_artists(), name)
        self._save_blocked_artists(updated)
        # очередь радио могли собрать до блокировки — вычищаем заблокированное
        if added and getattr(self, "_radio_queue", None):
            self._radio_queue = filter_blocked_artists(self._radio_queue, updated)
        log_video(f"blocked artist toggle: {name} -> {added}")
        return added

    def _recover_favorites_if_empty(self) -> None:
        """Ключ liked_songs уже пропадал из реестра без следа: если оба
        списка пусты, пересобираем их из журнала событий и сохраняем."""
        if self._liked_songs or self._disliked_songs:
            return
        try:
            liked, disliked = _liked_from_events_db(_app_data_dir() / "events.db")
        except Exception:
            return
        if not liked and not disliked:
            return
        if liked:
            self._liked_songs = liked
            self._save_liked_songs()
        if disliked:
            self._disliked_songs = disliked
            self._save_disliked_songs()
        log_video(
            f"favorites recovered from events.db: "
            f"liked={len(liked)} disliked={len(disliked)}"
        )

    def _load_play_stats(self) -> dict:
        raw = self.settings.value("play_stats", "")
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_play_stats(self) -> None:
        self.settings.setValue(
            "play_stats", json.dumps(self._play_stats, ensure_ascii=False)
        )

    def _load_radio_seeds(self) -> list[RadioSeed]:
        raw = self.settings.value("radio_seeds", "")
        if not raw:
            return []
        try:
            items = json.loads(raw)
        except (TypeError, ValueError):
            return []
        seeds: list[RadioSeed] = []
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                seed = RadioSeed.from_dict(item)
                if seed.seed_id and seed.kind:
                    seeds.append(seed)
        return seeds

    def _save_radio_seeds(self) -> None:
        self.settings.setValue(
            "radio_seeds",
            json.dumps([s.to_dict() for s in self._radio_seeds], ensure_ascii=False),
        )

    def _mark_playing_kind(self, kind: str) -> None:
        """Помечает трек как видео/музыку по факту воспроизведения."""
        song = self.current_song
        if song is None or song.kind == kind:
            return
        song.kind_hint = kind
        self._save_play_history()
        for _song_list in (self.list_results, self.list_similar):
            _song_list.set_playing(song.video_id)
        # видимый фильтр и счётчики должны сразу увидеть новый тип трека
        results_list = getattr(self, "list_results", None)
        if isinstance(results_list, SongListWidget):
            results_list._rebuild()
        log_video(f"kind hint {kind} for {song.video_id}")

    def _apply_content_theme(self, song=None) -> None:
        """Автотема по контенту: источник текущего трека выбирает тему."""
        if getattr(self, "_theme_mode", None) != "content":
            return
        brand = brand_for_song(song if song is not None else self.current_song)
        if brand != getattr(self, "_theme_brand", None) or self._theme_light:
            self._apply_theme(False, brand)

    def _remember_played(self, song: Song) -> None:
        self._apply_content_theme(song)
        self._play_history = push_played(self._play_history, song)
        self._save_play_history()
        now_iso = __import__("datetime").datetime.now().isoformat(timespec="seconds")
        self._play_stats = update_play_stats(self._play_stats, song, now_iso)
        self._save_play_stats()
        # invalidate today's replay mix cache so it rebuilds with new stats
        self._replay_mix = []
        self._replay_mix_date = ""
        if self._lyrics_screen is not None:
            plain_id = (
                song.video_id
                if song.source == "youtube"
                and song.video_id
                and ":" not in song.video_id
                else ""
            )
            self._lyrics_screen.set_comments_video_id(plain_id)

    def _show_liked(self) -> None:
        if self._view != "search":
            self._set_view("search")
        self._showing_liked = True
        self.lbl_results.setText("Понравившиеся")
        self.list_results.clear()
        if not self._liked_songs:
            self.lbl_status.setText("Пока пусто — отметьте трек «Нравится»")
            return
        self.lbl_status.setText("")
        for song in self._liked_songs:
            self.list_results.add_song(song)

    def _set_view(self, name: str) -> None:
        """Переключает нижние вкладки: Главная / Поиск / Библиотека."""
        self._view = name
        self.btn_nav_home.setChecked(name == "home")
        self.btn_nav_search.setChecked(name == "search")
        self.btn_nav_library.setChecked(name == "library")
        home = name == "home"
        library = name == "library"
        self.home_scroll.setVisible(home)
        self.library_scroll.setVisible(library)
        self.lbl_results.setVisible(not home and not library)
        self.list_results.setVisible(not home and not library)
        self.lbl_similar.setVisible(name == "search")
        self.list_similar.setVisible(name == "search")
        # строка фильтров относится только к результатам поиска
        self._filter_allowed = not home and not library
        self._update_filter_counts()
        self._update_main_split_visibility()
        if library:
            self._show_library(self._library_category)
        elif home:
            if not self._home_loaded:
                self._load_home_feed()
        else:
            self.lbl_results.setText("Результаты поиска")

    def _load_home_feed(self, force: bool = False) -> None:
        """Тянет чарты и подборки с YouTube Music."""
        if not force and self._home_loaded:
            return
        if not self.service.available():
            self.lbl_home_top.setText("ytmusicapi не установлен")
            return
        if self._home_worker is not None and self._home_worker.isRunning():
            return
        self.lbl_home_top.setText("Загружаю рекомендации…")
        self._home_worker = HomeFeedWorker(self.service)
        self._track_worker(self._home_worker)
        self._home_worker.finished.connect(self._on_home_feed)
        self._home_worker.start()

    def _on_home_feed(self, result) -> None:
        if isinstance(result, Exception):
            self.lbl_home_top.setText("Рекомендации недоступны")
            return
        songs, playlists = result
        songs = self._filter_recommendations(songs)
        self._home_loaded = True
        self.lbl_home_top.setText(f"Топ треки · {len(songs)}")
        self.home_list.clear()
        for song in songs:
            self.home_list.add_song(song)
        self._home_playlists = list(playlists)
        # подборки показывает всплывающее меню (_show_home_picks_menu)

    def _section_line(self) -> QFrame:
        """Тонкий разделитель между секциями."""
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background: rgba(255,255,255,0.08); border: none;")
        return line

    def _show_home_picks_menu(self) -> None:
        """Меню подборок по источникам: YouTube, Rutube, SoundCloud."""
        picks = list(getattr(self, "_home_playlists", []) or [])
        if not picks:
            self.lbl_status.setText("Подборки ещё загружаются…")
            return
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background:#1a1a20; color:#f4f4f7; border:1px solid rgba(255,255,255,0.12);"
            " border-radius:10px; padding:6px; }"
            "QMenu::item { padding:5px 10px; border-radius:6px; }"
            "QMenu::item:selected { background:rgba(244,63,94,0.25); }"
        )
        first = True
        for label, items in group_home_picks(picks):
            if not first:
                menu.addSeparator()
            first = False
            try:
                menu.addSection(label)
            except AttributeError:
                header = menu.addAction(label)
                header.setEnabled(False)
            for pick in items:
                title = str(pick.get("title") or "Подборка")
                byline = str(pick.get("byline") or "")
                sub = menu.addMenu(f"{title}  ·  {byline}" if byline else title)
                action = sub.menuAction()
                thumb_url = str(pick.get("thumbnail") or "")
                if thumb_url:

                    def apply_icon(found, image, wanted=thumb_url, act=action) -> None:
                        if found != wanted or image is None:
                            return
                        pixmap = rounded_pixmap(image, 32, 6)
                        if not pixmap.isNull():
                            act.setIcon(QIcon(pixmap))

                    loader = thumbnail_loader()
                    loader.loaded.connect(
                        apply_icon, Qt.ConnectionType.QueuedConnection
                    )
                    loader.request(thumb_url)
                open_action = sub.addAction("Открыть")
                open_action.triggered.connect(
                    lambda _=False, pid=str(pick["id"]): self._load_home_playlist(pid)
                )
                share_action = sub.addAction("Поделиться картинкой…")
                share_action.triggered.connect(
                    lambda _=False, p=dict(pick): self._save_share_card(
                        share_card_payload_from_pick(p)
                    )
                )
        menu.exec(
            self.btn_home_picks.mapToGlobal(self.btn_home_picks.rect().bottomLeft())
        )

    def _load_home_playlist(self, playlist_id: str) -> None:
        if (
            self._home_playlist_worker is not None
            and self._home_playlist_worker.isRunning()
        ):
            return
        self.lbl_home_top.setText("Загружаю подборку…")
        pick = next(
            (
                p
                for p in getattr(self, "_home_playlists", []) or []
                if p.get("id") == playlist_id
            ),
            {
                "id": playlist_id,
                "title": "Подборка",
                "source": "youtube",
                "load_id": playlist_id,
            },
        )
        self._home_playlist_worker = HomePickWorker(self.service, pick)
        self._track_worker(self._home_playlist_worker)
        self._home_playlist_worker.finished.connect(self._on_home_playlist)
        self._home_playlist_worker.start()

    def _on_home_playlist(self, result) -> None:
        playlist_id, payload = result
        if isinstance(payload, Exception):
            self.lbl_home_top.setText("Не удалось загрузить подборку")
            return
        title = next(
            (p["title"] for p in self._home_playlists if p["id"] == playlist_id),
            "Подборка",
        )
        songs = self._filter_recommendations(payload)
        self.lbl_home_top.setText(f"{title} · {len(songs)}")
        self.home_list.clear()
        for song in songs:
            self.home_list.add_song(song)

    def _open_iptv(self) -> None:
        dialog = IptvDialog(self.settings, self)
        dialog.channel_selected.connect(self._play_iptv_channel)
        dialog.exec()
        channels = dialog.channels()
        self._iptv_queue = [
            Song(
                video_id=f"tv:{ch.get('url')}",
                title=str(ch.get("name") or "Канал"),
                artists=str(ch.get("group") or "IPTV"),
                source="radio",
                source_url=str(ch.get("url")),
                http_headers=list(ch.get("headers") or []),
                tvg_id=str(ch.get("tvg_id") or ""),
            )
            for ch in channels
            if ch.get("url")
        ]
        self._iptv_index = next(
            (
                index
                for index, song in enumerate(self._iptv_queue)
                if song.source_url == self._iptv_current_url
            ),
            0,
        )

    def _play_iptv_channel(
        self,
        name: str,
        url: str,
        headers: Optional[list] = None,
        tvg_id: str = "",
        _auto: bool = False,
    ) -> None:
        """Запускает IPTV-канал в видео-панели (HLS и др. играет mpv)."""
        header_list = [str(header) for header in (headers or [])]
        # сначала пробуем источник, который раньше работал
        key = iptv_channel_key(name, tvg_id)
        working = getattr(self, "_iptv_working", {}).get(key, "")
        if working and working != url:
            for known in [*self._iptv_queue, *self._play_history]:
                if (
                    str(getattr(known, "source_url", "") or "") == working
                    and iptv_channel_key(known.title, getattr(known, "tvg_id", ""))
                    == key
                ):
                    url = working
                    header_list = list(known.http_headers or [])
                    tvg_id = tvg_id or getattr(known, "tvg_id", "")
                    break
        self._iptv_current_url = url
        if not _auto:
            self._iptv_tried = {url}  # ручной выбор: заново пробуем зеркала
        else:
            self._iptv_tried.add(url)
        if self._lyrics_screen is not None:
            self._lyrics_screen._stream_retries = 0  # новый канал - новый счётчик
        song = Song(
            video_id=f"tv:{url}",
            title=name,
            artists="IPTV",
            source="radio",
            source_url=url,
            http_headers=header_list,
            tvg_id=str(tvg_id or ""),
        )
        self._play_url_media(song, url, None, header_list)
        if song.video_id.startswith("tv:"):
            QTimer.singleShot(6000, lambda s=song: self._note_iptv_working(s))

    def _note_iptv_working(self, song: Song) -> None:
        """Канал отыграл несколько секунд: запоминаем источник рабочим."""
        screen = self._lyrics_screen
        if (
            self.current_song is not song
            or screen is None
            or not screen._video_active
            or screen._mpv is None
            or screen._mpv.position_ms() <= 0
        ):
            return
        key = iptv_channel_key(song.title, song.tvg_id)
        working = getattr(self, "_iptv_working", None)
        if working is None:
            self._iptv_working = {}
            working = self._iptv_working
        if working.get(key) != song.source_url:
            working[key] = song.source_url or ""
            self.settings.setValue(
                "iptv_working", json.dumps(working, ensure_ascii=False)
            )

    def _open_service(self, url: str) -> None:
        """Открывает сайт сервиса: оттуда копируется ссылка на трек."""
        if not url:
            return
        webbrowser.open(url)
        self.lbl_status.setText(
            "Открыл в браузере: скопируйте ссылку на трек и вставьте в поиск"
        )

    def _make_tile(self, text: str, kind: str, tooltip: str = "") -> QPushButton:
        """Крупная плитка с иконкой: удобно нажимать."""
        button = QPushButton(" " + text)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setMinimumHeight(46)
        set_button_icon(button, kind, 20)
        button.setStyleSheet(
            """
            QPushButton { background: rgba(255,255,255,0.06);
                          border: 1px solid rgba(255,255,255,0.08);
                          border-radius: 12px; color:#e8e8ef;
                          font-size:12px; font-weight:600;
                          text-align:left; padding: 0 10px; }
            QPushButton:hover { background: rgba(244,63,94,0.16);
                                border-color: #f43f5e; }
            """
        )
        if tooltip:
            button.setToolTip(tooltip)
        return button

    def _request_station_logo(self, button: QPushButton, logo_url: str) -> None:
        loader = thumbnail_loader()
        loader.loaded.connect(
            lambda url, image, b=button, lu=logo_url: self._apply_station_logo(
                b, lu, url, image
            ),
            Qt.ConnectionType.QueuedConnection,
        )
        loader.request(logo_url)

    def _apply_station_logo(self, button, logo_url, url, image) -> None:
        if url != logo_url or image is None:
            return
        pixmap = rounded_pixmap(image, 34, 8)
        if not pixmap.isNull():
            button.setIcon(QIcon(pixmap))

    def _set_station_queue(self, entries: list[tuple], current_url: str) -> None:
        """Запоминает список станций, чтобы стрелки переключали радио."""
        self._station_queue = [
            Song(
                video_id=f"radio:{name}",
                title=name,
                artists="Интернет-радио",
                source="radio",
                source_url=url,
            )
            for name, url in entries
        ]
        self._station_index = next(
            (
                index
                for index, song in enumerate(self._station_queue)
                if song.source_url == current_url
            ),
            0,
        )

    def _iptv_step(self, delta: int) -> bool:
        """Стрелки листают каналы текущего IPTV-плейлиста."""
        if (
            not self._iptv_queue
            or self.current_song is None
            or not self.current_song.video_id.startswith("tv:")
        ):
            return False
        self._iptv_index = (self._iptv_index + delta) % len(self._iptv_queue)
        song = self._iptv_queue[self._iptv_index]
        self._play_iptv_channel(
            song.title, song.source_url or "", song.http_headers, song.tvg_id
        )
        return True

    def _station_step(self, delta: int) -> bool:
        if (
            not self._station_queue
            or self.current_song is None
            or self.current_song.source != "radio"
        ):
            return False
        self._station_index = (self._station_index + delta) % len(self._station_queue)
        self._play_song(self._station_queue[self._station_index], _push_back=False)
        return True

    def _play_quick_station(self, name: str, url: str) -> None:
        """Быстрый запуск станции из библиотеки."""
        self._set_station_queue(QUICK_STATIONS, url)
        song = Song(
            video_id=f"radio:{name}",
            title=name,
            artists="Интернет-радио",
            source="radio",
            source_url=url,
        )
        self._play_song(song)

    def _show_library(self, category: str) -> None:
        if category == "rutube_wave":
            self._start_wave({"rutube"})
            category = "wave"
        self._library_category = category
        self.lib_list.clear()
        if category == "books":
            self._ak_nav_stack = []
            self.books_panel.setVisible(True)
            self.lib_list.setVisible(False)
            self.btn_ak_back.setVisible(False)
            self.lbl_lib_title.setText("Аудиокниги — выберите раздел")
            self._ak_refresh_continue()
            return
        self.books_panel.setVisible(False)
        self.lib_list.setVisible(True)
        self.btn_ak_back.setVisible(False)
        titles = {
            "liked": "Понравившиеся",
            "disliked": "Дизлайки",
            "history": "История",
            "replay": "Replay Mix",
            "wave": "Волна",
            "subs": "Подписки",
            "downloaded": "Загруженные",
        }
        if category == "liked":
            songs = list(self._liked_songs)
        elif category == "disliked":
            songs = list(self._disliked_songs)
        elif category == "history":
            songs = list(self._play_history)
        elif category == "wave":
            songs = list(self._radio_queue)
        elif category == "subs":
            songs = self._subs_cached_songs()
        elif category == "downloaded":
            songs = downloaded_songs(events_db=self._events.path)
        else:
            songs = self._build_replay_mix()
        title = titles.get(category, "Библиотека")
        self.lbl_lib_title.setText(f"{title} · {len(songs)}")
        counts = {
            "liked": len(self._liked_songs),
            "history": len(self._play_history),
            "replay": len(songs) if category == "replay" else len(self._replay_mix),
            "rutube_wave": len(self._radio_queue),
            "subs": len(self._author_subscriptions()),
            "books": 0,
            # для открытого раздела список уже посчитан; иначе один скан кэша
            "downloaded": len(songs)
            if category == "downloaded"
            else len(downloaded_songs(events_db=self._events.path)),
        }
        labels = {
            "liked": "Любимые",
            "history": "История",
            "replay": "Replay",
            "rutube_wave": "Волна Rutube",
            "subs": "Подписки",
            "books": "Аудиокниги",
            "downloaded": "Загруженные",
        }
        for cat, button in getattr(self, "_library_tiles", {}).items():
            number = counts.get(cat, 0)
            button.setText(
                f"{labels.get(cat, cat)} {number}" if number else labels.get(cat, cat)
            )
        if category == "subs" and not songs and getattr(self, "_subs_loading", False):
            self.lbl_lib_title.setText("Подписки · загрузка…")
            self.lib_list.addItem("Загружаю подписки…")
            return
        if not songs:
            self.lib_list.addItem("Пока пусто")
            return
        for song in songs:
            self.lib_list.add_song(song)

    def _update_filter_counts(self) -> None:
        """Счётчики на чипах: «Музыка 12», пустые типы приглушены."""
        songs = self.list_results.songs()
        counts: dict[str, int] = {}
        for song in songs:
            counts[song.kind] = counts.get(song.kind, 0) + 1
        total = len(songs)
        # фильтры видны только в поиске и когда есть что фильтровать
        if hasattr(self, "filter_bar"):
            self.filter_bar.setVisible(
                getattr(self, "_filter_allowed", True) and bool(songs)
            )
        for kind, button in self._filter_buttons.items():
            label = self._filter_labels[kind]
            number = total if kind == "" else counts.get(kind, 0)
            button.setText(f"{label} {number}" if number else label)
            # приглушаем пустые, но оставляем кликабельными: покажем «ничего нет»
            button.setProperty("empty", number == 0 and kind != "")
            button.style().unpolish(button)
            button.style().polish(button)

    def _set_results_filter(self, kind: str) -> None:
        """Фильтр списка результатов: все, музыка, видео, радио или ТВ."""
        self._results_filter = kind
        self._showing_local_videos = False
        if getattr(self, "btn_dub_only", None) is not None:
            self.btn_dub_only.setVisible(False)
            self.btn_dub_only.setChecked(False)
        for key, button in self._filter_buttons.items():
            button.blockSignals(True)
            button.setChecked(key == kind)
            button.blockSignals(False)
        self.list_results.set_kind_filter(kind)

    def _show_history(self) -> None:
        if self._view != "search":
            self._set_view("search")
        self._showing_liked = False
        self.lbl_results.setText("Недавно играли")
        self.list_results.clear()
        if not self._play_history:
            self.lbl_status.setText("История пуста")
            return
        self.lbl_status.setText("")
        for song in self._play_history:
            self.list_results.add_song(song)

    def _remember_search(self, query: str) -> None:
        self._history = remember_query(self._history, query)
        self.settings.setValue("search_history", self._history)
        self._history_model.setStringList(self._history)

    def eventFilter(self, obj, event) -> bool:  # type: ignore[override]
        if (
            event.type() == QEvent.Type.KeyPress
            and QApplication.activeModalWidget() is None
        ):
            focus = QApplication.focusWidget()
            mods = event.modifiers()
            if (
                (mods & Qt.KeyboardModifier.ControlModifier)
                and (mods & Qt.KeyboardModifier.ShiftModifier)
                and _is_physical_letter(event, "T")
            ):
                self._cycle_theme()
                return True
            # T не отбираем только у текстовых полей: театр работает и с видео
            if not isinstance(focus, (QLineEdit, QTextEdit)) and _is_physical_letter(
                event, "T"
            ):
                self._toggle_theater()
                return True
            # F как T: глобально через фильтр главного окна, а не только
            # когда фокус на видео-экране (иначе клавиша мертва до клика по видео)
            if (
                not isinstance(focus, (QLineEdit, QTextEdit))
                and getattr(self, "_lyrics_screen", None) is not None
                and self._lyrics_screen.isVisible()
                and _is_physical_letter(event, "F")
            ):
                self._lyrics_screen._toggle_fullscreen()
                return True
            if (
                event.key() == Qt.Key.Key_Escape
                and self._theater
                and not self.isFullScreen()
            ):
                self._exit_theater()
                return True
            # Backspace: назад по результатам (автор/канал -> предыдущий поиск),
            # в библиотеке аудиокниг — по разделам. В полях ввода не отбираем.
            if event.key() == Qt.Key.Key_Backspace and not isinstance(
                focus, (QLineEdit, QComboBox, QSlider, QDoubleSpinBox, QTextEdit)
            ):
                if (
                    getattr(self, "_view", None) == "library"
                    and getattr(self, "_library_category", "") == "books"
                    and hasattr(self, "books_panel")
                    and not self.books_panel.isVisible()
                ):
                    self._ak_back()
                    return True
                elif (
                    getattr(self, "_view", None) == "search"
                    and self._pop_results_back()
                ):
                    return True
            if not self._video_active:
                # стрелки не отбираем у полей ввода, слайдеров и спинбоксов
                blocked = isinstance(
                    focus,
                    (QLineEdit, QComboBox, QSlider, QDoubleSpinBox, QTextEdit),
                )
                if not blocked:
                    if event.key() == Qt.Key.Key_Right:
                        self._next()
                        return True
                    if event.key() == Qt.Key.Key_Left:
                        self._prev()
                        return True
        # показываем историю поиска по клику в пустое поле
        if (
            obj is self.ed_search
            and event.type() == QEvent.Type.FocusIn
            and not self.ed_search.text()
            and self._history
        ):
            popup = self._completer.popup()
            if popup is None or not popup.isVisible():
                QTimer.singleShot(0, self._completer.complete)
        return super().eventFilter(obj, event)

    def _open_url(self, url: str) -> None:
        """Ссылка на любой сервис, который умеет yt-dlp."""
        self.lbl_status.setText("Открываю ссылку…")
        self._url_worker = UrlResolveWorker(url)
        self._url_worker.finished.connect(self._on_url_resolved)
        self._track_worker(self._url_worker)
        self._url_worker.start()

    def _on_url_resolved(self, result) -> None:
        url, info, error = result
        if error or not info:
            self.lbl_status.setText(f"Ссылка не открылась: {(error or '')[:80]}")
            return
        media = pick_url_media(info)
        if not media:
            self.lbl_status.setText("Не нашёл воспроизводимый поток")
            return
        song = Song(
            video_id=f"url:{url}",
            title=media["title"],
            artists=media["artist"],
            thumbnail=media["thumb"] or None,
            source="url",
            source_url=url,
        )
        if media.get("duration"):
            song.duration = format_duration(media["duration"])
        self._play_url_media(
            song,
            media.get("video_url"),
            media.get("audio_url"),
            media.get("headers") or [],
        )

    def _start_archive_play(self, song: Song) -> None:
        """Internet Archive: находим аудиофайл элемента и играем его."""
        identifier = song.video_id.split(":", 1)[1]
        self.lbl_status.setText(f"Открываю {identifier}…")
        self._archive_play_worker = ArchiveItemWorker(identifier, song.title)
        self._archive_play_worker.finished.connect(
            lambda result, s=song: self._on_archive_play_ready(result, s)
        )
        self._track_worker(self._archive_play_worker)
        self._archive_play_worker.start()

    def _on_archive_play_ready(self, result, song: Song) -> None:
        identifier, title, url, error = result
        if self.current_song is not song:
            return  # пользователь уже переключил трек
        if error or not url:
            self.lbl_status.setText(f"Internet Archive: {error or 'нет аудио'}")
            self._set_play_icon(False)
            return
        self._play_url_media(song, None, url, [])

    def _start_rutube_video(self, song: Song) -> None:
        """Прямой поток через yt-dlp (мимо веб-плеера и рекламы)."""
        label = {"rutube": "Rutube", "soundcloud": "SoundCloud"}.get(
            song.source, "поток"
        )
        self.lbl_status.setText(f"Открываю {label}…")
        self._set_play_icon(True)
        if self._lyrics_screen is not None:
            self._lyrics_screen.begin_video_load()
        self._rutube_video_worker = UrlResolveWorker(song.source_url or "")
        self._rutube_video_worker.finished.connect(
            lambda result, s=song: self._on_rutube_resolved(result, s)
        )
        self._track_worker(self._rutube_video_worker)
        self._rutube_video_worker.start()

    def _on_rutube_resolved(self, result, song: Song) -> None:
        url, info, error = result
        if self.current_song is not song:
            return  # пользователь уже переключил трек
        if error or not info:
            log_video(f"direct stream resolve failed: {error}")
            self.lbl_status.setText("Поток не открылся — играю звук")
            self._start_download(song)
            return
        media = pick_url_media(info)
        if not media:
            self.lbl_status.setText("Поток недоступен — играю звук")
            self._start_download(song)
            return
        log_video(f"direct stream: {str(media.get('video_url'))[:100]}")
        # прямой поток вместо веб-плеера: реклама сайта в него не попадает
        self._play_url_media(
            song,
            media.get("video_url"),
            media.get("audio_url"),
            media.get("headers") or [],
        )

    def _play_url_media(
        self,
        song: Song,
        video_url: Optional[str],
        audio_url: Optional[str],
        headers: list,
    ) -> bool:
        """Играет прямой поток (видео через mpv-панель, иначе аудио)."""
        self._clear_prefetch()
        self.current_song = song
        self.lbl_now_title.setText(song.title)
        self.lbl_now_artists.setText(song.artists or song.source_url or "")
        self.lbl_now_album.setText("")
        self.lbl_cover.setPixmap(draw_icon("note", 32, "#666"))
        self._set_play_icon(True)
        self._remember_played(song)
        self._show_inline_info(song)
        if video_url and self._lyrics_screen is not None and _find_mpv():
            self.player.stop()
            self._video_active = True
            self._radio_waiting = False
            self._lyrics_screen.play_stream(
                video_url,
                audio_url or "",
                headers,
                live=song.source == "radio",
            )
            self._apply_resume_to_screen()  # длинная запись — с сохранённой секунды
            if audio_url:
                self._prefetch_alt_audio(song, audio_url)
            self._mark_playing_kind(
                "tv" if song.video_id.startswith("tv:") else "video"
            )
            if self._compact:
                self._update_compact_size()  # компакт подстраивается под видео
            self.lbl_status.setText("")
            return True
        source = audio_url or video_url
        if source and self.player.play_stream(source, headers):
            self._schedule_long_resume_seek(song)
            if audio_url:
                self._prefetch_alt_audio(song, audio_url)
            self._current_file = source
            if song.source == "url":
                # внешняя ссылка без видео играла как музыка
                self._mark_playing_kind("music")
            self.lbl_status.setText("Поток играет")
            return True
        self.lbl_status.setText("Не удалось включить поток")
        return False

    def _submit_search(self) -> None:
        """Enter в поиске: сначала прячем подсказки, потом ищем."""
        popup = self._completer.popup()
        if popup is not None:
            popup.hide()
        self._do_search()

    def _do_search(self) -> None:
        popup = getattr(self, "_completer", None)
        if popup is not None and popup.popup() is not None:
            popup.popup().hide()
        q = self.ed_search.text().strip()
        if not q:
            return
        # новый запрос не должен выглядеть пустым из-за старого фильтра
        self._set_results_filter("")
        if q.startswith(("http://", "https://")):
            self._open_url(q)
            return
        self._last_search_query = q
        source = self.cmb_source.currentData()
        if source == "soundcloud":
            self._remember_search(q)
            self._showing_liked = False
            self.lbl_results.setText("Результаты поиска SoundCloud")
            self.list_results.clear()
            self.lbl_status.setText("Ищу на SoundCloud…")
            self._soundcloud_worker = SoundCloudSearchWorker(q)
            self._soundcloud_worker.finished.connect(self._on_search_done)
            self._track_worker(self._soundcloud_worker)
            self._soundcloud_worker.start()
            return
        if source == "rutube":
            self._remember_search(q)
            self._showing_liked = False
            self.lbl_results.setText("Результаты поиска Rutube")
            self.list_results.clear()
            self.lbl_status.setText("Ищу на Rutube…")
            self._rutube_worker = RutubeSearchWorker(q)
            self._rutube_worker.finished.connect(self._on_search_done)
            self._track_worker(self._rutube_worker)
            self._rutube_worker.start()
            return
        if source == "archive":
            self._remember_search(q)
            self._showing_liked = False
            self.lbl_results.setText("Результаты поиска Internet Archive")
            self.list_results.clear()
            self.lbl_status.setText("Ищу на Internet Archive…")
            self._archive_search_worker = ArchiveSearchWorker(q)
            self._archive_search_worker.finished.connect(self._on_archive_search_done)
            self._track_worker(self._archive_search_worker)
            self._archive_search_worker.start()
            return
        if source == "youtube_video":
            if not self.service.available():
                QMessageBox.warning(
                    self, "ytmusicapi", "Установите ytmusicapi: uv add ytmusicapi"
                )
                return
            self._remember_search(q)
            self._showing_liked = False
            self.lbl_results.setText("Видео YouTube по запросу")
            self.list_results.clear()
            self.lbl_status.setText("Ищу видео на YouTube…")
            self._search_worker = SearchWorker(self.service, q, videos_only=True)
            self._search_worker.finished.connect(self._on_search_done)
            self._track_worker(self._search_worker)
            self._search_worker.start()
            return
        if not self.service.available():
            QMessageBox.warning(
                self, "ytmusicapi", "Установите ytmusicapi: uv add ytmusicapi"
            )
            return
        self._remember_search(q)
        self._showing_liked = False
        self.lbl_results.setText("Результаты поиска")
        self.list_results.clear()
        self.lbl_status.setText("Ищу…")
        self._search_worker = SearchWorker(self.service, q)
        self._search_worker.finished.connect(self._on_search_done)
        self._track_worker(self._search_worker)
        self._search_worker.start()

    def _on_search_done(self, result) -> None:
        query, payload = result
        if query != self._last_search_query:
            return  # ответ на старый запрос
        self.lbl_status.setText("")
        if isinstance(payload, Exception):
            QMessageBox.critical(self, "Ошибка поиска", str(payload))
            return
        self._push_results_back()
        self.list_results.clear()
        for s in payload:
            self.list_results.add_song(s)

    def _on_archive_search_done(self, result) -> None:
        query, payload = result
        if query != self._last_search_query:
            return  # ответ на старый запрос
        self.lbl_status.setText("")
        if isinstance(payload, Exception):
            QMessageBox.critical(self, "Internet Archive", str(payload))
            return
        self.list_results.clear()
        for entry in payload:
            song = song_from_archive_entry(entry)
            if song is not None:
                self.list_results.add_song(song)
        if not payload:
            self.lbl_status.setText("Internet Archive: ничего не найдено")

    def _author_subscriptions(self) -> list:
        return parse_author_subscriptions(
            str(self.settings.value("author_subscriptions", "") or "")
        )

    def _save_author_subscriptions(self, subs: list) -> None:
        self.settings.setValue(
            "author_subscriptions",
            json.dumps(subs, ensure_ascii=False),
        )

    def _toggle_author_subscription(self, song: Song) -> None:
        sub = song_author_sub(song)
        if sub is None:
            self.lbl_status.setText("У трека нет автора")
            return
        subs, added = toggle_author_subscription(self._author_subscriptions(), sub)
        self._save_author_subscriptions(subs)
        self._subs_cache = None
        verb = "Подписка на автора" if added else "Отписка от автора"
        self.lbl_status.setText(f"{verb} «{sub['name']}»")
        if self._view == "library" and self._library_category == "subs":
            self._show_library("subs")

    def _subs_cached_songs(self) -> list:
        cache = getattr(self, "_subs_cache", None)
        if cache is not None and time.monotonic() - cache[0] < 300:
            return list(cache[1])
        if not getattr(self, "_subs_loading", False):
            self._start_subscriptions_load()
        return []

    def _start_subscriptions_load(self) -> None:
        subs = self._author_subscriptions()
        if not subs:
            self._subs_cache = (time.monotonic(), [])
            return
        self._subs_loading = True
        worker = _SubscriptionsWorker(self.service, subs)
        worker.finished.connect(self._on_subs_loaded)
        self._track_worker(worker)
        worker.start()

    def _on_subs_loaded(self, result) -> None:
        tracks, _ok = result
        self._subs_cache = (time.monotonic(), list(tracks))
        self._subs_loading = False
        if self._view == "library" and self._library_category == "subs":
            self._show_library("subs")

    def _ak_progress(self) -> dict:
        return parse_ak_progress(str(self.settings.value("ak_progress", "") or ""))

    def _save_ak_progress(self, song, played_ms: int) -> None:
        if song is None or getattr(song, "source", "") != "audiokniga":
            return
        info = getattr(self, "_ak_chapters", {}).get(song.video_id)
        if not info:
            return
        prog = ak_progress_update(
            self._ak_progress(),
            info[0],
            info[1],
            int(played_ms or 0),
            title=getattr(song, "album", "") or "",
        )
        self.settings.setValue("ak_progress", json.dumps(prog, ensure_ascii=False))
        self._schedule_library_sync()

    def _long_resume_map(self) -> dict:
        return parse_long_resume(str(self.settings.value("long_resume", "") or ""))

    def _long_resume_duration(self, song, duration_ms: int = 0) -> int:
        known = int(duration_ms or 0)
        if known > 0:
            return known
        try:
            known = int(self.player.duration_ms() or 0)
        except Exception:
            known = 0
        if known <= 0:
            # видео: длительность знает экран (mpv или Qt-плеер), не аудио-плеер
            screen = getattr(self, "_lyrics_screen", None)
            mpv = getattr(screen, "_mpv", None) if screen is not None else None
            if mpv is not None:
                with contextlib.suppress(Exception):
                    known = int(mpv.duration_ms() or 0)
            if known <= 0 and screen is not None:
                qt_player = getattr(screen, "_player", None)
                if qt_player is not None:
                    with contextlib.suppress(Exception):
                        known = int(qt_player.duration() or 0)
        return long_resume_duration_ms(song, known)

    def _save_long_resume(
        self, song, position_ms: int, duration_ms: int = 0, *, clear: bool = False
    ) -> None:
        """Запоминает позицию длинной записи (или удаляет при clear/хвосте)."""
        key = long_resume_key(song)
        duration = self._long_resume_duration(song, duration_ms)
        if not key or not is_long_resume_track(song, duration):
            return
        progress = self._long_resume_map()
        if clear:
            progress.pop(key, None)
        else:
            progress = long_resume_update(progress, key, position_ms, duration)
        self.settings.setValue("long_resume", json.dumps(progress, ensure_ascii=False))

    def _long_resume_position_for(self, song) -> int:
        """Позиция для старта: сверяемся только с длительностью самого трека.

        Длительность плеера/экрана в момент lookup ещё от прошлого трека, а у
        локального видео длительность в Song пуста — тогда верим сохранённой
        (запись туда попала только если запись была >= 10 минут).
        """
        key = long_resume_key(song)
        if not key:
            return 0
        duration = duration_to_ms(str(getattr(song, "duration", "") or ""))
        if 0 < duration < LONG_RESUME_MIN_MS:
            return 0
        return long_resume_for(self._long_resume_map(), key, duration)

    def _current_position_ms(self) -> int:
        """Абсолютная позиция текущего воспроизведения (аудио, mpv или Qt-видео)."""
        try:
            screen = getattr(self, "_lyrics_screen", None)
            if getattr(self, "_video_active", False) and screen is not None:
                getter = getattr(screen, "_video_position_ms", None)
                if getter is not None:
                    return max(0, int(getter() or 0))
            return max(0, int(self.player.position_ms() or 0))
        except Exception:
            return 0

    def _save_current_local_video_resume(self) -> None:
        """Локальное видео не идёт через журнал: запоминаем экранную позицию сами."""
        song = getattr(self, "current_song", None)
        if song is not None and str(getattr(song, "video_id", "")).startswith(
            "localvideo:"
        ):
            self._save_long_resume(song, self._current_position_ms())

    def _save_long_resume_periodic(self) -> None:
        """Каждые 20 с: позиция длинного трека переживёт даже закрытие окна."""
        song = getattr(self, "current_song", None)
        if song is None or not is_long_resume_track(
            song, self._long_resume_duration(song)
        ):
            return
        self._save_long_resume(song, self._current_position_ms())

    def _apply_long_resume_audio(self) -> int:
        """Перематывает аудио-плеер на сохранённую позицию. Возвращает позицию или 0."""
        pending = int(self.__dict__.get("_long_resume_pending_ms", 0) or 0)
        if not pending:
            pending = int(self.__dict__.get("_resume_position_ms", 0) or 0)
        if not pending or getattr(self, "current_song", None) is None:
            return 0
        try:
            self.player.seek(pending / 1000.0)
        except Exception:
            return 0
        self._long_resume_pending_ms = 0
        if int(self.__dict__.get("_resume_position_ms", 0) or 0) == pending:
            self._resume_position_ms = 0
        return pending

    def _schedule_long_resume_seek(self, song) -> None:
        """Отложенный seek для потокового старта (плеер ещё не открылся)."""
        video_id = str(getattr(song, "video_id", "") or "")

        def _seek() -> None:
            current = getattr(self, "current_song", None)
            if not current or str(getattr(current, "video_id", "")) != video_id:
                return
            if getattr(self, "_video_active", False):
                return  # видео применит позицию сам через _pending_seek_ms
            self._apply_long_resume_audio()

        QTimer.singleShot(1200, _seek)

    def _ak_show_list(self, title: str, songs: list) -> None:
        self.books_panel.setVisible(False)
        self.lib_list.setVisible(True)
        self.btn_ak_back.setVisible(True)
        self.lib_list.clear()
        for s in songs:
            self.lib_list.add_song(s)
        self.lbl_lib_title.setText(title)

    def _open_ak_category(self, title: str, url: str) -> None:
        from urllib.parse import urljoin

        self.lbl_status.setText(f"Загружаю раздел «{title}»…")
        if not hasattr(self, "_ak_nav_stack"):
            self._ak_nav_stack = []
        self._ak_nav_stack.append(("panel", "", ""))
        worker = _AkListingWorker(urljoin(AK_BASE + "/", url))
        worker.finished.connect(lambda res, t=title: self._on_ak_listing(t, res))
        self._track_worker(worker)
        worker.start()

    def _on_ak_listing(self, title, result) -> None:
        _url, payload = result
        self.lbl_status.setText("")
        if isinstance(payload, Exception):
            self.lbl_status.setText(f"Аудиокниги: {payload}")
            if getattr(self, "_ak_nav_stack", None):
                self._ak_nav_stack.pop()
            return
        if not payload:
            self.lbl_status.setText("В разделе ничего не найдено")
            return
        self._ak_last_listing = (title, _url, list(payload))
        self._ak_show_list(f"{title} · {len(payload)} книг", payload)

    def _open_audiobook(self, song: Song) -> None:
        url = song.video_id.split(":", 1)[1]
        self.lbl_status.setText(f"Открываю аудиокнигу «{song.title}»…")
        if not hasattr(self, "_ak_nav_stack"):
            self._ak_nav_stack = []
        self._ak_nav_stack.append(("listing", "", ""))
        worker = _AkBookWorker(url)
        worker.finished.connect(self._on_ak_book)
        self._track_worker(worker)
        worker.start()

    def _on_ak_book(self, result) -> None:
        url, payload = result
        self.lbl_status.setText("")
        if isinstance(payload, Exception):
            self.lbl_status.setText(f"Аудиокнига: {payload}")
            if getattr(self, "_ak_nav_stack", None):
                self._ak_nav_stack.pop()
            return
        meta, chapters = payload
        if meta is None or not chapters:
            self.lbl_status.setText("Главы не найдены")
            if getattr(self, "_ak_nav_stack", None):
                self._ak_nav_stack.pop()
            return
        self._ak_chapters = {s.video_id: (url, i) for i, s in enumerate(chapters)}
        self._ak_show_list(
            f"{meta.get('title') or 'Аудиокнига'} — {len(chapters)} глав",
            chapters,
        )
        log_video(f"audiokniga opened: {url}, chapters={len(chapters)}")
        auto = int(getattr(self, "_ak_autoplay_idx", -1) or -1)
        self._ak_autoplay_idx = -1
        if 0 <= auto < len(chapters):
            self._play_song(chapters[auto])

    def _ak_back(self) -> None:
        stack = getattr(self, "_ak_nav_stack", [])
        top = stack.pop() if stack else ("panel", "", "")
        if top[0] == "listing" and getattr(self, "_ak_last_listing", None):
            title, _url, songs = self._ak_last_listing
            self._ak_show_list(f"{title} · {len(songs)} книг", songs)
            return
        self.books_panel.setVisible(True)
        self.lib_list.setVisible(False)
        self.btn_ak_back.setVisible(False)
        self.lbl_lib_title.setText("Аудиокниги — выберите раздел")

    def _ak_refresh_continue(self) -> None:
        if not hasattr(self, "btn_ak_continue"):
            return
        prog = self._ak_progress()
        if not prog:
            self.btn_ak_continue.setVisible(False)
            return
        book_url, entry = max(
            prog.items(), key=lambda kv: (kv[1][2], kv[1][1], kv[1][0])
        )
        title = entry[3] if len(entry) > 3 and entry[3] else "книга"
        self._ak_continue_target = (book_url, int(entry[0]), title)
        self.btn_ak_continue.setText(
            f"▶ Продолжить: {title} · глава {int(entry[0]) + 1}"
        )
        self.btn_ak_continue.setVisible(True)

    def _ak_continue_play(self) -> None:
        target = getattr(self, "_ak_continue_target", None)
        if not target:
            return
        book_url, idx, title = target
        if not hasattr(self, "_ak_nav_stack"):
            self._ak_nav_stack = []
        self._ak_nav_stack.append(("panel", "", ""))
        self._ak_autoplay_idx = int(idx)
        fake = Song(
            video_id=f"akbook:{book_url}",
            title=title or "Аудиокнига",
            source="audiokniga",
            source_url=book_url,
        )
        self._open_audiobook(fake)

    def _push_results_back(self) -> None:
        """Запоминает текущий список результатов для возврата по Backspace."""
        stack = getattr(self, "_results_back_stack", None)
        if stack is None:
            stack = self._results_back_stack = []
        try:
            songs = self.list_results.songs()
        except Exception:
            return
        if songs:
            stack.append((self.lbl_results.text(), list(songs)))
            del stack[:-20]

    def _pop_results_back(self) -> bool:
        stack = getattr(self, "_results_back_stack", None)
        if not stack:
            return False
        title, songs = stack.pop()
        self._set_results_filter("")
        self.list_results.clear()
        for s in songs:
            self.list_results.add_song(s)
        self.lbl_results.setText(title)
        return True

    def _ak_search_submit(self) -> None:
        q = self.ed_ak_search.text().strip()
        if not q:
            return
        self.lbl_status.setText(f"Ищу аудиокниги: «{q}»…")
        if not hasattr(self, "_ak_nav_stack"):
            self._ak_nav_stack = []
        self._ak_nav_stack.append(("panel", "", ""))
        worker = _AkSearchWorker(q)
        worker.finished.connect(lambda res, qq=q: self._on_ak_search(qq, res))
        self._track_worker(worker)
        worker.start()

    def _on_ak_search(self, query, result) -> None:
        _q, payload = result
        self.lbl_status.setText("")
        if isinstance(payload, Exception):
            self.lbl_status.setText(f"Поиск аудиокниг: {payload}")
            if getattr(self, "_ak_nav_stack", None):
                self._ak_nav_stack.pop()
            return
        if not payload:
            self.lbl_status.setText(f"Ничего не найдено: «{query}»")
            if getattr(self, "_ak_nav_stack", None):
                self._ak_nav_stack.pop()
            return
        self._ak_last_listing = (f"Поиск: «{query}»", "", list(payload))
        self._ak_show_list(f"Поиск: «{query}» · {len(payload)} книг", payload)

    def _goto_artist(self, song: Song) -> None:
        """«Автор: …» из меню строки: список треков автора в результатах."""
        name = first_artist_name(song)
        if not name:
            self.lbl_status.setText("У трека нет автора")
            return
        self.lbl_status.setText(f"Открываю автора «{name}»…")
        if getattr(song, "source", "") == "rutube":
            worker = _RutubeArtistWorker(
                str(getattr(song, "author_id", "") or ""), name
            )
        else:
            worker = _ArtistTracksWorker(self.service, name)
        self._artist_tracks_worker = worker
        worker.finished.connect(self._on_artist_tracks)
        self._track_worker(worker)
        worker.start()

    def _on_artist_tracks(self, result) -> None:
        name, payload = result
        self.lbl_status.setText("")
        if isinstance(payload, Exception):
            self.lbl_status.setText(f"Автор «{name}»: {payload}")
            return
        if not payload:
            self.lbl_status.setText(f"Автор не найден: {name}")
            return
        self._set_view("search")
        self._push_results_back()
        self._set_results_filter("")
        self.list_results.clear()
        for s in payload:
            self.list_results.add_song(s)
        self.lbl_results.setText(f"Автор «{name}» — {len(payload)} треков")
        log_video(f"artist opened: {name}, {len(payload)} tracks")

    def _open_channel(self, song: Song) -> None:
        """Строка канала в поиске: грузим видео канала вместо 'воспроизведения'."""
        channel_id = song.video_id.split(":", 1)[1]
        self.lbl_status.setText(f"Открываю канал «{song.title}»…")
        self._channel_worker = ChannelWorker(self.service, channel_id, song.title)
        self._channel_worker.finished.connect(self._on_channel_loaded)
        self._track_worker(self._channel_worker)
        self._channel_worker.start()

    def _on_channel_loaded(self, result) -> None:
        title, payload = result
        self.lbl_status.setText("")
        if isinstance(payload, Exception):
            QMessageBox.critical(
                self, "Канал", f"Не удалось открыть канал «{title}»: {payload}"
            )
            return
        self._push_results_back()
        self._set_results_filter("")
        self.list_results.clear()
        for song in payload:
            self.list_results.add_song(song)
        self.lbl_results.setText(f"Канал «{title}» — последние видео")
        log_video(f"channel opened: {title}, {len(payload)} videos")

    def _play_song(
        self, song: Song, _push_back: bool = True, _from_radio: bool = False
    ) -> None:
        if song.video_id.startswith("channel:"):
            self._open_channel(song)
            return
        if song.video_id.startswith("akbook:"):
            self._open_audiobook(song)
            return
        log_video(f"play_song id={song.video_id} title={song.title}")
        # смена трека отменяет фоновую подготовку прежнего локального видео
        self._cancel_local_prepare()
        # ручной запуск: даём загрузке и потоку ещё один шанс
        self._resume_position_ms = 0  # позиция прошлого трека новому не нужна
        self._resume_paused = False
        self._long_resume_pending_ms = 0
        self._dl_retry_tried.discard(song.video_id)
        self._direct_fallback_tried.discard(song.video_id)
        self._finish_play_log()
        if song.video_id.startswith("localvideo:"):
            video_path = song.source_url or song.video_id.split(":", 1)[1]
            if video_path in self._local_video_queue:
                index = self._local_video_queue.index(video_path)
            else:
                self._local_video_queue = [video_path]
                index = 0
            self._play_local_video_at(index)
            return
        if song.video_id.startswith("tv:") and song.source_url:
            # IPTV из истории: снова открываем видео-панель, а не только звук
            tv_songs = [
                s
                for s in self._play_history
                if s.video_id.startswith("tv:") and s.source_url
            ]
            if tv_songs:
                self._iptv_queue = tv_songs
                self._iptv_index = next(
                    (
                        i
                        for i, s in enumerate(tv_songs)
                        if s.source_url == song.source_url
                    ),
                    0,
                )
            self._play_iptv_channel(
                song.title, song.source_url, song.http_headers, song.tvg_id
            )
            return
        self._clear_prefetch()
        if not _from_radio and self._radio_enabled:
            # пользователь сам выбрал трек - радио не должно продолжать играть
            self._radio_enabled = False
            self._radio_waiting = False
            self.btn_radio.blockSignals(True)
            self.btn_radio.setChecked(False)
            self.btn_radio.blockSignals(False)
        if (
            _push_back
            and self.current_song
            and self.current_song.video_id != song.video_id
        ):
            self._back_stack = [self.current_song, *self._back_stack][:50]
        song.liked = song.video_id in self._liked_ids()
        song.disliked = song.video_id in self._disliked_ids()
        self.current_song = song
        if not _from_radio:
            # контекст списка, из которого запустили трек (подборка в
            # home_list, поиск/библиотека в list_results): Next/Prev идут
            # по нему, не смешиваясь с похожими другого источника
            for _lst in (
                getattr(self, "home_list", None),
                self.list_results,
                getattr(self, "lib_list", None),
            ):
                if _lst is None:
                    continue
                try:
                    _ctx = _lst.songs()
                except Exception:
                    continue
                if any(s.video_id == song.video_id for s in _ctx):
                    self._play_context_songs = list(_ctx)
                    break
        if song.source == "local":
            for index, item in enumerate(self._local_queue):
                if item.video_id == song.video_id:
                    self._local_index = index
                    break
        else:
            self._local_video_queue = []
        for _song_list in (self.list_results, self.list_similar):
            _song_list.set_playing(song.video_id)
        # видео включено, но окно видео/текста скрыто - открываем его
        if (
            self._video_enabled
            and song.source == "youtube"
            and (self._lyrics_screen is None or not self._lyrics_screen.isVisible())
        ):
            self._open_lyrics_screen()
        self._current_file = None
        self._current_video_file = None
        screen_loading = bool(
            self._lyrics_screen is not None
            and self._lyrics_screen.__dict__.get("_video_loading", False)
        )
        if (self._video_active or screen_loading) and self._lyrics_screen is not None:
            self._lyrics_screen.stop_video()
        self._video_active = False
        self._remember_played(song)
        self.lbl_now_title.setStyleSheet("color:#fff; font-weight:700; font-size:14px;")
        self.lbl_now_title.setText(song.title)
        self.lbl_now_artists.setText(song.artists or "—")
        self.lbl_now_album.setText(song.album or "")
        self.lbl_now_album.setToolTip("")
        self.btn_save.setVisible(song.source not in ("local", "radio"))
        self._show_wave_reason(song)
        self._show_inline_info(song)
        self._set_like_icon(song.liked)
        self.btn_dislike.blockSignals(True)
        self.btn_dislike.setChecked(song.disliked)
        self.btn_dislike.blockSignals(False)
        self._set_play_icon(True)

        self.lbl_status.setText("Загружаю трек…")
        # обложка
        self._cover_loader = CoverLoader(song, COVER_SIZE, self.service)
        self._cover_loader.finished.connect(self._on_cover_loaded)
        self._track_worker(self._cover_loader)
        self._cover_loader.start()

        # скачиваем и конвертируем аудио в фоне; Rutube из поиска/истории
        # открываем как видео (прямой поток yt-dlp обходит рекламу плеера)
        if song.source == "archive" and song.video_id.startswith("archive:"):
            self._start_archive_play(song)
        elif (
            song.source == "rutube"
            and song.source_url
            and not _from_radio
            and self._lyrics_screen is not None
            and _find_mpv()
            and not is_existing_local_audio(song.source_url)
        ):
            self._start_rutube_video(song)
        else:
            self._start_download(song)

        # похожие треки: у каждого источника свои (YouTube API, Rutube и
        # SoundCloud - поиском по тому же источнику, без смешивания).
        # Очистку откладываем: клик может прийти из строки этого же списка.
        if song.source in ("youtube", "rutube", "soundcloud"):
            QTimer.singleShot(0, lambda s=song: self._load_related(s))
        else:
            QTimer.singleShot(0, self.list_similar.clear)

        if self._lyrics_screen is not None:
            # обложку и текст грузим всегда: панель сама покажется, когда есть что
            self._lyrics_screen.show_song(song)
            self._lyrics_screen.clear_envelope()
            self._load_screen_cover(song)
            self._load_lyrics(song.video_id if song.source == "youtube" else "")
        self._begin_play_log(song)

    def _begin_play_log(self, song: Song) -> None:
        """Фиксирует начало прослушивания в журнале (с via волны)."""
        self._finish_play_log()
        if self.__dict__.get("_sleep_ramped", False):
            self._sleep_restore_volume()  # новый трек не наследует затухание
        candidate = self._wave_candidates.get(song.video_id)
        via = getattr(candidate, "via", "") if candidate is not None else ""
        self._play_event_id = self._events.start(
            song, duration_to_ms(song.duration), via=via
        )
        self._play_log_song = song
        if song.source == "audiokniga":
            info = getattr(self, "_ak_chapters", {}).get(song.video_id)
            saved = self._ak_progress().get(info[0]) if info else None
            if (
                saved
                and len(saved) == 2
                and int(saved[0]) == info[1]
                and int(saved[1]) > 5000
            ):
                vid = song.video_id
                target = int(saved[1]) / 1000.0

                def _seek_resume(vid=vid, target=target):
                    if self.current_song and self.current_song.video_id == vid:
                        with contextlib.suppress(Exception):
                            self.player.seek(target)

                QTimer.singleShot(800, _seek_resume)
        # длинные записи продолжаем с места остановки (аудио применит seek при
        # старте файла/потока, видео — через _pending_seek_ms экрана)
        resume_ms = self._long_resume_position_for(song)
        if resume_ms:
            self._resume_position_ms = resume_ms
            self._long_resume_pending_ms = resume_ms
            log_video(f"long resume: {song.video_id} at {resume_ms} ms")
            self._schedule_long_resume_seek(song)
        self._scrobble_now_playing(song)
        self._maybe_fetch_ryd(song)

    def _finish_play_log(self, complete: bool = False) -> None:
        """Закрывает запись журнала: сколько сыграно и чем закончилось."""
        if not self._play_event_id:
            return
        played_ms = 0
        duration_ms_total = 0
        if complete:
            duration = (
                duration_to_ms(self._play_log_song.duration)
                if self._play_log_song
                else 0
            )
            duration_ms_total = duration
            played_ms = duration
            self._events.finish(self._play_event_id, duration, "complete")
            self._save_long_resume(self._play_log_song, 0, duration, clear=True)
            self._wave_feedback("complete")
        else:
            played = 0
            try:
                if (
                    self._video_active
                    and self._lyrics_screen is not None
                    and self._lyrics_screen._mpv is not None
                ):
                    played = self._lyrics_screen._mpv.position_ms()
                else:
                    played = max(0, self.player.position_ms())
            except Exception:
                played = 0
            played_ms = played
            if self._play_log_song:
                duration_ms_total = duration_to_ms(self._play_log_song.duration)
            self._events.finish(self._play_event_id, played)
            # пропуск засчитываем только по явной кнопке «Следующий/Назад»
            if self._user_switched and played < 30000:
                self._wave_feedback("skip")
            elif played >= 30000:
                self._wave_feedback("complete")
        if self._play_log_song is not None:
            self._maybe_scrobble_listen(
                self._play_log_song, played_ms / 1000.0, duration_ms_total / 1000.0
            )
            self._save_ak_progress(self._play_log_song, played_ms)
            self._save_long_resume(self._play_log_song, played_ms, duration_ms_total)
        self._user_switched = False
        self._play_event_id = 0
        self._play_log_song = None

    def _track_worker(self, worker) -> None:
        """Держит ссылки на работающие потоки: иначе GC убьёт QThread на ходу."""
        self._bg_workers = [w for w in self._bg_workers if not w.isFinished()]
        self._bg_workers.append(worker)

    def _start_download(self, song: Song) -> None:
        if self._should_play_video(song):
            self._start_video_download(song)
            return
        self._start_audio(song)

    def _start_audio(self, song: Song) -> None:
        if song.source in ("radio", "url", "audiokniga") and song.source_url:
            if self.player.play_stream(song.source_url):
                self._schedule_long_resume_seek(song)
                self._current_file = song.source_url
                self._set_play_icon(True)
                self.lbl_status.setText(
                    "Аудиокнига играет"
                    if song.source == "audiokniga"
                    else "Радио играет"
                )
            else:
                self.lbl_status.setText("Не удалось включить радио")
            return
        if not self.player.available():
            self.lbl_status.setText("pygame не установлен — откройте в браузере")
            return
        self._download_worker = DownloadWorker(
            song,
            str(_audio_cache_dir()) if self._mpv_audio else self._audio_dir,
            profile=self._audio_profile,
            original=self._mpv_audio,
        )
        self._download_worker.finished.connect(self._on_download_done)
        self._track_worker(self._download_worker)
        self._download_worker.start()

    def _retry_download_later(self, video_id: str) -> None:
        """Отложенный повтор после бот-стены: только если трек всё ещё текущий."""
        if self.current_song and self.current_song.video_id == video_id:
            self._start_download(self.current_song)

    def _on_download_done(self, result) -> None:
        video_id, path, error = result
        # пользователь мог успеть переключить трек
        if not self.current_song or self.current_song.video_id != video_id:
            return
        if error or not path:
            song = self.current_song
            # 1) одна повторная загрузка; при бот-стене - с задержкой:
            # немедленный повтор ту же стену и получит
            if video_id not in self._dl_retry_tried and song.source in (
                "youtube",
                "soundcloud",
                "rutube",
            ):
                self._dl_retry_tried.add(video_id)
                if _is_bot_wall_error(error):
                    self.lbl_status.setText(
                        "YouTube отклонил запрос — повтор через 15 секунд…"
                    )
                    log_video(f"download bot-wall delayed retry: {video_id}")
                    QTimer.singleShot(
                        15000, lambda vid=video_id: self._retry_download_later(vid)
                    )
                else:
                    self.lbl_status.setText("Загрузка не удалась — пробую ещё раз…")
                    log_video(f"download retry once: {video_id}")
                    self._start_download(song)
                return
            # 2) прямой поток вместо загрузки (Rutube/SoundCloud)
            if (
                song.source in ("rutube", "soundcloud")
                and song.source_url
                and video_id not in self._direct_fallback_tried
                and self._lyrics_screen is not None
            ):
                self._direct_fallback_tried.add(video_id)
                log_video(f"download failed -> direct stream: {video_id}")
                self._start_rutube_video(song)
                return
            # волна/радио-очередь: мёртвый трек пропускаем, а не стопорим поток
            if getattr(self, "_wave_enabled", False) or getattr(
                self, "_radio_enabled", False
            ):
                self._fail_streak = getattr(self, "_fail_streak", 0) + 1
                log_video(
                    f"autoskip failed track {video_id} streak={self._fail_streak}"
                )
                if self._fail_streak <= 12:
                    self._next()
                    return
            reason = (str(error or "").splitlines() or [""])[0][:80]
            self.lbl_status.setText(
                f"Не удалось загрузить: {reason}"
                if reason
                else "Не удалось загрузить — откройте в браузере"
            )
            self._set_play_icon(False)
            return
        self._fail_streak = 0
        self._current_file = path
        if self._video_active:
            # видео уже играет - не запускаем второй поток
            log_video("audio ready but video active - skip audio")
            return
        if self.player.play_file(path):
            self._set_play_icon(True)
            resumed_ms = self._apply_long_resume_audio()
            self.lbl_status.setText(
                f"Продолжаю с {format_duration(resumed_ms / 1000.0)}"
                if resumed_ms
                else "Играет"
            )
        else:
            self.lbl_status.setText("Ошибка воспроизведения")
            self._set_play_icon(False)
        if (
            self._lyrics_screen is not None
            and self._lyrics_screen.isVisible()
            and self.current_song
        ):
            self._start_envelope(self.current_song.video_id, path)

    def _on_cover_loaded(self, result) -> None:
        video_id, image = result
        # старая загрузка не должна перетирать обложку нового трека
        if not self.current_song or self.current_song.video_id != video_id:
            return
        try:
            pixmap = QPixmap.fromImage(image) if image is not None else None
            if pixmap is not None and not pixmap.isNull():
                self.lbl_cover.setPixmap(pixmap)
                self.lbl_cover.setText("")
            else:
                self.lbl_cover.setPixmap(draw_icon("note", 32, "#666"))
                self.lbl_cover.setStyleSheet("border-radius:8px; background:#222;")
                self.lbl_cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        except RuntimeError:
            pass  # виджет уже удалён (закрытие окна) — обложка не нужна

    def _load_related(self, song: Song) -> None:
        self.list_similar.clear()
        if self._lyrics_screen is not None:
            self._lyrics_screen.set_similar_songs([])
        self.lbl_status.setText("Подбираю похожие…")
        self._related_worker = RelatedWorker(self.service, song)
        self._related_worker.finished.connect(self._on_related_done)
        self._track_worker(self._related_worker)
        self._related_worker.start()

    def _on_related_done(self, result) -> None:
        video_id, payload = result
        if not self.current_song or self.current_song.video_id != video_id:
            return  # ответ по старому треку
        if isinstance(payload, Exception):
            self._radio_waiting = False
            self.lbl_status.setText("Похожие недоступны")
            return
        filtered = self._filter_recommendations(payload)
        self.list_similar.clear()
        for s in filtered:
            self.list_similar.add_song(s)
        if self._lyrics_screen is not None:
            self._lyrics_screen.set_similar_songs(filtered)
        if self.lbl_status.text() == "Подбираю похожие…":
            self.lbl_status.setText("Готово")
        # радио ждало похожие для текущего трека
        if self._radio_enabled and self._radio_waiting:
            self._radio_waiting = False
            self._play_next_radio(refetch=False)

    def _set_play_icon(self, playing: bool) -> None:
        set_button_icon(self.btn_play, "pause" if playing else "play", 26, "#111111")

    def _set_like_icon(self, liked: bool) -> None:
        set_button_icon(
            self.btn_like,
            "heart_filled" if liked else "heart",
            18,
            "#ff2d55" if liked else "#ffffff",
        )

    def _toggle_play(self) -> None:
        if not self.current_song:
            return
        if self._video_active and self._lyrics_screen is not None:
            playing = self._lyrics_screen.toggle_video_pause()
            self._set_play_icon(playing)
            return
        if self.current_song.source == "radio" and self.current_song.source_url:
            if self.player.is_playing:
                self._clear_prefetch()
                self.player.stop()
                self._finish_play_log()
                self._set_play_icon(False)
                self.lbl_status.setText("Радио на паузе")
            else:
                self._start_download(self.current_song)
            return
        if self.player.is_playing:
            self.player.toggle_pause()
            self._set_play_icon(False)
            return
        if self.player.paused:
            self.player.toggle_pause()
            self._set_play_icon(True)
            return
        if self.current_song.source == "radio" and self.current_song.source_url:
            # радио после остановки включаем заново
            self._start_download(self.current_song)
            return
        # есть уже загруженный файл — играем его
        if (
            self._current_file
            and Path(self._current_file).exists()
            and self.player.play_file(self._current_file)
        ):
            self._set_play_icon(True)
            self.lbl_status.setText("Играет")
            return
        # иначе качаем трек заново
        self.lbl_status.setText("Загружаю трек…")
        self._set_play_icon(True)
        self._start_download(self.current_song)

    def _local_step(self, delta: int) -> bool:
        """Переход по локальной папке (музыка или видео), без чужих источников."""
        if (
            self._local_video_queue
            and self.current_song
            and self.current_song.video_id.startswith("localvideo:")
        ):
            self._play_local_video_at(self._local_video_index + delta)
            return True
        if (
            self._local_queue
            and self.current_song
            and self.current_song.source == "local"
        ):
            self._play_local_at(self._local_index + delta)
            return True
        return False

    def _play_local_at(self, index: int) -> None:
        if not self._local_queue:
            return
        import random

        if self._shuffle and len(self._local_queue) > 1:
            choices = [
                i for i in range(len(self._local_queue)) if i != self._local_index
            ]
            index = random.choice(choices)
        index %= len(self._local_queue)
        self._play_song(self._local_queue[index], _push_back=False)

    def _play_local_video_at(self, index: int) -> None:
        if not self._local_video_queue:
            return
        index %= len(self._local_video_queue)
        self._local_video_index = index
        path = self._local_video_queue[index]
        self._save_current_local_video_resume()  # предыдущий фильм — с его позиции
        self._long_resume_pending_ms = 0
        # не оставляем играть музыку/поток под видео
        self._finish_play_log()
        self._clear_prefetch()
        with contextlib.suppress(Exception):
            self.player.stop()
        song = Song(
            video_id=f"localvideo:{path}",
            title=Path(path).stem,
            artists=Path(path).parent.name or "Локальное видео",
            source="local",
            source_url=path,
        )
        self.current_song = song
        resume_ms = self._long_resume_position_for(song)
        if resume_ms:
            self._resume_position_ms = resume_ms
            self._long_resume_pending_ms = resume_ms
            log_video(f"long resume local video: {path} at {resume_ms} ms")
        self.lbl_now_title.setStyleSheet("color:#fff; font-weight:700; font-size:14px;")
        self.lbl_now_title.setText(song.title)
        self.lbl_now_artists.setText(song.artists or "Локальное видео")
        self.lbl_now_album.setText("")
        self.lbl_cover.setPixmap(draw_icon("note", 28, "#666"))
        self._set_play_icon(True)
        self._remember_played(song)
        self.list_results.set_playing(song.video_id)
        self._show_inline_info(song)
        self._prepare_local_video(path)
        self._maybe_autocrop(path)

    def _replay_current(self) -> None:
        """Повтор текущего трека (режим «один»)."""
        if self._video_active and self._lyrics_screen is not None:
            engine = self._lyrics_screen._mpv
            if engine is not None:
                engine.seek(0.0)
                engine.play()
            return
        if self._current_file and Path(self._current_file).exists():
            if self.player.play_file(self._current_file):
                self._set_play_icon(True)
                return
        if self.current_song:
            self._play_song(self.current_song, _push_back=False)

    def _prev(self) -> None:
        self._user_switched = True
        if self._iptv_step(-1):
            return
        if self._station_step(-1):
            return
        if self._local_step(-1):
            return
        if self._downloaded_only_enabled():
            self._downloaded_step(-1)
            return
        if not getattr(self, "_radio_enabled", False) and self._list_step(-1):
            return
        while self._back_stack:
            song = self._back_stack.pop()
            if not self.current_song or song.video_id != self.current_song.video_id:
                self._play_song(song, _push_back=False)
                return
        self.lbl_status.setText("Предыдущего трека нет")

    def _take_next_similar(self) -> Optional[Song]:
        while self.list_similar.count():
            item = self.list_similar.item(0)
            row = self.list_similar.itemWidget(item)
            self.list_similar.takeItem(0)
            song = getattr(row, "song", None)
            if row is not None:
                from PyQt6 import sip

                row.hide()
                row.setParent(None)
                sip.delete(row)
            if not isinstance(song, Song):
                continue
            # не перезапускаем текущий трек
            if self.current_song and song.video_id == self.current_song.video_id:
                continue
            blocked_check = getattr(self, "_artist_blocked", None)
            if callable(blocked_check) and blocked_check(song):
                continue
            return song
        return None

    def _list_candidates(self) -> list:
        """Списки-претенденты для Next/Prev в порядке приоритета:
        контекст запуска (подборка), видимые результаты, домашняя подборка."""
        out = []
        ctx = self.__dict__.get("_play_context_songs")
        if ctx:
            out.append(list(ctx))
        for lst in (
            self.__dict__.get("list_results"),
            self.__dict__.get("home_list"),
        ):
            if lst is None:
                continue
            try:
                out.append(list(lst.songs()))
            except Exception:
                continue
        return out

    def _current_in_list(self) -> bool:
        """Текущий трек есть в контексте запуска или видимых списках."""
        if not self.current_song:
            return False
        return any(
            any(s.video_id == self.current_song.video_id for s in songs)
            for songs in self._list_candidates()
        )

    def _list_step(self, delta: int) -> bool:
        """Следующий/предыдущий по контексту запуска и видимым спискам.

        Подборка Rutube живёт в home_list, поиск/библиотека - в
        list_results, а контекст запуска запоминается в _play_song:
        стрелки идут по нему и не берут «похожие» чужого источника.
        """
        if not self.current_song:
            return False
        songs = []
        index = -1
        for cand in self._list_candidates():
            pos = next(
                (
                    i
                    for i, s in enumerate(cand)
                    if s.video_id == self.current_song.video_id
                ),
                -1,
            )
            if pos >= 0:
                songs, index = cand, pos
                break
        if index < 0:
            return False
        if index < 0 or len(songs) < 2:
            return False
        if getattr(self, "_shuffle", False):
            import random

            target = random.choice([i for i in range(len(songs)) if i != index])
        else:
            target = index + delta
            if target < 0 or target >= len(songs):
                return False
        self._play_song(songs[target])
        return True

    def _downloaded_only_enabled(self) -> bool:
        """Режим «Только загруженные»: переходы и волна — лишь по аудио-кэшу."""
        try:
            value = self.settings.value("downloaded_only", "false")
        except Exception:
            return False
        return str(value or "false").lower() in ("true", "1", "yes")

    def _downloaded_songs_now(self) -> list:
        events = getattr(self, "_events", None)
        return downloaded_songs(events_db=getattr(events, "path", None) or None)

    def _downloaded_step(self, delta: int, *, stopped: bool = False) -> bool:
        """Шаг по загруженным. True — обработано (в т.ч. конец списка)."""
        song = downloaded_neighbor(
            self._downloaded_songs_now(), getattr(self, "current_song", None), delta
        )
        if song is None:
            self.lbl_status.setText(
                "Загруженные закончились"
                if delta > 0
                else "Загруженные: предыдущий нет"
            )
            if stopped:
                self._set_play_icon(False)
            return True
        self._play_song(song, _push_back=False, _from_radio=True)
        return True

    def _set_downloaded_only(self, enabled: bool) -> None:
        self.settings.setValue("downloaded_only", "true" if enabled else "false")
        log_video(f"downloaded_only={enabled}")
        if enabled:
            count = len(self._downloaded_songs_now())
            self.lbl_status.setText(
                f"Только загруженные: {count} треков — играю без сети и дозагрузки"
                if count
                else "Только загруженные: кэш пуст — нечего играть"
            )
            self._clear_prefetch()
        else:
            self.lbl_status.setText("Режим «Только загруженные» выключен")

    def _next(self) -> None:
        self._user_switched = True
        if self._repeat == 2 and self.current_song:
            self._replay_current()
            return
        if self._iptv_step(1):
            return
        if self._station_step(1):
            return
        if self._local_step(1):
            return
        if self._downloaded_only_enabled():
            self._downloaded_step(1)
            return
        # Явный контекст списка (подборка/поиск/библиотека) важнее подсказок
        # другого источника: не смешиваем Rutube с YouTube-похожими.
        # Радио-режим - исключение: там ведёт радио-очередь.
        in_list = self._current_in_list()
        if in_list and not getattr(self, "_radio_enabled", False):
            if self._list_step(1):
                return
            # конец списка: не прыгаем в чужие источники
            self.lbl_status.setText("Нет следующего трека")
            return
        # сначала очередь радио/микса, потом похожие
        song = self._take_next_from_radio_queue() or self._take_next_similar()
        if song:
            self._play_song(song, _from_radio=True)
            # подгружаем ещё, если очередь почти пуста
            if (
                self._radio_enabled
                and len(self._radio_queue) < 5
                and not self._sleep_queue_mode()
            ):
                self._refill_radio_queue_async()
        else:
            if self._list_step(1):
                return
            if (
                self._radio_enabled
                and self.current_song
                and not self._sleep_queue_mode()
            ):
                self._radio_waiting = True
                self._refill_radio_queue_async()
            elif (
                self._repeat == 1 and self._local_queue and not self._sleep_queue_mode()
            ):
                self._play_local_at(0)
            else:
                self.lbl_status.setText("Нет следующего трека")

    # ----- радио -----
    def _toggle_radio(self, checked: bool) -> None:
        self._radio_enabled = checked
        if checked:
            self.lbl_status.setText("Радио включено")
            # если есть сохранённые затравки — строим из них; иначе из текущего трека
            if self._radio_seeds and not self._radio_queue:
                self._start_radio_from_seeds(list(self._radio_seeds))
            elif (
                self.current_song
                and self.list_similar.count() == 0
                and not self._radio_queue
            ):
                self._radio_waiting = True
                self._load_related(self.current_song)
        else:
            self._radio_waiting = False
            self.lbl_status.setText("Радио выключено")

    def _wave_settings(self):
        return wave_engine.WaveSettings(
            novelty=self._wave_novelty,
            mood_tags=tuple(self._wave_mood),
        )

    def _ensure_wave(self):
        if self._wave is None:
            profile = wave_engine.TasteProfile.from_db(
                self._events.path, normalize=normalize_artist
            )
            self._wave = wave_engine.Wave(
                profile,
                [
                    WaveSourceWrapper(wave_engine.YouTubeMixSource(), normalize_artist),
                    WaveSourceWrapper(wave_engine.RutubeSource(), normalize_artist),
                    WaveSourceWrapper(
                        wave_engine.RadioBrowserSource(), normalize_artist
                    ),
                ],
                self._wave_settings(),
                timeout=30.0,
            )
        return self._wave

    def _on_novelty_changed(self, value: int) -> None:
        self._wave_novelty = value / 100.0
        self.settings.setValue("wave_novelty", self._wave_novelty)
        if self._wave is not None:
            self._wave.settings.novelty = self._wave_novelty
        self._reset_wave_queue()

    def _toggle_wave_mood(self, tag: str, enabled: bool) -> None:
        if enabled and tag not in self._wave_mood:
            self._wave_mood.append(tag)
        elif not enabled and tag in self._wave_mood:
            self._wave_mood.remove(tag)
        self.settings.setValue("wave_mood", ",".join(self._wave_mood))
        if self._wave is not None:
            self._wave.settings.mood_tags = tuple(self._wave_mood)
        self._reset_wave_queue()

    def _reset_wave_queue(self) -> None:
        """Смена настроения/новизны: будущее очереди пересобирается заново."""
        if not self._wave_enabled:
            return
        self._radio_queue.clear()
        self._clear_prefetch()
        if not self._video_active:
            self.lbl_status.setText("Моя волна: обновляю подборку…")
        self._refill_wave_async()

    def _start_wave(self, sources: Optional[set] = None) -> None:
        """Включает «Мою волну»: очередь наполняется из wave_engine.

        sources ограничивает источники (например, {"rutube"}).
        """
        wave = self._ensure_wave()
        wave.settings.sources = frozenset(sources) if sources else None
        self._wave_enabled = True
        self._radio_enabled = True
        self.btn_radio.blockSignals(True)
        self.btn_radio.setChecked(True)
        self.btn_radio.blockSignals(False)
        self._radio_queue.clear()
        if self._downloaded_only_enabled():
            # волна только из кэша: очередь видна в библиотеке, играет сосед по списку
            self._radio_queue.extend(self._downloaded_songs_now())
            self._clear_prefetch()
            self.lbl_status.setText("Волна: только загруженные")
            self._play_next_radio(refetch=False)
            return
        self._radio_waiting = True  # первый готовый трек запустится сам
        self._clear_prefetch()
        self.lbl_status.setText(
            "Волна Rutube: собираю треки…" if sources else "Моя волна: собираю треки…"
        )
        self._refill_wave_async()

    def _refill_wave_async(self) -> None:
        if self._wave_worker is not None and self._wave_worker.isRunning():
            return
        wave = self._ensure_wave()
        self._wave_worker = WaveWorker(wave, 8)
        self._wave_worker.finished.connect(self._on_wave_ready)
        self._track_worker(self._wave_worker)
        self._wave_worker.start()

    def _on_wave_ready(self, result) -> None:
        if isinstance(result, Exception) or not result:
            self.lbl_status.setText("Не удалось собрать волну — играю из понравившихся")
            self._wave_fallback()
            return
        added = 0
        for candidate in result:
            song = song_from_wave_candidate(candidate)
            if song is None or self._artist_blocked(song):
                continue
            self._wave_candidates[song.video_id] = candidate
            self._radio_queue.append(song)
            added += 1
            # отладочный лог: потом по нему видно, какие запросы дают пропуски
            log_wave(
                f"pick {candidate.track_id} via={getattr(candidate, 'via', '')} "
                f"score={candidate.score:.2f} reason={candidate.reason}"
            )
        log_wave(f"added {added} tracks")
        if self._radio_waiting and not self._video_active and self._radio_queue:
            self._radio_waiting = False
            self._play_next_radio(refetch=False)
        elif added == 0 and not self._radio_queue:
            self.lbl_status.setText("Волна: пока нет новых треков")
        if self._view == "library" and self._library_category == "wave":
            self._show_library("wave")

    def _wave_fallback(self) -> None:
        """Волна не собралась: играем перемешанное из понравившихся."""
        if self._wave is not None and self._wave.settings.sources == frozenset(
            {"rutube"}
        ):
            self.lbl_status.setText(
                "Волна Rutube: ничего не нашлось, попробуйте ещё раз"
            )
            return
        if not self._liked_songs:
            self.lbl_status.setText("Волна: нет данных для подбора")
            return
        import random

        if len(self._liked_songs) < 5:
            self.lbl_status.setText("Поставьте лайки, чтобы волна лучше вас узнала")
        ids = [s.video_id for s in self._liked_songs]
        # идём по перемешанному списку без повторов, пока он не кончится
        pool = [i for i in self._fallback_cycle if i in ids]
        if not pool:
            pool = ids[:]
            random.shuffle(pool)
            current = self.current_song.video_id if self.current_song else None
            if len(pool) > 1 and pool[0] == current:
                pool.append(pool.pop(0))
        picked = pool.pop(0)
        self._fallback_cycle = pool
        song = next(s for s in self._liked_songs if s.video_id == picked)
        self._radio_queue.append(song)
        if not self._video_active:
            self._play_next_radio(refetch=False)

    def _show_wave_reason(self, song: Song) -> None:
        """Показывает, почему волна выбрала этот трек."""
        if not self._wave_enabled:
            return
        candidate = self._wave_candidates.get(song.video_id)
        reason = getattr(candidate, "reason", "") if candidate is not None else ""
        if reason:
            self.lbl_now_album.setText(f"Моя волна · {reason}")

    def _wave_feedback(self, action: str) -> None:
        if not self._wave_enabled or self._wave is None or not self.current_song:
            return
        candidate = self._wave_candidates.get(self.current_song.video_id)
        if candidate is None:
            return
        try:
            self._wave.feedback(candidate, action)
        except Exception:
            return
        log_wave(f"feedback {action} {self.current_song.video_id}")

    def _refill_radio_queue_async(self) -> None:
        if not self._radio_enabled:
            return
        if self._wave_enabled:
            self._refill_wave_async()
            return
        if (
            getattr(self, "_radio_refill_worker", None)
            and self._radio_refill_worker.isRunning()
        ):
            return
        exclude = {s.video_id for s in self._radio_queue}
        if self.current_song:
            exclude.add(self.current_song.video_id)
        seeds = list(self._radio_seeds)
        if not seeds and self.current_song:
            seeds = [
                RadioSeed(
                    kind="song",
                    seed_id=self.current_song.video_id,
                    title=self.current_song.title,
                    subtitle=self.current_song.artists,
                )
            ]
        if not seeds:
            return
        self._radio_refill_worker = RadioBuildWorker(
            self.service, seeds, limit=40, exclude_ids=exclude
        )
        self._track_worker(self._radio_refill_worker)
        self._radio_refill_worker.finished.connect(self._on_radio_refilled)
        self._radio_refill_worker.start()

    def _on_radio_refilled(self, result) -> None:
        if isinstance(result, Exception):
            self._radio_waiting = False
            return
        songs = self._filter_recommendations(
            [s for s in result if isinstance(s, Song) and s.video_id]
        )
        existing = {s.video_id for s in self._radio_queue}
        if self.current_song:
            existing.add(self.current_song.video_id)
        for song in songs:
            if song.video_id not in existing:
                self._radio_queue.append(song)
                existing.add(song.video_id)
        if self._radio_waiting and not self._video_active:
            self._radio_waiting = False
            self._play_next_radio(refetch=False)

    def _clear_prefetch(self) -> None:
        self._prefetched_song = None
        self._prefetched_file = None
        self._prefetch_worker = None
        self._prefetch_gen += 1
        if hasattr(self.player, "clear_playlist"):
            self.player.clear_playlist()

    def _maybe_prefetch_next(self) -> None:
        """За 25 с до конца ставит следующий трек радио в плейлист mpv."""
        if not self._mpv_audio or self._video_active:
            return
        if self._prefetched_song is not None or self._prefetch_worker is not None:
            return
        if not self._radio_enabled or not self._radio_queue:
            return
        if not self.player.is_playing or self.player.paused:
            return
        duration = self.player.duration_ms()
        position = self.player.position_ms()
        if duration <= 0 or position <= 0:
            return
        remaining = duration - position
        if remaining > 25000 or remaining < 1500:
            return
        candidate = self._radio_queue[0]
        if candidate.source == "radio" and candidate.source_url:
            self._on_prefetch_done((candidate.video_id, candidate.source_url, None))
            return
        self.lbl_status.setText("Готовлю следующий трек…")
        self._prefetch_worker = DownloadWorker(
            candidate,
            str(_audio_cache_dir()) if self._mpv_audio else self._audio_dir,
            profile=self._audio_profile,
            original=self._mpv_audio,
        )
        gen = self._prefetch_gen
        self._prefetch_worker.finished.connect(
            lambda result, g=gen: self._on_prefetch_done(result, g)
        )
        self._track_worker(self._prefetch_worker)
        self._prefetch_worker.start()

    def _on_prefetch_done(self, result, gen: int = -1) -> None:
        if gen != self._prefetch_gen:
            # пока качали, трек сменили/остановили - не вставляем в новый плейлист
            log_video("prefetch discarded (generation changed)")
            return
        video_id, path, error = result
        self._prefetch_worker = None
        if not self.current_song or not self._radio_enabled:
            return
        if not self._radio_queue or self._radio_queue[0].video_id != video_id:
            return
        if error or not path:
            log_video(f"prefetch failed {video_id}: {error}")
            return
        if hasattr(self.player, "preload_next") and self.player.preload_next(path):
            self._prefetched_song = self._radio_queue[0]
            self._prefetched_file = path
            log_video(f"prefetched next track {video_id}")

    def _on_mpv_track_started(self, index: int) -> None:
        """mpv сам перешёл к предзагруженному треку - подхватываем его."""
        if self._prefetched_song is None or index <= 0:
            return
        song = self._prefetched_song
        path = self._prefetched_file or ""
        self._prefetched_song = None
        self._prefetched_file = None
        if self._sleep_track_completed():
            self._finish_play_log(complete=True)
            self._expire_sleep_timer()
            return
        if self._radio_queue and self._radio_queue[0].video_id == song.video_id:
            self._radio_queue.pop(0)
        self._finish_play_log(complete=True)
        self.current_song = song
        for _song_list in (self.list_results, self.list_similar):
            _song_list.set_playing(song.video_id)
        song.liked = song.video_id in self._liked_ids()
        self._set_like_icon(song.liked)
        self.lbl_now_title.setStyleSheet("color:#fff; font-weight:700; font-size:14px;")
        self.lbl_now_title.setText(song.title)
        self.lbl_now_artists.setText(song.artists or "—")
        self.lbl_now_album.setText(song.album or "")
        self.lbl_now_album.setToolTip("")
        self._set_play_icon(True)
        self._show_wave_reason(song)
        self._show_inline_info(song)
        self.lbl_status.setText("Играет")
        self._remember_played(song)
        self._cover_loader = CoverLoader(song, COVER_SIZE, self.service)
        self._cover_loader.finished.connect(self._on_cover_loaded)
        self._cover_loader.start()
        if self._lyrics_screen is not None:
            self._lyrics_screen.show_song(song)
            self._load_screen_cover(song)
            self._load_lyrics(song.video_id)
            if path:
                self._start_envelope(song.video_id, path)
        if (
            self._radio_enabled
            and len(self._radio_queue) < 5
            and not self._sleep_queue_mode()
        ):
            self._refill_radio_queue_async()
        self._begin_play_log(song)

    def _on_stream_metadata(self, title: str) -> None:
        """Что сейчас в эфире (icy-title); название станции остаётся сверху."""
        if not self.current_song or self.current_song.source != "radio":
            return
        self.lbl_now_title.setText(self.current_song.title)
        self.lbl_now_artists.setText(self.current_song.artists or "Интернет-радио")
        self.lbl_now_album.setText(f"В эфире: {title}")

    def _check_track_end(self) -> None:
        self._drain_ryd()
        self._maybe_skip_sb()
        self._guard_foreign_audio()
        self._ensure_selected_audio()
        if self._video_active:
            self._was_playing = False
            return
        self._maybe_prefetch_next()
        playing = self.player.is_playing
        if self._was_playing and not playing and not self.player.paused:
            is_radio = bool(self.current_song and self.current_song.source == "radio")
            if is_radio:
                # поток радио оборвался (станция умерла/сеть)
                self._set_play_icon(False)
                self.lbl_status.setText("Радио остановилось")
            elif self._sleep_track_completed() or (
                self._sleep_queue_mode() and not self._sleep_has_finite_next()
            ):
                # таймер сна по трекам/очереди: естественный конец — дальше не идём
                self._finish_play_log()
                self._expire_sleep_timer()
            elif self._radio_enabled:
                self._play_next_radio()
        self._was_playing = playing

    def _play_next_radio(self, refetch: bool = True) -> None:
        if self._downloaded_only_enabled():
            self._downloaded_step(1, stopped=True)
            return
        song = self._take_next_from_radio_queue() or self._take_next_similar()
        if song:
            self._play_song(song, _from_radio=True)
            if (
                self._radio_enabled
                and len(self._radio_queue) < 5
                and not self._sleep_queue_mode()
            ):
                self._refill_radio_queue_async()
            return
        if refetch and self.current_song:
            self._radio_waiting = True
            self._refill_radio_queue_async()
        elif not refetch:
            self.lbl_status.setText("Радио: похожие треки не найдены")

    def _save_share_card(self, payload: dict) -> None:
        """Диалог сохранения PNG-карточки; рендер — в фоне (обложка тянется по сети)."""
        from PyQt6.QtWidgets import QFileDialog

        payload = dict(payload or {})
        default = str(
            Path.home()
            / "Documents"
            / share_card_default_name(
                str(payload.get("kind") or "song"), str(payload.get("title") or "")
            )
        )
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Сохранить карточку", default, "PNG (*.png)"
        )
        if not chosen:
            return
        self.lbl_status.setText("Создаю картинку…")
        worker = ShareCardWorker(payload, chosen)
        self._share_card_worker = worker
        worker.finished.connect(self._on_share_card_done)
        self._track_worker(worker)
        worker.start()

    def _on_share_card_done(self, result) -> None:
        path, error = (
            result
            if isinstance(result, tuple) and len(result) == 2
            else ("", str(result))
        )
        if error:
            self.lbl_status.setText(f"Карточка не создана: {str(error)[:80]}")
        else:
            self.lbl_status.setText(f"Карточка сохранена: {path}")
        log_video(f"share card: path={path} error={error}")

    def _on_row_action(self, song: Song, action: str) -> None:
        """Действия из «⋮»-меню строки трека."""
        if action == "like":
            song.liked = not song.liked
            self._liked_songs = set_liked_in_list(self._liked_songs, song, song.liked)
            self._save_liked_songs()
            self._events.add(song, "like" if song.liked else "unlike")
            self._schedule_library_sync()
            if self.current_song and self.current_song.video_id == song.video_id:
                self._set_like_icon(song.liked)
                self.btn_like.setToolTip(
                    "В понравившихся" if song.liked else "Нравится"
                )
            self.lbl_status.setText("В понравившихся" if song.liked else "")
        elif action == "queue":
            self._radio_queue.insert(0, song)
            self.lbl_status.setText("Добавлено в очередь")
        elif action == "artist":
            self._goto_artist(song)
        elif action == "subscribe":
            self._toggle_author_subscription(song)
        elif action == "info":
            self._show_info(song)
        elif action == "copy":
            link = song.source_url or (
                f"https://music.youtube.com/watch?v={song.video_id}"
                if song.source == "youtube"
                else ""
            )
            if link:
                QApplication.clipboard().setText(link)
                self.lbl_status.setText("Ссылка скопирована")
            else:
                self.lbl_status.setText("У трека нет ссылки")
        elif action == "block_artist":
            artist_name = first_artist_name(song)
            if artist_name:
                added = self._toggle_blocked_artist(artist_name)
                self.lbl_status.setText(
                    f"Автор «{artist_name}» заблокирован: убран из ленты, радио и волны"
                    if added
                    else f"Автор «{artist_name}» разблокирован"
                )
        elif action == "hide":
            song.disliked = True
            if song.video_id not in self._disliked_ids():
                self._disliked_songs.insert(0, song)
                self._save_disliked_songs()
            self.lbl_status.setText("Скрыт из рекомендаций")
        elif action in ("share", "share_song", "share_album", "share_artist"):
            kind = {
                "share_album": "album",
                "share_artist": "artist",
            }.get(action, "song")
            self._save_share_card(share_card_payload(song, kind))
        elif action == "download":
            if self.current_song and self.current_song.video_id == song.video_id:
                self._save_current_media()
            else:
                self.lbl_status.setText("Скачать можно только текущий трек")

    def _toggle_like(self) -> None:
        if not self.current_song:
            return
        song = self.current_song
        song.liked = not song.liked
        if song.liked and song.disliked:
            song.disliked = False
            self._disliked_songs = [
                s for s in self._disliked_songs if s.video_id != song.video_id
            ]
            self._save_disliked_songs()
            self.btn_dislike.setChecked(False)
        self._liked_songs = set_liked_in_list(self._liked_songs, song, song.liked)
        self._save_liked_songs()
        self._events.add(song, "like" if song.liked else "unlike")
        self._schedule_library_sync()
        self._wave_feedback("like" if song.liked else "unlike")
        self._set_like_icon(song.liked)
        # подпись - в тултип, чтобы не выбиваться из минимализма плеера
        self.btn_like.setToolTip("В понравившихся" if song.liked else "Нравится")
        if getattr(self, "_showing_liked", False):
            self._show_liked()
        if self._view == "library":
            self._show_library(self._library_category)

    def _show_undo(self, label: str, action) -> None:
        self._undo_action = action
        self.btn_undo.setText(f"Отменить: {label}")
        self.btn_undo.show()
        self._undo_timer.start()

    def _hide_undo(self) -> None:
        self._undo_action = None
        self.btn_undo.hide()

    def _run_undo(self) -> None:
        action = self._undo_action
        self._undo_timer.stop()
        self._hide_undo()
        if action is not None:
            action()

    def _undo_dislike(self, song: Song) -> None:
        song.disliked = False
        self._disliked_songs = [
            s for s in self._disliked_songs if s.video_id != song.video_id
        ]
        self._save_disliked_songs()
        self._events.add(song, "undislike")
        self._schedule_library_sync()
        self._wave_feedback("undislike")
        self._play_song(song, _push_back=False)

    def _toggle_dislike(self) -> None:
        if not self.current_song:
            return
        song = self.current_song
        song.disliked = not song.disliked
        if song.disliked and song.liked:
            song.liked = False
            self._liked_songs = [
                s for s in self._liked_songs if s.video_id != song.video_id
            ]
            self._save_liked_songs()
            self._set_like_icon(False)
        self._disliked_songs = [
            s for s in self._disliked_songs if s.video_id != song.video_id
        ]
        if song.disliked:
            self._disliked_songs.insert(0, song)
        self._save_disliked_songs()
        self._events.add(song, "dislike" if song.disliked else "undislike")
        self._schedule_library_sync()
        self._wave_feedback("dislike" if song.disliked else "undislike")
        self.btn_dislike.setChecked(song.disliked)
        self.lbl_status.setText("Больше не рекомендую" if song.disliked else "")
        if song.disliked and (self.player.is_playing or self._video_active):
            # сразу переключаем, но даём шанс передумать
            self._next()
            self._show_undo("дизлайк", lambda s=song: self._undo_dislike(s))
        if self._view == "library":
            self._show_library(self._library_category)

    # ----- локальные файлы и радио -----
    def _open_local_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Папка с музыкой")
        if not folder:
            return
        files = scan_audio_files(folder)
        self._showing_liked = False
        self.lbl_results.setText(f"Локальные файлы: {len(files)}")
        self.list_results.clear()
        if not files:
            self.lbl_status.setText("В папке нет аудиофайлов")
            return
        self.lbl_status.setText("")
        songs = [
            Song(
                video_id=f"local:{file_path}",
                title=file_path.stem,
                artists=file_path.parent.name or "Локально",
                source="local",
                source_url=str(file_path),
            )
            for file_path in files
        ]
        self._local_queue = songs
        self._local_index = 0
        for song in songs:
            self.list_results.add_song(song)
        # фоновая проба громкости для двухпроходной нормализации
        self._local_loud_worker = LocalLoudnessWorker(
            [str(p) for p in files], has_video=False
        )
        self._local_loud_worker.done.connect(lambda _r: self._refresh_mpv_audio())
        self._track_worker(self._local_loud_worker)
        self._local_loud_worker.start()

    def _open_radio_stations(self) -> None:
        dlg = RadioStationsDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        station = dlg.station()
        if not station:
            return
        self._set_station_queue(
            [(st["name"], st["url"]) for st in dlg.stations()],
            station["url"],
        )
        song = Song(
            video_id=f"radio:{station['name']}",
            title=station["name"],
            artists=station.get("country") or "Интернет-радио",
            thumbnail=station.get("favicon") or None,
            source="radio",
            source_url=station["url"],
        )
        self._play_song(song)

    def _open_video_from_main(self) -> None:
        self._open_lyrics_screen()
        screen = self._lyrics_screen
        if screen is None:
            return
        if not screen.btn_video.isChecked():
            screen.btn_video.setChecked(True)
        else:
            screen.raise_()

    # ----- видео 1080p -----
    def _should_play_video(self, song: Song) -> bool:
        return (
            self._video_enabled
            and song.source == "youtube"
            and self._lyrics_screen is not None
            and self._lyrics_screen.isVisible()
            # аудиофайл из «Загруженных» играем как музыку, а не ищем клип
            and not is_existing_local_audio(song.source_url)
        )

    def _start_video_download(self, song: Song, allow_stream: bool = True) -> None:
        if not self._video_enabled:
            return
        # не запускаем второй параллельный download того же трека
        if (
            self._video_worker is not None
            and self._video_worker.isRunning()
            and self._video_pending_id == song.video_id
        ):
            return
        self._video_pending_id = song.video_id
        if allow_stream and self._stream_video and _find_mpv():
            self.lbl_status.setText("Запускаю видео-поток…")
            self._set_play_icon(True)
            if self._lyrics_screen is not None:
                self._lyrics_screen.begin_video_load()
            max_height, _auto = self._video_quality_params()
            cached = self._stream_url_cache.pop((song.video_id, max_height), None)
            if cached is not None:
                # префетч следующего трека уже готов - старт мгновенно
                QTimer.singleShot(0, lambda: self._on_stream_resolved(cached))
                return
            self._stream_worker = StreamResolveWorker(song.video_id, max_height)
            self._stream_worker.finished.connect(self._on_stream_resolved)
            self._stream_worker.start()
            return
        self.lbl_status.setText(f"Выбираю качество видео ({self._video_quality})…")
        self._set_play_icon(True)
        if self._lyrics_screen is not None:
            self._lyrics_screen.begin_video_load()
        max_height, auto_quality = self._video_quality_params()
        self._video_worker = VideoDownloadWorker(
            song.video_id,
            self._video_dir,
            max_height,
            auto_quality=auto_quality,
            title=song.title,
            artists=song.artists,
        )
        self._track_worker(self._video_worker)
        self._video_worker.finished.connect(self._on_video_downloaded)
        self._video_worker.status.connect(self._on_video_status)
        self._video_worker.start()

    def _video_quality_params(self) -> tuple[int, bool]:
        """(макс. высота, авто по скорости) для текущего выбора качества."""
        if self._video_quality == "Максимум":
            return 0, False
        if self._video_quality == "auto":
            return VIDEO_MAX_HEIGHT, True
        return int(self._video_quality.rstrip("p")), False

    def _on_quality_changed(self, value: str) -> None:
        prev = getattr(self, "_video_quality", value)
        self._video_quality = value
        self.settings.setValue("video_quality", value)
        if (
            self.current_song
            and self._video_enabled
            and self.current_song.source == "youtube"
        ):
            # Текущее видео НЕ останавливаем: замена произойдёт только при
            # успешном открытии нового качества. Если новый поток/загрузка
            # провалятся, откатимся на предыдущее качество, а не оставим
            # экран в мёртвом текстовом состоянии (фулскрин/театр при этом
            # выглядят сломанными: _enter_fullscreen выходит без видео).
            self._quality_prev = prev if prev != value else None
            self._quality_fallback_used = False
            self._quality_request = value
            self._capture_resume_position()  # новый поток продолжит с той же секунды
            # Ссылки в кэше могли протухнуть (подпись/привязка к IP): после
            # смены качества резолвим свежую, иначе mpv получит мёртвый URL.
            cache = self.__dict__.get("_stream_url_cache")
            if cache:
                for key in [k for k in cache if k[0] == self.current_song.video_id]:
                    cache.pop(key, None)
            self._start_video_download(self.current_song)

    def _quality_fallback_available(self) -> bool:
        """Откат на предыдущее качество один раз после провала нового.

        True — откат выполнен и повторный запуск уже сделан; текущее видео
        при этом не останавливалось и продолжает играть.
        """
        prev = getattr(self, "_quality_prev", None)
        if not prev or getattr(self, "_quality_fallback_used", False):
            return False
        if not self.current_song or self.current_song.source != "youtube":
            return False  # откат качества есть только у YouTube-видео
        self._quality_fallback_used = True
        self._video_quality = prev
        self._quality_request = prev
        self.settings.setValue("video_quality", prev)
        ls = self._lyrics_screen
        if ls is not None and hasattr(ls, "cmb_quality"):
            idx = ls.cmb_quality.findText(prev)
            if idx >= 0:
                ls.cmb_quality.blockSignals(True)
                ls.cmb_quality.setCurrentIndex(idx)
                ls.cmb_quality.blockSignals(False)
        log_video(f"quality fallback to {prev}")
        self._capture_resume_position()
        cache = self.__dict__.get("_stream_url_cache")
        if cache:
            for key in [k for k in cache if k[0] == self.current_song.video_id]:
                cache.pop(key, None)
        self._start_video_download(self.current_song)
        return True

    def _capture_resume_position(self) -> None:
        """Запоминает позицию и паузу текущего видео перед сменой качества.

        Новый поток/файл продолжит с той же секунды (как на YouTube), а не с нуля.
        """
        screen = self._lyrics_screen
        if screen is None or not getattr(screen, "_video_active", False):
            return
        try:
            position = int(screen._video_position_ms())
        except Exception:
            return
        if position <= 0:
            return
        self._resume_position_ms = position
        paused = False
        engine = getattr(screen, "_engine", "")
        if engine == "mpv" and getattr(screen, "_mpv", None) is not None:
            paused = bool(getattr(screen._mpv, "paused", False))
        elif getattr(screen, "_player", None) is not None:
            state = screen._player.playbackState()
            paused = state == QMediaPlayer.PlaybackState.PausedState
        self._resume_paused = paused
        log_video(f"quality switch: resume at {position} ms paused={paused}")

    def _apply_resume_to_screen(self) -> None:
        """Переносит запомненные позицию/паузу в экран нового видео и сбрасывает."""
        screen = self._lyrics_screen
        if screen is None:
            return
        if self.__dict__.get("_resume_position_ms", 0):
            screen._pending_seek_ms = int(self._resume_position_ms)
            self._resume_position_ms = 0
            # _long_resume_pending_ms не трогаем: если этот файл не откроется и
            # видео доиграет подготовленную копию, позицию применит она.
        if self.__dict__.get("_resume_paused", False):
            screen._pending_paused = True
            self._resume_paused = False

    def _on_text_toggled(self, enabled: bool) -> None:
        self._text_enabled = enabled
        self.settings.setValue("show_text", "true" if enabled else "false")

    def _on_video_split_moved(self, *_args) -> None:
        if self._lyrics_screen is not None:
            self.settings.setValue(
                "video_split", self._lyrics_screen.split_video.sizes()
            )
            self._lyrics_screen._layout_video_overlays()

    def _on_autoplay_toggled(self, enabled: bool) -> None:
        self._autoplay = enabled
        self.settings.setValue("autoplay", "true" if enabled else "false")

    def _inline_key(self, song: Song) -> str:
        return f"{clean_media_title(song.title)}|{normalize_artist(song.artists)}"

    def _show_inline_info(self, song: Song) -> None:
        """Короткое описание трека под названием (без открытия окна)."""
        if song.source == "radio":
            return  # у радио - строка «В эфире»
        key = self._inline_key(song)
        cached = self._inline_desc.get(key)
        if cached:
            self.lbl_now_album.setToolTip(cached)
            return
        self._inline_pending = key
        self._inline_info.lookup(
            clean_media_title(song.title), song.artists or "", song.kind
        )

    def _on_inline_info(self, result) -> None:
        key = self._inline_pending
        self._inline_pending = ""
        if not key or not isinstance(result, dict):
            return
        text = str(result.get("description") or "").strip()
        if not text:
            return
        if len(text) > 80:
            text = text[:80].rsplit(" ", 1)[0] + "…"
        self._inline_desc[key] = text
        if self.current_song is not None and self._inline_key(self.current_song) == key:
            # название и альбом остаются из источника: описание - только подсказка
            self.lbl_now_album.setToolTip(text)

    def _show_info(self, song: Optional[Song] = None) -> None:
        target = song or self.current_song
        if target is None:
            return
        dialog = InfoDialog(target, self)
        dialog.exec()

    def _save_current_media(self) -> None:
        """Сохраняет текущий трек или видео в выбранную папку."""
        video = self._current_video_file
        audio = self._current_file
        if audio and audio.startswith(("http://", "https://")):
            audio = None
        options: list[tuple[str, str]] = []
        if video and Path(video).exists():
            options.append(("video", video))
        if audio and Path(audio).exists() and audio != video:
            options.append(("audio", audio))
        if not options:
            self._prepare_save_stream()
            return
        source = options[0][1]
        if len(options) > 1:
            box = QMessageBox(self)
            box.setWindowTitle("Что сохранить")
            box.setText("Сохранить видео или аудио?")
            video_btn = box.addButton("Видео", QMessageBox.ButtonRole.AcceptRole)
            audio_btn = box.addButton("Аудио", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is video_btn:
                source = options[0][1]
            elif clicked is audio_btn:
                source = options[1][1]
            else:
                return
        self._save_file(source)

    def _prepare_save_stream(self) -> None:
        """Играет поток: сначала скачиваем его в кэш, потом сохраняем."""
        song = self.current_song
        if song is None or song.source != "youtube":
            self.lbl_status.setText(
                "Сохранить можно только скачанный трек или файл с диска"
            )
            return
        want_video = bool(self._video_active) or song.kind == "video"
        self.lbl_status.setText("Готовлю файл для сохранения…")
        self._save_worker = MediaSaveWorker(song, want_video)
        self._save_worker.finished.connect(self._on_save_file_ready)
        self._track_worker(self._save_worker)
        self._save_worker.start()

    def _on_save_file_ready(self, result) -> None:
        path, error = result
        if error or not path:
            self.lbl_status.setText(
                f"Не удалось сохранить: {error or 'файл не создан'}"
            )
            return
        self._save_file(path)

    def _save_file(self, source: str) -> None:
        """Диалог сохранения уже готового файла."""
        video_exts = (".mp4", ".mkv", ".webm", ".mov", ".avi")
        kind = "video" if Path(source).suffix.lower() in video_exts else "audio"
        title = self.current_song.title if self.current_song else "трек"
        artist = self.current_song.artists if self.current_song else ""
        suffix = Path(source).suffix or (".mp4" if kind == "video" else ".mp3")
        default_name = safe_filename(f"{artist} - {title}".strip(" -")) + suffix
        base = Path.home() / ("Videos" if kind == "video" else "Music")
        if not base.exists():
            base = Path.home()
        target, _ = QFileDialog.getSaveFileName(
            self, "Сохранить на диск", str(base / default_name)
        )
        if not target:
            return
        try:
            shutil.copy2(source, target)
        except OSError as exc:
            QMessageBox.warning(self, "Ошибка сохранения", str(exc))
            return
        self.lbl_status.setText(f"Сохранено: {Path(target).name}")

    def _on_video_status(self, text: str) -> None:
        self.lbl_status.setText(text)
        if self._lyrics_screen is not None:
            self._lyrics_screen.set_video_status(text)

    def _on_video_stream_retry(self, position_ms: int) -> None:
        """Поток оборвался: переподключаемся или заново получаем URL."""
        if not self.current_song:
            return
        self._resume_position_ms = max(0, int(position_ms))
        if self.current_song.source == "radio" and self.current_song.source_url:
            # IPTV/радио: тот же прямой URL, без yt-dlp, с растущей паузой
            retries = max(1, getattr(self._lyrics_screen, "_stream_retries", 1))
            delay = min(8000, 1500 * 2 ** (retries - 1))
            self.lbl_status.setText(f"Переподключаю канал ({retries}/5)…")
            QTimer.singleShot(delay, self._reconnect_direct_stream)
            return
        if not has_network():
            self.lbl_status.setText("Нет сети — жду восстановления…")
            self._network_waits = getattr(self, "_network_waits", 0) + 1
            if self._network_waits <= 6:
                QTimer.singleShot(5000, self._retry_stream_when_online)
            return
        self._network_waits = 0
        # свежий resolve: закэшированные URL могли быть причиной сбоя
        # (retry с теми же URL зацикливался на одной ошибке)
        cache = getattr(self, "_stream_url_cache", None)
        if cache:
            for key in [k for k in cache if k[0] == self.current_song.video_id]:
                cache.pop(key, None)
        for key in [k for k in _YT_INFO_CACHE if self.current_song.video_id in k]:
            _YT_INFO_CACHE.pop(key, None)
        self._start_video_download(self.current_song, allow_stream=True)

    def _retry_stream_when_online(self) -> None:
        if not self.current_song or self._video_active:
            return
        self._on_video_stream_retry(self._resume_position_ms)

    def _reconnect_direct_stream(self) -> None:
        """Переподключает IPTV/радио-поток по тому же URL."""
        if (
            not self.current_song
            or self.current_song.source != "radio"
            or not self.current_song.source_url
            or self._lyrics_screen is None
        ):
            return
        self._lyrics_screen.play_stream(
            self.current_song.source_url,
            "",
            list(self.current_song.http_headers),
            live=True,
        )

    def _schedule_stream_prefetch(self, ahead: int = 1) -> None:
        """Ролики из списка результатов резолвятся в фоне, пока играет
        текущий: переход «далее» тогда стартует без ожидания сети.
        ahead=1 — следующий, ahead=2 — через один (цепочка из резолва)."""
        if not self.current_song or not self._stream_video:
            return
        try:
            songs = self.list_results.songs()
        except Exception:
            return
        ids = [song.video_id for song in songs]
        if self.current_song.video_id not in ids:
            return
        index = ids.index(self.current_song.video_id)
        nxt = None
        for cand in songs[index + ahead :]:
            if cand.source == "youtube" and not cand.video_id.startswith(
                ("channel:", "localvideo:", "tv:", "radio:")
            ):
                nxt = cand
                break
        if nxt is None:
            return
        max_height, _auto = self._video_quality_params()
        if (nxt.video_id, max_height) in self._stream_url_cache:
            return
        if self._prefetch_worker is not None and self._prefetch_worker.isRunning():
            return
        if len(self._stream_url_cache) > 8:
            self._stream_url_cache.clear()
        self._prefetch_worker = StreamResolveWorker(nxt.video_id, max_height)
        self._prefetch_worker.finished.connect(self._on_prefetch_resolved)
        self._prefetch_worker.start()

    def _on_prefetch_resolved(self, result) -> None:
        video_id, video_url, _audio, _headers, error, _captions = result
        if error or not video_url:
            return
        worker = self._prefetch_worker
        max_height = worker.max_height if worker is not None else 0
        self._stream_url_cache[(video_id, max_height)] = result
        # цепочка: пока играет тот же трек, резолвим и ролик через один
        if self.current_song and self.current_song.video_id != video_id:
            self._schedule_stream_prefetch(ahead=2)

    def _on_comments_requested(self, video_id: str) -> None:
        if not video_id:
            return
        screen = self._lyrics_screen
        if screen is None:
            return
        cached = self._comments_cache.get(video_id)
        if cached is not None:
            screen.set_comments(cached)
            return
        screen.set_comments_loading()
        if self._comments_worker is not None and self._comments_worker.isRunning():
            return
        self._comments_worker = CommentsWorker(video_id)
        self._comments_worker.finished.connect(self._on_comments_resolved)
        self._track_worker(self._comments_worker)
        self._comments_worker.start()

    def _on_comments_resolved(self, result) -> None:
        video_id, comments, error = result
        screen = self._lyrics_screen
        if error:
            log_video(f"comments failed {video_id}: {str(error)[:140]}")
            if screen is not None and screen._comments_video_id == video_id:
                screen.set_comments_error(str(error))
            return
        self._comments_cache[video_id] = comments
        if screen is not None and screen._comments_video_id == video_id:
            screen.set_comments(comments)

    def _on_stream_resolved(self, result) -> None:
        video_id, video_url, audio_url, headers, error, captions = result
        if not self.current_song or self.current_song.video_id != video_id:
            return
        if getattr(self, "_quality_request", None) not in (None, self._video_quality):
            # пришла устаревшая резолюция (качество успели переключить ещё раз)
            log_video("stream resolve stale (quality changed again), restarting")
            self._start_video_download(self.current_song)
            return
        if error or not video_url:
            log_video(f"stream resolve failed: {error}")
            if self._quality_fallback_available():
                return
            self._start_video_download(self.current_song, allow_stream=False)
            return
        self._clear_prefetch()
        self.player.stop()
        self._video_active = True
        self._quality_prev = None
        self._radio_waiting = False
        if self._lyrics_screen is not None:
            self._lyrics_screen.play_stream(
                video_url, audio_url, headers, subtitle_path=captions
            )
            self._mark_playing_kind("video")  # стрим-видео тоже помечаем типом
            self._apply_resume_to_screen()
        self.lbl_status.setText("")
        self._schedule_stream_prefetch()

    def _on_video_downloaded(self, result) -> None:
        video_id, path, error, height, clip_id = result
        if not self._video_enabled:
            return
        log_video(
            f"download_done id={video_id} path={path} error={error} height={height}"
        )
        if not self.current_song or self.current_song.video_id != video_id:
            return
        if getattr(self, "_quality_request", None) not in (None, self._video_quality):
            log_video("video download stale (quality changed again), restarting")
            self._start_video_download(self.current_song)
            return
        if error or not path:
            if self._quality_fallback_available():
                return
            reason = (error or "файл не создан")[:120]
            self.lbl_status.setText(f"Видео недоступно: {reason}")
            # один сбой не отключает видео навсегда: следующий трек попробует снова
            if self._lyrics_screen is not None:
                self._lyrics_screen.stop_video()
                self._lyrics_screen.btn_video.blockSignals(True)
                self._lyrics_screen.btn_video.setChecked(False)
                self._lyrics_screen.btn_video.blockSignals(False)
            self._start_audio(self.current_song)
            return
        self._clear_prefetch()
        self.player.stop()
        self._video_active = True
        self._quality_prev = None
        self._current_video_file = path
        self._radio_waiting = False
        if self._lyrics_screen is not None:
            self._lyrics_screen.play_video(path)
            self._apply_resume_to_screen()  # смена качества продолжает с той же секунды
            self._lyrics_screen.raise_()
            self._lyrics_screen.activateWindow()
        self._mark_playing_kind("video")
        self._maybe_autocrop(path)
        quality = f"{height}p" if height else "авто"
        if clip_id:
            self.lbl_status.setText(f"Клип YouTube {quality}")
        elif getattr(self._video_worker, "art_track", False):
            self.lbl_status.setText("Обложка YouTube (клип не найден)")
        else:
            self.lbl_status.setText(f"Видео {quality}")

    def _render_local_video_list(self) -> None:
        """Список открытой локальной видеопапки (бейджи RU, опц. только с RU)."""
        if not getattr(self, "_showing_local_videos", False):
            return
        queue = getattr(self, "_local_video_queue", []) or []
        folder_name = Path(queue[0]).parent.name if queue else ""
        only_ru = self.btn_dub_only.isChecked()
        badges = getattr(self, "_local_dub_badges", {}) or {}
        self.list_results.clear()
        for video_path in queue:
            badge = badges.get(video_path, "")
            if only_ru and not badge:
                continue
            loud = track_badge_for_path(video_path)
            artists = (
                folder_name
                + (f" · {badge}" if badge else "")
                + (f" · {loud}" if loud else "")
            )
            self.list_results.add_song(
                Song(
                    video_id=f"localvideo:{video_path}",
                    title=Path(video_path).stem,
                    artists=artists,
                    source="local",
                    source_url=video_path,
                )
            )

    def _on_local_dub_ready(self, badges) -> None:
        self._local_dub_badges = dict(badges or {})
        self._render_local_video_list()

    def _open_local_video_from_screen(self, path: str) -> None:
        """Локальный файл из меню экрана текста/видео: одиночная очередь.

        Важно создавать Song и очередь как в _play_local_video_at: иначе
        recovery-подготовка при отказе Qt не найдёт текущий локальный трек.
        """
        if not path or not Path(path).is_file():
            return
        self._showing_local_videos = False
        self._local_video_queue = [path]
        self._local_video_index = 0
        self._play_local_video_at(0)

    def _open_local_video_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Открыть видео",
            "",
            "Видео (*.mp4 *.mkv *.webm *.mov *.avi *.ts *.m2ts *.flv *.wmv *.mpg *.mpeg *.m4v)",
        )
        if path:
            self._open_local_video_path(path)

    def open_external_file(self, path: str) -> None:
        """Открывает файл из аргументов запуска (двойной клик в Проводнике)."""
        kind = external_file_kind(path)
        if kind == "video":
            self._open_local_video_path(str(path))
        elif kind == "audio":
            candidate = Path(str(path))
            song = Song(
                video_id=f"local:{candidate}",
                title=candidate.stem,
                artists=candidate.parent.name or "Локально",
                source="local",
                source_url=str(candidate),
            )
            self._local_queue = [song]
            self._local_index = 0
            self._play_song(song, _push_back=False)
        else:
            with contextlib.suppress(Exception):
                self.lbl_status.setText(
                    f"Неподдерживаемый файл: {Path(str(path)).name}"
                )

    def _open_local_video_path(self, path: str) -> None:
        folder = Path(path).parent
        exts = VIDEO_FILE_EXTS
        wanted = os.path.normcase(os.path.abspath(path))
        queue: list[str] = []
        seen: set[str] = set()
        try:
            entries = sorted(folder.iterdir())
        except OSError:
            entries = []
        for entry in entries:
            if entry.suffix.lower() not in exts:
                continue
            key = os.path.normcase(os.path.abspath(str(entry)))
            if key in seen:
                continue
            seen.add(key)
            queue.append(str(entry))
        if wanted not in seen:
            queue.insert(0, path)
        self._local_video_queue = queue
        self._local_video_index = next(
            (
                index
                for index, item in enumerate(queue)
                if os.path.normcase(os.path.abspath(item)) == wanted
            ),
            0,
        )
        # список видео этой папки - в результатах, чтобы было видно, что есть;
        # фоновая проба дорожек добавит бейджи RU и включит чип-фильтр
        self._set_results_filter("")
        self._showing_local_videos = True
        self._local_dub_badges = {}
        self.btn_dub_only.setVisible(True)
        self._render_local_video_list()
        self._local_dub_worker = LocalDubWorker(self._local_video_queue)
        self._local_dub_worker.done.connect(self._on_local_dub_ready)
        self._track_worker(self._local_dub_worker)
        self._local_dub_worker.start()
        _first = self._local_video_queue[self._local_video_index]
        # анализируем только текущий файл: анализ всей папки — часы фонового CPU.
        # Остальные файлы замеряются лениво при первом проигрывании.
        _jobs = [{"path": _first, "has_video": True}]
        _old_track_worker = self.__dict__.get("_local_track_worker")
        if _old_track_worker is not None and _old_track_worker.isRunning():
            _old_track_worker.requestInterruption()
        self._local_track_worker = LocalTrackAnalysisWorker(_jobs)
        self._local_track_worker.done.connect(
            lambda _r: (self._render_local_video_list(), self._refresh_mpv_audio())
        )
        self._track_worker(self._local_track_worker)
        self._local_track_worker.start()
        self._play_local_video_at(self._local_video_index)

    def _crop_cache_key(self, path: str) -> str:
        try:
            stamp = int(Path(path).stat().st_mtime)
        except OSError:
            stamp = 0
        return (
            f"{path}|{stamp}|{Path(path).stat().st_size if Path(path).exists() else 0}"
        )

    def _maybe_autocrop(self, path: str) -> None:
        """Фоновая автообрезка полос, если включена в настройках."""
        if _find_mpv() is None:
            return  # обрезка кадра есть только у mpv-движка, Qt её не применяет
        if str(self.settings.value("autocrop", "true")).lower() != "true":
            return
        key = self._crop_cache_key(path)
        if key in self._crop_cache:
            cached = self._crop_cache[key]
            self._on_autocrop_ready((path, tuple(cached) if cached else None))
            return
        self._crop_worker = CropDetectWorker(path)
        self._crop_worker.finished.connect(self._on_autocrop_ready)
        self._track_worker(self._crop_worker)
        self._crop_worker.start()

    def _on_autocrop_ready(self, result) -> None:
        path, crop = result
        key = self._crop_cache_key(path)
        # результат кэшируем по файлу: повторно не анализируем
        self._crop_cache[key] = list(crop) if crop else None
        if len(self._crop_cache) > 400:
            self._crop_cache = dict(list(self._crop_cache.items())[-400:])
        _write_json_file(_app_data_dir() / "crop_cache.json", self._crop_cache)
        if not self._video_active or self._lyrics_screen is None:
            return
        current = self._current_video_file
        local = self.current_song.source_url if self.current_song else None
        if path not in (current, local):
            return  # уже играет другой файл
        self._lyrics_screen.apply_autocrop(crop)

    def _cancel_local_prepare(self, *, keep_recovery: bool = False) -> None:
        """Отменяет фоновую подготовку локального видео и инвалидирует её результат."""
        old = self.__dict__.get("_local_video_worker")
        if old is not None and old.isRunning():
            with contextlib.suppress(Exception):
                old.cancel()
        self._local_prepare_path = ""
        self._local_prepare_gen = self.__dict__.get("_local_prepare_gen", 0) + 1
        if not keep_recovery:
            self._local_recovery_path = ""
            self._local_recovery_tried = False

    def _local_prepare_still_valid(self, source: str) -> bool:
        """Подготовка ещё актуальна: текущий трек — именно этот локальный файл.

        При отключении видео _disable_video вызывает _cancel_local_prepare
        (поколение и путь сбрасываются), поэтому отдельная проверка флага
        не нужна и не мешает открыть локальное видео при выключенном YouTube-видео.
        """
        song = self.__dict__.get("current_song")
        return bool(
            song is not None
            and song.source == "local"
            and song.video_id == f"localvideo:{source}"
        )

    def _prepare_local_video(self, path: str) -> None:
        """Открывает локальный файл: mpv -> встроенный Qt на исходнике -> подготовка.

        Встроенный QMediaPlayer (FFmpeg-бэкенд) читает MKV/AC3/EAC3/HEVC
        напрямую, поэтому без mpv исходник сначала пробуем как есть; ремукс
        или перекодирование включаются только если ни mpv, ни Qt не открыли файл.
        """
        self._cancel_local_prepare()
        self._local_recovery_path = path
        self.lbl_status.setText("")
        self._video_active = True
        if self._lyrics_screen is not None:
            self._lyrics_screen.play_video(path)
            self._apply_resume_to_screen()  # длинный фильм — с сохранённой секунды

    def _start_local_video_prepare(self, path: str) -> None:
        """Фоновая подготовка локального видео (ремукс/перекодирование)."""
        self._cancel_local_prepare(keep_recovery=True)
        # пока идёт подготовка, фоновые loudnorm-замеры ждут: иначе они
        # конкурируют за CPU с ffmpeg и выглядят как «тормозит перекодирование»
        _LOUDNESS_HOLD.set()
        self._local_prepare_path = path
        gen = self.__dict__.get("_local_prepare_gen", 0)
        self.lbl_status.setText("Подготавливаю видео (быстрый ремукс)…")
        if self._lyrics_screen is not None:
            self._lyrics_screen.begin_video_load()
            self._lyrics_screen.set_video_status("Подготавливаю видео…")
        worker = VideoPrepareWorker(path, self._video_dir)
        self._local_video_worker = worker
        # поколение задачи защищает от позднего результата отменённого воркера
        worker.finished.connect(
            lambda result, g=gen: self._on_local_video_prepared(result, g)
        )
        worker.progress.connect(
            lambda text, g=gen: self._on_local_prepare_progress(text, g)
        )
        self._track_worker(worker)
        worker.start()

    def _on_local_prepare_progress(self, text: str, gen=None) -> None:
        if gen is not None and gen != self.__dict__.get("_local_prepare_gen"):
            return
        path = self.__dict__.get("_local_prepare_path", "")
        if not path or not self._local_prepare_still_valid(path):
            return
        self.lbl_status.setText(text)
        if self._lyrics_screen is not None:
            self._lyrics_screen.set_video_status(text)

    def _on_local_video_prepared(self, result, gen=None) -> None:
        if gen is not None and gen != self.__dict__.get("_local_prepare_gen"):
            return  # результат отменённой/устаревшей подготовки
        source, prepared, error = result
        if source != self.__dict__.get("_local_prepare_path", source):
            return  # устаревшая подготовка: пользователь уже открыл другое видео
        if not self._local_prepare_still_valid(source):
            return  # пользователь уже переключил трек или выключил видео
        self._local_prepare_path = ""
        same_file = bool(
            prepared
            and os.path.normcase(os.path.abspath(str(prepared)))
            == os.path.normcase(os.path.abspath(str(source)))
        )
        if error or not prepared or same_file:
            # исходник уже пробовали во встроенном Qt и он не открылся,
            # а подготовка не дала нового файла — честный откат на звук
            if error and error != "отменено":
                log_video(f"local prepare failed: {str(error)[:160]}")
            self._local_recovery_path = ""
            self._video_active = False
            if self._lyrics_screen is not None:
                self._lyrics_screen.stop_video()
            self._on_video_failed()
            return
        if self._lyrics_screen is not None:
            self._video_active = True
            self._lyrics_screen.play_video(prepared)
            pending = int(self.__dict__.get("_long_resume_pending_ms", 0) or 0)
            if pending:
                # исходник не открылся и позиция ещё не применена — ставим её копии
                self._lyrics_screen._pending_seek_ms = pending
                self._long_resume_pending_ms = 0
                self._resume_position_ms = 0
            else:
                self._apply_resume_to_screen()
        self.lbl_status.setText("Видео (подготовлено)")

    def _request_video(self) -> None:
        if not self.current_song:
            return
        if self.current_song.source != "youtube":
            self.lbl_status.setText("Видео есть только для YouTube Music")
            if self._lyrics_screen is not None:
                self._lyrics_screen.btn_video.blockSignals(True)
                self._lyrics_screen.btn_video.setChecked(False)
                self._lyrics_screen.btn_video.blockSignals(False)
            return
        self._video_enabled = True
        self.settings.setValue("video_enabled", "true")
        self._start_video_download(self.current_song)

    def _disable_video(self) -> None:
        log_video_stack("disable_video")
        self._cancel_local_prepare()
        self._video_enabled = False
        self.settings.setValue("video_enabled", "false")
        self._video_active = False
        if self._lyrics_screen is not None:
            self._lyrics_screen.stop_video()
        if self.current_song and not self.player.is_playing and not self.player.paused:
            if self._current_file and Path(self._current_file).exists():
                if self.player.play_file(self._current_file):
                    self._set_play_icon(True)
                    return
            self._start_audio(self.current_song)

    def _try_iptv_mirror(self) -> bool:
        """Пробует следующий зеркальный источник того же канала."""
        song = self.current_song
        if song is None or not song.video_id.startswith("tv:"):
            return False
        tried = getattr(self, "_iptv_tried", set())
        tried.add(str(song.source_url or ""))
        mirror = find_iptv_mirror(self._iptv_queue, song, tried)
        if mirror is None:
            # очередь могла не собраться (канал из истории): ищем там
            mirror = find_iptv_mirror(self._play_history, song, tried)
        if mirror is None:
            return False
        log_video(f"iptv mirror switch -> {mirror.source_url}")
        self.lbl_status.setText("Канал недоступен — другой источник…")
        self._play_iptv_channel(
            mirror.title,
            mirror.source_url or "",
            mirror.http_headers,
            mirror.tvg_id,
            _auto=True,
        )
        return True

    def _mark_channel_dead(self) -> None:
        """Реальный сбой воспроизведения тоже пополняет счётчик провалов канала."""
        song = self.current_song
        if song is None or not song.video_id.startswith("tv:"):
            return
        channels = load_iptv_library()
        url = str(song.source_url or "")
        for channel in channels:
            if str(channel.get("url") or "") != url:
                continue
            channel["fails"] = int(channel.get("fails") or 0) + 1
            if channel["fails"] >= 2:
                channel["alive"] = False
            save_iptv_library(channels)
            break

    def _on_video_failed(self) -> None:
        # локальное видео без mpv: встроенный Qt не открыл исходник —
        # пробуем быстрый ремукс/подготовку, а не сразу откат на звук
        recovery = self.__dict__.get("_local_recovery_path", "")
        if (
            recovery
            and not self.__dict__.get("_local_recovery_tried", False)
            and self.current_song is not None
            and self.current_song.source == "local"
            and self.current_song.source_url == recovery
        ):
            self._local_recovery_tried = True
            self._video_active = False
            log_video(f"local video: direct Qt failed, preparing: {recovery}")
            self._start_local_video_prepare(recovery)
            return
        if self._try_iptv_mirror():
            return
        # провал воспроизведения после смены качества: один откат на
        # предыдущее качество вместо мёртвого текстового экрана
        if self._quality_fallback_available():
            return
        self._mark_channel_dead()
        log_video("video_failed -> fallback to audio")
        self._video_active = False
        # сбой воспроизведения одного трека не отключает видео навсегда:
        # следующий трек снова попробует видео (как в _on_video_downloaded)
        if self._lyrics_screen is not None:
            self._lyrics_screen.btn_video.blockSignals(True)
            self._lyrics_screen.btn_video.setChecked(False)
            self._lyrics_screen.btn_video.blockSignals(False)
            self._lyrics_screen.stop_video()
        self.lbl_status.setText("Видео не воспроизвелось — играет звук")
        if self.current_song:
            self._start_audio(self.current_song)

    def _on_video_stopped(self) -> None:
        """Видео выгружено: сбрасываем устаревший флаг «видео активно»."""
        self._video_active = False
        # отменяем подготовку; recovery оставляем, т.к. stop_video приходит
        # и перед сигналом video_failed (там подготовка ещё может стартовать)
        self._cancel_local_prepare(keep_recovery=True)

    def _on_video_finished(self) -> None:
        if self._try_iptv_mirror():
            return
        self._video_active = False
        if self._lyrics_screen is not None:
            self._lyrics_screen.stop_video()
        if not getattr(self, "_autoplay", True):
            log_video("video_finished -> autoplay off")
            self._set_play_icon(False)
            return
        if self._sleep_track_completed() or (
            self._sleep_queue_mode() and not self._sleep_has_finite_next()
        ):
            self._finish_play_log()
            self._expire_sleep_timer()
            return
        log_video("video_finished -> next")
        self._next()

    # ----- экран текста -----
    def _open_lyrics_screen(self) -> None:
        screen = self._lyrics_screen
        if screen is None:
            return
        screen.btn_video.blockSignals(True)
        screen.btn_video.setChecked(self._video_enabled)
        screen.btn_video.blockSignals(False)
        screen._update_video_text()
        if self.current_song:
            screen.show_song(self.current_song)
            self._load_screen_cover(self.current_song)
            self._load_lyrics(
                self.current_song.video_id
                if self.current_song.source == "youtube"
                else ""
            )
            if self._current_file:
                self._start_envelope(self.current_song.video_id, self._current_file)
        else:
            screen.set_lyrics("", [], message="Включите трек")
        if (
            self._video_enabled
            and self.current_song
            and self.current_song.source == "youtube"
        ):
            self._start_video_download(self.current_song)

    def _place_lyrics_screen(self, screen: LyricsScreen) -> None:
        qt_screen = self.screen() or QApplication.primaryScreen()
        if qt_screen is None:
            return
        pos = compute_side_position(
            self.frameGeometry(), screen.size(), qt_screen.availableGeometry()
        )
        screen.move(pos)

    def _load_screen_cover(self, song: Song) -> None:
        if self._lyrics_screen is None:
            return
        self._screen_cover_loader = CoverLoader(song, 220, self.service)
        self._screen_cover_loader.finished.connect(self._on_screen_cover_loaded)
        self._track_worker(self._screen_cover_loader)
        self._screen_cover_loader.start()

    def _on_screen_cover_loaded(self, result) -> None:
        video_id, image = result
        if self._lyrics_screen is None:
            return
        if not self.current_song or self.current_song.video_id != video_id:
            return
        pixmap = QPixmap.fromImage(image) if image is not None else None
        self._lyrics_screen.set_cover(pixmap)

    def _load_lyrics(self, video_id: str) -> None:
        if self._lyrics_screen is None:
            return
        if not video_id or not self.service.available():
            # не-YouTube трек или нет ytmusicapi: LRCLIB/lyrics.ovh по метаданным
            song = self.current_song
            if song is not None and song.artists and song.title:
                self._lyrics_screen.set_lyrics("", [], message="Загрузка текста…")
                self._start_lrclib(song, allow_plain=True)
            elif not video_id:
                self._lyrics_screen.set_lyrics(
                    "", [], message="Текст доступен только для YouTube Music"
                )
            else:
                self._lyrics_screen.set_lyrics(
                    "", [], message="ytmusicapi не установлен"
                )
            return
        self._lyrics_worker = LyricsWorker(self.service, video_id)
        self._lyrics_worker.finished.connect(self._on_lyrics_loaded)
        self._track_worker(self._lyrics_worker)
        self._lyrics_worker.start()

    def _on_lyrics_loaded(self, result) -> None:
        if self._lyrics_screen is None or not self.current_song:
            return
        video_id, data = result
        if video_id != self.current_song.video_id:
            return
        if isinstance(data, Exception) or data is None:
            self._lyrics_screen.set_lyrics("", [], message="Текст не найден")
            self._start_lrclib(self.current_song, allow_plain=True)
            return
        timed = data.get("timed", [])
        self._lyrics_screen.set_lyrics(data.get("plain", ""), timed)
        if timed:
            # Уже есть строчная синхронизация (YouTube Music): ищем только
            # пословную в lrc.red/KuGou, строчную не трогаем, если не нашли.
            self._start_lrclib(self.current_song, words_only=True)
        else:
            # Нет таймингов - ищем синхронизированный текст в LRCLIB и запасных.
            self._start_lrclib(self.current_song)

    def _start_lrclib(
        self, song: Song, allow_plain: bool = False, words_only: bool = False
    ) -> None:
        if not song.artists or not song.title:
            return
        duration_s = duration_to_ms(song.duration) // 1000
        self._lrclib_worker = LrcLibWorker(
            song.video_id,
            song.artists,
            song.title,
            duration_s,
            allow_plain=allow_plain,
            words_only=words_only,
        )
        self._lrclib_worker.finished.connect(self._on_lrclib_loaded)
        self._track_worker(self._lrclib_worker)
        self._lrclib_worker.start()

    def _on_lrclib_loaded(self, result) -> None:
        video_id, lines = result[0], result[1]
        plain_fallback = result[2] if len(result) > 2 else ""
        words = result[3] if len(result) > 3 else []
        source = result[4] if len(result) > 4 else ""
        if (
            self.current_song is None
            or self.current_song.video_id != video_id
            or self._lyrics_screen is None
        ):
            return
        if lines:
            plain = "\n".join(text for _, text in lines)
            self._lyrics_screen.set_lyrics(
                plain, lines, words=words or None, source=source
            )
            log_video(
                f"lyrics synced ({source or 'unknown'}): {len(lines)} lines, "
                f"word_sync={bool(words)}"
            )
        elif plain_fallback:
            self._lyrics_screen.set_lyrics(plain_fallback, [])
            log_video("lyrics plain fallback shown")

    def _start_envelope(self, video_id: str, path: str) -> None:
        if self._lyrics_screen is None:
            return
        self._envelope_worker = EnvelopeWorker(video_id, path)
        self._envelope_worker.finished.connect(self._on_envelope_loaded)
        self._track_worker(self._envelope_worker)
        self._envelope_worker.start()

    def _on_envelope_loaded(self, result) -> None:
        if self._lyrics_screen is None or not self.current_song:
            return
        video_id, envelope = result
        if video_id != self.current_song.video_id:
            return
        self._lyrics_screen.set_envelope(envelope)

    def _open_current_in_browser(self) -> None:
        if self.current_song:
            webbrowser.open(
                f"https://music.youtube.com/watch?v={self.current_song.video_id}"
            )

    # ----- Replay Mix -----
    def _build_replay_mix(self, force: bool = False) -> list[Song]:
        now = __import__("datetime").datetime.now()
        now_iso = now.isoformat(timespec="seconds")
        today = now.date().isoformat()
        if (not force) and self._replay_mix and self._replay_mix_date == today:
            return list(self._replay_mix)
        mix = filter_disliked(
            build_replay_mix(
                self._play_stats, now_iso, limit=REPLAY_MIX_LIMIT, days=REPLAY_DAYS
            ),
            self._disliked_ids(),
        )
        self._replay_mix = mix
        self._replay_mix_date = today
        self.settings.setValue("replay_mix_date", today)
        self.settings.setValue(
            "replay_mix_cache",
            json.dumps([s.to_dict() for s in mix], ensure_ascii=False),
        )
        return list(mix)

    def _load_replay_mix_cache(self) -> None:
        if self._replay_mix:
            return
        today = __import__("datetime").datetime.now().date().isoformat()
        if self._replay_mix_date != today:
            return
        raw = self.settings.value("replay_mix_cache", "")
        if not raw:
            return
        try:
            items = json.loads(raw)
        except Exception:
            return
        out: list[Song] = []
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                song = Song.from_dict(item)
                if song.video_id:
                    out.append(song)
        self._replay_mix = out

    def _play_replay_mix(self) -> None:
        self._load_replay_mix_cache()
        mix = self._build_replay_mix(force=False)
        if not mix:
            QMessageBox.information(
                self,
                "Replay Mix",
                "Пока недостаточно истории прослушиваний.\nПослушайте несколько треков, и здесь появится ваш дневной микс.",
            )
            return
        self._radio_queue = list(mix[1:])
        self._radio_enabled = True
        self.btn_radio.setChecked(True)
        self.lbl_results.setText("Replay Mix — ваши треки")
        self.list_results.clear()
        for song in mix:
            self.list_results.add_song(song)
        self._play_song(mix[0])
        self.lbl_status.setText("Replay Mix: играет ваш дневной микс")

    # ----- Radio Builder -----
    def _open_radio_builder(self) -> None:
        dlg = RadioBuilderDialog(self.service, self._radio_seeds, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._radio_seeds = dlg.seeds()
        self._save_radio_seeds()
        seeds = list(self._radio_seeds)
        if not seeds:
            return
        self._start_radio_from_seeds(seeds)

    def _start_radio_from_seeds(self, seeds: list[RadioSeed]) -> None:
        if not self.service.available():
            QMessageBox.warning(self, "ytmusicapi", "ytmusicapi не установлен")
            return
        self.lbl_status.setText("Собираю радио...")
        self._radio_seeds_worker = RadioBuildWorker(self.service, seeds, limit=80)
        self._radio_seeds_worker.finished.connect(
            lambda result, seeds=seeds: self._on_radio_built(result, seeds)
        )
        self._radio_seeds_worker.start()

    def _on_radio_built(self, result, seeds: list[RadioSeed]) -> None:
        if isinstance(result, Exception):
            QMessageBox.critical(self, "Радио", f"Не удалось собрать радио: {result}")
            return
        songs = self._filter_recommendations(
            [s for s in result if isinstance(s, Song) and s.video_id]
        )
        if not songs:
            QMessageBox.information(
                self,
                "Радио",
                "Не удалось найти треки по выбранным затравкам. Попробуйте другие артисты/жанры/треки.",
            )
            return
        # keep queue and show
        self._radio_queue = list(songs[1:])
        self._radio_enabled = True
        self.btn_radio.setChecked(True)
        names = ", ".join(s.title for s in seeds[:3])
        if len(seeds) > 3:
            names += f" +{len(seeds) - 3}"
        self.lbl_results.setText(f"Радио: {names}")
        self.list_results.clear()
        for song in songs[:40]:
            self.list_results.add_song(song)
        # also fill similar list with rest as preview
        self.list_similar.clear()
        for song in songs[1:25]:
            self.list_similar.add_song(song)
        self._play_song(songs[0], _from_radio=True)
        self.lbl_status.setText("Радио запущено")

    def _take_next_from_radio_queue(self) -> Optional[Song]:
        while self._radio_queue:
            song = self._radio_queue.pop(0)
            if (
                song
                and song.video_id
                and (
                    not self.current_song or song.video_id != self.current_song.video_id
                )
                and not (
                    callable(getattr(self, "_artist_blocked", None))
                    and self._artist_blocked(song)
                )
            ):
                return song
        return None

    def _show_main_menu(self) -> None:
        """Меню настроек: профиль звука и информация."""
        menu = QMenu(self)
        audio = menu.addMenu("Звук")
        for key, label in (
            ("stereo", "Стерео"),
            ("cinema", "Кино (широкая сцена)"),
            ("headphones", "Наушники (bs2b)"),
            ("binaural", "5.1 → наушники (SOFA HRTF)"),
        ):
            action = audio.addAction(label)
            action.setCheckable(True)
            action.setChecked(self._audio_profile == key)
            action.triggered.connect(
                lambda _checked=False, k=key: self._set_audio_profile(k)
            )
        audio.addSeparator()
        surround = audio.addAction("5.1 объёмный звук")
        surround.setCheckable(True)
        surround.setChecked(
            str(self.settings.value("mpv_51", "false")).lower() == "true"
        )
        surround.triggered.connect(self._toggle_mpv_51)
        spdif = audio.addAction("Pass-through на ресивер (AC3/DTS, HDMI/SPDIF)")
        spdif.setCheckable(True)
        spdif.setChecked(
            str(self.settings.value("spdif_passthrough", "false")).lower() == "true"
        )
        spdif.triggered.connect(self._toggle_spdif)
        upmix_menu = audio.addMenu("Апмикс стерео в 5.1")
        current_upmix = str(self.settings.value("upmix_mode", "auto") or "auto")
        for key, label in (
            ("auto", "авто (стерео → 5.1)"),
            ("always", "всегда"),
            ("off", "выкл (только FL/FR)"),
        ):
            action = upmix_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(current_upmix == key)
            action.triggered.connect(
                lambda _checked=False, k=key: self._set_upmix_mode(k)
            )
        calibration = audio.addAction("Калибровка 5.1…")
        calibration.triggered.connect(self._show_calibration)
        norm_menu = audio.addMenu("Нормализация музыки")
        current_norm = str(self.settings.value("music_norm", "loudnorm") or "loudnorm")
        for key, label in (
            ("loudnorm", "loudnorm (как было)"),
            ("dynaudnorm", "dynaudnorm (мягче, без точной цели)"),
            ("twopass", "двухпроходная -16 LUFS (только локальные файлы)"),
            ("off", "выкл"),
        ):
            action = norm_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(current_norm == key)
            action.triggered.connect(
                lambda _checked=False, k=key: self._set_music_norm(k)
            )
        dlg_menu = audio.addMenu("Диалоги в кино")
        current_dlg = str(self.settings.value("dialogue_mode", "auto") or "auto")
        for key, label in (
            ("auto", "авто (по анализу дорожки)"),
            ("on", "вкл всегда"),
            ("off", "выкл"),
        ):
            action = dlg_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(current_dlg == key)
            action.triggered.connect(
                lambda _checked=False, k=key: self._set_dialogue_mode(k)
            )
        fx_menu = audio.addMenu("Эффекты FxSound-стиля (в mpv)")
        current_fx = str(self.settings.value("audio_fx", "off") or "off")
        for key in AUDIO_FX_MODES:
            action = fx_menu.addAction(AUDIO_FX_LABELS[key])
            action.setCheckable(True)
            action.setChecked(current_fx == key)
            action.triggered.connect(
                lambda _checked=False, k=key: self._set_audio_fx(k)
            )
        mpv_audio = audio.addAction("Музыка через mpv (без pygame) — после перезапуска")
        mpv_audio.setCheckable(True)
        mpv_audio.setChecked(
            str(self.settings.value("mpv_audio", "true")).lower() == "true"
        )
        mpv_audio.triggered.connect(self._toggle_mpv_audio)
        video_menu = menu.addMenu("Видео")
        stream = video_menu.addAction("Смотреть сразу (поток)")
        stream.setCheckable(True)
        stream.setChecked(self._stream_video)
        stream.toggled.connect(self._set_stream_video)
        theme_menu = menu.addMenu("Тема")
        for key, label in (
            ("auto", "Авто (07–19 светлая)"),
            ("content", "Авто по контенту"),
            ("dark", "Текущая тёмная"),
            ("youtube", "YouTube"),
            ("rutube", "Rutube"),
            ("soundcloud", "SoundCloud"),
            ("light", "Светлая"),
        ):
            action = theme_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(getattr(self, "_theme_mode", "auto") == key)
            action.triggered.connect(
                lambda _checked=False, k=key: self._set_theme_mode(k)
            )
        cookies_menu = menu.addMenu("YouTube: куки браузера")
        current_cookies = str(
            self.settings.value("youtube_cookies", "auto") or "auto"
        ).lower()
        for key, label in (
            ("auto", "Авто (Firefox, Chrome, Edge)"),
            ("firefox", "Firefox"),
            ("chrome", "Chrome"),
            ("edge", "Edge"),
            ("off", "Без кук"),
        ):
            action = cookies_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(current_cookies == key)
            action.triggered.connect(
                lambda _checked=False, k=key: self._set_youtube_cookies(k)
            )
        menu.addSeparator()
        sync_menu = menu.addMenu("Синхронизация OneDrive")
        sync_toggle = sync_menu.addAction("Включена (при старте и вручную)")
        sync_toggle.setCheckable(True)
        sync_toggle.setChecked(
            str(self.settings.value("sync_onedrive", "on") or "on") != "off"
        )
        sync_toggle.toggled.connect(self._set_sync_enabled)
        sync_now = sync_menu.addAction("Синхронизировать сейчас")
        sync_now.triggered.connect(lambda: self._sync_library())
        sync_open = sync_menu.addAction("Открыть папку OneDrive")
        sync_open.triggered.connect(self._open_sync_folder)
        sb_toggle = menu.addAction("SponsorBlock (пропуск сегментов)")
        sb_toggle.setCheckable(True)
        sb_toggle.setChecked(self._sb_enabled())
        sb_toggle.toggled.connect(self._set_sb_enabled)
        ryd_toggle = menu.addAction("Счётчик дизлайков (RYD)")
        ryd_toggle.setCheckable(True)
        ryd_toggle.setChecked(self._ryd_enabled())
        ryd_toggle.toggled.connect(self._set_ryd_enabled)
        sleep_menu = menu.addMenu("Таймер сна")
        for mins, label in (
            (0, "Выкл"),
            (10, "10 минут"),
            (20, "20 минут"),
            (30, "30 минут"),
            (45, "45 минут"),
            (60, "1 час"),
            (90, "1,5 часа"),
        ):
            sleep_action = sleep_menu.addAction(label)
            sleep_action.setCheckable(True)
            sleep_action.setChecked(
                self.__dict__.get("_sleep_mode", "") in ("", "minutes")
                and self._sleep_preset_min == mins
            )
            sleep_action.triggered.connect(
                lambda _checked=False, m=mins: self._set_sleep_timer(m)
            )
        sleep_menu.addSeparator()
        for count in (1, 2, 3, 5, 10):
            songs_action = sleep_menu.addAction(
                f"После {format_sleep_songs(count)}"
                if count > 1
                else "После этого трека"
            )
            songs_action.setCheckable(True)
            songs_action.setChecked(
                self.__dict__.get("_sleep_mode", "") == "songs"
                and int(self.__dict__.get("_sleep_songs_left", 0) or 0) == count
            )
            songs_action.triggered.connect(
                lambda _checked=False, c=count: self._set_sleep_songs(c)
            )
        queue_action = sleep_menu.addAction("В конце очереди")
        queue_action.setCheckable(True)
        queue_action.setChecked(self.__dict__.get("_sleep_mode", "") == "queue")
        queue_action.triggered.connect(
            lambda _checked=False: self._set_sleep_to_queue_end()
        )
        lb_action = menu.addAction("Скробблинг ListenBrainz… (токен)")
        lb_action.triggered.connect(self._prompt_lb_token)
        lf_action = menu.addAction("Скробблинг Last.fm… (подключить)")
        lf_action.triggered.connect(self._connect_lastfm)
        stats_action = menu.addAction("Статистика прослушивания…")
        stats_action.triggered.connect(self._show_stats)
        downloaded_only_action = menu.addAction("Только загруженные")
        downloaded_only_action.setCheckable(True)
        downloaded_only_action.setChecked(self._downloaded_only_enabled())
        downloaded_only_action.toggled.connect(self._set_downloaded_only)
        import_action = menu.addAction("Импортировать плейлист по ссылке…")
        import_action.triggered.connect(self._import_playlist_by_link)
        menu.addSeparator()
        disliked = menu.addAction("Дизлайки…")
        disliked.triggered.connect(self._show_disliked)
        blocked_artists_action = menu.addAction("Заблокированные авторы…")
        blocked_artists_action.triggered.connect(self._show_blocked_artists)
        shortcuts = menu.addAction("Горячие клавиши…")
        shortcuts.triggered.connect(self._show_shortcuts)
        about = menu.addAction("О виджете…")
        about.triggered.connect(self._show_settings)
        menu.exec(self.btn_settings.mapToGlobal(self.btn_settings.rect().bottomLeft()))

    def _import_playlist_by_link(self) -> None:
        from PyQt6.QtWidgets import QInputDialog

        if not self.service.available():
            self.lbl_status.setText("ytmusicapi не установлен")
            return
        text, ok = QInputDialog.getText(
            self,
            "Импорт плейлиста",
            "Ссылка на плейлист YouTube Music или его ID:",
        )
        if not ok:
            return
        playlist_id = extract_playlist_id(text)
        if not playlist_id:
            self.lbl_status.setText("Не удалось найти ID плейлиста в ссылке")
            return
        self.lbl_status.setText("Загружаю плейлист…")
        self._playlist_import_worker = PlaylistImportWorker(self.service, playlist_id)
        self._playlist_import_worker.finished.connect(self._on_playlist_imported)
        self._track_worker(self._playlist_import_worker)
        self._playlist_import_worker.start()

    def _on_playlist_imported(self, result) -> None:
        playlist_id, payload = result
        if isinstance(payload, Exception):
            QMessageBox.critical(self, "Импорт плейлиста", str(payload))
            return
        self._set_view("search")
        self.list_results.clear()
        for song in payload:
            self.list_results.add_song(song)
        self.lbl_status.setText(f"Плейлист {playlist_id}: {len(payload)} треков")

    def _show_stats(self) -> None:
        rows = self._events.listening_rows()
        StatsDialog(rows, self).exec()

    def _show_disliked(self) -> None:
        self._set_view("library")
        self._show_library("disliked")

    def _show_blocked_artists(self) -> None:
        """Диалог заблокированных авторов: список и разблокировка по одному."""
        dialog = QDialog(self)
        dialog.setWindowTitle("Заблокированные авторы")
        dialog.resize(420, 360)
        layout = QVBoxLayout(dialog)
        layout.addWidget(
            QLabel(
                "Треки этих авторов не попадают в ленту, радио, волну и похожие.\n"
                "Ручной запуск из поиска по-прежнему работает."
            )
        )
        list_widget = QListWidget()
        layout.addWidget(list_widget, 1)
        for name in self._blocked_artists():
            list_widget.addItem(name)
        if list_widget.count() == 0:
            list_widget.addItem("Пока никого нет")

        def _unblock() -> None:
            item = list_widget.currentItem()
            if item is None or item.text() == "Пока никого нет":
                return
            self._toggle_blocked_artist(item.text())
            list_widget.takeItem(list_widget.row(item))
            if list_widget.count() == 0:
                list_widget.addItem("Пока никого нет")
            self.lbl_status.setText(f"Автор «{item.text()}» разблокирован")

        unblock_btn = QPushButton("Разблокировать выбранного")
        unblock_btn.clicked.connect(_unblock)
        layout.addWidget(unblock_btn)
        close_btn = QPushButton("Закрыть")
        close_btn.clicked.connect(dialog.accept)
        layout.addWidget(close_btn)
        dialog.exec()

    def _set_audio_profile(self, profile: str) -> None:
        if profile not in AUDIO_PROFILE_FILTERS:
            return
        self._audio_profile = profile
        self.settings.setValue("audio_profile", profile)
        self.player.audio_profile = profile
        self._refresh_mpv_audio()
        labels = {
            "stereo": "Стерео",
            "cinema": "Кино",
            "headphones": "Наушники",
            "binaural": "5.1 → наушники (SOFA HRTF)",
        }
        self.lbl_status.setText(f"Звук: {labels[profile]}")

    def _set_audio_fx(self, mode: str) -> None:
        """Эффекты «Улучшение»/«Ночной режим» (бас, эксайтер, динамика)."""
        mode = str(mode or "off")
        if mode not in AUDIO_FX_MODES:
            return
        self.settings.setValue("audio_fx", mode)
        self._refresh_mpv_audio()
        self.lbl_status.setText(f"Эффекты звука: {AUDIO_FX_LABELS[mode]}")

    def _set_youtube_cookies(self, mode: str) -> None:
        """Куки браузера для yt-dlp: средство от антибота YouTube."""
        self.settings.setValue("youtube_cookies", mode)
        _reset_yt_variants()
        labels = {
            "auto": "авто",
            "firefox": "Firefox",
            "chrome": "Chrome",
            "edge": "Edge",
            "off": "без кук",
        }
        self.lbl_status.setText(
            f"YouTube куки: {labels.get(mode, mode)} — со следующего трека"
        )

    def _set_sync_enabled(self, enabled: bool) -> None:
        self.settings.setValue("sync_onedrive", "on" if enabled else "off")
        self.lbl_status.setText(
            "Синхронизация OneDrive: включена"
            if enabled
            else "Синхронизация OneDrive: выключена"
        )

    def _set_sb_enabled(self, enabled: bool) -> None:
        self.settings.setValue("sponsorblock", "on" if enabled else "off")
        if not enabled:
            self._sb_segments = []
            self._sb_video_id = ""
            self._sb_skipped = set()
        self.lbl_status.setText(
            "SponsorBlock: включён" if enabled else "SponsorBlock: выключен"
        )

    def _open_sync_folder(self) -> None:
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices

        folder = default_sync_dir()
        if folder is None:
            self.lbl_status.setText("Синхронизация: папка OneDrive не найдена")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # ---------------- таймер сна ----------------

    def _cancel_sleep(self, *, status: str = "Таймер сна: выключен") -> None:
        """Выключает любой режим таймера сна и возвращает громкость после fade."""
        was_ramped = self.__dict__.get("_sleep_ramped", False)
        self._sleep_preset_min = 0
        self._sleep_mode = ""
        self._sleep_songs_left = 0
        self._sleep_deadline = 0.0
        self._sleep_timer.stop()
        if was_ramped:
            self._sleep_restore_volume()
        self.btn_settings.setToolTip("")
        if status:
            self.lbl_status.setText(status)

    def _arm_sleep(self, mode: str, songs_left: int = 0) -> None:
        self._sleep_mode = mode
        self._sleep_songs_left = int(songs_left)
        self._sleep_start_volume = int(self._volume)
        self._sleep_warned = False
        self._sleep_ramped = False
        self._sleep_timer.start()
        self.btn_settings.setToolTip(
            sleep_tooltip(mode, self._sleep_preset_min, self._sleep_songs_left)
        )

    def _set_sleep_timer(self, minutes: int) -> None:
        if minutes <= 0:
            self._cancel_sleep()
            return
        self._sleep_preset_min = int(minutes)
        self._sleep_deadline = time.monotonic() + minutes * 60
        self._arm_sleep("minutes")
        self.lbl_status.setText(f"Таймер сна: {minutes} мин")

    def _set_sleep_songs(self, count: int) -> None:
        """Остановиться после count естественно завершившихся треков (включая текущий)."""
        count = int(count or 0)
        if count <= 0:
            self._cancel_sleep()
            return
        self._sleep_preset_min = 0
        self._sleep_deadline = 0.0
        self._arm_sleep("songs", count)
        self.lbl_status.setText(
            f"Таймер сна: остановлю после {format_sleep_songs(count)}"
            if count == 1
            else f"Таймер сна: осталось {format_sleep_songs(count)}"
        )

    def _set_sleep_to_queue_end(self) -> None:
        """Остановиться, когда конечная очередь/список исчерпаны (без дозагрузки)."""
        self._sleep_preset_min = 0
        self._sleep_deadline = 0.0
        self._arm_sleep("queue")
        self.lbl_status.setText("Таймер сна: до конца очереди")

    def _sleep_queue_mode(self) -> bool:
        return self.__dict__.get("_sleep_mode", "") == "queue"

    def _sleep_track_completed(self) -> bool:
        """Естественное завершение трека. True — таймер истёк, дальше не идём."""
        if self.__dict__.get("_sleep_mode", "") != "songs":
            return False
        left = int(self.__dict__.get("_sleep_songs_left", 0) or 0) - 1
        self._sleep_songs_left = max(0, left)
        if left > 0:
            self.btn_settings.setToolTip(
                sleep_tooltip("songs", 0, self._sleep_songs_left)
            )
            return False
        return True

    def _sleep_has_finite_next(self) -> bool:
        """Есть ли следующий трек в конечных источниках (без refill/повтора по кругу)."""
        try:
            current = getattr(self, "current_song", None)
            if current is None:
                return False
            if self._downloaded_only_enabled():
                return (
                    downloaded_neighbor(self._downloaded_songs_now(), current, 1)
                    is not None
                )
            if getattr(self, "_local_video_queue", None) and str(
                getattr(current, "video_id", "")
            ).startswith("localvideo:"):
                return int(getattr(self, "_local_video_index", 0) or 0) + 1 < len(
                    self._local_video_queue
                )
            if (
                getattr(self, "_local_queue", None)
                and getattr(current, "source", "") == "local"
            ):
                return int(getattr(self, "_local_index", 0) or 0) + 1 < len(
                    self._local_queue
                )
            context = getattr(self, "_play_context_songs", None) or []
            for index, song in enumerate(context):
                if getattr(song, "video_id", None) == getattr(
                    current, "video_id", None
                ):
                    if index + 1 < len(context):
                        return True
                    break  # список исчерпан — ниже ещё радио-очередь/похожие
            if getattr(self, "_radio_queue", None):
                return True
            similar = getattr(self, "list_similar", None)
            return bool(similar is not None and similar.count() > 0)
        except Exception:
            return False

    def _sleep_current_remaining_s(self):
        """Сколько осталось до конца текущего трека; None — неизвестно (поток)."""
        duration = self._long_resume_duration(getattr(self, "current_song", None))
        if duration <= 0:
            return None
        return max(0.0, (duration - self._current_position_ms()) / 1000.0)

    def _sleep_restore_volume(self) -> None:
        self._sleep_ramped = False
        if hasattr(self.player, "set_volume"):
            self.player.set_volume(self._volume)
        screen = self._lyrics_screen
        if screen is not None and getattr(screen, "_mpv", None) is not None:
            screen._mpv.set_property("volume", self._volume)

    def _on_sleep_tick(self) -> None:
        mode = self.__dict__.get("_sleep_mode", "")
        if mode == "songs":
            self.btn_settings.setToolTip(
                sleep_tooltip(
                    "songs", 0, int(self.__dict__.get("_sleep_songs_left", 0) or 0)
                )
            )
            if int(self.__dict__.get("_sleep_songs_left", 0) or 0) <= 1:
                self._sleep_fade_tick()
            return
        if mode == "queue":
            self.btn_settings.setToolTip(sleep_tooltip("queue"))
            if not self._sleep_has_finite_next():
                self._sleep_fade_tick()
            return
        if mode != "minutes" or self._sleep_preset_min <= 0:
            return
        remaining = self._sleep_deadline - time.monotonic()
        if remaining <= 0:
            self._expire_sleep_timer()
            return
        self.btn_settings.setToolTip(
            f"Таймер сна: осталось {format_sleep_remaining(remaining)}"
        )
        if remaining <= 60.0 and not self._sleep_warned:
            self._sleep_warned = True
            self.lbl_status.setText("Таймер сна: осталась минута")
        if remaining <= 30.0:
            self._sleep_apply_fade(remaining)

    def _sleep_fade_tick(self) -> None:
        """Fade в последние 30 с последнего трека (режимы songs/queue)."""
        remaining = self._sleep_current_remaining_s()
        if remaining is None:
            return
        if remaining <= 60.0 and not self._sleep_warned:
            self._sleep_warned = True
            self.lbl_status.setText("Таймер сна: осталась минута")
        if remaining <= 30.0:
            self._sleep_apply_fade(remaining)

    def _sleep_apply_fade(self, remaining: float) -> None:
        volume = sleep_ramp_volume(self._sleep_start_volume, remaining)
        self._sleep_ramped = True
        if hasattr(self.player, "set_volume"):
            self.player.set_volume(volume)
        screen = getattr(self, "_lyrics_screen", None)
        if screen is not None and getattr(screen, "_mpv", None) is not None:
            screen._mpv.set_property("volume", volume)

    def _expire_sleep_timer(self) -> None:
        self._sleep_preset_min = 0
        self._sleep_mode = ""
        self._sleep_songs_left = 0
        self._sleep_deadline = 0.0
        self._sleep_timer.stop()
        self.btn_settings.setToolTip("")
        screen = self._lyrics_screen
        if (
            self._video_active
            and screen is not None
            and getattr(screen, "_mpv", None) is not None
        ):
            screen._mpv.set_property("pause", True)
        elif (
            self.current_song is not None
            and self.current_song.source == "radio"
            and self.current_song.source_url
        ):
            if self.player.is_playing:
                self._clear_prefetch()
                self.player.stop()
                self._finish_play_log()
        elif self.player.is_playing and not self.player.paused:
            self.player.toggle_pause()
        self._set_play_icon(False)
        if self._sleep_ramped:
            self._sleep_restore_volume()
        self.lbl_status.setText("Таймер сна: воспроизведение остановлено")

    # ---------------- скробблинг (ListenBrainz / Last.fm) ----------------

    def _setting_or_env(self, key: str, env_name: str) -> str:
        value = str(self.settings.value(key, "") or "").strip()
        return value or str(os.environ.get(env_name, "") or "").strip()

    def _secret_setting(self, key: str, env_name: str) -> str:
        """Секрет: сначала Credential Manager, затем миграция легаси из реестра, затем env.

        Токены больше не храним в реестре открытым текстом: при первом чтении
        легаси-значение переносится в keyring и удаляется из настроек.
        """
        stored = _keyring_get(key)
        if stored:
            return stored
        legacy = str(self.settings.value(key, "") or "").strip()
        if legacy:
            if _keyring_set(key, legacy):
                self.settings.remove(key)
            return legacy
        return str(os.environ.get(env_name, "") or "").strip()

    def _lb_token(self) -> str:
        return self._secret_setting("lb_token", "LISTENBRAINZ_TOKEN")

    def _lastfm_settings(self) -> tuple[str, str, str]:
        return (
            self._setting_or_env("lastfm_api_key", "LASTFM_API_KEY"),
            self._secret_setting("lastfm_secret", "LASTFM_SECRET"),
            self._secret_setting("lastfm_session", "LASTFM_SESSION_KEY"),
        )

    def _lastfm_configured(self) -> bool:
        api_key, secret, session = self._lastfm_settings()
        return bool(api_key and secret and session)

    def _scrobblable(self, song) -> bool:
        return bool(
            song is not None
            and song.artists
            and song.title
            and song.source not in ("radio", "audiokniga")
        )

    def _scrobble_now_playing(self, song: Song) -> None:
        if not self._scrobblable(song):
            return
        if not (self._lb_token() or self._lastfm_configured()):
            return
        duration_s = duration_to_ms(song.duration) // 1000
        threading.Thread(
            target=self._scrobble_worker,
            args=(
                "playing_now",
                song.artists,
                song.title,
                getattr(song, "album", "") or "",
                duration_s,
                None,
            ),
            daemon=True,
        ).start()

    def _maybe_scrobble_listen(
        self, song: Song, played_s: float, duration_s: float
    ) -> None:
        if not self._scrobblable(song):
            return
        if not scrobble_eligible(played_s, duration_s):
            return
        if not (self._lb_token() or self._lastfm_configured()):
            return
        listened_at = int(time.time()) - int(played_s)
        threading.Thread(
            target=self._scrobble_worker,
            args=(
                "single",
                song.artists,
                song.title,
                getattr(song, "album", "") or "",
                int(duration_s),
                listened_at,
            ),
            daemon=True,
        ).start()

    def _scrobble_worker(
        self, event, artist, title, album, duration_s, listened_at
    ) -> None:
        """Фоновый поток: сеть только здесь."""
        token = self._lb_token()
        if token:
            submit_lb_listen(
                token,
                build_lb_listen(event, artist, title, duration_s, album, listened_at),
            )
        api_key, secret, session = self._lastfm_settings()
        if api_key and secret and session:
            if event == "playing_now":
                params = build_lastfm_params(
                    "track.updateNowPlaying",
                    api_key,
                    session,
                    artist,
                    title,
                    secret,
                    duration_s=duration_s,
                )
            else:
                params = build_lastfm_params(
                    "track.scrobble",
                    api_key,
                    session,
                    artist,
                    title,
                    secret,
                    duration_s=duration_s,
                    timestamp=listened_at,
                )
            submit_lastfm_call(params)

    def _prompt_lb_token(self) -> None:
        from PyQt6.QtWidgets import QInputDialog, QLineEdit

        text, ok = QInputDialog.getText(
            self,
            "ListenBrainz",
            "Токен (listenbrainz.org → Settings → API):",
            QLineEdit.EchoMode.Password,
            self._lb_token(),
        )
        if not ok:
            return
        _keyring_set("lb_token", text.strip())
        self.settings.remove("lb_token")
        self.lbl_status.setText(
            "ListenBrainz: токен сохранён"
            if text.strip()
            else "ListenBrainz: токен удалён"
        )

    def _connect_lastfm(self) -> None:
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices
        from PyQt6.QtWidgets import QInputDialog, QLineEdit, QMessageBox

        api_key, secret, _session = self._lastfm_settings()
        text, ok = QInputDialog.getText(self, "Last.fm", "API key:", text=api_key)
        if not ok or not text.strip():
            return
        api_key = text.strip()
        text, ok = QInputDialog.getText(
            self, "Last.fm", "API secret:", QLineEdit.EchoMode.Password, secret
        )
        if not ok or not text.strip():
            return
        secret = text.strip()
        self.settings.setValue("lastfm_api_key", api_key)
        _keyring_set("lastfm_secret", secret)
        self.settings.remove("lastfm_secret")
        _keyring_set("lastfm_session", "")
        self.settings.remove("lastfm_session")
        self.lbl_status.setText("Last.fm: получаю токен…")
        token = lastfm_get_token(api_key, secret)
        if not token:
            self.lbl_status.setText(
                "Last.fm: не удалось получить токен (проверьте ключи)"
            )
            return
        QDesktopServices.openUrl(QUrl(lastfm_auth_url(api_key, token)))
        QMessageBox.information(
            self,
            "Last.fm",
            "В открывшемся браузере разрешите доступ приложению, затем нажмите OK.",
        )
        session = lastfm_get_session(api_key, secret, token)
        if not session:
            self.lbl_status.setText("Last.fm: доступ не подтверждён")
            return
        _keyring_set("lastfm_session", session)
        self.settings.remove("lastfm_session")
        self.lbl_status.setText("Last.fm: подключено, скробблинг включён")

    # ---------------- ReturnYouTubeDislike ----------------

    def _ryd_enabled(self) -> bool:
        return str(self.settings.value("returnyoutubedislike", "on") or "on") != "off"

    def _set_ryd_enabled(self, enabled: bool) -> None:
        import re

        self.settings.setValue("returnyoutubedislike", "on" if enabled else "off")
        if not enabled:
            text = self.lbl_now_album.text()
            self.lbl_now_album.setText(re.sub(r"\s*·\s*Дизлайки:.*$", "", text))
        self.lbl_status.setText(
            "Счётчик дизлайков: включён" if enabled else "Счётчик дизлайков: выключен"
        )

    def _ryd_fetch(self, video_id: str) -> None:
        """Фоновый поток: сеть только здесь, результат - в очередь."""
        time.sleep(2.5)  # не конкурировать с открытием потоков на старте трека
        try:
            data = fetch_ryd_votes(video_id)
        except Exception:
            data = None
        self._ryd_queue.put((video_id, data))

    def _maybe_fetch_ryd(self, song) -> None:
        if not self._ryd_enabled() or song is None:
            return
        vid = song.video_id or ""
        if not is_youtube_video_id(vid):
            return
        cached = self._ryd_cache.get(vid)
        if cached:
            self._apply_ryd_text(vid, cached)
            return
        threading.Thread(target=self._ryd_fetch, args=(vid,), daemon=True).start()

    def _apply_ryd_text(self, video_id: str, compact_dislikes: str) -> None:
        if (
            not self._ryd_enabled()
            or self.current_song is None
            or self.current_song.video_id != video_id
        ):
            return
        base = self.lbl_now_album.text()
        if "Дизлайки:" in base:
            return
        suffix = f"Дизлайки: {compact_dislikes}"
        self.lbl_now_album.setText(f"{base} · {suffix}" if base else suffix)

    def _drain_ryd(self) -> None:
        while True:
            try:
                video_id, data = self._ryd_queue.get_nowait()
            except queue.Empty:
                return
            if not data:
                continue
            compact = format_compact_count(int(data.get("dislikes") or 0))
            self._ryd_cache[video_id] = compact
            self._apply_ryd_text(video_id, compact)

    def _ensure_selected_audio(self) -> None:
        """Раз в 5 с: у активного движка должна быть выбрана аудио-дорожка."""
        now = time.monotonic()
        if now - getattr(self, "_ensure_audio_last", 0.0) < 5.0:
            return
        self._ensure_audio_last = now
        try:
            if (
                self._video_active
                and self._lyrics_screen is not None
                and self._lyrics_screen._mpv is not None
            ):
                self._lyrics_screen._mpv.ensure_audio()
            elif hasattr(self.player, "ensure_audio"):
                self.player.ensure_audio()
        except Exception:
            pass

    def _prefetch_alt_audio(self, song, primary_audio_url: str) -> None:
        """Запасной аудиокомпаньон с другого хоста — в фоне, пока играет основной."""
        if (
            not song
            or not primary_audio_url
            or not is_youtube_video_id(song.video_id or "")
        ):
            return
        max_height, _auto = self._video_quality_params()
        worker = _AltAudioWorker(
            song.video_id, max_height, _audio_url_host(primary_audio_url)
        )
        self._track_worker(worker)

        def _done(
            url: str, _vid: str = song.video_id, _primary: str = primary_audio_url
        ) -> None:
            if not url or url == _primary:
                return
            if not self.current_song or self.current_song.video_id != _vid:
                return
            targets = []
            if self._lyrics_screen is not None:
                targets.append(getattr(self._lyrics_screen, "_mpv", None))
            targets.append(getattr(self.player, "_engine", None))
            for eng in targets:
                if eng is not None and hasattr(eng, "set_audio_alts"):
                    eng.set_audio_alts([url])

        worker.finished.connect(_done)
        worker.start()

    def _resolve_fresh_audio(self, song, apply_url, dead_url: str = "") -> None:
        """Свежие ссылки потока; применяем только аудио (видео не трогаем)."""
        if dead_url:
            note_dead_audio_host(dead_url)
        cache = self.__dict__.get("_stream_url_cache")
        if cache:
            for key in [k for k in cache if k[0] == song.video_id]:
                cache.pop(key, None)
        for key in [k for k in _YT_INFO_CACHE if song.video_id in k]:
            _YT_INFO_CACHE.pop(key, None)
        max_height, _auto = self._video_quality_params()
        worker = StreamResolveWorker(song.video_id, max_height)
        self._track_worker(worker)

        def _done(result, _song_id=song.video_id, _apply=apply_url):
            _vid, _video_url, audio_url, _headers, error, _caps = result
            if error or not audio_url:
                return
            if not self.current_song or self.current_song.video_id != _song_id:
                return
            _apply(audio_url)

        worker.finished.connect(_done)
        worker.start()

    def _refresh_video_audio(self) -> None:
        """Видео-движок исчерпал аудио-ретраи: свежий аудиопоток без перезапуска."""
        song = self.current_song
        ls = self._lyrics_screen
        if (
            not song
            or ls is None
            or ls._mpv is None
            or not is_youtube_video_id(song.video_id or "")
        ):
            return
        self._resolve_fresh_audio(
            song, ls._mpv.refresh_audio, dead_url=getattr(ls._mpv, "_pending_audio", "")
        )

    def _refresh_player_audio(self, _gen: int = 0) -> None:
        """Аудио-движок исчерпал аудио-ретраи: свежий аудиопоток без рестарта трека."""
        song = self.current_song
        if not song or not is_youtube_video_id(song.video_id or ""):
            return
        engine = getattr(self.player, "_engine", None)
        dead_url = getattr(engine, "_pending_audio", "") if engine is not None else ""
        self._resolve_fresh_audio(song, self.player.refresh_audio, dead_url=dead_url)

    def _guard_foreign_audio(self) -> None:
        """Защита от «фоновой песни»: пока мы играем, глушим чужие mpv-движки
        и осиротевшие mpv (в т.ч. probe).

        Чужие экземпляры приложения целиком не убиваем: второй экземпляр
        (установленный и из dist) сам разберётся с одинарным запуском, а
        глушить нужно именно его mpv, что и делает проверка выше.

        Проверка не чаще раза в 5 с и только во время нашего воспроизведения.
        """
        now = time.monotonic()
        if now - self._foreign_guard_last < 5.0:
            return
        self._foreign_guard_last = now
        try:
            playing = self.player.is_playing or self._video_active
        except Exception:
            playing = False
        if not playing:
            return
        own_pid = os.getpid()
        try:
            procs = _list_processes()
        except Exception:
            return
        if not procs:
            return
        alive = {int(p["pid"]) for p in procs if p.get("pid") is not None}
        cand = [
            p
            for p in procs
            if str(p.get("name", "")).lower() == "mpv.exe"
            and int(p.get("ppid") or 0) not in (0, own_pid)
        ]
        if cand:
            cmds = _mpv_command_lines({int(p["pid"]) for p in cand})
            for p in cand:
                p["cmdline"] = cmds.get(int(p["pid"]), "")
        victims = set(_orphan_mpv_pids(procs, alive, own_pid)) | set(
            _foreign_mpv_pids(procs, alive, own_pid)
        )
        for pid in sorted(victims):
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/F"],
                    capture_output=True,
                    timeout=10,
                )
                log_video(f"foreign guard: killed mpv pid={pid}")
            except Exception:
                pass

    def _sb_enabled(self) -> bool:
        return str(self.settings.value("sponsorblock", "on") or "on") != "off"

    def _sb_fetch(self, video_id: str) -> None:
        """Фоновый поток: сеть только здесь, результат - в очередь."""
        time.sleep(2.0)  # старт трека важнее, сегменты подтянутся через секунду-две
        try:
            segments = fetch_sb_segments(video_id)
        except Exception:
            segments = []
        self._sb_queue.put((video_id, segments))

    def _maybe_skip_sb(self) -> None:
        """Ленивая загрузка сегментов текущего YouTube-видео и пропуск отрезков."""
        if not self._sb_enabled():
            return
        song = self.current_song
        if (
            not song
            or not is_youtube_video_id(song.video_id or "")
            or (song.source == "radio" and song.video_id[:2] != "tv")
        ):
            if self._sb_video_id:
                self._sb_video_id = ""
                self._sb_segments = []
                self._sb_skipped = set()
            return
        vid = song.video_id
        while True:
            try:
                qvid, qsegs = self._sb_queue.get_nowait()
            except queue.Empty:
                break
            if qvid == vid:
                self._sb_segments = qsegs
        if vid != self._sb_video_id:
            self._sb_video_id = vid
            self._sb_segments = []
            self._sb_skipped = set()
            threading.Thread(target=self._sb_fetch, args=(vid,), daemon=True).start()
            return
        if not self._sb_segments:
            return
        if self._video_active:
            screen = self._lyrics_screen
            if screen is None or screen._mpv is None:
                return
            pos_ms = screen._mpv.position_ms()
            seeker = screen._mpv
        else:
            pos_ms = self.player.position_ms()
            seeker = self.player
        if pos_ms < 0 or not hasattr(seeker, "seek"):
            return
        target = sb_skip_target(self._sb_segments, pos_ms / 1000.0, self._sb_skipped)
        if target is None:
            return
        self._sb_skipped.add(round(target, 3))
        seeker.seek(float(target))
        self.lbl_status.setText("SponsorBlock: отрезок пропущен")

    def _sync_enabled(self) -> bool:
        return str(self.settings.value("sync_onedrive", "on") or "on") != "off"

    def _on_sync_timer(self) -> None:
        if self._sync_enabled():
            self._sync_library(silent=True)

    def _schedule_library_sync(self) -> None:
        """Отложенная (debounce) синхронизация после изменения избранного."""
        if self._sync_enabled():
            self._sync_debounce.start()

    def _sync_library(self, silent: bool = False) -> None:
        """Слияние избранного с общим файлом в OneDrive (побеждает свежее)."""
        result = sync_library_once(self._events, ak_progress=self._ak_progress())
        if not result.get("ok"):
            if not silent:
                self.lbl_status.setText(
                    f"Синхронизация: {result.get('reason', 'ошибка')}"
                )
            return
        if result.get("books") is not None:
            self.settings.setValue(
                "ak_progress",
                json.dumps(result["books"], ensure_ascii=False),
            )
        if result.get("merged"):
            self._apply_sync_to_lists(result["merged"])
            if (
                getattr(self, "_view", None) == "library"
                and getattr(self, "_library_category", "") != "books"
            ):
                self._show_library(self._library_category)
        if (
            getattr(self, "_view", None) == "library"
            and getattr(self, "_library_category", "") == "books"
        ):
            self._ak_refresh_continue()
        if not silent:
            self.lbl_status.setText(
                f"Синхронизация OneDrive: {result['likes']} треков, "
                f"применено {result['applied']}"
            )

    def _apply_sync_to_lists(self, merged: dict) -> None:
        """Слитое состояние -> списки избранного/дизлайков (и сохранить их)."""
        liked = {s.video_id: s for s in self._liked_songs}
        disliked = {s.video_id: s for s in self._disliked_songs}
        for track_id, entry in merged.items():
            song = _song_from_sync_entry(track_id, entry)
            state = entry.get("state")
            if state == "like":
                disliked.pop(song.video_id, None)
                if song.video_id not in liked:
                    song.liked = True
                    liked[song.video_id] = song
            elif state == "dislike":
                liked.pop(song.video_id, None)
                if song.video_id not in disliked:
                    song.disliked = True
                    disliked[song.video_id] = song
            else:
                liked.pop(song.video_id, None)
                disliked.pop(song.video_id, None)
        self._liked_songs = list(liked.values())
        self._disliked_songs = list(disliked.values())
        self._save_liked_songs()
        self._save_disliked_songs()

    def _set_stream_video(self, enabled: bool) -> None:
        self._stream_video = enabled
        self.settings.setValue("stream_video", "true" if enabled else "false")
        self.lbl_status.setText(
            "Видео: поток" if enabled else "Видео: с загрузкой и кэшем"
        )

    def _toggle_mpv_audio(self, checked: bool) -> None:
        self.settings.setValue("mpv_audio", "true" if checked else "false")
        self.lbl_status.setText("Музыка через mpv: применится после перезапуска")

    def _refresh_mpv_audio(self) -> None:
        if self._lyrics_screen is not None:
            self._lyrics_screen._apply_mpv_audio()
        if hasattr(self.player, "apply_audio_settings"):
            self.player.apply_audio_settings()

    def _show_calibration(self) -> None:
        dialog = MpvCalibrationDialog(self.settings, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            dialog.save()
            self._refresh_mpv_audio()
            self.lbl_status.setText("Звук: калибровка 5.1 применена")

    def _set_dialogue_mode(self, mode: str) -> None:
        self.settings.setValue("dialogue_mode", mode)
        self._refresh_mpv_audio()
        labels = {"auto": "авто", "on": "включён", "off": "выключен"}
        self.lbl_status.setText(f"Режим «Диалоги»: {labels.get(mode, mode)}")

    def _set_music_norm(self, mode: str) -> None:
        self.settings.setValue("music_norm", mode)
        self._refresh_mpv_audio()
        labels = {
            "loudnorm": "loudnorm",
            "dynaudnorm": "dynaudnorm",
            "twopass": "двухпроходная",
            "off": "выключена",
        }
        self.lbl_status.setText(f"Нормализация музыки: {labels.get(mode, mode)}")

    def _set_upmix_mode(self, mode: str) -> None:
        self.settings.setValue("upmix_mode", mode)
        self._refresh_mpv_audio()
        labels = {"auto": "авто", "always": "всегда", "off": "выключен"}
        self.lbl_status.setText(f"Апмикс 5.1: {labels.get(mode, mode)}")

    def _toggle_mpv_51(self, checked: bool) -> None:
        self.settings.setValue("mpv_51", "true" if checked else "false")
        self._refresh_mpv_audio()
        if checked and not self._mpv_audio:
            # pygame про 5.1 не знает: без mpv-режима настройка была бы вхолостую
            self.settings.setValue("mpv_audio", "true")
            self.lbl_status.setText(
                "5.1: включил «Музыка через mpv» — перезапустите приложение"
            )
            return
        self.lbl_status.setText(
            "Звук видео: 5.1" if checked else "Звук видео: как в системе"
        )

    def _toggle_spdif(self, checked: bool) -> None:
        self.settings.setValue("spdif_passthrough", "true" if checked else "false")
        self._refresh_mpv_audio()
        self.lbl_status.setText(
            "Звук: pass-through на ресивер (обработка — у ресивера)"
            if checked
            else "Звук: pass-through выключен"
        )

    def _show_shortcuts(self) -> None:
        """Список горячих клавиш."""
        box = QMessageBox(self)
        box.setWindowTitle("Горячие клавиши")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(
            "<b>Плеер</b><br><table cellspacing='3'>"
            "<tr><td><b>Пробел / K</b></td><td>пауза / продолжить</td></tr>"
            "<tr><td><b>M</b></td><td>выключить звук</td></tr>"
            "<tr><td><b>C</b></td><td>субтитры и текст песни</td></tr>"
            "<tr><td><b>T</b></td><td>театральный режим</td></tr>"
            "<tr><td><b>Ctrl+Shift+T</b></td><td>сменить тему по кругу "
            "(выбор сохраняется)</td></tr>"
            "<tr><td><b>F / двойной клик</b></td><td>полный экран вкл/выкл</td></tr>"
            "<tr><td><b>Esc</b></td><td>выйти из полного экрана</td></tr>"
            "<tr><td><b>&larr; / &rarr;</b></td><td>видео: -5/+5 с; иначе "
            "предыдущий/следующий трек</td></tr>"
            "<tr><td><b>&uarr; / &darr;</b></td><td>громкость (в видео)</td></tr>"
            "<tr><td><b>колесо мыши</b></td><td>громкость над видео, ползунком "
            "и окном</td></tr></table><br>"
            "<b>Окно</b>: перетаскивание за свободную область, растягивание "
            "за края и углы."
        )
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    def _show_settings(self) -> None:
        QMessageBox.information(
            self,
            "Настройки",
            "Виджет не перекрывает другие окна: можно спокойно переключиться.\n"
            "Перетащите за заголовок, чтобы переместить.\n"
            "Поиск и похожие треки — через YouTube Music (ytmusicapi).\n"
            "Звук: скачивание через yt-dlp и конвертация в MP3 (нужен ffmpeg в PATH).\n\n"
            "YouTube может требовать вход: меню «Настройки» → «YouTube: куки браузера».\n"
            "Если куки не помогли, потоки подтягиваются через запасной сервис.\n\n"
            "Установка:\nuv add PyQt6 ytmusicapi yt-dlp Pillow pygame",
        )

    def _compact_target_size(self) -> tuple[int, int]:
        """(ширина, высота) мини-плеера: окно ровно под видео 16:9 или узкое для звука."""
        has_video = bool(
            self._lyrics_screen is not None and self._lyrics_screen._video_active
        )
        if has_video:
            # ширина подгоняется вторым проходом по фактической высоте видео
            return 0, 360
        return 400, 260

    def _compact_target_height(self) -> int:
        return self._compact_target_size()[1]

    def _fit_compact_width(self) -> None:
        """Ширина мини-плеера ровно под видео 16:9."""
        if not self._compact or self._lyrics_screen is None:
            return
        if not self._lyrics_screen._video_active:
            return
        height = max(120, self._lyrics_screen.video.height())
        limit = self._lyrics_screen.maximumHeight()
        if limit < 16777215:
            # в компакте экран ограничен по высоте: раскладка могла ещё не ужаться
            height = min(height, limit)
        pane = self._lyrics_screen.video
        if pane.width() <= 0:
            return  # раскладка ещё не готова: окно не трогаем
        # ширина окна = картинка 16:9 + поля/отступы вокруг неё
        chrome = max(0, self.width() - pane.width())
        aspect = 16 / 9
        engine = self._lyrics_screen._mpv
        if engine is not None:
            aspect = engine.video_aspect()
        width = int(height * aspect) + chrome
        if width > 0 and width != self.width():
            self.resize(width, self.height())

    def _update_compact_size(self) -> None:
        if not self._compact:
            return

        def apply() -> None:
            if not self._compact:
                return  # уже развернулись - отложенная правка не нужна
            width, target = self._compact_target_size()
            self.setMaximumHeight(target)
            if width:
                self.resize(width, target)
            else:
                self.resize(self.width(), target)
                QTimer.singleShot(120, self._fit_compact_width)

        QTimer.singleShot(0, apply)

    def _toggle_theater(self) -> None:
        """T / кнопка: театр в текущем окне, без полноэкранного режима."""
        if self._theater:
            self._exit_theater()
        else:
            self._enter_theater()

    def _enter_theater(self) -> None:
        """Оставляет экран и нижнюю панель, убирая шапку, списки и навигацию."""
        if self._theater_pending or self._theater:
            return
        if self.isFullScreen() and self._lyrics_screen is not None:
            # театр - это режим внутри окна: сначала выходим из полного экрана
            self._lyrics_screen._exit_fullscreen()
        if self._compact:
            # сначала полностью разворачиваемся: компакт и театр вместе
            # ломают геометрию окна
            self._theater_pending = True
            if getattr(self, "_compact_anim", None) is not None:
                self._compact_anim.stop()
            self._toggle_compact()
            QTimer.singleShot(420, self._enter_theater_now)
            return
        self._enter_theater_now()

    def _enter_theater_now(self) -> None:
        self._theater_pending = False
        if self._theater:
            return
        self._theater = True
        self._theater_split_sizes = self.main_split.sizes()
        self._theater_screen_visible = self._lyrics_screen.isVisible()
        self._lyrics_screen.show()  # в театре экран обязателен
        self.main_split.setHandleWidth(0)
        self.main_split.setSizes([1, 0])
        self.lower_panel.hide()
        self.nav_bar.hide()
        self.header_box.hide()
        set_button_icon(self.btn_theater, "theater", 13)
        self.btn_theater.setToolTip("Выйти из театрального режима (T)")
        self.lbl_status.setText("Театральный режим · T/Esc — выйти")
        if self._lyrics_screen is not None:
            self._lyrics_screen._fit_video_pane()

    def _exit_theater(self) -> None:
        if not self._theater:
            return
        self._theater = False
        self.main_split.setHandleWidth(4)
        if self._theater_split_sizes:
            self.main_split.setSizes(self._theater_split_sizes)
        self.header_box.show()
        self.lower_panel.setVisible(not self._compact)
        self.nav_bar.setVisible(not self._compact)
        set_button_icon(self.btn_theater, "theater", 13)
        self.btn_theater.setToolTip("Театральный режим (T)")
        self.lbl_status.setText("")
        if self._lyrics_screen is not None:
            self._lyrics_screen.setVisible(
                getattr(self, "_theater_screen_visible", True)
            )
            self._lyrics_screen._fit_video_pane()

    def _toggle_compact(self) -> None:
        # при быстрых переключениях окно может быть посередине анимации:
        # тогда не перезаписываем сохранённый «полный» размер промежуточным
        animating = (
            self._compact_anim is not None
            and self._compact_anim.state() == QAbstractAnimation.State.Running
        )
        self._compact = not self._compact
        if self._compact:
            if not animating:
                self._full_height = self.height()
                self._full_width = self.width()
                self._compact_split_sizes = self.main_split.sizes()
        target = self._compact_target_height() if self._compact else self._full_height
        set_button_icon(self.btn_compact, "expand" if self._compact else "compress", 13)
        for w in (
            self.ed_search,
            self.btn_history,
            self.btn_liked,
            self.btn_replay,
            self.btn_radio_builder,
            self.cmb_source,
            self.btn_local,
            self.btn_stations,
            self.btn_search,
            self.btn_iptv,
            self.btn_open_video,
            self.lbl_results,
            self.list_results,
            self.lbl_similar,
            self.list_similar,
        ):
            w.setVisible(not self._compact)
        # в компакте остаются только экран и транспорт
        self.home_scroll.setVisible(not self._compact and self._view == "home")
        self.library_scroll.setVisible(not self._compact and self._view == "library")
        self.nav_bar.setVisible(not self._compact)
        # в компакте - только экран и транспорт, без нижней панели
        self.lower_panel.setVisible(not self._compact)
        if self._compact:
            # мини-плеер: только экран, без панели текста
            self._compact_video_split = self._lyrics_screen.split_video.sizes()
            _panel_lay = self._lyrics_screen.layout()
            self._compact_panel_margins = (
                _panel_lay.contentsMargins() if _panel_lay is not None else None
            )
            if _panel_lay is not None:
                _panel_lay.setContentsMargins(0, 0, 0, 0)
                _panel_lay.setSpacing(0)
            self._lyrics_screen.lbl_video_status.hide()
            self.setMinimumWidth(300)
            # в мини-плеере оставляем только главное
            self._update_transport_buttons()
            self.btn_theater.hide()
            self.lbl_cover.hide()
            self.lbl_now_album.hide()
            self.lbl_title.setStyleSheet("color:#fff; font-size:13px; font-weight:700;")
            self.lbl_now_title.setWordWrap(False)
            self.lbl_now_title.setStyleSheet(
                "color:#fff; font-weight:700; font-size:12px;"
            )
            self.lbl_now_artists.hide()
            for _button in (self.btn_like, self.btn_dislike, self.btn_main_mute):
                _button.hide()
            self._lyrics_screen.setMinimumHeight(120)
            self._lyrics_screen.setMaximumHeight(180)
            self._lyrics_screen.split_video.setHandleWidth(0)
            self.main_split.setHandleWidth(0)
            self.main_split.setSizes([1, 0])
            # в мини-плеере хватает транспорта внизу окна
            self._lyrics_screen.video_controls.hide()
            self._lyrics_screen._fit_video_pane()
        else:
            self._lyrics_screen.setMinimumHeight(200)
            self._lyrics_screen.setMaximumHeight(16777215)
            _panel_lay = self._lyrics_screen.layout()
            if _panel_lay is not None and getattr(self, "_compact_panel_margins", None):
                _panel_lay.setContentsMargins(self._compact_panel_margins)
                _panel_lay.setSpacing(10)
            self._lyrics_screen.lbl_video_status.show()
            self.setMinimumWidth(360)
            self.btn_theater.show()
            self.lbl_cover.show()
            self.lbl_now_album.show()
            self.lbl_title.setStyleSheet("color:#fff; font-size:16px; font-weight:700;")
            self.lbl_now_title.setWordWrap(True)
            self.lbl_now_artists.show()
            for _button in (self.btn_like, self.btn_dislike, self.btn_main_mute):
                _button.show()
            self._update_transport_buttons()
            self._lyrics_screen.set_text_enabled(self._text_enabled)
            self._lyrics_screen.video_controls.show()
            self._lyrics_screen._fit_video_pane()
            self._lyrics_screen._sync_presence()
            self._lyrics_screen.split_video.setHandleWidth(4)
            if getattr(self, "_compact_video_split", None):
                self._lyrics_screen.split_video.setSizes(self._compact_video_split)
            self.main_split.setHandleWidth(4)
            if getattr(self, "_compact_split_sizes", None):
                self.main_split.setSizes(self._compact_split_sizes)
        self._update_main_split_visibility()
        if getattr(self, "_compact_anim", None) is not None:
            self._compact_anim.stop()  # старая анимация не должна ресайзить окно
        self._compact_anim = QPropertyAnimation(self, b"maximumHeight")
        self._compact_anim.setDuration(250)
        self._compact_anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self._compact_anim.setStartValue(self.height())
        self._compact_anim.setEndValue(target)
        self._compact_anim.valueChanged.connect(self._on_compact_value)
        self._compact_anim.finished.connect(self._on_compact_finished)
        self._compact_anim.start()
        if self._compact:
            width, _height = self._compact_target_size()
            if width:
                self.resize(width, self.height())
            else:
                QTimer.singleShot(150, self._fit_compact_width)

    def _on_compact_value(self, value) -> None:
        # maximumHeight сам окно не растягивает обратно — меняем размер явно
        self.resize(self.width(), int(value))

    def _on_compact_finished(self) -> None:
        if not self._compact:
            # снимаем ограничение, иначе окно навсегда останется урезанным
            self.setMaximumHeight(16777215)  # QWIDGETSIZE_MAX
            if getattr(self, "_full_width", 0):
                self.resize(self._full_width, self._full_height or self.height())

    # ----- перетаскивание окна -----
    def _drag_allowed(self, obj) -> bool:
        """Перетаскивание окна только за пустую шапку/фон, не за экран и списки.

        В театральном режиме шапка главного окна скрыта, поэтому окном
        там двигают за шапку/фон панели экрана (но не за кнопки/ползунки).
        """
        widget = obj
        theater_screen = (
            self._lyrics_screen if getattr(self, "_theater", False) else None
        )
        while isinstance(widget, QWidget):
            if widget is self.header_box:
                return True  # окно можно двигать только за шапку
            if theater_screen is not None and (
                widget is theater_screen or theater_screen.isAncestorOf(widget)
            ):
                return not isinstance(widget, (QPushButton, QSlider, QComboBox))
            if widget is self:
                return False
            widget = widget.parentWidget()
        return False

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if self.isFullScreen():
            return
        if event.button() == Qt.MouseButton.LeftButton and self._drag_allowed(
            self.childAt(event.pos())
        ):
            handle = self.windowHandle()
            if handle is not None and handle.startSystemMove():
                # нативное перемещение окна: плавно даже с видео внутри
                event.accept()
                return
            self._drag_pos = (
                event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            )
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self.isFullScreen():
            return
        if self._drag_pos and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def wheelEvent(self, event) -> None:  # type: ignore[override]
        """Колесо над окном (не над списком) - громкость."""
        delta = event.angleDelta().y()
        if not delta:
            super().wheelEvent(event)
            return
        self._nudge_music_volume(5 if delta > 0 else -5)
        event.accept()

    def _nudge_music_volume(self, delta: int) -> None:
        """Колесо мыши: двигаем видимый ползунок громкости."""
        self.slider_main_vol.setValue(max(0, min(100, self._volume + delta)))

    def _toggle_shuffle(self, checked: bool) -> None:
        self._shuffle = checked
        self.lbl_status.setText("Перемешивание включено" if checked else "")

    def _cycle_repeat(self) -> None:
        self._repeat = (self._repeat + 1) % 3
        self.btn_repeat.setChecked(self._repeat > 0)
        set_button_icon(
            self.btn_repeat, "repeat_one" if self._repeat == 2 else "repeat", 14
        )
        labels = {0: "Повтор выключен", 1: "Повтор списка", 2: "Повтор трека"}
        self.lbl_status.setText(labels[self._repeat])

    def _set_main_volume(self, value: int) -> None:
        self._volume = max(0, min(100, int(value)))
        if hasattr(self.player, "set_volume"):
            self.player.set_volume(self._volume)
        if self._lyrics_screen is not None:
            self._lyrics_screen.slider_vol.blockSignals(True)
            self._lyrics_screen.slider_vol.setValue(self._volume)
            self._lyrics_screen.slider_vol.blockSignals(False)
        if hasattr(self, "_volume_save_timer"):
            self._volume_save_timer.start()

    def _toggle_main_mute(self) -> None:
        muted = False
        if hasattr(self.player, "toggle_mute"):
            muted = bool(self.player.toggle_mute())
        set_button_icon(self.btn_main_mute, "mute" if muted else "volume", 14)

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._finish_play_log()
        if not self.isFullScreen() and not self._compact:
            self.settings.setValue("window_geometry", self.saveGeometry())
        self._save_layout_state()
        # если есть трей — сворачиваемся туда, а не завершаемся
        if not self._force_quit and self._tray is not None:
            event.ignore()
            self.hide()
            if not getattr(self, "_tray_hint_shown", False):
                self._tray.showMessage(
                    APP_TITLE,
                    "Виджет свёрнут в трей. Клик по иконке — показать.",
                )
                self._tray_hint_shown = True
            return
        if self._lyrics_screen is not None:
            self._lyrics_screen.stop_video()
            # при выходе видео-процесс mpv завершаем совсем
            if self._lyrics_screen._mpv is not None:
                self._lyrics_screen._mpv.stop()
                self._lyrics_screen._mpv = None
        with contextlib.suppress(Exception):
            self.player.stop()
        if hasattr(self.player, "close"):
            self.player.close()
        for worker in getattr(self, "_bg_workers", []):
            if worker.isRunning():
                worker.wait(1000)
        shutil.rmtree(self._temp_dir, ignore_errors=True)
        if self._tray is not None:
            self._tray.hide()
        super().closeEvent(event)


_SINGLE_MUTEX = None  # держим хэндл до конца процесса


def _acquire_single_instance() -> bool:
    """True, если это единственная копия приложения (Windows - именованный мьютекс)."""
    global _SINGLE_MUTEX
    if sys.platform != "win32":
        return True
    import ctypes

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, "Local\\SubQ.YouTubeMusicWidget")
    if not handle:
        return True  # не смогли проверить - не блокируем запуск
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return False
    _SINGLE_MUTEX = handle
    return True


VIDEO_FILE_EXTS = (
    ".mp4",
    ".mkv",
    ".webm",
    ".mov",
    ".avi",
    ".ts",
    ".m2ts",
    ".flv",
    ".wmv",
    ".mpg",
    ".mpeg",
    ".m4v",
    ".3gp",
    ".ogv",
    ".vob",
    ".rmvb",
    ".asf",
    ".f4v",
)
AUDIO_FILE_EXTS = (
    ".mp3",
    ".flac",
    ".ogg",
    ".opus",
    ".m4a",
    ".aac",
    ".wav",
    ".wma",
    ".aif",
    ".aiff",
)


def external_file_kind(path) -> str:
    """Тип файла, переданного в аргументах запуска: video | audio | ''."""
    if not path:
        return ""
    try:
        candidate = Path(str(path))
        if not candidate.is_file():
            return ""
    except OSError:
        return ""
    ext = candidate.suffix.lower()
    if ext in VIDEO_FILE_EXTS:
        return "video"
    if ext in AUDIO_FILE_EXTS:
        return "audio"
    return ""


def first_external_file(argv) -> str:
    """Первый существующий медиафайл в аргументах (открытие из Проводника)."""
    for arg in list(argv or [])[1:]:
        if arg and not str(arg).startswith("-") and external_file_kind(arg):
            return str(arg)
    return ""


def _notify_existing_instance(timeout_ms: int = 500, path: str = "") -> bool:
    """Сообщает запущенной копии «покажи окно» и, если задан, путь к файлу."""
    socket = QLocalSocket()
    socket.connectToServer(SINGLE_INSTANCE_KEY)
    if not socket.waitForConnected(timeout_ms):
        return False
    if path:
        payload = json.dumps(
            {"action": "open", "path": str(path)}, ensure_ascii=False
        ).encode("utf-8")
    else:
        payload = b"show"
    socket.write(payload)
    socket.waitForBytesWritten(timeout_ms)
    socket.disconnectFromServer()
    return True


def _focus_existing_window() -> bool:
    """Если виджет уже запущен — показать и поднять его окно.

    Возвращает True, если найдено существующее окно (тогда новую копию
    запускать не нужно).
    """
    if sys.platform != "win32":
        return False
    import ctypes

    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, APP_TITLE)
    if not hwnd:
        return False
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
    return True


def _read_json_file(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json_file(path: Path, data) -> None:
    try:
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _app_data_dir() -> Path:
    """Папка данных приложения (настройки, кэши, журнал)."""
    folder = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / (
        "SubQ/YouTubeMusicWidget"
    )
    folder.mkdir(parents=True, exist_ok=True)
    return folder


_DOWNLOADED_SOURCES = ("youtube", "rutube", "soundcloud")


def downloaded_neighbor(songs, current, delta: int):
    """Сосед текущего трека в списке загруженных (без перехода по кругу).

    Совпадение — по track_id, затем по video_id. Текущий не в списке:
    следующий — первый загруженный, предыдущий — последний.
    """
    songs = list(songs or [])
    if not songs or current is None or not delta:
        return None
    index = -1
    for key in (
        lambda s: str(getattr(s, "track_id", "") or ""),
        lambda s: str(getattr(s, "video_id", "") or ""),
    ):
        wanted = key(current)
        if not wanted:
            continue
        index = next((i for i, s in enumerate(songs) if key(s) == wanted), -1)
        if index >= 0:
            break
    if index < 0:
        return songs[0] if delta > 0 else songs[-1]
    target = index + (1 if delta > 0 else -1)
    if target < 0 or target >= len(songs):
        return None
    return songs[target]


def downloaded_songs(cache_dir=None, events_db=None) -> list[Song]:
    """Загруженные треки из постоянного аудио-кэша: имя файла = safe_name(video_id).

    Метаданные и исходный source берутся из журнала событий (ключи вида
    «источник:id»), причём like/dislike без длительности не затирают
    duration. Локальный файл лежит в source_url; исходный source/video_id
    сохраняются, чтобы лайки, история и синхронизация совпадали с оригиналом.
    Новые файлы сверху.
    """
    folder = Path(cache_dir) if cache_dir else _audio_cache_dir()
    raw_meta: dict[str, dict] = {}
    db_path = Path(events_db) if events_db else _app_data_dir() / "events.db"
    if db_path.exists():
        try:
            import sqlite3

            conn = sqlite3.connect(str(db_path))
            try:
                rows = conn.execute(
                    "SELECT track_id, source, title, artist, duration_ms "
                    "FROM events ORDER BY id"
                ).fetchall()
            finally:
                conn.close()
            for track_id, source, title, artist, duration_ms in rows:
                key = str(track_id)
                entry = raw_meta.setdefault(
                    key, {"source": "", "title": "", "artist": "", "duration_ms": 0}
                )
                if source:
                    entry["source"] = str(source)
                if title:
                    entry["title"] = str(title)
                if artist:
                    entry["artist"] = str(artist)
                if int(duration_ms or 0) > 0:
                    entry["duration_ms"] = int(duration_ms)
        except Exception:
            raw_meta = {}
    # поиск по голому id и по safe_name(id): safe_name срезает крайние «_»
    lookup: dict[str, tuple[str, dict]] = {}
    for track_id, info in raw_meta.items():
        bare = track_id.split(":", 1)[-1]
        lookup[bare] = (bare, info)
    for bare, entry in list(lookup.items()):
        lookup.setdefault(safe_name(bare), entry)

    by_stem: dict[str, tuple[float, Path]] = {}
    try:
        entries = list(folder.iterdir())
    except OSError:
        return []
    for candidate in entries:
        try:
            if (
                not candidate.is_file()
                or candidate.suffix.lower() not in AUDIO_CACHE_EXTS
            ):
                continue
            mtime = candidate.stat().st_mtime
        except OSError:
            continue  # файл мог исчезнуть из-за фоновой чистки кэша
        prev = by_stem.get(candidate.stem)
        if prev is None or mtime > prev[0]:
            by_stem[candidate.stem] = (mtime, candidate)

    rows_out: list[tuple[float, Song]] = []
    for stem, (mtime, path) in by_stem.items():
        orig_id, info = lookup.get(stem, (stem, {}))
        source = str(info.get("source") or "")
        if source not in _DOWNLOADED_SOURCES:
            source = "local"
        duration_ms = int(info.get("duration_ms") or 0)
        song = Song(
            video_id=orig_id,
            title=info.get("title") or stem,
            artists=info.get("artist") or "",
            duration=format_ms(duration_ms) if duration_ms else "",
            source=source,
            source_url=str(path),
        )
        rows_out.append((mtime, song))
    rows_out.sort(key=lambda item: item[0], reverse=True)
    return [song for _mtime, song in rows_out]


def _audio_cache_dir() -> Path:
    """Постоянный кэш оригиналов звука (Opus/m4a, без перекодирования)."""
    folder = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / (
        "SubQ/YouTubeMusicWidget/audio_cache"
    )
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _video_cache_dir() -> Path:
    """Постоянный кэш скачанных видео (переживает перезапуск)."""
    folder = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / (
        "SubQ/YouTubeMusicWidget/video_cache"
    )
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def prune_cache(folder: Path, max_bytes: int) -> int:
    """Удаляет самые старые файлы кэша, пока он не влезет в лимит."""
    files = sorted(
        (f for f in folder.glob("*") if f.is_file()),
        key=lambda f: f.stat().st_mtime,
    )
    total = sum(f.stat().st_size for f in files)
    removed = 0
    for f in files:
        if total <= max_bytes:
            break
        size = f.stat().st_size
        with contextlib.suppress(OSError):
            f.unlink()
            total -= size
            removed += 1
    return removed


def prune_video_cache(folder: Path, max_bytes: int = 2_000_000_000) -> int:
    return prune_cache(folder, max_bytes)


def prune_audio_cache(folder: Path, max_bytes: int = AUDIO_CACHE_BYTES) -> int:
    return prune_cache(folder, max_bytes)


def _clean_old_temp_dirs(max_age_hours: int = 24) -> None:
    """Удаляет временные папки прошлых запусков (после падений они остаются)."""
    import time

    root = Path(tempfile.gettempdir())
    now = time.time()
    for folder in root.glob("ytmusic_widget_*"):
        try:
            if not folder.is_dir():
                continue
            if now - folder.stat().st_mtime < max_age_hours * 3600:
                continue
            shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            continue


def main() -> None:
    _install_crash_logging()
    _patch_subprocess_hidden()
    # 125%/150% не должны округляться до 100%/200%
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    apply_dark_palette(app)
    font = QFont("Segoe UI", 10)
    app.setFont(font)

    # единственный экземпляр: вторая копия показывает окно и открывает файл
    if not _acquire_single_instance():
        if not (
            _notify_existing_instance(path=first_external_file(sys.argv))
            or _focus_existing_window()
        ):
            pass  # всё равно выходим: две копии не нужны
        return

    sweep_orphan_mpv()
    _clean_old_temp_dirs()
    prune_video_cache(_video_cache_dir())
    cleanup_broken_playables(_video_cache_dir())
    prune_audio_cache(_audio_cache_dir())

    server = QLocalServer()
    if not server.listen(SINGLE_INSTANCE_KEY):
        # устаревший сокет от прошлого запуска
        server.removeServer(SINGLE_INSTANCE_KEY)
        server.listen(SINGLE_INSTANCE_KEY)

    w = MusicWidget()
    w.show()

    def _handle_instance_message(data: bytes) -> None:
        text = data.decode("utf-8", "replace").strip()
        if not text or text == "show":
            return
        try:
            payload = json.loads(text)
        except ValueError:
            return
        if isinstance(payload, dict) and payload.get("action") == "open":
            path = str(payload.get("path") or "")
            if path:
                w.open_external_file(path)

    def _on_new_connection() -> None:
        conn = server.nextPendingConnection()
        if conn is None:
            return
        w.show_and_raise()

        def _done(_conn=conn) -> None:
            data = bytes(_conn.readAll())
            _conn.deleteLater()
            _handle_instance_message(data)

        conn.disconnected.connect(_done)

    server.newConnection.connect(_on_new_connection)

    # поднимаем окно и ставим в видимую область экрана
    QTimer.singleShot(0, w.show_and_raise)
    # файл из аргументов (двойной клик в Проводнике при запуске по умолчанию)
    _arg_file = first_external_file(sys.argv)
    if _arg_file:
        QTimer.singleShot(0, lambda p=_arg_file: w.open_external_file(p))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
