#!/usr/bin/env bash
# Builds a macOS .icns from a PNG using the tools that ship with macOS (sips + iconutil).
#   tools/make_icns.sh assets/GlomicGameOptimizerApp.png assets/GlomicOptimizer.icns
set -euo pipefail
src="${1:?source png}"; out="${2:?output icns}"
set_dir="$(mktemp -d)/Glomic.iconset"; mkdir -p "$set_dir"
for s in 16 32 128 256 512; do
  sips -z "$s" "$s" "$src" --out "$set_dir/icon_${s}x${s}.png" >/dev/null
  d=$((s * 2)); sips -z "$d" "$d" "$src" --out "$set_dir/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$set_dir" -o "$out"
echo "Created $out"
