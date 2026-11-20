Linux (KDE Plasma), macOS ve Windows için hafif, yerel görünümlü Docker yöneticisi.

## İndirme

| Sistem | Dosya | Kurulum |
|---|---|---|
| **Linux** (KDE Plasma ve diğerleri) | `Konteyner-linux.tar.gz` | Arşivi açıp `./install.sh` çalıştırın. Gereksinim: `python3-pyside6.qtwidgets` ve `docker`. |
| **macOS** (Apple Silicon, M1 ve sonrası) | `Konteyner-macos-arm64.zip` | Arşivi açıp `Konteyner.app`'i Uygulamalar klasörüne sürükleyin. |
| **Windows** 10/11 (x64) | `Konteyner-windows-x64.zip` | Arşivi açıp `Konteyner\Konteyner.exe` dosyasını çalıştırın. |

Her üç sistemde de Docker Desktop, OrbStack, Rancher Desktop ya da Docker Engine kurulu olmalı.

### İmzasız paket uyarıları

- **macOS:** ilk açılışta "geliştirici doğrulanamadı" uyarısı çıkar. **Sistem Ayarları → Gizlilik ve Güvenlik → Yine de Aç** deyin. Alternatif olarak terminalde şunu çalıştırın:

  ```bash
  xattr -dr com.apple.quarantine /Applications/Konteyner.app
  ```

- **Windows:** SmartScreen uyarısında **Ek bilgi → Yine de çalıştır** seçin.

Dosyaların SHA256 değerleri `SHA256SUMS.txt` içinde.

## Bilinen sınırlar

- Intel Mac için ayrı paket yok.
- macOS ve Windows paketleri CI'da derlenip açılış testinden geçti, ama bu sistemlerde gerçek Docker ile kullanım henüz sahada denenmedi. Sorun görürseniz issue açın.
