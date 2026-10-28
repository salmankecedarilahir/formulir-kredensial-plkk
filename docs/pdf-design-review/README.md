# Review desain PDF Pratama dan PLKB

Paket bukti ini berisi **data sintetis** dari SQLite scratch lokal. Contoh tidak memakai identitas atau jawaban dari Production.

**Status: GO untuk review; NO-GO untuk release Production sebelum persetujuan pemilik aplikasi.**

## 1. Audit referensi sebelum implementasi

- Rumah Sakit: file asli `templates/official/Formulir_Kredensial_PLKK_Rumah_Sakit.pdf`, 4 halaman, dibaca dan dirender seluruhnya.
  SHA-256 tetap `483cf49d24a07b11c86e3c1087614663716a46f0d01f1e44be61f360fcdabe88`.
- Pratama: seluruh 3 halaman gambar dan parsed text `kredensialing-pratama-PPK-51098-2026.pdf` yang dilampirkan di percakapan.
- PLKB: seluruh 4 halaman gambar dan parsed text `kredensial-plkb-2026.pdf` yang dilampirkan di percakapan.
- Dua file biner contoh export tidak tersedia di repo; tidak direkonstruksi sebagai seolah-olah file asli.
  Bukti sebelum–sesudah di folder ini berasal dari generator existing dan data sintetis yang sama.
- Generator Pratama: `apps/pratama/pdf.py`; PLKB: `apps/plkb/pdf.py`. Keduanya ReportLab/Platypus.
  RS memakai template tetap dan `apps/export_pdf/overlay.py`.

| Unsur | Referensi RS | Pratama sebelumnya | PLKB sebelumnya | Revisi minimal |
|---|---|---|---|---|
| Kertas/margin | A4 portrait, batas area konsisten | A4; kiri/kanan 15 mm | A4; kiri/kanan 15 mm | A4 dan margin lateral 15 mm dipertahankan |
| Tipografi | Serif, judul tengah sederhana, bagian tebal | Vera 9 pt; judul 15 pt | Vera 9 pt; judul 16 pt; heading toska | Vera tetap untuk kompatibilitas glyph; judul 12 pt, bagian 10 pt tebal hitam |
| Garis/latar | Grid hitam tipis, tanpa blok dekoratif | Garis abu, header/kelompok berarsir, kategori kuning | Garis pucat, header biru-abu, logo berwarna | Grid hitam 0,4 pt, latar putih; kategori Pratama diberi outline hitam |
| Kolom | Nomor sempit, kategori dan pemantauan proporsional | Kolom nomor penilaian 24 mm | Indikator/pemantauan/nilai sudah terpisah | Nomor Pratama 10 mm; kategori 80 mm; lebar jawaban/skor tetap |
| Spacing | Formulir padat namun terstruktur | Heading besar dan ruang halaman kurang efisien | Padding/leading besar | Leading isi 12 pt; padding vertikal 2,5 pt; heading 9/4 pt sebelum/sesudah |
| Multipage | Tabel berlanjut; referensi memiliki beberapa baris terbelah | Alamat >1 halaman dapat gagal | Nama/jabatan dan sumber dapat terpisah halaman | Row splitting untuk alamat, header berulang, pengelompokan judul/kelompok/rekap/pengesahan |
| Pengesahan | Dua kolom rata tengah dan ruang tanda tangan | Rata kiri, ruang kosong 38 pt | Rata kiri, tabel tanda tangan dapat terbelah | Dua kolom rata tengah, ruang tanda tangan 60 pt; catatan sumber PLKB ikut blok pengesahan |

Semua catatan dokumen, sumber workbook, versi katalog, informasi faskes baru, dan penjelasan batas kategori tetap dicetak.
Logo dekoratif PLKB dihilangkan; teks identitas lembaga “BPJS Ketenagakerjaan” tetap ada.

## 2. Bukti kesetaraan isi

[comparison.json](comparison.json) berstatus **PASS untuk 18/18 skenario**.
Manifest lengkap: [before/report.json](before/report.json) dan [after/report.json](after/report.json).

Setiap skenario memeriksa:

1. **Urutan dan teks seluruh Paragraph/sel identik**, termasuk label, pilihan yang memang dicetak sebelumnya, jawaban, skor, catatan dan pengesahan.
2. **Teks hasil ekstraksi PDF identik setelah normalisasi pagination**. Yang dikecualikan hanya footer halaman,
   header kolom berulang, dan whitespace wrapping. Hash SHA-256 sebelum/sesudah sama; hitungan karakter juga sama.
3. Dictionary identitas dan jawaban serta hasil scoring lengkap identik.
4. Hash HTML hasil identik antara kedua fase. Di dalam setiap fase, HTML dan data database sebelum/sesudah pemanggilan PDF juga identik.
5. Semua halaman hasil monokrom, A4 portrait, berisi teks, dan tidak memiliki karakter di luar batas halaman.
6. Hash seluruh modul generator RS dan template RS identik. **Teks serta hash piksel keempat halaman output RS sintetis juga identik**.

| Skenario | Total/kategori sebelum = sesudah | Halaman sebelum → sesudah |
|---|---|---|
| Pratama rendah/batas kategori | 4 C; 69 C; 70 B; 105 B; 106 A | 3 → 3 |
| Pratama contoh total | 114/140, 81,43%, A | 3 → 3 |
| Pratama maksimum | 140/140, 100,00%, A | 3 → 3 |
| Pratama alamat/nama panjang | 140/140, A | 4 → 4 |
| Pratama pengesahan kosong | 140/140, A; placeholder sama | 3 → 3 |
| PLKB rendah/batas kategori | 14 C; 120 C; 121 B; 181 B; 182 A | 4 → 3 |
| PLKB contoh total | 228/242, 94,21%, A | 4 → 3 |
| PLKB maksimum | 242/242, 100,00%, A | 4 → 3 |
| PLKB alamat/nama panjang | 242/242, A | 5 → 4 |
| PLKB pengesahan kosong | 242/242, A; placeholder sama | 4 → 3 |

Pilihan sintetis dipilih dari katalog existing untuk mencapai target total. Pembagian nilai aspek pada contoh sintetis
114 dan 228 tidak dimaksudkan menyalin jawaban contoh pengguna; **perbandingan dilakukan terhadap input yang identik pada kedua fase**.

## 3. Preview

### Pratama

- PDF [sebelum](before/pratama-114.pdf) / [sesudah](after/pratama-114.pdf).
- Halaman terbaru: [1](after/pratama-114-01.png), [2](after/pratama-114-02.png), [3](after/pratama-114-03.png).
- Teks panjang: [PDF terbaru](after/pratama-long.pdf), [seluruh halaman](after/pratama-long-contact.png).

![Pratama seluruh halaman](after/pratama-114-contact.png)

### PLKB

- PDF [sebelum](before/plkb-228.pdf) / [sesudah](after/plkb-228.pdf).
- Halaman terbaru: [1](after/plkb-228-01.png), [2](after/plkb-228-02.png), [3](after/plkb-228-03.png).
- Teks panjang: [PDF terbaru](after/plkb-long.pdf), [seluruh halaman](after/plkb-long-contact.png).

![PLKB seluruh halaman](after/plkb-228-contact.png)

Semua 18 contact sheet di `after/*-contact.png` ditinjau untuk melihat seluruh **56 halaman hasil**;
halaman standar dan skenario panjang juga diperiksa pada render per halaman.
Pemeriksaan visual meliputi wrapping, batas tabel, judul dengan baris isi, pengulangan header, margin,
baris kelompok/total, serta ruang tanda tangan. Setelah ditemukan catatan sumber PLKB yang terpisah pada kasus nama panjang,
ditambahkan tes reproduksi dan grouping diperbaiki; halaman pengesahan beserta sumber kini utuh.
Pemeriksaan cetak menggunakan render A4, bukan uji printer fisik.

## 4. Pengujian

Hasil final, SQLite scratch lokal, 28 Oktober 2026:

- **323 tes ditemukan: 321 lulus, 0 failure, 0 error, 2 skipped**, 194,232 detik.
- Dua skipped adalah race/locking khusus PostgreSQL di `apps/plkb/tests/test_concurrency.py`.
- Scope: `apps.pratama`, `apps.plkb`, `apps.export_pdf`, termasuk alur form → simpan → hasil → PDF,
  parity kategori A/B/C, ownership/login, isian kosong, escape markup, read-only export, dan regresi export RS.
- Coverage generator: Pratama **97%** (136/140 statement), PLKB **100%** (73/73); gabungan **98%**.
- Lima tes baru: output monokrom kedua formulir, alamat 95 baris kedua formulir, serta catatan sumber bersama nama penandatangan panjang PLKB.
  Kondisi RED diverifikasi sebelum perbaikan; seluruhnya GREEN pada pengujian final.
- Audit isi: **18/18 PASS**; seluruh **56 halaman** hasil lolos pemeriksaan geometri/monokrom/A4/nonblank.
- `Django check`: **System check identified no issues (0 silenced)**.
- `makemigrations --check --dry-run`: **No changes detected**; `migrate --check` juga lulus.
- `git diff --check`: lulus.

Semua pengujian database memakai launcher terisolasi yang menonaktifkan `.env`, Neon, dan Blob,
serta membuat SQLite baru. Tes Django memakai database test terpisah/in-memory.
Tidak ada pengujian tulis ke website Production/Preview. Model, migrasi, katalog, workbook, scoring, template web,
route, login, master faskes dan konfigurasi Vercel tidak memiliki perubahan pada PR ini.

## 5. Reproduksi

Dari root repo, PowerShell; `$out` harus direktori lokal yang sudah ada dan dikhususkan untuk artefak audit:

```powershell
$out = "C:\Users\SALMAN~1\AppData\Local\Temp\opencode"
.\.venv\Scripts\python.exe scripts/pdf_design_audit.py before --baseline-ref da2ae21 --output "$out"
.\.venv\Scripts\python.exe scripts/pdf_design_audit.py after --output "$out"
```

Fase `before` memuat generator dari commit baseline **di memori** lewat `git show`, tanpa mengganti working tree.
Kedua fase memakai fixture, timestamp dan UUID sintetis deterministik. Setiap pemanggilan membuat database scratch baru.
`comparison.json` hanya diterbitkan setelah semua assert lulus. Opsi `--publish` pada fase `after` menyalin bukti sintetis
ke direktori review yang sudah ada; database scratch dan berkas environment tidak ikut disalin.

Untuk tes dan checks:

```powershell
.\.venv\Scripts\python.exe scripts/pratama_local.py init
# Gunakan DEMO_DIRECTORY dari keluaran init sebagai $scratch.
.\.venv\Scripts\python.exe -m coverage run --source=apps.pratama.pdf,apps.plkb.pdf scripts/pratama_local.py --directory "$scratch" test apps.pratama apps.plkb apps.export_pdf
.\.venv\Scripts\python.exe -m coverage report --show-missing
.\.venv\Scripts\python.exe scripts/pratama_local.py --directory "$scratch" check
.\.venv\Scripts\python.exe scripts/pratama_local.py --directory "$scratch" migration-check
```

`coverage` adalah tooling lokal opsional, tidak ditambahkan ke dependency aplikasi.

## 6. Review dan release

Perubahan runtime hanya `apps/pratama/pdf.py` dan `apps/plkb/pdf.py`; file lainnya adalah tes, tooling audit dan bukti sintetis.
Review kode dilakukan langsung terhadap diff seluruh commit dan hasil audit.
PR dipublikasikan melalui branch `feat/formulir-plkb`, yang auto-deployment-nya **sudah nonaktif pada konfigurasi existing**;
konfigurasi tersebut tidak diubah. Merge dan deploy menunggu persetujuan release.
