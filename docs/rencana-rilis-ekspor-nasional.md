# Rencana rilis ekspor nasional — siap deploy dengan flag OFF (aktivasi masih menunggu gerbang operasional)

Dokumen ini tidak memberi izin untuk mengubah Production. Fitur pada `feat/ekspor-nasional` tetap mati secara default
(`MONITORING_EKSPOR_AKTIF=False`). Jangan aktifkan sampai verifikasi dan persetujuan selesai.

## Gerbang yang masih terbuka

1. **Runtime:** siapkan lingkungan Vercel yang benar-benar terisolasi dengan database, Blob privat, akun, secret,
   dan deployment uji tersendiri. Tidak boleh berbagi Neon/Blob Production. Tidak ada deployment ini pada sesi review.
   Ukur 1/10/20 MiB, timeout/koneksi lambat, stream terputus, pembatalan browser, pencabutan izin dan retry;
   verifikasi Content-Length, WSGI streaming, batas 60 detik, memori server/browser dan konsumsi operasi.
2. **Batas beban:** lease maksimum dua stream global dan satu per akun. Kuota atomik lampiran: 18.000 request dan 1.024 MiB per inventaris; 24.000 request dan 1.536 MiB per akun dalam jendela tetap dua jam. Retry dan kegagalan dihitung; inventaris baru tidak mereset kuota akun. Byte adalah ukuran integral reservasi sebelum stream, bukan byte yang diterima, dan tidak dikembalikan jika terputus.
3. **Kelengkapan:** Jawaban.json berisi data terkini; Snapshot-PDF.json menyimpan proyeksi allowlist RS V1 dan Pratama per versi PDF, status pengecualian dan hash. Versi yang hilang, tidak dikenal, tidak cocok, terlalu besar atau dikecualikan membuat riwayat PARSIAL. Review cakupan dan persetujuan pemilik data masih diperlukan; teks bebas dapat mengandung rahasia.
4. **Operasional:** tentukan dan setujui penjadwal harian untuk `bersihkan_inventaris_ekspor`, kepemilikan log,
   masa retensi audit, kapasitas penyimpanan audit, penanganan paket parsial dan perangkat penerima yang disetujui.
   Penghapusan audit tidak otomatis; arsip dan penghapusan harus disetujui terpisah. Inventaris berakhir pada dua jam,
   tetapi baris metadata yang sensitif hanya terhapus saat perintah pembersihan dijalankan.
5. **Regresi:** semua pengujian SQLite terpecah berhasil dengan skip yang dicatat; jalankan juga CI standar dan
   pengujian PostgreSQL pada lingkungan CI yang disetujui. Lihat hasil sesi untuk rincian dan keterbatasan.

## Audit isolasi runtime 2026-11-21

Status: BLOCKED - RUNTIME. Tidak ada deployment uji ekspor yang dibuat atau diuji pada sesi audit ini.

- Koneksi Neon audit terbatas pada proyek formulir Production dan bersifat read-only. Cabang-cabang yang terlihat adalah induk atau turunan data induk; tidak ada yang dibuktikan kosong dan khusus uji. Jangan gunakan salinan data Production sebagai fixture.
- Daftar store Vercel menunjukkan store aplikasi formulir serta dua store yang terhubung ke proyek lain. Walaupun dua store tercatat kosong, keduanya tidak ditetapkan khusus untuk uji ekspor. Tidak ada Blob khusus ekspor yang telah dibuktikan terisolasi.
- Akun Vercel tersedia, tetapi pemakaian aktual, plan dan biaya tambahan untuk sumber daya uji belum dibuktikan. Tidak ada perubahan environment, deployment, migrasi atau izin akun Production.
- Diperlukan PostgreSQL kosong yang dapat dijangkau Vercel dengan identitas dan kredensial khusus uji, Blob private terpisah dengan token khusus, serta proyek/deployment uji terpisah dan batas biaya yang dapat diverifikasi. Tentukan resource khusus tersebut sebelum provisioning atau deployment; uji hanya data sintetis.
- Baseline lokal dari commit 06d0edc: PostgreSQL 34 tes lulus ditambah 5 tes snapshot; SQLite 34 tes lulus (4 skip) ditambah 5 tes snapshot; browser ZIP 4 lulus; Monitoring/Hapus Draft 148 lulus (16 skip); PDF/dokumen 427 lulus (3 skip). Ini bukan bukti runtime Vercel.
- Konfigurasi menetapkan maxDuration 60 detik. Dukungan streaming WSGI Django, Content-Length, pemutusan koneksi, 1/10/20 MiB, memori, CPU, keamanan dan ZIP belum diuji pada deployment terisolasi.

Referensi batas dan alternatif streaming: https://vercel.com/docs/functions/limitations dan https://vercel.com/kb/guide/how-to-bypass-vercel-body-size-limit-serverless-functions . Harga dan batas penggunaan Blob harus diperiksa terhadap penggunaan akun aktual: https://vercel.com/docs/vercel-blob/usage-and-pricing .

## Uji runtime Vercel terisolasi 2026-11-21

Status: NEEDS FIX. Lingkungan uji terpisah dibuat dan diuji hanya dengan data sintetis; Production tidak diubah.

Isolasi (terbukti, bukan dari nama saja):
- Proyek Vercel `plkk-ekspor-runtime-test-app` (baru, tanpa link Git, tanpa domain kustom, Vercel Authentication
  untuk semua URL). Env diisi manual; tidak ada impor dari Production. SSO/`AUTH_WAJIB` tidak aktif.
- Neon `plkk-ekspor-runtime-test` (store `store_duNrSY1irzgym4X9`) hanya terhubung ke proyek uji. Server melaporkan
  `neon.project_id=calm-thunder-…` dan `neon.endpoint_id=ep-ancient-dust-…`, berbeda dari Production `flat-sun-…`.
  Sebelum migrasi: schema `public` 0 tabel, `django_migrations` tidak ada, ukuran 8 MB (bukan branch/restore Production).
- Blob private `plkk-ekspor-runtime-test-blob` (`store_Evxv9eVMCNR7Zeh0`) hanya terhubung ke proyek uji. Host stream
  diturunkan dari token store; kode tidak punya fallback DB/Blob ke Production.
- Seluruh 61 migrasi diterapkan pada Neon uji (0 tertunda) (termasuk `monitoring.0003`–`0005`); data migrasi hanya backfill (no-op).
  Seed sintetis: 2 Kanwil, 3 Kantor Cabang, RS (Draft/Sedang diisi/Menunggu TTD/Selesai), Pratama, Faskes Baru, PLKB,
  pengajuan ulang, snapshot PDF historis, PDF bertanda tangan, lampiran 64 KiB/1/10/20 MiB dan satu referensi hilang.
  Izin `monitoring.ekspor_nasional` hanya untuk akun sintetis.

Hasil:
- Streaming WSGI berfungsi di Vercel walaupun lebih dari 4,5 MB: 1/10/20 MiB utuh, SHA-256 cocok, 20 MiB dalam
  ±1,3 detik (±15 MiB/s). Fungsi selesai membaca 10–20 MiB dari Blob dalam 0,17–0,25 detik, jauh di bawah 60 detik.
- **Temuan blocker:** Vercel mengirim respons stream sebagai `Transfer-Encoding: chunked` dengan `Content-Encoding: gzip`
  dan **tanpa `Content-Length`**. `requestBytes` di `static/js/monitoring-ekspor.js` mewajibkan
  `Content-Length === size`, sehingga di browser nyata setiap lampiran gagal `RESPONS_TIDAK_VALID` dan setiap ZIP
  (satu pengajuan, cabang, kanwil, nasional) berlabel PARSIAL. Jawaban.json, Snapshot-PDF.json, Ringkasan, CSV,
  manifest, testzip dan rekonsiliasi indeks tetap benar.
- Kandidat perbaikan yang sudah divalidasi di deployment uji (belum di-commit): pemeriksaan panjang header hanya bila
  header ada dan respons tidak dikompresi; integritas tetap dijaga `offset === size` dan SHA-256. Dengan kandidat ini
  semua ZIP LENGKAP dan SHA-256 cocok; satu-satunya PARSIAL adalah lampiran yang sengaja hilang (HTTP_404).

  ```js
  const panjangHeader = response.headers.get("Content-Length");
  const panjangSalah = size != null && panjangHeader !== null && !response.headers.get("Content-Encoding") && panjangHeader !== String(size);
  if (!response.headers.get("Content-Type")?.startsWith(type) || panjangSalah) {
  ```
- Keamanan lulus: CSRF (tanpa token/origin asing 403), akun tanpa izin 403, job akun/sesi lain 404, tanpa login dan
  setelah keluar dialihkan, sesi idle >30 menit ditolak, izin dicabut -> request baru 403.
- Batas lulus: kuota request/byte akun dan inventaris -> 429 + Retry-After; inventaris baru tidak mereset kuota akun;
  satu stream per akun dan dua stream global (uji serentak; satu percobaan tidak tumpang tindih di server, dibuktikan
  dari log audit); lease dilepas setelah putus/tab ditutup; retry utuh. Heap JS ±6 MiB saat ZIP 20 MiB.
- Catatan perilaku Vercel: respons dibuffer platform, sehingga pencabutan izin/pemutusan klien di tengah stream tidak
  memotong file yang sudah dibaca server, dan audit server mencatat `BYTE_TERVERIFIKASI` walau klien hanya menerima
  sebagian. Bukti penerimaan klien hanya `HASIL_BROWSER`. `bersihkan_inventaris_ekspor` berjalan di DB uji.
- Pemakaian uji: 1 pembuatan store + 10 put Blob (31,6 MiB tersimpan), 102 pembacaan Blob ±493 MiB, beberapa deployment
  uji (deployment lama sudah dihapus). Baseline akun sebelum uji: Blob 650 MB/1 GB, simple 1.128/10.000, advanced
  757/2.000, transfer 1,32/10 GB, Active CPU 2 j 47 m/4 j. Angka sesudah belum tampil di dashboard saat dicatat.
  Metrik CPU/memori per fungsi butuh Observability Plus (Pro), jadi tidak diukur.

## Uji ulang setelah perbaikan Content-Length (commit 52ef98b)

Status: perbaikan terbukti di runtime Vercel uji. Status sebelumnya (NEEDS FIX) di atas digantikan bagian ini.

- Perbaikan `static/js/monitoring-ekspor.js`: Content-Length boleh tidak ada; bila ada, hanya dibandingkan dengan
  ukuran file untuk body tanpa `Content-Encoding`. Jumlah byte diterima dan SHA-256 tetap wajib.
- Tes regresi opt-in Playwright di balik proxy loopback mirip Vercel: chunked, gzip, gzip dengan Content-Length
  terkompresi, Content-Length valid, panjang salah, terpotong, kelebihan byte, byte rusak, putus lalu retry, putus
  permanen, dan file 1/10/20 MiB. Tes ini gagal pada JS lama. `apps.monitoring` + `apps.documents` (SQLite,
  `PLKK_UJI_BROWSER=1`): 386 lulus, 10 skip. PostgreSQL tidak dijalankan ulang karena kode server tidak berubah.
- Deployment uji dengan flag ON: ZIP satu pengajuan, Kantor Cabang, Kanwil (2 bagian) dan Nasional (3 bagian) dibuat
  di Chromium nyata. Sembilan paket LENGKAP; satu PARSIAL hanya karena lampiran yang sengaja dihilangkan (HTTP_404).
  Sepuluh file nyata (1/10/20 MiB, formulir RS/Pratama, PDF bertanda tangan) cocok SHA-256 sumber; Jawaban.json,
  Snapshot-PDF.json, manifest, CSV dan rekonsiliasi indeks benar.
- Keamanan ulang 22/22: CSRF, tanpa izin, job akun/sesi lain, keluar, sesi idle, kuota request/byte akun dan
  inventaris, lease akun dan dua slot global, pencabutan izin untuk request baru. Sidik status/skor pengajuan identik
  sebelum dan sesudah uji.
- Audit memisahkan pengiriman server (`BERKAS` `BYTE_TERVERIFIKASI`) dari penerimaan browser (`HASIL_BROWSER`).
  Karena Vercel membuffer respons, pencabutan izin atau pemutusan di tengah stream tidak menarik kembali byte yang
  sudah dibaca platform.
- Deployment uji akhir: commit 52ef98b dengan flag OFF (smoke 7/7). File Blob sintetis (10 objek, 31,6 MiB) sudah
  dihapus dari store uji; Neon, proyek dan store uji dipertahankan.

## Filter tanggal operasional (commit 1eb5acb)

- Default ekspor hanya pengajuan dengan `created_at` asli >= 11 November 2026 00.00 WIB (`2026-11-10T17:00:00Z`),
  untuk RS, Pratama, Faskes Baru dan PLKB pada semua cakupan. Pengajuan ulang memakai `created_at` miliknya sendiri;
  draft lama yang diedit sesudah batas tetap dikecualikan. `updated_at`, tanggal PDF dan tanggal upload tidak dipakai.
- Checkbox "Sertakan pengajuan sebelum 11 November 2026 (data pengujian awal)" default mati, hanya nilai `on` lewat
  POST + CSRF yang diterima, tidak dapat diisi dari URL, dan tercatat di filter job, audit `INVENTARIS` dan manifest
  ZIP/indeks bersama jumlah yang dikecualikan/disertakan. Keanggotaan dibekukan dan diperiksa ulang dengan aturan sama.
- Filter hanya untuk ekspor: total nasional, rekap Kanwil/cabang, statistik, faskes unik, Hapus Draft, scoring,
  dokumen dan status tidak berubah. Tidak ada migrasi, backfill atau penghapusan data lama.
- Bukti: 10 tes baru (SQLite dan PostgreSQL 17); kontrol mutasi (filter dimatikan) menggagalkan 31 asersi; regresi
  `apps.monitoring` + `apps.documents` SQLite 396 lulus/10 skip dan `apps.monitoring` PostgreSQL 211 lulus/6 skip.
  E2E Chromium ke Vercel uji 12/12: batas 23.59/00.00/00.01 WIB, cakupan satu pengajuan, cabang, Kanwil dan nasional,
  ZIP/manifest/SHA-256/indeks, checkbox dan audit; keamanan opsi 5/5. Deployment uji akhir: 1eb5acb, flag OFF.

## Urutan setelah gerbang lulus dan persetujuan pemilik

1. Buat backup Neon Production dan buktikan restore di database terisolasi, lalu catat referensi backup.
2. Push branch dan buka PR khusus; review seluruh diff terhadap main terbaru dan tunggu CI.
3. Review `monitoring.0003_ekspor_nasional` dan `monitoring.0004_slot_global_ekspor`, serta `monitoring.0005_kuota_ekspor`, dependensi dan rencana migrasi terhadap skema target; terapkan hanya
   setelah disetujui. Ketiga migrasi aditif membuat tujuh tabel baru, tanpa mengubah tabel pengajuan/dokumen.
4. Deploy kode dengan `MONITORING_EKSPOR_AKTIF=False`; periksa login, pengisian cabang, monitoring dan Hapus Draft.
5. Provision `monitoring.ekspor_nasional` secara eksplisit hanya untuk akun yang disetujui; jangan otomatis memberi
   `plkkmonitor`. Hak `monitoring.kelola_draft` tetap terpisah dan diperlukan untuk soft-deleted.
6. Pastikan pembersihan inventaris dan retensi audit beroperasi; aktifkan flag secara terkendali setelah gerbang lulus.
   Mulai dengan cakupan terkecil yang disetujui, evaluasi manifest dan file gagal tanpa menyalin data ke tempat publik.
7. Pantau error/timeout, CPU aktif, byte keluar, operasi Blob, serta dampak pengguna cabang; hentikan bila mendekati
   ambang yang disepakati. Siapkan pembatas akses dan penanganan insiden.
8. Rollback: matikan flag atau kembalikan kode deployment; cabut izin bila diperlukan. Pertahankan tabel dan audit;
   jangan rollback migrasi dengan menghapus data atau dokumen. Verifikasi kembali alur cabang dan monitoring.

## Sifat hasil

Tiap ZIP maksimal 32 MiB (anggaran isi 28 MiB); satu lampiran maksimum 24 MiB, dan JSON jawaban maksimum 512 KiB dan proyeksi riwayat maksimum 1 MiB per pengajuan; cadangan paket 5 MiB per jawaban.
Inventaris lebih dari 2.000 pengajuan/12.000 file/1.500 bagian harus dipecah menurut filter. Dokumen hilang,
melewati batas, atau gagal hash dicatat pada manifest dan diberi status parsial. Isi dibaca bertahap, bukan snapshot
atomik nasional. Browser tidak dapat melanjutkan setelah tab ditutup; hasil parsial tidak boleh dianggap lengkap.
