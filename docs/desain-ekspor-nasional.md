# Rancangan ekspor nasional PLKK — belum siap dirilis

> Catatan historis: dokumen ini menggambarkan opsi worker dari fase awal. Implementasi pada branch fitur sekarang
> menggunakan ZIP bertahap di browser; lihat bagian **Download Semua Pengajuan (Monitoring)** pada README.

Dasar: `main` ebf0ad1 (PR #56). Dokumen ini adalah rancangan, bukan fitur yang sudah tersedia. Tidak ada ekspor Production yang dijalankan.

## Keputusan dan prasyarat

Pilih **worker privat di luar Vercel**, dengan antrean persisten di database dan hasil pada disk privat terenkripsi milik worker, diunduh melalui layanan privat terautentikasi. Ketersediaan worker, konektivitas dan kapasitasnya belum terbukti; implementasi dan rilis terblokir sampai lingkungan tersebut disetujui dan diuji. Jangan menggunakan background thread Vercel atau menyimpan arsip nasional di Blob. Server unduh harus mempunyai otorisasi yang terintegrasi dengan sesi monitoring, atau gateway privat yang memverifikasi identitas dan hak yang sama setiap kali download; token di URL tidak cukup. Akses jaringan, TLS, autentikasi antar-layanan, isolasi disk, kapasitas, retensi, dan pencabutan akses harus dibuktikan sebelum memilih implementasi gateway.

Alternatif browser: pengumpulan satu item per request dan ZIP lokal dapat menghindari satu respons besar, tetapi memerlukan protokol baru yang membatasi akses per job, implementasi streaming dari Blob hingga browser, penyimpanan lokal yang mampu di-resume, serta kompatibilitas browser yang dibuktikan. Adapter saat ini `apps/documents/storage.py:_open` memanggil `klien.get(...).content` dan membentuk `ContentFile`: ini **bukan streaming**, walaupun pemanggil menggunakan `chunks()`. Ratusan panggilan Vercel juga tetap memakai CPU/operasi dan rentan batas sesi atau browser ditutup. Tidak ada bukti di repo bahwa alternatif ini andal untuk seluruh data saat ini. Jangan menyediakan implementasi yang tampak berfungsi tetapi dapat kehilangan item atau membebani Vercel.

`vercel.json` menetapkan `maxDuration` 60 detik. Angka CPU dan Blob dalam permintaan adalah laporan pengguna, bukan hasil pengukuran ulang dari sesi ini. Worker memindahkan CPU kompresi dan disk arsip keluar Vercel dan tidak menambah salinan permanen ke Blob, tetapi pembacaan Blob tetap mengonsumsi bandwidth/operasi provider. Ukur pemakaian dan atur laju sebelum rilis.

## Alur yang harus diimplementasikan

1. Halaman monitoring hanya menampilkan menu kepada akun aktif dengan izin eksplisit `monitoring.akses_monitoring` **dan** izin baru `monitoring.ekspor_nasional`; superuser tanpa pemberian eksplisit juga ditolak. Provisioning izin dilakukan dengan perintah administratif tersendiri yang mencatat persetujuan; tidak ada pemberian otomatis ke grup, superuser, atau `plkkmonitor`.
2. Form POST dengan CSRF memvalidasi Kanwil, cabang, kategori, status, periode, draft aktif, selesai, pengajuan ulang dan lampiran. Default mencakup semua status, periode, draft aktif dan pengajuan ulang, tanpa soft-delete. Pengajuan soft-deleted hanya jika dicentang dan akun juga memiliki `monitoring.kelola_draft` secara eksplisit; validasi di server, bukan hanya UI. Jelaskan konflik filter dengan checkbox dan tolak nilai tidak valid, jangan diam-diam memperluas cakupan. Tampilkan peringatan data sensitif.
3. Tampilkan hitungan perkiraan dari database; jumlah byte lampiran dapat dijumlahkan dari `Dokumen.ukuran_byte` untuk file yang relevan, tetapi sebut sebagai estimasi parsial jika ukuran tipe file lain tidak disimpan. Jangan melakukan Blob HEAD satu per satu hanya untuk estimasi.
4. POST membuat job persisten berisi filter tervalidasi dan peminta. Audit hanya ID akun, waktu, filter nonteks, jumlah, status/hasil dan ID job; jangan memasukkan nama faskes, isi, URL, token, exception mentah atau data pribadi. Semua endpoint status, ulang, batal, dan unduh melakukan pemeriksaan izin dan kepemilikan job ulang; akses lintas akun ditolak. Gunakan POST + CSRF untuk perubahan status dan permintaan unduh; respons no-store. Hak yang dicabut harus segera menghentikan akses dan pekerjaan berikutnya.
5. Worker tunggal mengambil job dengan lease atomik, heartbeat dan idempotency key. Lease kedaluwarsa memungkinkan retry setelah crash. Batasi jumlah job aktif, bandwidth, ukuran dan durasi; mulai dengan satu worker dan satu unduhan Blob pada satu waktu. Set batas dan timeout yang nyata setelah uji beban, bukan angka yang diklaim sudah aman. Hindari transaksi panjang pada data pengajuan.
6. Bekukan **daftar anggota** pada tahap inventaris dengan satu transaksi database pendek berisolasi snapshot yang mencakup kedua sumber, menyimpan `(sumber, ID)` unik, filter, waktu inventaris dan jumlah per kategori/status/lokasi dalam tabel job privat. Jika inventaris bertahap tanpa snapshot, jangan menyebut hasil sebagai daftar tepat pada satu titik waktu; implementasi harus menjelaskan batas tersebut dan rekonsiliasi. Jangan menggunakan offset pagination atas data yang berubah. Data isi dan file dibaca kemudian tanpa lock; catat waktu pembacaan dan versi/timestamp per item serta perubahan yang terdeteksi. Ini bukan snapshot atomik isi seluruh nasional.
7. Per item, baca tabel terkait secara eksplisit, bukan serialisasi rekursif semua model atau seluruh database. Izinkan hanya field formulir yang diaudit: jangan sertakan `pemilik_browser`, session, token, password, environment, URL Blob atau FK pengguna yang tidak diperlukan. Pertahankan `null`, string kosong dan nilai belum dijawab sebagaimana tersimpan; jangan panggil operasi finalisasi atau perhitungan yang menyimpan skor. Simpan status skor dan asalnya; jika skor tidak disimpan, tandai tidak tersedia, jangan mengarang nilai.
8. Download file asli secara sequential dengan transport Blob privat yang **terbukti benar-benar streaming**, timeouts connect/read, batas byte dan retry terbatas dengan backoff. SDK yang ada tidak memenuhi syarat. Verifikasi host, hindari redirect tak tepercaya, jangan bocorkan token/URL dalam log. Hitung SHA-256 selama stream dan bandingkan dengan hash tersimpan bila tersedia. File hilang, timeout, checksum berbeda, atau rekaman hilang menjadi kegagalan eksplisit per item/dokumen dalam manifest. Jangan mengganti dokumen dengan URL.
9. Tulis ZIP ke file sementara privat, bukan RAM; nama path berasal dari komponen yang dibersihkan dan dibatasi panjangnya, ditambah ID sumber/pengajuan/dokumen yang unik. Hilangkan pemisah `/` dan `\\`, titik khusus, karakter kontrol, drive, nama Windows reserved dan trailing dot/space; tolak path absolut, `..`, duplikasi case-insensitive dan symlink. Lindungi CSV terhadap formula spreadsheet (`=`, `+`, `-`, `@`, tab/CR) tanpa mengubah `Jawaban.json` asli. Sertakan BOM UTF-8 pada CSV.
10. Gunakan ZIP per Kanwil dan pecah lagi berdasarkan batas byte/item yang terukur; jangan memecah sebuah dokumen di antara ZIP tanpa protokol yang jelas. Tentukan kebijakan file tunggal yang melampaui batas: paket tersendiri bila masih dalam batas hard disk yang aman, selain itu kegagalan eksplisit yang dapat dicoba ulang. Buat indeks/manifest induk yang merekonsiliasi seluruh bagian, termasuk Kanwil atau cabang belum terpetakan. Tidak ada batas ukuran atau jumlah terverifikasi saat ini.
11. Simpan checkpoint setelah bagian ZIP ditutup dan hash dicatat; ZIP parsial yang rusak dibuang atau dibangun ulang, bukan diasumsikan valid. Retry idempoten per bagian dengan daftar anggota tetap; nilai yang berubah saat retry ditandai dengan waktu baca baru. Publikasikan bagian hanya setelah verifikasi struktur, hash, jumlah dan hasil audit. Hasil parsial/gagal harus terlihat jelas, tidak diberi label lengkap. TTL, penghapusan aman, enkripsi at-rest, kuota disk, backup dan recovery job wajib ditetapkan operator sebelum rilis.

## Cakupan data dan rekonsiliasi

Gunakan semantik `apps/monitoring/queries.py`: `Kredensial` untuk RS, Pratama, Faskes Baru; `KredensialPLKB` terpisah. Kategori Faskes Baru didahulukan dari jenis formulir. `versi > 1` dan `nomor_pengajuan > 1` adalah pengajuan ulang. Status PLKB berasal dari `selesai` dan `revisi`, bukan field status database. Wilayah demo dikecualikan seperti monitoring; jelaskan cakupan ini pada UI. Soft-deleted dihitung terpisah. Lokasi mengikuti `apps/monitoring/kanwil.py`, termasuk cabang kosong atau lintas Kanwil sebagai **Belum terpetakan**; jangan hilangkan baris tersebut. Snapshot nama wilayah pada pengajuan dapat berbeda dari relasi master untuk filter: catat keduanya agar dapat direkonsiliasi.

Minimal inventarisasi eksplisit: identitas, legalitas, SDM, sarpras, aspek lainnya, Pratama, isi JSON PLKB; `Dokumen` beserta verifikasi yang relevan; dan file PDF hasil ekspor/bertanda tangan pada `apps/export_pdf/models.py` bila termasuk cakupan lampiran. Dokumen lama `is_current=False` masih ada; keputusan ekspor seluruh riwayat atau current harus eksplisit dan disepakati, tidak diam-diam dihilangkan. Sebelum implementasi, audit seluruh relasi dan field tiap model serta uji fixture yang mengisi setiap field; daftar ini belum membuktikan kelengkapan.

Manifest induk mencakup versi skema, job, filter, waktu inventaris/mulai/selesai, jumlah anggota aktif dan soft-deleted, daftar lengkap `(sumber, ID)` atau referensi ke manifest bagian, status tiap item, daftar bagian dan SHA-256 masing-masing. Manifest bagian memuat status masing-masing dokumen, byte, SHA-256, hash sumber jika tersedia, waktu baca dan kategori kesalahan aman. Syarat rekonsiliasi: setiap anggota inventaris muncul tepat sekali sebagai sukses, parsial, gagal atau dibatalkan; jumlah total sama dengan penjumlahan kategori tersebut. Dashboard pada waktu berbeda dapat berubah; bandingkan dengan agregasi yang dihitung pada transaksi inventaris yang sama, bukan dashboard saat unduhan selesai.

## Format

```text
PLKK-Nasional-YYYYMMDD-indeks.json
PLKK-Nasional-YYYYMMDD-KANWIL-<id>-bagian-001.zip
  Rekap-Seluruh-Pengajuan.csv
  MANIFEST.json
  BACA-SAYA.txt
  KANWIL-<nama>-<id>/KANTOR-CABANG-<nama>-<id>/
    <nama>-<sumber>-<id>/Jawaban.json
    <nama>-<sumber>-<id>/Ringkasan.html
    <nama>-<sumber>-<id>/Lampiran/<nama>-<id>.<ext>
```

HTML draft offline harus meng-escape semua isi, tanpa script atau resource eksternal, menampilkan nilai kosong sebagai belum tersedia dan tidak mengubah status. PDF final yang sudah tersimpan dapat disertakan sebagai dokumen asli; jangan mengklaim HTML ringkasan sebagai formulir PDF resmi. Setiap bagian harus menyatakan bahwa ia hanya satu bagian dari keseluruhan, dan semua bagian harus diperiksa bersama indeks.

## Gerbang sebelum rilis

- Sediakan worker dan gateway privat nyata; verifikasi identitas, penyimpanan terenkripsi, rotasi rahasia, batas akses Neon/Blob, monitoring, retensi dan pemulihan.
- Implementasikan model job/anggota/audit dan migrasi, izin eksplisit serta provisioning terpisah; tidak ada migrasi atau perubahan role dalam rancangan ini.
- Uji dataset sintetis terisolasi pada PostgreSQL dan SQLite: semua kategori/status, filter, soft-delete dan pengajuan ulang; kelengkapan seluruh field; kehilangan/korupsi file, timeout, retry/crash, resume, idempotensi, integritas byte, manifest dan rekonsiliasi.
- Uji izin eksplisit termasuk superuser dan pencabutan, CSRF, isolasi job/pengguna, path traversal/ZIP injection, formula CSV, keamanan penyimpanan dan audit tanpa isi sensitif.
- Uji beban sintetis mewakili ratusan pengajuan serta file besar; ukur memori, CPU, waktu, operasi Blob dan dampak transaksi cabang, lalu tentukan batas operasional. Jalankan regresi monitoring/Hapus Draft, Django check, `makemigrations --check` dan `git diff --check`.
- Verifikasi deployment Production setelah login dengan akun yang berwenang dan rencanakan preview terisolasi; jangan menggunakan data atau dokumen Production untuk uji.
