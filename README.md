# Glomic Game Optimizer V2.0

A local-first Windows 10/11 desktop utility: HTML/CSS/JS interface, Python backend (`psutil`, `pywebview`).
It measures real system state, previews every change, verifies results by reading them back, logs honestly,
and supports rollback. It does **not** promise FPS gains and never invents numbers.

## Run (development)
```powershell
py -3.11 -m venv .venv ; .\.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```
Needs the Microsoft Edge WebView2 runtime (preinstalled on current Windows 10/11).
On non-Windows systems the UI opens in read-only "limited mode" and Windows-only values show *unavailable*.

## Tests
```powershell
pip install -r requirements-dev.txt
python -m pytest -q            # backend unit tests (cross-platform; Windows tools are faked)
python tests/ui_smoke.py       # optional: headless Chromium loads all 10 pages against the real bridge
```

## Package & installer
```powershell
.\build.ps1
```
Runs tests, builds `dist\GlomicGameOptimizerV2` with PyInstaller, then `installer\Output\GlomicGameOptimizerV2Setup.exe`
with Inno Setup 6 (installed separately). Per-user install by default; no auto-start, services or scheduled tasks.

### Icons
| Icon | File | Used for |
|---|---|---|
| App icon (purple lightning-bolt hexagon) | `assets/GlomicGameOptimizerApp.ico` (+ `.png`, `frontend/assets/logo.png`) | exe, window/taskbar, shortcuts, in-app logo, Add/Remove Programs |
| Installer icon (retro Windows-style computer) | `assets/GlomicGameOptimizerInstaller.ico` — **you must supply this** | Setup.exe and wizard only |

`build.ps1` stops with a clear error if the installer icon is missing instead of substituting another one.
Convert your PNG with e.g. Pillow, using nearest-neighbour scaling to keep the pixel-art crisp:
```python
from PIL import Image
im = Image.open("retro.png").convert("RGBA")
sizes = [16, 32, 48, 256]
frames = [im.resize((s, s), Image.NEAREST) for s in sizes]
frames[-1].save("assets/GlomicGameOptimizerInstaller.ico", sizes=[(s, s) for s in sizes], append_images=frames[:-1])
```

## Architecture
```
app.py                 pywebview shell (window, file dialogs, closes -> restores game priorities)
backend/bridge.py      the ONLY API exposed to JavaScript: 44 explicit, validated methods
backend/optimizer.py   reversible actions + engine (preview token -> snapshot -> apply -> readback -> log -> track)
backend/runner.py      single choke point for external programs (allowlist, arg lists, timeouts, no shell)
backend/powershell.py  fixed PowerShell templates with typed/validated arguments (no generic PowerShell)
backend/{system_info,process_monitor,graphics,network_diagnostics,storage_scan,game_discovery,benchmarks,plans,
         rollback,logging_service,config,permissions,validation,power}.py
frontend/              index.html, styles/ (tokens, app, components), scripts/ (api, ui, charts, app, pages/*)
tests/                 60 pytest tests + optional UI smoke test
```
There are **no native helpers** (no C#/C++): nothing in V2.0 needs one, so none is shipped. Python talks to Windows through
documented tools only: `powercfg`, `taskkill` (no `/F`), `dxdiag /t`, `netsh wlan show interfaces`, CIM via fixed PowerShell
queries, `nvidia-smi` (read-only, if present), and `psutil`.

## What it really does
| Area | Behaviour |
|---|---|
| Home | Live CPU/RAM from `psutil`, system facts, optional NVIDIA sensors via `nvidia-smi`. FPS shown as **unavailable**. |
| Optimizer | Read-only scan -> findings with what/why/risk/undo. Actions: power plan, game priority (Normal/Above Normal only), close one chosen app (graceful, never force-kill), DNS preset. Startup entries and Game Mode are **read-only** with a button to open Windows Settings. GPU & Drivers panel + DirectX diagnostics. |
| Logs | SQLite log of real results; search/filter/export/clear; secrets and user names redacted; retention pruning. |
| Plans | Balanced / Gaming / Custom, editable, versioned JSON. Selecting a plan applies nothing. Applying always shows a review. **Find game graphics settings** locates Unreal Engine `GameUserSettings.ini` and Unity quality levels for games in your library; a plan action lowers heavy options (shadows, effects, post-processing; never view distance or resolution), saves a backup, needs the game closed, verifies by reading back, and is undoable. Save games are never touched. |
| Wi-Fi | Adapter/link info, `netsh` Wi-Fi details, TCP-connect latency/jitter/loss and DNS timing with methodology shown. Optional DNS change (admin, verified, reversible). |
| Storage | Choose which disk to scan. Allowlisted folders only (system temp/caches, `<disk>\Temp`, Steam shader cache on that disk); preview; deletes only files unchanged since the scan and still inside the root; reports bytes actually removed. |
| Games | Steam/Epic discovery (read-only), manual add, profiles, launch via the launcher/exe. Real FPS only by importing PresentMon/CapFrameX CSVs; runs compare only when game, resolution, settings and method match. |
| Settings | Theme/accent/animation, polling, notifications, retention, opt-in autostart, permissions table, "Restore changes", data export/delete. |
| Optimizer | **Optimize** button: scans, lists recommended settings (power plan, Game Mode, Game DVR, optional transparency/GPU preference), asks permission, writes only fixed per-user (HKCU) values, verifies each by reading it back, and shows exactly what changed (before → after). Undo from Settings > Tracked changes. |
| Profile/Login | Guest or local profile work offline. Optional online account for glomicoptimizer.netlify.app: sign up with an emailed 6-digit code, then sign in. Only email, username and a password hash live on the website; the sign-in token is DPAPI-protected on this PC. The emails are sent by the website server (Gmail credentials never ship in the app). |

## Safety rules enforced in code (and tested)
* Bridge validates every argument; no "run command", registry, arbitrary-path or PowerShell endpoint (`tests/test_misc.py`).
* Apply requires a single-use preview token bound to the exact request.
* Priority: only Normal/Above Normal; pid + creation-time identity check; refuses system/security/anti-cheat/driver processes and anything not in your game library.
* Closing an app: per-process, protected list, `taskkill` without `/F`, irreversible and labelled so.
* Cleanup: fixed roots, no symlink/junction following, mtime+size must match the scan, symlink-swap blocked.
* Failed verification triggers an immediate restore and a `failed` result; rollback refuses if something else changed the value since.
* Elevation is opt-in per action (`elevate=True` from a button click), allowlisted to two fixed DNS templates with validated
  arguments passed as an encoded command; nothing else can be run through the UAC prompt (`tests/test_optimizer.py`).
* The only network use is the optional account (HTTPS to one fixed host, `backend/account.py`) and the Wi-Fi tests you start yourself.
* No telemetry; no remote scripts; no driver downloads (links open official vendor pages).

## Limitations (honest list)
* **FPS/frame time:** not captured live. Import a capture made with PresentMon/CapFrameX instead.
* **Not tested on real Windows in the build environment.** Tests run on Linux with Windows tools faked; the Windows-specific
  code paths (`powercfg`, priority classes, DNS via PowerShell, `dxdiag`, `netsh`, registry reads, PyInstaller/Inno build)
  need your first-run verification. Start with the read-only pages, then try the power plan and rollback.
* `dxdiag` and `netsh` parsing assume **English** Windows labels; other languages show "unavailable".
* GPU sensors only via `nvidia-smi`. AMD/Intel: no supported read-only integration in V2.0. No overclocking, voltage or fan control.
* DNS changes (and restoring them) need Administrator. Glomic does not restart or self-elevate: when you press
  **Grant admin permission & apply** (or **Grant permission & retry**), Windows shows its UAC prompt and only that one fixed
  PowerShell template (`dns_set` / `dns_reset`) runs elevated; Glomic stays open and verifies the result by reading it back.
  Declining the prompt changes nothing. Priority/close of apps that themselves run as administrator and `Windows\Temp`
  cleanup still need Glomic started as administrator.
* Windows\Temp cleanup is partial without Administrator rights (skipped files are reported).
* Start-with-Windows only works in the packaged build.
* Wi-Fi tests use TCP connect times to a host you pick; they are not ICMP ping and not game-server latency.
