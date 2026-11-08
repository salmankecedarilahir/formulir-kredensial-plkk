# Revisi mentor - November 2026

Sumber: rapat revisi dengan mentor (Bu Linda) sebelum presentasi diklat. Tahap 1-5 dikerjakan; tahap 6 (format
Klinik/Puskesmas/Praktik Dokter Bersama setara RS) menyusul setelah PKS.

## Tahap 1 - Teks pelengkap

Kalimat keterangan yang tidak dibutuhkan pengguna dihapus dari halaman Identitas, Legalitas, SDM, Sarana &
Prasarana, Aspek Lainnya, Review, Dokumen Akhir/Arsip, serta formulir dan hasil Pratama/PLKB. Yang dipertahankan:
judul, label isian, pesan galat, dan catatan "Legalitas adalah prasyarat ... pembagi 319" pada Review.

- PDF resmi: footer tiap halaman hanya "Halaman X dari Y" (versi/waktu export tetap di metadata dan arsip).
- Daftar Lampiran: judul + nama faskes/periode + tabel; kalimat "dilampirkan tanpa perubahan" dan catatan
  "versi lama tidak dilampirkan" dihapus.
- Dokumen Akhir/Arsip: alur tanda tangan ditulis ulang menjadi empat langkah bernomor.

## Tahap 2 - Tombol dan tata letak

- Satu tombol **Simpan** di setiap tahap (RS, Pratama, PLKB). Isian lengkap -> disimpan lengkap lalu lanjut ke tahap
  berikutnya; belum lengkap -> disimpan sebagai draft dan halaman tampil lagi dengan isian yang kurang ditandai.
  Aksi lama (`simpan_draft`/`simpan_lanjut`, `draft`/`selesai`) tetap diterima server.
- Simpan otomatis: pilihan Ya/Tidak yang belum disimpan disimpan sebagai draft (tanpa pesan) sebelum upload atau
  konfirmasi dokumen dikirim, sehingga tidak hilang (`static/js/formulir.js`).
- Tombol **Ya semua / Tidak semua** (atau Ada/Tidak) muncul otomatis pada kelompok yang semua butirnya berpilihan
  sama. Kelompok berpilihan campuran (mis. Bangunan) tidak diberi tombol.
- Pilihan per butir ditampilkan menyamping (satu baris, membungkus di layar sempit).

## Tahap 3 - Bukti jawaban Ya (tanpa OCR)

- Legalitas butir 3 (NPWP) dan 4 (Peserta BPJS Ketenagakerjaan), serta lima sertifikasi SDM (Hiperkes, AK3, ACLS,
  ATLS, BTLS): saat dijawab Ya muncul kolom upload; saat Tidak, kolom disembunyikan.
- File disimpan apa adanya (satu file current per jenis; upload ulang menggantikan, file lama tetap tersimpan),
  tidak di-OCR, dan dilampirkan pada PDF export.
- Simpan lengkap menolak jawaban Ya tanpa file. Draft boleh. Hanya alur SDM input jumlah (credential baru); alur
  daftar dokter lama tidak diubah.

## Tahap 4 - Pengesahan

- Isian Kab/Kota, tanggal, nama dan jabatan Tim Penilai, nama Kepala Kantor Cabang ada di halaman Identitas.
- PDF RS: placeholder template "(Nama Kab/Kota, tanggal)", "(Nama Tim Penilai)", "Jabatan", dan
  "(Nama Kepala Kantor Cabang)" selalu dihapus dari salinan halaman 4; isian yang diisi dicetak, yang kosong
  dibiarkan kosong untuk ditulis tangan. Jabatan resmi "Kepala" tetap. Pratama/PLKB: sama (tanpa placeholder).
- Tidak memerlukan meterai.

## Tahap 5 - SIP satuan -> Rekap SIP Dokter -> jumlah dokter

Alur (credential yang memakai input jumlah):

1. Legalitas butir 2: upload satu PDF berisi banyak SIP (satu SIP per halaman; boleh lebih dari satu file).
2. Setiap halaman dibaca: text layer PDF bila ada, OCR hanya untuk halaman scan. Pembacaan bertahap mengikuti batas
   waktu server (`OCR_BATAS_WAKTU_TOTAL_DETIK`, 25 detik di lokal) dan dilanjutkan otomatis di browser sampai
   selesai. Teks per halaman tersimpan di `HasilEkstraksi` (append-only, parser `sip_halaman/v1`).
3. Halaman yang memuat nama dokter / nomor SIP menjadi baris **Rekap SIP Dokter** (`sdm.DokterRekapSIP`): nama,
   jenis dokter (saran dari gelar: dr. = umum, Sp.PD = penyakit dalam, drg. = gigi/lainnya, Sp.A/Sp.OG = spesialis
   lain), nomor SIP, berlaku sampai. Halaman tanpa data dicatat nomornya.
4. Di Aspek SDM bagian A, tabel rekap dapat dikoreksi, dihapus, dan ditambah baris manual.
5. Alternatif: upload rekap sendiri. Excel (.xlsx; kolom Nama, Nomor SIP, Berlaku sampai, Spesialisasi dikenali dari
   judul kolom) **menggantikan seluruh tabel**; PDF/gambar disimpan sebagai lampiran dan jumlah diisi manual.
6. **Konfirmasi rekap & isi jumlah dokter**: setiap baris wajib bernama dan berjenis; jumlah dokter umum dan 17
   spesialis resmi terisi dari rekap (tetap dapat diubah). Setiap perubahan baris mengosongkan konfirmasi.
7. Simpan lengkap SDM mewajibkan rekap dikonfirmasi (atau, tanpa baris rekap, file rekap terupload seperti
   sebelumnya). Legalitas butir 2 Ya didasarkan pada rekap yang dikonfirmasi dengan minimal satu SIP yang masih
   berlaku; semua SIP kedaluwarsa -> Ya ditolak. SIP lama yang sudah terverifikasi per dokumen tetap sah.
8. Lampiran PDF memuat tabel "Rekap SIP Dokter" yang dibuat dari baris rekap; file Excel tidak digabung.

Data rekap (nama, nomor SIP, masa berlaku per faskes) disiapkan untuk master dokter verifikasi klaim berikutnya.

## Migrasi

- `documents.0007_bukti_dan_rekap_excel`: jenis dokumen bukti, tipe file XLSX, constraint satu bukti current.
- `sdm.0004_rekap_sip_dokter`: model `DokterRekapSIP` + `AspekSDM.rekap_dikonfirmasi_pada/oleh`.
- Bergantung pada `kredensial.0009_pengesahan_rs` (pengesahan RS).

Semua aditif; data lama tidak diubah. Production memerlukan migrasi sebelum kode baru aktif.
