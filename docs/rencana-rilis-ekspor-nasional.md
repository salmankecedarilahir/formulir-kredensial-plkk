# Rencana rilis ekspor nasional — BLOCKED

Dokumen ini tidak memberi izin untuk mengubah Production. Fitur pada `feat/ekspor-nasional` tetap mati secara default
(`MONITORING_EKSPOR_AKTIF=False`). Jangan aktifkan sampai verifikasi dan persetujuan selesai.

## Gerbang yang masih terbuka

1. **Runtime:** siapkan lingkungan Vercel yang benar-benar terisolasi dengan database, Blob privat, akun, secret,
   dan deployment uji tersendiri. Tidak boleh berbagi Neon/Blob Production. Tidak ada deployment ini pada sesi review.
   Ukur 1/10/20 MiB, timeout/koneksi lambat, stream terputus, pembatalan browser, pencabutan izin dan retry;
   verifikasi Content-Length, WSGI streaming, batas 60 detik, memori server/browser dan konsumsi operasi.
2. **Batas beban:** lease global dua stream dan per akun telah ditambahkan, serta percobaan inventaris invalid ikut
   dibatasi. Retry dan unduhan file berulang belum memiliki kuota byte/permintaan per job atau akun; terapkan dan uji
   kuota atomik lintas instance serta batas retry yang tidak dapat dilewati dengan membuat inventaris baru.
3. **Kelengkapan:** review eksplisit daftar field dan seluruh model/formulir bersama pemilik data; pengujian saat ini
   tidak membuktikan bahwa setiap field historis seluruh versi sudah tercakup; `ExportPDF.snapshot` belum diekspor.
   Lihat `docs/matriks-ekspor-formulir.md`. JSON formulir mengandung nilai yang
   diketik pengguna; tidak ada proses yang bisa menjamin pengguna tidak pernah mengetik secret di field formulir.
4. **Operasional:** tentukan dan setujui penjadwal harian untuk `bersihkan_inventaris_ekspor`, kepemilikan log,
   masa retensi audit, kapasitas penyimpanan audit, penanganan paket parsial dan perangkat penerima yang disetujui.
   Penghapusan audit tidak otomatis; arsip dan penghapusan harus disetujui terpisah. Inventaris berakhir pada dua jam,
   tetapi baris metadata yang sensitif hanya terhapus saat perintah pembersihan dijalankan.
5. **Regresi:** semua pengujian SQLite terpecah berhasil dengan skip yang dicatat; jalankan juga CI standar dan
   pengujian PostgreSQL pada lingkungan CI yang disetujui. Lihat hasil sesi untuk rincian dan keterbatasan.

## Urutan setelah gerbang lulus dan persetujuan pemilik

1. Buat backup Neon Production dan buktikan restore di database terisolasi, lalu catat referensi backup.
2. Push branch dan buka PR khusus; review seluruh diff terhadap main terbaru dan tunggu CI.
3. Review `monitoring.0003_ekspor_nasional` dan `monitoring.0004_slot_global_ekspor`, dependensi dan rencana migrasi terhadap skema target; terapkan hanya
   setelah disetujui. Kedua migrasi aditif membuat lima tabel baru, tanpa mengubah tabel pengajuan/dokumen.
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

Tiap ZIP maksimal 32 MiB (anggaran isi 28 MiB); satu lampiran maksimum 24 MiB, dan JSON jawaban maksimum 512 KiB.
Inventaris lebih dari 2.000 pengajuan/12.000 file/1.500 bagian harus dipecah menurut filter. Dokumen hilang,
melewati batas, atau gagal hash dicatat pada manifest dan diberi status parsial. Isi dibaca bertahap, bukan snapshot
atomik nasional. Browser tidak dapat melanjutkan setelah tab ditutup; hasil parsial tidak boleh dianggap lengkap.
