# Runbook migrasi Vercel -> VPS (kesiapan, 22 November 2026)

Status: **siap direncanakan, belum dijalankan.** Dokumen ini tidak mengizinkan perubahan DNS, VPS, Neon, atau Blob.
Melengkapi rancangan PR #49 (`docs/DEPLOY-VPS.md`, `docs/MIGRASI-DATA-VPS.md`, `deploy/vps/`, perintah
`salin_blob_ke_filesystem`, `laporan_pemilik_browser`) dengan kondisi Production terkini: Production **tidak** di-pause,
penulisan pengguna dibekukan dengan mode pemeliharaan (`docs/PEMELIHARAAN.md`; hanya `plkkmonitor` yang masih dapat menulis), dan data sudah mencakup tabel ekspor
monitoring.0003–0005.

## 0. Fakta sumber (diverifikasi 22 Nov 2026, read-only)

| Komponen | Nilai |
| --- | --- |
| Domain | `kredensialing.okem-bpjstk.tech` (CNAME ke Vercel), proyek Vercel `formulir-kredensial-demo` |
| Database | Neon `flat-sun-02295816`, branch `br-mute-river…`, PostgreSQL **18.7**, schema `public` + `neon_auth`, ledger migrasi 61 |
| Ukuran DB | ±22 MB logis; dump custom ±1,8 MB |
| Dokumen | Vercel Blob privat `store_lWrysHpfQFAsv5WD`: 814 objek, 692.251.864 B, 100% dirujuk DB (`documents_dokumen`, `export_pdf_exportpdf`, `export_pdf_pdfbertandatangan`), SHA-256 cocok |
| Kepemilikan | cookie host-only `plkk_pemilik` (lihat risiko hostname di bawah) |

## 1. Prasyarat (go/no-go)

1. VPS lulus checklist uji privat PR #49 (`DEPLOY-VPS.md` bagian 10) — termasuk isolasi dari aplikasi lain di VPS bersama:
   user Linux, database/role PostgreSQL, folder `/var/lib/plkk`, socket gunicorn, server block nginx, dan sertifikat
   **terpisah**; tidak ada port yang dibuka selain 80/443 nginx; aplikasi lain tidak dapat membaca folder/DB PLKK.
2. PostgreSQL di VPS **versi 18 atau lebih baru** (dump dibuat `pg_dump` 18; `pg_restore` versi lebih lama menolak).
3. Hostname final diputuskan. Disarankan skenario A: **hostname sama** `kredensialing.okem-bpjstk.tech` diarahkan ke VPS,
   sehingga cookie `plkk_pemilik` tetap terkirim. Hostname lain = kredensial berbasis cookie tidak dapat dibuka lewat web.
4. Semua saklar Production dicatat (nama + nilai non-rahasia): `KREDENSIAL_PER_BROWSER_AKTIF`, `FORMULIR_PRATAMA_AKTIF`,
   `FASKES_BARU_AKTIF`, `PLKB_AKTIF`, `KLASIFIKASI_FASKES_AKTIF`, `ROUTING_NAMA_FASKES_AKTIF`, `HAPUS_*`, `OCR_DINONAKTIFKAN`,
   `DOKUMEN_UKURAN_MAKS_MB`, `PDF_BERTANDA_TANGAN_UKURAN_MAKS_MB`, `MONITORING_EKSPOR_AKTIF`, `PLKK_MAINTENANCE_MODE`.
   `AUTH_WAJIB` tetap False kecuali pemilik memutuskan lain.
5. Rahasia baru dibuat untuk VPS (bukan disalin dari Vercel): `DJANGO_SECRET_KEY` baru (sesi lama ikut berakhir —
   pengguna monitoring login ulang), password DB lokal, `HAPUS_DRAFT_SECRET` hanya bila fitur itu dipakai.
   Disimpan di `EnvironmentFile` 0600 milik root/plkk, tidak di Git/log/chat.
6. Disk VPS ≥ 3× (692 MB dokumen + DB): data + backup + ruang kerja.
7. Jendela pemeliharaan, penanggung jawab, kontak, dan waktu keputusan go/no-go disepakati.

## 2. Urutan cutover

1. **Bekukan penulisan**: aktifkan `PLKK_MAINTENANCE_MODE=True` di Vercel (redeploy). Verifikasi: anonim/cabang 503,
   POST ditolak, `plkkmonitor` tetap membuka Monitoring. Catat waktu mulai (UTC).
   **Perhatian (revisi 24 Nov 2026):** `plkkmonitor` kini juga boleh membuat/mengisi/menyimpan formulir dan mengunggah lampiran
   selama pemeliharaan (`docs/PEMELIHARAAN.md`), jadi pemeliharaan **tidak lagi membekukan semua penulisan**. Selama jendela
   cutover (langkah 1 sampai restore terverifikasi) operator `plkkmonitor` WAJIB tidak menulis apa pun di aplikasi, atau backup
   final diambil setelah aktivitas itu berhenti dan dua backup berurutan terbukti identik (`isi_sha256`, kecuali sesi/percobaan login).
2. **Tunggu request terakhir selesai** (maks. durasi fungsi 60 detik) lalu ambil **backup final** read-only:
   `backup_final.py backup` (pg_dump 18 `-Fc`, snapshot REPEATABLE READ, manifest jumlah baris + md5 isi per tabel,
   semua schema) dan `backup_blob.py backup` (list + unduh + SHA-256 vs DB). Keduanya harus `LULUS`.
   Bandingkan dengan backup sebelumnya: tabel pengajuan hanya boleh bertambah, dan tidak boleh berubah lagi setelah
   langkah 1 (dua backup berurutan setelah pembekuan harus identik `isi_sha256` kecuali tabel sesi/percobaan login).
3. **Restore ke database BARU di VPS** (`plkk_kredensial_migrasi`): verifikasi SHA-256 dump, `pg_restore --no-owner
   --no-acl --exit-on-error`, bandingkan manifest (tabel, baris, md5 isi, ledger, sequence, kolom; constraint/index
   secara semantik). Selisih apa pun = berhenti.
4. **Skema**: `manage.py migrate --plan` pada DB hasil restore harus kosong untuk kode yang dirilis.
5. **Dokumen**: salin dari backup Blob final yang sudah terverifikasi (`objek/<pathname>`) ke `/var/lib/plkk/storage`
   tanpa menimpa, lalu verifikasi ulang SHA-256 setiap berkas terhadap DB hasil restore (alternatif: perintah
   `salin_blob_ke_filesystem` PR #49 langsung dari Blob). `DOKUMEN_STORAGE=filesystem`.
6. **Static**: `collectstatic` sebagai user `plkk`; nginx melayani `/static/`.
7. **Aplikasi**: gunicorn (systemd), `DJANGO_ALLOWED_HOSTS`/`CSRF_TRUSTED_ORIGINS` = hostname final,
   `DJANGO_BEHIND_PROXY=True` dengan nginx menyetel `X-Forwarded-Proto`, `SESSION/CSRF_COOKIE_SECURE=True`.
8. **HTTPS**: sertifikat untuk hostname final (DNS-01, atau HTTP-01 setelah DNS dialihkan; siapkan sebelum TTL habis).
   Turunkan TTL DNS ke 300 detik minimal 24 jam sebelum cutover.
9. **Background job**: tidak ada worker/scheduler di Vercel. Di VPS buat systemd timer harian untuk
   `manage.py bersihkan_inventaris_ekspor` (aman diulang, tidak menghapus audit) dan timer backup harian DB + dokumen
   dengan salinan di luar server. `clearsessions` mingguan.
10. **Smoke test privat** sebelum DNS (hosts file / `curl --resolve`): login Monitoring, dashboard total = agregat SQL,
    buka 10 dokumen acak (SHA-256 sama dengan backup), PDF bertanda tangan, PLKB, Pratama; mode pemeliharaan di VPS
    tetap **ON** sampai verifikasi selesai.
11. **DNS**: ubah CNAME/A `kredensialing.okem-bpjstk.tech` ke VPS (oleh pemilik domain). Pantau resolusi dari beberapa resolver.
12. **Buka akses**: `PLKK_MAINTENANCE_MODE=False` di VPS, restart. Vercel tetap dalam mode pemeliharaan sebagai cadangan
    (pengunjung dengan DNS lama tidak dapat menulis ke sumber lama).
13. **Backup pertama di VPS** + uji restore ke DB baru.

## 3. Verifikasi wajib (semua harus lulus)

- [ ] Dump final SHA-256 cocok; restore VPS identik dengan manifest final.
- [ ] 814+ dokumen (jumlah final) tersalin, SHA-256 dan ukuran = DB; 0 hilang.
- [ ] Ledger migrasi sama; `migrate --plan` kosong.
- [ ] Total nasional, per Kanwil, per cabang di Monitoring VPS = Monitoring Vercel saat dibekukan.
- [ ] Kredensial dengan cookie pemilik dapat dibuka dari browser yang sama setelah DNS (skenario A).
- [ ] Unggah/simpan berfungsi di VPS setelah akses dibuka (satu pengajuan uji fiktif, lalu dihapus sesuai prosedur).
- [ ] Aplikasi lain di VPS bersama tetap berjalan normal (cek status layanan dan endpoint masing-masing sebelum/sesudah).

## 4. Rollback

| Kondisi | Tindakan |
| --- | --- |
| Gagal sebelum DNS diubah | Hentikan. Vercel + Neon + Blob tidak berubah; matikan `PLKK_MAINTENANCE_MODE` di Vercel (redeploy) bila layanan perlu dibuka lagi. DB/folder VPS disimpan untuk diselidiki |
| Gagal setelah DNS, belum ada data baru di VPS | Kembalikan DNS ke Vercel; matikan mode pemeliharaan Vercel. Sumber lama tetap kebenaran |
| Setelah DNS, ada data baru di VPS | Hentikan penulisan di VPS (mode pemeliharaan VPS), ekspor baris/berkas `created_at`/`updated_at` > waktu cutover secara terkontrol, baru kembalikan DNS — hanya dengan persetujuan |
| Kerusakan data VPS | Restore backup terakhir ke DB BARU + folder BARU, verifikasi, tukar |

Neon, Blob, dan proyek Vercel dipertahankan minimal 2 minggu setelah VPS stabil. Jangan pause/hapus tanpa keputusan terpisah.

## 5. Hambatan yang masih terbuka

- Akses SSH ke VPS belum terverifikasi dari laptop pengelola (17 Nov: kunci ditolak) — isolasi VPS bersama belum dapat dibuktikan.
- PR #49 (alat VPS) dan PR #50 (redirect host) belum di-merge; commit lanjutannya masih lokal.
- Ignored Build Step Vercel ikut membatalkan deploy Production dari Git; deploy dilakukan lewat CLI dari worktree bersih.
- Hostname final dan keputusan `AUTH_WAJIB` belum dikonfirmasi tertulis.
