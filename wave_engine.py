"""
wave.py - «Моя волна» v1. Модуль без привязки к Qt.

Как это работает
----------------
1. TasteProfile читает журнал событий (таблица `events`) и считает «вкус»:
   вес исполнителей и тегов с затуханием по времени (период полураспада 30 дней).
   лайк +3, дослушал +1, частично +0.2, ранний пропуск -1, дизлайк -5 (и бан трека на 60 дней).
2. Wave собирает кандидатов из источников (Source.fetch) параллельно, с таймаутом;
   упавший или медленный источник просто пропускается.
3. Ранжирование: близость к вашим исполнителям и тегам, бонус настроения, штрафы за повторы.
   Знакомое и новое выбираются в пропорции settings.novelty (0..1).
   Один исполнитель не звучит чаще, чем раз в artist_gap треков.
4. Wave.feedback(candidate, action) мгновенно обновляет профиль (лайк, дизлайк, пропуск),
   не дожидаясь перечитывания базы.

Подключение
-----------
    profile = TasteProfile.from_db(events_db_path, normalize=ваша_функция_artist_norm)
    wave = Wave(profile, [YouTubeMixSource(), RadioBrowserSource()])
    batch = wave.next_batch(8)            # list[Candidate]; у каждого .reason - «почему играет»
    ...
    wave.feedback(candidate, "skip")      # "like" | "dislike" | "skip" | "complete" ...
    if len(queue) < 5: queue += wave.next_batch(5)

Важно: передайте в TasteProfile и Wave ту же функцию нормализации исполнителя, что и в вашем Song,
иначе ключи исполнителей в журнале и у кандидатов разойдутся.
"""

from __future__ import annotations

import logging
import math
import random
import re
import sqlite3
import time
import unicodedata
from collections import deque
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Protocol
from urllib.parse import quote

log = logging.getLogger("wave")

HALF_LIFE_DAYS = 30.0
BAN_DAYS = 60.0  # дизлайк трека действует столько дней
ARTIST_BAN_THRESHOLD = (
    1.5  # столько (с затуханием) дизлайков разных треков - и исполнитель скрыт
)
TRACK_COOLDOWN_S = 3 * 86400  # недавно игравший трек не возвращается
ARTIST_GAP = 5
TAG_FACTOR = 0.35  # теги шумнее исполнителей, поэтому весят меньше
FAMILIAR_THRESHOLD = 0.5
ACTION_WEIGHT = {
    "like": 3.0,
    "unlike": -3.0,
    "complete": 1.0,
    "play": 0.2,
    "skip": -1.0,
    "dislike": -5.0,
    "undislike": 5.0,
    # персональные оценки 1–5 (таблица track_ratings)
    "rate5": 3.0,
    "rate4": 1.5,
    "rate3": 0.2,
    "rate2": -1.5,
    "rate1": -3.0,
}
TITLE_STOPWORDS = frozenset(
    {
        "the",
        "a",
        "an",
        "and",
        "of",
        "to",
        "in",
        "on",
        "for",
        "песня",
        "трек",
        "музыка",
        "официальный",
        "клип",
        "видео",
    }
)


def daypart_of_ts(ts: float) -> str:
    """Часть суток по локальному времени метки: morning/day/evening/night."""
    hour = datetime.fromtimestamp(ts).hour
    if 6 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "day"
    if 18 <= hour < 23:
        return "evening"
    return "night"


def _title_words(title: str, artist_words: set) -> list:
    words = re.findall(r"[a-zа-яё0-9]{3,}", (title or "").lower())
    return [w for w in words if w not in TITLE_STOPWORDS and w not in artist_words]


IGNORED_TAGS = frozenset(
    {
        "music",
        "radio",
        "tv",
        "video",
        "audio",
        "feat",
        "ft",
        "official",
        "lyrics",
        "lyric",
        "hd",
        "hq",
        "4k",
        "mv",
    }
)
EXTRACT_CACHE_TTL_S = 1800  # ответы yt-dlp переиспользуются 30 минут
_EXTRACT_CACHE: dict[str, tuple[float, list]] = {}


# ----------------------------------------------------------------------------- нормализация
_FEAT = re.compile(r"\s*[\(\[]?\b(feat\.?|ft\.?|featuring|при уч\.?)\b.*$", re.I)


def norm_artist(name: str | None) -> str:
    """Запасная нормализация. В приложении лучше передавать свою (из Song.artist_norm)."""
    s = unicodedata.normalize("NFKC", name or "").lower()
    s = _FEAT.sub("", s)
    s = re.sub(r"\s*-\s*topic$", "", s)
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _diversity_key(c: "Candidate") -> str:
    """Ключ для разнесения треков: артист, а без него - имя канала.

    На вес вкуса и бан это не влияет: только на паузу между похожими.
    """
    return c.artist_norm or norm_artist(c.artist)


def _split_tags(v) -> tuple[str, ...]:
    if not v:
        return ()
    parts = v.split(",") if isinstance(v, str) else list(v)
    return tuple(p.strip().lower() for p in parts if p and str(p).strip())


def _to_ts(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


# ----------------------------------------------------------------------------- модели
@dataclass(eq=False)
class Candidate:
    track_id: str  # "youtube:abc", "radio:uuid", "local:path"
    title: str = ""
    artist: str = ""
    tags: tuple = ()
    kind: str = "music"  # music | radio | tv
    source: str = ""
    duration_ms: int | None = None
    url: str | None = None
    artist_norm: str = ""
    reason: str = ""  # заполняется Wave: почему этот трек в волне
    score: float = 0.0
    artist_confident: bool = True  # False, если исполнитель угадан по каналу
    via: str = ""  # каким запросом найден: mix:/artist:/tag:
    thumbnail: str | None = None  # обложка для списка и плеера

    def __post_init__(self):
        self.tags = _split_tags(self.tags)
        if not self.artist_norm and self.artist_confident:
            self.artist_norm = norm_artist(self.artist)

    @classmethod
    def from_song(
        cls, song, normalize: Callable[[str], str] = norm_artist
    ) -> "Candidate":
        """Из вашего Song (по полям track_id, title, artist, tags, kind, duration)."""
        artist = getattr(song, "artist", "") or ""
        return cls(
            track_id=song.track_id,
            title=getattr(song, "title", "") or "",
            artist=artist,
            tags=getattr(song, "tags", ()),
            kind=getattr(song, "kind", "music") or "music",
            source=str(song.track_id).split(":", 1)[0],
            duration_ms=getattr(song, "duration_ms", None),
            artist_norm=getattr(song, "artist_norm", "") or normalize(artist),
        )


@dataclass
class Seeds:
    artists: list = field(default_factory=list)
    tags: list = field(default_factory=list)
    track_ids: list = field(default_factory=list)
    mood_tags: list = field(default_factory=list)


@dataclass
class WaveSettings:
    novelty: float = 0.3  # доля «нового» (0 - только знакомое, 1 - только новое)
    kinds: frozenset = frozenset(
        {"music"}
    )  # добавьте "radio" и "tv", если нужны станции в волне
    sources: frozenset | None = None  # None - все источники; иначе набор Source.name
    mood_tags: tuple = ()  # например ("chill", "ambient")
    artist_gap: int = ARTIST_GAP
    cold_start_tags: tuple = ("pop", "rock", "electronic")  # пока в журнале пусто


# ----------------------------------------------------------------------------- профиль вкуса
class TasteProfile:
    def __init__(
        self, now: float | None = None, normalize: Callable[[str], str] = norm_artist
    ):
        self.now = now if now is not None else time.time()
        self.normalize = normalize
        self.artists: dict[str, float] = defaultdict(float)
        self.tags: dict[str, float] = defaultdict(float)
        self.liked: dict[
            str, float
        ] = {}  # track_id -> время лайка (порядок сохраняется)
        self.recent: dict[str, float] = {}  # track_id -> когда играл последний раз
        self._dislikes: dict[str, float] = {}  # track_id -> время активного дизлайка
        self._artist_dislikes: dict[str, float] = defaultdict(float)
        self._tag_tracks: dict[str, set] = defaultdict(set)
        # вкус по времени суток: daypart -> artist_norm -> вес
        self.daypart_artists: dict[str, dict] = defaultdict(lambda: defaultdict(float))
        # темы из названий треков: слово -> вес
        self.title_words: dict[str, float] = defaultdict(float)

    # --- загрузка
    def apply(
        self,
        track_id: str,
        artist: str,
        tags,
        action: str,
        ts: float | None = None,
        title: str = "",
    ):
        ts = self.now if ts is None else ts
        decay = 0.5 ** (max(0.0, self.now - ts) / 86400.0 / HALF_LIFE_DAYS)
        weight = ACTION_WEIGHT.get(action, 0.0)
        an = self.normalize(artist or "")
        if an and weight:
            self.artists[an] += weight * decay
            self.daypart_artists[daypart_of_ts(ts)][an] += weight * decay
        if weight:
            for t in _split_tags(tags):
                if t not in IGNORED_TAGS:
                    self.tags[t] += weight * decay * TAG_FACTOR
                    self._tag_tracks[t].add(track_id)
            artist_word_set = set(re.findall(r"[a-zа-яё0-9]+", an))
            for word in set(_title_words(title, artist_word_set)):
                self.title_words[word] += weight * decay * 0.5
        if action in ("rate5", "rate4"):
            self.liked.pop(track_id, None)
            self.liked[track_id] = ts
        elif action == "like":
            self.liked.pop(track_id, None)
            self.liked[track_id] = ts
        elif action == "unlike":
            self.liked.pop(track_id, None)
        elif action == "dislike":
            self._dislikes[track_id] = ts
            if an:
                self._artist_dislikes[an] += decay
        elif action == "undislike":
            if self._dislikes.pop(track_id, None) is not None and an:
                self._artist_dislikes[an] = max(0.0, self._artist_dislikes[an] - decay)
        elif action in ("play", "complete", "skip"):
            self.recent[track_id] = max(ts, self.recent.get(track_id, 0.0))

    def apply_rating(self, track_id, artist, tags, rating, ts=None, title=""):
        """Персональная оценка 1–5 — сильный сигнал вкуса; 0 — без изменений."""
        try:
            value = int(round(float(rating)))
        except (TypeError, ValueError):
            return
        value = max(0, min(5, value))
        if value == 0:
            return
        self.apply(track_id, artist, tags, f"rate{value}", ts, title=title)

    @classmethod
    def from_rows(
        cls, rows: Iterable, now: float | None = None, normalize=norm_artist
    ) -> "TasteProfile":
        """rows: (track_id, artist, tags, action, created_at[, title]), по возрастанию времени."""
        prof = cls(now, normalize)
        for row in rows:
            track_id, artist, tags, action, created_at = row[:5]
            title = row[5] if len(row) > 5 else ""
            prof.apply(
                track_id, artist, tags, action, _to_ts(created_at), title=title or ""
            )
        prof.finalize_tags()
        return prof

    def finalize_tags(self, min_tracks: int = 3) -> None:
        """Оставляет теги, встреченные у нескольких разных треков.

        Слова из названий одного-двух треков дают шум, а не вкус.
        """
        for tag in list(self.tags):
            if len(self._tag_tracks.get(tag, ())) < min_tracks:
                del self.tags[tag]

    @classmethod
    def from_connection(
        cls, con: sqlite3.Connection, now=None, normalize=norm_artist
    ) -> "TasteProfile":
        try:
            rows = con.execute(
                "SELECT track_id, artist, tags, action, created_at, title "
                "FROM events ORDER BY created_at, rowid"
            ).fetchall()
        except sqlite3.Error:  # очень старая база без колонки title
            rows = con.execute(
                "SELECT track_id, artist, tags, action, created_at "
                "FROM events ORDER BY created_at, rowid"
            ).fetchall()
        prof = cls.from_rows(rows, now, normalize)
        # персональные оценки из track_ratings (если таблицы ещё нет — пропускаем)
        try:
            rating_rows = con.execute(
                """
                SELECT r.track_id, r.rating, r.updated_at, e.artist, e.tags, e.title
                FROM track_ratings r
                LEFT JOIN events e ON e.rowid = (
                    SELECT rowid FROM events WHERE track_id = r.track_id ORDER BY rowid DESC LIMIT 1
                )
                """
            ).fetchall()
        except sqlite3.Error:
            rating_rows = []
        for track_id, rating, updated_at, artist, tags, title in rating_rows:
            prof.apply_rating(
                track_id,
                artist or "",
                tags or "",
                rating,
                _to_ts(updated_at) or None,
                title=title or "",
            )
        return prof

    @classmethod
    def from_db(cls, path, now=None, normalize=norm_artist) -> "TasteProfile":
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        con = sqlite3.connect(uri, uri=True)
        try:
            return cls.from_connection(con, now, normalize)
        finally:
            con.close()

    # --- запросы
    def is_banned(
        self, track_id: str, artist_norm: str, now: float | None = None
    ) -> bool:
        now = self.now if now is None else now
        ts = self._dislikes.get(track_id)
        if ts is not None and now - ts < BAN_DAYS * 86400:
            return True
        return (
            bool(artist_norm)
            and self._artist_dislikes.get(artist_norm, 0.0) >= ARTIST_BAN_THRESHOLD
        )

    def seeds(self, k_artists=3, k_tags=4, k_tracks=3, mood=()) -> Seeds:
        arts = [
            a
            for a, s in sorted(self.artists.items(), key=lambda kv: -kv[1])[:k_artists]
            if s > 0
        ]
        tags = [
            t
            for t, s in sorted(self.tags.items(), key=lambda kv: -kv[1])[:k_tags]
            if s > 0 and t not in IGNORED_TAGS
        ]
        return Seeds(arts, tags, list(self.liked)[-k_tracks:], list(mood))


# ----------------------------------------------------------------------------- источники
class Source(Protocol):
    name: str
    kind: str

    def fetch(self, seeds: Seeds, n: int) -> list: ...


class YouTubeMixSource:
    """Микс YouTube по понравившимся трекам + поиск по исполнителям и тегам (через yt-dlp).
    Сетевая часть здесь не тестировалась: проверьте на своей версии yt-dlp."""

    name = "youtube"
    kind = "music"

    def __init__(
        self,
        extractor: Callable[[str, int], list] | None = None,
        max_duration_s: int = 900,
    ):
        self._extract = extractor or self._yt_dlp_extract
        self.max_duration_s = max_duration_s
        self._turn = 0  # ротация запросов между сборами

    def _rotate(self, items, k: int) -> list:
        """Разные элементы на каждый сбор: пул не должен иссякать."""
        items = list(items)
        if not items:
            return []
        start = (self._turn - 1) % len(items)
        return [items[(start + i) % len(items)] for i in range(min(k, len(items)))]

    @staticmethod
    def _yt_dlp_extract(url: str, limit: int) -> list:
        import yt_dlp  # импорт здесь, чтобы модуль работал и без yt-dlp

        opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": True,
            "skip_download": True,
            "playlistend": limit,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        return list((info or {}).get("entries") or [])

    def fetch(self, seeds: Seeds, n: int) -> list:
        self._turn += 1
        # (url, дополнительные теги, откуда пришёл): ротация между сборами
        queries: list[tuple[str, tuple, str]] = []
        track_pool = [t for t in seeds.track_ids[-6:] if t.startswith("youtube:")]
        for tid in self._rotate(track_pool, 2):
            vid = tid.split(":", 1)[1]
            queries.append(
                (
                    f"https://www.youtube.com/watch?v={vid}&list=RD{vid}",
                    (),
                    f"mix:{vid}",
                )
            )
        for artist in self._rotate(seeds.artists, 2):
            queries.append((f"ytsearch{n}:{artist}", (), f"artist:{artist}"))
        for tag in self._rotate(seeds.mood_tags + seeds.tags, 2):
            queries.append((f"ytsearch{n}:{tag} music", (tag,), f"tag:{tag}"))
        if not queries:
            return []
        per_query = max(5, min(int(n), 12))
        out = []
        with ThreadPoolExecutor(max_workers=min(4, len(queries))) as ex:
            futures = {
                ex.submit(self._cached_extract, url, per_query): (extra, via)
                for url, extra, via in queries
            }
            for future, (extra, via) in futures.items():
                try:
                    entries = future.result()
                except Exception as e:  # один плохой запрос не ломает остальные
                    log.warning("youtube source: %s", e)
                    continue
                for e in entries:
                    cand = self._to_candidate(e)
                    if cand:
                        if extra:
                            cand.tags = _split_tags(tuple(cand.tags) + tuple(extra))
                        cand.via = via
                        out.append(cand)
        return out

    def _cached_extract(self, url: str, limit: int) -> list:
        """Кэш ответов yt-dlp на 30 минут: повторные сборки волны быстрее."""
        now = time.time()
        cached = _EXTRACT_CACHE.get(url)
        if cached is not None and now - cached[0] < EXTRACT_CACHE_TTL_S:
            return cached[1]
        entries = self._extract(url, limit)
        _EXTRACT_CACHE[url] = (now, entries)
        return entries

    def _to_candidate(self, e: dict) -> Candidate | None:
        vid = e.get("id")
        if not vid:
            return None
        dur = e.get("duration")
        if dur and dur > self.max_duration_s:
            return None
        title = e.get("title") or ""
        artist = e.get("artist") or ""
        confident = bool(artist)
        if not artist and " - " in title:
            artist = title.split(" - ", 1)[0]
            confident = True
        if not artist:
            # исполнитель угадан по каналу: не доверяем на уровне артиста
            artist = re.sub(
                r"\s*-\s*Topic$",
                "",
                e.get("channel") or e.get("uploader") or "",
                flags=re.I,
            )
            confident = False
        thumbs = e.get("thumbnails") or []
        thumb = e.get("thumbnail") or (
            thumbs[-1].get("url") if thumbs and isinstance(thumbs[-1], dict) else None
        )
        return Candidate(
            track_id=f"youtube:{vid}",
            title=title,
            artist=artist,
            artist_confident=confident,
            tags=e.get("tags") or (),
            kind="music",
            source="youtube",
            duration_ms=int(dur * 1000) if dur else None,
            url=e.get("url") or f"https://www.youtube.com/watch?v={vid}",
            thumbnail=thumb,
        )


class RutubeSource:
    """Поиск на Rutube по исполнителям и тегам через открытый API (без ключей)."""

    name = "rutube"
    kind = "music"

    def __init__(
        self,
        search: Callable[[str, int], list] | None = None,
        max_duration_s: int = 900,
    ):
        self._search = search or self._api_search
        self.max_duration_s = max_duration_s
        self._turn = 0

    @staticmethod
    def _api_search(query: str, limit: int) -> list:
        import json
        import urllib.parse
        import urllib.request

        url = "https://rutube.ru/api/search/video/?" + urllib.parse.urlencode(
            {"query": query, "limit": limit}
        )
        request = urllib.request.Request(
            url, headers={"User-Agent": "EngineX-Player/1.0"}
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            data = json.loads(response.read().decode("utf-8"))
        return list((data or {}).get("results") or [])

    def fetch(self, seeds: Seeds, n: int) -> list:
        self._turn += 1
        queries: list[tuple[str, str]] = []
        for artist in seeds.artists[:2]:
            queries.append((artist, f"artist:{artist}"))
        for tag in (seeds.mood_tags + seeds.tags)[:2]:
            queries.append((f"{tag} music", f"tag:{tag}"))
        if not queries:
            queries.append(("музыка", "cold"))
        per_query = max(5, min(int(n), 12))
        out = []
        for query, via in queries:
            try:
                items = self._search(query, per_query)
            except Exception as e:  # один запрос не ломает остальные
                log.warning("rutube source: %s -> %s", query, e)
                continue
            for item in items:
                candidate = self._to_candidate(item, via)
                if candidate is not None:
                    out.append(candidate)
        return out

    def _to_candidate(self, item: dict, via: str = "") -> Candidate | None:
        if not isinstance(item, dict):
            return None
        vid = str(item.get("id") or "")
        if not vid or item.get("is_deleted"):
            return None
        duration = item.get("duration")
        if duration and duration > self.max_duration_s:
            return None
        author = item.get("author")
        artist = str(author.get("name") or "") if isinstance(author, dict) else ""
        return Candidate(
            track_id=f"rutube:{vid}",
            title=str(item.get("title") or ""),
            artist=artist,
            kind="music",
            source="rutube",
            duration_ms=int(duration * 1000) if duration else None,
            url=item.get("video_url") or f"https://rutube.ru/video/{vid}/",
            via=via,
            thumbnail=item.get("thumbnail_url"),
        )


class RadioBrowserSource:
    """Станции по тегам из radio-browser.info. По умолчанию в волну не попадает (kinds = {"music"}):
    включите "radio" в WaveSettings.kinds."""

    name = "radio"
    kind = "radio"

    def __init__(
        self,
        base: str = "https://de1.api.radio-browser.info",
        http_get_json: Callable[[str], list] | None = None,
        timeout: float = 8.0,
    ):
        self.base = base.rstrip("/")
        self.timeout = timeout
        self._get = http_get_json or self._http_get_json

    def _http_get_json(self, url: str) -> list:
        import json
        import urllib.request

        req = urllib.request.Request(url, headers={"User-Agent": "EngineX-Player/1.0"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def fetch(self, seeds: Seeds, n: int) -> list:
        tags = (seeds.mood_tags + seeds.tags)[:3] or ["pop"]
        out = []
        for tag in tags:
            url = (
                f"{self.base}/json/stations/bytag/{quote(tag)}"
                f"?limit={n}&hidebroken=true&order=votes&reverse=true"
            )
            try:
                stations = self._get(url)
            except Exception as e:
                log.warning("radio source: %s -> %s", url, e)
                continue
            for st in stations:
                uid = st.get("stationuuid")
                if not uid:
                    continue
                out.append(
                    Candidate(
                        track_id=f"radio:{uid}",
                        title=st.get("name", ""),
                        artist=st.get("name", ""),
                        tags=st.get("tags") or (),
                        kind="radio",
                        source="radio",
                        url=st.get("url_resolved") or st.get("url"),
                    )
                )
        return out


# ----------------------------------------------------------------------------- волна
class Wave:
    def __init__(
        self,
        profile: TasteProfile,
        sources: Iterable,
        settings: WaveSettings | None = None,
        rng: random.Random | None = None,
        now: Callable[[], float] = time.time,
        timeout: float = 12.0,
    ):
        self.profile = profile
        self.sources = list(sources)
        self.settings = settings or WaveSettings()
        self.rng = rng or random.Random()
        self._now = now
        self.timeout = timeout
        self.seed_artist: str | None = None  # «похоже на то, что играет сейчас»
        self._consecutive_skips = 0
        self._served: dict[str, float] = {}
        self._recent_artists: deque = deque(maxlen=max(1, self.settings.artist_gap))

    # --- сбор кандидатов
    def fetch_candidates(self, n_per_source: int = 25) -> list:
        seeds = self.profile.seeds(mood=self.settings.mood_tags)
        if self.seed_artist:
            seeds.artists.insert(0, self.seed_artist)
        if not seeds.artists and not seeds.tags:
            seeds.tags = list(self.settings.cold_start_tags)
        names = self.settings.sources
        srcs = [s for s in self.sources if names is None or s.name in names]
        if not srcs:
            return []
        ex = ThreadPoolExecutor(max_workers=len(srcs))
        futs = [(s, ex.submit(s.fetch, seeds, n_per_source)) for s in srcs]
        deadline = time.monotonic() + self.timeout
        out, seen_ids, seen_songs = [], set(), set()
        for src, fut in futs:
            try:
                result = fut.result(timeout=max(0.0, deadline - time.monotonic()))
            except FutureTimeout:
                log.warning("source %s: таймаут, пропускаю", src.name)
                continue
            except Exception:
                log.exception("source %s: ошибка, пропускаю", src.name)
                continue
            for c in result:
                key = (c.artist_norm, norm_artist(c.title))
                if c.track_id in seen_ids or (c.title and key in seen_songs):
                    continue
                seen_ids.add(c.track_id)
                if c.title:
                    seen_songs.add(key)
                out.append(c)
        ex.shutdown(wait=False, cancel_futures=True)
        return out

    # --- оценка
    def _is_familiar(self, c: Candidate) -> bool:
        return self.profile.artists.get(c.artist_norm, 0.0) >= FAMILIAR_THRESHOLD

    def score(self, c: Candidate) -> float:
        p = self.profile
        a = p.artists.get(c.artist_norm, 0.0)
        tags = [t for t in c.tags if t not in IGNORED_TAGS]
        t_mean = sum(p.tags.get(t, 0.0) for t in tags) / len(tags) if tags else 0.0
        s = math.tanh(a / 3.0) + 0.4 * math.tanh(t_mean)
        # вкус этого времени суток: артист, кого слушают сейчас по привычке
        daypart_w = p.daypart_artists.get(daypart_of_ts(self._now()), {}).get(
            c.artist_norm, 0.0
        )
        if daypart_w:
            s += 0.3 * math.tanh(daypart_w / 3.0)
        # темы из названий: слова из любимых треков в заголовке кандидата
        artist_word_set = set(re.findall(r"[a-zа-яё0-9]+", c.artist_norm))
        title_vals = [
            p.title_words.get(w, 0.0) for w in _title_words(c.title, artist_word_set)
        ]
        if title_vals:
            s += 0.3 * math.tanh((sum(title_vals) / len(title_vals)) / 3.0)
        if any(m in c.tags for m in self.settings.mood_tags):
            s += 0.3
        if self.seed_artist and c.artist_norm == self.seed_artist:
            s += 0.5
        return s

    def explain(self, c: Candidate) -> str:
        p = self.profile
        if self.seed_artist and c.artist_norm == self.seed_artist:
            return "Похоже на то, что играет сейчас"
        if p.artists.get(c.artist_norm, 0.0) >= FAMILIAR_THRESHOLD:
            return f"Вы часто слушаете {c.artist}"
        artist_word_set = set(re.findall(r"[a-zа-яё0-9]+", c.artist_norm))
        title_hits = sorted(
            (
                w
                for w in _title_words(c.title, artist_word_set)
                if p.title_words.get(w, 0.0) > 1.0
            ),
            key=lambda w: -p.title_words[w],
        )
        if title_hits:
            return "Тема из ваших треков: " + ", ".join(title_hits[:2])
        if any(m in c.tags for m in self.settings.mood_tags):
            return "Под настроение"
        via = getattr(c, "via", "")
        if via.startswith("artist:"):
            return "Похоже на " + via.split(":", 1)[1]
        if via.startswith("mix:"):
            return "Из микса по вашему треку"
        hits = sorted(
            (t for t in c.tags if t not in IGNORED_TAGS and p.tags.get(t, 0.0) > 0),
            key=lambda t: -p.tags[t],
        )
        if hits:
            return "Похоже на ваши любимые: " + ", ".join(hits[:2])
        return "Новое для вас"

    def _allowed(self, c: Candidate, now: float) -> bool:
        if c.kind not in self.settings.kinds or c.track_id in self._served:
            return False
        if self.profile.is_banned(c.track_id, c.artist_norm, now):
            return False
        last = self.profile.recent.get(c.track_id)
        return last is None or now - last >= TRACK_COOLDOWN_S

    def _choose(self, group: list, blocked) -> Candidate | None:
        blocked = blocked or ()
        eligible = [
            c for c in group if not (_diversity_key(c) and _diversity_key(c) in blocked)
        ][:5]
        if not eligible:
            return None
        weights = [
            math.exp(c.score / 0.5) for c in eligible
        ]  # лучшие чаще, но не всегда
        return self.rng.choices(eligible, weights=weights, k=1)[0]

    # --- выбор
    def pick(self, candidates: list, n: int) -> list:
        now = self._now()
        pool = [c for c in candidates if self._allowed(c, now)]
        for c in pool:
            c.score = self.score(c)
            c.reason = self.explain(c)
        fam = sorted((c for c in pool if self._is_familiar(c)), key=lambda c: -c.score)
        disc = sorted(
            (c for c in pool if not self._is_familiar(c)), key=lambda c: -c.score
        )
        gap = deque(self._recent_artists, maxlen=max(1, self.settings.artist_gap))
        use_gap = self.settings.artist_gap > 0
        artist_counts: dict[str, int] = defaultdict(int)
        out = []
        for _ in range(n):
            order = (
                (disc, fam)
                if self.rng.random() < self.effective_novelty()
                else (fam, disc)
            )
            chosen = None
            # не больше двух треков одного исполнителя на пачку
            saturated = {a for a, k in artist_counts.items() if k >= 2}
            strict = (set(gap) | saturated) if use_gap else saturated
            for blocked in (
                strict,
                saturated,
            ):  # сначала с соблюдением паузы, потом без
                for group in order:
                    chosen = self._choose(group, blocked)
                    if chosen:
                        break
                if chosen:
                    break
            if chosen is None:
                break
            for group in (fam, disc):
                if chosen in group:
                    group.remove(chosen)
            out.append(chosen)
            key = _diversity_key(chosen)
            if key:
                artist_counts[key] += 1
            self._served[chosen.track_id] = now
            gap.append(key)
        self._recent_artists = gap
        return out

    def next_batch(self, n: int = 8) -> list:
        return self.pick(self.fetch_candidates(), n)

    def effective_novelty(self) -> float:
        """Доля нового: после 5 пропусков подряд временно добавляем exploration."""
        novelty = self.settings.novelty
        if self._consecutive_skips >= 5:
            novelty = min(1.0, novelty + 0.3)
        return novelty

    def feedback(self, c: Candidate, action: str):
        """Мгновенно учитывает действие пользователя (like, dislike, skip, complete...)."""
        self.profile.apply(
            c.track_id, c.artist, c.tags, action, self._now(), title=c.title
        )
        self._served[c.track_id] = self._now()
        if action == "skip":
            self._consecutive_skips += 1
        elif action in ("like", "complete"):
            self._consecutive_skips = 0

    def feedback_rating(self, c: Candidate, rating) -> None:
        """Персональная оценка 1–5 сразу в живой профиль волны."""
        self.profile.apply_rating(
            c.track_id, c.artist, c.tags, rating, self._now(), title=c.title
        )
        if isinstance(rating, (int, float)) and rating >= 4:
            self._consecutive_skips = 0
