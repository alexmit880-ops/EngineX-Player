# EngineX Player

Медиаплеер для Windows на PyQt6 + mpv: музыка, видео, радио, IPTV и 5.1-звук
в одном тёмном окне.

## Возможности

**Видео**
- mpv (gpu-next, d3d11va, HDR→SDR tone mapping) с запасным путём на QtMultimedia;
- YouTube, локальные файлы, ссылки любых сервисов, которые умеет `yt-dlp`;
- мгновенный старт потоком (без ожидания полной загрузки), качество до максимального;
- арт-обложки YouTube Music автоматически заменяются настоящим клипом;
- полный экран без рамок, плавающее управление с автоскрытием и курсором.

**Звук**
- mpv как единый аудио-движок (pygame остаётся запасным без mpv);
- 5.1: апмикс стерео, калибровка (расстояния, уровни, центр), DRC AC-3;
- профили Стерео / Кино / Наушники, нормализация loudnorm или dynaudnorm;
- gapless: предзагрузка следующего трека в плейлист mpv;
- кэш оригиналов (Opus/m4a без перекодирования) и кэш видео.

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
- сохранение геометрии окна и пропорций списков;
- компактный режим, системный трей, один экземпляр приложения.

## Требования

Windows 10+, для сборки — Python 3.11 (рекомендуется `uv`).

Внешние программы (ищутся в `PATH` и типичных местах установки):
- **ffmpeg** (например, `C:\ffmpeg\bin`);
- **mpv** (например, `C:\Program Files\MPV Player`) — основной видео/аудио движок.

## Установка и запуск

```powershell
cd C:\Users\btc\youtube_music_widget
uv venv --python 3.11
uv pip install -r requirements.txt
.venv\Scripts\python main.py
```

## Тесты

```powershell
.venv\Scripts\python -m pytest tests/ -q
```

Набор покрывает модель трека, журнал событий, кэши, 5.1-цепочки, gapless и
«Мою волну» (`wave_engine.py` + `tests/test_wave.py`). Виджетные тесты без дисплея
пропускаются.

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
youtube_music_widget/
├── main.py          # приложение: UI, движки, сервисы (PyQt6)
├── wave_engine.py   # «Моя волна»: профиль вкуса и ранжирование (без Qt)
├── tests/
│   ├── conftest.py     # offscreen-платформа Qt для тестов без дисплея
│   ├── test_main.py    # приложение и сервисы
│   └── test_wave.py    # волна
├── requirements.txt
├── installer.iss    # установщик Inno Setup
└── README.md
```

## Данные приложения

Настройки — в реестре (`SubQ/YouTubeMusicWidget`), кэши и журнал:

```
%LOCALAPPDATA%\SubQ\YouTubeMusicWidget\
├── events.db      # журнал прослушиваний (для волны)
├── video_cache\   # скачанные видео
├── audio_cache\   # оригиналы звука (Opus/m4a)
├── video.log      # диагностика видео
├── wave.log       # выборы и обратная связь волны
├── crash.log      # падения
└── qt.log         # сообщения Qt
```

## Лицензии и приватность

Приложение не требует входа в аккаунты и работает с открытыми данными сервисов.
Пользуйтесь им для личного прослушивания, соблюдая условия сервисов и авторские
права. DRM-сервисы (Spotify, Netflix и подобные) не поддерживаются.
