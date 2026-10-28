# PLKB — screenshot UAT lokal

Seluruh nama, alamat, kontak, Kanwil/Kantor, dan hasil pada gambar adalah **data sintetis lokal**.
Tidak ada sesi, cookie, dokumen, atau data Production pada gambar ini.

- [Buat Kredensial PLKB — desktop](buat-desktop.png)
- [Pengisian PLKB — mobile](formulir-mobile.png)
- [Hasil PLKB — desktop](hasil-desktop.png)
- [Hasil PLKB — mobile](hasil-mobile.png)
- [PDF — halaman pertama](pdf-halaman-1.png)
- [PDF — rekap dan pengesahan](pdf-halaman-4.png)

Diambil dengan `scripts/plkb_uat.py` pada Chromium; uji overflow dilakukan pada lebar 320, 390, 768, dan 1440 px
untuk halaman pembuatan, pengisian, dan hasil. PDF sintetis berjumlah empat halaman, dihitung dari jawaban maksimum
(242/242, 100,00%, A). Ruang tanda tangan tetap kosong.

Inventaris lengkap sel, pilihan, bobot, rumus teks, dan temuan sumber: [PLKB.md](../../PLKB.md).
