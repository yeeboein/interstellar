#!/usr/bin/env bash
# Remove Interstellar itself (apps you installed with it are left alone).
set -euo pipefail
if [[ "${1:-}" == "--system" ]]; then PREFIX=/usr/local; else PREFIX="$HOME/.local"; fi
rm -rf "$PREFIX/lib/interstellar"
rm -f "$PREFIX/bin/interstellar" \
      "$PREFIX/share/applications/io.github.yeeboein.interstellar.desktop" \
      "$PREFIX/share/icons/hicolor/scalable/apps/interstellar.svg"
command -v update-desktop-database >/dev/null && update-desktop-database "$PREFIX/share/applications" || true
echo "Interstellar removed."
