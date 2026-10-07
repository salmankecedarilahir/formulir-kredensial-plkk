# Kredensial PLKK Rumah Sakit

Website lokal (Django) untuk digitalisasi **Formulir Kredensial PLKK Rumah Sakit**.
MVP hanya digunakan oleh **admin** dan dijalankan di **localhost** melalui browser.

> **Status: Tahap 2 — Identitas PLKK + Identitas Pemilik.** Sudah ada: login admin, dashboard,
> master wilayah & faskes (189 faskes DKI Jakarta dari dataset asli) dengan klasifikasi cakupan
> rumah sakit, command import Excel, validasi template PDF resmi, "Buat Kredensial Baru",
> halaman Identitas (Simpan Draft / Simpan & Lanjutkan), snapshot faskes, dan versi kredensial.
> Belum ada: aspek legalitas/SDM/sarana/lainnya, OCR, scoring, export PDF, upload PDF bertanda
> tangan. Rancangan dan keputusan ada di [docs/ARSITEKTUR.md](docs/ARSITEKTUR.md).

---

## 1. File yang dimasukkan manual

Kedua file berikut **tidak** dibuat oleh aplikasi. Letakkan sendiri dengan nama persis:

| File | Lokasi | Masuk Git? |
|---|---|---|
| Dataset DKI Jakarta | `data/raw/DKI JAKARTA.xlsx` (nama file saat ini memakai spasi) | Tidak (`data/raw/` di-ignore) |
| Template PDF resmi | `templates/official/Formulir_Kredensial_PLKK_Rumah_Sakit.pdf` | Ya (template kosong, bukan data) |

- File Excel hanya **dibaca** oleh command import, tidak pernah diubah.
- **Dataset berisi data klaim dengan data pribadi & kesehatan** (nama tenaga kerja, nomor
  peserta, diagnosa). Jangan dibagikan atau di-commit; aplikasi hanya mengambil kolom
  wilayah/kode/nama faskes. Lihat [docs/ARSITEKTUR.md](docs/ARSITEKTUR.md) bagian 6.
- Template PDF resmi bersifat **immutable**: jangan diedit/ditimpa. Hash SHA-256-nya
  tercatat di `config/settings.py`; bila file hilang/berubah, `manage.py check` memberi
  peringatan `documents.W001` / error `documents.E001`.

---

## 2. Instalasi (Windows PowerShell)

Prasyarat: Python 3.12+.

```powershell
cd C:\Games\formulir_kredensial
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
```

> Opsional: aktifkan venv dengan `.\.venv\Scripts\Activate.ps1` agar cukup mengetik `python ...`.
> Jika PowerShell menolak menjalankan script, gunakan `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`
> atau tetap pakai `.\.venv\Scripts\python.exe` seperti contoh di atas.

## 3. Menjalankan website

```powershell
.\.venv\Scripts\python.exe manage.py runserver
```

Buka <http://127.0.0.1:8000/> lalu login dengan akun dari `createsuperuser`.
Hanya akun **staff/admin** yang dapat login. Admin Django tersedia di <http://127.0.0.1:8000/admin/>.

---

## 3a. Alur penggunaan (Tahap 2)

```
Dashboard → Buat Kredensial Baru → pilih Wilayah → pilih Faskes → Kode Faskes otomatis → Periode
  → Buat Draft → halaman Identitas (/kredensial/<id>/identitas/)
  → isi Identitas PLKK dan Identitas Pemilik → Simpan Draft  atau  Simpan & Lanjutkan
```

- **Simpan Draft**: menyimpan tanpa harus lengkap; tetap di halaman Identitas; status tetap `DRAFT`.
  Tombol ini juga yang aktif bila menekan Enter di kolom teks.
- **Simpan & Lanjutkan**: memvalidasi isian wajib (tanda `*`); bila lolos, status menjadi
  `IN_PROGRESS` dan Anda kembali ke ringkasan kredensial dengan pesan "Identitas berhasil
  disimpan. Tahap Legalitas belum tersedia." Status tidak pernah `COMPLETED` dari alur ini.
- Nama faskes pada Identitas PLKK otomatis dari faskes yang dipilih dan tidak dapat diubah;
  Kode Faskes tampil di bagian atas halaman sebagai metadata kredensial.
- Untuk faskes + periode yang sama, kredensial tidak dibuat dua kali (revisi/versi belum tersedia).
- Langkah Legalitas, SDM, Sarana & Prasarana, Aspek Lainnya, dan Review tampil sebagai
  "Belum tersedia".

## 3b. Klasifikasi cakupan rumah sakit (perlu diverifikasi admin)

Dataset tidak memiliki kolom jenis faskes yang dapat dipercaya, sehingga **semua 189 faskes
berstatus "Belum diverifikasi"** (klasifikasi tidak ditebak dari nama). Faskes yang ditandai
"Bukan rumah sakit" tidak muncul di dropdown dan tidak dapat dipakai membuat kredensial; faskes
"Belum diverifikasi" masih dapat dipilih. Untuk memverifikasi: **Admin Data → Faskes**, filter
"cakupan rumah sakit", pilih beberapa faskes, lalu gunakan aksi *Tandai ... Rumah sakit / Bukan
rumah sakit*. Setiap perubahan tercatat di log admin dan tidak ditimpa oleh import ulang.
Setelah semua terverifikasi, set `KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI=False` di `.env`
untuk mode ketat (hanya "Rumah sakit"). Tidak ada faskes yang dihapus.

---
## 4. Import master faskes

Mapping kolom untuk dataset DKI Jakarta sudah dikonfirmasi dari isi file dan menjadi default
(`nama_wilayah` → wilayah, `kode_faskes_detil` → kode, `nama_faskes_detil` → nama).
Membaca file 71,9 MB ini butuh ±2,5 menit (progres ditampilkan).

```powershell
# a) Simulasi (database tidak berubah)
.\.venv\Scripts\python.exe manage.py import_faskes "data/raw/DKI JAKARTA.xlsx" --dry-run

# b) Import sungguhan (aman dijalankan ulang)
.\.venv\Scripts\python.exe manage.py import_faskes "data/raw/DKI JAKARTA.xlsx"

# Inspeksi struktur file: statistik per kolom; nilai hanya untuk kolom yang diminta
.\.venv\Scripts\python.exe manage.py import_faskes "data/raw/DKI JAKARTA.xlsx" --inspeksi `
    --contoh nama_wilayah --contoh kode_faskes_detil --contoh nama_faskes_detil
```

Untuk file dengan struktur lain: `--kolom-kode`, `--kolom-nama`, dan `--kolom-wilayah "<header>"`
atau `--wilayah "<nama>"`; juga `--sheet`, `--baris-header N`.

Perilaku import:

- whitespace di-trim dan spasi ganda dirapikan; teks `NULL` dianggap kosong; kode disimpan
  sebagai **teks** apa adanya;
- duplikat identik **wilayah + kode + nama** dibuang (nama tidak membedakan huruf besar/kecil);
- satu kode pada wilayah yang sama dengan **nama berbeda** = konflik → import **dibatalkan**
  dan daftar konflik ditampilkan (tidak ada data tersimpan);
- satu nama dengan beberapa kode → diimport sebagai faskes terpisah dan dilaporkan;
- baris tanpa kode/nama dilaporkan dan dilewati;
- **aman dijalankan ulang**: kunci faskes = wilayah + kode. Nama yang berubah di file **tidak**
  menimpa database kecuali dijalankan dengan `--perbarui-nama`. Faskes yang tidak ada lagi
  di file tidak dihapus (bisa sudah dipakai kredensial).

---

## 5. Template PDF resmi

Hash SHA-256 template resmi sudah dipasang di `OFFICIAL_PDF_TEMPLATE_SHA256`
(`config/settings.py`). Untuk memeriksa manual:

```powershell
(Get-FileHash templates\official\Formulir_Kredensial_PLKK_Rumah_Sakit.pdf -Algorithm SHA256).Hash
```

Ganti nilai di settings **hanya** bila ada template resmi versi baru.

---

## 6. Test & pemeriksaan

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py test                              # semua (±4 menit)
.\.venv\Scripts\python.exe manage.py test --exclude-tag dataset_asli   # cepat (±45 detik)
```

Sebagian besar test memakai file Excel sintetis di folder temporary. Test bertag
`dataset_asli` membaca dataset asli, dan satu test di `apps/documents` membaca PDF resmi;
keduanya hanya membaca dan otomatis dilewati bila file tidak tersedia.

---

## 7. Struktur project

```
config/                 settings, urls, wsgi/asgi
apps/
  core/                 abstract model bersama (created_at, updated_at)
  accounts/             custom User, login/logout, middleware wajib admin
  faskes/               Wilayah, Faskes (+ klasifikasi cakupan RS), API dropdown, import_faskes,
                        pembaca XLSX streaming (xlsx_stream.py)
  kredensial/           Kredensial (snapshot, versi), IdentitasPLKK, IdentitasPemilik, services,
                        stepper, dashboard, buat kredensial baru, halaman identitas
  documents/            system check template PDF resmi (upload/export: tahap berikutnya)
  ocr/                  kerangka (tahap berikutnya)
  scoring/              kerangka (tahap berikutnya)
data/
  raw/                  dataset asli (manual, tidak masuk Git)
  processed/            hasil olahan dataset (jika diperlukan)
storage/                dokumen upload & PDF (tidak masuk Git)
  legalitas/izin_operasional/   legalitas/sip/   daftar_dokter/
  generated_pdf/        PDF hasil export
  signed_pdf/           PDF bertanda tangan (terpisah dari hasil export)
templates/
  base.html             layout halaman web
  official/             template PDF resmi (immutable)
static/                 CSS & JS
docs/ARSITEKTUR.md      rancangan arsitektur & keputusan terbuka
```

## 8. Database & deployment

Default SQLite (`db.sqlite3`). Untuk PostgreSQL: install `psycopg[binary]`, salin `.env.example`
menjadi `.env`, set `DB_ENGINE=postgresql` beserta `DB_NAME/DB_USER/DB_PASSWORD/DB_HOST/DB_PORT`,
lalu jalankan `migrate`. Tidak ada perubahan kode yang diperlukan.

## 9. Keamanan

- `data/raw/`, `storage/`, `*.sqlite3`, `.env`, dan virtualenv tidak masuk Git.
- Folder `storage/` **tidak** disajikan sebagai URL publik; unduhan dokumen nantinya melalui
  view yang wajib login admin.
- Semua halaman wajib login sebagai admin (kecuali halaman login).
