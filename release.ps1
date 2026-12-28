<#
.SYNOPSIS
    Релиз EngineX Player: тесты -> сборка -> smoke -> установщик -> SHA-256 -> (опц.) публикация.

.DESCRIPTION
    Один скрипт выпуска. По умолчанию только собирает и проверяет; публикация на GitHub -
    только с флагом -Publish. См. BUILD.md.

.PARAMETER Version
    Версия релиза. По умолчанию берётся из installer.iss (#define AppVersion).

.PARAMETER Publish
    Создать GitHub-релиз v<Version> с установщиком (gh CLI).

.PARAMETER SkipTests
    Пропустить pytest (не рекомендуется: гейт релиза).

.PARAMETER AllowDirty
    Не падать на грязном рабочем дереве git.

.EXAMPLE
    .\release.ps1
    .\release.ps1 -Publish
#>
param(
    [string]$Version,
    [switch]$Publish,
    [switch]$SkipTests,
    [switch]$AllowDirty
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not $Version) {
    $iss = Get-Content installer.iss -Raw
    if ($iss -match '#define AppVersion "([^"]+)"') { $Version = $Matches[1] }
    else { throw "AppVersion not found in installer.iss" }
}
Write-Host "=== EngineX Player release $Version ==="

# --- чистое дерево -------------------------------------------------------------
$dirty = git status --porcelain
if ($dirty -and -not $AllowDirty) {
    Write-Host $dirty
    throw "Working tree is dirty (commit/stash, or use -AllowDirty)"
}

# --- тесты ---------------------------------------------------------------------
if (-not $SkipTests) {
    $deselect = @()
    $qfile = "docs\TEST_QUARANTINE.txt"
    if (Test-Path $qfile) {
        foreach ($line in Get-Content $qfile) {
            $t = $line.Trim()
            if ($t -and -not $t.StartsWith("#")) {
                $deselect += @("--deselect", $t.Split("|")[0].Trim())
            }
        }
    }
    New-Item -ItemType Directory -Force dist | Out-Null
    # прошлый установщик в dist не должен влиять на тесты: winget-тест
    # сверяет манифест с dist\EngineX-Player-Setup.exe, если файл на месте
    Remove-Item "dist\EngineX-Player-Setup.exe" -Force -ErrorAction SilentlyContinue
    Write-Host "--- pytest (quarantine excluded: $($deselect.Count / 2)) ---"
    # Нативные падения импорта/виджетов флапят длинные процессы pytest;
    # набор гоняется чанками по 50 тестов отдельными процессами с повторами
    # (см. наблюдения в docs/TEST_QUARANTINE.txt).
    Remove-Item "dist\release-tests-$Version.txt" -ErrorAction SilentlyContinue
    $testOk = $true
    foreach ($tf in (Get-ChildItem tests\test_*.py | Select-Object -ExpandProperty FullName)) {
        $rel = $tf.Replace((Get-Location).Path + "\", "")
        $ids = @()
        for ($try = 1; $try -le 3 -and $ids.Count -eq 0; $try++) {
            $ids = @(& .venv\Scripts\python.exe -m pytest --collect-only -q @deselect $rel 2>$null | Where-Object { $_ -match '^tests/' })
        }
        if ($ids.Count -eq 0) {
            Write-Warning "pytest collect failed: $rel"
            $testOk = $false
            continue
        }
        for ($i = 0; $i -lt $ids.Count; $i += 50) {
            $slice = @($ids[$i..([math]::Min($i + 50, $ids.Count) - 1)])
            $chunkOk = $false
            foreach ($attempt in 1..4) {
                & .venv\Scripts\python.exe -m pytest -q @slice 2>&1 | Tee-Object -FilePath "dist\release-tests-$Version.txt" -Append
                if ($LASTEXITCODE -eq 0) { $chunkOk = $true; break }
                Write-Warning "pytest $rel chunk@$i attempt $attempt failed (native flake; see docs/TEST_QUARANTINE.txt)"
            }
            if (-not $chunkOk) { $testOk = $false }
        }
    }
    if (-not $testOk) { throw "Tests failed - see dist\release-tests-$Version.txt" }
} else {
    Write-Warning "Tests skipped"
}

# Закрываем запущенный плеер и его mpv: они мешают сборке (изолированные
# дочерние процессы PyInstaller умирают при живом плеере, проверено 17.12.2026).
Get-CimInstance Win32_Process -Filter "Name='EngineX Player.exe' OR Name='mpv.exe'" | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}
Start-Sleep -Seconds 1

# --- RIFE runtime (не в git: assets/rife/ в .gitignore) ----------------------
# Рантайм RIFE (Python + VapourSynth + веса) в репозитории не хранится:
# качается один раз с релиза mpv-RIFE и кладётся в assets\rife.
# Без него приложение просто отключает режим RIFE (см. main.rife_asset_dir).
$rifeDir = "assets\rife"
if (-not ((Test-Path "$rifeDir\rife.vpy") -and (Test-Path "$rifeDir\python.exe"))) {
    Write-Host "--- RIFE runtime: downloading bundle ---"
    $rifeZip = "$env:TEMP\mpv-RIFE-v1.0.0-win64.zip"
    $rifeUrl = "https://github.com/Lafourkad/mpv-RIFE/releases/download/v1.0.0/mpv-RIFE-v1.0.0-win64.zip"
    Invoke-WebRequest $rifeUrl -OutFile $rifeZip -UseBasicParsing
    $rifeExtract = "$env:TEMP\mpv-rife-extract"
    Remove-Item $rifeExtract -Recurse -Force -ErrorAction SilentlyContinue
    Expand-Archive $rifeZip -DestinationPath $rifeExtract -Force
    $vpy = Get-ChildItem $rifeExtract -Recurse -Filter rife.vpy | Select-Object -First 1
    if (-not $vpy) { throw "rife.vpy not found in downloaded bundle" }
    New-Item -ItemType Directory -Force $rifeDir | Out-Null
    Copy-Item "$($vpy.Directory.FullName)\*" $rifeDir -Recurse -Force
    Write-Host "RIFE runtime installed to $rifeDir"
}

# --- чистая сборка -------------------------------------------------------------
Remove-Item build -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item "dist\EngineX Player.exe", "dist\EngineX-Player-Setup.exe" -Force -ErrorAction SilentlyContinue

# PyInstaller isolated-spawn workaround для uv-trampoline venv (см. BUILD.md).
# Идемпотентно: применяем, только если ветка handle_list ещё на месте.
$parentPy = ".venv\Lib\site-packages\PyInstaller\isolated\_parent.py"
if (Test-Path $parentPy) {
    $src = Get-Content $parentPy -Raw
    if ($src -match "if os\.name != 'nt':") {
        Copy-Item $parentPy "$parentPy.bak" -Force
        $src = $src.Replace(
            "if os.name != 'nt':",
            "if True:  # patched for uv-trampoline venv (see BUILD.md)"
        )
        Set-Content $parentPy $src -Encoding utf8 -NoNewline
        Write-Host "applied PyInstaller isolated-spawn patch (venv-local, .bak saved)"
    }
}

Write-Host "--- PyInstaller ---"
# Предпочитаем .venv-build (стандартный venv, настоящий python.exe, патч не нужен);
# fallback — .venv с патчем isolated-spawn выше.
$buildPy = ".venv\Scripts\python.exe"
if (Test-Path ".venv-build\Scripts\python.exe") { $buildPy = ".venv-build\Scripts\python.exe" }
Write-Host "build python: $buildPy"
$buildOk = $false
foreach ($attempt in 1..4) {
    & $buildPy -m PyInstaller --noconfirm --onefile --windowed --name "EngineX Player" --collect-data ytmusicapi --add-data "assets;assets" --distpath dist --workpath build --specpath . main.py
    if ($LASTEXITCODE -eq 0) { $buildOk = $true; break }
    Write-Warning "PyInstaller attempt $attempt failed (native flake; see docs/TEST_QUARANTINE.txt)"
    Remove-Item build -Recurse -Force -ErrorAction SilentlyContinue
}
if (-not $buildOk) { throw "PyInstaller failed" }

# --- smoke ---------------------------------------------------------------------
Write-Host "--- smoke ---"
if (-not (Test-Path "docs\THIRD_PARTY_LICENSES.txt")) { throw "docs\THIRD_PARTY_LICENSES.txt missing" }
$mpvOut = ""
foreach ($attempt in 1..3) {
    $mpvOut = & .venv\Scripts\python.exe -c "import main; print(main._find_mpv() or '')"
    if ($mpvOut | Select-String -SimpleMatch "mpv") { break }
    Write-Warning "mpv probe attempt $attempt failed (native flake)"
}
if (-not ($mpvOut | Select-String -SimpleMatch "mpv")) { throw "mpv not found by app (_find_mpv)" }
Write-Host "mpv found"

$exePath = (Resolve-Path "dist\EngineX Player.exe").Path
$existing = Get-CimInstance Win32_Process -Filter "Name='EngineX Player.exe'" -ErrorAction SilentlyContinue
if ($existing) {
    throw "Another EngineX Player instance is running (pids: $($existing.ProcessId -join ', ')). Close it before smoke (single-instance mutex blocks the second copy)."
}
Start-Process $exePath | Out-Null
$ok = $false
$wins = @()
for ($waited = 0; $waited -lt 30 -and -not $ok; $waited += 3) {
    Start-Sleep -Seconds 3
    $wins = Get-CimInstance Win32_Process -Filter "Name='EngineX Player.exe'" |
        Where-Object ExecutablePath -EQ $exePath
    foreach ($w in $wins) {
        $g = Get-Process -Id $w.ProcessId -ErrorAction SilentlyContinue
        if ($g -and $g.MainWindowTitle -eq "EngineX Player" -and $g.Responding) { $ok = $true }
    }
}
$wins | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
if (-not $ok) { throw "Smoke failed: app window did not come up healthy" }
Write-Host "smoke OK (window up, responding)"

# --- установщик + хэш ----------------------------------------------------------
Write-Host "--- Inno Setup ---"
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
$hash = (Get-FileHash "dist\EngineX-Player-Setup.exe" -Algorithm SHA256).Hash
Write-Host "SHA256: $hash"

if ($Publish) {
    $notes = "dist\release-notes-$Version.md"
    @"
## EngineX Player $Version

SHA-256: ``$hash``

Проверка в PowerShell: ``certutil -hashfile EngineX-Player-Setup.exe SHA256``
"@ | Set-Content $notes -Encoding utf8
    $branch = (git rev-parse --abbrev-ref HEAD).Trim()
    if (-not $branch -or $branch -eq "HEAD") { throw "cannot determine git branch for push" }
    git push origin "HEAD:$branch"
    if ($LASTEXITCODE -ne 0) { throw "git push failed" }
    $tagRev = (git rev-list -n 1 "v$Version" 2>$null)
    if ($tagRev) {
        $headRev = (git rev-parse HEAD).Trim()
        if ($tagRev.Trim() -ne $headRev) { throw "tag v$Version already exists at a different commit" }
    } else {
        git tag "v$Version"
        if ($LASTEXITCODE -ne 0) { throw "git tag failed" }
    }
    git push origin "v$Version"
    if ($LASTEXITCODE -ne 0) { throw "git push tag failed" }
    gh release create "v$Version" "dist\EngineX-Player-Setup.exe" --title "EngineX Player $Version" --notes-file $notes
    if ($LASTEXITCODE -ne 0) { throw "gh release create failed" }
    Write-Host "published v$Version"
}
Write-Host "=== done: dist\EngineX-Player-Setup.exe ($hash) ==="
