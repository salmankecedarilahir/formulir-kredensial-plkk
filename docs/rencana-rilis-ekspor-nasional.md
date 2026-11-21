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

## Audit isolasi runtime 2026-11-21

Status: BLOCKED - RUNTIME. Tidak ada deployment uji ekspor yang dibuat atau diuji pada sesi audit ini.

- Koneksi Neon audit terbatas pada proyek formulir Production dan bersifat read-only. Cabang-cabang yang terlihat adalah induk atau turunan data induk; tidak ada yang dibuktikan kosong dan khusus uji. Jangan gunakan salinan data Production sebagai fixture.
- Daftar store Vercel menunjukkan store aplikasi formulir serta dua store yang terhubung ke proyek lain. Walaupun dua store tercatat kosong, keduanya tidak ditetapkan khusus untuk uji ekspor. Tidak ada Blob khusus ekspor yang telah dibuktikan terisolasi.
- Akun Vercel tersedia, tetapi pemakaian aktual, plan dan biaya tambahan untuk sumber daya uji belum dibuktikan. Tidak ada perubahan environment, deployment, migrasi atau izin akun Production.
- Diperlukan PostgreSQL kosong yang dapat dijangkau Vercel dengan identitas dan kredensial khusus uji, Blob private terpisah dengan token khusus, serta proyek/deployment uji terpisah dan batas biaya yang dapat diverifikasi. Tentukan resource khusus tersebut sebelum provisioning atau deployment; uji hanya data sintetis.
- Baseline lokal dari commit 06d0edc: PostgreSQL 34 tes lulus ditambah 5 tes snapshot; SQLite 34 tes lulus (4 skip) ditambah 5 tes snapshot; browser ZIP 4 lulus; Monitoring/Hapus Draft 148 lulus (16 skip); PDF/dokumen 427 lulus (3 skip). Ini bukan bukti runtime Vercel.
- Konfigurasi menetapkan maxDuration 60 detik. Dukungan streaming WSGI Django, Content-Length, pemutusan koneksi, 1/10/20 MiB, memori, CPU, keamanan dan ZIP belum diuji pada deployment terisolasi.

Referensi batas dan alternatif streaming: https://vercel.com/docs/functions/limitations dan https://vercel.com/kb/guide/how-to-bypass-vercel-body-size-limit-serverless-functions . Harga dan batas penggunaan Blob harus diperiksa terhadap penggunaan akun aktual: https://vercel.com/docs/vercel-blob/usage-and-pricing .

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
