# Usulan PR25

Title: **Integrasikan Formulir Pratama berbasis workbook dengan routing klasifikasi faskes**

Base: `feat/klasifikasi-jenis-faskes` (`cf7fc3686cbfb8eced5d218ea783de5dcc9299db`)

Empat jenis faskes Pratama yang telah diverifikasi kini memakai satu formulir melalui alur pemilihan master faskes existing. Backend menyimpan tipe formulir/snapshot jenis, memisahkan jawaban serta skor Pratama dari RS, dan menolak akses silang endpoint. Workbook memetakan 38 butir skor, lima legalitas dan identitas; maksimum 140 terverifikasi. Label kosong C91 ditampilkan eksplisit.

Tersedia launcher demo SQLite/storage disposable, enam master dan tujuh histori sintetis awal, serta hasil HTTP/browser end-to-end. Dua migration baru hanya diuji lokal. Flag Pratama baru default OFF dan membutuhkan flag klasifikasi; otorisasi perubahan klasifikasi PR24 tetap dipertahankan.

Validation: full suite 1.419 PASS, 0 FAIL/ERROR, 19 SKIP; focused Pratama 34 PASS; system/migration/dependency checks PASS. Preservasi 4.401/7 diuji pada fixture sintetis, bukan Production. Lihat [hasil validasi](PR25-VALIDATION.md) dan [demo mentor](PR25-DEMO-PRATAMA.md).

Release limits: tidak ada migration/deployment Neon/Vercel atau merge. PostgreSQL concurrency PR25, konfirmasi label C91, dan otorisasi rilis terpisah diperlukan sebelum Production. PDF resmi, OCR/verifikasi dokumen, tanda tangan dan penghapusan Pratama belum tersedia.

Dokumen ini hanya usulan PR. Finalisasi disiapkan untuk commit lokal pada branch PR25; tidak membuat PR remote atau melakukan push.
