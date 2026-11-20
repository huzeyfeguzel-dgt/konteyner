#!/bin/sh
set -eu
rm -f "${XDG_BIN_HOME:-$HOME/.local/bin}/konteyner" \
      "${XDG_DATA_HOME:-$HOME/.local/share}/applications/konteyner.desktop" \
      "${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps/konteyner.svg"
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
echo "Kaldırıldı. Hazır ayarlar ~/.config/konteyner/ altında duruyor."
