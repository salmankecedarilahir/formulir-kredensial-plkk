# Matriks audit ekspor — menunggu persetujuan pemilik data

Matriks ini membandingkan kode dan migrasi, bukan data Production; ini bukan persetujuan pemilik data dan bukan bukti
semua variasi historis telah diuji. Sumber izin dan daftar field ada di `apps/monitoring/ekspor_data.py`.

| Jenis / data | Sumber tersimpan | Ekspor saat ini | Keterbatasan |
|---|---|---|---|
| RS dan Faskes Baru RS | `Kredensial`, `IdentitasPLKK`, `IdentitasPemilik`, `AspekLegalitas` | Metadata inventaris; field identitas dan legalitas pada allowlist | Metadata lokasi mengikuti master saat inventaris; isi dibaca belakangan. |
| SDM RS lama | `AspekSDM`, `KandidatDokter`, `VerifikasiDaftarDokter`, `DokterTerverifikasi` | Field allowlist, termasuk nilai aspek tersimpan | Field baru tidak otomatis masuk allowlist; membutuhkan review saat skema berubah. |
| Rekap SIP / SDM RS baru | `DokterRekapSIP`, `AspekSDM`, `Dokumen`, `VerifikasiDokumen` | Baris SIP, nilai tersimpan, file dan metadata | Maksimum 1.000 baris per tabel serta 512 KiB jawaban; lebih besar gagal eksplisit. |
| Sarpras dan aspek lain RS | `AspekSarpras`, `AspekLainnya` | Jawaban dan skor aspek tersimpan | Tidak menghitung ulang nilai atau finalisasi. |
| Pratama dan Faskes Baru Pratama | `FormulirPratama` | `identitas`, `jawaban`, versi katalog, revisi, selesai | JSON bebas disalin apa adanya; nilai aktual tidak direkayasa. |
| PLKB | `KredensialPLKB` | `identitas`, `jawaban`, versi katalog, revisi dan status | Skor tidak dihitung ulang; ditandai tidak disimpan. |
| Histori skor dan dokumen akhir | ExportPDF, PDFBertandaTangan | Nilai tersimpan, PDF dan proyeksi allowlist snapshot RS V1 serta Pratama per versi dalam Snapshot-PDF.json | Versi kosong, skema tidak dikenal, referensi tidak cocok, ukuran berlebih dan field dikecualikan dicatat; riwayat tidak lengkap berstatus PARSIAL. |
| Lampiran / legalitas | `Dokumen`, `VerifikasiDokumen` | Dokumen current dan diganti, SHA-256, metadata, verifikasi | `HasilEkstraksi` lengkap tidak diekspor; beberapa nilai OCR ada pada `nilai_ekstraksi` verifikasi. File hilang dicatat sebagai gagal. |
| Pengajuan ulang | `versi`, `nomor_pengajuan` | Baris dan folder terpisah berdasarkan sumber + ID | Lihat manifest induk dan bagian lanjutan untuk seluruh lampiran. |

Tidak diekspor: field penyimpanan internal `file`, `pemilik_browser`, relasi akun, username pembuat PDF, cookie, token,
password, secret server dan URL Blob. Namun isi JSON atau kolom teks bebas dapat saja mengandung data rahasia yang
pernah diketik pengguna: tidak ada filter otomatis yang menjamin isi bebas bersih tanpa menghilangkan isian secara
diam-diam. Perlakukan paket sebagai data sensitif. Proyeksi snapshot menggunakan allowlist; field internal dan field yang tidak dikenal dikecualikan dan dihitung. Review pemilik data atas cakupan historis tetap diperlukan.
