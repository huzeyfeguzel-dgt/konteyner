# Konteyner

Linux (KDE Plasma), macOS ve Windows için hafif, yerel görünümlü bir Docker yöneticisi. PySide6 (Qt Widgets) ile yazıldı. Her platformda o platformun kendi stilini kullanır:

| Platform | Stil | İkonlar |
|---|---|---|
| KDE Plasma | Breeze; renk şeması Plasma'dan gelir | Sistem ikon teması (Breeze, Papirus…) |
| Windows 10/11 | Qt'nin `windows11` / `windowsvista` stili, koyu mod | Uygulamayla gelen tek renkli SVG set |
| macOS | Aqua (`macos` stili), birleşik başlık ve araç çubuğu, global menü çubuğu, koyu mod | Uygulamayla gelen tek renkli SVG set |

Arka planda yalnızca `docker` CLI'ı çağırır. Docker Desktop, OrbStack, Rancher Desktop ya da Docker Engine ile çalışır; `docker` bulunamazsa `podman` kullanılır (ya da `docker` bir podman sembolik bağıysa). Podman'ın farklı JSON çıktısı uygulama içinde Docker biçimine çevrilir.

## Özellikler

- **Konteynerler:** Docker Desktop'taki gibi onay kutulu liste. Compose projeleri gruplanır, grubun kutusu içindeki bütün konteynerleri seçer. Bir şey seçilince toplu başlat/durdur/yeniden başlat/kaldır çubuğu belirir. Her satırın sonunda başlat/durdur ve kaldır düğmeleri, yayınlanan portlar için tıklanabilir bağlantılar var. Ayrıca `container prune`.
- **Ayrıntı paneli:** listede bir satıra tıklayınca sağda açılır. *Genel* sekmesi durumu, imajı, portları, komutu, ağları, birimleri ve ortam değişkenlerini gösterir. *Günlükler* sekmesi `docker logs -f` çıktısını canlı akıtır, *İncele* sekmesi ham `docker inspect` çıktısını gösterir.
- **Günlükler:** ayrıntı panelinde ya da ayrı bir pencerede (Ctrl+L)
- **Terminal:** konteyner içinde `bash`/`sh` açar (Ctrl+E). Linux'ta Konsole, macOS'ta Terminal.app, Windows'ta Windows Terminal ya da cmd kullanılır.
- **Tarayıcıda aç:** yayınlanan portu `http://localhost:PORT` olarak açar (Ctrl+B)
- **İmajlar:** onay kutulu liste ve arama, `pull`, toplu kaldırma, seçili imajdan çalıştırma, `image prune`
- **Çalıştırma penceresi:** port, ortam değişkeni, birim, restart politikası ve `--rm` alanları var. Komutun `docker run …` hali canlı önizlenir. Kip olarak arka plan (`-d`) ya da terminalde etkileşimli (`-it`) seçilebilir.
- **Hazır ayarlar:** sık kullanılan `docker run` komutları kaydedilir ve çift tıkla çalıştırılır
- `docker events` dinlendiği için liste kendiliğinden güncellenir

macOS'ta kısayollar Ctrl yerine Cmd ile çalışır.

## İndirme

Hazır paketler [Releases](https://github.com/huzeyfeguzel-dgt/konteyner/releases) sayfasında:

- `Konteyner-linux.tar.gz`
- `Konteyner-macos-arm64.zip`
- `Konteyner-windows-x64.zip`

## Linux

Release'teki `Konteyner-linux.tar.gz` arşivini açıp `./install.sh` çalıştırmak yeterli. Linux için ikili paket yok: Plasma ile yerel görünüm, sistemin PySide6 paketi sayesinde geliyor.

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

Paketler GitHub Actions'ta derlenir. `main` dalına yapılan her push sonrası **Actions → Derleme** çalışmasının sayfasında artefakt olarak bulunur.

## Yeni sürüm çıkarma

`konteyner.py` içindeki `VERSION` değerini güncelleyip commit'leyin, ardından aynı sürümle bir etiket push edin:

```bash
git tag v0.3.0
```

```bash
git push origin v0.3.0
```

CI üç paketi derler, sağlama toplamlarını hesaplar ve `packaging/release-notes.md` notlarıyla release'i yayınlar. Etiket ile `VERSION` uyuşmazsa yayın durur.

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
