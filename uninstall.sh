#!/bin/sh
set -eu
data="${XDG_DATA_HOME:-$HOME/.local/share}"
rm -f "${XDG_BIN_HOME:-$HOME/.local/bin}/konteyner" \
      "$data/applications/konteyner.desktop" \
      "$data/icons/hicolor/scalable/apps/konteyner.svg" \
      "$data"/icons/hicolor/*/apps/konteyner.png
rm -rf "$data/konteyner"
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
echo "Kaldırıldı. Hazır ayarlar ~/.config/konteyner/ altında duruyor."
