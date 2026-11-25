# SECURITY AUDIT — Kredensialing PLKK

| | |
|---|---|
| Tanggal audit | 25 November 2026 |
| Versi yang diaudit | `main` 393c6bf |
| Branch perbaikan | `security-hardening` (dari 393c6bf) |
| Acuan | OWASP ASVS 5.0 Level 2, OWASP Top 10:2025, Django Security Best Practices, kontrol tambahan admin & data sensitif |
| Status Production | Mode pemeliharaan **ON** (tidak diubah). Tidak ada merge, deploy, perubahan DNS/VPS/billing, atau perubahan kredensial |
| Pelaksana | Audit awal Claude Code, dilanjutkan oleh OpenCode. Hasil wajib ditinjau tim IT Security BPJS Ketenagakerjaan. |

> **Bukan pernyataan aman.** Lulusnya seluruh test otomatis dan koleksi Newman **tidak** berarti aplikasi bebas kerentanan.
> Audit ini tidak menerima laporan teknis dari tim IT Security yang berhasil membobol; vektor yang mereka pakai **belum diketahui**
> (lihat bagian 3). Dokumen terkait: [THREAT-MODEL](THREAT-MODEL.md), [SECURITY-HARDENING](SECURITY-HARDENING.md),
> [SECURITY-RETEST-CHECKLIST](SECURITY-RETEST-CHECKLIST.md), [POSTMAN](POSTMAN-SECURITY-REPORT.md),
> [BURP SUITE](BURP-SUITE-SECURITY-REPORT.md), [REMEDIATION](SECURITY-REMEDIATION-REPORT.md),
> [peta endpoint](security/peta-endpoint.md).

## 1. Ringkasan eksekutif

| Tingkat | Jumlah | Diperbaiki di kode (branch) | Sebagian / butuh aktivasi | Terbuka (butuh pemilik/infra) |
|---|---|---|---|---|
| CRITICAL | 1 | 0 | 1 (C-01) | 0 |
| HIGH | 3 | 2 (H-01, H-02) | 1 (H-03) | 0 |
| MEDIUM | 7 | 3 (M-01, M-03, M-06) | 1 (M-05) | 3 (M-02, M-04, M-07) |
| LOW | 6 | 3 (L-01, L-03, L-06) | 0 | 3 (L-02, L-04, L-05) |
| INFORMATIONAL | 5 | 1 (I-01 dianotasi) | — | 4 (dicatat) |

Temuan paling penting:

1. **C-01 (CRITICAL)** — aplikasi utama (RS, Pratama, Faskes Baru, PLKB, upload, Export PDF) tidak memiliki autentikasi maupun
   otorisasi Kanwil/Kantor Cabang. Identitas hanya cookie acak per browser (`plkk_pemilik`), dan siapa pun di internet dapat membuat
   serta mengisi pengajuan untuk faskes/KC mana pun yang kemudian masuk ke Monitoring Nasional dan ZIP per Kanwil.
2. **H-01 (HIGH)** — satu akun admin bersama (`plkkmonitor`) tanpa MFA, hanya dibatasi per alamat IP; terbukti di uji lokal
   bahwa sandi benar tetap diterima setelah 10 tebakan salah dari 10 IP berbeda.
3. **H-02 (HIGH)** — tidak ada jejak audit autentikasi persisten: sesi tidak menyimpan asal login dan log Vercel (Hobby) hanya ±1 jam,
   sehingga pembobolan **tidak dapat diatribusikan** dari data yang ada.
4. **H-03 (HIGH)** — Preview/Development memakai kredensial Neon + Blob **Production**; 29 deployment Preview READY berjalan dengan kode
   lama tanpa mode pemeliharaan (hanya dilindungi Vercel Authentication + 1 automation bypass secret).

Tidak ditemukan bukti (a) bypass mode pemeliharaan, (b) SQL injection, XSS tersimpan/reflektif, CSRF, SSRF, path traversal, maupun
(c) secret di riwayat Git. Rincian pengujian dan batasannya ada di bagian 5–7.

## 2. Ruang lingkup dan metode

| Area | Cara pemeriksaan | Aktif / pasif |
|---|---|---|
| Source code (74 pola URL, 13 app Django, 9 berkas JS) | Review manual seluruh middleware, view, service file/PDF/OCR/ekspor; grep pola berbahaya; bandit 1.8.6 | Pasif |
| Endpoint & kontrol akses | Sweep otomatis semua rute × 7 metode × 3 identitas; matriks 74 rute × 8 profil ([peta endpoint](security/peta-endpoint.md)); Newman 132 request / 687 assertion | **Aktif, hanya localhost + data sintetis** |
| Browser | Chromium (Playwright 1.64.1) – CSP, login pemeliharaan, Monitoring, ZIP per Kanwil, pemulihan isian | Aktif, localhost |
| Dependency | pip-audit 2.10.1 (PyPI + OSV) atas `requirements.txt` ter-pin; fflate 0.8.2 vendored | Pasif |
| Riwayat Git | Pemindai seluruh blob semua ref (`scripts/security/scan_git_history.py`) + kontrol negatif | Pasif |
| Production | GET publik saja (20 path), header respons, API Vercel (GET), log Vercel, kueri Neon **read-only** (HTTPS SQL, `Neon-Batch-Read-Only`) | **Read-only** |
| GitHub | `gh api` GET: visibilitas, proteksi branch, kolaborator, Actions, Dependabot, secret scanning | Read-only |

Tidak dilakukan terhadap Production: scanning aktif, brute force, fuzzing, upload, login, atau request yang menulis data.

## 3. Bukti terkait insiden (dipertahankan)

Bukti asli dan manifest disimpan di luar repository, di penyimpanan terenkripsi milik pemilik. Bagikan hanya lewat kanal penanganan insiden.

| Bukti | Isi (tanpa nilai rahasia / isi pengajuan) | Kesimpulan |
|---|---|---|
| `forensik-db-ro-*.json` | Akun, izin, sidik hash sandi (12 hex), 48 baris sesi (tanpa session key), percobaan login/PIN, penulisan data sejak maintenance ON, log ekspor/draft, role & hak DB | Lihat di bawah |
| `vercel-logs-production-*.jsonl` | 30 entri log request yang masih tersedia (retensi Hobby ±1 jam) | Log sebelum 25 Nov 08:33 WIB **sudah tidak ada** |

Fakta dari kueri read-only Neon Production (25 Nov 2026 ±09:30 WIB):

- **Tidak ada penulisan data pengajuan selama pemeliharaan**: 0 Kredensial/PLKB dibuat atau diubah, 0 dokumen diunggah, 0 export PDF
  sejak 21 Nov 2026 20:07 UTC (deploy pemeliharaan ON). Ini konsisten dengan tidak adanya bypass yang menulis data, tetapi **tidak**
  membuktikan tidak ada akses baca (unduhan tidak diaudit, lihat M-07).
- Akun: `admin-demo` (superuser + staff, **aktif, sandi dapat dipakai**), `system-demo` (nonaktif, tanpa sandi), `plkkmonitor`
  (aktif; `akses_monitoring`, `kelola_draft`, `ekspor_nasional`; tidak ada bukti penggantian sandi sejak perubahan terakhir oleh pemilik).
- 48 baris sesi: 27 milik `admin-demo` (semua kedaluwarsa Okt 2026, tidak pernah dibersihkan), 21 milik `plkkmonitor` (16–24 Nov, semua
  kedaluwarsa saat diperiksa). Dua sesi `plkkmonitor` memiliki waktu masuk identik **24 Nov 2026 20:59:21 WIB** — perlu dikonfirmasi
  pemilik (dua perangkat/tab?). Sesi tidak menyimpan IP/User-Agent, jadi tidak dapat diatribusikan (→ H-02).
- Semua aktivitas ekspor nasional 22–24 Nov (`LogEksporMonitoring`) dan 2 Hapus Draft (17 Nov) tercatat atas `plkkmonitor`.
- 1 percobaan PIN Hapus Draft pada 20 Nov 2026 08:50 WIB (sebelum pemeliharaan); pembatas login 1 jam terakhir: kosong.
- Log Vercel: `GET /bpjstkoklokem/` pada 25 Nov 09:22:32 WIB dijawab 503 (sebelum probe audit dimulai 09:23) — pelaku tidak diketahui;
  awalan Monitoring diketahui pihak tersebut.
- Database: role aplikasi `neondb_owner` (owner, BYPASSRLS); schema + role `neon_auth` ada (Neon Auth tersedia tetapi tidak dipakai);
  role Data API (`authenticated`/`anonymous`) **tidak ada** → Neon Data API tidak aktif; RLS 0 tabel.

**Kebutuhan dari tim IT Security:** laporan vektor pembobolan (waktu, URL, akun/cookie yang dipakai, IP sumber). Tanpa itu,
temuan di bawah adalah hasil audit independen, bukan rekonstruksi insiden.

## 4. Daftar temuan

Format per temuan: **Bukti · Lokasi · Dampak · Akar masalah · Solusi · Regression test · Status**.

### C-01 CRITICAL — Aplikasi utama tanpa autentikasi dan tanpa otorisasi Kanwil/Kantor Cabang

- **Bukti:** `AUTH_WAJIB=False` di Production (default `config/settings.py`), `apps/kredensial/pemilik.py` menyatakan "BUKAN autentikasi";
  peta endpoint profil `OFF-anon`: `/`, `/kredensial/baru/`, `/plkb/baru/`, `/faskes/api/*` = 200 untuk pengunjung anonim; riwayat Production
  mencatat pengajuan dibuat pengunjung publik (Okt 2026). Tidak ada model/aturan yang mengaitkan pengguna dengan Kanwil/KC.
- **Lokasi:** `config/settings.py` (AUTH_WAJIB), `apps/kredensial/views.py` (`KredensialBaruView`), `apps/plkb/views.py` (`BuatView`),
  `apps/kredensial/pemilik.py`, seluruh rute `kredensial/<pk>/…` dan `plkb/<uuid>/…`.
- **Dampak:** siapa pun dapat membuat/mengisi pengajuan atas nama faskes/KC mana pun (integritas data nasional, skor, ZIP per Kanwil),
  menghabiskan penyimpanan, dan memegang akses permanen lewat cookie bearer 180 hari. Bila `AUTH_WAJIB` dinyalakan tanpa RBAC, setiap akun
  domain BPJS justru dapat membuka **semua** pengajuan nasional.
- **Akar masalah:** aplikasi dirancang sebagai demo tanpa login; mode pemeliharaan adalah satu-satunya penutup akses.
- **Solusi (branch):** (1) *Gerbang Production wajib login* — di Vercel Production, bila `AUTH_WAJIB` mati dan `PLKK_IZINKAN_TANPA_LOGIN`
  tidak disetel eksplisit, aplikasi tetap tertutup seperti pemeliharaan (`apps/core/pemeliharaan.py::aktif`, `config/settings.py`).
  Mematikan `PLKK_MAINTENANCE_MODE` tidak lagi otomatis membuka aplikasi tanpa login. (2) *RBAC Kanwil/KC* — model `PenugasanAkses`
  (KC/KANWIL/PUSAT), `apps/accounts/cakupan.py` (middleware default-deny: objek di luar cakupan 404, tulis di luar cakupan 403, tanpa
  penugasan 403, dashboard & API disaring server, pembuatan untuk kantor lain 403), perintah `kelola_penugasan`; aktif dengan
  `AUTH_WAJIB=True` + `RBAC_CABANG_AKTIF=True`, migrasi `accounts.0002`.
- **Regression test:** `apps/core/tests/test_keamanan_hardening.py::GerbangWajibLoginTest`, `NilaiSettingsProduksiTest`;
  `apps/accounts/test_cakupan.py` (8 skenario lintas KC/Kanwil/manipulasi ID/unduh dokumen/ubah jawaban/buat untuk kantor lain);
  matriks profil `RBAC-*` di peta endpoint.
- **Status:** SEBAGIAN — gerbang mencegah pembukaan tanpa login; akses kantor cabang baru aman setelah SSO + RBAC diaktifkan dan
  penugasan diisi (lihat SECURITY-HARDENING §3). **Akses tidak boleh dibuka sebelum itu.**

### H-01 HIGH — Brute force terdistribusi terhadap akun admin tunggal `plkkmonitor`

- **Bukti:** Newman pada kode `main`: setelah 10 kegagalan dari 10 IP berbeda, **sandi benar dari IP baru diterima (302)**
  (`security/postman/hasil/newman-baseline.json`, item "brute force terdistribusi"). `apps/monitoring/pembatas.py` (lama): hanya 5/IP/15 mnt,
  "sengaja TIDAK ada batas global". Halaman masuk ditautkan dari halaman 503 publik. Satu akun bersama, sandi pilihan pengguna, tanpa MFA.
- **Dampak:** tebakan sandi tak terbatas dengan rotasi IP → kendali penuh Monitoring Nasional, ekspor ZIP seluruh Kanwil (data pribadi
  dokter/izin), Hapus Draft, dan aplikasi selama pemeliharaan.
- **Akar masalah:** pembatas hanya berbasis alamat klien; tidak ada faktor kedua; akun bersama.
- **Solusi (branch):** pembatas per akun (HMAC username, ruang kunci terpisah, tanpa migrasi): ≥10 gagal/15 mnt → 429 dari semua IP,
  termasuk sandi benar; berlaku sama untuk username tak dikenal (tanpa enumerasi) — `apps/monitoring/pembatas.py`, alur tunggal
  `apps/monitoring/autentikasi.py` untuk kedua pintu (Monitoring & pemeliharaan).
- **Regression test:** `PembatasPerAkunTest` (4 test), Newman folder 03 (5 gagal/IP → 429; 10 gagal/akun → 429 untuk sandi benar).
- **Status:** DIPERBAIKI (kode). Risiko tersisa: penundaan login admin ≤15 mnt oleh penyerang (trade-off yang diterima); MFA & akun
  bernama belum ada → rencana SSO (SECURITY-HARDENING §4).

### H-02 HIGH — Tidak ada jejak audit autentikasi; insiden tidak dapat diatribusikan

- **Bukti:** forensik bagian 3 (sesi tanpa IP/UA; log Vercel ±1 jam; dua sesi identik tak terjelaskan).
- **Lokasi:** `apps/monitoring/views.py::masuk`, `apps/core/pemeliharaan.py::masuk` (hanya `logger` ke stdout).
- **Dampak:** tidak dapat membuktikan/menyangkal pengambilalihan akun; melanggar ASVS V16 (security logging).
- **Solusi (branch):** model `LogAutentikasi` (migrasi `monitoring.0006`): masuk berhasil/gagal, ditolak pembatas klien/akun, keluar,
  sesi berakhir; HMAC IP, sidik UA, sidik sesi; username hanya untuk akun terdaftar; **masuk berhasil wajib tercatat** (gagal → logout 503).
  Perintah `manage.py laporan_autentikasi`.
- **Regression test:** `JejakAuditAutentikasiTest` (5 test, termasuk tidak menyimpan sandi/IP mentah dan gagal-tertutup).
- **Status:** DIPERBAIKI (kode). Tersisa: audit unduhan dokumen (M-07), retensi log Vercel (paket).

### H-03 HIGH — Preview/Development memakai database dan Blob Production

- **Bukti:** API Vercel (GET): `DATABASE_URL`, `DATABASE_URL_UNPOOLED`, `PG*`, `POSTGRES_*`, `BLOB_READ_WRITE_TOKEN` bertarget
  `development,preview,production`; 29 deployment Preview + 41 Production berstatus READY (kode lama, tanpa pemeliharaan; env pemeliharaan
  hanya target production); 1 *automation bypass secret* aktif; `DJANGO_DEBUG` punya entri Preview (nilai tidak dibaca).
- **Dampak:** siapa pun yang memegang akses tim Vercel atau bypass secret dapat memakai kode lama terhadap data Production; `vercel env pull`
  menyalin sandi owner database Production ke mesin pengembang.
- **Solusi (branch):** deployment Preview **selalu** pemeliharaan kecuali `PLKK_PREVIEW_DATA_TERISOLASI=True` (`config/settings.py`),
  `security-hardening` dikecualikan dari deploy Git (`vercel.json`). Hanya berlaku untuk deployment **baru**.
- **Tindakan pemilik (wajib):** Neon branch + Blob store terpisah untuk Preview; hapus target `development` dari env Production;
  hapus/expire deployment Preview & Production lama; rotasi automation bypass secret; set `DJANGO_DEBUG` Preview = False.
- **Regression test:** `NilaiSettingsProduksiTest::test_preview_selalu_pemeliharaan_sampai_data_terisolasi`.
- **Status:** SEBAGIAN.

### M-01 MEDIUM — Tanpa Content-Security-Policy/Permissions-Policy; 503 tanpa X-Frame-Options

- **Bukti:** header Production 25 Nov: tidak ada CSP/Permissions-Policy; `/kredensial/1/` (503) tanpa `X-Frame-Options`. Newman `main`: 132/132
  respons gagal assertion header.
- **Akar masalah:** respons 503 dibuat sebelum `XFrameOptionsMiddleware`; CSP tidak pernah dikonfigurasi; satu `<script>` inline.
- **Solusi:** `apps/core/keamanan.py::HeaderKeamananMiddleware` (paling luar): CSP `script-src 'self'` tanpa inline/eval, `object-src 'none'`,
  `frame-ancestors 'none'`, `base-uri 'none'`, `form-action 'self'`; Permissions-Policy; CORP; XFO; `Cache-Control: no-store, private` default.
  Script inline halaman pemeliharaan dipindah ke `static/js/pemeliharaan_pulih.js`.
- **Regression test:** `HeaderKeamananTest` (4), `test_csp_browser.py` (Chromium: 0 pelanggaran CSP di 16 halaman + ZIP per Kanwil),
  Newman `[umum] header keamanan lengkap` pada 132 respons.
- **Status:** DIPERBAIKI (belum dideploy; Production masih tanpa CSP). Tersisa: `style-src 'unsafe-inline'` (atribut style di template).

### M-02 MEDIUM — Superuser dorman `admin-demo` dengan sandi aktif di Production

- **Bukti:** forensik (superuser, staff, aktif, PBKDF2 usable, login terakhir 14 Okt). Dibuat oleh `ensure_demo_admin` saat `/admin/` masih
  dipasang. Saat ini tidak ada rute yang menerima login sandi untuknya (`/admin/` tidak dipasang; Monitoring butuh izin eksplisit;
  pemeliharaan hanya `plkkmonitor`) — diverifikasi `Newman 03` (superuser ditolak).
- **Dampak:** akun berhak tertinggi menjadi kunci cadangan bagi penyerang bila ada rute admin/`has_perm` di masa depan atau DB bocor.
- **Solusi:** `manage.py periksa_akun` (laporan read-only); `--nonaktifkan admin-demo --konfirmasi` disiapkan untuk **pemilik**.
- **Status:** TERBUKA — tidak dinonaktifkan sepihak (sesuai batasan).

### M-03 MEDIUM — Penyalahgunaan sumber daya / spending (kuota Blob 1 GB)

- **Bukti:** upload ulang menyimpan versi lama, setiap *Generate PDF* menyimpan versi baru, tanpa batas per pengajuan maupun jumlah pengajuan;
  Blob Production ±31% (17 Nov) dan naik 36–56 MB/hari; tidak ada konfigurasi Firewall Vercel (API 404).
- **Solusi:** `apps/core/kuota.py`: kuota 150 MB per pengajuan (dokumen + export + bertanda tangan, termasuk versi lama) dan 50 pengajuan
  baru/pembuat/24 jam (tanpa migrasi), dipasang di `upload_dokumen`, `buat_export`, `upload_pdf_bertanda_tangan`, pembuatan RS/Pratama/PLKB.
- **Regression test:** `KuotaSumberDayaTest`.
- **Status:** DIPERBAIKI sebagian — mode tanpa login tidak dapat dibatasi per orang (cookie dapat dihapus); WAF/rate limit edge belum ada (L-05).

### M-04 MEDIUM — Database tanpa least privilege

- **Bukti:** aplikasi, Preview, dan Development memakai `neondb_owner` (owner semua tabel, BYPASSRLS, DDL).
- **Solusi (pemilik):** role aplikasi DML-saja untuk runtime, role owner hanya untuk migrasi dari mesin terkontrol; kredensial terpisah per lingkungan.
- **Status:** TERBUKA (infra).

### M-05 MEDIUM — Rantai pasok GitHub/CI tanpa kontrol keamanan

- **Bukti:** `main` tanpa proteksi branch (paket gratis), Dependabot alerts & secret scanning nonaktif, 1 kolaborator ber-izin write,
  tidak ada workflow keamanan.
- **Solusi (branch):** `.github/workflows/security.yml` — secret scan riwayat penuh, pip-audit (PyPI + OSV), bandit, `check --deploy`,
  regression keamanan, Newman. Deploy Production tetap hanya lewat CLI pemilik.
- **Status:** SEBAGIAN — pemilik: aktifkan Dependabot alerts, tinjau izin kolaborator, pertimbangkan proteksi branch/rulesets.

### M-06 MEDIUM — Header IP klien dipercaya di luar Vercel

- **Bukti:** `apps/kredensial/pin.py::alamat_klien` (lama) selalu membaca `x-real-ip`/`X-Forwarded-For`; di VPS tanpa proxy yang menimpa
  header, pembatas PIN/login dapat dilewati.
- **Solusi:** `IP_KLIEN_HEADER` (sama dengan branch `feat/vps-deploy-prep`), system check `core.W001`.
- **Regression test:** `AlamatKlienTest`, `SystemCheckKeamananTest`.
- **Status:** DIPERBAIKI. Asumsi Vercel menimpa `x-real-ip` = NOT VERIFIED di Production (butuh uji di proyek Vercel terisolasi).

### M-07 MEDIUM — Unduhan dokumen privat tidak diaudit

- **Bukti:** `apps/documents/views.py::UnduhDokumenView`, `apps/export_pdf/views.py` tidak menulis jejak; hanya ekspor nasional yang diaudit.
- **Solusi (rekomendasi):** log akses dokumen per pengguna SSO sebelum akses dibuka.
- **Status:** TERBUKA.

### Temuan LOW

| ID | Temuan | Bukti / lokasi | Solusi | Status |
|---|---|---|---|---|
| L-01 | ID numerik raksasa di URL → HTTP 500 | `/kredensial/<25 digit>/` 500 (SQLite, kepemilikan per browser mati) | `BatasIdUrlMiddleware` → 404; `IdRaksasaTest`, Newman 05 | DIPERBAIKI |
| L-02 | Sesi kedaluwarsa tidak dibersihkan | 48 baris `django_session` (Okt–Nov) | jadwalkan `manage.py clearsessions` | TERBUKA (ops) |
| L-03 | Cookie sesi tanpa prefix `__Host-` | `sessionid` biasa | Produksi: `__Host-plkk_sesi` | DIPERBAIKI |
| L-04 | Tanpa WAF/rate limit edge | API Firewall Vercel 404 (tanpa konfigurasi) | aturan rate limit `/pemeliharaan/masuk/`, `/<prefiks>/masuk/` | TERBUKA (infra) |
| L-05 | Secret Production tersebar di laptop | `.env.neon` (owner DB) + alat di `C:\PLKK-Backup-Rahasia\tools` | role read-only terpisah untuk forensik, rotasi berkala | TERBUKA (pemilik) |
| L-06 | `DEBUG` Preview tidak dipaksa mati | `DJANGO_DEBUG` entri Preview; kode lama hanya memaksa di production | DEBUG dipaksa False di semua lingkungan Vercel non-development | DIPERBAIKI |

### Temuan INFORMATIONAL

| ID | Catatan |
|---|---|
| I-01 | bandit B314/B405: parsing XML hanya pada perintah `import_faskes` (berkas master tepercaya) — dianotasi `# nosec` dengan alasan. |
| I-02 | Neon Auth tersedia (`neon_auth`, env `NEON_AUTH_BASE_URL`, `VITE_NEON_AUTH_URL`) tetapi tidak dipakai; Data API tidak aktif. Nonaktifkan untuk mengurangi permukaan. |
| I-03 | Dua sesi `plkkmonitor` dengan waktu masuk identik 24 Nov 20:59:21 WIB — konfirmasi pemilik. |
| I-04 | PIN Hapus Draft (10 digit, env) adalah rahasia bersama; dibatasi 5/klien & 20 global per 15 mnt. Diganti izin RBAC saat SSO aktif. |
| I-05 | Awalan Monitoring (`bpjstkoklokem`) ada di kode/dokumen; hanya mengurangi sorotan, bukan kontrol. HSTS edge tanpa `includeSubDomains`. |

## 5. Tabel 35 kontrol keamanan

Status: PASS, FAIL, PARTIAL, NOT APPLICABLE, NOT VERIFIED. "Sesudah" = branch `security-hardening` (lokal, **belum dideploy**).

| # | Kontrol | Sebelum | Sesudah | Bukti utama / risiko tersisa |
|---|---|---|---|---|
| 1 | Hide API keys | PARTIAL | PARTIAL | Tidak ada key di kode/riwayat; token Blob/DB tersebar ke target Preview/Development (H-03) |
| 2 | Environment variables | FAIL | PARTIAL | 49 env; DB/Blob Production di Preview/Development; guard Preview di kode; perubahan env = pemilik |
| 3 | Secret scan riwayat Git | NOT VERIFIED | PASS | 170 commit / 1.561 blob, 0 secret, kontrol negatif terdeteksi; job CI |
| 4 | Protect admin routes | PARTIAL | PARTIAL | `/admin/` tidak dipasang; Monitoring login + izin; superuser dorman (M-02) |
| 5 | Authentication | FAIL | PARTIAL | Gerbang wajib login Production; SSO tersedia tetapi belum aktif (C-01) |
| 6 | User permissions | FAIL | PARTIAL | RBAC KC/Kanwil/Pusat siap & teruji; belum diaktifkan |
| 7 | Input validation | PASS | PASS | Form Django, ID dibatasi, nilai skor dihitung server; L-01 diperbaiki |
| 8 | XSS | PARTIAL | PASS | autoescape, tanpa `innerHTML`/`|safe`; CSP `script-src 'self'` (Chromium 0 pelanggaran) |
| 9 | SQL injection | PASS | PASS | ORM; satu SQL mentah konstan; Newman 05 |
| 10 | Database security rules | PARTIAL | PARTIAL | TLS wajib, Data API tidak aktif, RLS tidak dipakai (akses hanya via aplikasi); kredensial bersama |
| 11 | Rate limiting | PARTIAL | PARTIAL | + per akun, kuota pembuatan/penyimpanan; tanpa WAF edge (L-04) |
| 12 | Spending cap / resource abuse | FAIL | PARTIAL | Kuota 150 MB/pengajuan, 50/24 jam; spend limit Vercel/Neon = pemilik |
| 13 | Secure file uploads | PASS | PASS | Magic bytes, ukuran, pypdf/Pillow, zip-bomb xlsx, nama UUID, inline nosniff; + kuota |
| 14 | CSRF | PASS | PASS | Semua POST ber-CSRF, tanpa `csrf_exempt`; Newman 02/06 |
| 15 | CORS | PASS | PASS | Tidak ada header ACAO (Newman semua respons) |
| 16 | HTTPS enforcement | PASS | PASS | Vercel 308 + HSTS 2 tahun; VPS: HSTS 1 tahun default |
| 17 | Security headers | FAIL | PASS* | *Lokal & browser; Production belum dideploy |
| 18 | Secure cookies | PARTIAL | PASS | HttpOnly/Secure/SameSite=Lax + `__Host-` |
| 19 | Disable debug | PARTIAL | PASS | Regresi settings: debug mati di Production, Preview, dan target Vercel tidak dikenal, walau `DJANGO_DEBUG=True` |
| 20 | Production settings | PARTIAL | PASS | `check --deploy` + system check `core.W001–W004` di CI |
| 21 | IDOR/BOLA | PARTIAL | PARTIAL | Per browser lulus (Newman 04, 22 kasus); lintas KC/Kanwil butuh RBAC aktif |
| 22 | Maintenance bypass | PASS | PASS | Sweep 74 rute × 7 metode × 3 identitas + 80 varian path/header; Production read-only |
| 23 | SSO & MFA readiness | PARTIAL | PARTIAL | OIDC Google + RBAC + audit siap; MFA via kebijakan IdP belum ditetapkan |
| 24 | Session hijacking | PARTIAL | PARTIAL | Rotasi sesi, idle 30 mnt/8 jam, replay setelah keluar ditolak; cookie bearer per browser 180 hari tetap ada di mode tanpa login |
| 25 | Brute force | FAIL | PASS | Per IP + per akun; risiko tersisa tanpa MFA |
| 26 | Path traversal | PASS | PASS | Nama UUID, cek root streaming, sanitasi path ZIP; Newman/Burp req 09 |
| 27 | SSRF | PASS | PASS | Host tujuan tetap (Blob dari token, OIDC Google); tanpa URL dari pengguna |
| 28 | Dependency scanning | PARTIAL | PASS | pip-audit PyPI+OSV 0 advisori; job CI mingguan |
| 29 | Private Blob storage | PARTIAL | PARTIAL | Store private, unduhan lewat aplikasi; token dipakai bersama Preview/Dev |
| 30 | PDF & OCR processing | PASS | PASS | Escape markup reportlab, batas halaman/waktu, subprocess tanpa shell |
| 31 | Preview isolation | FAIL | PARTIAL | Guard kode (deployment baru); isolasi data = pemilik |
| 32 | Database least privilege | FAIL | FAIL | Owner role (M-04) |
| 33 | Security audit trail | PARTIAL | PARTIAL | + `LogAutentikasi`; unduhan belum diaudit (M-07) |
| 34 | Backup & disaster recovery | PARTIAL | NOT VERIFIED | Backup manual + uji pulih terdokumentasi s.d. 24 Nov; kesegaran hari ini tidak diperiksa; RPO/RTO belum ditetapkan |
| 35 | Sensitive data leakage | PARTIAL | PARTIAL | Halaman galat tanpa detail, `no-store` default, log tanpa isi; secret di laptop (L-05) |

Ringkasan — **sebelum:** PASS 10 · PARTIAL 16 · FAIL 8 · NOT VERIFIED 1. **Sesudah:** PASS 18 · PARTIAL 15 · FAIL 1 · NOT VERIFIED 1 ·
NOT APPLICABLE 0. Kontrol 34 turun dari PARTIAL ke NOT VERIFIED karena kesegaran backup tidak diperiksa ulang pada audit ini (bukan karena
perubahan kode).

## 6. Hasil pengujian

Lihat [SECURITY-REMEDIATION-REPORT](SECURITY-REMEDIATION-REPORT.md) §3 untuk angka lengkap (SQLite, PostgreSQL 17, Chromium, Newman,
pip-audit, bandit, secret scan) sebelum dan sesudah perbaikan.

## 7. Batasan audit

- Vektor pembobolan tim IT Security tidak diketahui; tidak ada log Production sebelum 25 Nov 08:33 WIB.
- Burp Suite dan Postman GUI **tidak terpasang**; pengujian setara dijalankan dengan Newman (CLI Postman, lokal) dan Django test client.
  Tidak ada klaim scanner otomatis Burp (lihat [BURP-SUITE-SECURITY-REPORT](BURP-SUITE-SECURITY-REPORT.md)).
- Tidak ada pengujian aktif di Production atau di proyek Vercel uji pada audit ini; perilaku edge Vercel (`x-real-ip`, cache) NOT VERIFIED.
- Konfigurasi Neon (IP allowlist, PITR, Neon Auth) dan Vercel Blob (akses store) hanya dilihat lewat env/DB, bukan konsol.
