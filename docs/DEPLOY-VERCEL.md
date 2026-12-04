# Deployment demo di Vercel (Neon PostgreSQL + Vercel Blob private)

Dokumen ini menjelaskan **persiapan** deployment demo. Repositori ini sudah siap secara kode dan konfigurasi, tetapi
**belum ada** database Neon, store Blob, project Vercel, maupun deploy. Semua langkah provisioning di bawah dijalankan
manual pada tahap berikutnya, hanya setelah disetujui.

> ## ⚠️ Deployment TANPA autentikasi
>
> Aplikasi **tidak punya login**. URL root langsung membuka Dashboard, dan **siapa pun yang mengetahui URL dapat melihat
> data, membuat/mengubah kredensial, serta generate/unduh/upload dokumen**. Deployment ini **hanya untuk demo/internal**
> dengan data sintetis; **bukan untuk produksi/data sensitif** tanpa lapisan akses eksternal (Vercel Deployment
> Protection, VPN/IP allowlist, atau proxy SSO). Blob tetap **private**: file hanya disajikan lewat view aplikasi,
> URL/token Blob tidak pernah diekspos.

> Demo ini memakai **data sintetis/fiktif**. Dataset klaim (`data/raw/`) dan dokumen rumah sakit nyata **tidak** boleh
> ikut deployment (lihat `.gitignore` dan `.vercelignore`).

## 1. Arsitektur

```
Browser ──HTTPS──▶ Vercel (satu Python Function: config/wsgi.py, Django)
                       │  asset statis (/static) ← CDN Vercel (hasil collectstatic otomatis)
                       ├──▶ Neon PostgreSQL        (DATABASE_URL, URL *pooled*)
                       └──▶ Vercel Blob PRIVATE    (DOKUMEN_STORAGE=blob, BLOB_READ_WRITE_TOKEN)
```

| Komponen | Lokal (default) | Deployment demo |
|---|---|---|
| Database | SQLite `db.sqlite3` | Neon PostgreSQL lewat `DATABASE_URL` (driver `psycopg` 3) |
| File dokumen / PDF | folder `storage/` | Vercel Blob **private** (`DOKUMEN_STORAGE=blob`) |
| OCR | Tesseract lokal (`OCR_ENGINE=tesseract-cli`) | library `tesserocr` + `apps/ocr/tessdata` (`OCR_ENGINE=tesserocr`, default di Vercel); saklar `OCR_DINONAKTIFKAN` |
| Static | `runserver` | `collectstatic` otomatis oleh Vercel, disajikan CDN |
| Batas upload | 10 / 20 MB | 4 MB (env) |

Tidak ada perubahan skema database: `makemigrations --check` bersih dan tidak ada migrasi baru. Jalur logis file tidak
berubah (`legalitas/…`, `daftar_dokter/…`, `generated_pdf/<uuid>.pdf`, `signed_pdf/<uuid>.pdf`); hanya backend storage
yang berganti, lewat satu pintu `apps.documents.storage.penyimpanan_dokumen()`.

### Blob private

- Semua objek dibuat dengan `access="private"`: **tidak ada URL publik** (`url()` ditolak). File hanya bisa dibuka lewat
  view unduh aplikasi (tanpa login) yang memeriksa kepemilikan kredensial (`Cache-Control: no-store, private`).
- SDK Python `vercel` hanya mendukung **token statis** `BLOB_READ_WRITE_TOKEN` (tidak ada OIDC seperti SDK JavaScript).
  Token itu rahasia: simpan hanya sebagai environment variable Vercel (ditandai sensitive), jangan di-commit, jangan di log.
- `get` membaca seluruh isi file ke memori. Dengan batas upload 4 MB dan PDF hasil export berukuran kecil, ini aman.
- **Versi dependensi di-PIN persis** di `requirements.txt` (termasuk dependensi transitif). SDK `vercel` TIDAK boleh naik ke
  0.12.x tanpa migrasi adapter: 0.12.0 (2026-10-15) menghapus `BlobClient` dan membuat semua unduhan/penyimpanan file gagal
  (AUDIT-001). Test kontrak `KontrakSdkVercelTests` akan GAGAL (bukan skip) bila SDK/API tidak cocok. Memperbarui versi:
  ubah pin, jalankan seluruh test, lalu deploy ke Preview dan uji unduh/generate/upload sebelum Production.
- Bila storage/SDK gagal saat unduh, aplikasi menjawab HTTP 503 (teks jelas, tanpa detail internal), bukan 500; file yang
  memang tidak ada tetap 404.
- Galat Blob dipetakan ke `OSError`/`FileNotFoundError` dengan pesan yang hanya memuat nama kelas galat (tidak ada token,
  URL berotorisasi, atau isi file). Tes memakai klien Blob palsu; **perilaku nyata baru terverifikasi setelah provisioning**
  (lihat checklist akseptansi).

### OCR pada Vercel

Runtime Python Vercel tidak menyediakan **program** `tesseract` (dan paket pip `pytesseract` hanya pembungkus program
itu). Karena itu di Vercel dipakai engine `OCR_ENGINE=tesserocr` (default otomatis bila variabel `VERCEL` ada):

- Paket `tesserocr==2.11.0` (hanya `sys_platform == "linux"` di `requirements.txt`) adalah wheel manylinux_2_28 x86_64
  untuk Python 3.12 yang **membawa** libtesseract 5.5.1 + leptonica sendiri (±15 MB); tidak perlu paket sistem atau
  build. Runtime Vercel (Amazon Linux 2023, glibc 2.34, x86_64) memenuhi syarat glibc >= 2.28.
- Data bahasa `ind` + `eng` (±12 MB) ada di `apps/ocr/tessdata` dan ikut ke fungsi lewat `includeFiles` di
  `vercel.json`. Isinya identik byte-per-byte dengan instalasi Tesseract lokal (hash di README folder itu).
- OCR berjalan di dalam proses fungsi: tanpa layanan luar, tanpa biaya API, gambar tidak ditulis ke disk.
- Setiap halaman dirapikan dulu (`OCR_PRAPROSES`): kemiringan kecil diluruskan dan garis tabel dihapus, sehingga isi
  sel tabel (absensi/daftar hadir, rekap) tidak hilang.
- `OCR_BATAS_WAKTU_TOTAL_DETIK` (default 35 di Vercel) menghentikan OCR sebelum `maxDuration` fungsi (60 detik):
  halaman yang sudah terbaca disimpan dengan catatan "hanya N halaman pertama yang dibaca", atau gagal dengan pesan
  jelas bila belum ada halaman yang selesai. Dokumen yang tertahan "Sedang diproses" lebih dari 5 menit (fungsi
  dihentikan paksa) dapat diproses ulang.
- **Wajib dimuat saat start:** `import tesserocr` memanggil `signal.signal()` yang hanya boleh dari thread utama,
  sedangkan runtime Vercel menangani request di thread lain (impor pertama di dalam request gagal dengan
  "signal only works in main thread" -> HTTP 500). Karena itu `OcrConfig.ready()` memuatnya saat aplikasi start
  (`engines.muat_tesserocr`); jangan memindahkan impor ke dalam fungsi request.
- Ukuran fungsi bertambah ±12 MB (84,19 MB vs 72,49 MB pada Preview PR).
- **Terbukti di runtime Vercel nyata** (proyek probe terpisah `plkk-ocr-probe`: tanpa database/Blob; Python 3.12.15,
  x86_64, glibc 2.34, 2 vCPU, iad1; modul OCR yang sama): PDF scan 1 halaman 2,3 dtk, 3 halaman 5,5 dtk, foto/PNG
  1,3-1,8 dtk, halaman kosong 0,7 dtk (teks kosong, tidak ada teks karangan), PDF rusak gagal dengan pesan jelas;
  memori puncak 218-271 MB. Hasil identik dengan Linux lokal. Pengujian aplikasi Django utuh di Vercel tetap
  membutuhkan proyek/env terpisah dengan database sendiri (jangan memakai database/Blob Production).

**E2E aplikasi Django utuh di Vercel terisolasi (2026-11-02, commit 774a00d).** Proyek uji `plkk-ocr-probe` (bukan
Production): salinan aplikasi yang sama, hanya ditambah settings uji (SQLite + storage di `/tmp` fungsi, tanpa Neon/Blob,
`KREDENSIAL_PER_BROWSER_AKTIF=True`, batas upload 4 MB) dan bootstrap master faskes fiktif. Hasil:

- `OcrConfig.ready()` memuat tesserocr saat start; tidak ada error `signal` di request thread (log 41 request: 0
  Traceback, 0 timeout, 0 5xx). Ukuran fungsi 84,21 MB; cold start termasuk migrate 8,8 dtk.
- Upload absensi sintetis lewat UI: PDF digital (text layer), PDF scan, JPG, PNG, foto miring kualitas rendah ->
  teks tampil di kartu dokumen; pesan "teks berhasil dibaca, tetapi data utama ... belum dapat diverifikasi";
  status tetap "Perlu review admin" (0 badge terverifikasi). Paksa OCR ulang berhasil. Surat Izin fiktif hasil scan:
  data utama ditemukan, tetap "BELUM terverifikasi".
- Galat jelas: PNG kosong -> "teks tidak dapat dibaca"; PDF rusak/.txt -> ditolak validasi; file 9,3 MB -> 413
  platform (di browser sudah dicegah `batas_upload.js`).
- Batas waktu: Rekap SIP scan 30 halaman -> 23 halaman terbaca, catatan batas waktu 35 dtk, request 39,3 dtk (< 60).
- Kepemilikan: browser lain -> 404 untuk legalitas, unduh, proses/paksa OCR, upload, SDM; pemilik -> 200.

### Checklist aktivasi OCR saat Production di-resume

> **Status:** SUDAH dijalankan pada 2026-11-02 (PR #38 dan #39, `OCR_DINONAKTIFKAN=0`). Uji sintetis di Production lulus: PDF digital,
> scan, JPG, PNG, foto miring, paksa OCR, galat jelas, rekap 30 halaman (22 halaman terbaca, 35,5 dtk), browser lain 404, log bersih.
> Daftar di bawah dipertahankan sebagai prosedur ulang/rollback.

1. Resume project (persetujuan pemilik) -> merge PR OCR -> pastikan build Production sukses (fungsi ±84 MB).
2. Hapus env `OCR_DINONAKTIFKAN` di Production (atau isi `0`) -> redeploy. Tidak ada env/secret/migrasi baru.
3. Uji dengan dokumen SINTETIS pada draft uji (izin terpisah karena menulis ke Production), lalu cek log fungsi:
   tidak ada "signal only works in main thread", FUNCTION_INVOCATION_TIMEOUT, atau galat memori.
4. Rollback cepat: `OCR_DINONAKTIFKAN=1` -> redeploy (data tidak berubah).

Saklar utama tetap `OCR_DINONAKTIFKAN`:

- `1`: OCR **tidak** dijalankan. PDF **digital** (punya text layer) tetap dibaca otomatis; PDF hasil scan dan foto
  dicatat GAGAL dengan pesan *"OCR belum tersedia pada server. OCR otomatis tidak tersedia pada deployment demo ini…"*.
  Tidak ada keberhasilan palsu; admin mengisi/memverifikasi data secara manual.
- dihapus / `0`: OCR aktif dengan engine di atas. Perubahan env membutuhkan redeploy; rollback = set kembali `1` lalu
  redeploy (tidak ada migrasi, data tidak berubah).
- Di localhost default-nya `OCR_DINONAKTIFKAN=0` dengan program Tesseract lokal (`OCR_ENGINE=tesseract-cli`).

### Batas upload 4 MB

Body request Vercel Function dibatasi **4,5 MB**; request lebih besar ditolak platform (`FUNCTION_PAYLOAD_TOO_LARGE`)
sebelum sampai ke Django, sehingga aplikasi tidak bisa menampilkan pesan yang ramah. Karena itu set:

```
DOKUMEN_UKURAN_MAKS_MB=4
PDF_BERTANDA_TANGAN_UKURAN_MAKS_MB=4
```

Pesan validasi di UI membaca nilai ini (mis. "Ukuran file melebihi batas 4 MB"). Setiap upload membawa satu file.
PDF bertanda tangan hasil scan yang lebih besar harus dikompres dulu pada demo ini.

## 2. Variabel environment (Vercel → Settings → Environment Variables)

| Variabel | Wajib | Nilai / keterangan |
|---|---|---|
| `DJANGO_SECRET_KEY` | ya | string acak panjang (≥ 50 karakter), **sensitive** |
| `DATABASE_URL` | ya | URL Neon *pooled* (`postgresql://…-pooler…/db?sslmode=require`), **sensitive** |
| `DOKUMEN_STORAGE` | ya | `blob` |
| `BLOB_READ_WRITE_TOKEN` | ya | token store Blob private, **sensitive** |
| `OCR_DINONAKTIFKAN` | ya | `1` = OCR mati; `0`/dihapus = OCR aktif dengan `tesserocr` (lihat bagian OCR) |
| `DOKUMEN_UKURAN_MAKS_MB` | ya | `4` |
| `PDF_BERTANDA_TANGAN_UKURAN_MAKS_MB` | ya | `4` |
| `DJANGO_ALLOWED_HOSTS` | domain kustom saja | domain tambahan, dipisah koma. Host `*.vercel.app` deployment ditambahkan otomatis dari `VERCEL_URL` / `VERCEL_BRANCH_URL` / `VERCEL_PROJECT_PRODUCTION_URL` |
| `CSRF_TRUSTED_ORIGINS` | domain kustom saja | mis. `https://demo.contoh.example` (dengan skema) |
| `DJANGO_DEBUG` | tidak | jangan diset. Di Vercel DEBUG otomatis mati; pada `VERCEL_ENV=production` DEBUG dipaksa mati walau variabel ini `True` |
| `DJANGO_LOG_LEVEL` | tidak | default `INFO` |
| `DEMO_ADMIN_USERNAME` / `DEMO_ADMIN_PASSWORD` | tidak dipakai: `/admin/` tidak dipasang (404), `ensure_demo_admin` tidak diperlukan | **tidak perlu** disimpan di Vercel; tidak dibutuhkan untuk menjalankan aplikasi maupun `seed_demo` |

Pengaturan keamanan otomatis di Vercel: `SECURE_PROXY_SSL_HEADER` (`X-Forwarded-Proto`), `SESSION_COOKIE_SECURE`,
`CSRF_COOKIE_SECURE`, `SESSION_COOKIE_HTTPONLY`. Tidak ada `SECRET_KEY` bawaan di produksi: tanpa `DJANGO_SECRET_KEY`
aplikasi gagal start. `SECURE_SSL_REDIRECT` dan HSTS bersifat opsional (default mati; Vercel sudah mengalihkan HTTP→HTTPS),
sehingga `check --deploy` hanya melaporkan `security.W004` dan `security.W008`.

## 3. Konfigurasi proyek

- `vercel.json` minimal: region (`iad1`, sama dengan Neon us-east-1 dan store Blob), `maxDuration`, dan `includeFiles` agar `templates/**` (termasuk
  `templates/official/Formulir_Kredensial_PLKK_Rumah_Sakit.pdf`) dan `static/**` ikut bundle. Entrypoint Django
  (`config/wsgi.py`, `WSGI_APPLICATION`) terdeteksi otomatis; **tidak ada** `api/index.py`.
- `.python-version` = `3.12`. `requirements.txt` memuat `psycopg[binary]` dan `vercel` (SDK Blob, hanya diimpor bila
  `DOKUMEN_STORAGE=blob`).
- `.vercelignore` (lapisan pertahanan tambahan): `data/`, `storage/`, `*.xlsx/*.csv`, `*.sqlite3`, `.env*`, artefak lokal.
  Template PDF resmi dan kode **tidak** dikecualikan. Lapisan utama tetap `.gitignore` karena deploy lewat Git.
- Static: `STATIC_ROOT=staticfiles/` dan `collectstatic --noinput` berhasil di bawah settings produksi (diuji). Vercel
  menjalankannya otomatis; WhiteNoise tidak diperlukan.

## 4. Urutan provisioning (TAHAP BERIKUTNYA — belum dijalankan)

1. Buat project Neon (region sama dengan fungsi Vercel, mis. us-east-1 untuk `iad1`), catat URL **pooled** (runtime) dan **unpooled/direct** (migrate).
2. Buat store Blob **private**; ambil `BLOB_READ_WRITE_TOKEN`.
3. Buat project Vercel dari repositori ini; isi environment variable (bagian 2) untuk Production dan Preview.
4. **Migrasi dan data demo dijalankan dari mesin lokal, bukan saat build** (PowerShell; ganti nilai placeholder):

   ```powershell
   $env:DATABASE_URL        = "<URL UNPOOLED Neon>"        # hanya untuk langkah ini
   $env:DJANGO_SECRET_KEY   = "<nilai sama dengan produksi>"
   $env:DJANGO_DEBUG        = "False"
   $env:DOKUMEN_STORAGE     = "blob"
   $env:BLOB_READ_WRITE_TOKEN = "<token>"                  # seed_demo menulis PDF ke Blob
   $env:OCR_DINONAKTIFKAN   = "1"

   .\.venv\Scripts\python.exe manage.py migrate
   .\.venv\Scripts\python.exe manage.py seed_demo
   ```

   - Tidak ada akun admin yang perlu dibuat: aktor audit adalah user internal `system-demo` (tidak aktif, tanpa password
     yang dapat dipakai) yang dibuat otomatis saat pertama dibutuhkan. `/admin/` **tidak dipasang** (`/admin/` dan `/admin/login/` → 404), sehingga `ensure_demo_admin` tidak diperlukan.
   - `seed_demo`: idempotent; membuat wilayah **"DEMO (Data Fiktif)"** dan 5 faskes fiktif, lalu tiga kredensial:
     **A** (DEMO-001) belum lengkap · **B** (DEMO-002) siap export (belum ada export) · **C** (DEMO-003) selesai dengan
     arsip dua versi export dan PDF "bertanda tangan" **simulasi** (halaman bertuliskan *SIMULASI DEMO — BUKAN TANDA
     TANGAN ASLI*). Tidak membaca Excel, tidak butuh Tesseract.
5. Hapus variabel sementara dari shell (`Remove-Item Env:BLOB_READ_WRITE_TOKEN`, dst.), lalu deploy.

## 5. Checklist akseptansi online (setelah provisioning dan deploy)

- [ ] Membuka `/` langsung menampilkan Dashboard dengan CSS (tanpa halaman login, tanpa tombol Keluar); HTTP dialihkan ke HTTPS; cookie `csrftoken` berstatus Secure.
- [ ] Jendela incognito baru juga langsung masuk Dashboard; tidak ada error CSRF saat membuat/menyimpan data.
- [ ] Dashboard menampilkan tiga kredensial demo (A, B, C) dengan status benar; arsip C berisi v1 dan v2.
- [ ] Unduh PDF export v1/v2 dan PDF bertanda tangan simulasi berhasil tanpa login (di-stream aplikasi; tanpa URL/token Blob).
- [ ] Generate PDF baru untuk B berhasil (template resmi ditemukan di runtime; file muncul di store Blob, **private**).
- [ ] Upload PDF bertanda tangan ≤ 4 MB berhasil → status kredensial B menjadi selesai.
- [ ] Upload > 4 MB ditolak dengan pesan "melebihi batas 4 MB" (atau 413 platform bila > 4,5 MB).
- [ ] Upload dokumen scan/foto: dengan `OCR_DINONAKTIFKAN=1` ekstraksi GAGAL dengan pesan "OCR belum tersedia pada server";
      dengan OCR aktif teks terbaca (metode "OCR lokal", engine `tesseract 5.5.1 (ind+eng) via tesserocr 2.11.0`).
      PDF digital terbaca; input manual berfungsi.
- [ ] URL objek Blob tidak dapat dibuka langsung tanpa otorisasi; halaman tidak pernah menampilkan URL Blob.
- [ ] Log fungsi tidak memuat token, `DATABASE_URL`, password, atau isi dokumen.
- [ ] Halaman galat (mis. 404 acak) tidak menampilkan detail internal (DEBUG mati).

## 6. Rollback

- Aplikasi: Vercel → Deployments → promosikan deployment sebelumnya (atau *Instant Rollback*). Tidak ada migrasi baru
  pada rilis ini sehingga rollback kode tidak membutuhkan perubahan skema.
- Data demo: karena sintetis, cukup buat ulang database Neon (atau branch) lalu ulangi `migrate` dan
  `seed_demo`. Objek Blob yatim (mis. kegagalan di tengah seed) hanya berupa file tanpa baris dan aman dihapus.
- Kembali ke lokal kapan saja: tanpa `DATABASE_URL`/`DOKUMEN_STORAGE` aplikasi memakai SQLite + folder `storage/`.

## 7. Keterbatasan yang diketahui

- OCR hanya membaca teks; sistem tidak mengenali jenis dokumen dan tidak memverifikasi otomatis (konfirmasi admin).
  Dokumen panjang hasil scan dapat terbaca sebagian karena batas waktu fungsi (lihat bagian OCR).
- Batas upload 4 MB karena batas body Vercel Function (4,5 MB).
- SDK Python Blob memakai token statis dan membaca file penuh ke memori; cocok untuk file kecil pada demo.
- **F2 (SQLite lokal saja):** penulisan serempak dari beberapa proses/tab pada SQLite dapat memunculkan
  `database is locked`; ini sengaja tidak ditambal (`transaction_mode=IMMEDIATE` tidak diterapkan) karena
  deployment memakai PostgreSQL. Tidak berlaku pada Neon.
- Cold start Python/Django pada Vercel dapat membuat request pertama lebih lambat.
- Tes memakai klien Blob palsu dan PostgreSQL Docker sementara; interaksi dengan Neon dan Blob nyata baru bisa
  dibuktikan pada tahap provisioning.

## 8. Catatan dari acceptance preview (Tahap 9B/9C)

- **Framework preset wajib `django`**: project Vercel yang dibuat kosong lewat CLI berpreset "Other", sehingga pola
  `functions: config/wsgi.py` gagal ("doesn't match any Serverless Functions"). `vercel.json` kini memuat `"framework": "django"`;
  build lalu mendeteksi Django dan menjalankan `collectstatic` otomatis.
- **Region**: Neon (integrasi Marketplace) dibuat di us-east-1 dan store Blob di `iad1`, sehingga fungsi memakai `regions: ["iad1"]`.
- **Blob**: `vercel blob create-store <nama> --access private` membuat store private dan mengisi `BLOB_READ_WRITE_TOKEN` (token statis,
  bukan OIDC) pada semua environment. Variabel aplikasi (`DJANGO_SECRET_KEY`, `DOKUMEN_STORAGE=blob`, batas upload 4 MB,
  `OCR_DINONAKTIFKAN=1`) harus ditambahkan per environment; Production belum diisi pada tahap preview.
- **Deployment Protection**: preview dilindungi SSO Vercel. Akses skrip/UAT memakai protection bypass untuk automation
  (`vercel curl` atau header `x-vercel-protection-bypass`); jangan commit nilainya.
- **Upload > 4,5 MB** ditolak platform dengan HTTP 413 (halaman Vercel, bukan pesan aplikasi). Antara 4 dan 4,5 MB,
  aplikasi menampilkan pesan "melebihi batas 4 MB".
- **Setelah COMPLETED**, mengunggah dokumen legalitas juga dianggap perubahan data dan mengembalikan status ke `IN_PROGRESS`
  (aturan lifecycle yang sama dengan edit section lain).
- **Seed**: jalankan `seed_demo` dengan `DOKUMEN_STORAGE=blob` dan token Blob di shell lokal agar berkas seed berada di Blob;
  seed dengan filesystem lokal menghasilkan rujukan yang tidak dapat diunduh di Vercel.
- **Jaringan lokal** yang memblokir port 5432 (mis. sebagian Wi-Fi kantor) tidak dapat menjalankan `migrate`/`seed_demo` ke Neon.

---

## 9. Login Google khusus domain @bpjsketenagakerjaan.go.id (opsional)

Kode login sudah ada; **default mati** (`AUTH_WAJIB=False`, mode demo di atas). Tidak ada tabel baru (tanpa migrasi).

**Aturan:** hanya email terverifikasi Google dengan domain persis `AUTH_DOMAIN_DIIZINKAN` (default `bpjsketenagakerjaan.go.id`)
dan klaim Workspace `hd` yang sama. Domain tiruan, subdomain, dan Gmail biasa ditolak (403). Parameter `hd` pada tombol
hanya petunjuk tampilan; kepastian dicek di server.

**Setup (sekali, perlu akses Google Cloud Console; mode "Internal" membutuhkan admin Workspace BPJS TK):**
1. Google Cloud Console → APIs & Services → OAuth consent screen: pilih **Internal** (hanya organisasi) bila tersedia.
2. Credentials → Create OAuth client ID → **Web application**.
3. *Authorized redirect URIs*: `https://<domain-production>/akun/google/callback/` (persis, termasuk garis miring akhir).
   URL preview Vercel berubah-ubah sehingga tidak dapat dipakai login; uji lokal: `http://127.0.0.1:8000/akun/google/callback/`.
4. Vercel → Environment Variables (Production): `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` (rahasia), lalu
   `AUTH_WAJIB=True` **terakhir** (tanpa kedua nilai Google, aplikasi sengaja gagal start). Opsional `GOOGLE_OAUTH_REDIRECT_URI`
   bila ingin tetap. Redeploy.
5. Uji: buka `/` tanpa login → dialihkan ke `/akun/masuk/`; masuk dengan akun domain → Dashboard; akun Gmail → ditolak.

**Sesi:** login tidak disimpan. Cookie sesi hilang saat browser ditutup (membuka web lagi = login ulang) dan sesi berakhir
otomatis setelah `SESSION_MAKS_JAM` jam (default 8). Semua halaman diberi `Cache-Control: no-store` agar tombol Back setelah
Keluar tidak menampilkan data. Catatan: opsi Chrome "Lanjutkan dari tempat terakhir ditutup" dapat memulihkan cookie sesi.
Bila Google tidak terjangkau saat login, pengguna melihat pesan (HTTP 502), bukan error 500.

**Keterbatasan yang diketahui:** semua akun domain BPJS TK berhak penuh (belum ada peran/pembatasan per pengguna atau
per wilayah); belum ada pembatasan laju percobaan login. Bila Client Secret pernah dibagikan lewat chat/surel, buat yang
baru di Google Cloud (Credentials → Client → Reset secret) dan perbarui `.env`/Vercel.

**Rollback cepat:** ubah `AUTH_WAJIB=False` lalu redeploy (atau Vercel → Instant Rollback).

---

## 10. Master faskes 11 Kanwil di Production (SUDAH dijalankan, 2026-10-18)

> **Status: SELESAI.** `faskes.0004` diterapkan pada 2026-10-16; PR #18 di-merge ke `main` pada 2026-10-18 (merge commit `66fa28e`,
> deploy Production Vercel *success*); import master sungguhan dijalankan setelah deploy. Bagian di bawah dipertahankan sebagai
> runbook/riwayat urutan yang dipakai; **jangan mengulang `import_faskes --master-plkk` tanpa kebutuhan** (idempoten, tetapi tetap menulis ke Production).
>
> **Hasil audit pasca-import (hanya-baca):**
>
> | Item | Hasil |
> |---|---|
> | Kanwil (wilayah punya kantor) / Kantor Cabang | 11 / 125 |
> | Faskes ber-kantor (master aktif) / kode unik | 4.325 / 4.325 |
> | Total faskes / total wilayah | 4.401 / 12 (11 Kanwil + wilayah DEMO) |
> | Faskes tanpa kantor | 76 = 71 existing-only DKI JAKARTA + 5 faskes DEMO (dipertahankan, tidak tampil di dropdown) |
> | Kredensial / faskes dipakai / yatim | 8 / 7 / 0 |
> | Duplikat kode (exact dan normalized), konflik, kantor beda wilayah, kantor kembar | 0 |
>
> **Existing-only yang dipakai kredensial (keputusan: dipertahankan apa adanya; tidak dipindah, tidak digabung berdasarkan nama, tidak dihapus):**
> `PPK-492088` KLINIK MEDIKA (kredensial #13), `PPK-342023` KLINIK MILLENNIUM SEHAT (#14), `PPK-481889` KLINIK MITRA (#16).
>
> **Catatan pelaksanaan:**
> - Dry-run dan import dijalankan lewat URL **unpooled**; pemeriksaan baca-saja (`SELECT`) memakai host pooler.
> - Titik pemulihan Neon dibuat sebelum import: branch `pra-master-plkk-2026-10-18`. **Jangan dihapus** sebelum Anda memutuskan
>   audit sudah cukup; hapus sesuai kebijakan setelahnya.
> - Setelah deploy: `/`, `/kredensial/baru/`, halaman kredensial lama, dan `/faskes/api/*` menjawab 200; API menampilkan 17 kantor DKI JAKARTA
>   dan 270 faskes DKI, tanpa faskes legacy.
> - Belum diuji di Production (butuh menulis data): pembuatan kredensial baru lewat form, dan POST manual dengan kombinasi palsu.
>   Pengujian itu sebelumnya dilakukan di lingkungan lokal/UAT.
> - Perintah migrasi yang sebenarnya cukup: `manage.py migrate faskes 0004_kantor_cabang_kode_unik_nasional` (langkah 3 di bawah
>   menulis `migrate` tanpa argumen, yang menerapkan semua migrasi pending dari app mana pun).
> - Di PowerShell 5.1, sisipan `\"` pada `manage.py shell -c "..."` rusak; tulis skrip kecil lalu `exec(open('file.py').read())`,
>   dan hapus skripnya sesudahnya.

> ## ⚠️ URUTAN INI WAJIB (untuk perubahan skema serupa): MIGRASI DULU, BARU MERGE
>
> Merge PR ke `main` langsung men-deploy kode baru ke Production, sedangkan `migrate` tidak ikut berjalan saat deploy.
> Kode baru memakai kolom `faskes_faskes.kantor_id`; bila di-deploy pada skema lama, **halaman Buat Kredensial, semua halaman
> kredensial, dan API faskes menjawab 500** (diuji lokal: `no such column: faskes_faskes.kantor_id`). Sebaliknya, migrasi
> `faskes.0004` bersifat **aditif dan kompatibel mundur**: kode lama di atas skema baru berjalan normal (semua halaman 200 dan
> pembuatan kredensial lewat form lama berhasil; diuji lokal). Karena itu migrasi dijalankan **sebelum** merge.

File Excel master (`data/raw/PLKK_AKTIF_11_KANWIL.xlsx`) hanya dibaca di mesin lokal. **Jangan** diunggah ke GitHub, Vercel,
Blob, atau cloud mana pun. Migrasi dan import dijalankan dari mesin lokal ke Neon (URL *unpooled*), bukan saat build/deploy.

**Persiapan koneksi (dipakai di langkah 2, 3, 5, dan 9).** Buka terminal PowerShell **baru**, masuk ke folder proyek dengan
venv aktif, lalu isi variabel sementara (nilai sama seperti bagian 4 langkah 4; `migrate` dan import tidak menyentuh Blob,
jadi `BLOB_READ_WRITE_TOKEN` tidak diperlukan):

```powershell
$env:DATABASE_URL      = "<URL UNPOOLED Neon>"
$env:DJANGO_SECRET_KEY = "<nilai sama dengan produksi>"
$env:DJANGO_DEBUG      = "False"
$env:OCR_DINONAKTIFKAN = "1"
```

Setelah selesai, **tutup terminal itu** (atau hapus keempat variabel). Variabel yang tertinggal membuat `runserver` lokal
terhubung ke database Production, atau gagal dengan `DJANGO_SECRET_KEY wajib diisi`.

Perintah di langkah 3 dan 5 memerlukan kode PR #18, jadi jalankan dari cabang PR (sebelum merge):
`git fetch origin; git checkout feature/master-faskes-cascading`.

Disarankan membuat titik pemulihan di Neon (branch atau restore point) **sebelum langkah 3** dan **sebelum langkah 9**.

### Urutan

**1. Siapkan PR #18.** `git fetch origin; git checkout feature/master-faskes-cascading`. Pastikan `git status` bersih dan
`manage.py makemigrations --check` melaporkan *No changes detected*.

**2. Precheck Production, HANYA-BACA (hanya `SELECT`).** Jalankan lewat Neon SQL Editor atau `psql` ke URL unpooled; jangan
menjalankan `migrate`/`import_faskes` pada langkah ini. Catat semua hasilnya sebagai pembanding.

```sql
-- (a) Duplikat kode_faskes: WAJIB 0 baris. Bila ada, BERHENTI: unique nasional akan gagal. Laporkan, jangan hapus data.
SELECT kode_faskes, count(*) FROM faskes_faskes GROUP BY 1 HAVING count(*) > 1;

-- (b) Duplikat kode yang hanya beda huruf besar/kecil atau spasi (informasi; tidak diblok oleh constraint):
SELECT lower(btrim(kode_faskes)), count(*) FROM faskes_faskes GROUP BY 1 HAVING count(*) > 1;

-- (c) Status migrasi: faskes sampai 0003 (0004 BELUM ada), documents sampai 0006, sdm sampai 0003.
SELECT app, name FROM django_migrations WHERE app IN ('faskes', 'documents', 'sdm') ORDER BY id;

-- (d) Jumlah awal (pembanding setelah langkah 3 dan 10):
SELECT (SELECT count(*) FROM faskes_wilayah)      AS wilayah,
       (SELECT count(*) FROM faskes_faskes)       AS faskes,
       (SELECT count(*) FROM kredensial_kredensial) AS kredensial;

-- (e) Faskes yang dipakai kredensial (calon "existing-only dipakai kredensial" bila tidak ada di master baru):
SELECT f.kode_faskes, f.nama_faskes, count(*) AS kredensial
FROM faskes_faskes f JOIN kredensial_kredensial k ON k.faskes_id = f.id GROUP BY 1, 2 ORDER BY 1;
```

Bila migrasi `documents.0006` atau `sdm.0003` belum tercatat di (c), jalankan `migrate` pada langkah 3 tetap benar, tetapi catat
bahwa kode Production saat ini mungkin belum memakainya.

**3. Jalankan migrasi Production lebih dulu** (dari cabang PR, dengan variabel koneksi di atas):

```powershell
.\.venv\Scripts\python.exe manage.py showmigrations faskes documents sdm
.\.venv\Scripts\python.exe manage.py migrate
```

Yang harus terjadi: hanya `faskes.0004_kantor_cabang_kode_unik_nasional` (dan migrasi lain yang memang pending) yang diterapkan,
tanpa error. Migrasi bersifat atomic di PostgreSQL: bila gagal (mis. duplikat kode dari langkah 2a), tidak ada perubahan
setengah jadi. Jangan mengubah file migrasi untuk mengatasi kegagalan; laporkan dulu.

**4. Verifikasi skema/migrasi Production.**

```powershell
.\.venv\Scripts\python.exe manage.py showmigrations faskes documents sdm   # semua [X], termasuk faskes 0004
```

```sql
SELECT indexname FROM pg_indexes
WHERE indexname IN ('faskes_kode_unik_nasional', 'faskes_kantor_wilayah_nama_unik', 'faskes_wilayah_kode_unik');
-- Harus: faskes_kode_unik_nasional dan faskes_kantor_wilayah_nama_unik ADA; faskes_wilayah_kode_unik TIDAK ada.
-- (pg_indexes dipakai karena unique berbasis ekspresi Lower(...) dibuat sebagai unique index, bukan di pg_constraint.)
SELECT count(*) FROM faskes_kantorcabang;                                   -- 0 (master belum diimport)
SELECT count(*) FROM faskes_faskes WHERE kantor_id IS NOT NULL;             -- 0
-- Ulangi (d) dari langkah 2: jumlah wilayah, faskes, dan kredensial HARUS sama dengan sebelum migrasi.
```

Lalu buka Production (masih kode lama): Dashboard dan satu halaman kredensial lama harus tetap terbuka (200). Bila tidak,
berhenti dan jangan lanjut ke import/merge.

**5. Dry-run import master** (dari cabang PR; database dibatalkan setelah dihitung):

```powershell
.\.venv\Scripts\python.exe manage.py import_faskes "data/raw/PLKK_AKTIF_11_KANWIL.xlsx" --master-plkk --dry-run
```

Catatan: dry-run tetap membuka transaksi ke database lalu membatalkannya (rollback); tidak ada data tersimpan. Di PostgreSQL
nilai sequence ID yang terpakai tidak dikembalikan, jadi import sungguhan nanti akan punya celah nomor ID (tidak berbahaya).

**6. Review hasil dry-run (gerbang keputusan).** Lanjut hanya bila semuanya sesuai:

| Pemeriksaan | Harus |
|---|---|
| Kanwil / Kantor Cabang / Faskes (di file) | 11 / 125 / 4.325 |
| Conflicts (kode sama, wilayah berbeda) | 0 |
| Skipped (baris kosong/tidak valid/duplikat) | 0 |
| `Matched` + `New only` | 4.325 (Matched = faskes lama yang kodenya ada di master; New only = baru) |
| Pesan "nama berbeda dengan file" / perlu `--perbarui-nama` | tidak muncul. Bila muncul: BERHENTI, jangan pakai `--perbarui-nama` tanpa keputusan |
| Error "kode muncul dengan wilayah/kantor berbeda" | tidak muncul |

Baca juga bagian **Existing only (hanya di DB)**: faskes lama yang tidak ada di master baru. Record-nya **dipertahankan** (tidak
dihapus, tanpa kantor, tidak muncul di dropdown); yang **dipakai kredensial** ditandai "PERLU KEPUTUSAN" dan dicocokkan dengan
daftar 2(e). Daftar "nama sama tetapi kode berbeda" hanya informasi: kedua record tetap terpisah, tidak digabung. Bila hasil tidak
sesuai: berhenti di sini. Migrasi sudah aman (kompatibel mundur), jadi Production tetap berjalan dengan kode lama.

**7. Merge PR #18 ke `main`** (hanya bila langkah 6 sesuai). Merge memicu deploy Production otomatis; skema sudah siap (langkah 3).

**8. Tunggu deploy Vercel selesai, lalu verifikasi runtime.** Deployment Production berstatus *success*. Dashboard dan beberapa
halaman kredensial lama terbuka (200); `/faskes/api/kantor/?wilayah=<id>` menjawab 200. **Perilaku yang diharapkan sampai langkah 9:**
pilihan Kantor Cabang masih kosong (master belum diimport), sehingga pembuatan kredensial baru belum bisa; ini bukan galat.
Lanjutkan langkah 9 segera agar jendela ini singkat.

**9. Import master sungguhan ke Production** (kode sama dengan langkah 5, tanpa `--dry-run`):

```powershell
.\.venv\Scripts\python.exe manage.py import_faskes "data/raw/PLKK_AKTIF_11_KANWIL.xlsx" --master-plkk
```

Berjalan dalam satu transaksi dan idempoten: bila terhenti, tidak ada data setengah jadi dan aman diulang. Tidak ada penghapusan.

**10. Verifikasi pasca-import.**

```sql
SELECT count(*) FROM faskes_wilayah w
 WHERE EXISTS (SELECT 1 FROM faskes_kantorcabang c WHERE c.wilayah_id = w.id);   -- 11 Kanwil
SELECT count(*) FROM faskes_kantorcabang;                                       -- 125
SELECT count(*) FROM faskes_faskes WHERE kantor_id IS NOT NULL;                 -- 4325 master aktif
SELECT count(DISTINCT kode_faskes) FROM faskes_faskes WHERE kantor_id IS NOT NULL;  -- 4325 kode unik
SELECT kode_faskes, count(*) FROM faskes_faskes GROUP BY 1 HAVING count(*) > 1; -- 0 baris (tanpa duplikat)
SELECT count(*) FROM faskes_faskes f JOIN faskes_kantorcabang c ON c.id = f.kantor_id
 WHERE c.wilayah_id <> f.wilayah_id;                                            -- 0 (tanpa konflik wilayah/kantor)
SELECT count(*) FROM faskes_faskes WHERE kantor_id IS NULL;                     -- legacy existing-only tetap ada
SELECT count(*) FROM kredensial_kredensial k JOIN faskes_faskes f ON f.id = k.faskes_id;  -- = jumlah kredensial (langkah 2d)
```

Catatan angka: jumlah `faskes_faskes` sesudah import = jumlah sebelum + *Created* pada dry-run. Hasil `kantor_id IS NULL` = *Existing only*
pada dry-run, **ditambah** faskes dari wilayah "DEMO (Data Fiktif)" bila `seed_demo` pernah dijalankan di Production (wilayah itu
bukan bagian dari 11 Kanwil dan tidak ikut dilaporkan sebagai existing-only). Jumlah total `faskes_wilayah` bisa 12 karena wilayah demo; yang
dihitung sebagai Kanwil adalah wilayah yang punya kantor cabang. **Jangan menjalankan `seed_demo` ulang** setelah import tanpa
menyadari bahwa ia membuat Kantor Cabang demo (wilayah demo lalu ikut tampil di dropdown dan angka menjadi 12 Kanwil / 126 kantor).

Verifikasi di aplikasi (Production):
- **Idempoten:** ulangi dry-run (langkah 5): *Created 0, Updated 0, Unchanged 4325*.
- **Legacy tidak muncul:** faskes existing-only (mis. yang dipakai kredensial lama) tidak ada di pilihan faskes mana pun.
- **Kredensial lama tetap bisa dibuka:** Detail, Identitas, dan Review untuk kredensial lama (termasuk yang faskesnya existing-only);
  nama dan kode faskes tetap benar.
- **Cascading berfungsi:** Wilayah → Kantor Cabang → Nama Faskes → Kode otomatis (mis. DKI JAKARTA → JAKARTA CEGER → RSUD PASAR REBO →
  `FJ09190104693`); mengganti wilayah/kantor mereset tingkat di bawahnya.
- **Validasi server:** POST manual dengan kombinasi wilayah/kantor/faskes/kode palsu ditolak (tidak ada kredensial baru terbentuk).
- Tidak ada error 500 pada Dashboard, halaman kredensial, dan `/faskes/api/*`.

### Bila ada masalah

| Kondisi | Tindakan |
|---|---|
| Langkah 2a menemukan duplikat kode | Berhenti. Jangan `migrate`. Laporkan daftar duplikatnya untuk keputusan. |
| `migrate` gagal (langkah 3) | Atomic, tidak ada yang berubah. Jangan edit migrasi; laporkan pesan galat. |
| Dry-run tidak sesuai tabel langkah 6 | Berhenti; jangan merge. Production tetap aman dengan kode lama di atas skema baru. |
| Galat setelah merge (langkah 8) | Vercel **Instant Rollback** ke deployment sebelumnya: kode lama kompatibel dengan skema baru. |
| Import sungguhan terhenti (langkah 9) | Satu transaksi: tidak ada data setengah jadi. Perbaiki penyebab lalu ulangi (idempoten). |
| Perlu membatalkan hasil import | Import tidak punya perintah balik. Pulihkan dari titik pemulihan Neon yang dibuat sebelum langkah 9. |

## 11. Export PDF berlampiran & Hapus Draft dengan PIN (PR #23)

**Export PDF berlampiran (aktif otomatis setelah deploy).** Satu file = formulir resmi (tidak berubah) + halaman
Daftar Lampiran + seluruh dokumen asli current kredensial itu (PDF digabung, JPG/PNG dijadikan halaman PDF), urut:
Izin Operasional, Daftar Dokter/Rekap SIP, SIP, lainnya. Dokumen versi lama (sudah diganti) tidak dilampirkan, tetapi
jumlahnya disebut. Satu lampiran gagal dibaca/rusak/berubah atau total melebihi `EXPORT_PDF_UKURAN_MAKS_MB`
(default 4 MB di Vercel: respons unduhan Function maks 4,5 MB) -> export DITOLAK dengan pesan jelas, tidak ada versi
baru. Export versi lama tidak berubah. `ExportPDF.jumlah_halaman` tetap = halaman formulir (pembanding scan bertanda
tangan); total halaman file & rincian lampiran ada di `snapshot["lampiran"]`. Tanpa migration.

**Hapus Draft dengan PIN (TIDAK aktif sampai langkah di bawah dijalankan pemilik aplikasi).** Pada mode tanpa login
(`AUTH_WAJIB=False`), setiap penghapusan wajib PIN 10 digit; rate limit 5 percobaan/klien dan 20 percobaan/semua klien
per 15 menit, disimpan di tabel `kredensial_percobaanpinhapus` (migration `kredensial.0004`). Tanpa tabel itu,
penghapusan ditolak (gagal tertutup, HTTP 503).

1. **Migrasi Production** (aditif: hanya membuat satu tabel baru) dari mesin lokal ke URL Neon *unpooled*, seperti
   bagian 10 langkah 3: `python manage.py migrate kredensial 0004`. Verifikasi: `python manage.py showmigrations kredensial`.
2. **Vercel -> Settings -> Environment Variables (Production)**, tandai **Sensitive**:
   - `HAPUS_DRAFT_SECRET` = PIN 10 digit pilihan pemilik aplikasi (ketik langsung di dashboard; jangan lewat chat,
     shell, atau file yang di-commit);
   - `HAPUS_KREDENSIAL_AKTIF` = `True`.
3. **Redeploy** Production (environment variable baru hanya terbaca oleh deployment baru).
4. Verifikasi tanpa menghapus data nyata: dashboard menampilkan tombol "Hapus Draft" pada draft yang memenuhi syarat;
   halaman konfirmasi menampilkan kolom PIN. Uji PIN hanya pada draft DEMO/fiktif yang memang boleh dihapus.

Mematikan kembali: hapus/ubah `HAPUS_KREDENSIAL_AKTIF` menjadi `False` lalu redeploy (saklar darurat). PIN yang tidak
tepat 10 digit atau kosong = fitur mati dan tercatat sebagai ERROR konfigurasi di log (nilainya tidak pernah dicatat).

## 12. Runbook migration 0005: klasifikasi jenis faskes (Phase 2A)

Runbook ini adalah prosedur untuk pelaksanaan setelah persetujuan; bukan catatan bahwa migrasi atau deployment
sudah dijalankan. Bagian ini berlaku khusus untuk `apps/faskes/migrations/0005_jenis_faskes_log_klasifikasi.py`.

### A. Pre-deployment

- Verifikasi branch `feat/klasifikasi-jenis-faskes`, commit yang disetujui, dan baseline `6c205f0`.
  Periksa working tree serta migration state target: dependensi `faskes.0004_kantor_cabang_kode_unik_nasional`
  dan custom user harus tersedia. Review rencana migrasi agar tidak menerapkan migration lain tanpa persetujuan.
- Pastikan identitas database Production benar (project, branch database, host, dan nama database), menggunakan
  prosedur koneksi yang disetujui tanpa mencetak kredensial. Jangan memakai Preview untuk migrasi apabila Preview
  dan Production berbagi database.
- Siapkan backup atau recovery point yang sudah diverifikasi. Catat identitas titik pemulihan, cakupan data,
  serta prosedur restore yang telah diverifikasi sebelum migrasi. Keberadaan backup untuk 0005 belum dibuktikan
  dalam dokumen ini; recovery point pada runbook lama bukan bukti backup yang sesuai untuk perubahan ini.
- Pastikan rencana pemulihan dan penanggung jawab tersedia sebelum menjalankan migrasi.

Migration 0005 menambah `Faskes.jenis_faskes` (default aplikasi dan `db_default` = `BELUM_DIVERIFIKASI`, index,
CHECK constraint), permission klasifikasi, serta tabel `LogKlasifikasiFaskes` dengan constraint dan FK PROTECT
ke faskes/petugas. Tidak ada data migration yang menebak jenis dari scope, nama, atau kode. Scope lama dan
kredensial tidak diubah. Default pada database memungkinkan kode lama melakukan INSERT tanpa kolom baru.

### B. Deployment sequence (setelah disetujui)

1. Review PR, commit, dan migration 0005 beserta rencana migrasinya.
2. Pastikan backup/recovery point serta rencana pemulihan terverifikasi dan tersedia.
3. Jalankan migration `faskes.0005_jenis_faskes_log_klasifikasi` melalui prosedur yang sudah disetujui,
   dari kode yang telah direview, sebelum merge/deploy kode baru. Targetkan migrasi ini; periksa dependensi
   pending sebelum eksekusi. Migrasi tidak dijalankan otomatis melalui build atau Preview.
4. Verifikasi migration tercatat berhasil pada `django_migrations`/`showmigrations`, kolom, default database,
   tabel audit, index, dan constraint tersedia. Bandingkan jumlah faskes/kredensial serta scope dengan catatan
   sebelum migrasi; faskes existing harus berjenis `BELUM_DIVERIFIKASI`.
5. Verifikasi kode Production lama tetap kompatibel dengan schema baru melalui pemeriksaan baca-saja pada
   Dashboard, halaman kredensial historis, dan API faskes. Kompatibilitas INSERT kode lama telah dilaporkan
   diuji pada lingkungan pengujian sebelumnya; jangan membuat data Production untuk membuktikannya.
   Jika verifikasi gagal, hentikan proses sebelum merge/deploy dan ikuti rencana pemulihan.
6. Baru lakukan merge/deploy kode baru setelah hasil verifikasi diterima dan ada persetujuan.
7. Jalankan smoke test non-destructive: buka Dashboard, halaman kredensial historis, halaman Buat Kredensial,
   dan API dropdown; pastikan tidak ada error 500 tanpa membuat/mengubah/menghapus data atau mengunggah dokumen.
8. Pastikan `KLASIFIKASI_FASKES_AKTIF=False` tetap berlaku pada konfigurasi Production dan perilaku runtime:
   alur legacy dipakai dan halaman klasifikasi tidak tersedia (404). Sejak kode bagian 13, halaman klasifikasi
   dikendalikan saklar terpisah `KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF` (juga harus tetap mati/kosong).

### C. Feature flag

`KLASIFIKASI_FASKES_AKTIF=False` harus tetap OFF di Production. Jangan mengaktifkannya sebelum semua syarat berikut
terpenuhi: autentikasi wajib (`AUTH_WAJIB=True`) tersedia, petugas berwenang memiliki permission
`faskes.klasifikasi_jenis_faskes`, formulir Klinik/Puskesmas selesai, pengujian E2E selesai, dan ada persetujuan
eksplisit pemilik project. Runbook ini tidak memberikan persetujuan aktivasi.

### D. Rollback warning

Rollback kode berbeda dengan rollback schema database. Kode lama dapat berjalan pada schema baru; rollback kode
tidak memerlukan reverse migration 0005. Reverse 0005 bersifat destructive: menghapus kolom `jenis_faskes`,
constraint/index terkait, dan tabel `LogKlasifikasiFaskes`, sehingga data klasifikasi serta audit hilang.
Setelah klasifikasi dipakai, reverse tersebut dapat menghilangkan seluruh riwayat audit klasifikasi.
Jangan melakukan rollback migration ini sembarangan di Production. Untuk pemulihan, gunakan forward fix atau
proses restore yang telah direncanakan dan diverifikasi, sesuai persetujuan dan titik pemulihan yang tersedia.

### E. Known limitations

- Audit log append-only melalui jalur aplikasi yang dijaga (model/queryset dan admin), bukan immutable terhadap
  SQL langsung; tidak ada jaminan immutable pada tingkat database.
- Perubahan `Faskes.jenis_faskes` melalui ORM/shell atau operasi database tertentu masih dapat melewati service
  `klasifikasikan` dan tidak menghasilkan audit log.
- Flag ON ketika `AUTH_WAJIB=False` dapat mengunci seluruh pembuatan kredensial baru: faskes yang belum
  diverifikasi ditolak, sementara klasifikasi tidak diizinkan tanpa autentikasi wajib.
- Faskes existing dimulai sebagai `BELUM_DIVERIFIKASI`; scope lama tidak dikonversi menjadi klasifikasi definitif.
- Menurut laporan pengujian sebelumnya, full PostgreSQL suite masih memiliki 37 error test harness lama,
  identik dengan baseline. Ini bukan hasil pengujian ulang dalam cleanup dokumentasi ini.

## 13. Pengelolaan klasifikasi bertahap, izin petugas, dan login wajib (saklar klasifikasi AKTIF; login wajib BELUM)

Status Production per 2026-11-03 (dibaca dari env project): `KLASIFIKASI_FASKES_AKTIF`, `FORMULIR_PRATAMA_AKTIF`, dan
`ROUTING_NAMA_FASKES_AKTIF` = True. Login wajib (`AUTH_WAJIB`) TIDAK aktif: situs masih tanpa login. Teks di bawah menjelaskan
kode dan langkah aktivasi; setiap langkah baru memerlukan persetujuan terpisah pemilik project.

### A. Saklar

| Saklar | Default | Fungsi |
|---|---|---|
| `KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF` | mati | Halaman `/faskes/klasifikasi/` (daftar) dan `/faskes/<id>/klasifikasi/` untuk petugas berizin. Efektif hanya bila `AUTH_WAJIB=True`; bila tidak, 404 + system check `faskes.W001`. Tidak mengubah routing. |
| `KLASIFIKASI_FASKES_AKTIF` | mati | Routing formulir berdasarkan jenis terverifikasi. Tidak membuka halaman klasifikasi. |
| `FORMULIR_PRATAMA_AKTIF` | mati | Formulir Pratama; hanya bersama routing. |

Kombinasi yang dimaksud untuk masa transisi: **pengelolaan hidup, routing mati**. Alur Buat Kredensial lama tetap
berjalan untuk faskes yang belum diklasifikasikan; faskes yang ditetapkan non-RS langsung keluar dari alur RS (scope
diselaraskan); faskes RS yang ditetapkan RS tetap memakai formulir RS.

### B. Login wajib (`AUTH_WAJIB=True`) — prasyarat

- Konfigurasi tidak lengkap gagal TERTUTUP: `AUTH_WAJIB=True` tanpa `GOOGLE_OAUTH_CLIENT_ID`,
  `GOOGLE_OAUTH_CLIENT_SECRET`, atau `AUTH_DOMAIN_DIIZINKAN` membuat aplikasi menolak start (`ImproperlyConfigured`),
  bukan berjalan tanpa autentikasi. Artinya kesalahan env = seluruh situs tidak tersedia sampai env diperbaiki atau
  Instant Rollback; isi kedua nilai Google **lebih dulu**, `AUTH_WAJIB=True` **terakhir** (bagian 9).
- Saklar pengelolaan hidup dengan `AUTH_WAJIB=False` tidak membuka apa pun (404).
- Dampak ke seluruh aplikasi: semua halaman (termasuk unduhan) hanya untuk akun Google domain yang diizinkan; aktor audit
  menjadi pengguna login, bukan `system-demo`; semua akun domain berhak penuh atas alur kredensial (belum ada peran).
- **Hapus Draft berubah dari PIN ke izin**: dengan `AUTH_WAJIB=True`, `HAPUS_DRAFT_SECRET` tidak dipakai lagi. Tombol dan
  halaman hapus hanya untuk pengguna dengan izin `kredensial.delete_kredensial` (default: tidak ada; superuser lolos `has_perm`), sehingga setelah
  login diaktifkan, Hapus Draft praktis MATI sampai izin itu diberikan. Izin klasifikasi tidak memberi hak hapus.
  Kredensial Pratama tidak dapat dihapus di mode mana pun. Belum ada command untuk memberi izin hapus; pemberiannya
  memerlukan keputusan dan mekanisme terpisah.

### C. Pemberian izin klasifikasi (`manage.py kelola_izin_klasifikasi`)

`/admin` tidak dipasang; izin `faskes.klasifikasi_jenis_faskes` diberikan per akun lewat command ini (default dry-run):

```powershell
python manage.py kelola_izin_klasifikasi daftar
python manage.py kelola_izin_klasifikasi beri --email nama@bpjsketenagakerjaan.go.id --alasan "..." --persetujuan "<ref>" --operator "<nama>"
# Menulis hanya setelah dry-run diperiksa dan disetujui:
python manage.py kelola_izin_klasifikasi beri ... --terapkan --konfirmasi-database <nama database yang dicetak>
python manage.py kelola_izin_klasifikasi cabut --email ... --alasan "..." --persetujuan "<ref>" --operator "<nama>" [--terapkan ...]
```

- Tidak membuat akun; email bukan bukti. Akun harus sudah dibuat oleh Login Google aplikasi (email terverifikasi,
  domain persis, klaim `hd`): username = email domain yang diizinkan, tanpa password lokal, aktif, pernah login.
  Akun admin demo berpassword dan aktor `system-demo` ditolak. Superuser tidak otomatis berwenang.
- Satu akun per perintah; tidak ada pemberian massal. Alasan, referensi persetujuan, dan operator wajib dan tercatat
  append-only di `LogIzinKlasifikasi` bersama snapshot username/email petugas. Pencabutan selalu boleh dan dicatat.
- Hanya vendor + nama database yang dicetak; host/kredensial tidak pernah dicetak.
- Terhadap Production: perubahan izin = perubahan Production. Wajib persetujuan terpisah dan prosedur koneksi yang
  disetujui (runner terkontrol, bukan `manage.py` biasa dengan `.env` developer). Migrasi `faskes.0006` harus sudah ada.

### D. Urutan aktivasi yang direncanakan (masing-masing persetujuan terpisah)

1. Migrasi `faskes.0005`, lalu `faskes.0006` + migrasi PR25, dengan prosedur rilis terkontrol; semua saklar mati.
2. Rilis login: env Google → `AUTH_WAJIB=True` → redeploy → uji masuk/tolak. Putuskan kebijakan Hapus Draft.
3. Petugas yang disetujui login sekali; operator memberi izin lewat command (dry-run → terapkan).
4. `KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=True` → petugas mengklasifikasikan bertahap berdasarkan dokumen resmi.
   Pantau dengan `laporan_klasifikasi_faskes` dan halaman daftar.
5. Setelah faskes RS yang aktif dikredensial sudah berjenis RS: `KLASIFIKASI_FASKES_AKTIF=True`, lalu setelah E2E
   `FORMULIR_PRATAMA_AKTIF=True`.

Mundur: matikan saklar terbaru (bukan rollback kode bila sudah ada record Pratama; bukan reverse migration).

### E. Routing dari nama faskes (`ROUTING_NAMA_FASKES_AKTIF`, default mati; AKTIF di Production)

Keputusan formulir saat "Buat Draft Kredensial" untuk faskes yang jenisnya BELUM diverifikasi, tanpa mengubah UI maupun
master. Hanya berlaku bila `KLASIFIKASI_FASKES_AKTIF` hidup; Pratama butuh `FORMULIR_PRATAMA_AKTIF`. Aturan lengkap: ARSITEKTUR
10a. Bukan klasifikasi resmi: `jenis_faskes` tidak ditulis; dasar tercatat di `Kredensial.dasar_formulir`.

- Sebelum menyalakan apa pun: jalankan `manage.py laporan_routing_nama --daftar` (read-only) terhadap database yang sudah
  dimigrasi, tinjau kasus ambigu, konflik dengan klasifikasi resmi, dan nama bertanda kata kunci jenis lain yang jatuh
  ke default RS (mis. "Klinik Utama", "Balai Pengobatan", dan "Praktik Dokter Bersama" dirutekan Pratama menurut aturan;
  "Praktik Dokter" tanpa "Bersama" dan "Poliklinik" tidak dikenali dan jatuh ke RS).
- Migrasi tambahan: `kredensial.0006_dasar_formulir` (kolom `dasar_formulir` db_default `""` + 2 CHECK). Kode lama tetap
  kompatibel (default di database).
- Konsekuensi yang harus diterima pemilik: nama tanpa penanda jenis lain masuk RS; kesalahan routing dari nama hanya
  dapat dikoreksi dengan klasifikasi resmi (yang mengunci Pratama yang bertentangan) atau draft baru.

## 14. PDF Formulir Pratama dan prosedur rilis (SUDAH dijalankan: Pratama aktif di Production sejak 2026-10-25)

Bagian ini menjelaskan kode dan prosedur rilis yang dipakai; rilis Pratama sudah terjadi pada 2026-10-25.

### A. PDF hasil Pratama

- Endpoint `GET /kredensial/<id>/pratama/pdf/` (nama URL `pratama:pdf`), tombol "Unduh / lihat PDF" pada halaman hasil
  hanya untuk isian LENGKAP. Isian belum lengkap -> dialihkan ke halaman hasil dengan pesan; tidak ada PDF tanpa nilai
  akhir. Mengikuti kebijakan akses aplikasi (login bila `AUTH_WAJIB=True`), kepemilikan dari ID di URL (kredensial RS -> 404).
- Dibangun ulang dari data tersimpan setiap kali diminta (`apps/pratama/pdf.py`, reportlab + font Vera yang ikut paket
  `reportlab`): tanpa tabel/berkas baru, tanpa migrasi, tanpa Blob, tanpa file Excel. Skor dihitung ulang di server oleh
  `scoring.hitung`. Isian pengesahan yang kosong tetap kosong; tidak ada tanda tangan atau pejabat yang dikarang.
- Baca-saja: tidak mengubah isian maupun status kredensial. Tidak ada riwayat versi PDF atau upload PDF bertanda tangan
  untuk Pratama (hanya RS yang memilikinya).
- Karakter di luar font (mis. aksara non-Latin) dicetak sebagai `?`.
- Ukuran PDF sekitar 50 KB (batas body respons Vercel 4,5 MB tidak relevan).

### B. Prosedur rilis terkontrol (urutan WAJIB)

Runner migrasi terpisah dari runner PR24 (`pr25-release-runner-*`, di luar repo; berisi `rilis_runner.py`, `policy.json`,
`RUNBOOK.md`, tes). Urutan: (1) migrasi database, (2) merge/deploy kode, (3) saklar. Kode lama kompatibel dengan skema
baru (kolom baru punya default di database; terbukti terhadap PostgreSQL 18.6), sebaliknya kode baru TIDAK boleh berjalan
pada skema lama, karena itu migrasi selalu lebih dulu.

Migrasi yang diterapkan (urut graf): `faskes.0005`, `faskes.0006`, `kredensial.0005`, `kredensial.0006`, `pratama.0001`.
PDF tidak menambah migrasi. Mundur: jangan membalik migrasi; matikan saklar. Rollback kode ke pra-PR25 hanya aman selama
belum ada record Pratama.

## 15. Faskes baru / tidak ada di daftar (`FASKES_BARU_AKTIF`, default mati; AKTIF di Production sejak 2026-10-27)

Rancangan lengkap: ARSITEKTUR 10b. Kode dapat di-deploy dengan saklar mati: perilaku Production tidak berubah (opsi
"+ Faskes Baru" tidak tampil; POST `faskes=baru` ditolak sebagai pilihan tidak valid).

### A. Migrasi (urutan WAJIB: migrasi → deploy kode → saklar)

- `faskes.0007_faskes_sumber_faskes_baru`: kolom `sumber` (db_default `MASTER`, ber-index) + 3 CHECK + 1 UNIQUE parsial.
- `kredensial.0007_dasar_faskes_baru`: pilihan `dasar_formulir` `FASKES_BARU`; CHECK `kredensial_dasar_valid` dan
  `kredensial_pratama_jenis_valid` diganti (diperlonggar HANYA untuk dasar `FASKES_BARU`) + CHECK baru
  `kredensial_faskes_baru_jenis_valid`. Satu transaksi PostgreSQL per migrasi.
- Pemeriksaan read-only SEBELUM migrasi (harus 0, bila tidak migrasi `faskes.0007` gagal dan di-rollback utuh):
  `SELECT count(*) FROM faskes_faskes WHERE upper(kode_faskes) LIKE 'BARU-%';`
- Kode lama (Production saat ini) kompatibel dengan skema baru: kolom baru punya default di database dan constraint
  kredensial hanya diperlonggar untuk nilai yang tidak pernah ditulis kode lama. Kode baru TIDAK boleh berjalan pada skema
  lama (kolom `sumber` belum ada).
- Data lama tidak diubah: semua faskes menjadi `sumber=MASTER` lewat default kolom; tidak ada backfill kredensial.

### B. Saklar dan akses publik

- `FASKES_BARU_AKTIF=True` (env Production) + redeploy. Formulir Pratama untuk faskes baru memakai saklar Pratama yang
  sudah hidup (`KLASIFIKASI_FASKES_AKTIF` + `FORMULIR_PRATAMA_AKTIF`); tanpa keduanya hanya Formulir RS yang dapat dipilih.
- Dampak tanpa login (`AUTH_WAJIB=False`): siapa pun yang membuka situs dapat membuat entri faskes baru dengan nama bebas
  dan draft kredensialnya (aktor audit `system-demo`, tanpa identitas pembuat). Entri tidak masuk dropdown/master dan
  ditandai belum diverifikasi, tetapi namanya tampil di dashboard publik dan tersimpan di database Production.
  Tidak ada batas laju/CAPTCHA; spam atau nama tidak pantas hanya dapat dibersihkan manual (Hapus Draft PIN untuk RS;
  draft Pratama tidak dapat dihapus lewat aplikasi). Aktifkan hanya bila risiko ini diterima, atau setelah login tersedia.

### C. Mundur

- Utama: matikan `FASKES_BARU_AKTIF` (redeploy). Draft faskes baru yang sudah ada tetap dapat dibuka/diisi/di-export;
  entri tetap tersembunyi dari dropdown master.
- Rollback KODE ke versi sebelum fitur ini hanya aman selama belum ada entri `sumber=FASKES_BARU`: kode lama tidak
  mengenal kolom `sumber`, sehingga entri faskes baru akan muncul di dropdown sebagai faskes biasa (dan dapat dirutekan
  dari nama). Jangan membalik migrasi setelah ada entri faskes baru (membalik `faskes.0007` membuang penanda sumbernya).

### D. Kode faskes diisi pengguna (`faskes.0008_kode_faskes_baru_manual`)

- Satu migrasi: CHECK `faskes_kode_sementara_hanya_faskes_baru` diganti `faskes_master_bukan_kode_sementara` (kode master
  tetap tidak boleh berawalan `BARU-`; kode faskes baru bebas sesuai validasi aplikasi). Data lama tetap sah, tidak ada
  baris yang diubah, termasuk entri faskes baru lama berkode `BARU-`.
- Urutan tetap: migrasi → deploy kode. Kode versi sebelumnya (`d939598`) kompatibel dengan skema ini (tetap membuat kode
  `BARU-`, yang sah); kode baru TIDAK boleh berjalan sebelum migrasi (CHECK lama menolak kode manual -> pesan validasi).
- Rollback kode ke `d939598` aman terhadap data (entri berkode manual tetap terbaca; labelnya tertulis "kode sementara").
- Jangan membalik `faskes.0008` setelah ada entri berkode manual: CHECK lama menolaknya sehingga pembalikan gagal dan
  dibatalkan utuh (terbukti di PostgreSQL 18.6 scratch). Mundur cukup dengan rollback kode atau mematikan saklar.
