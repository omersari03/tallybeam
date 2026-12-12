<p align="center"><img src="desktop/assets/brand.svg" width="112" alt="TallyBeam simgesi"></p>
<h1 align="center">TallyBeam</h1>
<p align="center">Çizimden metraja, metrajdan maliyete. Windows masaüstü uygulaması.<br>
<i>Quantity takeoff and cost estimation from DXF, PDF and scanned plans. Turkish interface.</i></p>

<p align="center"><a href="https://github.com/omersari03/tallybeam/releases/latest"><b>Windows kurucusunu indir</b></a> ·
<a href="desktop/docs/Kullanim_Kilavuzu.pdf">Kullanım kılavuzu (PDF)</a> ·
<a href="desktop/README_TR.md">Kullanım özeti</a> ·
<a href="desktop/SURUM_NOTLARI.md">Sürüm notları</a></p>

![Analiz kontrolü: yazılı alan ile hesaplanan alanın karşılaştırması](docs/images/analiz-kontrolu.png)

## Ne yapar?

- DXF, PDF ve taranmış planlardan mahal sınırı, kapı ve pencere adayları çıkarır; katları ayırır.
- Zemin, duvar, boya, seramik, tavan ve süpürgelik miktarını; ayrıca beton, donatı, çelik, çatı ve tesisat kalemlerini hesaplar.
- Birim fiyat, fire, işçilik, genel gider, kâr ve KDV ile maliyet çıkarır.
- PDF ve formüllü Excel raporu verir; Excel'deki bağlantı ilgili mahali programda açar.
- Bilgisayarınızda çalışır: hesap, internet bağlantısı veya bulut hizmeti gerekmez.

Program aday üretir, kararı siz verirsiniz: onaylanmayan ölçü ve fiyat toplama girmez. DWG için ayrıca ODA File Converter gerekir.

![Mimari metraj ekranı](docs/images/mimari-metraj.png)

## Kurulum

Windows 10/11 x64, 1,6 GB boş alan. [Releases](https://github.com/omersari03/tallybeam/releases/latest) sayfasından `TallyBeam_Setup_2.3.0.exe` dosyasını indirip çalıştırın. Kurucu dijital olarak imzalı değildir, SmartScreen uyarısı görülebilir; dosyayı `SHA256SUMS.txt` ile doğrulayabilirsiniz.

## Geliştirme

Python 3.13:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python desktop\launch.py
.venv\Scripts\python run_tests.py core
.venv\Scripts\python run_tests.py qa
.venv\Scripts\python -m black desktop run_tests.py
.venv\Scripts\python -m ruff check desktop run_tests.py
```

| Yol | İçerik |
|---|---|
| `desktop/` | Uygulama kaynağı (`launch.py` giriş noktası) |
| `desktop/tests/`, `desktop/qa/` | Çekirdek ve arayüz testleri |
| `desktop/examples/` | Tümüyle yapay örnek çizim ve projeler |
| `desktop/packaging/` | Çevrimdışı kurucu ([ayrıntılar](desktop/packaging/README.md)) |

## Lisans

Kaynak kod [MIT](LICENSE). Kurucudaki üçüncü taraf bileşenler kendi lisanslarıyla dağıtılır: [liste](desktop/licenses/THIRD_PARTY_NOTICES.md).
