# Bulgu — Mimari (MVP)

Bulgu, bilgisayardaki belgeleri **adlarıyla değil içerikleriyle** bulan, tamamen yerel çalışan
bir Windows 11 uygulamasıdır. Bu belge kod yazılmadan önce üzerinde anlaşılacak tasarımdır.

## 1. Amaç ve kapsam

**Hedef:** Kullanıcı dosyanın adını bilmese de içindeki bir sözcüğü, rakamı ya da SQL adını
yazarak dosyayı birkaç saniye içinde bulur ve açar.

Örnek aramalar:

- `sp_KrediLimit` → bu prosedürü çağıran bütün `.sql` dosyaları
- `"risk değerlendirmesi" tür:docx` → geçen yılki Word raporu
- `Akdeniz Lojistik` → müşterinin adının geçtiği PDF, Excel ve Word belgeleri

| MVP'de var | MVP'de yok (sonraki aşamalar) |
|---|---|
| TXT, SQL, CSV, LOG, MD, JSON, XML ve kod dosyaları (py, ps1, cs, js…) | Taranmış PDF ve görsellerde OCR |
| PDF (metin katmanı olan), DOCX, XLSX | Anlamsal (yapay zekâ) arama |
| Seçilen klasörleri tarama, hariç tutma kuralları | E-posta arşivleri (PST/MSG), eski .doc/.xls |
| Türkçe uyumlu tam metin arama, vurgulu parçalar | Ağ paylaşımlarını izleme (yalnızca periyodik tarama var, bkz. 12.3) |
| Tür ve klasör filtresi, dosyayı ve klasörünü açma | Kurulum programı, otomatik güncelleme |
| Artımlı indeksleme ve klasör izleme (Aşama 3) | Lisans, web paneli, çoklu kullanıcı |

**Değişmez kurallar**

1. Hiçbir dosya, metin ya da istatistik ağa gönderilmez. Uygulamanın ağ çağrısı yoktur.
2. Orijinal dosyalar yalnızca okunur. Hiçbir zaman yazılmaz, taşınmaz, kilitlenmez.
3. Hariç tutulan klasörlere girilmez; indekslenmeleri bir yana, listelenmezler bile.
4. Bozuk, şifreli, kilitli ya da çok büyük bir dosya uygulamayı çökertmez. Kaydı "başarısız"
   olarak tutulur ve nedeni gösterilir.
5. Aynı dosya, değişmedikçe yeniden okunmaz.

## 2. Teknoloji

| Katman | Seçim | Neden |
|---|---|---|
| Dil | Python 3.11+ | Panolog'la aynı; altyapısı ve paketleme deneyimi yeniden kullanılır |
| Arayüz | PySide6-Essentials | Panolog'la aynı |
| Veritabanı | `sqlite3` (standart kütüphane) | Mevcut ortamda SQLite 3.50.4; FTS5 ve `trigram` tokenizer var |
| PDF | `pypdf` | Saf Python, BSD lisansı. PyMuPDF daha hızlı ama AGPL lisanslı |
| DOCX | Standart `zipfile` + `xml.etree` | Ek bağımlılık yok, `python-docx`'tan hızlı |
| XLSX | `openpyxl` (`read_only=True`) | Büyük dosyada belleği şişirmeden satır satır okur |
| Klasör izleme | `watchdog` (Aşama 3) | Windows'ta `ReadDirectoryChangesW` kullanır |
| Test | `pytest` | Panolog'la aynı |
| Paketleme | PyInstaller | Panolog'un `--self-test` yaklaşımı aynen alınır |

**Panolog'dan alınacaklar:** `lower_tr` (Türkçe büyük/küçük harf), `paths.py`'deki AppData
düzeni ve `*_HOME` ortam değişkeni, `storage/db.py`'deki PRAGMA ve `user_version` göç
düzeni, `selftest.py` yaklaşımı ve PyInstaller tarifi.

Bunlar **kopyalanır, ortak paket yapılmaz.** İki uygulama birbirinden bağımsız gelişir.
Ortak bir kütüphane ancak üçüncü bir uygulama aynı parçalara ihtiyaç duyarsa düşünülür.

## 3. Türkçe arama (en kritik karar)

SQLite FTS5 ile yapılan deneyin sonucu:

| Arama | `unicode61` | `trigram` |
|---|---|---|
| `ışık` → "IŞIK raporu" | ❌ bulamadı | ❌ bulamadı |
| `istanbul` → "İSTANBUL şubesi" | ❌ bulamadı | ❌ bulamadı |
| `kredi*` → "kredinin limiti" | ✅ | ✅ |
| `"kredi"` → "kredinin limiti" | ❌ | ✅ |
| `redi` → "kredinin limiti" | ❌ | ✅ |

FTS5'in kendi büyük/küçük harf dönüşümü Türkçe I/ı ve İ/i kurallarını bilmiyor. Ekler
yüzünden de ("kredinin", "kredileri") sözcük bazlı arama çoğu zaman ıskalıyor.

**Karar:**

1. **Normalleştirmeyi Python yapar, SQLite değil.** İndekse girecek metin ve arama sorgusu
   aynı `normalize()` işleminden geçer:
   - Türkçe kurallarla küçük harfe çevirme (`I→ı`, `İ→i`, sonra `lower()`)
   - ASCII katlama (`ç→c`, `ğ→g`, `ı→i`, `ö→o`, `ş→s`, `ü→u`)

   Böylece `isik`, `ışık` ve `IŞIK` aynı sonucu verir. Türkçe klavyesi olmayan biri de
   arayabilir.
2. **Tokenizer `trigram`.** Ekleri doğal olarak yakalar (`kredi` → "kredinin") ve kod adlarının
   ortasından arar (`KrediLimit` → `sp_KrediLimit`).

   Bedeli iki: indeks daha büyük olur (metin boyutunun kabaca 2–3 katı) ve 3 karakterden kısa
   terimler indeksten aranamaz. Kısa terimler (ör. `KK`) sonuçları yalnızca daraltan ikinci
   bir filtre olarak uygulanır. Tek başlarına yazılırlarsa kullanıcıya "en az 3 karakter"
   uyarısı gösterilir.
3. **`normalize()` uzunluğu korur.** Her karakter tam olarak bir karaktere dönüşür; bu kurala
   uymayan nadir karakterler olduğu gibi bırakılır. Böylece normalleştirilmiş metinde bulunan
   eşleşme konumu orijinal metinde de aynı konumdur. Vurgulu parçalar bu sayede **orijinal
   yazımla** ("IŞIK raporu") gösterilir, katlanmış haliyle ("isik raporu") değil.

## 4. Bileşenler

```
src/bulgu/
  __main__.py        giriş: arayüz, --self-test, CLI arama (geliştirme için)
  paths.py           %LOCALAPPDATA%\Bulgu, BULGU_HOME ile değiştirilebilir
  normalize.py       normalize(), uzunluk koruma testleriyle
  config.py          klasörler, hariç tutma kuralları, sınırlar (veritabanında)
  extract/
    base.py          Extractor arayüzü, ExtractResult, hata türleri
    plaintext.py     TXT/SQL/CSV/LOG/MD: kodlama tespiti
    structured.py    JSON (anahtar: değer), XML (etiket metni ve öznitelikler)
    pdf.py           sayfa sayfa, "[s.3]" işaretleriyle
    docx.py          paragraflar ve tablolar
    xlsx.py          "Sayfa1!B12: değer" satırları
    registry.py      uzantı → extractor
  index/
    db.py            bağlantı, PRAGMA'lar, şema göçleri
    repository.py    dosya kayıtları, metin, FTS işlemleri
  scanner.py         klasörleri gezer, hariç tutmayı uygular, değişenleri bulur
  indexer.py         iş kuyruğu, işçi süreçler, tek yazıcı
  search.py          sorgu ayrıştırma, FTS sorgusu, sıralama, parça üretimi
  selftest.py
  ui/
    main_window.py   arama kutusu, filtreler, sonuç listesi
    results.py       sonuç satırı ve vurgulu parçalar
    folders.py       klasör ve hariç tutma yönetimi
    status.py        indeksleme ilerlemesi, durdur/sürdür
```

### Çalışma modeli

```
Arayüz (ana iş parçacığı)
   │  sinyal / slot
   ▼
Indexer (QThread) ── tarama ──► iş kuyruğu
   │                               │
   │                     ProcessPoolExecutor (2–4 işçi süreç)
   │                     metin çıkarma, dosya başına zaman aşımı
   │                               │
   └──────── tek yazıcı ◄──────────┘
             SQLite: toplu işlemler, 50 dosyada bir commit
```

- **Metin çıkarma ayrı süreçlerde yapılır.** Bozuk bir PDF'te `pypdf` takılabilir ya da çok
  bellek tüketebilir. Ayrı süreçte bu durum zaman aşımına uğrar ve süreç yeniden başlatılır,
  arayüz etkilenmez.
- **Veritabanına tek bir iş parçacığı yazar.** SQLite eşzamanlı yazmayı sevmez. Arama
  okumaları WAL modu sayesinde yazmayla aynı anda yapılabilir.
- **Durdurma ve sürdürme:** Kuyruk bir bayrakla bekletilir. İptal edilen iş, sonraki
  açılışta "bekliyor" durumundan devam eder.

## 5. Metin çıkarma

| Tür | Yöntem | Sınırlar ve özel durumlar |
|---|---|---|
| TXT, SQL, CSV, LOG, MD | Sırayla: BOM → UTF-8 → cp1254 (Türkçe Windows) | İkili dosya sezilirse (NUL baytı) atlanır |
| JSON | Anahtar ve değerler `anahtar: değer` satırları olarak | Bozuk JSON düz metin olarak okunur |
| XML | Etiket metni ve öznitelik değerleri | Dış varlıklar kapalı (XXE'ye karşı) |
| PDF | `pypdf`, sayfa sayfa, `[s.N]` işaretleriyle | Şifreli → `encrypted`. Metin katmanı yok → `no_text` (ileride OCR) |
| DOCX | `word/document.xml`, paragraflar ve tablo hücreleri | Parola korumalı → `encrypted` |
| XLSX | Her hücre için `Sayfa!Hücre: değer` | Formül değil, kayıtlı değer. Satır sınırı ayarlanabilir |

**Genel sınırlar (ayarlanabilir):** dosya en fazla 50 MB, çıkarılan metin dosya başına en fazla
5 milyon karakter, zaman aşımı dosya başına 120 sn **işlemci süresi** (saat süresiyle en fazla
10 dk; pilde Windows arka plan süreçlerini yavaş çekirdeklerde çalıştırır, aynı iş 3-4 kat
işlemci süresi tutar). İlk sürüm saat süresiyle ölçüyordu: pille çalışırken Windows arka plan süreçlerine çok
az işlemci verdiği için büyük ama sağlam Excel/PDF dosyaları "süre aşıldı" sayılıyordu. Böyle
işaretlenmiş dosyalar v2 geçişiyle yeniden okunur.

Sınır aşıldığında dosya atlanmaz: o noktaya kadar okunan metin indekslenir ve dosya
"kısmi" olarak işaretlenir.

**Konum bilgisi:** PDF'te sayfa, Excel'de sayfa ve hücre bilgisi metnin içinde tutulur. Böylece
sonuçta yalnızca dosya değil, eşleşmenin tam yeri de görünür: `Bütçe.xlsx — Ocak!D14: 125.000`

## 6. Veritabanı şeması

Konum: `%LOCALAPPDATA%\Bulgu\bulgu.db`

```sql
CREATE TABLE roots (              -- kullanıcının seçtiği klasörler
  id        INTEGER PRIMARY KEY,
  path      TEXT NOT NULL UNIQUE,
  enabled   INTEGER NOT NULL DEFAULT 1,
  added_at  TEXT NOT NULL
);

CREATE TABLE excludes (           -- glob kuralları: **\node_modules, *.bak, D:\Arşiv\Eski
  id       INTEGER PRIMARY KEY,
  pattern  TEXT NOT NULL UNIQUE
);

CREATE TABLE files (
  id          INTEGER PRIMARY KEY,
  root_id     INTEGER NOT NULL REFERENCES roots(id) ON DELETE CASCADE,
  path        TEXT NOT NULL UNIQUE COLLATE NOCASE,   -- Windows yolları büyük/küçük harf duyarsız
  name        TEXT NOT NULL,
  ext         TEXT NOT NULL,
  size        INTEGER NOT NULL,
  mtime_ns    INTEGER NOT NULL,
  hash        TEXT,                -- BLAKE2b; yalnızca boyut ya da tarih değişince hesaplanır
  status      TEXT NOT NULL,       -- pending | indexed | partial | failed | skipped
  reason      TEXT,                -- encrypted | corrupt | no_text | too_large | timeout | locked | ...
  indexed_at  TEXT,
  seen_at     TEXT NOT NULL        -- son taramada görüldü; silinenleri bulmak için
);
CREATE INDEX files_status ON files(status);
CREATE INDEX files_hash   ON files(hash);

CREATE TABLE contents (           -- orijinal çıkarılmış metin, sıkıştırılmış
  file_id  INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
  text_z   BLOB NOT NULL          -- zlib(utf-8)
);

-- Normalleştirilmiş metnin indeksi. İçeriği saklamaz (contentless), yalnızca arar.
CREATE VIRTUAL TABLE fts USING fts5(
  body,
  content = '',
  contentless_delete = 1,
  tokenize = 'trigram'
);                                -- fts.rowid = files.id

CREATE TABLE search_history (id INTEGER PRIMARY KEY, query TEXT NOT NULL, at TEXT NOT NULL);
```

- **Metin iki kez saklanmaz.** FTS tablosu metni tutmaz, yalnızca indeksler. Orijinal metin
  sıkıştırılmış olarak `contents`'te durur ve yalnızca sonuçta gösterilecek parçayı üretmek
  için açılır.
- **Dosyanın kendisi veritabanına kopyalanmaz.** Yalnızca yolu, bilgileri ve metni tutulur.
- `PRAGMA journal_mode=WAL`, `foreign_keys=ON`, `secure_delete=ON` (Panolog'daki gibi).

## 7. İndeksleme yaşam döngüsü

```
tara ──► karşılaştır ──► çıkar ──► yaz ──► temizle
```

1. **Tara:** Her kök klasör `os.scandir` ile gezilir. Hariç tutulan klasörlere girilmez.
   Erişim hatası alan klasör atlanır ve günlüğe yazılır.
2. **Karşılaştır:** Her dosya için `(boyut, mtime_ns)` veritabanındakiyle karşılaştırılır.
   - Aynıysa: dokunulmaz, yalnızca `seen_at` güncellenir. İkinci ve sonraki taramaların hızlı
     olmasını sağlayan adım budur.
   - Farklıysa: hash hesaplanır. Hash aynıysa (yalnızca tarih değişmişse) metin yeniden
     çıkarılmaz.
   - Yeni dosyanın hash'i, başka yoldaki bir dosyayla aynıysa (taşınmış ya da kopyalanmış):
     metin oradan alınır, yeniden çıkarılmaz.
3. **Çıkar:** İşçi süreçte, zaman aşımıyla. Kilitli dosya `locked` olarak işaretlenir ve
   sonraki taramada yeniden denenir.
4. **Yaz:** `files`, `contents` ve `fts` tek bir işlem (transaction) içinde güncellenir.
5. **Temizle:** Tarama bitince `seen_at`'ı bu taramadan eski olan kayıtlar (silinmiş dosyalar)
   indeksten çıkarılır. Kök klasörün kendisine erişilemiyorsa (ör. USB disk takılı değilse)
   o kökün kayıtları **silinmez**.

**Ne zaman çalışır:** uygulama açılışında, kullanıcı istediğinde ve Aşama 3'ten sonra
klasör izleme ile.

Klasör izleme tek başına güvenilir değildir: olay tamponu taşabilir, uyku sonrasında olay
kaçabilir. Bu yüzden izleme olayları 2 saniye bekletilip toplu işlenir ve her açılışta bir
uzlaştırma taraması da yapılır.

## 8. Arama deneyimi

**Sorgu dili:**

| Yazılan | Anlamı |
|---|---|
| `kredi limit` | ikisini de içeren dosyalar |
| `"risk değerlendirmesi"` | tam ifade |
| `kredi -taslak` | "taslak" geçmeyenler |
| `tür:pdf`, `tür:excel,word`, `tür:xlsx` | dosya türü: grup (`pdf`, `word`, `excel`, `sql`, `kod`, `metin`, `veri`) ya da uzantı |
| `klasör:Raporlar` | yolunda "Raporlar" geçenler |
| `ad:bütçe` | yalnızca dosya adında arar |

**Sıralama:** FTS5 `bm25` puanı, dosya adındaki eşleşmeye ek puan ve yakın tarihli dosyalara
hafif öncelik.

**Sonuç satırı:**

```
📄 Kredi_Risk_2025.docx                              12.03.2025 · 84 KB
   D:\Belgeler\Raporlar\2025
   …müşterinin **kredi limit**i 2,5 milyon TL olarak belirlenmiş…
   …[s.4] toplam **kredi limit** kullanımı %78…
```

- Dosya başına en fazla 3 parça gösterilir. Parçalar orijinal yazımla, eşleşen kısım
  vurgulanarak verilir.
- `Enter` dosyayı açar, `Ctrl+Enter` dosyayı Gezgin'de seçili olarak gösterir,
  `Ctrl+C` yolunu kopyalar.
- Yazdıkça arama yapılır (200 ms gecikmeyle). Hedef: 250.000 dosyalık indekste 500 ms'nin
  altında sonuç (bkz. 12.2).
- Alt şeritte indeks durumu görünür: "12.480 dosya · 3 başarısız · son tarama 5 dk önce".
  Başarısız dosyalar listesi nedenleriyle birlikte açılabilir.

## 9. Gizlilik

- İndeks `%LOCALAPPDATA%\Bulgu` altında durur ve belgelerin **düz metnini** içerir; Windows
  Search'ün indeksi de böyledir. Bu README'de açıkça yazılır.
- Ayarlarda tek tuşla "Tüm indeksi sil" seçeneği bulunur. Veritabanı dosyası silinir ve
  yeniden oluşturulur.
- Telemetri, çökme raporu ve güncelleme denetimi yoktur.

## 10. Test

- **Birim testleri:** `normalize()` (Türkçe durumlar ve uzunluk koruma), her extractor
  (`tests/data` altında küçük örnek dosyalar: şifreli PDF, bozuk DOCX, cp1254 kodlu SQL),
  sorgu ayrıştırma ve parça üretimi.
- **Entegrasyon testleri:** Geçici klasörde dosya oluştur, indeksle, ara. Sonra değiştir,
  taşı, sil ve her adımda sonucun doğru güncellendiğini kontrol et.
- **Performans testi:** Sentetik 250.000 dosyalık bir klasör üreten betik. İlk indeksleme
  süresi, indeks boyutu, değişiklik yokken ikinci tarama süresi (hedef: 60 sn altı) ve arama
  süresi ölçülür.
- **`--self-test`:** Paketlenmiş exe'nin her extractor'ı ve FTS5 trigram desteğini
  doğruladığı rapor (Panolog'daki gibi).

## 11. Yol haritası

| Aşama | İçerik | Bitti sayılması için |
|---|---|---|
| 0 | Proje iskeleti, `normalize()`, şema, testler | `pytest` geçiyor |
| 1 | Extractor'lar, tarayıcı, indeksleyici, **CLI arama** | `python -m bulgu ara "kredi"` gerçek klasörde doğru sonuç veriyor |
| 2 | Arayüz: arama, sonuçlar, klasör yönetimi, ilerleme, durdur/sürdür | Günlük kullanılabilir |
| 3 | Artımlı tarama, klasör izleme, başarısızlar listesi, arama geçmişi, istatistikler | Değişiklikler kendiliğinden yansıyor |
| 4 | PyInstaller klasör paketi, `--self-test`, README, indeks şifreleme değerlendirmesi | `dist\Bulgu\Bulgu.exe` temiz makinede ve kurum bilgisayarında çalışıyor |
| Sonra | Taranmış PDF için OCR (Panolog'un OCR'ı), global kısayol, anlamsal arama | — |

Arayüzden önce CLI yazılmasının nedeni şu: indeksleme ve aramanın doğruluğu, arayüz
karmaşası olmadan gerçek klasörlerde doğrulanır.

## 12. Kararlar

| Konu | Karar |
|---|---|
| Ölçek | Olabildiğince çok dosya. Tasarım hedefi **250.000 dosya**; kişisel ve kurum bilgisayarı |
| OneDrive | Bulutta duran dosyalar indirilmez (aşağıya bakın) |
| Çalışma biçimi | Panolog gibi tepside durur, global kısayolla açılır |

### 12.1 OneDrive: klasör değil, dosya bazında karar

Windows'ta (özellikle kurum bilgisayarlarında "Known Folder Move" ile) **Belgeler ve Masaüstü
çoğu zaman OneDrive'ın içindedir**. Bu makinede de `C:\Users\mesut\OneDrive\Documents` böyle.

OneDrive klasörünü tamamen hariç tutmak bu yüzden yanlış olur: Belgeler ve Masaüstü de
indekslenmez.

**Kural:** OneDrive klasörleri taranır, ama yalnızca **bilgisayarda gerçekten bulunan**
dosyalar okunur.

- `FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS`, `RECALL_ON_OPEN` ya da `OFFLINE` özniteliği olan
  dosyanın içeriği okunmaz. Okunursa OneDrive onu indirmeye başlar.
- Bu dosyalar yalnızca **adlarıyla** indekslenir (`reason = cloud_only`) ve sonuçlarda bulut
  simgesiyle gösterilir.
- Kullanıcı bir dosyayı açıp yerel hale getirdiğinde, sonraki taramada içeriği de indekslenir.

İlk açılışta önerilen kökler Belgeler, Masaüstü ve İndirilenler'dir; Windows'tan sorularak
bulunur, OneDrive'da olup olmamalarına bakılmaz.

### 12.2 Ölçek: 250.000 dosya

| Konu | Önlem |
|---|---|
| İlk indeksleme saatler sürebilir | Kaldığı yerden devam eder: kapatılıp açılınca baştan başlamaz. İşçi süreçler **düşük CPU ve G/Ç önceliğiyle** çalışır |
| Bilgisayarı yavaşlatmamalı | Varsayılan 2 işçi süreç. Pil %30'un altındayken ya da pil tasarrufu açıkken ve tam ekran uygulama (sunum, toplantı) varken duraklar. Yalnızca pille çalışmak yetmez: ilk sürümde dizüstünde ilk indeksleme hiç başlamıyordu |
| İndeks büyüklüğü (trigram) | Ölçülen: 250.000 dosya / 764 MB metin → 2,35 GB (bkz. 12.5). Ayarlarda boyut ve dosya türüne göre dağılım gösterilir, disk 2 GB'ın altına inince indeksleme durur |
| Büyük Excel ve log dosyaları | Tür başına sınır: XLSX 200.000 hücre, LOG/CSV 20 MB. Sınırı aşan dosya "kısmi" indekslenir |
| Arama hızı | 250.000 dosyada hedef 500 ms; ölçülen 30–430 ms (bkz. 12.5). Arama ayrı iş parçacığında çalışır, yazarken arayüz donmaz |
| Gereksiz dosyalar | Varsayılan hariç tutma listesi: `node_modules`, `.git`, `.venv`, `__pycache__`, `$RECYCLE.BIN`, `AppData`, `Windows`, `Program Files*`, Office kilit dosyaları `~$*` |
| Uzun yollar | 260 karakteri aşan yollar `\\?\` önekiyle okunur |

### 12.3 Kurum bilgisayarı

| Risk | Ne yapılacak |
|---|---|
| **Veri politikası.** İndeks, kurum belgelerinin düz metnini ayrı bir dosyada tutar. Bu, şirketin bilgi güvenliği ya da KVKK kurallarına takılabilir | Kurum bilgisayarında kullanmadan önce BT birimine sorulmalı. İndeks şifrelemesi değerlendirildi, yapılmadı (bkz. 12.6) |
| **Antivirüs/EDR.** Binlerce belgeyi hızla okuyan imzasız bir exe, fidye yazılımına benzer davranış gösterir | Düşük hızda okuma (yukarıdaki önlemler), tek dosya yerine **klasör çıktısı** (`COLLECT`). Panolog README'sinde `%TEMP%`'ten çalıştırma engeli zaten not edilmişti |
| **Uygulama kısıtlaması (AppLocker).** Kullanıcı klasöründen exe çalıştırılamayabilir | Çözümü bizde değil; BT onayı gerekir. README'de belirtilecek |
| **Ağ paylaşımları** (`\\sunucu\paylaşım`, eşlenmiş sürücüler) | Kök olarak eklenebilir, ama izlenmez, yalnızca periyodik taranır (varsayılan günde bir). Erişilemediğinde kayıtları silinmez. VPN algılanmaz: yavaş bağlantıda tarama uzun sürer, bu yüzden aralık ayarlanabilir |
| **Profil boyutu.** Gezici (roaming) profillerde büyük dosyalar sorun çıkarır | İndeks `%LOCALAPPDATA%`'da durur, gezici profile girmez. Konum değiştirme MVP'de yok |
| **Depo herkese açık** | `tests/data` altına yalnızca uydurma içerikli örnek dosyalar konur, kurum belgesi asla konmaz |

### 12.4 Tepsi ve kısayol

- Panolog'un tepsi ve global kısayol kodu kopyalanır. İki uygulama aynı anda çalışır.
- Varsayılan kısayol: **`Ctrl+Alt+Space`**, ayarlardan değiştirilebilir. Panolog `Ctrl+Shift+V`
  ve `Ctrl+Alt+N` kullanıyor; çakışmaz.
- Türkçe Q klavyede `Ctrl+Alt` = `AltGr`'dir. `AltGr` ile karakter yazan tuşlar (`AltGr+Q` = @
  gibi) kısayol yapılmamalı. `Space` bu açıdan güvenli.
- Pencere açılınca imleç arama kutusundadır. `Esc` gizler, son arama ve sonuçlar korunur.
- "Windows ile başlat" seçeneği Panolog'daki gibi `HKCU\...\Run` ile çalışır; yönetici yetkisi
  gerektirmez.

### 12.5 Ölçümler (5 Aralık 2026)

`tools/perf.py` ile sentetik 250.000 dosya (764 MB; %35 TXT, %20 SQL, %15 CSV, %10 JSON,
%10 kod, %7 DOCX, %3 XLSX), 2 düşük öncelikli işçi süreç:

| Ölçüm | Değer |
|---|---|
| İlk indeksleme | 459 sn (545 dosya/sn) |
| Değişiklik yokken yeniden tarama | 3,7 sn |
| İndeks boyutu | 2,35 GB (metnin ~3 katı) |

Arama (medyan, 100 sonuç ve 40 sonucun vurgulu parçalarıyla):

| Sorgu | Süre |
|---|---|
| `kredi limit`, `sp_Rapor`, `bütçe tür:excel` (çok geniş) | 85–125 ms |
| `ışık`, `ad:rapor_1`, `klasör:… rapor` | 30–50 ms |
| `"risk değerlendirme"` (tam ifade, çok geniş) | 320 ms |
| `müşteri -fatura` (hariç tutma, çok geniş) | 430 ms |
| Nadir sözcük | 3 ms |

Ölçüm sırasında bulunup düzeltilenler:

- Düz metin okuyucu her dosya için 20 MB'lık tampon ayırıyordu: 79 → 360 dosya/sn.
- Bekleyen dosyalar FTS'e yazılıp sonra siliniyordu, duraklatma koşulları her dosyada
  soruluyordu, commit 50 dosyada birdi: 96 → 545 dosya/sn (büyük indekste).
- bm25 bütün eşleşmeler için hesaplanıyordu (500–970 ms). 5.000'den fazla eşleşmede puanlama
  atlanır: adında geçenler ve en son indekslenenler gösterilir, kullanıcıya daraltma önerilir.
  Bunun bedeli: çok geniş sorgularda sıralama alakaya göre değil, yeniliğe göredir.

Gerçek veri: geliştirici bilgisayarındaki kullanıcı profilinin tamamı (`C:\Users\<kullanıcı>`)
kök olarak verildi. İlk deneme ve düzeltmelerden sonraki deneme:

| Ölçüm | İlk deneme | Düzeltmelerden sonra |
|---|---|---|
| Dosya | 288.859 (7,4 GB) | 61.766 (3,6 GB) |
| İlk indeksleme | 59 dk | 13 dk |
| Değişiklik yokken tarama | 23 sn | 4,7 sn |
| İndeks boyutu | 10,4 GB | 2,1 GB |
| Okunamayan | 118 | 63 |
| `kredi` araması | 812 ms | 111 ms |

Bulunup düzeltilenler:

- JSON'daki yarım emoji kaçışı (`"\ud83d"`) UTF-8'e yazılamadığı için bütün çalışmayı
  durduruyordu. Metin temizleniyor; her dosya ayrı SAVEPOINT içinde yazılıyor, bir dosyanın
  hatası yalnızca o dosyayı "okunamadı" yapıyor; UTF-8'e çevrilemeyen yollar atlanıyor.
- Dosyaların %70'i (205 bin) anaconda3 paket klasöründen geliyordu. Varsayılan hariç tutmalara
  paket ve araç önbellekleri eklendi (`anaconda3`, `site-packages`, `.npm`, `.cache`,
  `.gradle`, `*.min.js` vb.).
- 1 MB'tan büyük 518 dosya (çoğu JSON/JS) indeksin 2,1 GB'ını oluşturuyordu. Kod ve veri
  dosyalarından (JSON, XML, betikler) en fazla 1 milyon karakter alınıyor; düz metin, Word,
  PDF ve Excel bu sınıra girmez.
- Vurgulu parça için 5 milyon karakterlik belge baştan sona normalleştiriliyordu (~650 ms).
  Metin 256 KB'lık parçalar halinde açılıyor, 3 parça bulununca duruluyor.

### 12.6 İndeks şifrelemesi (değerlendirme)

Sonuç: **MVP'de yapılmadı.** Nedenleri:

- Python'un `sqlite3` modülü şifreleme desteklemez. SQLCipher gibi bir derleme gerekir; bu da
  FTS5 trigram desteğiyle birlikte paketlenip bakımı yapılması gereken ayrı bir ikili demektir.
- Yalnızca `contents` tablosundaki metni DPAPI ile şifrelemek yetmez: FTS indeksindeki trigram
  verisi metnin büyük kısmını yeniden kurmaya yeter.
- Asıl risk (kayıp ya da çalınan dizüstü) disk şifrelemesiyle karşılanır. Kurum bilgisayarlarında
  BitLocker genellikle açıktır; indeks dosyası da kullanıcının kendi profilindedir.

Kurum gerektirirse sonraki adım SQLCipher tabanlı bir derlemedir; anahtar DPAPI ile kullanıcıya
bağlanır.
