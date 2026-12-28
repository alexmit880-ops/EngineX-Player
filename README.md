<div align="center">

<img src="docs/banner.png" alt="EngineX Player" width="100%">

# EngineX Player

**Медиаплеер для Windows: музыка, видео, радио, IPTV и 5.1-звук в одном тёмном окне.**

> **EN:** Native Windows media player (PyQt6 + mpv) — YouTube Music, video,
> internet radio, IPTV and 5.1 sound in one window. AI video enhancement
> (Anime4K / FSR / RIFE frame interpolation) with overload protection, a
> personal "My Wave" recommender trained on your own listening journal,
> phone remote control via QR code with a shared jam queue, and no Electron.
> GPL-3.0. Install: `winget install SubQ.EngineXPlayer` (once the winget PR
> is merged) or grab the setup from [Releases](https://github.com/alexmit880-ops/EngineX-Player/releases).

[![Release](https://img.shields.io/github/v/release/alexmit880-ops/EngineX-Player?label=release&color=f43f5e)](https://github.com/alexmit880-ops/EngineX-Player/releases)
[![Downloads](https://img.shields.io/github/downloads/alexmit880-ops/EngineX-Player/total?label=downloads&color=green)](https://github.com/alexmit880-ops/EngineX-Player/releases)
[![License: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-f43f5e)](LICENSE)
[![Platform: Windows 10+](https://img.shields.io/badge/platform-Windows%2010%2B-0078d4)](#требования)
[![Python: 3.11](https://img.shields.io/badge/python-3.11-3776ab)](https://www.python.org/)

[Скачать](#скачать) · [Возможности](#возможности) · [Тесты](#тесты) · [Сборка](#сборка) · [Архитектура](ARCHITECTURE.md) · [Ограничения](#ограничения)

</div>

---

## Возможности

**Видео**
- mpv (gpu-next, d3d11va, HDR→SDR tone mapping) с запасным путём на QtMultimedia;
- YouTube, локальные файлы и ссылки любых сервисов, которые умеет `yt-dlp`;
- мгновенный старт потоком (без ожидания полной загрузки), качество до максимального;
- арт-обложки YouTube Music автоматически заменяются настоящим клипом;
- полный экран без рамок, плавающее управление с автоскрытием и курсором.

**Звук**
- mpv как единый аудио-движок (pygame остаётся запасным без mpv);
- 5.1: апмикс стерео, калибровка (расстояния, уровни, центр), DRC
  (AC-3/E-AC-3 — по метаданным dynrng, остальные кодеки — компрессор);
- профили Стерео / Кино / Наушники (5.1 в наушниках сводится бинаурально, HRTF),
  pass-through битстрима AC3/DTS/TrueHD на ресивер, нормализация loudnorm или dynaudnorm;
- gapless: предзагрузка следующего трека в плейлист mpv;
- кэш оригиналов (Opus/m4a без перекодирования) и кэш видео.
- отказоустойчивость звука (1.2.35): запасной аудиопоток предзагружается в фоне
  с другого инстанса — при отказе основного движок сразу пробует его; ретраи
  лесенкой 1,8/2,2/2,6/3 с, свежих URL — два шанса, полная перезагрузка клипа
  становится последним средством.

**Источники**
- YouTube Music (поиск, чарты, подборки) и SoundCloud;
- Internet Archive: встроенный поиск и воспроизведение;
- интернет-радио (radio-browser) и IPTV (M3U-плейлист из файла или ссылки);
- каталог сервисов и вставка ссылки прямо в поиск.

**«Моя волна»**
- бесконечный поток по вкусу: профиль из журнала прослушиваний (SQLite),
  затухание весов, дизлайки и баны исполнителей;
- источники-кандидаты (YouTube-микс по лайкам, поиск по исполнителям и тегам,
  radio-browser), параллельный сбор с кэшем;
- подписи «почему играет», чипы настроения, ползунок «знакомое ↔ новое»;
- обратная связь от лайков, дизлайков и пропусков.

**Интерфейс**
- тёмная тема с единым акцентом, векторные иконки (без эмодзи) и HiDPI;
- библиотека: понравившиеся, дизлайки, история, Replay Mix;
- журнал событий в SQLite (проигрывания, лайки, пропуски) с колонкой `via`;
- синхронизация избранного через общий JSON-файл в OneDrive (телефон ↔ компьютер):
  слияние по времени записи, удаление лайка переносится тоже, при равной метке
  побеждает лайк, затем дизлайк (правило одинаково на компьютере и телефоне);
- SponsorBlock: автоматический пропуск рекламных и служебных отрезков
  на видео с YouTube (отключается в меню настроек);
- тексты песен: YouTube Music → LRCLIB (синхронизированный и обычный) →
  lyrics.ovh, в том числе для локальных файлов;
- таймер сна: остановка через 10–90 минут с плавным затуханием громкости
  в последние 30 секунд;
- скробблинг прослушиваний в ListenBrainz и Last.fm (токен/ключи — в меню настроек);
- статистика прослушиваний из журнала событий: итоги, топы артистов и треков,
  распределение по дням недели и часам;
- импорт плейлиста по ссылке: вставить URL плейлиста YouTube Music — треки
  появятся в списке результатов;
- счётчик дизлайков ReturnYouTubeDislike рядом с названием альбома
  (отключается в меню настроек);
- сохранение геометрии окна и пропорций списков;
- компактный режим, системный трей, один экземпляр приложения.

**Новое в 1.2.85**
- источники одного канала с разных провайдеров больше не дробятся
  на несколько карточек в IPTV-списке: «Звезда» и подобные показываются
  один раз со всеми источниками.

**Новое в 1.2.84**
- буфер IPTV перестроен против замираний: запас кэша демюксера 256 МиБ,
  живой поток держит отставание от эфира до 30 с (старт канала может
  занять до ~5 с на прямых потоках), переподключение и на закрытии
  соединения сервером; клавиша I открывает список IPTV, T снова
  переключает театральный режим.

**Новое в 1.2.83 (IPTV)**
- удобный список IPTV-каналов: поиск по названию, избранное и недавние,
  проверка выбранного канала, живой источник выбирается автоматически;
- переключение каналов стрелками ←/→ прямо во время просмотра IPTV,
  плашка с названием канала, кнопка «ТВ» и клавиша I открывают список
  (клавиша T по-прежнему переключает театральный режим);
- добавлены каналы Триколор: «Живи! (Спортивный)», «Живи Активно»,
  «Волейбол», «Спортивный», «Матч ТВ HD», «Матч! Арена/Игра/Страна»,
  «Матч Премьер», «КХЛ», «CGTN Русский», «Магас», «Ямал Медиа»,
  «TV Губерния», «Чаваш Ен», «Буряад ТВ» и др.

**Новое в 1.2.78–1.2.80**
- панель «Статистика видео» (источник/вывод, кодек, потери кадров, ступень
  governor) и сравнение «до/после» для апскейлеров — улучшение временно
  снимается одной кнопкой, настройки при этом не меняются;
- история прослушиваний со статистикой: серии дней, самый загруженный день,
  персональные оценки треков 1–5 (⋮ в списке) и экспорт в CSV/JSON;
- управление с телефона по QR: пульт, поиск, текущий список и любимое,
  jam-очередь совместного прослушивания (хост играет на компьютере);
- «Волна» v2: вкус по времени суток, темы из названий треков, оценки 1–5
  как сильный сигнал, exploration после серии пропусков;
- резервный поток при блокировках YouTube (Invidious после второй попытки) и
  авто-снижение качества при перегрузке рендера;
- видеоулучшение: FSR 1.0 + Adaptive Sharpen, Anime4K CNN, RIFE 4.6
  (интерполяция), RTX VSR/HDR на NVIDIA RTX.

## Скачать

Через winget (после мержа [PR в winget-pkgs](https://github.com/microsoft/winget-pkgs/pull/517876)):

```powershell
winget install SubQ.EngineXPlayer
```

Или вручную:

Готовые сборки публикуются в [Releases](https://github.com/alexmit880-ops/EngineX-Player/releases):

1. откройте последний релиз и скачайте установщик (`EngineX-Player-Setup.exe` для Windows или `EngineX-Player-macOS.dmg` для macOS — Apple Silicon, сборка в GitHub Actions, без нотаризации: первый запуск — правый клик → «Open»);
2. сверьте SHA-256 с значением из описания релиза:
   ```powershell
   certutil -hashfile EngineX-Player-Setup.exe SHA256
   ```
3. запустите установщик.

> Исполняемый файл не подписан цифровой подписью, поэтому Windows SmartScreen
> при первом запуске покажет предупреждение: «Подробнее» → «Выполнить в любом случае».
> Хэш из описания релиза позволяет отличить настоящий файл от подменённого.

### Из исходников

```powershell
git clone https://github.com/alexmit880-ops/EngineX-Player.git
cd EngineX-Player
uv venv --python 3.11
uv pip install -r requirements.txt
.venv\Scripts\python main.py
```

## Требования

- Windows 10+.
- Для запуска из исходников: Python 3.11 (рекомендуется [`uv`](https://docs.astral.sh/uv/)).

Внешние программы (ищутся в `PATH` и типичных местах установки):
- **ffmpeg** (например, `C:\ffmpeg\bin`);
- **mpv** (например, `C:\Program Files\MPV Player`) — основной видео/аудио движок.

Быстрая установка через winget:

```powershell
winget install Gyan.FFmpeg
# mpv: официальный установщик со страницы https://mpv.io/installation/
```

## Тесты

```powershell
.venv\Scripts\python -m pytest tests/ -q
```

Набор покрывает модель трека, журнал событий, кэши, 5.1-цепочки, gapless и
«Мою волну» (`wave_engine.py` + `tests/test_wave.py`). Виджетные тесты без
дисплея пропускаются.

## Сборка

```powershell
.venv\Scripts\pyinstaller.exe --noconfirm --onefile --windowed `
  --name "EngineX Player" --collect-data ytmusicapi `
  --distpath dist --workpath build --specpath . main.py
```

Готовый `dist\EngineX Player.exe` работает без Python. Установщик собирается
Inno Setup из `installer.iss`:

```powershell
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer.iss
```

`--collect-data ytmusicapi` обязателен: без него PyInstaller не включает файлы
переводов `ytmusicapi/locales/*/LC_MESSAGES/base.mo`, и `.exe` падает с
`FileNotFoundError: No translation file found for domain: 'base'`.

## Структура

```
EngineX-Player/
├── main.py            # приложение: UI, движки, сервисы (PyQt6)
├── wave_engine.py     # «Моя волна»: профиль вкуса и ранжирование (без Qt)
├── tests/
│   ├── conftest.py        # offscreen-платформа Qt для тестов без дисплея
│   ├── test_main.py       # приложение и сервисы
│   └── test_wave.py       # волна
├── docs/
│   ├── banner.png         # баннер README
│   ├── make_banner.py     # генератор баннера
│   └── THIRD_PARTY_LICENSES.txt
├── requirements.txt
├── installer.iss      # установщик Inno Setup
└── README.md
```

## Данные приложения

Настройки — в реестре (`SubQ/YouTubeMusicWidget`), кэши и журнал:

```
%LOCALAPPDATA%\SubQ\YouTubeMusicWidget\
├── events.db      # журнал прослушиваний (для волны и синхронизации)
├── video_cache\   # скачанные видео
├── audio_cache\   # оригиналы звука (Opus/m4a)
├── video.log      # диагностика видео
├── wave.log       # выборы и обратная связь волны
├── crash.log      # падения
└── qt.log         # сообщения Qt
```

Общий файл избранного для синхронизации между устройствами:
`%OneDrive%\enginex_library.json` (слияние по времени записи; включается/выключается
в меню «Синхронизация OneDrive»).

## Ограничения

- Подборки Rutube (категории) и SoundCloud (официальные сеты) читаются из
  неофициальных интерфейсов; при их сбое приложение отдаёт last-good кэш.
- YouTube может блокировать запросы по IP (bot-wall): приложение само
  пробует cookies из браузера (Chrome/Firefox/Edge, выбор в меню) и запасной
  Invidious-инстанс.
- DRM-сервисы (Spotify, Netflix и подобные) не поддерживаются.

## Лицензии и приватность

Приложение распространяется под **GNU GPL-3.0** (см. файл `LICENSE`):
это требование сборки на PyQt6 (GPL-3.0), исходный код — в этом репозитории.
Сторонние компоненты и внешние инструменты (mpv, ffmpeg, yt-dlp и др.) —
в [`docs/THIRD_PARTY_LICENSES.txt`](docs/THIRD_PARTY_LICENSES.txt) (также
вкладывается в установщик).

Приложение не требует входа в аккаунты и работает с открытыми данными сервисов.
Пользуйтесь им для личного прослушивания, соблюдая условия сервисов и авторские
права.

<div align="center">

Сделано для личного использования · [SubQ / EngineX](https://github.com/alexmit880-ops)

</div>
