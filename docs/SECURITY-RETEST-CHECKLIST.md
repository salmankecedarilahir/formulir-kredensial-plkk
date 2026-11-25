# SECURITY RETEST CHECKLIST — untuk tim IT Security BPJS Ketenagakerjaan

Gunakan di **lingkungan uji terisolasi** (localhost `scripts/security/jalankan_postman.py --server-saja`, atau proyek Vercel uji dengan
Neon/Blob terpisah). Jangan arahkan pengujian aktif ke Production. Centang dan lampirkan bukti
(request/response, tangkapan layar, ID log `LogAutentikasi`).

## A. Prasyarat lingkungan

- [ ] Kode = branch `security-hardening` (commit dicatat) atau deployment hasil merge yang disetujui.
- [ ] Migrasi `accounts.0002` dan `monitoring.0006` sudah diterapkan (`manage.py showmigrations accounts monitoring`).
- [ ] Data uji sintetis (`scripts/security/seed_keamanan.py`), bukan salinan Production.
- [ ] Burp scope = `security/burp/PLKK-burp-project-options.json` (Production, `*.vercel.app`, Neon, Blob dikecualikan).

## B. Autentikasi & sesi

- [ ] Anonim: semua rute aplikasi → 503 saat pemeliharaan ON (sweep: `apps/core/tests/test_keamanan_hardening.py::PenelusuranBypassPemeliharaanTest`).
- [ ] Production tanpa SSO dan pemeliharaan OFF → tetap tertutup kecuali `PLKK_IZINKAN_TANPA_LOGIN=True` (cek env).
- [ ] Login `plkkmonitor`: Set-Cookie `__Host-plkk_sesi` (HTTPS), HttpOnly, Secure, SameSite=Lax; kunci sesi berubah dari sesi yang ditanam sebelum login.
- [ ] Setelah keluar, cookie sesi lama ditolak (replay) → 503.
- [ ] Sesi diam > 30 menit / > 8 jam → akses hilang, `LogAutentikasi.SESI_BERAKHIR` tercatat.
- [ ] Superuser tanpa izin eksplisit tidak dapat masuk Monitoring maupun pemeliharaan.
- [ ] Akun Monitoring non-allowlist saat pemeliharaan → 503 di aplikasi & Monitoring.

## C. Brute force & rate limit

- [ ] 6 percobaan gagal dari satu IP → 429 (juga untuk sandi benar).
- [ ] 10 percobaan gagal ke satu akun dari 10 IP → percobaan ke-11 (sandi benar, IP baru) → 429; username tak dikenal diperlakukan sama.
- [ ] Setiap kegagalan tercatat di `LogAutentikasi` tanpa sandi; username hanya untuk akun terdaftar.
- [ ] PIN Hapus Draft: 5/klien dan 20 global per 15 menit (mode tanpa login).
- [ ] Upload melebihi 150 MB/pengajuan ditolak; >50 pengajuan baru/24 jam per pembuat ditolak.

## D. Otorisasi / IDOR / BOLA

- [ ] Mode per browser: browser A ke pengajuan/dokumen/export/PLKB milik B → 404 (22 kasus Newman folder 04).
- [ ] Tukar ID dokumen di URL pengajuan sendiri (`/kredensial/<A>/legalitas/dokumen/<dok B>/unduh/`) → 404.
- [ ] RBAC (SSO + `RBAC_CABANG_AKTIF`): KC A1 → pengajuan KC A2 / Kanwil B → 404; Kanwil A → tulis → 403; Pusat → tulis → 403;
      akun tanpa penugasan → 403; POST buat pengajuan untuk kantor lain → 403 (`apps/accounts/test_cakupan.py`).
- [ ] Monitoring tanpa izin `ekspor_nasional` → ekspor 403; Hapus Draft tanpa `kelola_draft` → 403; saat pemeliharaan POST Hapus Draft → 503.
- [ ] Manipulasi `job`/`bagian`/`file`/`anggota` pada `/<prefiks>/ekspor/data/` milik akun/sesi lain → 404.

## E. Injeksi & input

- [ ] SQLi pada `wilayah`, `kantor`, `q`, `urut`, `halaman` → 400/diabaikan, tanpa galat DB.
- [ ] XSS tersimpan: nama Faskes Baru/PLKB, isian identitas berisi `<script>` → ter-escape di aplikasi, Monitoring, CSV (formula diawali `'`), PDF.
- [ ] XSS reflektif pada parameter `baca`, `next`, 404 → tidak direfleksikan.
- [ ] CSP: tidak ada inline script yang dieksekusi; konsol browser tanpa pelanggaran CSP (`apps/core/tests/test_csp_browser.py`).
- [ ] ID raksasa / negatif / UUID rusak → 404 (bukan 500). Host header palsu → 400.

## F. File, PDF, OCR, ZIP

- [ ] Upload HTML/SVG/EXE berganti nama `.pdf`/`.png` → ditolak (magic bytes); PDF terenkripsi/rusak/terlalu banyak halaman → ditolak.
- [ ] Nama file `../../x.pdf`, `CON.pdf`, karakter kontrol → hanya metadata tampilan; path storage selalu UUID.
- [ ] XLSX bom (isi > 50 MB) → ditolak.
- [ ] Dokumen privat disajikan dengan `Cache-Control: no-store, private` + `nosniff`; tidak ada URL Blob publik.
- [ ] ZIP per Kanwil: nama entri tersanitasi (tanpa `..`, `\`, absolut); CSV REKAP tanpa formula injection.

## G. Konfigurasi & infrastruktur

- [ ] Header: CSP, XFO DENY, nosniff, Referrer-Policy, Permissions-Policy, CORP, HSTS — juga pada 503/404/400.
- [ ] Tanpa header CORS terbuka.
- [ ] `manage.py check --deploy` tanpa ERROR; `core.W00x` dipahami.
- [ ] Preview: deployment baru menjawab 503 (pemeliharaan) selama data belum terisolasi.
- [ ] Env Production tidak bertarget `development`/`preview` untuk DB/Blob (pemilik).
- [ ] Deployment lama `*.vercel.app` dibersihkan / bypass secret dirotasi (pemilik).
- [ ] Role DB aplikasi bukan owner (pemilik).
- [ ] `admin-demo` nonaktif (pemilik).

## H. Logging, backup, kebocoran data

- [ ] `manage.py laporan_autentikasi --hari 1` menampilkan peristiwa uji dengan sidik klien/UA/sesi.
- [ ] Halaman galat tanpa traceback/nama setting/secret (DEBUG mati).
- [ ] Backup PG + Blob terbaru dan uji pulih lulus sebelum rilis; RPO/RTO ditetapkan pemilik.

## I. Otomatis (wajib hijau sebelum merge)

- [ ] GitHub Actions `Security scanning`: secret-scan, dependency-audit, sast, django-security, api-security.
- [ ] `Export regression` (workflow lama) hijau.
- [ ] Suite penuh SQLite + PostgreSQL lulus; `PLKK_UJI_BROWSER=1` browser tests lulus.
