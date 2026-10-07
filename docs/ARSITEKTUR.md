# Arsitektur — Kredensial PLKK Rumah Sakit

Dokumen ini mencatat fondasi yang sudah dibuat (Tahap 1, 1.5, 2: identitas, dan 3: legalitas) dan
bagaimana fitur berikutnya akan menempel tanpa perubahan arsitektur besar. Bagian
"rencana" **belum diimplementasikan**.

## 1. Prinsip

- **Monolit Django modular.** Satu project, domain dipisah per app di `apps/`.
- **Logika bisnis di luar view/template.** View hanya mengatur request/response;
  aturan (scoring, validasi masa berlaku, transisi status) ditaruh di modul
  Python biasa yang bisa diuji tanpa browser.
- **Data mentah ≠ data final.** Hasil OCR disimpan apa adanya; data final hasil
  verifikasi admin disimpan terpisah, dengan audit trail perubahan.
- **Template PDF resmi immutable.** Hanya dibaca; export selalu menghasilkan file baru.
- **Portabel ke PostgreSQL.** Tidak memakai fitur khusus SQLite; konfigurasi DB lewat env.

## 2. Alur utama & status kredensial

```
Login admin → Dashboard → Buat Kredensial Baru (wilayah → faskes → kode otomatis → periode)
  → Identitas PLKK → Aspek Legalitas → Aspek SDM → Aspek Sarana & Prasarana → Aspek Lainnya
  → Review → Perhitungan nilai → Export PDF resmi → Cetak & tanda tangan offline
  → Upload PDF bertanda tangan → Arsip/riwayat
```

| Status | Arti |
|---|---|
| `DRAFT` | Baru dibuat; juga setelah "Simpan Draft" identitas |
| `IN_PROGRESS` | Identitas sudah disimpan lengkap ("Simpan & Lanjutkan"); formulir sedang diisi |
| `READY_FOR_EXPORT` | Review selesai, nilai terhitung, siap export |
| `WAITING_SIGNED_DOCUMENT` | PDF sudah diexport, menunggu PDF bertanda tangan |
| `COMPLETED` | PDF bertanda tangan sudah diupload |

Transisi status dijalankan oleh fungsi service di `apps/kredensial/services.py`
(bukan diubah langsung dari view), agar aturan transisi terpusat dan teruji. Pada
Tahap 2 satu-satunya transisi adalah `DRAFT → IN_PROGRESS` (`tandai_identitas_selesai`),
yang tidak pernah melangkah lebih jauh dan tidak memundurkan status.

## 3. Modul

| App | Sekarang | Rencana |
|---|---|---|
| `core` | `TimeStampedModel` | utilitas bersama |
| `accounts` | custom `User`, login/logout, `AdminRequiredMiddleware` | role RS/BPJS bila dibutuhkan |
| `faskes` | `Wilayah`, `Faskes` (+ klasifikasi cakupan RS), API dropdown, `import_faskes` | wilayah lain di Indonesia (cukup import) |
| `kredensial` | `Kredensial` (snapshot, versi), `IdentitasPLKK`, `IdentitasPemilik`, `AspekLegalitas`, services, aturan legalitas, stepper, dashboard, halaman identitas & legalitas | aspek SDM/sarana/lainnya, review, transisi status berikutnya |
| `documents` | `Dokumen`, `HasilEkstraksi`, `VerifikasiDokumen`, validasi upload, storage privat, workflow & view dokumen, system check template PDF | daftar dokter, export PDF (overlay), PDF bertanda tangan |
| `ocr` | engine lokal tanpa DB: text layer PDF (pypdf), Tesseract CLI, render PDF scan (pypdfium2), parser field | parser daftar dokter |
| `scoring` | kerangka | aturan penilaian sebagai fungsi murni |

## 4. Skema saat ini

```
Wilayah (faskes_wilayah)
  id, nama, created_at, updated_at
  UNIQUE lower(nama)

Faskes (faskes_faskes)
  id, wilayah_id → Wilayah (PROTECT), kode_faskes (teks), nama_faskes,
  scope_rumah_sakit (RUMAH_SAKIT | NON_RUMAH_SAKIT | BELUM_DIVERIFIKASI, default BELUM_DIVERIFIKASI),
  created_at, updated_at
  UNIQUE (wilayah_id, kode_faskes)      ← kode TIDAK diasumsikan unik nasional
  INDEX (wilayah_id, nama_faskes), INDEX (scope_rumah_sakit)
  CHECK scope_rumah_sakit ∈ ScopeRumahSakit

Kredensial (kredensial_kredensial)
  id, faskes_id → Faskes (PROTECT),
  nama_faskes_snapshot, kode_faskes_snapshot, wilayah_snapshot   ← disalin saat dibuat
  periode (tahun 2000–2100), versi (≥ 1, default 1), status,
  dibuat_oleh_id → User (SET NULL), created_at, updated_at
  UNIQUE (faskes_id, periode, versi)
  CHECK status ∈ StatusKredensial, CHECK versi >= 1

IdentitasPLKK (kredensial_identitasplkk)           1—1 Kredensial (CASCADE), related_name identitas_plkk
  alamat, kode_pos, nomor_telepon, email, npwp, jenis, status_kepemilikan,
  nama_dokter_penanggung_jawab, nomor_telepon_dokter_penanggung_jawab, created_at, updated_at
  CHECK jenis ∈ {'' , RUMAH_SAKIT_UMUM, RUMAH_SAKIT_KHUSUS}
  CHECK status_kepemilikan ∈ {'', PEMERINTAH_PUSAT, PEMERINTAH_DAERAH, SWASTA}

IdentitasPemilik (kredensial_identitaspemilik)     1—1 Kredensial (CASCADE), related_name identitas_pemilik
  nama_pemilik_pimpinan, nomor_telepon, email, created_at, updated_at

AspekLegalitas (kredensial_aspeklegalitas)         1—1 Kredensial (CASCADE), related_name aspek_legalitas
  izin_operasional, surat_izin_praktik, npwp, peserta_bpjs_ketenagakerjaan,
  dokter_penanggung_jawab_bpjs_ketenagakerjaan, jenis_rumah_sakit_umum_atau_khusus,
  layanan_rehabilitasi_medik_dasar, tenaga_fisioterapis_atau_terapis_okupasi
    (masing-masing BELUM_DIJAWAB | YA | TIDAK, default BELUM_DIJAWAB; CHECK per butir)
  diperbarui_oleh_id → User (SET NULL), created_at, updated_at

Dokumen (documents_dokumen)
  id, kredensial_id → Kredensial (PROTECT), jenis (IZIN_OPERASIONAL | SIP),
  file (nama internal legalitas/<jenis>/<uuid>.<ext>), nama_file_asli, tipe_file (PDF|JPEG|PNG),
  ukuran_byte (> 0), sha256, diupload_oleh_id → User (SET NULL), diupload_pada,
  status_proses (UPLOADED|PROCESSING|EXTRACTED|FAILED), status_verifikasi (NEEDS_REVIEW|VERIFIED),
  is_current, menggantikan_id → Dokumen (PROTECT), diganti_pada, created_at, updated_at
  UNIQUE (kredensial_id) WHERE jenis = IZIN_OPERASIONAL AND is_current   ← satu izin current
  INDEX (kredensial_id, jenis, is_current)

HasilEkstraksi (documents_hasilekstraksi)          N—1 Dokumen (CASCADE), APPEND-ONLY
  status (BERHASIL|GAGAL), metode (TEXT_LAYER_PDF|OCR_LOKAL|TIDAK_ADA), engine, teks_mentah,
  confidence, jumlah_halaman, parser, field_terparsing (JSON), pesan, durasi_ms, created_at

VerifikasiDokumen (documents_verifikasidokumen)    N—1 Dokumen (CASCADE), APPEND-ONLY
  hasil_ekstraksi_id → HasilEkstraksi (PROTECT, null), nomor, nama_dokter, tanggal_terbit,
  tanggal_mulai_berlaku, tanggal_berakhir, nilai_ekstraksi (JSON), nilai_info_durasi (JSON),
  field_dikoreksi (JSON), berbeda_dari_ekstraksi, diverifikasi_oleh_id → User (SET NULL),
  diverifikasi_pada
  CHECK tanggal_mulai_berlaku <= tanggal_berakhir (bila keduanya ada)

User (accounts_user) — turunan AbstractUser
```

`PROTECT` dipakai agar wilayah/faskes yang sudah memiliki histori tidak terhapus.
Butir "Nama" pada Identitas PLKK **tidak** disimpan di `IdentitasPLKK`; nilainya selalu
`Kredensial.nama_faskes_snapshot` (tanpa duplikasi data).

## 5. Rencana tahap berikutnya (belum dibuat)

Semua model baru mengacu ke `Kredensial`, sehingga tidak ada perubahan pada model yang sudah ada.

- **Identitas PLKK / Identitas Pemilik**: sudah dibuat pada Tahap 2 (bagian 10-12).
- **Dokumen, OCR, Aspek Legalitas**: sudah dibuat pada Tahap 3 (bagian 13). Jenis dokumen
  berikutnya (daftar dokter, PDF hasil export, PDF bertanda tangan) cukup menambah pilihan
  `JenisDokumen` + subfolder; PDF export dan PDF bertanda tangan tetap entri berbeda.
- **Aspek SDM** (`kredensial`): daftar dokter bertahap — draft dari OCR → edit admin →
  verifikasi tahap 1 → review → verifikasi tahap 2 → daftar final. Jumlah dokter umum dan
  spesialis **dihitung** dari daftar final, bukan input manual.
- **Audit trail**: model log perubahan (siapa, kapan, field, nilai lama → nilai baru)
  untuk koreksi data hasil OCR dan perubahan status.
- **Scoring** (`scoring`): fungsi murni, mis. `nilai_dokter_umum(jumlah)`,
  `nilai_tertimbang(a, b, c)` (bobot SDM ×4, Sarana ×3, Lainnya ×2),
  `persentase_kredensial(total)` (= total / 319 × 100%). Hasil perhitungan disimpan
  sebagai snapshot pada kredensial saat review.
- **Export PDF** (`documents`): overlay teks ke salinan template resmi (mis. pypdf +
  reportlab). Template dibaca saja; hasil ke `storage/generated_pdf/`.

## 6. Dataset sumber & master faskes (Tahap 1.5)

File: `data/raw/DKI JAKARTA.xlsx` (nama di disk memakai spasi), 71,9 MB, satu sheet `Sheet`,
header di baris 1, **122.177 baris data × 94 kolom**. SHA-256
`7d71a8f6c965e24c971938baa0ccdf8a05897858287964fee77bb7a254e2da93`.

**Isinya data klaim per kasus, bukan daftar faskes**, dan memuat **data pribadi/kesehatan**
(mis. `nama_tk`, `no_peserta_bpjskes`, `nama_diagnosa`, `no_sep`). Karena itu:

- import hanya membaca kolom wilayah/kode/nama faskes (pembaca streaming per kolom,
  `apps/faskes/xlsx_stream.py`); kolom lain tidak diproses maupun disimpan;
- `--inspeksi` hanya menampilkan statistik agregat; contoh nilai hanya untuk kolom yang
  diminta lewat `--contoh`;
- file tetap di `data/raw/` (tidak masuk Git) dan tidak pernah ditulis oleh aplikasi.

Pembaca streaming dipakai karena sheet berukuran ~665 MB XML tanpa metadata dimensi:
mode read-only openpyxl mem-parse seluruh sheet dua kali (±139 detik hanya untuk mencari
dimensi). Import penuh kini ±2,5 menit, sekali jalan, memori kecil.

**Mapping kolom (dari isi data, bukan tebakan):**

| Field master | Kolom Excel | Alasan |
|---|---|---|
| Wilayah | `nama_wilayah` | satu nilai `DKI JAKARTA` (kode `903` di `kode_wilayah`). `nama_kantor` (17 kantor cabang) bukan wilayah. |
| Kode faskes | `kode_faskes_detil` | tersimpan sebagai teks di semua baris; 190 kode |
| Nama faskes | `nama_faskes_detil` | tepat satu nama per kode (0 konflik) |
| — | `nama_faskes_awal` (tidak dipakai) | 26.962 baris berisi teks `NULL`; 166 kode punya >1 nama awal |

**Aturan keunikan & pembersihan:**

- Kunci faskes = **wilayah + kode_faskes**; kode diperlakukan sebagai string apa adanya.
- Whitespace di-trim/dirapikan (1.602 sel); teks `NULL` dianggap kosong.
- Duplikat identik (wilayah + kode + nama; nama tanpa beda huruf besar/kecil) dibuang.
- Satu kode di satu wilayah dengan nama berbeda = **konflik** → import dibatalkan.
- Nama di database tidak ditimpa otomatis saat import ulang (perlu `--perbarui-nama`).
- Satu nama dengan beberapa kode **bukan** konflik (kunci = wilayah + kode) → diimport
  terpisah dan dilaporkan; di dropdown labelnya diberi kode, mis. `RS TEBET (7113)`.

**Hasil import:** 122.177 baris → 1 tidak valid (baris 35859: kode `1500000001453`
bernama `NULL`, satu-satunya kemunculan kode tersebut) → 121.987 duplikat dibuang →
**189 faskes** di wilayah DKI JAKARTA. Import kedua: 0 baru, 189 tetap.

**Temuan data yang perlu keputusan bisnis** (diimport apa adanya, tidak digabung/ditebak):

- Kolom kode memuat beberapa pola penomoran (`PPK-xxxxxx`, `FJ…`/`BJ…` 13 karakter,
  4 digit angka), sehingga satu rumah sakit dapat tercatat dengan beberapa kode, mis.
  `RS TEBET` (3204, 7113) dan `RSUD TEBET` (FJ05220426776); `RSU SAWAH BESAR` vs
  `RSUD SAWAH BESAR`; `RS METROPOLITAN MEDICAL CENTER/CENTRE (MMC)`;
  `RS BRAWIJAYA SAHARJO` (2 kode) vs `RUMAH SAKIT BRAWIJAYA SAHARJO`;
  nama sama dengan 2 kode: `RS SETIA MITRA`, `RS MAYAPADA`, `RS FIRDAUS`.
- 39 dari 189 faskes bukan rumah sakit menurut namanya (mis. `KLINIK …`), padahal formulir
  ini untuk PLKK Rumah Sakit. Belum difilter; lihat bagian 10 untuk keputusan klasifikasinya.

## 7. Template PDF resmi

`templates/official/Formulir_Kredensial_PLKK_Rumah_Sakit.pdf` — 101.712 byte, PDF 1.4,
**4 halaman A4** (595 × 842 pt), tidak terenkripsi, **tanpa field form (AcroForm)** sehingga
pengisian nanti memang harus dengan overlay. SHA-256
`483cf49d24a07b11c86e3c1087614663716a46f0d01f1e44be61f360fcdabe88` dipasang di
`settings.OFFICIAL_PDF_TEMPLATE_SHA256`; `manage.py check` gagal (`documents.E001`) bila
file berubah, dan test membaca ulang PDF (pypdf, mode strict) untuk memastikan tetap valid.

## 8. Histori & versi kredensial (field `versi` dibuat di Tahap 2; workflow revisi belum)

Satu faskes memiliki **histori** kredensial:

```
Faskes A
  ├─ 2026 versi 1
  ├─ 2026 versi 2   (revisi; versi 1 tetap tersimpan)
  └─ 2027 versi 1
```

- **Keputusan:** `Kredensial.versi` (bilangan bulat ≥ 1, default 1) ditambahkan sekarang, dengan
  `UniqueConstraint(faskes, periode, versi)` dan `CHECK versi >= 1`. Alasannya: menambahkan
  versi belakangan berarti mengubah constraint pada tabel yang sudah berisi data nyata;
  sekarang tabel masih kosong dan biayanya satu migrasi kecil. Index `(faskes, periode)` lama
  dihapus karena sudah tercakup oleh index unik baru.
- **Revisi tidak pernah dibuat otomatis.** Membuat kredensial untuk faskes + periode yang
  sudah ada ditolak dengan pesan dan tautan ke kredensial yang ada; membuat versi 2 baru
  akan menjadi tindakan eksplisit admin pada tahap berikutnya (belum ada UI-nya).
- Desain tidak bergantung pada asumsi "satu kredensial per faskes" atau "per periode".
- Semua data formulir, dokumen, hasil OCR, nilai, dan PDF mengacu ke **satu baris
  `Kredensial` (= satu versi)**, bukan ke `Faskes`, agar setiap versi lengkap dan terlacak.
- Kredensial yang sudah `COMPLETED` tidak diubah; revisi selalu membuat versi baru.
- **Migrasi data:** database lama boleh berisi kredensial ganda pada faskes + periode yang
  sama (model lama mengizinkannya). Migrasi `kredensial.0002` menomori ulang duplikat menurut
  waktu dibuat (paling lama = versi 1) sebelum constraint unik dipasang, mengisi snapshot dari
  master saat ini, dan membuat baris identitas kosong. Sudah diuji pada database sementara.

## 9. Business rule yang sudah dikunci (belum diimplementasikan)

```
Total Nilai Akhir = (Nilai Aspek a × 4) + (Nilai Aspek b × 3) + (Nilai Aspek c × 2)
                    a = Aspek SDM, b = Aspek Sarana dan Prasarana, c = Aspek Lainnya
Nilai Kredensial  = (Total Nilai Akhir / 319) × 100%
```

Nilai dokter umum (jumlah dihitung dari daftar dokter final, bukan input manual):

| Jumlah dokter umum | Nilai |
|---|---|
| 1–5 | 1 |
| lebih dari 6 | 2 |
| tepat 6 | **BELUM DIKONFIRMASI** — tidak boleh di-hardcode; implementasi harus menolak secara eksplisit |
| 0 | belum ada aturan — juga harus ditolak eksplisit sampai dikonfirmasi |

## 10. Cakupan rumah sakit pada master faskes (Tahap 2)

Website ini khusus **Formulir Kredensial PLKK Rumah Sakit**, sedangkan master faskes memuat
semua faskes dari dataset (termasuk klinik dan lainnya). Karena itu *master faskes* dipisahkan
dari *faskes yang eligible untuk form kredensial rumah sakit*. Tidak ada record yang dihapus.

**Hasil inspeksi dataset** (hanya metadata; isi baris dan kolom sensitif tidak ditampilkan).
Dari 94 kolom, 12 kolom memiliki nama yang berpotensi terkait jenis/tipe/kelompok fasilitas,
dan **tidak satu pun** menunjukkan jenis faskes:

| Kolom | Nilai unik | Konstan per faskes | Kesimpulan |
|---|---|---|---|
| `tipe_kantor` | 1 (`KACAB`) | 190/190 | satu nilai untuk semua baris; tidak membedakan faskes |
| `kode_kantor`, `nama_kantor` | 17 | 183/190 | 17 nilai berupa nama kantor; tidak menunjukkan jenis faskes |
| `nama_kantor_tk` | >60 | 18/190 | tidak konstan per faskes |
| `jenis_penetapan` | 3 (`AWAL`/`LANJUTAN`/`RUJUKAN`) | 62/190 | nilai berubah-ubah dalam satu faskes, jadi bukan atribut faskes |
| `kode_segmen` | 4 (`PU`/`BPU`/`JAKON`/`TKI`) | 43/190 | nilai berubah-ubah dalam satu faskes, jadi bukan atribut faskes |
| `kel_nom_tagihan`, `kel_nom_pembayaran` | 5 dan 6 | 61 dan 25 /190 | nilainya rentang nominal (<1JUTA, 1-5 JUTA, ...), bukan kelompok fasilitas |
| `nama_poli_bpjskes` | 3 (hampir seluruhnya `NULL`) | 188/190 | hampir seluruh baris NULL; tidak menunjukkan jenis faskes |
| `nama_faskes_awal` | 434 | 24/190 | tidak konstan per faskes (166 kode memiliki >1 nama awal) |

Pola format `kode_faskes_detil` (`PPK-…`, `FJ…`/`BJ…`, angka 4 digit) hanya menunjukkan sumber
penomoran, bukan jenis faskes, dan tidak dipakai untuk klasifikasi.

**Keputusan:** tidak ada sumber klasifikasi yang cukup dapat dipercaya, dan klasifikasi
berdasarkan kata kunci pada nama **tidak dipakai**. Ditambahkan `Faskes.scope_rumah_sakit` dengan
tiga status: `RUMAH_SAKIT`, `NON_RUMAH_SAKIT`, `BELUM_DIVERIFIKASI`. **Semua 189 faskes
berstatus `BELUM_DIVERIFIKASI`** (termasuk 39 yang namanya bukan rumah sakit); klasifikasi
**perlu diverifikasi admin**.

- **Aturan eligible** (`apps/faskes/models.py: scope_eligible`): `NON_RUMAH_SAKIT` tidak pernah
  boleh; `RUMAH_SAKIT` boleh; `BELUM_DIVERIFIKASI` boleh selama
  `KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI` aktif (default). Jika tidak, hanya faskes yang sudah
  terverifikasi sebagai rumah sakit yang dapat dipakai ("mode ketat" setelah verifikasi selesai).
  Bila nanti kebijakan berubah, cukup satu fungsi itu yang diubah.
- **Diterapkan di** dropdown form + API, `services.buat_kredensial`, dan `Kredensial.clean()`
  (hanya saat dibuat; kredensial lama tetap sah dan dapat diedit bila faskesnya kemudian ditandai
  bukan rumah sakit).
- **Cara memverifikasi:** Admin Data → Faskes → filter "cakupan rumah sakit" + aksi massal
  *Tandai Rumah sakit / Bukan rumah sakit / Kembalikan ke Belum diverifikasi*. Setiap perubahan
  dicatat di log admin (siapa, kapan, nilai lama → baru).
- **Import ulang tidak mengubah klasifikasi**; faskes baru dari import selalu `BELUM_DIVERIFIKASI`.
- **Kode ganda tidak digabung.** Setiap kombinasi wilayah + kode tetap record terpisah
  (`RS TEBET (3204)` dan `RS TEBET (7113)` tetap dua pilihan); tidak ada "kode utama". Label
  dropdown membawa kode bila nama dipakai lebih dari satu faskes, dihitung dari **seluruh** master
  wilayah agar label tidak berubah karena klasifikasi faskes lain.

## 11. Snapshot historis faskes pada kredensial

Kredensial adalah dokumen historis. `Kredensial` menyimpan referensi `faskes` (ke master)
**sekaligus** `nama_faskes_snapshot`, `kode_faskes_snapshot`, dan `wilayah_snapshot`.

- Snapshot diisi oleh `Kredensial.save()` hanya saat objek dibuat, **selalu dari master faskes
  yang dirujuk**. Nilai yang dikirim manual diabaikan, sehingga nama/kode tidak dapat
  dipasangkan secara tidak konsisten dengan faskes. Field `editable=False` (tidak muncul di form).
- Tampilan kredensial (header, dashboard, identitas) memakai snapshot; bila master berubah,
  halaman detail memberi catatan bahwa master saat ini berbeda.
- Dipilih 3 kolom snapshot pada `Kredensial` (bukan tabel riwayat master faskes) karena paling
  sederhana dan yang dibutuhkan hanya nilai pada saat kredensial dibuat. Duplikasinya kecil dan
  disengaja: itulah yang menjaga integritas historis.
- Admin: `faskes`, snapshot, `periode`, `versi` read-only; kredensial tidak dapat ditambah dari admin
  (hanya lewat alur aplikasi agar snapshot, cakupan RS, dan aturan versi selalu diterapkan).

## 12. Identitas PLKK dan Identitas Pemilik (Tahap 2)

Struktur: `Kredensial` 1—1 `IdentitasPLKK` dan 1—1 `IdentitasPemilik` (model terpisah agar
`Kredensial` tidak membengkak). Kedua baris dibuat kosong oleh `services.buat_kredensial`
bersama kredensialnya (dan oleh migrasi untuk kredensial lama).

Istilah dan pilihan mengikuti formulir resmi; tidak ada kategori tambahan:

- **Identitas PLKK:** Nama (dari snapshot, tidak dapat diubah), Alamat, Kode Pos, Nomor Telepon,
  Alamat e-mail, NPWP, Jenis (*Rumah sakit umum* / *Rumah sakit khusus*), Status Kepemilikan
  (*Pemerintah pusat* / *Pemerintah daerah* / *Swasta*), Nama dokter penanggung jawab,
  Nomor telepon dokter penanggung jawab.
- **Identitas Pemilik:** Nama Pemilik/Pimpinan, Nomor Telepon/Handphone, Alamat e-mail.
- **Kode Faskes** adalah metadata kredensial (snapshot) yang ditampilkan di header; tidak ada pada
  formulir resmi dan tidak menjadi field isian.

**Validasi**

- Nomor telepon, NPWP, dan kode pos disimpan sebagai **teks** tanpa normalisasi (angka 0 di depan,
  spasi, dan tanda baca di dalam tetap); hanya spasi di ujung yang dibuang. Satu-satunya aturan
  format: bila diisi harus memuat minimal satu angka (format resmi NPWP belum ditentukan, jadi
  tidak dibatasi lebih jauh). E-mail memakai validasi e-mail Django.
- Format selalu divalidasi, baik di "Simpan Draft" maupun "Simpan & Lanjutkan".
- **Isian wajib saat "Simpan & Lanjutkan"** (`FIELD_WAJIB` pada model): alamat, kode pos,
  nomor telepon, NPWP, jenis, status kepemilikan, nama dan nomor telepon dokter penanggung jawab;
  pada pemilik: nama dan nomor telepon. **Alamat e-mail (PLKK dan pemilik) dibuat opsional**
  karena paling sering tidak tersedia; ini keputusan sementara yang mudah diubah di satu tempat.
- Pilihan Jenis dan Status Kepemilikan dijaga di form, model (`choices`), dan database (`CHECK`).

**Alur** (`/kredensial/<id>/identitas/`)

1. Buat Kredensial Baru → Buat Draft → halaman Identitas (status `DRAFT`).
2. **Simpan Draft:** menyimpan tanpa mewajibkan isian, status tidak berubah, tetap di halaman
   identitas dengan pesan berhasil. Ini tombol bawaan saat Enter ditekan, agar tahap tidak
   terlanjutkan tanpa sengaja. Aksi yang tidak dikenal dianggap Simpan Draft.
3. **Simpan & Lanjutkan:** memvalidasi isian wajib. Gagal → tidak ada yang disimpan, error
   ditampilkan per field. Lolos → data disimpan, status `DRAFT → IN_PROGRESS`, lalu diarahkan ke
   detail dengan pesan "Identitas berhasil disimpan. Tahap Legalitas belum tersedia." Status tidak
   pernah lebih jauh dari `IN_PROGRESS` dan tidak pernah `COMPLETED` dari alur ini.
4. Status tahap Identitas di stepper ("Lengkap"/"Belum lengkap") dihitung dari isian, bukan
   dari status kredensial; "Simpan Draft" pada kredensial `IN_PROGRESS` tidak memundurkan status.
5. Identitas hanya dapat diubah pada status `DRAFT` dan `IN_PROGRESS`; selainnya halaman identitas
   dialihkan ke detail (dokumen sudah melewati tahap pengisian). Pembukaan kembali dirancang pada
   tahap workflow berikutnya.
6. Stepper menampilkan 6 langkah (Identitas, Legalitas, SDM, Sarana & Prasarana, Aspek Lainnya,
   Review). Sejak Tahap 3, Identitas dan Legalitas tersedia (langkah lengkap bertanda ✓); lainnya
   "Belum tersedia" tanpa halaman dummy. "Simpan & Lanjutkan" Identitas kini menuju halaman Legalitas.

**Privasi:** model dan UI hanya memuat master wilayah/kode/nama faskes dan isian identitas yang
dimasukkan admin. Tidak ada model/kolom untuk nama peserta, nomor peserta, diagnosis, nomor SEP,
atau kolom sensitif lain dari dataset klaim; data uji seluruhnya fiktif.

## 13. Aspek Legalitas, workflow dokumen, dan OCR lokal (Tahap 3)

**Struktur.** `Kredensial` 1—1 `AspekLegalitas` (8 butir, `BELUM_DIJAWAB | YA | TIDAK`; bukan
Boolean agar draft membedakan "belum dijawab" dari "Tidak"). Dokumen butir 1–2 disimpan di
`documents`: `Dokumen` (file + metadata + status), `HasilEkstraksi` (keluaran mesin), dan
`VerifikasiDokumen` (data yang dikonfirmasi admin). App `ocr` sengaja **tanpa model**: hanya
"file → teks" dan parser, sehingga engine dapat diganti tanpa menyentuh business logic.

**Pipeline** (`documents.services` → adapter `settings.OCR_EKSTRAKTOR`, default `ocr.pipeline.EkstraktorLokal`):

```
upload ─ validasi (ekstensi, kosong, ukuran, signature isi, struktur pypdf/Pillow, nama aman)
       ─ simpan file legalitas/<jenis>/<uuid>.<ext>  (gagal DB → file dihapus, tidak ada file yatim)
       ─ Dokumen baru (UPLOADED, NEEDS_REVIEW); dokumen lama is_current=False (file & data tetap)
       ─ PROCESSING → PDF: text layer (pypdf) ── usable? ── ya ─→ TEXT_LAYER_PDF
                                              └─ tidak → render (pypdfium2) → Tesseract → OCR_LOKAL
                      JPG/PNG: Tesseract → OCR_LOKAL
       ─ parser field (usulan) → HasilEkstraksi (append-only) → EXTRACTED | FAILED
       ─ admin koreksi di form → Konfirmasi → VerifikasiDokumen baru → VERIFIED
```

**State dokumen.** Dua dimensi tersimpan + satu turunan:

| Dimensi | Nilai | Keterangan |
|---|---|---|
| `status_proses` | UPLOADED → PROCESSING → EXTRACTED / FAILED | ekstraksi ulang hanya untuk dokumen current yang belum VERIFIED |
| `status_verifikasi` | NEEDS_REVIEW → VERIFIED | hanya lewat konfirmasi admin; konfirmasi ulang = baris baru |
| status berlaku (dihitung) | BERLAKU / EXPIRED / BELUM_DIPASTIKAN | dari tanggal TERVERIFIKASI vs hari ini (Asia/Jakarta) |

Status gabungan untuk tampilan: UPLOADED, PROCESSING, NEEDS_REVIEW, FAILED, VERIFIED, EXPIRED.
EXPIRED **tidak disimpan** agar tidak basi: dokumen yang hari ini berlaku otomatis menjadi
kedaluwarsa esok hari tanpa job terjadwal.

**Tiga lapis nilai (OCR → informasi durasi → verified).**

| Lapis | Disimpan di | Dipakai aturan? |
|---|---|---|
| Nilai yang tertulis di dokumen (kandidat hasil parser, termasuk tanggal berakhir eksplisit) | `HasilEkstraksi.field_terparsing[<field>]` | tidak |
| Informasi durasi terdeteksi: `tanggal_dasar_terdeteksi` + `durasi_terdeteksi` | `HasilEkstraksi.field_terparsing["info_durasi"]` (salinan saat konfirmasi: `VerifikasiDokumen.nilai_info_durasi`) | tidak |
| Nilai final yang diisi/dikonfirmasi admin | field `VerifikasiDokumen` | **ya** (satu-satunya) |

**Sistem tidak menghitung tanggal berakhir dari durasi.** Dokumen resmi dapat menyebut masa berlaku
sebagai durasi, tetapi makna tanggal akhirnya (mis. apakah termasuk hari terakhir, atau dihitung dari
tanggal penetapan atau mulai berlaku) tidak tertulis eksplisit, sehingga tidak boleh diasumsikan sistem
(tidak ada konstanta "N tahun − 1 hari"). Parser hanya melaporkan durasi dan tanggal dasar apa adanya,
dan hanya bila keduanya jelas: tanggal mulai berlaku ditemukan tanpa ambigu, atau frasa durasi menyebut
"sejak tanggal ditetapkan/diterbitkan" dan tanggal terbit ditemukan. Durasi ambigu ("5 (enam) tahun",
dua durasi berbeda) atau tanggal dasar tidak jelas → tidak ada informasi turunan. Informasi tampil
berstatus BELUM TERVERIFIKASI; tidak diisikan ke form; admin mengisi dan mengonfirmasi tanggal berakhir
sendiri. Bila dokumen mencantumkan tanggal berakhir eksplisit, parser mengisinya sebagai kandidat
(tetap perlu konfirmasi).

**Raw vs verified.** `HasilEkstraksi` dan `VerifikasiDokumen` append-only (`save()` menolak update;
admin read-only). Konfirmasi menyimpan `nilai_ekstraksi` (salinan usulan OCR yang dibandingkan),
`field_dikoreksi`, `berbeda_dari_ekstraksi`, `diverifikasi_oleh`, `diverifikasi_pada`. Upload
tercatat di `Dokumen.diupload_oleh/diupload_pada`.

**Aturan (`apps/kredensial/legalitas.py`, dipakai form, service, detail, stepper).**

- Simpan Draft: semua boleh kosong/belum terverifikasi, **kecuali** YA ditolak bila sudah
  diketahui kedaluwarsa: butir 1 saat Izin Operasional current terverifikasi dengan
  `tanggal_berakhir < hari ini`; butir 2 saat SEMUA SIP current sudah terverifikasi kedaluwarsa
  (bila ada SIP lain yang belum terverifikasi, status belum diketahui sehingga draft YA masih boleh).
- Draft YA tanpa dasar (belum ada dokumen/belum terverifikasi, belum diketahui kedaluwarsa) adalah
  jawaban **sementara**: UI menandainya "SEMENTARA (draft), belum lolos legalitas" + pesan peringatan
  setelah Simpan Draft, stepper Legalitas tidak "Lengkap", dan Simpan & Lanjutkan menolaknya.
- Simpan & Lanjutkan: 8 butir wajib; butir 1 = YA butuh izin current VERIFIED dengan tanggal
  berakhir ≥ hari ini; butir 2 = YA butuh ≥ 1 SIP current VERIFIED dengan tanggal berakhir
  ≥ hari ini. Form, service konfirmasi, dan `simpan_legalitas` masing-masing menolak kondisi lain.
- Tanggal berakhir < hari ini = EXPIRED; == hari ini = masih berlaku sampai akhir hari;
  > hari ini = berlaku.
- **Tanpa tanggal berakhir yang dapat dipastikan = tidak pernah berlaku** (Izin maupun SIP).
  Dokumen tidak dapat dikonfirmasi tanpa tanggal berakhir dan tetap NEEDS_REVIEW; tidak ada opsi
  "berlaku tanpa batas waktu". Data lama (Tahap 3 awal) yang VERIFIED tanpa tanggal dikembalikan
  ke NEEDS_REVIEW oleh migrasi `documents.0002` (baris verifikasi lama tetap disimpan).
- Frontend menonaktifkan opsi Ya untuk izin kedaluwarsa; backend (form + `simpan_legalitas`)
  tetap menolak POST yang mengirim YA. Jawaban YA tersimpan yang kemudian tidak lagi didukung
  dokumen (mis. karena waktu berjalan) ditandai di halaman legalitas dan detail.
- Butir 3–8 tidak pernah diisi dari Identitas; NPWP/dokter/jenis hanya tampil sebagai referensi.
- Legalitas tidak mengubah status kredensial (DRAFT → IN_PROGRESS tetap milik Identitas).

**Keamanan & privasi.** Semua view wajib admin (middleware). URL dokumen bersarang di bawah
kredensial dan dokumen dicari dengan `pk` **dan** `kredensial` (lain → 404); nilai kredensial di
body POST tidak dibaca. Storage `PenyimpananDokumenPrivat` tidak punya URL publik; unduh lewat
`documents:unduh` (`Cache-Control: no-store`, `nosniff`, content-type dari tipe hasil deteksi).
OCR hanya Tesseract lokal via subprocess (timeout, gambar sementara langsung dihapus); tidak ada
layanan cloud. Log hanya berisi metadata (id, status, metode, jumlah karakter, durasi).

**Integrasi Tahap SDM.** SIP kelak dikaitkan ke dokter hasil OCR daftar dokter lewat FK nullable
baru (mis. `Dokumen.dokter`) — cukup satu `AddField`. `VerifikasiDokumen.nama_dokter` dapat menjadi
kunci pencocokan awal. Daftar dokter belum dibuat.

## 14. Keputusan yang perlu dikonfirmasi

1. **Aturan tepat 6 dokter umum** (dan 0 dokter umum) — belum ada business rule.
2. **Verifikasi cakupan rumah sakit:** kapan seluruh 189 faskes selesai diverifikasi, dan apakah
   setelah itu mode ketat (`KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI=False`) diaktifkan?
3. **Isian wajib identitas:** apakah e-mail memang opsional dan isian lain memang wajib (bagian 12)?
4. **Revisi kredensial:** kapan UI membuat versi baru (mis. 2026 versi 2) dibangun, dan siapa yang
   boleh membuka kembali kredensial yang sudah melewati `IN_PROGRESS`?
5. **Faskes dengan beberapa kode** (bagian 6): tetap sebagai faskes terpisah (keputusan saat ini).
6. ~~Izin/SIP tanpa tanggal berakhir~~ — **diputuskan**: tidak dapat menjadi dasar Ya sampai admin
   mengonfirmasi tanggal berakhir yang dapat dipastikan; durasi hanya ditampilkan sebagai informasi
   (tanggal dasar + durasi terdeteksi), tidak pernah dihitung menjadi tanggal (bagian 13).
7. ~~Konvensi perhitungan durasi (N tahun − 1 hari)~~ — **dihapus**: sistem tidak menghitung tanggal
   berakhir; admin menentukannya dari dokumen.
8. **Isian wajib saat konfirmasi**: nomor (izin & SIP), nama dokter (SIP), tanggal berakhir (izin & SIP).
9. ~~Redaksi butir 7~~ — **diputuskan**: UI memakai ejaan "fisioterapi"; template PDF resmi (yang
   tertulis "fisoterapi") tidak diubah dan tetap byte-identical.
10. **Batas teknis**: ukuran file maks. 10 MB (`DOKUMEN_UKURAN_MAKS_MB`), OCR maks. 5 halaman awal
    (`OCR_MAKS_HALAMAN`), PDF terenkripsi diterima tetapi diisi manual.