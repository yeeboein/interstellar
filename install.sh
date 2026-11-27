#!/usr/bin/env bash
# Install Interstellar for the current user (no root needed), or system-wide with --system.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ "${1:-}" == "--system" ]]; then
  PREFIX=/usr/local
  [[ $EUID -eq 0 ]] || { echo "Run with sudo for --system"; exit 1; }
else
  PREFIX="$HOME/.local"
fi

echo "==> Checking dependencies"
if ! /usr/bin/python3 -c 'import gi; gi.require_version("Gtk","3.0"); from gi.repository import Gtk' 2>/dev/null; then
  echo "Interstellar needs Python 3 with GTK 3 bindings (PyGObject)."
  if command -v apt-get >/dev/null; then   PKGS="python3-gi gir1.2-gtk-3.0"; CMD="sudo apt-get install -y"
  elif command -v dnf >/dev/null; then     PKGS="python3-gobject gtk3";      CMD="sudo dnf install -y"
  elif command -v pacman >/dev/null; then  PKGS="python-gobject gtk3";       CMD="sudo pacman -S --needed"
  elif command -v zypper >/dev/null; then  PKGS="python3-gobject-Gdk typelib-1_0-Gtk-3_0"; CMD="sudo zypper install"
  else echo "Please install PyGObject and GTK 3 with your package manager."; exit 1; fi
  read -r -p "Install them now with '$CMD $PKGS'? [Y/n] " ans
  [[ "${ans:-y}" =~ ^[Yy]$ ]] && $CMD $PKGS || exit 1
fi

echo "==> Installing to $PREFIX"
LIB="$PREFIX/lib/interstellar"
rm -rf "$LIB"
mkdir -p "$LIB" "$PREFIX/bin" "$PREFIX/share/applications" "$PREFIX/share/icons/hicolor/scalable/apps"
cp -r "$SRC/interstellar" "$LIB/"
find "$LIB" -name '__pycache__' -prune -exec rm -rf {} +
install -m 755 "$SRC/bin/interstellar" "$LIB/interstellar-launcher"
ln -sf "$LIB/interstellar-launcher" "$PREFIX/bin/interstellar"
install -m 644 "$SRC/data/interstellar.desktop" "$PREFIX/share/applications/io.github.yeeboein.interstellar.desktop"
install -m 644 "$SRC/data/interstellar.svg" "$PREFIX/share/icons/hicolor/scalable/apps/interstellar.svg"

command -v update-desktop-database >/dev/null && update-desktop-database "$PREFIX/share/applications" || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t "$PREFIX/share/icons/hicolor" || true

echo "==> Done! Launch 'Interstellar' from your app menu, or run: interstellar"
case ":$PATH:" in *":$PREFIX/bin:"*) ;; *) echo "Note: add $PREFIX/bin to your PATH to use the 'interstellar' command.";; esac
