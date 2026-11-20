#!/bin/sh
# Konteyner'i kullanıcı dizinine kurar (root gerekmez).
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
bin="${XDG_BIN_HOME:-$HOME/.local/bin}"
apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$bin" "$apps"
install -m 755 "$here/konteyner.py" "$bin/konteyner"
desktop="$apps/konteyner.desktop"
sed "s|^Exec=konteyner|Exec=$bin/konteyner|" "$here/konteyner.desktop" > "$desktop"
icons="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
mkdir -p "$icons"
install -m 644 "$here/konteyner.svg" "$icons/konteyner.svg"
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
echo "Kuruldu: $bin/konteyner"
echo "Uygulama başlatıcısında 'Konteyner' olarak görünecek."
