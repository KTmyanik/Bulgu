# Bulgu

Windows 11 için yerel belge arama uygulaması. Dosyaları adlarıyla değil **içerikleriyle** bulur:
PDF, Word, Excel, SQL, CSV, JSON, XML, düz metin ve kod dosyaları. Tepside durur, global
kısayolla (varsayılan `Ctrl+Alt+Space`) açılır.

- **Türkçe uyumlu:** `isik`, `ışık` ve `IŞIK` aynı sonucu verir. Sözcük parçası da bulunur:
  `kredi` → "kredinin", `KrediLimit` → `sp_KrediLimit`.
- **Yerinde gösterir:** sonuçta eşleşen satır, PDF'te sayfa, Excel'de sayfa ve hücre görünür.
- **Hiçbir şey internete gitmez.** İndeks `%LOCALAPPDATA%\Bulgu` altında, bu bilgisayarda kalır.

Tasarım ve kararlar: [docs/MIMARI.md](docs/MIMARI.md)

## İndirme

[Sürümler](https://github.com/KTmyanik/Bulgu/releases) sayfasından `Bulgu-0.1.2.zip` dosyasını
indirin, bir klasöre açın ve `Bulgu.exe`'yi çalıştırın; kurulum gerekmez. Aynı klasör depoda
`dist/Bulgu` altında da vardır. `Bulgu.exe` yanındaki `_internal` klasörüyle birlikte durmalıdır.

## Kullanım

| Yazılan | Anlamı |
|---|---|
| `kredi limit` | ikisini de içeren dosyalar (adında ya da içeriğinde) |
| `"risk değerlendirmesi"` | tam ifade |
| `kredi -taslak` | "taslak" geçmeyenler |
| `tür:pdf`, `tür:excel,word` | dosya türü (`pdf`, `word`, `excel`, `sql`, `kod`, `metin`, `veri` ya da uzantı) |
| `klasör:Raporlar` | yolunda "Raporlar" geçenler |
| `ad:bütçe` | yalnızca dosya adında |

`Enter` dosyayı açar, `Ctrl+Enter` klasöründe gösterir, `Ctrl+C` yolunu kopyalar, `Esc` gizler.
Sözcükler en az 3 karakter olmalı; daha kısa bir sözcük (`TL`) ancak uzun bir sözcükle
birlikte daraltmak için kullanılabilir.

İlk açılışta Belgeler, Masaüstü ve İndirilenler eklenir ve indeksleme başlar. Klasörler,
hariç tutma kuralları ve diğer ayarlar tepsi menüsündeki **Ayarlar**'dadır.

### Bilinmesi gerekenler

- **İlk indeksleme uzun sürebilir.** Düşük öncelikle çalışır; pil %30'un altına indiğinde
  ya da pil tasarrufu açıkken, tam ekran uygulama ya da sunum açıkken ve diskte 2 GB'tan az yer
  kaldığında kendiliğinden duraklar. **Şimdi tara** pil ve tam ekran koşullarını beklemez.
  Kapatıp açınca kaldığı yerden devam eder.
- **Değişiklikler kendiliğinden yansır.** Klasörler izlenir; ayrıca açılışta ve 6 saatte bir
  uzlaştırma taraması yapılır. Değişmeyen dosyalar yeniden okunmaz.
- **OneDrive:** Yalnızca bilgisayarda bulunan dosyaların içeriği okunur. Bulutta duran
  ("yalnızca çevrimiçi") dosyalar indirilmez, adlarıyla aranır.
- **Ağ paylaşımları** izlenmez; günde bir kez ve "Şimdi tara" ile taranır. Erişilemeyen bir
  klasörün (takılı olmayan disk, kapalı sunucu) kayıtları silinmez.
- **Okunamayanlar:** Parola korumalı, bozuk, taranmış (metin katmanı olmayan) ya da 50 MB'tan
  büyük dosyaların adları yine aranır. Liste: Ayarlar → İndeks → Sorunlu dosyalar.
- **Desteklenmeyenler:** Eski `.doc`/`.xls`, PowerPoint, e-posta arşivleri, görsellerde ve
  taranmış PDF'lerde metin tanıma (OCR).

### Gizlilik ve kurum bilgisayarı

İndeks belgelerin **düz metnini** içerir (Windows Search'ün indeksi de böyledir). Bulgu
telemetri, çökme raporu ya da güncelleme denetimi için bile ağa çıkmaz.

**Kurum bilgisayarında kullanmadan önce** şirketin bilgi güvenliği ve KVKK kurallarına uygun
olup olmadığını BT birimine sorun. "Ayarlar → İndeks → Tüm indeksi sil" belgelerden çıkarılan
bütün metni kalıcı olarak siler.

## Kurulum (geliştirme)

Python 3.12+ gerekir.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

```powershell
.\.venv\Scripts\pythonw.exe -m bulgu
```

Testler: `.\.venv\Scripts\python.exe -m pytest`

Arayüz olmadan denemek için komut satırı:

```powershell
.\.venv\Scripts\python.exe -m bulgu klasor-ekle "D:\Belgeler"
.\.venv\Scripts\python.exe -m bulgu indeksle
.\.venv\Scripts\python.exe -m bulgu ara "kredi limit tür:pdf"
.\.venv\Scripts\python.exe -m bulgu durum
```

Performans ölçümü (indeks geçici bir klasöre yazılır):

```powershell
.\.venv\Scripts\python.exe tools\perf.py --files 250000 --dir D:\perf-data
```

## Paketleme

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[build]"
```

```powershell
.\.venv\Scripts\pyinstaller.exe packaging\bulgu.spec --noconfirm
```

Çıktı `dist\Bulgu\` klasörüdür (yaklaşık 75 MB): `Bulgu.exe` ve yanındaki `_internal`.
Klasörün tamamını kalıcı bir yere (ör. `%LOCALAPPDATA%\Programs\Bulgu`) kopyalayıp `Bulgu.exe`'yi
çalıştırın. Python kurulu olmayan makinede de çalışır.

Paketin sağlam olduğunu çalışan kopyaya ve verilere dokunmadan doğrulamak için:

```powershell
.\dist\Bulgu\Bulgu.exe --self-test rapor.txt; Get-Content rapor.txt -Encoding utf8
```

Son satır `SONUÇ: başarılı` olmalıdır.

- **Neden tek dosya değil:** Tek dosyalık exe her açılışta kendini `%TEMP%`'e açar; kurum
  bilgisayarlarında güvenlik yazılımları bunu sık engeller. Klasör çıktısı hızlı açılır.
- **İmzasızdır.** SmartScreen ilk çalıştırmada uyarabilir; binlerce belgeyi okuyan imzasız bir
  süreç antivirüs yazılımlarında yanlış alarm verebilir. Kurum içinde dağıtılacaksa kod imzalama
  sertifikasıyla imzalanmalıdır. AppLocker gibi kısıtlamalar varsa BT onayı gerekir.
- **"Windows ile başlat"** exe'nin o anki yolunu kaydeder; klasörü taşırsanız ayarı kapatıp
  yeniden açın.
- **Sürüm yükseltme:** Bulgu'yu tepsiden kapatın, `dist\Bulgu` klasörünün içeriğini eskisinin
  üzerine kopyalayın. İndeks ve ayarlar `%LOCALAPPDATA%\Bulgu`'da durduğu için korunur;
  veritabanı şeması gerekirse ilk açılışta kendiliğinden güncellenir.
