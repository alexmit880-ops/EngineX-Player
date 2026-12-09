# EngineX Player: видео- и аудио-системы

Краткая карта того, что уже есть, как оно устроено и где узкие места.
Файл можно использовать как отправную точку для планирования.

## 1. Общая картина

```
PyQt6 UI
  MusicWidget (главное окно)
    |- LyricsScreen        видео-панель, текст, субтитры, полноэкранный режим
    |- SongListWidget       списки треков, чипы-фильтры, строки с обложками
    |- IptvDialog           IPTV-плейлисты, каналы, сохранённые источники
    |- RadioBuilderDialog   конструктор радио (затравки)
    |- InfoDialog           описание трека/фильма
    |- MpvAudioPlayer       музыкальный движок (mpv, звук)
    |- LyricsScreen._mpv    видео-движок (mpv)
    |- _player              запасной движок Qt Multimedia / pygame

Фоновые потоки (QThread / daemon):
  DownloadWorker, StreamResolveWorker, VideoDownloadWorker, UrlResolveWorker,
  ArchiveSearchWorker, ArchiveItemWorker, RutubeSearchWorker,
  SoundCloudSearchWorker, IptvLoadWorker, CoverLoader, LyricsWorker,
  LrcLibWorker, EnvelopeWorker, WaveWorker, HomeFeedWorker ...

Внешние инструменты:
  mpv, ffmpeg/ffprobe, yt-dlp, ytmusicapi, PyQt6, pygame (опционально)

Данные:
  QSettings(HKCU\Software\SubQ\YouTubeMusicWidget), events.db (SQLite),
  audio_cache, video_cache, thumb_cache, crop_cache.json, iptv_cache.json,
  video.log, wave.log, crash.log
```

Главный принцип: **mpv - основной движок**, Qt Multimedia и pygame остаются
запасными на случай, если mpv нет или он не смог открыть файл.

---

## 2. Видео-система

### 2.1 Движки

**mpv (основной)** - класс `MpvEngine`:

- запускается отдельным процессом `mpv --wid=<hwnd> --input-ipc-server=<pipe>`;
- управление через JSON IPC (`QLocalSocket`, именованный канал), команды
  `loadfile`, `audio-add`, `seek`, `speed`, `volume`, `af`, `video-crop`,
  `sub-add`, `playlist-*`;
- события mpv: `file-loaded`, `end-file`, `property-change`
  (`audio-params`, `playlist-pos`, `metadata`, `paused-for-cache`), `idle`;
- встраивается в нативное дочернее окно `VideoCanvas.mpv_target()`;
- сторожок процесса (`_process_watch`) замечает падение mpv и сообщает наверх,
  чтобы канал/ролик перезапустился, а не молчал;
- `is_running()` проверяет реальный `poll()`, а не только наличие объекта.

Параметры запуска (`mpv_launch_args`): `hwdec=auto-safe`, `profile=high-quality`,
`scale/cscale=ewa_lanczossharp`, `video-sync=display-resample`, интерполяция,
дебандинг, tone-mapping HDR→SDR, ICC-профиль.

**Qt Multimedia (запасной)** - `QMediaPlayer` + `QAudioOutput` → `QVideoSink` →
`VideoCanvas` (кадр приходит `QImage`, рисуется `QPainter`). Включается, если mpv
не найден или не открыл файл.

### 2.2 Как открывается видео

| Источник | Путь |
|---|---|
| YouTube | `StreamResolveWorker` (yt-dlp) → прямые video/audio URL → mpv; либо `VideoDownloadWorker` → локальный mp4 |
| Локальный файл | `_prepare_local_video` → mpv напрямую (любой формат); Qt-ветка при нужде перекодирует в H.264/AAC |
| IPTV / HLS | `_play_iptv_channel` → `_play_url_media` → mpv, `live=True`, заголовки из M3U |
| Rutube | `_start_rutube_video` → `UrlResolveWorker` → прямой CDN-поток → mpv |
| Любая ссылка | `_open_url` → `UrlResolveWorker` → `_play_url_media` |

Ключевая особенность: для видео-потоков mpv получает **прямой поток CDN**, а не
веб-страницу. Это же обходит рекламу веб-плеера Rutube/YouTube.

### 2.3 Возможности и режимы

- выбор качества (`auto`, `360p`…`1080p`, «Максимум»);
- авто-обрезка чёрных полей: `cropdetect` в отдельном потоке + кэш `crop_cache.json`;
- полноэкранный/театральный режим (`F`, `T`, `Esc`), плавный переход из компакта;
- скорость, громкость видео, mute, пауза, seek;
- субтитры: ASS через libass (mpv), дорожка YouTube (VTT), караоке-текст песни;
- компакт-режим: для видео окно 16:9 по высоте 360 px;
- сторожок зависаний: если позиция не растёт 12–25 с, поток переподключается;
- живой профиль: `video-sync=audio`, без интерполяции, ограниченный кэш,
  `network-timeout`, индикация «Буферизация…».

### 2.4 Состояние

Есть два флага активности: `MusicWidget._video_active` и
`LyricsScreen._video_active`. Они синхронизируются сигналом `video_stopped`.
Это исторически самое частое место гонок - при рефакторинге их стоит свести
в одно состояние.

---

## 3. Аудио-система

### 3.1 Движки

**mpv (основной)** - `MpvAudioPlayer` поверх того же `MpvEngine`, но без окна:

- mpv запускается с `--no-video --vid=no`, звук идёт напрямую;
- плейлист mpv используется для **gapless**: следующий трек добавляется
  `loadfile ... append` заранее, `playlist-pos` сообщает о переходе;
- переподключение потока с растущей паузой (радио, IPTV, сетевые треки);
- `apply_audio_settings()` пересобирает фильтры под текущий источник/профиль.

**pygame (запасной)** - `AudioPlayer` + `HttpAudioStream` + `ffplay` для потоков.
Включается, только если mpv недоступен.

### 3.2 Откуда берётся звук

- YouTube - yt-dlp, оригинал в кэше (Opus/m4a/mp4);
- SoundCloud - yt-dlp;
- Rutube - yt-dlp (мультиплексный mp4, из него играется звук);
- Internet Archive - прямой mp3/ogg/flac URL;
- локальные файлы - mpv играет как есть;
- интернет-радио - radio-browser каталог, прямой поток, icy-metadata;
- IPTV - звук идёт из видео-движка (общий mpv).

### 3.3 Цепочка фильтров

Для музыки (`mpv_music_chain`):

```
EQ (60/250/3000/12000 Гц)
  -> нормализация: loudnorm | dynaudnorm | off
  -> 5.1: upmix surround + layout + калибровка (pan/adelay) + лимитер
     или стерео-профиль: stereowiden | crossfeed
```

Для видео (`mpv_audio_chain`) - то же без EQ/нормализации, плюс DRC:
`ad-lavc-o drc_scale` = 0 / 0.5 / 1.0 для режимов `off` / `movie` / `night`.

**5.1 и калибровка:**
- `mpv_51=true` включает вывод `audio-channels=5.1`;
- `upmix_mode`: `auto` (апмикс только стерео), `always`, `off`;
- расстояния до колонок превращаются в задержки `adelay` (343 м/с);
- уровни (trim dB) - в усиление `pan`, центр можно поднять отдельно;
- после апмикса всегда лимитер.

### 3.4 Кэш и стабильность

- `audio_cache` хранит оригиналы без перекодирования, лимит 2 ГБ,
  вытеснение по возрасту (`prune_audio_cache`);
- `find_cached_audio` принимает и мультиплексные контейнеры (mp4/mkv/ts);
- при отсутствии отдельной аудио-дорожки выбирается лёгкий мультиплекс
  (≤480p), а не максимальное качество;
- обложки: дисковый кэш `thumb_cache`, загрузка в фоне, повтор при сбое,
  запасное превью YouTube, вшитые обложки локальных файлов через ffmpeg.

---

## 4. Данные и настройки

`QSettings("SubQ", "YouTubeMusicWidget")` хранит: громкость, профиль звука,
5.1/апмикс, калибровку, DRC, нормализацию, качество видео, геометрию окна,
понравившиеся/дизлайки, историю, сохранённые IPTV-плейлисты, затравки радио.

`EventLog` (SQLite `events.db`) - журнал прослушиваний для «Моей волны»:
`play`, `complete`, `skip`, `like`, `dislike`, `undislike`, `unlike` + `via`.

Кэши: `audio_cache`, `video_cache`, `thumb_cache`, `crop_cache.json`,
`iptv_cache.json`. Логи: `video.log`, `wave.log`, `crash.log`, `qt.log`.

---

## 5. Что уже работает хорошо

- единый mpv-движок и для видео, и для звука (меньше расхождений);
- устойчивое переподключение IPTV/радио, сторожок зависаний, надзор за mpv;
- 5.1-апмикс, калибровка, DRC, лимитер;
- gapless-переходы музыки через плейлист mpv;
- субтитры: дорожка ролика, ASS/libass, караоке-текст;
- компакт-режим и театр;
- несколько источников: YouTube, SoundCloud, Rutube, Archive, радио, IPTV, локальные файлы.

## 6. Ограничения и узкие места

**Архитектурные:**
- два флага видео-активности (`MusicWidget` и `LyricsScreen`) - источник гонок;
- YouTube-специфика размазана по коду (`_should_play_video`, `StreamResolveWorker`);
- нет единого интерфейса «источник → поток»: у каждого источника свой путь;
- нет сохранения очереди воспроизведения между запусками.

**Функциональные:**
- нет проверки «живости» IPTV-каналов, зеркал и запоминания рабочего источника;
- реклама ��нутри самого потока не фильтруется (обходится только реклама веб-плеера);
- нет выбора аудио-устройства / WASAPI exclusive;
- HDR только тонируется в SDR, без passthrough;
- из субтитров поддерживается VTT/ASS, но не SRT; нет сдвига таймингов;
- VK - только по ссылке, поиск требует токен;
- нет пользовательских плейлистов и менеджера загрузок;
- эквалайзер фиксированный, без пользовательских пресетов;
- 5.1-апмикс - простой `surround`, без продвинутых алгоритмов.

## 7. Куда двигаться дальше

**Надёжность видео (высокий приоритет):**
1. Проверка каналов IPTV в фоне (жив/мёртв, время проверки) + зеркала по имени/`tvg-id`.
2. Запоминать последний рабочий источник канала.
3. Показывать статистику буфера (`paused-for-cache`, `demuxer-cache-time`) в статусе.
4. Поддержка SRT и сдвига субтитров (`z`/`x`).

**Аудио:**
5. Выбор устройства вывода и WASAPI/ASIO exclusive.
6. Пресеты эквалайзера и ручной EQ.
7. ReplayGain для локальной музыки.
8. Кроссфейд между треками (осторожно с gapless).

**Источники:**
9. VK-поиск по токену (если пользователь готов его завести).
10. Yandex Music / VK Music - только с официальным доступом.
11. Rutube как источник видео в «Моей волне» (сейчас волна - звук).

**Архитектура и UX:**
12. Свести видео-состояние в один `MediaSession` (state machine).
13. Единый адаптер источников: `search()`, `resolve()`, `play_kind()`.
14. Сохранять очередь и позицию между запусками.
15. Пользовательские плейлисты и менеджер загрузок.
