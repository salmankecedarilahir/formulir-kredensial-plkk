# Arsitektur — Kredensial PLKK Rumah Sakit

Dokumen ini mencatat fondasi yang sudah dibuat (Tahap 1, 1.5, 2: identitas, 3: legalitas, 4: SDM,
5: sarana & prasarana, 6: aspek lainnya, 7: review + nilai kredensial, 8: export PDF resmi + PDF bertanda
tangan + arsip) dan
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
Dashboard (tanpa login) → Buat Kredensial Baru (wilayah → faskes → kode otomatis → periode)
  → Identitas PLKK → Aspek Legalitas → Aspek SDM → Aspek Sarana & Prasarana → Aspek Lainnya
  → Review → Perhitungan nilai → Export PDF resmi → Cetak & tanda tangan offline
  → Upload PDF bertanda tangan → Arsip/riwayat
```

| Status | Arti |
|---|---|
| `DRAFT` | Baru dibuat; juga setelah "Simpan Draft" identitas |
| `IN_PROGRESS` | Identitas sudah disimpan lengkap ("Simpan & Lanjutkan"); formulir sedang diisi |
| `READY_FOR_EXPORT` | Review selesai, nilai terhitung, siap export (belum dipakai) |
| `WAITING_SIGNED_DOCUMENT` | PDF resmi sudah diexport; versi export terbaru menunggu PDF bertanda tangan |
| `COMPLETED` | Versi export terbaru sudah memiliki PDF bertanda tangan |

Status dokumen akhir juga tetap disimpan per versi export (`GENERATED` / `SIGNED_UPLOADED`, bagian 19). Sejak patch
sinkronisasi status (pasca Tahap 8), `Kredensial.status` mengikuti **versi export terbaru** lewat
`apps/kredensial/services.py: tetapkan_status_dokumen_akhir`, dipanggil `apps/export_pdf/services.py` hanya setelah
export / upload berhasil dan di dalam transaksi yang sama (gagal → rollback, status tidak berubah):

| Kejadian | Status sesudahnya |
|---|---|
| Export PDF resmi berhasil (versi baru = terbaru, belum bertanda tangan) | `WAITING_SIGNED_DOCUMENT` |
| Upload PDF bertanda tangan berhasil untuk versi export terbaru (revisi baru termasuk) | `COMPLETED` |

Formulir Pratama memakai alur dokumen akhir yang sama (sejak 2026-11-10): section "Dokumen Akhir / Arsip" di halaman Hasil
Pratama, Generate PDF Resmi bila isian tersimpan lengkap (nilai dihitung ulang di server, `export_pdf.services._bahan_pratama`;
formulir Pratama + lampiran, `template_sha256` = SHA-256 workbook katalog), upload PDF bertanda tangan per versi, dan status
yang sama. Simpan Formulir Pratama yang mengubah data setelah export mengembalikan status ke `IN_PROGRESS`
(`pratama.services.simpan` → `tandai_data_berubah`). Generate/upload Pratama 404 selama Formulir Pratama nonaktif; unduhan
tetap tersedia.
| Upload untuk versi lama sementara versi terbaru belum bertanda tangan | tidak berubah (`WAITING_SIGNED_DOCUMENT`) |
| Upload bertanda tangan saat data sudah diedit setelah export (status `IN_PROGRESS`) | tidak berubah (bukan `COMPLETED`); export ulang dulu |
| Data BERUBAH setelah dokumen akhir dibuat (Identitas, Legalitas + dokumennya, SDM, Sarpras, Aspek Lainnya; Save Draft maupun Simpan & Lanjutkan) | **`IN_PROGRESS`** (`tandai_data_berubah`); riwayat export/PDF bertanda tangan tidak disentuh |
| Export ulang sesudahnya (v2, ...) | `WAITING_SIGNED_DOCUMENT`; lalu upload bertanda tangan versi terbaru → `COMPLETED` |
| Membuka halaman/Review, unduh, validasi gagal, POST ditolak, simpan tanpa perubahan nilai, OCR/ekstraksi, daftar dokter Tahap 1 | tidak mengubah status |

Titik sentral invalidasi: `apps/kredensial/services.py: tandai_data_berubah` (UPDATE bersyarat hanya untuk
`WAITING_SIGNED_DOCUMENT`/`COMPLETED`), dipanggil service tiap section di dalam transaksi penyimpanan yang sama dan
hanya bila ada perubahan persisted (jawaban berbeda, atau nilai tercatat berubah/ter-reset; `has_changed` pada Identitas;
data terverifikasi dokumen legalitas baru/berbeda; daftar dokter final dikonfirmasi/dibuka kembali). Save Draft yang
mengosongkan nilai tercatat dihitung sebagai perubahan karena Review menjadi BELUM SIAP.

`WAITING_SIGNED_DOCUMENT` dan `COMPLETED` **tetap dapat diedit** (`Kredensial.STATUS_IDENTITAS_BISA_DIEDIT`), karena
revisi data setelah export harus tetap mungkin (export berikutnya = versi baru). `READY_FOR_EXPORT` belum dipakai alur
mana pun dan tetap terkunci. Kredensial yang sudah memiliki export sebelum patch ini tetap berstatus lamanya (mis.
`IN_PROGRESS`) sampai export/upload berikutnya; tidak ada migrasi data.

Transisi status dijalankan oleh fungsi service di `apps/kredensial/services.py`
(bukan diubah langsung dari view), agar aturan transisi terpusat dan teruji. `DRAFT → IN_PROGRESS`
(`tandai_identitas_selesai`) tidak pernah melangkah lebih jauh dan tidak memundurkan status.

## 3. Modul

| App | Sekarang | Rencana |
|---|---|---|
| `core` | `TimeStampedModel` | utilitas bersama |
| `accounts` | custom `User`; aktor audit sistem `system-demo` (`aktor.py`); **login Google khusus domain** (`oauth.py`, `views.py`, `middleware.py`; aktif bila `AUTH_WAJIB=True`, default demo tanpa login) | autentikasi/role RS/BPJS bila dibutuhkan |
| `faskes` | `Wilayah` (Kanwil), `KantorCabang`, `Faskes` (+ klasifikasi cakupan RS; kode PLKK unik nasional), API dropdown berjenjang (`/faskes/api/kantor/`, `/faskes/api/faskes/?wilayah=&kantor=`), `import_faskes` | wilayah lain di Indonesia (cukup import) |
| `kredensial` | `Kredensial` (snapshot, versi), `IdentitasPLKK`, `IdentitasPemilik`, `AspekLegalitas`, services, aturan legalitas, stepper, dashboard, halaman identitas & legalitas | aspek sarana/lainnya, review, transisi status berikutnya |
| `documents` | `Dokumen` (jenis Izin Operasional, SIP, Daftar Dokter Aktif), `HasilEkstraksi`, `VerifikasiDokumen`, validasi upload, storage privat, workflow & view dokumen, system check template PDF | export PDF (overlay), PDF bertanda tangan |
| `ocr` | engine lokal tanpa DB: text layer PDF (pypdf), Tesseract CLI, render PDF scan (pypdfium2), parser field, parser daftar dokter | - |
| `sdm` | `AspekSDM`, `KandidatDokter`, `VerifikasiDaftarDokter`, `DokterTerverifikasi`, `LogDaftarDokter`, katalog 17 spesialisasi, deteksi duplikat, services verifikasi dua tahap, halaman SDM & Review Final | tautan dokter ↔ SIP (dikonfirmasi admin) |
| `sarpras` | `AspekSarpras`, `LogSarpras`, katalog 42 butir (`katalog.py`: butir, pilihan, nilai), services, halaman Sarana & Prasarana | - |
| `aspek_lainnya` | `AspekLainnya`, `LogAspekLainnya`, katalog 4 butir (`katalog.py`), services, halaman Aspek Lainnya | - |
| `scoring` | `sdm.py`: nilai jumlah dokter umum, Ada/Tidak, Nilai Aspek SDM (a); `sarpras.py`: Nilai Aspek Sarpras (b); `aspek_lainnya.py`: Nilai Aspek Lainnya (c); `kredensial.py`: bobot ×4/×3/×2, /319, kategori A/B/C — fungsi murni | - |
| `export_pdf` | `mapping.py` (koordinat isian), `snapshot.py`, `overlay.py` (reportlab + pypdf), `ExportPDF`, `PDFBertandaTangan`, validasi upload PDF, unduh admin, section Dokumen Akhir / Arsip | - |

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
  id, kredensial_id → Kredensial (PROTECT), jenis (IZIN_OPERASIONAL | SIP | DAFTAR_DOKTER_AKTIF),
  file (nama internal legalitas/<jenis>/<uuid>.<ext> atau daftar_dokter/<uuid>.<ext>), nama_file_asli, tipe_file (PDF|JPEG|PNG),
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

AspekSDM (sdm_aspeksdm)                            1—1 Kredensial (CASCADE), related_name aspek_sdm
  14 butir manual (apoteker ... sertifikasi_btls; BELUM_DIJAWAB | YA | TIDAK; CHECK per butir),
  verifikasi_tahap_1_id / daftar_final_id → VerifikasiDaftarDokter (PROTECT, null),
  nilai_aspek_a, rincian_nilai (JSON), daftar_final_dinilai_id, dinilai_pada, dinilai_oleh_id,
  diperbarui_oleh_id, created_at, updated_at

KandidatDokter (sdm_kandidatdokter)                N—1 Kredensial (PROTECT); SALINAN KERJA Tahap 1
  dokumen_id → Dokumen (PROTECT, null), hasil_ekstraksi_id → HasilEkstraksi (PROTECT, null), nomor_baris,
  teks_baris, sumber (OCR|MANUAL), saran parser terkunci (nama_ocr, kategori_saran, spesialisasi_saran,
  spesialisasi_lainnya_saran, status_aktif_saran, gelar_terdeteksi, catatan_parser, confidence),
  nilai kerja (nama, kategori, spesialisasi, spesialisasi_lainnya, status_aktif),
  status (DIPAKAI|DIHAPUS|DIGABUNG), digabung_ke_id → self, dokumen_sip_id → Dokumen (null, belum dipakai),
  diedit_manual, field_diubah, dibuat_oleh_id, diubah_oleh_id
  CHECK kategori/spesialisasi valid; spesialisasi hanya untuk spesialis; DIGABUNG ⇔ digabung_ke terisi

VerifikasiDaftarDokter (sdm_verifikasidaftardokter) APPEND-ONLY
  kredensial_id (PROTECT), tahap (TAHAP_1|FINAL), berdasarkan_id → self (wajib untuk FINAL),
  dokumen_sumber (JSON id/nama/sha256), ringkasan (JSON jumlah), diverifikasi_oleh_id, diverifikasi_pada

DokterTerverifikasi (sdm_dokterterverifikasi)      APPEND-ONLY, N—1 VerifikasiDaftarDokter
  kandidat_id (PROTECT), sumber/dokumen/baris, saran OCR + nilai terverifikasi berdampingan, status_aktif,
  status_kandidat, digabung_ke_id, diedit_manual, field_diubah, dokumen_sip_id
  UNIQUE (verifikasi_id, kandidat_id)

LogDaftarDokter (sdm_logdaftardokter)              APPEND-ONLY jejak audit
  kredensial_id, aksi, kandidat_id, kandidat_lain_id, dokumen_id, verifikasi_id, data (JSON), oleh_id, pada

AspekSarpras (sarpras_aspeksarpras)                1—1 Kredensial (CASCADE), related_name aspek_sarpras
  42 butir (kepemilikan ... pendaftaran_antrian_daring); masing-masing BELUM_DIJAWAB atau kode pilihan
  butir itu (CHECK per butir), nilai_aspek_b, rincian_nilai (JSON), dinilai_pada, dinilai_oleh_id,
  diperbarui_oleh_id, created_at, updated_at

LogSarpras (sarpras_logsarpras)                    APPEND-ONLY jejak audit
  kredensial_id (PROTECT), aksi (SIMPAN_DRAFT|SIMPAN_LANJUT), perubahan (JSON {butir: [lama, baru]}),
  nilai_aspek_b, nilai_sebelumnya, oleh_id, pada

AspekLainnya (aspek_lainnya_aspeklainnya)          1—1 Kredensial (CASCADE), related_name aspek_lainnya
  standar_pelayanan, prosedur_administrasi_pelaporan, kesediaan_aplikasi_plkk, kesediaan_logo_media_informasi
    (masing-masing BELUM_DIJAWAB | TIDAK | YA; CHECK per butir), nilai_aspek_c, rincian_nilai (JSON),
  dinilai_pada, dinilai_oleh_id, diperbarui_oleh_id, created_at, updated_at

LogAspekLainnya (aspek_lainnya_logaspeklainnya)    APPEND-ONLY jejak audit
  kredensial_id (PROTECT), aksi (SIMPAN_DRAFT|SIMPAN_LANJUT), perubahan (JSON {butir: [lama, baru]}),
  nilai_aspek_c, nilai_sebelumnya, oleh_id, pada

ExportPDF (export_pdf_exportpdf)                   APPEND-ONLY, N—1 Kredensial (PROTECT), related_name export_pdf
  versi (≥ 1), dibuat_oleh_id (SET NULL), dibuat_oleh_nama, dibuat_pada,
  nilai_a/b/c, nilai_berbobot_a/b/c, total_nilai_akhir, nilai_maksimum (319), persentase_exact (Fraction "p/q"),
  persentase_tampil ("79,94%"), kategori (A|B|C), snapshot (JSON), file (generated_pdf/<uuid>.pdf), nama_file,
  ukuran_byte, sha256, jumlah_halaman, template_sha256, versi_mapping, peringatan (JSON)
  UNIQUE (kredensial_id, versi); CHECK versi ≥ 1, kategori valid, ukuran > 0, total ≤ nilai_maksimum

PDFBertandaTangan (export_pdf_pdfbertandatangan)   APPEND-ONLY, N—1 ExportPDF (PROTECT), related_name pdf_bertanda_tangan
  revisi (≥ 1), menggantikan_id → self (PROTECT, null), file (signed_pdf/<uuid>.pdf), nama_file_asli, ukuran_byte,
  sha256, jumlah_halaman, jumlah_halaman_sesuai, peringatan (JSON), diupload_oleh_id (SET NULL), diupload_oleh_nama,
  diupload_pada
  UNIQUE (export_id, revisi); CHECK revisi ≥ 1, ukuran > 0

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
- **Aspek SDM**: sudah dibuat pada Tahap 4 (bagian 15, app `sdm`).
- **Aspek Sarana dan Prasarana**: sudah dibuat pada Tahap 5 (bagian 16, app `sarpras`).
- **Aspek Lainnya**: sudah dibuat pada Tahap 6 (bagian 17, app `aspek_lainnya`).
- **Audit trail**: model log perubahan (siapa, kapan, field, nilai lama → nilai baru)
  untuk koreksi data hasil OCR dan perubahan status.
- **Scoring** (`scoring`): fungsi murni. Nilai Aspek SDM (a) sudah ada di `scoring/sdm.py` (Tahap 4),
  Nilai Aspek Sarpras (b) di `scoring/sarpras.py` (Tahap 5), Nilai Aspek Lainnya (c) di
  `scoring/aspek_lainnya.py` (Tahap 6);
  dan nilai keseluruhan di `scoring/kredensial.py` (Tahap 7, bagian 18). **Keputusan Tahap 7:** nilai
  keseluruhan TIDAK disimpan sebagai snapshot saat Review (rencana lama); dihitung ulang setiap kali
  Review dibuka. Snapshot nilai dibuat bersama dokumen final pada tahap export (Tahap 8).
- **Export PDF**: sudah dibuat pada Tahap 8 (bagian 19, app `export_pdf`) dengan overlay pypdf + reportlab;
  template dibaca saja, hasil ke `storage/generated_pdf/`, PDF bertanda tangan ke `storage/signed_pdf/`.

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
- **Pengajuan ulang (sejak 2026-11).** Membuat kredensial untuk faskes + periode yang sudah ada
  TIDAK ditolak: pengajuan baru adalah draft kosong terpisah (ID sendiri) dengan `versi` = nomor
  urut pengajuan berikutnya (`services.nomor_pengajuan_berikutnya`, dihitung di bawah kunci baris
  faskes; constraint unik faskes + periode + versi tetap pengaman terakhir). Ini arti yang sama
  dengan nomor yang diberikan migrasi `kredensial.0002` kepada kredensial ganda lama. Tidak ada
  isian, dokumen, nilai, export, maupun kepemilikan yang disalin dari pengajuan lain; halaman
  "Buat Kredensial Baru" tidak lagi menautkan/menyebut pengajuan lain. "Revisi" dalam arti
  salinan data yang diedit (versi baru atas tindakan admin) tetap BELUM ada.
- Desain tidak bergantung pada asumsi "satu kredensial per faskes" atau "per periode".
- Semua data formulir, dokumen, hasil OCR, nilai, dan PDF mengacu ke **satu baris
  `Kredensial` (= satu versi)**, bukan ke `Faskes`, agar setiap versi lengkap dan terlacak.
- Kredensial yang sudah `COMPLETED` tidak diubah; revisi selalu membuat versi baru.
- **Migrasi data:** database lama boleh berisi kredensial ganda pada faskes + periode yang
  sama (model lama mengizinkannya). Migrasi `kredensial.0002` menomori ulang duplikat menurut
  waktu dibuat (paling lama = versi 1) sebelum constraint unik dipasang, mengisi snapshot dari
  master saat ini, dan membuat baris identitas kosong. Sudah diuji pada database sementara.

## 9. Business rule yang sudah dikunci (diimplementasikan Tahap 4-7)

```
Total Nilai Akhir = (Nilai Aspek a × 4) + (Nilai Aspek b × 3) + (Nilai Aspek c × 2)
                    a = Aspek SDM, b = Aspek Sarana dan Prasarana, c = Aspek Lainnya
Nilai Kredensial  = (Total Nilai Akhir / 319) × 100%
```

Nilai dokter umum (jumlah dihitung dari daftar dokter final, bukan input manual):

| Jumlah dokter umum | Nilai |
|---|---|
| 1–5 | 1 |
| 6 atau lebih | **nilai 2** (keputusan pemilik produk 2026-10-19: >= 6; tepat 6 sama dengan di atas 6) |
| 0 | belum ada aturan — juga harus ditolak eksplisit sampai dikonfirmasi |

Sejak Tahap 4 diterapkan di `apps/scoring/sdm.py: nilai_jumlah_dokter_umum`: 6 dan 0 berstatus
`NEEDS_REVIEW` (PERLU KONFIRMASI) tanpa nilai, Nilai Aspek (a) tidak final, dan "Simpan & Lanjutkan"
SDM ditolak ("Aturan penilaian untuk jumlah dokter umum tepat 6 belum dikonfirmasi.").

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

### 10a. Jenis faskes (fondasi multi-form RS / PLKK Pratama)

`Faskes.jenis_faskes`: `RUMAH_SAKIT`, `KLINIK`, `PUSKESMAS`, `BALAI_PENGOBATAN`, `PRAKTIK_DOKTER_BERSAMA`, `LAINNYA`,
`BELUM_DIVERIFIKASI` (default). Migrasi `faskes.0005` **tidak** memetakan `scope_rumah_sakit` ke jenis: scope lama
tidak punya bukti verifikasi yang dapat ditelusuri (`manage.py laporan_klasifikasi_faskes`, read-only). Tidak ada
klasifikasi dari nama/kode.

- **Pemetaan formulir** (`apps/faskes/klasifikasi.py`): RUMAH_SAKIT → RS; KLINIK/PUSKESMAS/BALAI_PENGOBATAN/
  PRAKTIK_DOKTER_BERSAMA → PRATAMA (butuh `FORMULIR_PRATAMA_AKTIF`); LAINNYA belum memiliki formulir; saat saklar
  routing hidup, BELUM_DIVERIFIKASI wajib diklasifikasikan dulu.
- **Tiga saklar terpisah, semua default mati**:

  | Saklar | Mengendalikan |
  |---|---|
  | `KLASIFIKASI_FASKES_AKTIF` | Routing formulir berdasarkan jenis (tidak lagi membuka halaman klasifikasi) |
  | `KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF` | Halaman pengelolaan `/faskes/klasifikasi/` + `/faskes/<id>/klasifikasi/`; efektif hanya bila `AUTH_WAJIB=True` |
  | `FORMULIR_PRATAMA_AKTIF` | Formulir Pratama; berlaku hanya bersama saklar routing |
  | `ROUTING_NAMA_FASKES_AKTIF` | Routing bawaan dari NAMA faskes untuk jenis BELUM_DIVERIFIKASI; berlaku hanya bersama saklar routing |

  Perubahan semantik yang disengaja (belum pernah aktif di Production): sebelumnya saklar routing juga membuka
  halaman klasifikasi. Kini pengelolaan dapat hidup sementara routing mati, sehingga petugas mengklasifikasikan
  bertahap tanpa memutus alur lama (lihat "Selaras scope"). Pengelolaan hidup + `AUTH_WAJIB=False` tetap 404 dan
  system check `faskes.W001` memperingatkan.
- **Routing dari nama faskes** (`apps/faskes/routing_nama.py` + `klasifikasi.tentukan_routing`, satu-satunya tempat keputusan,
  dipanggil `buat_kredensial` dengan baris faskes terkunci; UI Buat Draft tidak berubah). Prioritas: (1) klasifikasi
  TERVERIFIKASI selalu menang walau nama bertentangan; (2) jenis BELUM_DIVERIFIKASI + `ROUTING_NAMA_FASKES_AKTIF` +
  routing hidup: penanda per kata utuh (bukan potongan teks): `RS`/`RSUD`/"Rumah Sakit" → RS; `Klinik` → Pratama (jenis
  KLINIK, termasuk "Klinik Utama"); `Puskesmas`/"Pusat Kesehatan Masyarakat" → Pratama (jenis PUSKESMAS); "Balai Pengobatan"
  → Pratama (BALAI_PENGOBATAN); "Praktik Dokter Bersama" → Pratama (PRAKTIK_DOKTER_BERSAMA); tanpa penanda → RS sebagai DEFAULT
  routing; penanda bertentangan, penanda didahului NON/BUKAN ("Non RS"), atau bertentangan dengan `scope_rumah_sakit`
  yang tercatat → DITOLAK dan dilaporkan (tidak diputuskan diam-diam); cakupan lama bukan-RS atau mode ketat tidak
  pernah ditembus oleh default RS; Jenis Pratama (Klinik/Puskesmas/Balai pengobatan/Praktik dokter bersama) tidak pernah dialihkan ke RS bila Pratama mati. Hasilnya TIDAK
  pernah menulis `Faskes.jenis_faskes`/`scope`/log klasifikasi. Dasar dicatat di `Kredensial.dasar_formulir`
  (`TERVERIFIKASI` / `NAMA` / `DEFAULT_RS`; `""` = histori / alur lama, tidak direkonstruksi) dan snapshot jenis untuk
  Pratama = jenis dari nama. Pratama dari nama tetap terbuka selama master belum diklasifikasikan; begitu diklasifikasikan
  resmi dan bertentangan, pengisian terkunci (hasil tetap terbaca). Kata kunci lain ("Praktik dokter" tanpa "Bersama",
  Poliklinik, RSU/RSIA) tidak dikenali dan jatuh ke default RS: pantau dengan `manage.py laporan_routing_nama [--daftar]`
  (read-only, tidak bergantung saklar).
- **Saklar routing `KLASIFIKASI_FASKES_AKTIF`** (default mati): saat mati, jenis BELUM_DIVERIFIKASI dan RUMAH_SAKIT
  mengikuti aturan legacy `scope_eligible`: scope RUMAH_SAKIT diizinkan, NON_RUMAH_SAKIT ditolak, dan scope
  BELUM_DIVERIFIKASI mengikuti `KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI`. Saat hidup, `jenis_faskes` menjadi penentu,
  bukan scope: jenis RUMAH_SAKIT memakai formulir RS meskipun scope NON_RUMAH_SAKIT; jenis BELUM_DIVERIFIKASI ditolak.
  Dropdown menampilkan semua faskes master aktif + jenisnya; kredensial hanya dibuat bila formulir jenis itu
  tersedia (form, `buat_kredensial` dengan baris faskes terkunci, dan `Kredensial.clean`).
- **Jenis non-RS definitif** (`JENIS_BUKAN_RS`: Klinik, Puskesmas, Balai pengobatan, Praktik dokter bersama, Lainnya)
  **tidak pernah** memakai formulir RS, saklar hidup maupun mati dan apa pun `scope_rumah_sakit`-nya (scope dapat
  berubah terpisah, mis. direset ke Belum diverifikasi). Saklar mati: faskes ini juga disembunyikan dari dropdown.
  `buat_kredensial` selalu membaca ulang faskes dari database dengan kunci baris, jadi objek basi tidak dapat
  melewati guard.
- **Batas guard**: `Kredensial.objects.create(...)` langsung (tanpa service) tidak melewati guard, sama seperti
  aturan scope sebelumnya; seluruh jalur aplikasi (view, `seed_demo`) memakai `buat_kredensial` (dijaga test).
- **Otorisasi perubahan (default deny)**: saklar pengelolaan hidup **dan** `AUTH_WAJIB=True` **dan** pengguna login
  aktif **dan** izin `faskes.klasifikasi_jenis_faskes` yang diberikan **eksplisit** (langsung atau lewat grup; status
  superuser saja tidak cukup). Mode demo tanpa login: selalu ditolak (halaman 404). Anonim dialihkan ke halaman masuk
  oleh middleware; view sendiri juga menolak (403). Diperiksa di view (setiap metode) dan ulang di dalam transaksi.
- **Halaman** `/faskes/klasifikasi/` (GET saja): daftar faskes master aktif dengan filter Kanwil → Kantor Cabang, jenis
  (default Belum diverifikasi), dan pencarian kode/nama hanya untuk menemukan baris; ringkasan jumlah per jenis.
  `/faskes/<id>/klasifikasi/`: alasan wajib, dasar verifikasi opsional, penanda versi (jenis + id log terakhir) untuk
  menolak form basi (409). Baris faskes dikunci `SELECT ... FOR UPDATE`. Asal (`buat_kredensial` /
  `pengelolaan_klasifikasi`) tercatat di log dari daftar nilai tetap.
- **Pemberian izin** (`/admin` tidak dipasang): `manage.py kelola_izin_klasifikasi daftar|beri|cabut`
  (`apps/faskes/izin.py`). Default dry-run; menulis hanya dengan `--terapkan` + `--konfirmasi-database <nama>`. Tidak
  membuat akun dan tidak menerima email sebagai bukti: akun harus hasil Login Google aplikasi (username = email domain
  yang diizinkan, tanpa password lokal, aktif, pernah login). Satu akun per perintah; alasan, referensi persetujuan, dan
  operator wajib. Dicatat append-only di `LogIzinKlasifikasi` (migrasi `faskes.0006`).
- **Selaras scope**: RUMAH_SAKIT → scope RUMAH_SAKIT; jenis pasti lain → NON_RUMAH_SAKIT, agar klinik/puskesmas yang
  sudah diverifikasi tidak dapat memakai form RS lewat alur lama saat routing mati. Akibat yang disengaja selama
  klasifikasi bertahap: faskes yang ditetapkan non-RS langsung keluar dari dropdown RS; faskes yang belum
  diklasifikasikan tetap mengikuti aturan lama.
- **Audit** `LogKlasifikasiFaskes` (append-only): faskes + snapshot kode/nama, jenis & scope sebelum/sesudah, alasan,
  dasar verifikasi, petugas (`request.user`, FK PROTECT + snapshot username/email), asal, waktu. CHECK constraint
  menolak jenis sesudah = belum diverifikasi / tidak berubah, alasan atau aktor kosong.
- Kredensial yang sudah ada tidak disentuh oleh klasifikasi.

### 10b. Faskes baru / tidak ada di daftar (`FASKES_BARU_AKTIF`, default mati)

Permintaan mentor: faskes yang belum ada di master dapat dibuat kredensialnya dengan mengetik nama, memilih jenis faskes,
dan memilih formulir. Dua alur pada halaman "Buat Kredensial Baru" (UI dan URL yang sama):

- **Pilihan Kanwil**: wilayah demo fiktif `DEMO (Data Fiktif)` (buatan `seed_demo`) tidak ditawarkan
  (`Wilayah.objects.pilihan()`; POST manual ditolak). Barisnya dan kredensial demo lama tetap ada dan dapat dibuka.
  Statistik Wilayah/Faskes di dashboard juga hanya menghitung Kanwil nyata (tanpa wilayah demo dan faskesnya); filter
  Kanwil di halaman Klasifikasi Faskes memakai pilihan yang sama.
- **Nama Faskes = satu pemilih** (combobox `#pilih-faskes`, `static/js/kredensial_baru.js`): mengetik menyaring faskes
  kantor terpilih berdasarkan nama/kode, lalu satu faskes dipilih dari daftarnya (klik, atau panah + Enter; maks. 200 opsi
  tampil, selebihnya dipersempit dengan mengetik). Nilai terkirim tetap `<select name="faskes">` yang disembunyikan JS.
- **ALUR A — faskes master** (tidak berubah): Kanwil → Kantor Cabang → faskes dari daftar → kode otomatis → periode →
  formulir dari `klasifikasi.tentukan_routing`. Tidak ada pilihan formulir manual; isian ALUR B yang ikut terkirim
  diabaikan server (formulir tetap dari routing).
- **ALUR B — tombol "+ Faskes Baru / Tidak Ada di Daftar"** (di bawah pemilih, aktif setelah kantor dipilih, juga untuk
  kantor tanpa faskes). Tombol membuka panel 3a–3c, mengosongkan + menonaktifkan pemilih faskes, dan mengirim
  `faskes=baru`; "Batal, pilih dari daftar" atau mengganti wilayah/kantor menutup panel dan mengosongkan isiannya.
  Isian: Nama Faskes Baru (dirapikan: trim + spasi tunggal; 3–150 karakter;
  wajib berhuruf; tanpa karakter kontrol/tak terlihat), Jenis Faskes (Rumah Sakit, Klinik, Puskesmas, Balai Pengobatan,
  Praktik Dokter Bersama) dan Jenis Formulir (Formulir Pratama / Formulir Rumah Sakit) sebagai dua pilihan terpisah.
  Rekomendasi formulir = `FORMULIR_PER_JENIS` (sama dengan routing), tidak mengunci pilihan. Formulir Pratama hanya bila
  `KLASIFIKASI_FASKES_AKTIF` + `FORMULIR_PRATAMA_AKTIF` (opsi nonaktif "(belum tersedia)").
- **Tanpa Kode Faskes pada ALUR B**: faskes baru belum punya kode, jadi kolom "4. Kode Faskes" disembunyikan dan
  dinonaktifkan (tidak terkirim); `kode_faskes` yang tetap dikirim manual diabaikan dan tidak divalidasi. Entri baru diberi
  kode sementara internal `BARU-<8 heksa acak>` (`faskes_baru.kode_sementara`, bentrok dicoba ulang). Versi sebelumnya
  (PR #28, `faskes.0008`) sempat meminta kode diketik pengguna; entri seperti itu tetap sah, kodenya tidak diubah, dan dipakai
  ulang untuk kantor + nama yang sama.
- **Peringatan wajib dikonfirmasi** (server, bukan hanya JS): kombinasi berbeda dari rekomendasi (mis. RS + Pratama,
  Klinik + RS) dan nama mirip faskes lain pada Kanwil yang sama (master aktif maupun faskes baru lain: nama sama setelah
  normalisasi, inti nama sama tanpa kata jenis, atau kemiripan ≥ 0,88). Konfirmasi = centang + penanda isi peringatan
  (`faskes_baru.kode_konfirmasi`); nama/jenis/formulir/kantor diganti → konfirmasi ulang. Nama tidak pernah dipakai untuk
  merutekan formulir pada ALUR B.
- **Penyimpanan** (migrasi `faskes.0007`, `kredensial.0007`, `faskes.0008`): entri `Faskes` dengan `sumber=FASKES_BARU`
  (default database `MASTER` untuk semua baris lama), terikat Wilayah + Kantor Cabang terpilih, kode sementara `BARU-...`
  (atau kode isian pengguna untuk entri dari versi PR #28). CHECK: master
  tidak pernah berkode berawalan `BARU-` (tanpa beda huruf); faskes baru selalu `BELUM_DIVERIFIKASI` (jenis dan scope) dan
  berkantor; UNIQUE kode nasional (existing) + UNIQUE parsial (kantor, Lower(nama)) untuk faskes baru. Import master
  menolak kode berawalan `BARU-`, tidak merekonsiliasi/melaporkan entri faskes baru, dan BERHENTI sebelum ada perubahan
  bila kode di file sudah dipakai entri faskes baru (tidak pernah menjadikannya master otomatis).
  Kredensial: `dasar_formulir=FASKES_BARU`, `jenis_formulir` = pilihan pengguna, `jenis_faskes_snapshot` = jenis pilihan
  (CHECK: salah satu dari lima jenis; Pratama + Rumah Sakit hanya sah untuk dasar ini). Snapshot nama/kode/wilayah
  seperti biasa. Formulir tersimpan tidak berubah saat dibuka ulang, termasuk bila saklar diubah kemudian.
- **Faskes + periode**: entri (beserta kodenya) dipakai ulang untuk kantor + nama yang sama (tanpa beda huruf/spasi). Periode yang sama menjadi pengajuan baru bernomor berikutnya pada
  entri yang sama (tanpa tautan ke pengajuan lain). Kantor Cabang dikunci `SELECT ... FOR UPDATE` saat membuat (`buat_kredensial_faskes_baru`).
  Dua faskes berbeda bernama persis sama di satu kantor tidak dapat dibedakan (beri pembeda pada nama).
- **Bukan master**: `Faskes.objects.master()` dipakai dropdown/API, hitungan dashboard & halaman, halaman/daftar
  klasifikasi (faskes baru 404), import, dan laporan. `buat_kredensial` (ALUR A) menolak entri faskes baru. Klasifikasi
  resmi entri faskes baru tidak mungkin (CHECK constraint; halaman 404). Verifikasi/promosi ke master belum ada.
- **Tampilan**: penanda "Faskes Baru / Belum Diverifikasi" di dashboard, kepala halaman RS, formulir/hasil/PDF Pratama
  (kode ditandai "kode sementara" untuk `BARU-...`, atau "diisi pengguna" untuk entri dari versi PR #28; RS + Pratama: jenis Rumah sakit tidak ditandai pada pilihan Jenis formulir Pratama dan
  dicatat). PDF resmi RS tidak diberi tambahan (template resmi): nama faskes baru tercetak pada butir Nama.
- **Hapus Draft** (RS): entri faskes baru yang tidak lagi dipakai kredensial mana pun ikut terhapus dalam transaksi yang sama.
- Skor tidak berubah: Pratama tetap radio tanpa skor + `scoring.hitung` (maks 140); RS memakai alur existing.

## 10c. Kredensial per browser (mode demo tanpa login)

Saklar `KREDENSIAL_PER_BROWSER_AKTIF` (default mati; tidak berlaku bila `AUTH_WAJIB=True`). Kode: `apps/kredensial/pemilik.py`.

- **Identitas**: cookie `plkk_pemilik` berisi token acak 256 bit (`secrets.token_urlsafe(32)`), HttpOnly, SameSite=Lax,
  Secure (di luar DEBUG), berlaku 180 hari sejak draft terakhir dibuat. Dibuat saat browser pertama kali membuat draft
  (melihat halaman tidak memberi cookie). Server hanya menyimpan SHA-256-nya di `Kredensial.pemilik_browser` (migrasi
  `kredensial.0008`, kolom nullable + index). Bukan sesi Django (mode demo tidak memakai sesi; sesi login berakhir saat
  browser ditutup), bukan alamat IP, dan bukan ID kredensial.
- **Penjaga**: `PemilikBrowserMiddleware.process_view` untuk SEMUA route `kredensial/<int:pk>/...` (detail, formulir RS dan
  Pratama termasuk POST, review, hasil, dokumen + unduh, export/PDF, PDF bertanda tangan, hapus): 404 bila kredensial bukan
  milik browser ini, sama persis dengan ID yang tidak ada. Objek turunan (dokumen, kandidat, export) sudah dibatasi ke
  kredensial di URL. Dashboard memfilter query di server (daftar + hitungan status). Halaman diberi `Cache-Control: no-store`
  + `Vary: Cookie`.
- **Kredensial lama** (dibuat sebelum saklar hidup, `pemilik_browser` kosong): tidak ditetapkan ke siapa pun, tidak tampil,
  dan 404 untuk semua browser selama saklar hidup. Datanya tidak diubah; mematikan saklar mengembalikan perilaku lama.
- **Membuat ≠ membuka.** Cookie tidak pernah menghalangi PEMBUATAN: browser mana pun (tanpa cookie, cookie rusak, browser
  lain) dapat mengajukan ulang faskes + periode yang sudah ada; pengajuan baru milik browser pembuatnya. Hak MEMBUKA tetap
  per browser: pengajuan lama browser lain tetap 404 dan tidak disebut/ditautkan di halaman pembuatan.
- **Bukan autentikasi**: pemegang cookie (komputer bersama, cookie disalin) dapat membuka kredensial browser itu. Cookie
  dihapus / mode penyamaran ditutup / berpindah browser atau perangkat = kredensial sebelumnya tidak dapat dibuka dari sana.
- **Sementara, menuju login akun BPJS Ketenagakerjaan.** Token browser BUKAN bukti identitas petugas maupun Kantor
  Cabang: tidak dipakai untuk otorisasi apa pun selain membuka kredensial yang dibuat browser itu, dan satu browser tidak
  dianggap satu petugas atau satu Kantor Cabang. Setelah login resmi tersedia (AUTH_WAJIB=True), saklar ini otomatis tidak
  berlaku. Rencana penghubungan: kepemilikan berbasis akun memakai `Kredensial.dibuat_oleh` (FK pengguna yang sudah ada;
  pada mode demo terisi aktor sistem `system-demo`). Draft berbasis browser dapat diklaim petugas yang SUDAH login dari
  browser yang masih memegang cookie-nya (hash cookie = `pemilik_browser` -> isi `dibuat_oleh` dengan akun itu, lalu
  kosongkan `pemilik_browser`), dicatat di audit, satu kali per kredensial. Kredensial tanpa pemilik (historis) ditetapkan
  ke akun hanya lewat keputusan admin yang tercatat, bukan otomatis. Tidak ada data yang perlu dihapus untuk migrasi ini.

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
                                              └─ tidak → render (pypdfium2) → rapikan* → Tesseract → OCR_LOKAL
                      JPG/PNG: rapikan* → Tesseract → OCR_LOKAL
         (* ocr.praproses: luruskan kemiringan kecil + hapus garis tabel; Tesseract = program lokal atau
            library tesserocr di Vercel; batas waktu total OCR_BATAS_WAKTU_TOTAL_DETIK)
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

**Keamanan & privasi.** Tanpa autentikasi pengguna (aplikasi demo; lihat README). URL dokumen bersarang di bawah
kredensial dan dokumen dicari dengan `pk` **dan** `kredensial` (lain → 404); nilai kredensial di
body POST tidak dibaca. Storage `PenyimpananDokumenPrivat` tidak punya URL publik; unduh lewat
`documents:unduh` (`Cache-Control: no-store`, `nosniff`, content-type dari tipe hasil deteksi).
OCR hanya Tesseract di server aplikasi: program lokal via subprocess (timeout, gambar sementara langsung
dihapus) atau, di Vercel, library `tesserocr` di dalam proses (gambar dari memori, data bahasa
`apps/ocr/tessdata`); tidak ada layanan cloud. Log hanya berisi metadata (id, status, metode, jumlah karakter, durasi).

**Integrasi Tahap SDM.** Disiapkan di Tahap 4 sebagai FK nullable `KandidatDokter.dokumen_sip` (disalin ke
`DokterTerverifikasi.dokumen_sip`); belum ada UI dan tidak pernah diisi otomatis berdasarkan nama.
Aturan legalitas Tahap 3 tidak berubah.

## 14. Keputusan yang perlu dikonfirmasi

1. **Aturan 0 dokter umum** — belum ada business rule; berstatus PERLU KONFIRMASI dan memblokir finalisasi Aspek SDM.
   (Tepat 6 sudah diputuskan: >= 6 bernilai 2.)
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
11. **Tahap 4 — perlu dikonfirmasi:** (a) apakah dokter gigi (drg.) dihitung pada "Total dokter aktif"
    (saat ini: ya, kategori "Dokter lainnya"); (b) peta gelar lama `Sp.S` → Saraf dan `Sp.THT` → THT-KL;
    (c) apakah daftar dokter boleh dikonfirmasi bila ada halaman PDF di luar batas OCR (saat ini: peringatan,
    admin menambah manual); (d) ejaan UI "Anastesi" dan "Orthopedi dan traumatology" mengikuti formulir,
    sedangkan salah ketik yang jelas ("adminsitrasi", "Sertfikasi", "Supprots") ditulis benar di UI.
12. **Tahap 5 — perlu dikonfirmasi:** (a) Tempat parkir = satu pilihan dari empat (bukan dijumlahkan);
    (b) "Dokumen SPPL" cukup jawaban Ya/Tidak tanpa upload; (c) salah ketik "kendaran", "adminitrasi",
    "kepuasaan" ditulis benar di UI. Tidak ada aturan nilai Sarpras yang berstatus PERLU KONFIRMASI (bagian 16).
13. **Tahap 6:** tidak ada aturan nilai Aspek Lainnya yang berstatus PERLU KONFIRMASI dan tidak ditemukan salah
    ketik pada bagian D. Catatan kecil: bagian D tidak memiliki baris judul tabel (Kategori/Pemantauan/Bobot/Nilai);
    angka di samping pilihan diperlakukan sebagai nilai pilihan, sama seperti bagian C (bagian 17).
14. **Tahap 7 — perlu dikonfirmasi:** (a) rentang B "50% - 75%" dibaca inklusif (formulir tidak menyatakannya
    eksplisit); (b) formulir tidak mengatur konsekuensi jawaban **Tidak** pada Legalitas (mis. tanpa Izin Operasional):
    saat ini jawaban Tidak yang sah menurut aturan Tahap 3 tidak menahan nilai; (c) nilai a/b/c wajib sudah dicatat lewat
    "Simpan & Lanjutkan" sebelum nilai kredensial FINAL; (d) persentase ditampilkan dengan koma desimal (locale Indonesia).
15. **Tahap 8 — perlu dikonfirmasi (keputusan sementara, mudah diubah di `mapping.py`/`snapshot.py`):** (a) pilihan
    ditandai dengan ✓ di kiri label (bukan dilingkari); (b) catatan kendali dokumen kecil di margin bawah setiap halaman
    (kode faskes, periode, versi export, waktu, nomor halaman) — di luar tabel formulir, dapat dihapus dari mapping bila
    tidak dikehendaki; (c) jumlah dokter umum ditulis "(jumlah dokter umum: N)" di samping pilihan 1-5 / > 6; (d) e-mail
    kosong (opsional sejak Tahap 2) ditulis "-"; (e) nilai butir yang terpotong pergantian halaman (Orthopedi, Koran)
    ditulis di potongan sel pertama; (f) blok tempat/tanggal, nama, dan jabatan penandatangan diisi tangan; (g) status
    kredensial diubah server hanya setelah export/upload berhasil (patch sinkronisasi status, bagian 2; semula tidak diubah); (h) batas PDF bertanda tangan 20 MB / 20 halaman; (i) teks yang harus
    dipotong tetap boleh diexport tetapi versinya ditandai PERLU REVIEW.

## 15. Aspek SDM, daftar dokter aktif, dan verifikasi dua tahap (Tahap 4)

> **Pembaruan (penyederhanaan SDM, masukan mentor).** Credential BARU memakai alur input jumlah: satu dokumen
> `Dokumen` jenis `REKAP_SIP_DOKTER` (satu current per kredensial) + 18 kolom `AspekSDM.jumlah_*` (NULL = belum diisi,
> 0 = tidak ada, tanpa batas atas bisnis; BigInt hanya batas teknis). Model daftar dokter di bawah TIDAK dihapus dan tetap
> dipakai credential lama. Alur ditentukan `AspekSDM.memakai_daftar_dokter` (jumlah/Rekap terisi -> baru; daftar final, snapshot
> Tahap 1, kandidat, atau dokumen daftar dokter -> lama; kosong -> baru). Aturan nilai (`apps/scoring/sdm.py`), 33/57/8, bobot 4/3/2,
> dan 319 tidak berubah; `ringkasan_final()` mengembalikan dict berbentuk sama sehingga Review, snapshot, dan mapping PDF tidak berubah.
> OCR untuk Rekap SIP hanya teks pendukung (parser `rekap_sip` tidak membuat kandidat). Bagian di bawah menjelaskan alur lama.

**Struktur.** App baru `sdm` (model terpisah dari `Kredensial`). `AspekSDM` 1—1 `Kredensial` menyimpan
14 butir manual (3-state) dan penunjuk daftar dokter; jumlah dokter **tidak pernah** disimpan sebagai input.
File daftar dokter adalah `Dokumen` jenis `DAFTAR_DOKTER_AKTIF` (validasi, nama UUID, storage privat, unduh
admin-only sama dengan Tahap 3; beberapa file boleh current sekaligus; "keluarkan dari daftar" =
`is_current=False`, file tetap).

**Lapisan data dokter.**

| Lapis | Model | Sifat |
|---|---|---|
| Teks mentah + keluaran parser per dokumen | `HasilEkstraksi` (documents) | append-only |
| Kandidat (usulan OCR + nilai kerja Tahap 1) | `KandidatDokter` | dapat diedit selama Tahap 1; saran parser dikunci (`save()` menolak); tidak pernah dihapus (DIHAPUS/DIGABUNG) |
| Snapshot Tahap 1 | `VerifikasiDaftarDokter(TAHAP_1)` + `DokterTerverifikasi` | append-only; memuat semua kandidat (termasuk dihapus/digabung) dengan nilai OCR dan nilai verifikasi berdampingan |
| Daftar FINAL | `VerifikasiDaftarDokter(FINAL)` + `DokterTerverifikasi` | append-only; baris disalin dari snapshot TAHAP_1 yang direview |
| Jejak audit | `LogDaftarDokter` | append-only: upload, ekstraksi, ubah (sebelum→sesudah), tambah, hapus, pulihkan, gabung, tetap pisah, tahap 1, kembali ke tahap 1, final |

**Status alur** (dihitung dari `AspekSDM`, tidak disimpan terpisah): `TAHAP_1` (salinan kerja terbuka) →
`MENUNGGU_REVIEW` (`verifikasi_tahap_1` terisi; salinan kerja terkunci) → `FINAL` (`daftar_final` terisi).
"Kembali ke Verifikasi Tahap 1" mengosongkan kedua penunjuk (snapshot lama tetap) dan catatan nilai.
Finalisasi menerima id snapshot TAHAP_1 dari halaman Review sebagai penanda versi; bila bukan snapshot yang
sedang menunggu review milik kredensial di URL, ditolak.

**Syarat Konfirmasi Verifikasi Tahap 1** (`services.masalah_tahap_1`): ≥ 1 dokumen current, semua dokumen
sudah diekstraksi (berhasil/gagal), ≥ 1 dokter aktif, tidak ada dokter aktif *Belum terklasifikasi*,
spesialis memiliki spesialisasi (dan teks bila "lainnya"), semua kemungkinan duplikat diputuskan.
Kandidat tidak aktif boleh tetap *Belum terklasifikasi* (tidak dihitung).

**Parser** (`ocr/parser_daftar_dokter.py`, fungsi murni): baris kandidat = memuat gelar `dr./drg./Dr` atau
`Sp.xx`, atau bernomor urut + ≥ 2 kata (bukan tanggal). Nama disimpan beserta gelar; kolom keterangan
dipisah (tab, `|`, ≥ 2 spasi, token berangka, kata kunci di ujung). Saran kategori: `Sp.<kode>` → 17 kategori
resmi (`sdm/katalog.py`), gelar spesialis lain yang dikenal → "lainnya", `dr.` → umum, `drg.` → dokter
lainnya. Tidak yakin → BELUM_TERKLASIFIKASI + catatan. Catatan: peta `Sp.S` (gelar lama saraf) dan `Sp.THT`
(gelar lama THT-KL) hanya saran dan perlu dicek admin.

**Duplikat** (`sdm/duplikat.py`): SAMA (normalisasi huruf besar/kecil, spasi, tanda baca; gelar ikut), GELAR_BERBEDA
(nama tanpa gelar sama), MIRIP (rasio SequenceMatcher ≥ 0,9, panjang ≥ 8). Tidak ada merge otomatis;
"Tetap pisah" tersimpan sebagai log dan pasangan itu tidak ditampilkan lagi.

**Perhitungan** (`services.hitung_ringkasan` + `scoring/sdm.py`) hanya dari baris FINAL dengan status
DIPAKAI dan aktif: dokter umum, spesialis (per 17 kategori + lainnya), dokter lainnya, total.
Nilai Aspek (a) = nilai dokter umum + Ada/Tidak 17 spesialisasi + 6 tenaga kesehatan + 3 tenaga lainnya +
5 sertifikasi (maks. 33). Pembobotan, total akhir, /319, dan kategori **tidak** dihitung di Tahap 4.

**Keamanan.** Semua view di bawah `/kredensial/<pk>/sdm/`; kandidat/dokumen dicari dengan pk **dan**
kredensial URL (lain → 404); field tabel kandidat hanya dibaca untuk kandidat milik kredensial ini; service
memeriksa kepemilikan lagi. Aksi legalitas (`documents:konfirmasi/proses/ganti`) menolak dokumen daftar dokter
(404). Kredensial di luar DRAFT/IN_PROGRESS dikunci.

## 16. Aspek Sarana dan Prasarana (Tahap 5)

**Sumber.** Bagian "C. ASPEK SARANA DAN PRASARANA" template PDF resmi (halaman 2-4), dibaca dengan
pypdf/pdftotext dan dicek visual. Angka pada kolom "Bobot" adalah nilai pilihan (kolom "Nilai" kosong untuk
diisi), sama seperti bagian SDM. Test `apps/sarpras/tests/test_katalog.py` mem-parse bagian C dari PDF resmi
dan membandingkannya dengan katalog (kelompok, nomor, redaksi, pilihan, nilai).

| Kelompok | Butir | Maks. |
|---|---|---|
| Bangunan | 8: Kepemilikan (Sewa/Pinjam Pakai 0, Milik 1), Berada di jalan utama 1, Akses jalan (Satu arah 0, Dua arah 1), Dilewati kendaraan umum 1, Tempat parkir (Tidak ada 0, roda dua 1, roda empat 1, roda dua dan empat 2), Sarana air bersih 1, Genset 2, Dokumen SPPL 1 | 10 |
| Ruangan | 19: Ruang tunggu 1, pendaftaran 1, pemeriksaan 2, gawat darurat 2, rawat jalan 2, rawat inap 2, operasi 2, rawat intensif 2, radiologi 2, laboratorium 1, apotek/farmasi 1, rehabilitasi medik 2, pengelolaan limbah 1, Kamar jenazah 1, administrasi dan manajemen 1, rekam medis 1, Toilet pasien 1, Kantin 1, Ruang ibadah 1 | 27 |
| Prasarana di ruang tunggu | 9: Dispenser/air mineral 1, Pendingin ruangan 1, Tempat sampah medis 1, non-medis 1, Televisi 1, Koran dan/atau majalah 1, Sistem antrian 2, Sistem kepuasan pelayanan 1, Jaringan internet (WIFI) 1 | 10 |
| Prasarana lainnya | 3: Ambulans 2, Sistem Instalasi Gas medik 2, APAR 2 | 6 |
| Layanan tambahan lainnya | 3: Perawatan di rumah (homecare) 2, Telemedicine 1, Pendaftaran antrian daring (online) 1 | 4 |

Butir Tidak/Ya bernilai Tidak = 0 dan Ya = angka di tabel. **Nilai Aspek (b) = jumlah nilai pilihan terpilih,
maksimum 57.** Cek silang dengan pembagi formulir: 33 × 4 + 57 × 3 + 8 × 2 = 319 (a maks. 33, c maks. 4 butir × 2).

**Struktur.** `apps/sarpras/katalog.py` (Python murni) adalah satu-satunya definisi butir/pilihan/nilai; model,
form, aturan nilai, dan template membacanya (tidak ada angka di template/view). `AspekSarpras` menyimpan satu
kolom per butir: `BELUM_DIJAWAB` atau kode pilihan butir itu sendiri (form + service + CHECK database).
`apps/scoring/sarpras.py` menghitung per butir dan per kelompok; butir belum dijawab = BELUM_LENGKAP; pilihan
yang nilainya belum dikonfirmasi (`Pilihan.nilai = None`) = NEEDS_REVIEW (tidak ada pada formulir saat ini).
Nilai b hanya final bila semua butir final.

**Alur.** Simpan Draft: boleh kosong/sebagian, nilai tercatat dikosongkan. Simpan & Lanjutkan: 42 butir wajib,
tidak ada NEEDS_REVIEW; Nilai Aspek (b) dihitung ulang di server lalu dicatat (`nilai_aspek_b`,
`rincian_nilai`, `dinilai_pada/oleh`); status kredensial tidak berubah; sejak Tahap 6 lanjut ke halaman Aspek Lainnya. SDM "Simpan &
Lanjutkan" kini menuju halaman Sarpras (aturan SDM tidak berubah). Kredensial lama mendapat baris kosong
lewat migrasi `sarpras.0002`; `buat_kredensial` membuatnya untuk kredensial baru.

**Keamanan.** Tanpa autentikasi pengguna (aplikasi demo). Kredensial dari URL (`/kredensial/<pk>/sarana-prasarana/`, lain → 404);
field POST di luar katalog (id kredensial, nilai/skor) tidak dibaca; kode pilihan di luar pilihan butir
ditolak ("Pilihan tidak valid."), juga saat Simpan Draft. Kredensial di luar DRAFT/IN_PROGRESS dikunci.
Admin Django hanya-baca. Audit: `LogSarpras` append-only (perubahan lama → baru, nilai, siapa, kapan).

**Redaksi.** Salah ketik yang jelas pada formulir ditulis benar di UI (keputusan sama dengan Tahap 4):
"kendaran" → "kendaraan", "adminitrasi" → "administrasi", "kepuasaan" → "kepuasan". Teks asli disimpan di
`Butir.label_pdf`; template PDF resmi tidak diubah.

**Perlu dikonfirmasi (tidak memblokir penilaian).** (a) Tempat parkir diperlakukan sebagai **satu pilihan**
dari empat (RS dengan parkir roda dua dan empat memilih "roda dua dan empat" = 2, bukan 1 + 1); konsisten dengan
maks. 2 per butir dan total 319. (b) Butir 8 "Dokumen SPPL" hanya dijawab Ya/Tidak; tidak ada upload dokumen
pada Tahap 5. (c) "Akses jalan" hanya punya dua pilihan (Satu arah/Dua arah) sesuai formulir.

## 17. Aspek Lainnya (Tahap 6)

**Sumber.** Bagian "D. ASPEK LAINNYA" template PDF resmi (halaman 4), dibaca dengan pypdf/pdftotext dan dicek
visual. Test `apps/aspek_lainnya/tests/test_katalog.py` mem-parse bagian D dari PDF resmi dan membandingkannya
dengan katalog (nomor, redaksi, pilihan, nilai).

| No | Butir | Pilihan |
|---|---|---|
| 1 | Standar pelayanan | Tidak 0, Ya 2 |
| 2 | Prosedur administrasi dan pelaporan | Tidak 0, Ya 2 |
| 3 | Kesediaan menggunakan aplikasi PLKK | Tidak 0, Ya 2 |
| 4 | Kesediaan memasang logo PLKK dan media informasi | Tidak 0, Ya 2 |

**Nilai Aspek (c) = jumlah nilai pilihan terpilih, maksimum 8.** Cek silang (hanya konsistensi, tidak
diimplementasikan): 33 × 4 + 57 × 3 + 8 × 2 = 319.

**Struktur.** Sama dengan Sarpras. `apps/aspek_lainnya/katalog.py` adalah satu-satunya definisi butir/pilihan/
nilai (memakai dataclass `Butir`/`Pilihan` dari katalog Sarpras); model, form, aturan nilai, dan template membacanya.
`AspekLainnya` menyimpan satu kolom per butir: `BELUM_DIJAWAB` atau kode pilihan butir itu (form + service + CHECK
database). `apps/scoring/aspek_lainnya.py` memakai `nilai_butir` Sarpras: belum dijawab = BELUM_LENGKAP (bukan 0),
pilihan tanpa nilai = NEEDS_REVIEW (tidak ada pada formulir saat ini). Nilai c hanya final bila semua butir final.

**Alur.** Simpan Draft: boleh kosong/sebagian/lengkap; nilai tercatat dikosongkan. Simpan & Lanjutkan: 4 butir
wajib, tidak ada NEEDS_REVIEW; nilai c dihitung ulang di server lalu dicatat (`nilai_aspek_c`, `rincian_nilai`,
`dinilai_pada/oleh`); status kredensial tidak berubah; sejak Tahap 7 menuju halaman Review (bagian 18).
Sarpras "Simpan & Lanjutkan" kini menuju halaman Aspek Lainnya (aturan Sarpras tidak berubah). Kredensial lama
mendapat baris kosong lewat migrasi `aspek_lainnya.0002`; `buat_kredensial` membuatnya untuk kredensial baru.

**Keamanan.** Tanpa autentikasi pengguna (aplikasi demo). Kredensial dari URL (`/kredensial/<pk>/aspek-lainnya/`, lain → 404);
field POST di luar katalog (id kredensial, nilai/skor/subtotal) tidak dibaca; kode pilihan di luar pilihan butir
dan lebih dari satu nilai untuk satu butir ditolak ("Pilihan tidak valid."), juga saat Simpan Draft. Kredensial
di luar DRAFT/IN_PROGRESS dikunci (view mengalihkan ke ringkasan, service menolak). Admin Django hanya-baca.
Audit: `LogAspekLainnya` append-only (perubahan lama → baru, nilai, siapa, kapan); draft tanpa perubahan tidak
dicatat (pola sama dengan `LogSarpras`).

## 18. Review keseluruhan + nilai kredensial (Tahap 7)

**Sumber.** Tabel penilaian akhir template PDF resmi (halaman 4), dibaca dengan pypdf/pdftotext dan dicek visual:
kolom (p) No, (q) Nilai Aspek a/b/c, (r) Total Nilai, (s) Bobot 4/3/2, (t) = (r) × (s); "Total Nilai Akhir";
"Nilai Kredensial = (Total Nilai Akhir/319) * 100%"; kriteria "> 75%" A, "50% - 75%" B, "< 50%" C. Formulir tidak
menulis eksplisit apakah 50% dan 75% inklusif; rentang "50% - 75%" dibaca inklusif (tepat 50% dan tepat 75% = B),
sesuai keputusan bisnis. Untuk total integer 0-319 tidak ada total yang tepat 50% atau 75% (159 → 49,84% C,
160 → 50,16% B, 239 → 74,92% B, 240 → 75,24% A). Formulir tidak menyebut Legalitas pada tabel ini.

**Struktur.**

| Lapis | Modul | Isi |
|---|---|---|
| Aturan murni | `apps/scoring/kredensial.py` | konstanta bobot/maksimum (33/57/8, 319), `hitung_nilai_kredensial(a, b, c, alasan_belum_siap)`, `kategori_kredensial(persentase)`, `persentase_kredensial(total)`, `bulatkan_persentase` |
| Prasyarat + ringkasan | `apps/kredensial/review.py` | `susun_review(kredensial)`: satu `BagianReview` per bagian (status, alasan, peringatan, ringkasan) memakai aturan Tahap 2-6 yang ada; `nilai_kredensial_final` untuk stepper |
| Halaman | `kredensial:review` (`ReviewView`, GET saja) + `kredensial/review.html` | tidak ada rumus di view/template |

**Presisi.** Persentase disimpan sebagai `fractions.Fraction` (eksak); kategori dari nilai eksak. Tampilan memakai
`Decimal` 2 desimal (ROUND_HALF_UP), tidak pernah dipakai menentukan kategori. Float ditolak (`TypeError`).

**Prasyarat FINAL.** Identitas PLKK & Pemilik lengkap (`field_kosong`); Legalitas `validasi_jawaban(lengkap=True)`
pada tanggal hari ini (aturan Tahap 3 tidak ditulis ulang; dokumen yang belum VERIFIED/kedaluwarsa pada butir berjawaban
Tidak hanya menjadi **peringatan**); SDM `validasi_jawaban` + `evaluasi_sdm` final (0/6 dokter umum = PERLU KONFIRMASI,
tanpa nilai otomatis); Sarpras/Aspek Lainnya semua butir terjawab dan final. Selain itu nilai a/b/c yang **tercatat**
saat "Simpan & Lanjutkan" harus sama dengan hasil hitung ulang (SDM juga untuk daftar final yang sama): jawaban yang hanya
disimpan lewat Simpan Draft membuat bagian "Lengkap" di stepper tetapi Review meminta Simpan & Lanjutkan. Nilai yang
dipakai selalu hasil hitung ulang.

**Persistensi & status.** Tidak ada model/migrasi baru; nilai keseluruhan tidak disimpan oleh Review (snapshot nilai
dibuat bersama dokumen pada export PDF resmi, Tahap 8, bagian 19). Status kredensial tidak
diubah (transisi ke `READY_FOR_EXPORT` belum diimplementasikan karena akan mengunci formulir dan butuh aksi eksplisit
pada tahap export). Review tetap dapat dibuka pada status terkunci (tanpa tautan Edit).

**Navigasi.** Stepper: langkah Review tersedia ("Siap dinilai" bila FINAL); Aspek Lainnya "Simpan & Lanjutkan" menuju
Review ("Data Aspek Lainnya berhasil disimpan. Lanjutkan ke Review."); ringkasan kredensial menautkan Review.

**Keamanan.** Tanpa autentikasi pengguna (aplikasi demo); kredensial dari URL (tidak ada → 404); hanya GET (metode lain → 405); tidak
ada nilai yang dibaca dari request; GET tidak menulis ke database.

## 19. Dokumen akhir: export PDF resmi, PDF bertanda tangan, arsip (Tahap 8)

**Prinsip.** Template resmi tetap dokumen dasar dan **immutable**: hanya dibuka `rb`, SHA-256 dicek terhadap
`settings.OFFICIAL_PDF_TEMPLATE_SHA256` sebelum setiap export (berbeda/hilang → export ditolak), dan setiap export
menghasilkan file **baru**. PDF tidak dibuat ulang dari HTML dan tidak dirasterisasi.

```
POST generate ─ kunci baris Kredensial (select_for_update; nomor versi serial)
              ─ review.susun_review(tanggal acuan hari ini)  ── tidak FINAL → ditolak (alasan = alasan Review)
              ─ snapshot.susun_snapshot(Review)               ── data yang DINILAI Review (BagianReview.data/evaluasi)
              ─ baca template (rb) + cek SHA-256
              ─ overlay.buat_pdf: reportlab menggambar 1 halaman transparan per halaman template (koordinat dari
                mapping.py) → pypdf merge_page ke salinan template → baca ulang: jumlah & ukuran halaman = template
              ─ simpan storage/generated_pdf/<uuid>.pdf → ExportPDF(versi n+1)  [gagal → file dihapus, tidak ada baris]
```

| Lapis | Modul | Isi |
|---|---|---|
| Koordinat | `export_pdf/mapping.py` | data saja: `Teks`, `Multibaris`, `Tanda`, `Pilihan` (+ sel nilai), `Area` tanda tangan, `FOOTER`; `VERSI_MAPPING` |
| Data | `export_pdf/snapshot.py` | `susun_snapshot` (Review FINAL → JSON) dan `isian` (snapshot → {kunci mapping: nilai}) |
| Rendering | `export_pdf/overlay.py` | fungsi murni bytes → bytes; font standar PDF Helvetica (tanpa file font), tanda ✓ vektor |
| Workflow | `export_pdf/services.py` | `buat_export`, `upload_pdf_bertanda_tangan`, `konteks_arsip` |
| UI | `export_pdf/views.py` + `_arsip.html` | Generate (POST, hanya di Review), unduh, upload; section di Review & Ringkasan |

**Mapping.** Koordinat (pt, asal kiri-bawah) diukur dari teks dan garis tabel template, dicek pada render, dan
diverifikasi otomatis oleh `tests/test_mapping.py` dengan pypdfium2: teks di kanan setiap tanda = label pilihan yang
benar (dari katalog Tahap 2-7), di kirinya ":", sel nilai kosong pada template, kunci lengkap (13 identitas, 8 legalitas,
1 + 17 + 14 SDM, 42 Sarpras, 4 Aspek Lainnya, nilai/tabel akhir/kategori), tidak ada elemen yang tumpang tindih atau masuk
area tanda tangan. Daftar isian per halaman:

| Halaman | Isian |
|---|---|
| 1 | Identitas PLKK (Nama, Alamat 2 baris, Kode Pos, Telepon, e-mail, NPWP, ✓ Jenis, ✓ Status Kepemilikan, dokter PJ + telepon), Identitas Pemilik (3), A. Legalitas ✓ Ya/Tidak (8), B. SDM: ✓ + nilai dokter umum (+ jumlah), spesialis Penyakit dalam s.d. Orthopedi (✓ Tidak) |
| 2 | Orthopedi (✓ Ada), spesialis Urologi s.d. Gizi klinik, tenaga kesehatan 3-8, tenaga lainnya 1-3, sertifikasi 1-5, Nilai Aspek (a); C. Sarpras Bangunan 1-4 |
| 3 | Sarpras Bangunan 5-8, Ruangan 1-19, Prasarana ruang tunggu 1-6 (Koran: ✓ Tidak + nilai) |
| 4 | Koran (✓ Ya), Prasarana ruang tunggu 7-9, Prasarana lainnya 1-3, Layanan tambahan 1-3, Nilai Aspek (b); D. Aspek Lainnya 1-4, Nilai Aspek (c); tabel (r) a/b/c, (t) a×4/b×3/c×2, Total Nilai Akhir, Nilai Kredensial, ✓ kategori A/B/C. Blok tanda tangan: **kosong** |
| 1-4 | catatan kendali dokumen di margin bawah (y 40 pt) |

**Teks panjang.** Satu baris: diperkecil 0,25 pt per langkah sampai `ukuran_min`, lalu dipotong "..." + peringatan.
Alamat: dibungkus per kata ke 2 baris formulir (kata sangat panjang dipecah), diperkecil, lalu dipotong + peringatan.
Karakter di luar WinAnsi diganti "?" + peringatan. Peringatan disimpan di `ExportPDF.peringatan` dan versi ditandai
PERLU REVIEW; layout tidak pernah rusak.

**Nilai.** Tidak ada rumus di Tahap 8: a/b/c, nilai berbobot, total, persentase eksak (`Fraction`, disimpan sebagai
"p/q"), persentase tampil (2 desimal, koma), dan kategori disalin dari `HasilNilaiKredensial` Tahap 7; nilai per butir dari
hasil aturan Tahap 4-6 (`BagianReview.evaluasi`). `snapshot.py` hanya memeriksa konsistensi (jumlah nilai butir = nilai
aspek). `review.py` hanya ditambah `BagianReview.data`/`evaluasi` (data yang dinilai), tanpa perubahan aturan.

**Versi, snapshot, status.** `ExportPDF` dan `PDFBertandaTangan` memakai `_AppendOnlyModel` (save ulang, update/delete
massal, dan delete ditolak). Export ulang = versi baru; revisi PDF bertanda tangan = baris baru (`menggantikan`), yang
berlaku = revisi terakhir. Status versi dihitung: `GENERATED` bila belum ada PDF bertanda tangan, `SIGNED_UPLOADED` bila
ada — tidak ada kolom yang di-UPDATE. `Kredensial.status` ikut ditetapkan setelah export/upload berhasil (lihat bagian 2).

**Upload PDF bertanda tangan.** `validators.periksa_pdf_bertanda_tangan`: ekstensi .pdf → validasi Tahap 3
(`periksa_file_upload`: kosong, ukuran, magic bytes `%PDF-`, struktur pypdf, SHA-256) → dapat dibuka (PDF berpassword
ditolak), 1 s.d. `PDF_BERTANDA_TANGAN_MAKS_HALAMAN` halaman. Semua sebelum menulis ke storage. Peringatan (tetap diterima):
jumlah halaman ≠ PDF export, file identik dengan PDF export, identik dengan revisi sebelumnya, versi bukan yang terbaru.
Keaslian tanda tangan tidak diperiksa.

**Keamanan.** Tanpa autentikasi pengguna (aplikasi demo). URL: `/kredensial/<pk>/dokumen-akhir/generate/` (POST),
`v<versi>/unduh/`, `v<versi>/bertanda-tangan/upload/` (POST), `v<versi>/bertanda-tangan/r<revisi>/unduh/`; export dicari
dengan kredensial **dan** versi, PDF bertanda tangan dengan export **dan** revisi (lain → 404). Body POST tidak dibaca untuk
nilai/versi/kredensial. File di storage privat tanpa URL publik, nama UUID (nama dari user hanya metadata), unduh dengan
`Cache-Control: no-store` + `nosniff`, tanpa path storage.

**Atomik.** Semua pemeriksaan dan pembuatan PDF terjadi sebelum menulis apa pun; file disimpan lalu baris dibuat di dalam
transaksi; error apa pun (generasi, storage, database, bentrok versi) → file yang terlanjur tersimpan dihapus, tidak ada baris.

**Catatan.** pypdf mencatat peringatan "Object 2 0 not defined." saat membaca template: berasal dari struktur internal file
template (dibuat Google Sheets), tidak memengaruhi hasil, dan template sengaja tidak diperbaiki/diubah.

---

## 15. Master faskes 11 Kanwil: Wilayah → Kantor Cabang → Faskes

**Sumber:** `data/raw/PLKK_AKTIF_11_KANWIL.xlsx` (lokal, tidak masuk Git). Audit: 1 sheet, 4.325 baris, 11 Kanwil, 125 kantor
cabang, 4.325 kode PLKK unik (tidak ada kode dengan lebih dari satu nama/kantor/wilayah), tidak ada nilai kosong pada 4 kolom
master; 311 sel perlu dirapikan spasinya (224 kantor, 87 nama). Nama faskes tidak unik (61 nama dipakai >1 kode), karena itu
nama tidak pernah menjadi kunci.

**Skema (migrasi `faskes.0004`, aditif):** model `KantorCabang(wilayah, nama)` (unik per wilayah tanpa beda huruf);
`Faskes.kantor` (FK nullable, `PROTECT`); constraint `(wilayah, kode_faskes)` diganti `kode_faskes` unik nasional (fakta master;
aman untuk data lama karena hanya satu wilayah). `kantor` kosong hanya untuk faskes lama yang tidak ada di master terbaru.

**Import:** `import_faskes --master-plkk` memperluas importer existing (bukan mekanisme kedua); rekonsiliasi berdasarkan kode,
idempoten, tanpa hapus, dengan laporan Created/Updated/Unchanged/Skipped/Conflicts dan Matched/New/Changed/Existing-only.

**UI & validasi:** form Buat Kredensial berjenjang (Wilayah → Kantor Cabang → Faskes → Kode otomatis; `static/js/kredensial_baru.js`).
Server memvalidasi seluruh rantai (kantor ∈ wilayah, faskes ∈ kantor, kode = kode faskes terpilih); kombinasi palsu lewat POST
manual ditolak. Faskes tanpa kantor tidak dapat dipilih. Snapshot kredensial (nama/kode/wilayah) tidak berubah oleh perubahan master.

