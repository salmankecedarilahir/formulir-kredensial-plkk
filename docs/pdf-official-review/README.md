# Review final formulir resmi Pratama / PLKB

Referensi: `data/raw/pratama-formulir-fix.pdf` dan `data/raw/plkb-formulir-fix.pdf`.
Artefak di direktori ini hanya memakai data sintetis dari SQLite scratch lokal.

**Status: GO untuk review. Merge/deploy menunggu persetujuan pemilik aplikasi.**

## PDF hasil dan preview setiap halaman

| Dokumen | PDF baru | Preview halaman | Perbandingan versi lama |
|---|---|---|---|
| Pratama, 114/140 (81,43%, A) | [PDF](pratama-114.pdf) | [1](pratama-114-01.png), [2](pratama-114-02.png), [3](pratama-114-03.png) | [PDF lama, input sama](pratama-114-before.pdf) |
| PLKB, 228/242 (94,21%, A) | [PDF](plkb-228.pdf) | [1](plkb-228-01.png), [2](plkb-228-02.png), [3](plkb-228-03.png) | [PDF lama, input sama](plkb-228-before.pdf) |
| Pratama, isian panjang | [PDF](pratama-long.pdf) | [1](pratama-long-01.png), [2](pratama-long-02.png), [3](pratama-long-03.png), [4](pratama-long-04.png) | [PDF lama](pratama-long-before.pdf) |
| PLKB, isian panjang | [PDF](plkb-long.pdf) | [1](plkb-long-01.png), [2](plkb-long-02.png), [3](plkb-long-03.png), [4](plkb-long-04.png) | [PDF lama](plkb-long-before.pdf) |

### Pratama — seluruh halaman

![Pratama](pratama-114-contact.png)

### PLKB — seluruh halaman

![PLKB](plkb-228-contact.png)

## Audit referensi dan pilihan pendekatan

Kedua file final berhasil dibuka, seluruh teks diekstrak, dan semua halaman dirender serta diperiksa sebelum implementasi.

| Referensi | Halaman / ukuran aktual file | SHA-256 |
|---|---|---|
| `pratama-formulir-fix.pdf` | 1 halaman, 612 × 792 pt (Letter); formulir sangat kecil di dalam halaman | `0b58fd2df1ed28ce347542a3e03f2e3b8ab92ae7d8c36a9b68dd3fdeaa233098` |
| `plkb-formulir-fix.pdf` | 3 halaman, masing-masing 717,11 × 1014,51 pt; bukan ukuran A4 standar | `edbe1ce2246dc278050725c06b4abd87c1e93234ec88847b311b2b3ce92ad483` |

Render referensi: Pratama [halaman 1](reference-pratama-01.png); PLKB [halaman 1](reference-plkb-01.png),
[halaman 2](reference-plkb-02.png), [halaman 3](reference-plkb-03.png).

**Dipilih layout ulang terukur dengan ReportLab**, menggunakan hierarki/tabel referensi dan data runtime existing.
Overlay pada posisi tetap tidak dipilih: identitas panjang harus bisa membungkus/berlanjut, Pratama asli terlalu kecil,
dan semua output diminta A4. Runtime tidak perlu membaca atau membundel `data/raw` maupun workbook asli.

### Pemetaan dan perbedaan sumber

- Pratama: **38 indikator bernilai, 78 alternatif skor, 5 indikator legalitas / 10 alternatif Ya-Tidak**.
  Identitas bernomor 1–10 dan Pemilik 1–3; kelompok Tenaga kesehatan, Tenaga lainnya, Bangunan,
  Ruangan beserta prasarana, serta Prasarana di ruang tunggu dipertahankan. Nomor diulang dari 1 per kelompok.
- PLKB: **37 indikator bernilai, 77 alternatif bobot, 9 jawaban legalitas / 18 alternatif Ya-Tidak**.
  Legalitas bernomor 1–7, dengan nomor **3** mencakup subbutir **a, b, c**. Kelompok Bangunan, Ruangan,
  Prasarana Penunjang, Layanan tambahan lainnya, dan Legal dipertahankan.
- **Pratama `sarpras_91/r91` (Pendingin ruangan):** alternatif skor 0 tidak memiliki label pada PDF dan katalog.
  PDF baru mempertahankan baris berlabel kosong beserta skor 0 dan penanda bila dipilih; tidak menebak label “Tidak”.
- **PLKB `B35`:** rentang 1–3, 3–6, >6 dan bobot 2/4/6 persis sumber; tumpang tindih rentang tidak diubah.
- **PLKB `B117`:** bagian akhir teks indikator terpotong dalam PDF referensi. PDF baru mencetak teks katalog lengkap,
  termasuk “penyandang disabilitas”, dengan wrapping. Ini perbaikan tampilan, bukan perubahan indikator.
- Label telepon dokter Pratama yang terpotong di referensi dicetak lengkap sesuai katalog existing.
- Tidak ditemukan ketidaksesuaian skor/bobot atau indikator material yang memerlukan perubahan katalog/scoring.

## Perbandingan visual

| Elemen sumber | Implementasi hasil |
|---|---|
| Judul resmi tengah langsung diikuti identitas | Sama; tidak ada tabel Kanwil/Kantor Cabang/Kode Faskes/Periode, logo, atau footer administratif |
| Serif formal, hitam-putih | Times-Roman/Times-Bold; Vera embedded hanya untuk glyph yang memerlukannya dan penanda pilihan yang searchable |
| Grid hitam, kelompok tegas | Garis hitam 0,45 pt, kelompok bold tanpa latar dekoratif |
| Identitas bernomor, seluruh Jenis/Kepemilikan | Semua alternatif tercetak pada baris sendiri; satu pilihan sesuai data ditandai `(•)` |
| Legalitas dengan Ya dan Tidak | Keduanya tercetak mendatar, pilihan pengguna ditandai; legalitas tidak diberi skor |
| `No / Kategori / Pemantauan / Skor atau Bobot / Nilai` | Lima kolom terpisah; semua alternatif + angka sumber; Nilai terpilih berada dalam sel gabungan indikator |
| Baris Nilai Aspek (a), (b), (c) | Terisi dari hasil backend |
| Rekap p/q/r/s/t, total, rumus dan tabel kategori | Struktur sumber; terisi hasil backend, persentase di sel kanan rumus, kategori aktif diberi outline hitam |
| Dua kolom pengesahan | Tempat/tanggal dari data di kiri, Tim Penilai/Menyetujui, ruang tanda tangan, nama dan jabatan; tidak ada tanda tangan otomatis |
| Placeholder nama/jabatan | Nama yang diisi menggantikan placeholder sumber. Isian kosong mempertahankan label formulir, tanpa nama/tanggal/jabatan karangan |
| Pagination sumber | Disesuaikan menjadi A4 portrait 15 mm margin; header penilaian berulang, satu indikator beserta alternatif/Nilai tidak dibelah |

Form standar masing-masing **3 halaman**, isian panjang **4 halaman**, stress alamat 95 baris **5 halaman**.
Seluruh 28 contact sheet / **90 halaman** ditinjau. Halaman standar dan pengesahan panjang juga dibuka pada render per halaman.
Alamat yang melebihi halaman dapat berlanjut sebagai satu isian; seluruh baris tetap terbaca.
Ini bukan kesamaan piksel dengan referensi karena ukuran kertas dan panjang data berbeda; struktur formulir dan kelengkapan pilihan diutamakan.

Informasi administratif tetap ada di database, HTML, proses pembuatan dan nama unduhan existing; hanya keluaran PDF yang diubah.
Catatan teknis generator lama (asal routing, versi katalog/workbook, revisi/waktu simpan, dan penjelasan laporan) tidak ditambahkan
ke formulir resmi. Jenis faskes baru existing yang dikonfirmasi di luar empat alternatif Pratama tetap ditampilkan sebagai nilai
tambahan yang ditandai, tanpa mengganti alternatif resmi atau data tersimpan.

## Bukti data-to-PDF

- [summary.json](summary.json): hasil ringkas **28/28 PASS**, 90 halaman, daftar skenario dan status integritas.
- [audit.json](audit.json): inventaris referensi dan ledger setiap **kode indikator → teks PDF, nomor, alternatif, kode terpilih,
  skor/bobot alternatif, Nilai, halaman**, beserta rekap/persentase/kategori dan fingerprint hasil.

Pemeriksaan mengambil koordinat sel yang benar-benar digambar oleh ReportLab (termasuk span dan tabel lanjutan), lalu
**membaca isi PDF final dengan PDFium** pada setiap persegi sel. Ekspektasi berasal dari katalog dan hasil backend,
bukan teks yang dikirim ke Paragraph. Dengan demikian angka di kolom Skor/Bobot tidak dapat menyamarkan Nilai yang salah.

Setiap indikator diuji dengan rotasi pilihan 0–3 sehingga seluruh alternatif pernah menjadi pilihan terpilih,
termasuk dua pilihan parkir dengan skor sama dan alternatif label kosong Pratama. Nomor legalitas PLKB dan induk subbutir
diverifikasi dari sel gabungan nomor, bukan dari urutan teks ekstraksi saja.

Skenario kategori:

- Pratama: total 4 C, 69 C, **70 B (50%)**, **105 B (75%)**, 106 A, 114 A, 140 A.
- PLKB: total 14 C, 120 C, **121 B (50%)**, **181 B (74,79%)**, **182 A (75,21%)**, 228 A, 242 A.
  Tepat 75% memerlukan total 181,5 yang tidak mungkin dibentuk dari skor integer katalog; diuji kedua sisi terdekat.
- Ditambah rotasi seluruh alternatif, identitas/nama panjang, alamat 95 baris dan pengesahan kosong untuk masing-masing formulir.

Pada setiap skenario: hasil backend sama dengan context HTML; seluruh sel Nilai/rekap/persentase cocok;
isi semua tabel scratch dan hasil HTML sebelum/sesudah export identik. Wrapper SQL menolak query selain SELECT selama
export lama maupun baru. Model, katalog, workbook, scoring, rumus, kategori dan template HTML tidak diubah.

**Rumah Sakit:** hash modul existing dan template resmi sama dengan bukti audit sebelumnya; teks dan hash piksel
keempat halaman output RS sintetis juga identik. Helper baru tidak dipakai oleh overlay RS.

## Pengujian

Hasil final 28 Oktober 2026:

- **327 tes terkait: 325 lulus, 0 failure/error, 2 skipped** (race khusus PostgreSQL), 243,011 detik.
- Scope: `apps.pratama`, `apps.plkb`, `apps.export_pdf`.
- Coverage: Pratama **94%**, PLKB **100%**, helper layout **98%**; gabungan **98%**.
- Audit scratch **28/28 PASS**, A4/monokrom/nonblank/geometri pada seluruh 90 halaman hasil lulus.
- Django check: **System check identified no issues (0 silenced)**.
- `makemigrations --check --dry-run`: **No changes detected**; `migrate --check` juga lulus.
- `git diff --check`: lulus.
- Kontrak lama yang mengharapkan metadata/catatan laporan disesuaikan ke kontrak formulir resmi, sementara tes
  validasi, ownership, read-only, escape karakter, kategori dan regresi RS tetap dijalankan.
- Assertion kategori PDF dalam script UAT PLKB diperbarui; browser UAT penuh tidak dijalankan ulang.

Semua tulis fixture dan penerapan migration existing hanya terjadi pada **SQLite scratch baru/in-memory**.
Tidak ada akses tulis/test pada Production atau Preview, perubahan database existing, migration baru, atau perubahan environment/flag Vercel.

## File kode yang berubah

Runtime export saja:
- `apps/pratama/pdf.py`
- `apps/plkb/pdf.py`
- `apps/export_pdf/form_layout.py` (helper baru khusus dua PDF ini)

Tes/tooling:
- `apps/pratama/tests/test_pdf.py`
- `apps/plkb/tests/test_workflow.py`
- `apps/export_pdf/tests/test_official_forms.py`
- `apps/export_pdf/tests/official_pdf_checks.py`
- `scripts/pdf_official_audit.py`
- `scripts/plkb_uat.py` (satu assertion PDF)

Dokumentasi/artefak sintetis: `docs/pdf-official-review/`.
PDF referensi asli tetap berada di `data/raw`; tidak dipindah/diedit dan tidak menjadi dependency deployment.

## Reproduksi

PowerShell dari root repo, `$out` menunjuk direktori lokal yang sudah ada:

```powershell
$out = "C:\Users\SALMAN~1\AppData\Local\Temp\opencode"
.\.venv\Scripts\python.exe scripts/pdf_official_audit.py --output "$out"
# Untuk menerbitkan kembali artefak sintetis:
.\.venv\Scripts\python.exe scripts/pdf_official_audit.py --output "$out" --publish "C:\Games\formulir_kredensial\docs\pdf-official-review"

.\.venv\Scripts\python.exe scripts/pratama_local.py init
# $scratch = DEMO_DIRECTORY dari keluaran init
.\.venv\Scripts\python.exe -m coverage run --source=apps.pratama.pdf,apps.plkb.pdf,apps.export_pdf.form_layout scripts/pratama_local.py --directory "$scratch" test apps.pratama apps.plkb apps.export_pdf
.\.venv\Scripts\python.exe -m coverage report --show-missing
.\.venv\Scripts\python.exe scripts/pratama_local.py --directory "$scratch" check
.\.venv\Scripts\python.exe scripts/pratama_local.py --directory "$scratch" migration-check
```

Launcher menonaktifkan `.env` dan memilih SQLite baru; tidak memakai Neon/Blob. Baseline lama diambil di memori dari commit
`784aa20`. Script audit lama `scripts/pdf_design_audit.py` dan `docs/pdf-design-review/` adalah bukti kontrak versi PR #35;
audit final ini menggunakan `scripts/pdf_official_audit.py` karena penghapusan metadata dan penambahan seluruh alternatif
memang membuat teks PDF baru berbeda dari laporan lama.

Publikasi PR memakai branch remote `feat/formulir-plkb` yang auto-deployment-nya telah nonaktif pada konfigurasi existing.
Tidak ada merge atau deployment sampai persetujuan release berikutnya.
