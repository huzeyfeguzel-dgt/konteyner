# Konteyner

Linux (KDE Plasma), macOS ve Windows için hafif, yerel görünümlü bir Docker yöneticisi. PySide6 (Qt Widgets) ile yazıldı. Her platformda o platformun kendi stilini kullanır:

| Platform | Stil | İkonlar |
|---|---|---|
| KDE Plasma | Breeze; renk şeması Plasma'dan gelir | Sistem ikon teması (Breeze, Papirus…) |
| Windows 10/11 | Qt'nin `windows11` / `windowsvista` stili, koyu mod | Uygulamayla gelen tek renkli SVG set |
| macOS | Aqua (`macos` stili), birleşik başlık ve araç çubuğu, global menü çubuğu, koyu mod | Uygulamayla gelen tek renkli SVG set |

Arka planda yalnızca `docker` CLI'ı çağırır. Docker Desktop, OrbStack, Rancher Desktop ya da Docker Engine ile çalışır.

## Özellikler

- **Konteynerler:** listeleme, compose projelerine göre gruplama, süzme, başlat/durdur/yeniden başlat/duraklat, kaldır, `container prune`
- **Günlükler:** `docker logs -f` çıktısı canlı akan bir pencerede gösterilir (çift tık veya Ctrl+L)
- **Terminal:** konteyner içinde `bash`/`sh` açar (Ctrl+E). Linux'ta Konsole, macOS'ta Terminal.app, Windows'ta Windows Terminal ya da cmd kullanılır.
- **Tarayıcıda aç:** yayınlanan portu `http://localhost:PORT` olarak açar (Ctrl+B)
- **İmajlar:** listeleme, `pull`, kaldırma, seçili imajdan çalıştırma, `image prune`
- **Çalıştırma penceresi:** port, ortam değişkeni, birim, restart politikası ve `--rm` alanları var. Komutun `docker run …` hali canlı önizlenir. Kip olarak arka plan (`-d`) ya da terminalde etkileşimli (`-it`) seçilebilir.
- **Hazır ayarlar:** sık kullanılan `docker run` komutları kaydedilir ve çift tıkla çalıştırılır
- `docker events` dinlendiği için liste kendiliğinden güncellenir

macOS'ta kısayollar Ctrl yerine Cmd ile çalışır.

## Linux

Kaynaktan çalıştırmak için:

```bash
./konteyner.py
```

Kullanıcı dizinine kurmak için (root gerekmez):

```bash
./install.sh
```

Uygulama `~/.local/share/konteyner` altına kurulur, `~/.local/bin/konteyner` bağlantısı oluşturulur ve başlatıcı kaydı eklenir. Kaldırmak için `./uninstall.sh` yeterli.

Gereksinimler: `python3-pyside6.qtwidgets` (Plasma ile uyum için pip yerine dağıtım paketi önerilir), `docker`, isteğe bağlı olarak `konsole`.

## macOS ve Windows

Hazır paketler GitHub Actions'ta derlenir. `main` dalına yapılan her push sonrası **Actions → Derleme** çalışmasının sayfasında `Konteyner-macos-arm64` ve `Konteyner-windows-x64` paketleri indirilebilir. `v*` etiketi (ör. `v0.2.0`) push edildiğinde aynı paketler bir GitHub sürümüne eklenir.

Paketler imzasız olduğu için işletim sistemi ilk açılışta uyarı verir:

- **macOS:** "geliştirici doğrulanamadı" uyarısı çıkar. Uygulamayı açmayı bir kez deneyin, ardından **Sistem Ayarları → Gizlilik ve Güvenlik → Yine de Aç** deyin. Alternatif olarak:

  ```bash
  xattr -dr com.apple.quarantine /Applications/Konteyner.app
  ```

- **Windows:** SmartScreen uyarısında **Ek bilgi → Yine de çalıştır** seçilir.

Paketi kendiniz derlemek için ilgili işletim sisteminde şunlar gerekir:

```bash
pip install "PySide6-Essentials>=6.7,<7" "pyinstaller>=6.10" pillow
```

```bash
pyinstaller --noconfirm packaging/konteyner.spec
```

Çıktı macOS'ta `dist/Konteyner.app`, Windows'ta `dist/Konteyner/Konteyner.exe` olur.

## Öz-sınama

```bash
KONTEYNER_SELFTEST_DIR=/tmp/ekran ./konteyner.py --self-test
```

Pencereyi kurar, ikonları ve yardımcı fonksiyonları denetler, ekran görüntüsü alıp çıkar. Docker gerekmez. CI bu komutu her platformda hem kaynağa hem pakete uygular ve ekran görüntülerini `ekran-*` artefaktı olarak yükler. `KONTEYNER_ICONS=bundled` ortam değişkeni Linux'ta da gömülü ikon setini zorlar.

## Dosyalar

- Hazır ayarlar:
  - Linux: `~/.config/konteyner/presets.json`
  - macOS: `~/Library/Preferences/konteyner/presets.json`
  - Windows: `%LOCALAPPDATA%\konteyner\konteyner\presets.json`
- Uygulama içindeki **Yardım → Hakkında** penceresi, kullanılan `docker` yolunu ve ayar dosyasının yerini gösterir.
