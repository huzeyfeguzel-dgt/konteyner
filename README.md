# Konteyner

KDE Plasma için hafif, yerel görünümlü Docker yöneticisi. PySide6 (Qt Widgets) ile yazıldı. Bu yüzden Breeze stilini, ikon temasını ve açık/koyu renk şemasını Plasma'dan kendiliğinden alır. Arka planda yalnızca `docker` CLI'ı çağırır.

## Özellikler

- **Konteynerler:** listeleme, compose projelerine göre gruplama, süzme, başlat/durdur/yeniden başlat/duraklat, kaldır, `container prune`
- **Günlükler:** `docker logs -f` çıktısı canlı akan bir pencerede gösterilir (çift tık veya Ctrl+L)
- **Terminal:** konteyner içinde Konsole'da `bash`/`sh` açar (Ctrl+E)
- **Tarayıcıda aç:** yayınlanan portu `http://localhost:PORT` olarak açar (Ctrl+B)
- **İmajlar:** listeleme, `pull`, kaldırma, seçili imajdan çalıştırma, `image prune`
- **Çalıştırma penceresi:** port, ortam değişkeni, birim, restart politikası ve `--rm` alanları var. Komutun `docker run …` hali canlı önizlenir. Kip olarak arka plan (`-d`) ya da Konsole'da etkileşimli (`-it`) seçilebilir.
- **Hazır ayarlar:** sık kullanılan `docker run` komutları kaydedilir ve çift tıkla çalıştırılır. Aynı adlı bir konteyner zaten varsa, uygulama eskisini kaldırıp yenisini kurmayı önerir.
- `docker events` dinlendiği için liste kendiliğinden güncellenir

## Çalıştırma

```bash
./konteyner.py
```

## Kurulum (kullanıcı dizinine, root gerekmez)

```bash
./install.sh
```

`~/.local/bin/konteyner`, `.desktop` dosyası ve ikon kurulur. Uygulama başlatıcıda "Konteyner" adıyla görünür. Sağ tık menüsünde "Yeni konteyner…" hızlı eylemi de vardır.

Kaldırmak için:

```bash
./uninstall.sh
```

Gereksinimler: `python3-pyside6.qtwidgets` (Debian/Ubuntu paketi; Plasma ile uyum için pip yerine dağıtım paketi önerilir), `docker`, isteğe bağlı olarak `konsole`.

Hazır ayarlar `~/.config/konteyner/presets.json` dosyasında tutulur.
