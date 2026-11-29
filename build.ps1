<#  Glomic Game Optimizer V2.0 - build the app and the Windows installer.
    Run from the project folder in PowerShell:   .\build.ps1
    Requires: Python 3.11+ (py launcher), and Inno Setup 6 (ISCC.exe) for the installer step. #>
param([switch]$SkipInstaller)   # -SkipInstaller: build only the app folder/exe, no Setup.exe
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$appIcon = "assets\GlomicGameOptimizerApp.ico"
$setupIcon = "assets\GlomicGameOptimizerInstaller.ico"
if (-not (Test-Path $appIcon)) { throw "Missing $appIcon (the purple lightning-bolt app icon)." }
if (-not $SkipInstaller -and -not (Test-Path $setupIcon)) {
  throw "Missing $setupIcon. Provide the retro installer icon image and convert it to .ico (see README > Icons), or run: build.ps1 -SkipInstaller The build will not substitute a different icon."
}

# Prefer a well-supported Python (3.12, then 3.11); fall back to whatever "py -3" finds.
$made = $false
foreach ($v in @("3.12", "3.11")) {
  if (-not $made) { & py "-$v" -m venv .venv 2>$null; if ($LASTEXITCODE -eq 0) { $made = $true; Write-Host "Using Python $v" } }
}
if (-not $made) { & py -3 -m venv .venv; if ($LASTEXITCODE -ne 0) { throw "No usable Python found. Install Python 3.12 (winget install Python.Python.3.12)." }; Write-Host "Using default Python 3 (newest versions may lack package support)" }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

Write-Host "== Running tests ==" -ForegroundColor Cyan
& .\.venv\Scripts\python.exe -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Tests failed; not building." }

Write-Host "== Building app (PyInstaller, one-folder, windowed) ==" -ForegroundColor Cyan
& .\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --windowed --name GlomicGameOptimizerV2 `
  --icon $appIcon --add-data "frontend;frontend" --add-data "assets\GlomicGameOptimizerApp.ico;assets" app.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

if ($SkipInstaller) { Write-Host "App built: dist\GlomicGameOptimizerV2\GlomicGameOptimizerV2.exe (installer skipped)" -ForegroundColor Green; exit 0 }
$iscc = @("$env:ProgramFiles(x86)\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { Write-Warning "Inno Setup 6 not found. App built in dist\GlomicGameOptimizerV2; install Inno Setup and rerun for the installer."; exit 0 }
Write-Host "== Building installer ==" -ForegroundColor Cyan
& $iscc "installer\GlomicGameOptimizerV2.iss"
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed." }
Write-Host "Done: installer\Output\GlomicGameOptimizerV2Setup.exe" -ForegroundColor Green
