#!/usr/bin/env bash
# Builds "Glomic Optimizer.app" and a .dmg on a Mac.   Usage:  ./build_mac.sh [--skip-tests] [--skip-dmg]
set -euo pipefail
cd "$(dirname "$0")"
SKIP_TESTS=0; SKIP_DMG=0
for a in "$@"; do case "$a" in --skip-tests) SKIP_TESTS=1;; --skip-dmg) SKIP_DMG=1;; *) echo "Unknown option: $a"; exit 2;; esac; done

[ "$(uname -s)" = "Darwin" ] || { echo "This script must be run on a Mac."; exit 1; }
PY=""
for c in python3.13 python3.12 python3.11; do command -v "$c" >/dev/null 2>&1 && { PY="$c"; break; }; done
[ -n "$PY" ] || { echo "Python 3.11-3.13 is needed. Install it with:  brew install python@3.12"; exit 1; }
echo "Using $($PY --version) on $(uname -m)"

$PY -m venv .venv-mac
# shellcheck disable=SC1091
source .venv-mac/bin/activate
python -m pip install --upgrade pip >/dev/null
python -m pip install -r requirements-mac-build.txt

if [ "$SKIP_TESTS" -eq 0 ]; then
  echo "== Running tests =="
  python -m pytest -q tests --ignore=tests/ui_smoke.py
fi

echo "== Making the app icon =="
tools/make_icns.sh assets/GlomicGameOptimizerApp.png assets/GlomicOptimizer.icns

echo "== Building the app =="
rm -rf build dist/GlomicOptimizer "dist/Glomic Optimizer.app"
pyinstaller --noconfirm --clean GlomicOptimizerMac.spec

APP="dist/Glomic Optimizer.app"
echo "== Signing (ad-hoc, so it runs on Apple Silicon) =="
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP" && echo "Signature OK"

if [ "$SKIP_DMG" -eq 0 ]; then
  echo "== Making the disk image =="
  STAGE="$(mktemp -d)"
  cp -R "$APP" "$STAGE/"
  ln -s /Applications "$STAGE/Applications"
  DMG="dist/GlomicOptimizer-2.0.0-mac-$(uname -m).dmg"
  rm -f "$DMG"
  hdiutil create -volname "Glomic Optimizer" -srcfolder "$STAGE" -ov -format UDZO "$DMG" >/dev/null
  echo "Disk image: $DMG"
fi
echo "Done. App: $APP"
