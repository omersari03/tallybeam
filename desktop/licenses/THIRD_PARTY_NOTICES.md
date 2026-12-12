# Üçüncü taraf bileşenler / Third-party components

TallyBeam kaynak kodu MIT lisanslıdır (`desktop/LICENSE.txt`). Windows kurucusu
aşağıdaki bileşenleri değiştirilmemiş halleriyle içerir. Lisans metinleri kurulumda
`runtime\LICENSE.txt` ve `runtime\Lib\site-packages\<paket>.dist-info` altındadır.

| Bileşen | Sürüm | Lisans | Kaynak |
|---|---|---|---|
| CPython | 3.13 | PSF-2.0 | https://www.python.org |
| PySide6 Essentials, Shiboken6, Qt | 6.8.3 | LGPL-3.0 | https://code.qt.io/cgit/pyside/pyside-setup.git, https://code.qt.io |
| NumPy | 2.3.5 | BSD-3-Clause | https://github.com/numpy/numpy |
| SciPy | 1.17.0 | BSD-3-Clause | https://github.com/scipy/scipy |
| Pillow | 12.3.0 | MIT-CMU | https://github.com/python-pillow/Pillow |
| ezdxf | 1.4.4 | MIT | https://github.com/mozman/ezdxf |
| Shapely (GEOS: LGPL-2.1) | 2.1.1 | BSD-3-Clause | https://github.com/shapely/shapely |
| pdfplumber | 0.11.8 | MIT | https://github.com/jsvine/pdfplumber |
| pdfminer.six | 20251107 | MIT | https://github.com/pdfminer/pdfminer.six |
| pypdfium2 (PDFium) | 5.3.0 | BSD-3-Clause, Apache-2.0 | https://github.com/pypdfium2-team/pypdfium2 |
| ReportLab | 4.4.9 | BSD | https://www.reportlab.com |
| XlsxWriter | 3.2.9 | BSD-2-Clause | https://github.com/jmcnamara/XlsxWriter |
| fontTools | 4.66.1 | MIT | https://github.com/fonttools/fonttools |
| cryptography | 50.0.2 | Apache-2.0 / BSD-3-Clause | https://github.com/pyca/cryptography |
| cffi | 2.1.1 | MIT-0 | https://github.com/python-cffi/cffi |
| pycparser | 3.0 | BSD-3-Clause | https://github.com/eliben/pycparser |
| pyparsing | 3.3.3 | MIT | https://github.com/pyparsing/pyparsing |
| charset-normalizer | 3.5.2 | MIT | https://github.com/jawah/charset_normalizer |
| typing_extensions | 4.16.0 | PSF-2.0 | https://github.com/python/typing_extensions |
| DejaVu Fonts | - | `assets/DejaVu-LICENSE.txt` | https://dejavu-fonts.github.io |

Qt ve PySide6, LGPL-3.0 uyarınca ayrı DLL dosyaları olarak kullanılır;
`runtime\Lib\site-packages\PySide6` klasöründeki dosyalar uyumlu bir derlemeyle
değiştirilebilir. Metinler: `LGPL-3.0.txt`, `GPL-3.0.txt`.
