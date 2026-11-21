# Rencana rilis ekspor nasional — BLOCKED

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
