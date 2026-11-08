# Revisi mentor - November 2026

Sumber: rapat revisi dengan mentor (Bu Linda) sebelum presentasi diklat. Tahap 1-5: PR #43. Tahap 6 (format
Klinik/Puskesmas/Praktik Dokter Bersama setara RS): branch `feat/revisi-mentor-tahap6`, di atas PR #43.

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

## Tahap 6 - Formulir Pratama setara RS

"Prinsipnya sama, cuma narasinya beda": Formulir Pratama (Klinik, Puskesmas, Balai Pengobatan, Praktik Dokter Bersama)
memakai dokumen dan Rekap SIP Dokter yang sama dengan RS, sebatas butir yang ada di formulir Pratama
(`apps/pratama/dokumen.py`). Formulir tetap satu halaman.

| Butir Pratama | Dokumen | Syarat jawaban Ya (Simpan lengkap) |
|---|---|---|
| 1 Surat Izin Operasional | upload + baca teks/OCR + konfirmasi (kartu dokumen sama dengan RS) | izin terverifikasi dan masih berlaku; izin kedaluwarsa -> Ya ditolak juga saat draft |
| 2 SIP | satu PDF boleh berisi banyak SIP, dibaca per halaman -> Rekap SIP Dokter | rekap dikonfirmasi dengan minimal satu SIP berlaku |
| 3 NPWP, 4 BPJS Ketenagakerjaan | upload bukti tanpa OCR, tampil saat Ya | ada file |
| 5 Dokter penanggung jawab | tidak ada (formulir sumber tidak meminta dokumen) | - |

- Tabel Rekap SIP Dokter tampil sebelum Aspek SDM (template bersama `sdm/_rekap_sip.html`): koreksi/tambah/hapus baris,
  upload Excel (menggantikan tabel) atau PDF rekap. **Konfirmasi rekap & isi butir dokter** mengisi butir Dokter umum
  (1 / > 1) dan Dokter spesialis (Tidak / Ada); rekap tanpa dokter umum tidak mengisi butir Dokter umum (tidak ada pilihan
  0). Dokter gigi/lainnya tidak dihitung. Jawaban tetap dapat diubah. Status konfirmasi disimpan di
  `FormulirPratama.rekap_dikonfirmasi_pada/oleh`; perubahan baris mengosongkannya.
- Pilihan yang belum disimpan ikut tersimpan otomatis (draft) sebelum upload/konfirmasi, seperti RS.
- PDF Pratama: bila ada dokumen atau rekap, setelah formulir ada Daftar Lampiran + tabel Rekap SIP Dokter + dokumen
  asli (susunan sama dengan RS). PDF ditolak bila jawaban Ya tersimpan tidak lagi didukung dokumen.
- Halaman Hasil menampilkan daftar dokumen pendukung. Sertifikasi SDM (Hiperkes, AK3, ACLS, ATLS, BTLS) tidak ada di
  formulir Pratama, jadi upload buktinya ditolak (404) untuk kredensial Pratama. PLKB tidak diubah.
- Aksi dokumen kredensial Pratama hanya berjalan selama formulirnya dapat diedit (saklar Pratama aktif, klasifikasi
  konsisten, status belum final); unduh dokumen tetap tersedia.
- Draft Pratama lama yang sudah menjawab Ya tanpa dokumen tetap tersimpan, tetapi Simpan lengkap dan PDF meminta dokumen.

## Migrasi

- `documents.0007_bukti_dan_rekap_excel`: jenis dokumen bukti, tipe file XLSX, constraint satu bukti current.
- `sdm.0004_rekap_sip_dokter`: model `DokterRekapSIP` + `AspekSDM.rekap_dikonfirmasi_pada/oleh`.
- Bergantung pada `kredensial.0009_pengesahan_rs` (pengesahan RS).
- Tahap 6: `pratama.0002_rekap_sip_dikonfirmasi` (2 kolom nullable di `FormulirPratama`). Ikut dijalankan bila Tahap 6
  dirilis bersama/sesudah PR #43; `migrate --plan` saat itu berisi 4 migrasi, bukan 3.

Data lama tidak diubah. Production memerlukan migrasi sebelum kode baru aktif.

### Langkah migrasi Production (PR #43): MIGRASI DULU, BARU MERGE

Merge ke `main` langsung men-deploy, sedangkan `migrate` tidak ikut berjalan. Kode baru di atas skema lama menjawab 500.
Sebaliknya kode lama di atas skema baru berjalan normal, jadi migrasi aman dijalankan sebelum merge.

**0. Titik pemulihan.** Di Neon Console buat branch dari branch Production, mis. `pra-revisi-mentor-2026-11`.
Jangan dihapus sampai rilis dinyatakan aman.

**1. Siapkan kode dan koneksi.** Terminal PowerShell **baru** di folder proyek:

```powershell
git fetch origin; git checkout feat/revisi-mentor-2026-11; git pull
git status                                                  # bersih (docs/record dan docs/pengesahan-review boleh untracked)
.\.venv\Scripts\python.exe manage.py makemigrations --check  # No changes detected

$env:DATABASE_URL      = "<URL UNPOOLED Neon Production>"
$env:DJANGO_SECRET_KEY = "<nilai sama dengan produksi>"
$env:DJANGO_DEBUG      = "False"
$env:OCR_DINONAKTIFKAN = "1"
```

**2. Precheck HANYA-BACA** (Neon SQL Editor atau `psql`). Catat hasilnya sebagai pembanding:

```sql
-- (a) Status migrasi. Harus: documents 0006_rekap_sip_dokter, kredensial 0008_pemilik_browser, sdm 0003_aspek_sdm_jumlah_dokter.
SELECT app, max(name) FROM django_migrations WHERE app IN ('kredensial', 'documents', 'sdm') GROUP BY app ORDER BY app;

-- (b) Jumlah baris (dibandingkan lagi di langkah 4).
SELECT (SELECT count(*) FROM kredensial_kredensial)    AS kredensial,
       (SELECT count(*) FROM kredensial_identitasplkk) AS identitas,
       (SELECT count(*) FROM documents_dokumen)        AS dokumen,
       (SELECT count(*) FROM documents_hasilekstraksi) AS ekstraksi,
       (SELECT count(*) FROM sdm_aspeksdm)             AS aspek_sdm,
       (SELECT count(*) FROM export_pdf_exportpdf)     AS export;

-- (c) Tabel baru belum ada. Harus: 0 baris.
SELECT tablename FROM pg_tables WHERE tablename = 'sdm_dokterrekapsip';
```

Bila (a) berbeda (mis. ada migrasi lain yang belum diterapkan), BERHENTI dan laporkan dulu.

**3. Jalankan migrasi.**

```powershell
.\.venv\Scripts\python.exe manage.py migrate --plan   # HARUS tepat 3: kredensial.0009, documents.0007, sdm.0004
.\.venv\Scripts\python.exe manage.py migrate
```

Tiap migrasi atomic di PostgreSQL; bila gagal, tidak ada perubahan setengah jadi. Jangan ubah file migrasi; laporkan dulu.
`documents.0007` memvalidasi ulang check constraint pada seluruh `documents_dokumen` (sebentar untuk ukuran tabel saat ini).

**4. Verifikasi.**

```powershell
.\.venv\Scripts\python.exe manage.py showmigrations kredensial documents sdm   # semua [X]
```

```sql
-- Ulangi (b): semua angka HARUS sama.
SELECT indexname FROM pg_indexes WHERE indexname = 'dokumen_bukti_current_unik';                       -- 1 baris
SELECT conname FROM pg_constraint WHERE conname IN ('dokumen_jenis_valid', 'dokumen_tipe_valid');      -- 2 baris
SELECT count(*) FROM sdm_dokterrekapsip;                                                                -- 0
```

Buka Production (masih kode lama): Dashboard dan satu halaman kredensial lama harus 200. Bila tidak, BERHENTI.
Lalu **tutup terminal itu** agar variabel koneksi Production tidak tertinggal.

**5. Merge PR #43** di GitHub. Tunggu deployment Production berstatus Ready.

**6. Smoke test kode baru:** Dashboard, satu kredensial RS lama (Ringkasan, Legalitas, SDM, Review, Dokumen Akhir), dan satu
formulir Pratama/PLKB harus terbuka. Uji upload SIP gabungan hasil scan asli menulis data ke Production; lakukan hanya bila
disetujui, pada kredensial uji.

### Rollback

- **Sesudah merge:** kembalikan kode saja lewat Instant Rollback Vercel ke deployment sebelumnya (`dpl_BEyz53eh...`, main
  `db1e7d5`), **tanpa** membalik migrasi. Kode lama tetap berjalan di skema baru, juga bila sudah ada data bukti dan rekap.
- **Jangan** `migrate` mundur setelah fitur baru dipakai: `sdm.0004` mundur menghapus tabel rekap beserta isinya, lalu
  `documents.0007` mundur gagal karena baris NPWP/BPJS/sertifikat/XLSX melanggar check constraint lama.
- Membalik migrasi hanya aman bila belum ada data fitur baru (mis. merge batal):
  `migrate sdm 0003_aspek_sdm_jumlah_dokter`, lalu `migrate documents 0006_rekap_sip_dokter`, lalu `migrate kredensial 0008_pemilik_browser`.
- Pilihan terakhir: pulihkan dari branch Neon langkah 0 (data yang masuk sesudahnya hilang).

### Bukti uji migrasi (PostgreSQL 17 lokal, data demo fiktif `seed_demo`), 8 November 2026

| Uji | Hasil |
|---|---|
| Skema `main` + data demo, lalu `migrate` dengan kode PR | 3 migrasi OK; jumlah baris sama persis |
| Kode `main` menulis data baru (`seed_demo --periode 2027`) di skema baru | OK |
| Halaman Dashboard, Buat Kredensial, dan 7 halaman per kredensial untuk 6 kredensial, kode `main` dan kode PR | semua 200 |
| Kode PR: rekap SIP + konfirmasi, bukti NPWP, isian pengesahan di PostgreSQL | OK; bukti current ganda ditolak `dokumen_bukti_current_unik` |
| Halaman dengan data fitur baru, kode `main` dan kode PR | semua 200 |
| Migrasi mundur tanpa data fitur baru, lalu maju lagi | OK |
| Migrasi mundur setelah ada bukti NPWP | `sdm.0004` mundur (tabel rekap terhapus), `documents.0007` gagal `CheckViolation` |
