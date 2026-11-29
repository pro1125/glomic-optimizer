# Glomic Optimizer for macOS

Same app, same rules: **preview first, verify after, undo where possible, no telemetry, no invented FPS numbers.**
Requires **macOS 12 (Monterey) or newer**, Apple Silicon or Intel.

## Build it (on a Mac)

```bash
brew install python@3.12        # once, if you don't have Python 3.11-3.13
cd glomic-game-optimizer
chmod +x build_mac.sh
./build_mac.sh                  # runs the tests, builds the .app, signs it ad-hoc, makes the .dmg
```
Output: `dist/Glomic Optimizer.app` and `dist/GlomicOptimizer-2.0.0-mac-<arch>.dmg`.
Run without building: `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt && python app.py`.

An Apple Silicon Mac builds an Apple Silicon app; an Intel Mac builds an Intel app. (A universal app needs a universal2 Python.)

## First launch (Gatekeeper)

The build is **ad-hoc signed, not notarized**, so macOS warns about an "unidentified developer" when someone downloads it.
Opening it once with **right-click -> Open -> Open** is enough, or run:
`xattr -dr com.apple.quarantine "/Applications/Glomic Optimizer.app"`.
To remove the warning for everyone you need an Apple Developer Program membership (US$99/year): sign with a
Developer ID certificate (`codesign_identity` in `GlomicOptimizerMac.spec`) and notarize with `xcrun notarytool`.

## What it does on a Mac

| Page | macOS behaviour |
|---|---|
| Optimizer / Optimize | Recommends **Low Power Mode off** (when it is on, on supported Macs). Optional appearance tweaks through `defaults`: window animations, Dock launch bounce, Reduce transparency. Every change is previewed, verified by reading it back, logged, and undoable. |
| Power | macOS has one switch, Low Power Mode. The Windows plan names map onto it (Balanced / High performance = off, Power saver = on). Needs your password once, for that one command (`pmset`). |
| Wi-Fi Optimizer | Latency/jitter/loss tests (same as Windows), Wi-Fi details from `system_profiler`, DNS presets through `networksetup` with the standard macOS password prompt and one-click undo. |
| Storage Optimizer | Choose the startup disk or an external disk. Allowlisted folders only: app caches (older than 7 days), logs and crash reports, Trash, Xcode DerivedData, Steam shader cache, and per-disk Trash. Preview, then delete only what you tick. |
| Plans / graphics | Finds **Unity** quality levels (macOS preferences) and Unreal `GameUserSettings.ini` files (experimental on Mac) for games in your library; lowers heavy options with a backup; the game must be closed. |
| Games | Steam and Epic discovery, plus **Add game (.app)**. Launch uses `open`. |
| Background apps | Asks one chosen app to **Quit the normal way** (it may show its own save prompt). System, security and non-app processes are protected. |
| Login (optional) | Same website account. The session token is stored in the **login Keychain**, never in a file. |

Not available on a Mac (and why): Windows power plans, registry tweaks, Game Mode / Game DVR, DirectX diagnostics, per-game GPU
preference, raising a process's priority (macOS only allows administrators to do this).
macOS has far fewer user-level gaming switches than Windows, so **Optimize on a Mac often has little to change**. That is the honest result, not a bug.

## Permissions you may be asked for

- **Your password** (standard macOS prompt) for Low Power Mode and DNS changes. Glomic never sees or stores it, and never runs as root.
- **Automation** the first time you ask an app to quit (Glomic uses AppleScript `quit`).
- **Full Disk Access** only if you want Glomic to empty `~/.Trash`; without it the Trash is skipped and the result says so.
- **Location Services** only if you want the Wi-Fi name shown (macOS hides it otherwise).

## Uninstall

Drag the app to the Trash. To remove its data: `~/Library/Application Support/GlomicOptimizer`,
`~/Library/LaunchAgents/com.glomic.optimizer.plist` (only if you turned on Start at login), and the Keychain item "GlomicOptimizer".
Restore tracked changes in the app first (Settings -> Tracked changes) if you want your Mac exactly as it was.

## Honest limits of this release

The Mac code is covered by 28 automated tests that simulate `pmset`, `networksetup`, `defaults`, `osascript`, `system_profiler`, Keychain and
file layouts, and the real interface was exercised against that simulation. It has **not** been run on real Mac hardware yet, so test
Optimize/Undo, DNS, the disk picker and Login on your Mac before sharing the `.dmg`. Unity and Unreal paths on macOS vary by game; unsupported games are skipped with a clear message.
