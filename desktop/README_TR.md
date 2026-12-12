# TallyBeam kullanım özeti

Sürüm 2.3.0-preview · 12 Aralık 2026 · Windows 10/11 x64

Adım adım anlatım: [Kullanım kılavuzu (PDF)](docs/Kullanim_Kilavuzu.pdf), programda **Yardım → Kullanım kılavuzunu aç** (F1). Değişiklikler: [Sürüm notları](SURUM_NOTLARI.md).

## Kurulum

1. Açık program penceresini kapatın.
2. Releases sayfasındaki `TallyBeam_Setup_2.3.0.exe` dosyasını çalıştırın. Python ve bütün bileşenler içindedir; internet gerekmez. En az 1,6 GB boş alan gerekir.
3. Masaüstündeki **TallyBeam** kısayolunu açın. Yönetici izni istenmez.

Kurucu dijital olarak imzalı değildir; SmartScreen uyarı gösterebilir. Dosyayı `SHA256SUMS.txt` ile doğrulayabilirsiniz.

| | Yeni kurulum | Eski adla kurulmuş sürüm |
|---|---|---|
| Uygulama | `%LOCALAPPDATA%\Programs\TallyBeam` | `%LOCALAPPDATA%\Programs\OmerMetraj` (yerinde güncellenir) |
| Kütüphane, önbellek, günlükler | `%LOCALAPPDATA%\TallyBeam` | `%LOCALAPPDATA%\OmerMetrajData` (kullanılmaya devam eder) |

Önceki uygulama dosyaları `backups` klasörüne alınır. Yeni sürüm açılış kontrolünü geçemezse eski sürüm etkin kalır. `.metraj` projeleri ve eski Excel raporlarındaki bağlantılar çalışmaya devam eder.

## Çalışma sırası

1. **Genel bakış:** proje adı, hazırlayan ve yapı sistemleri. Denemek için **Üç katlı DXF örneğini aç** veya **Örnek binayı aç**; iki örnek de yapaydır.
2. **Projeler → Proje / cetvel yükle:** dosyaları seçin, disiplin ve katı kontrol edin.
3. **Mimari metraj:** ölçeği bilinen bir uzunlukla doğrulayın; mahal sınırlarını kontrol edin.
4. **Analiz kontrolü:** yazılı alan ile geometriyi karşılaştırın; kapı/pencere adaylarını, yükseklik bölgelerini ve etiketsiz alanları inceleyin.
5. **Yapı metrajı:** CAD katmanlarını eşleyin, eksik ölçüleri tamamlayın, miktarları onaylayın.
6. **Birim fiyatlar** ve **Maliyet:** fiyat, kaynak, tarih, fire, genel gider, kâr ve KDV.
7. **Raporlar:** PDF veya Excel alın. Projeyi `.metraj` olarak kaydedin; üzerine kayıtta `.bak` yedeği oluşur.

**Ayarlar → Tema** ile İnci · Açık, Sis · Soft gri ve Antrasit · Koyu arasında geçilir.

## Desteklenen dosyalar ve sınırlar

| Dosya | Davranış |
|---|---|
| DXF | Vektör, metin, blok ve kat bilgileri CAD motoruyla okunur; geometri/onay uyarıları korunur. |
| DWG | Bilgisayarda ODA File Converter kuruluysa DXF'e dönüştürülür. Gerçek ODA dönüşümü bu ortamda doğrulanmadı. |
| PDF | Vektör/metin önceliklidir; taranmış sayfalar görüntü analizi ve mevcut Windows OCR yolu ile ele alınır. Karma sayfalardaki raster duvarların vektör analizine dahil olmadığı belirtilir. |
| PNG, JPG/JPEG, TIF/TIFF, BMP, WebP, GIF | İçerik imzası ile tanınır; EXIF yönü ve saydam zemin korunur. Çok sayfalı/kareli dosyalar ayrı sayfalara ayrılır. Animasyon karelerini aynı çizimin tekrar metrajı olarak kullanmayın. |
| CSV | Açık başlıklı metraj ve fiyat cetvelleri; UTF-8/BOM veya Windows Türkçe cp1254; noktalı virgül, virgül veya sekme. |
| `.metraj` | Proje Aç ile sürüm 1, 2 ve 3 kayıtları yüklenir. Çizim ekleme dosyası değildir. |

Tek çizim en fazla 100 MB; PDF/görüntü aktarımı en fazla 80 sayfa/kare; görüntü sayfası 40 milyon, görüntü dosyası toplamı 160 milyon piksel; CSV 16 MB ve 50.000 veri satırı sınırındadır. Büyük dosyaları katlarına/sayfalarına ayırın. Yanlış uzantı içerikten anlaşılır; bozuk ve desteklenmeyen dosyalar açıklayıcı hata verir.

SVG, IFC, DGN, DWF, SKP, RVT/RFA, HEIC/HEIF, AVIF ve diğer belirtilmeyen türler için kaynak uygulamadan DXF/vektör PDF veya görüntüler için PNG/TIFF dışa aktarın. Fotoğraf perspektifi otomatik düzeltilmez. Her çizim biçiminin eksiksiz anlaşılması garantisi yoktur.

## Algılamanın sınırları

Program yerel geometri, çizim yazıları, kurallar ve Windows OCR kullanır; bulut hizmeti, API anahtarı veya eğitilmiş yapay zekâ modeli yoktur. Çıkan her sınır, açıklık ve ölçü onay bekleyen adaydır; algılama puanı doğruluk yüzdesi değildir. Gerçek ODA ile DWG dönüşümü test edilmemiştir.

## Desteklenen metraj

28 hesap türü beş ana iş grubunu kapsar: hafriyat, sıkıştırılmış dolgu, grobeton, temel betonu/yan kalıbı, temel su yalıtımı; kolon, kiriş, döşeme, perde, düz kollu merdiven ve donatı; çelik/hafif çelik profil, levha, bulon; duvar, sıva, şap, yalıtım, alçıpan, doğrama; çatı, dere/oluk, cephe; elektrik kablo/boru, mekanik hat ve cihaz sayımı. Kaynağı/birimi belirtilmiş özel cetvel kalemleri ve diğer giderler de eklenebilir.

Mimari poligon motoru ayrıca zemin, tavan, duvar boyası/seramiği ve süpürgeliği hesaplar. **Girinti / çıkıntı** butonu korunmuştur; alan hesabı yalnız dikdörtgen en × boy değildir. Kapı açıklıkları süpürgelikten, geçerli kapı/pencere alanları ilgili duvar yüzünden düşer.

## Hesap ve onay ilkeleri

- Miktar, kaynak, kat, birim ve hesap formülü birlikte saklanır. Değişen geometri/ortak değer önceki metraj onayını geçersiz kılar.
- Bilinmeyen miktar veya fiyat **0 değildir**. Kullanılmayan fiyat bileşeni için açıkça 0 girilir ve fiyat onaylanır.
- Onaysız veya eksik kalemler doğrudan maliyet alt toplamına girmez. Herhangi bir kapsam/kalem/fiyat kontrolü eksikken nihai toplam gösterilmez; taslak rapor alınabilir.
- Bir iş grubunda kayıt olması o grubun tümüyle metrajlandığı anlamına gelmez. Kullanıcı eksik imalatları kontrol eder; kapsam dışı iş için gerekçe yazar. Raporun “onaylı kapsam” ifadesi bağımsız teknik denetim veya kesin keşif garantisi değildir.
- Kiriş betonu döşeme altındaki bölümden hesaplanır; uzunluğu kolon yüzleri arasında olmalıdır. Döşeme alt kalıbında kiriş taban izdüşümü açıkça düşülür. Kolon net yüksekliği döşeme ile çakışmamalıdır. Bu birleşimler her rastgele çizimde otomatik çözümlenmez.
- Donatı hesabı `π/4 × (çap/1000)² × 7850 × kesim boyu × adet` şeklindedir. Kesim boyu detay projesindeki kanca, büküm ve bindirmeleri içermelidir. Çelik ve hafif çelik profil hesabı boy × gerçek üretici/proje kg/m değeridir. Boyutlandırma veya statik yeterlilik hesabı yapılmaz.
- Hafriyat şablonu düşey cidarlı kazı; merdiven düz kollu; çatı tek eğimli yüzey içindir. Şevli/kademeli kazı, döner merdiven ve farklı çatı yüzeylerini doğrulanmış hacim cetveli/ayrı yüzeyler olarak alın.

## Maliyet ve rapor

Malzeme = net miktar × (1 + fire/100) × malzeme birim fiyatı.

İşçilik ve ekipman = net miktar × ilgili birim fiyat. Fire farkı malzeme tutarında zaten vardır, ikinci kez eklenmez.

Genel gider doğrudan maliyete uygulanır. Şantiye gideri sabit tutardır. Kâr, doğrudan + genel + şantiye toplamına; KDV kâr dahil tutara uygulanır. Oranları kullanıcı kendi projesi için belirler. Canlı piyasa, kur veya resmî poz fiyatı hizmeti bağlı değildir.

PDF'de proje, kat/imalat/birim bazında net miktar, sipariş, fiyat/fire cetveli, malzeme/işçilik/ekipman, toplam, kaynak izi, kapsam ve bekleyen kontroller bulunur. Excel'de altı sayfa ve hesap formülleri vardır. Farklı birimler veya iş grupları tek miktar olarak toplanmaz. Excel çıktısı dışa aktarma anının kopyasıdır; uygulamadaki onay sistemi Excel'de yapılan değişiklikleri izleyemez. Değişiklikleri uygulamada yapıp raporu yeniden üretin.

## Sorun giderme

- Uygulama hatası: veri klasöründe `last_error.txt` ve `launcher-<PID>.log` (**Yardım → Çalışma kayıtları** klasörü gösterir).
- Kurulum hatası: `%TEMP%\TallyBeam-install-*.log`; uygulama klasöründe `install.log` ve `startup-check.log`.
- Kaldırma: Windows **Yüklü uygulamalar** veya `Uninstall.exe`. Yalnız dağıtılan dosyalar silinir; projeler, veriler ve yedekler kalır.
