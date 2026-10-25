# Mapping workbook Formulir Pratama ? PR25

Sumber: `formulir-kredensialing-2025-puskes-klinik.xlsx`, sheet `PLKK Pratama`.

SHA-256 workbook: `0ddde4ddb591d9df9ca08037f3fe3fcfebb4740ee35bcfbac44ddcd9bac76548`.

Seluruh 356 sel berisi nilai, semua pilihan, koordinat, kelompok dan bobot disimpan di `apps/pratama/workbook.json`. Workbook dibaca seluruhnya: satu sheet, 882 baris ? 26 kolom; sel berisi berhenti pada baris 149. Tidak ada formula sel, data validation Excel, atau aturan format wajib. Merged cells diperiksa saat pemetaan.

Pemeriksaan tambahan: tidak ada sheet/baris/kolom tersembunyi, defined names, komentar, gambar, chart, drawing/VML/control parts atau external links. Tidak ditemukan aturan tambahan di luar sel.

## Identitas

| Sumber | Field | Label | Validasi aplikasi |
|---|---|---|---|
| C5:E5 | snapshot nama | Nama | Dari master; tidak dapat diubah di formulir |
| C12:E15 | snapshot jenis | Jenis | Empat pilihan sumber; mengikuti klasifikasi terverifikasi |
| C6:E7 | `alamat` | Alamat | Teks maks. 2.000 karakter; wajib hanya saat simpan lengkap |
| C8:E8 | `kode_pos` | Kode Pos | Teks maks. 255 karakter; wajib hanya saat simpan lengkap |
| C9:E9 | `nomor_telepon` | Nomor Telepon | Teks maks. 255 karakter; wajib hanya saat simpan lengkap |
| C10:E10 | `email` | Alamat e-mail | Email valid, maks. 254 karakter; wajib hanya saat simpan lengkap |
| C11:E11 | `npwp` | NPWP | Teks maks. 255 karakter; wajib hanya saat simpan lengkap |
| C16:E18 | `status_kepemilikan` | Status Kepemilikan | Pemerintah pusat / Pemerintah daerah / Swasta; wajib hanya saat simpan lengkap |
| C19:E19 | `dokter_penanggung_jawab` | Nama dokter penanggung jawab | Teks maks. 255 karakter; wajib hanya saat simpan lengkap |
| C20:E20 | `telepon_dokter` | Nomor telepon dokter penanggung jawab | Teks maks. 255 karakter; wajib hanya saat simpan lengkap |
| C23:E23 | `nama_pemilik` | Nama Pemilik/Pimpinan | Teks maks. 255 karakter; wajib hanya saat simpan lengkap |
| C24:E24 | `telepon_pemilik` | Nomor Telepon/Handphone Pemilik | Teks maks. 255 karakter; wajib hanya saat simpan lengkap |
| C25:E25 | `email_pemilik` | Alamat e-mail Pemilik | Email valid, maks. 254 karakter; wajib hanya saat simpan lengkap |

Kode pos/telepon/NPWP disimpan sebagai teks, menjaga nol di awal. Workbook tidak menentukan pola nomor; tidak ditambahkan aturan angka panjang tetap. Alamat C6 dan C7 disimpan sebagai satu teks multi-baris.

## A. Legalitas

| Sumber | Field | Pertanyaan | Pilihan / skor |
|---|---|---|---|
| B28:E28 | `legalitas_28` | Surat Izin Operasional | Ya / Tidak; tanpa skor |
| B29:E29 | `legalitas_29` | Surat Izin Praktik (SIP) | Ya / Tidak; tanpa skor |
| B30:E30 | `legalitas_30` | Nomor Pokok Wajib Pajak (NPWP) | Ya / Tidak; tanpa skor |
| B31:E31 | `legalitas_31` | Pekerja terdaftar sebagai Peserta BPJS Ketenagakerjaan | Ya / Tidak; tanpa skor |
| B32:E32 | `legalitas_32` | Memiliki dokter yang menjadi penanggung jawab pelayanan BPJS Ketenagakerjaan | Ya / Tidak; tanpa skor |

## B. Aspek Sumber Daya Manusia

Maksimum 8; bobot 4.

| Sumber | Field | Kelompok / pertanyaan | Semua pilihan ? skor |
|---|---|---|---|
| B37:E38 | `sdm_37` | Tenaga kesehatan: Dokter umum | 1 ? 0 (C37:D37); > 1 ? 1 (C38:D38) |
| B39:E40 | `sdm_39` | Tenaga kesehatan: Dokter spesialis | Tidak ? 0 (C39:D39); Ada ? 2 (C40:D40) |
| B41:E42 | `sdm_41` | Tenaga kesehatan: Apoteker | Tidak ? 0 (C41:D41); Ada ? 1 (C42:D42) |
| B43:E44 | `sdm_43` | Tenaga kesehatan: Perawat | Tidak ? 0 (C43:D43); Ada ? 1 (C44:D44) |
| B46:E47 | `sdm_46` | Tenaga lainnya: Tenaga adminsitrasi | Tidak ? 0 (C46:D46); Ya ? 1 (C47:D47) |
| B48:E49 | `sdm_48` | Tenaga lainnya: Tenaga keamanan | Tidak ? 0 (C48:D48); Ya ? 1 (C49:D49) |
| B50:E51 | `sdm_50` | Tenaga lainnya: Tenaga kebersihan | Tidak ? 0 (C50:D50); Ya ? 1 (C51:D51) |

## C. Aspek Sarana dan Prasarana

Maksimum 28; bobot 3.

| Sumber | Field | Kelompok / pertanyaan | Semua pilihan ? skor |
|---|---|---|---|
| B57:E58 | `sarpras_57` | Bangunan: Kepemilikan | Sewa/Pinjam Pakai ? 0 (C57:D57); Milik ? 1 (C58:D58) |
| B59:E60 | `sarpras_59` | Bangunan: Berada di jalan utama | Tidak ? 0 (C59:D59); Ya ? 1 (C60:D60) |
| B61:E62 | `sarpras_61` | Bangunan: Akses jalan | Satu arah ? 0 (C61:D61); Dua arah ? 1 (C62:D62) |
| B63:E64 | `sarpras_63` | Bangunan: Dilewati kendaran umum | Tidak ? 0 (C63:D63); Ya ? 1 (C64:D64) |
| B65:E68 | `sarpras_65` | Bangunan: Tempat parkir | Tidak ada ? 0 (C65:D65); Ada untuk kendaraan roda dua ? 1 (C66:D66); Ada untuk kendaraan roda empat ? 1 (C67:D67); Ada untuk kendaraan roda dua dan empat ? 2 (C68:D68) |
| B69:E70 | `sarpras_69` | Bangunan: Sarana air bersih | Tidak ? 0 (C69:D69); Ya ? 1 (C70:D70) |
| B71:E72 | `sarpras_71` | Bangunan: Genset | Tidak ? 0 (C71:D71); Ya ? 1 (C72:D72) |
| B74:E75 | `sarpras_74` | Ruangan beserta prasarana: Ruang pendaftaran | Tidak ? 0 (C74:D74); Ya ? 1 (C75:D75) |
| B76:E77 | `sarpras_76` | Ruangan beserta prasarana: Ruang pemeriksaan umum | Tidak ? 0 (C76:D76); Ya ? 2 (C77:D77) |
| B78:E79 | `sarpras_78` | Ruangan beserta prasarana: Ruang tindakan (umum dan emergensi) | Tidak ? 0 (C78:D78); Ya ? 2 (C79:D79) |
| B80:E81 | `sarpras_80` | Ruangan beserta prasarana: Ruang rawat inap | Tidak ? 0 (C80:D80); Ya ? 1 (C81:D81) |
| B82:E83 | `sarpras_82` | Ruangan beserta prasarana: Ruang apotek/farmasi | Tidak ? 0 (C82:D82); Ya ? 1 (C83:D83) |
| B84:E85 | `sarpras_84` | Ruangan beserta prasarana: Ruang adminitrasi dan manajemen | Tidak ? 0 (C84:D84); Ya ? 1 (C85:D85) |
| B86:E87 | `sarpras_86` | Ruangan beserta prasarana: Toilet pasien | Tidak ? 0 (C86:D86); Ya ? 1 (C87:D87) |
| B89:E90 | `sarpras_89` | Prasarana di ruang tunggu: Dispenser/air mineral | Tidak ? 0 (C89:D89); Ya ? 1 (C90:D90) |
| B91:E92 | `sarpras_91` | Prasarana di ruang tunggu: Pendingin ruangan | [LABEL KOSONG C91] ? 0 (C91:D91); Ya ? 1 (C92:D92) |
| B93:E94 | `sarpras_93` | Prasarana di ruang tunggu: Tempat sampah | Tidak ? 0 (C93:D93); Ya ? 1 (C94:D94) |
| B95:E96 | `sarpras_95` | Prasarana di ruang tunggu: Televisi | Tidak ? 0 (C95:D95); Ya ? 1 (C96:D96) |
| B97:E98 | `sarpras_97` | Prasarana di ruang tunggu: Koran dan/atau majalah | Tidak ? 0 (C97:D97); Ya ? 1 (C98:D98) |
| B99:E100 | `sarpras_99` | Prasarana di ruang tunggu: Sistem antrian | Tidak ? 0 (C99:D99); Ya ? 1 (C100:D100) |
| B101:E102 | `sarpras_101` | Prasarana di ruang tunggu: Sistem kepuasaan pelayanan | Tidak ? 0 (C101:D101); Ya ? 1 (C102:D102) |
| B103:E104 | `sarpras_103` | Prasarana di ruang tunggu: Jaringan internet (WIFI) | Tidak ? 0 (C103:D103); Ya ? 1 (C104:D104) |
| B105:E106 | `sarpras_105` | Prasarana di ruang tunggu: Kursi Tunggu | Tidak ? 0 (C105:D105); Ya ? 1 (C106:D106) |
| B107:E108 | `sarpras_107` | Prasarana di ruang tunggu: Tempat Penyimpanan Rekam Medis | Tidak ? 0 (C107:D107); Ya ? 1 (C108:D108) |
| B109:E110 | `sarpras_109` | Prasarana di ruang tunggu: Alat Pemadam Api Ringan (APAR) | Tidak ? 0 (C109:D109); Ya ? 1 (C110:D110) |

## D. Aspek Lainnya

Maksimum 12; bobot 2.

| Sumber | Field | Kelompok / pertanyaan | Semua pilihan ? skor |
|---|---|---|---|
| B114:E115 | `lainnya_114` | Aspek lainnya: Standar pelayanan | Tidak ? 0 (C114:D114); Ya ? 2 (C115:D115) |
| B116:E117 | `lainnya_116` | Aspek lainnya: Prosedur administrasi dan pelaporan | Tidak ? 0 (C116:D116); Ya ? 2 (C117:D117) |
| B118:E119 | `lainnya_118` | Aspek lainnya: Kesediaan menggunakan aplikasi PLKK | Tidak ? 0 (C118:D118); Ya ? 2 (C119:D119) |
| B120:E121 | `lainnya_120` | Aspek lainnya: Kesediaan memasang logo PLKK dan media informasi | Tidak ? 0 (C120:D120); Ya ? 2 (C121:D121) |
| B122:E123 | `lainnya_122` | Aspek lainnya: Jumlah hari operasional | < 6 hari seminggu ? 1 (C122:D122); 6 - 7 hari seminggu ? 2 (C123:D123) |
| B124:E125 | `lainnya_124` | Aspek lainnya: Jam operasional | < 12 jam per hari ? 1 (C124:D124); 12 - 24 jam per hari ? 2 (C125:D125) |

## Rekap dan kategori

- E52, E111, E126: nilai aspek a/b/c (sel output kosong pada workbook).
- C130:E132: nilai aspek ? bobot 4/3/2, teks rumus pada E129.
- A133:E133: total nilai akhir.
- A135:E135: `(a ? 4 + b ? 3 + c ? 2) / 140 ? 100%`.
- Maksimum terverifikasi: `8?4 + 28?3 + 12?2 = 140`.
- B138:C140: A >75%; B 50?75% inklusif; C <50%.
- Kategori dihitung dengan pecahan eksak, sebelum pembulatan tampilan dua desimal.
- Minimum semua pilihan rendah adalah 4, bukan 0: hari dan jam operasional masing-masing minimal skor 1.
- Lima legalitas tidak memiliki bobot. Sumber tidak menentukan bahwa jawaban Tidak otomatis menggugurkan atau mengubah skor; aplikasi tidak mengarang aturan tersebut.

## Pengesahan

| Sumber | Field | Label | Validasi aplikasi |
|---|---|---|---|
| B142 | `kota_penilaian` | Nama Kab/Kota | Teks maks. 255 karakter; opsional |
| B142 | `tanggal_penilaian` | Tanggal penilaian | Tanggal kalender valid; opsional |
| B148 | `tim_penilai` | Nama Tim Penilai | Teks maks. 255 karakter; opsional |
| B149 | `jabatan_tim` | Jabatan Tim Penilai | Teks maks. 255 karakter; opsional |
| D148:E148 | `kepala_kantor` | Nama Kepala Kantor Cabang | Teks maks. 255 karakter; opsional |

B143/D143: Tim Penilai / Menyetujui; D149:E149: jabatan Kepala ditampilkan sebagai label tetap. Belum ada tanda tangan digital atau PDF resmi Pratama.

## Kekosongan sumber dan kebijakan aplikasi

- C91 kosong, D91 = 0, C92 = Ya, D92 = 1. Opsi 0 dapat dipilih dengan peringatan eksplisit **label sumber kosong**. Tidak diberi label Tidak atau inferensi lain. Label membutuhkan konfirmasi pemilik workbook. Angka skornya tidak ambigu.
- Tanda wajib untuk identitas, legalitas dan 38 butir penilaian adalah kebijakan kelengkapan aplikasi, bukan validasi Excel. Draft boleh parsial; hasil akhir numerik tidak dibuat bila ada butir skor kosong.
- Semua 38 pilihan penilaian disimpan sebagai kode baris sumber (`r37`, dst.); legalitas sebagai YA/TIDAK. Skor tidak diterima dari browser.
- Satu formulir dan katalog untuk Klinik, Pusat kesehatan masyarakat, Balai pengobatan, dan Praktik dokter bersama.
- Hasil menyimpan versi katalog. Katalog berbeda menolak edit/rescoring otomatis, sehingga definisi skor historis tidak berganti diam-diam.
- Data identitas dan jawaban Pratama terpisah dari IdentitasPLKK, aspek-aspek dan scoring RS.
- Tidak ada data migration/reklasifikasi master. Migration hanya menambahkan penanda formulir/snapshot (existing = RS/kosong) dan tabel Pratama.
