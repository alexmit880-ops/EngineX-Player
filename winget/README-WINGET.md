# WinGet manifest (staging)

Черновик манифеста для [winget-pkgs](https://github.com/microsoft/winget-pkgs)
в этом репозитории: `SubQ.EngineXPlayer/1.2.69/`.

## Предусловия

1. Репозиторий EngineX-Player должен быть **публичным** — иначе URL
   установщика недоступен валидатору winget.
2. Установщик не подписан кодом: Windows SmartScreen предупредит при первом
   запуске. В манифесте это не блокирует публикацию, но честно отражено
   в README.

## Проверка локально

```powershell
winget validate --manifest winget\SubQ.EngineXPlayer\1.2.69
winget install --manifest winget\SubQ.EngineXPlayer\1.2.69
winget uninstall SubQ.EngineXPlayer
```

## Публикация (PR в microsoft/winget-pkgs)

1. Форкнуть `microsoft/winget-pkgs`.
2. Скопировать папку в `manifests/s/SubQ/EngineXPlayer/1.2.69/`.
3. Открыть PR от форка; в описании указать: источник установщика (GitHub
   Release), SHA-256, ProductCode из `installer.iss`.
4. Пройти автоматическую валидацию бота (`winget validate` на серверах
   Microsoft качает установщик по URL — репозиторий обязан быть публичным).

## Обновление на новый релиз

1. Собрать релиз (`.\release.ps1 -Publish` печатает SHA-256).
2. Создать папку `winget/SubQ.EngineXPlayer/<новая версия>/` копированием
   предыдущей, обновить `PackageVersion`, `InstallerUrl`, `InstallerSha256`
   в трёх YAML.
3. PR в winget-pkgs по той же схеме.

Поля сверять с `installer.iss`: `AppVersion`, `AppId` (ProductCode —
GUID без удвоенных скобок Inno), `ArchitecturesAllowed=x64compatible` → `x64`.
