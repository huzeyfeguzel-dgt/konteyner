#!/bin/sh
# Konteyner'i kullanıcı dizinine kurar (Linux, root gerekmez).
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
bin="${XDG_BIN_HOME:-$HOME/.local/bin}"
app="$data/konteyner"
mkdir -p "$bin" "$data/applications" "$data/icons/hicolor/scalable/apps"

rm -rf "$app"
mkdir -p "$app"
cp -r "$here/konteyner.py" "$here/konteyner.svg" "$here/icons" "$app/"
chmod 755 "$app/konteyner.py"
ln -sf "$app/konteyner.py" "$bin/konteyner"

sed "s|^Exec=konteyner|Exec=$bin/konteyner|" "$here/konteyner.desktop" > "$data/applications/konteyner.desktop"
install -m 644 "$here/konteyner.svg" "$data/icons/hicolor/scalable/apps/konteyner.svg"
# Kullanıcı hicolor dizininde index.theme olmadığından Plasma yalnızca SVG içeren
# scalable klasörünü tanımayabilir; PNG boyutları da kurulur.
for f in "$here"/icons-png/*.png; do
  size="$(basename "$f" .png)"
  mkdir -p "$data/icons/hicolor/${size}x${size}/apps"
  install -m 644 "$f" "$data/icons/hicolor/${size}x${size}/apps/konteyner.png"
done
touch "$data/icons" "$data/icons/hicolor"
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
echo "Kuruldu: $bin/konteyner -> $app/konteyner.py"
echo "Uygulama başlatıcısında 'Konteyner' olarak görünecek."
