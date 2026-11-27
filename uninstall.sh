#!/usr/bin/env bash
# Remove Interstellar itself (apps you installed with it are left alone).
#   ./uninstall.sh            remove a per-user install (~/.local)
#   sudo ./uninstall.sh --system   remove a system-wide install (/usr/local)
set -euo pipefail
PREFIX="$HOME/.local"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --system) PREFIX=/usr/local ;;
    --prefix) PREFIX="$2"; shift ;;
  esac
  shift
done

LIB="$PREFIX/lib/interstellar"
# Remove right-click menu entries (per user) while the program still exists.
if [[ -f "$LIB/interstellar-launcher" && $EUID -ne 0 ]]; then
  /usr/bin/python3 "$LIB/interstellar-launcher" --unintegrate >/dev/null 2>&1 || true
fi

rm -rf "$LIB"
rm -f "$PREFIX/bin/interstellar" \
      "$PREFIX/share/applications/io.github.yeeboein.interstellar.desktop" \
      "$PREFIX/share/icons/hicolor/scalable/apps/interstellar.svg"
for d in "$PREFIX"/share/icons/hicolor/*/apps; do rm -f "$d/interstellar.png"; done
command -v update-desktop-database >/dev/null && update-desktop-database "$PREFIX/share/applications" || true
echo "Interstellar removed."
