# Сборка и релиз EngineX Player

## Окружение (закреплено)

- Python 3.11 в `.venv` проекта (`uv venv`), PyInstaller **6.22.3**
  (+ pyinstaller-hooks-contrib — ставится автоматически как зависимость).
- Inno Setup 6: `%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe`.
- GitHub CLI (`gh`) — только для публикации (`-Publish`).

Версия приложения живёт в одном месте: `#define AppVersion` в `installer.iss`.
Тег релиза — `v<AppVersion>`. Поднимите версию в `.iss` перед релизом.

## Штатный путь (рекомендуется)

```powershell
.\release.ps1            # тесты + сборка + smoke + установщик + SHA-256
.\release.ps1 -Publish   # то же + публикация GitHub-релиза
```

Скрипт последовательно: проверяет чистое дерево git → гоняет pytest
(карантинные тесты из `docs\TEST_QUARANTINE.txt` исключаются и пишутся
в `dist\release-tests-<version>.txt`) → чистит `build/` и артефакты →
применяет известный workaround PyInstaller (см. ниже) → собирает exe →
smoke (окно «EngineX Player» отвечает, mpv находится, лицензии на месте) →
собирает установщик Inno → считает SHA-256 → при `-Publish` создаёт релиз.
Любое падение останавливает выпуск до загрузки.

## Ручная сборка (эквивалент скрипта)

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m PyInstaller --noconfirm --onefile --windowed `
  --name "EngineX Player" --collect-data ytmusicapi `
  --distpath dist --workpath build --specpath . main.py
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer.iss
(Get-FileHash dist\EngineX-Player-Setup.exe -Algorithm SHA256).Hash
gh release create v1.2.22 dist\EngineX-Player-Setup.exe `
  --title "EngineX Player 1.2.22" --notes-file dist\release-notes-1.2.22.md
```

Запуск сборки — именно `python -m PyInstaller`, а не `pyinstaller.exe` из venv:
в обёртке `.exe` sys.executable указывает на trampoline, и изолированный
подпроцесс PyInstaller теряет handle-list (см. ниже). Системный Python с
`PYTHONPATH` на venv **нельзя** использовать для сборки: анализатор подхватит
пакеты из системного site-packages, и exe может оказаться неработоспособным
(инцидент с первичным ассетом 1.2.21: «Unhandled exception in script»).

## Известная проблема: uv-trampoline и isolated hooks PyInstaller

Симптом: сборка умирает на хуках с
`OSError: [Errno 22] Invalid argument` в `PyInstaller/isolated/_child.py`
(`_open(write_to_parent, "wb")`). Причина: venv-питон на Windows — trampoline
(uv), который спавнит настоящий интерпретатор, и список хэндлов
(`STARTUPINFOEX.handle_list`), который PyInstaller передаёт изолированному
подпроцессу, теряется на промежуточном запуске.

Workaround (применяется автоматически в `release.ps1`, идемпотентно):
в `.venv\Lib\site-packages\PyInstaller\isolated\_parent.py` ветка спавна
`if os.name != 'nt':` заменяется на `if True:` (всегда `close_fds=False`),
перед правкой сохраняется `_parent.py.bak`. Патч локальный для venv,
в репозиторий не попадает; при обновлении PyInstaller в venv его придётся
применить заново (скрипт это проверит сам). Откат — восстановить из `.bak`.

## Карантин тестов

`docs\TEST_QUARANTINE.txt` — список нестабильных тестов с причиной.
Они исключены из релизного гейта, но запускаются вручную при разборе.
Полный набор без карантина гоняется обычной командой `pytest -q`;
для релиза значим именно скриптовый прогон с сохранённым выводом.

## RIFE runtime (`assets/rife/`)

Рантайм RIFE (Python + VapourSynth + веса) в репозитории не хранится
(каталог в `.gitignore`): `release.ps1` перед сборкой скачивает бандл
mpv-RIFE v1.0.0 с https://github.com/Lafourkad/mpv-RIFE/releases и кладёт
его в `assets\rife\`. Вручную: скачать `mpv-RIFE-v1.0.0-win64.zip`
и распаковать так, чтобы `assets\rife\rife.vpy` и `assets\rife\python.exe`
существовали. Без каталога приложение просто отключает режим RIFE.

## macOS (GitHub Actions)

Сборка — `.github/workflows/build-macos.yml` (раннер `macos-latest`,
Apple Silicon): PyInstaller собирает `.app`, в `Contents/Resources` кладутся
бинарники mpv/ffmpeg/ffprobe из Homebrew, их dylib-библиотеки собирает
dylibbundler в `Contents/Frameworks`, приложение подписывается ad-hoc
(`codesign --sign -`) и упаковывается в `.dmg`.

Запуск: вручную (workflow_dispatch, артефакт к прогону) или по тегу `v*`
(.dmg прикладывается к GitHub-релизу). Нотаризации нет (нет Apple Developer
ID): при первом запуске — правый клик → «Open». RIFE на macOS не бандлится
(режим сам отключён без рантайма), RTX VSR/HDR недоступны по железу.
