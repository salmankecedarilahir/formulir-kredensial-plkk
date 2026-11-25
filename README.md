# Kredensial PLKK Rumah Sakit

Website lokal (Django) untuk digitalisasi **Formulir Kredensial PLKK Rumah Sakit**.
Dijalankan di **localhost** melalui browser, atau sebagai deployment demo tanpa autentikasi.

**Demo Pratama PR25:** gunakan [launcher dan panduan demo terisolasi](docs/PR25-DEMO-PRATAMA.md),
bukan konfigurasi `.env` developer. RS dan empat jenis Pratama memakai pemilihan faskes serta dashboard yang sama.

> ## 🔐 Login Google khusus domain (opsional, saklar `AUTH_WAJIB`)
>
> Login Google (OpenID Connect) tersedia dan hanya menerima email **@bpjsketenagakerjaan.go.id** (domain dicek di server:
> email terverifikasi, domain persis, dan akun Workspace dengan `hd` yang sama). Tanpa form daftar/password; akun dibuat
> otomatis pada login pertama. **Default `AUTH_WAJIB=False` = mode demo tanpa login** (peringatan di bawah berlaku).
> Isi `AUTH_WAJIB=True` beserta `GOOGLE_OAUTH_CLIENT_ID` dan `GOOGLE_OAUTH_CLIENT_SECRET` untuk mewajibkan login di semua
> halaman (termasuk unduhan dokumen/PDF). Panduan setup Google Cloud: `docs/DEPLOY-VERCEL.md` bagian 9.
> Saat login aktif, kolom audit (dibuat/diupload/diverifikasi oleh, dst.) tercatat atas **email pengguna yang login**; pada mode demo tetap aktor `Sistem`.

> ## ⚠️ Tanpa autentikasi (mode demo, `AUTH_WAJIB=False`)
>
> Aplikasi ini **TIDAK memiliki login, password, maupun pembatasan pengguna** selama `AUTH_WAJIB` mati. Membuka URL root (`/`) langsung
> menampilkan Dashboard. **Siapa pun yang mengetahui URL dapat melihat data, membuat/mengubah kredensial,
> serta men-generate, mengunduh, dan mengunggah dokumen.**
>
> Deployment ini hanya untuk **demo/internal dengan data sintetis**. **Jangan dipakai untuk data sensitif/produksi**
> tanpa lapisan akses eksternal (mis. Vercel Deployment Protection, VPN/IP allowlist, atau reverse proxy dengan SSO).
> Yang tetap berlaku: CSRF, mutasi hanya lewat POST, validasi server-side, kepemilikan objek dari URL (id tidak valid /
> milik kredensial lain → 404), skor dihitung server (tidak dipercaya dari klien), riwayat append-only, validasi file,
> dan penyimpanan dokumen **private** (Vercel Blob private; tidak ada URL publik).
>
> Jejak audit ("dibuat/diupload/diverifikasi oleh") dicatat sebagai user internal `system-demo` dan ditampilkan sebagai
> **"Sistem"** (`apps/accounts/aktor.py: get_system_actor()`); tidak ada identitas pengguna individual.

> **Status: Tahap 8 — Export PDF resmi + tanda tangan offline + arsip.** Sudah ada:
> dashboard, master wilayah & faskes dengan klasifikasi cakupan rumah sakit, command
> import Excel, validasi template PDF resmi, "Buat Kredensial Baru", halaman Identitas, snapshot
> faskes, versi kredensial, halaman Aspek Legalitas (8 butir) dengan dokumen Izin Operasional & SIP,
> **halaman Aspek SDM: upload daftar dokter aktif (multi-page/multi-file), ekstraksi/OCR lokal,
> kandidat dokter, Verifikasi Tahap 1, Review Final, Verifikasi Tahap 2, perhitungan jumlah dokter
> umum/spesialis dari daftar final, pilihan manual tenaga kesehatan/tenaga lainnya/sertifikasi, dan
> subtotal Nilai Aspek (a)**, dan **halaman Aspek Sarana dan Prasarana (42 butir dalam 5 kelompok
> sesuai formulir) dengan subtotal Nilai Aspek (b)**, dan **halaman Aspek Lainnya (4 butir bagian D
> formulir) dengan subtotal Nilai Aspek (c)**, dan **halaman Review keseluruhan dengan nilai kredensial
> (a × 4 + b × 3 + c × 2, /319, kategori A/B/C) yang hanya FINAL bila semua prasyarat terpenuhi**, dan
> **dokumen akhir: export PDF resmi (overlay di atas template resmi, berversi + snapshot nilai), cetak & tanda tangan
> manual/offline, upload PDF bertanda tangan per versi, serta arsip/riwayat**.
> Rancangan dan keputusan ada di [docs/ARSITEKTUR.md](docs/ARSITEKTUR.md).
> Persiapan deployment demo (Vercel): [docs/DEPLOY-VERCEL.md](docs/DEPLOY-VERCEL.md).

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

Prasyarat: Python 3.12+. Opsional untuk OCR dokumen scan/foto: Tesseract OCR (lihat bagian 3d).

```powershell
cd C:\Games\formulir_kredensial
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
```

> Setelah menarik perubahan Tahap 8: jalankan lagi `pip install -r requirements.txt` (paket baru: **reportlab**,
> untuk menggambar lapisan isian PDF) dan `manage.py migrate` (tabel export PDF & PDF bertanda tangan; data lama tidak berubah).

> Setelah menarik perubahan Tahap 3 pada instalasi lama: jalankan lagi `pip install -r requirements.txt`
> (paket baru: Pillow, pypdfium2) dan `manage.py migrate` (tabel Aspek Legalitas & dokumen; kredensial
> lama otomatis mendapat baris legalitas kosong "Belum dijawab").

> Opsional: aktifkan venv dengan `.\.venv\Scripts\Activate.ps1` agar cukup mengetik `python ...`.
> Jika PowerShell menolak menjalankan script, gunakan `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`
> atau tetap pakai `.\.venv\Scripts\python.exe` seperti contoh di atas.

## 3. Menjalankan website

```powershell
.\.venv\Scripts\python.exe manage.py runserver
```

Buka <http://127.0.0.1:8000/>: langsung tampil Dashboard (tanpa login). Route `/admin/` **tidak dipasang** (`/admin/` dan `/admin/login/` → 404): tidak ada halaman login apa pun.
`django.contrib.admin/auth` dan model `User` tetap terpasang sebagai framework internal (tanpa tabel/migrasi baru).

---

## 3a. Alur penggunaan (Tahap 2–3)

```
Dashboard → Buat Kredensial Baru → pilih Wilayah → pilih Faskes → Kode Faskes otomatis → Periode
  → Buat Draft → halaman Identitas (/kredensial/<id>/identitas/)
  → isi Identitas PLKK dan Identitas Pemilik → Simpan Draft  atau  Simpan & Lanjutkan
  → halaman Aspek Legalitas (/kredensial/<id>/legalitas/) → Simpan Draft  atau  Simpan & Lanjutkan
  → halaman Aspek SDM (/kredensial/<id>/sdm/) → Simpan Draft  atau  Simpan & Lanjutkan
  → halaman Aspek Sarana & Prasarana (/kredensial/<id>/sarana-prasarana/) → Simpan Draft  atau  Simpan & Lanjutkan
  → halaman Aspek Lainnya (/kredensial/<id>/aspek-lainnya/) → Simpan Draft  atau  Simpan & Lanjutkan
  → halaman Review (/kredensial/<id>/review/): ringkasan semua bagian + nilai kredensial
  → [Generate PDF Resmi] → unduh & cetak → tanda tangan manual → scan PDF → upload (Dokumen Akhir / Arsip)
```

- **Simpan Draft**: menyimpan tanpa harus lengkap; tetap di halaman Identitas; status tetap `DRAFT`.
  Tombol ini juga yang aktif bila menekan Enter di kolom teks.
- **Simpan & Lanjutkan**: memvalidasi isian wajib (tanda `*`); bila lolos, status menjadi
  `IN_PROGRESS` dan Anda diarahkan ke halaman Aspek Legalitas ("Identitas berhasil disimpan.
  Lanjutkan pengisian Aspek Legalitas."). Status tidak pernah `COMPLETED` dari alur ini.
- Nama faskes pada Identitas PLKK otomatis dari faskes yang dipilih dan tidak dapat diubah;
  Kode Faskes tampil di bagian atas halaman sebagai metadata kredensial.
- Faskes + periode yang sudah memiliki kredensial tetap dapat diajukan ulang: pengajuan baru adalah draft kosong
  terpisah ber-ID sendiri dengan nomor urut "pengajuan ke-N" (kolom `versi`); pengajuan lama tidak diubah dan tidak
  dapat dibuka browser lain. Hal yang sama berlaku untuk PLKB (Kantor Cabang + nama + periode).
- Langkah Review tersedia sejak Tahap 7 ("Siap dinilai" / "Belum siap dinilai").
  Langkah yang lengkap diberi tanda ✓.

## 3c. Aspek Legalitas & dokumen (Tahap 3)

Halaman `/kredensial/<id>/legalitas/` berisi 8 butir resmi, masing-masing **Ya / Tidak**
(tidak memilih = "Belum dijawab"). Butir 3–8 dipilih manual; data Identitas (NPWP, dokter
penanggung jawab, jenis RS) hanya ditampilkan sebagai referensi, tidak mengisi jawaban otomatis.

Butir 1 (Surat Izin Operasional) dan 2 (SIP) memiliki dokumen:

1. **Upload** PDF/JPG/JPEG/PNG (maks. 10 MB; file kosong, format lain, atau isi yang tidak cocok
   dengan ekstensinya ditolak). Upload ulang tidak menghapus file lama (tampil di "Histori").
2. **Ekstraksi otomatis di server aplikasi**: PDF digital dibaca teksnya; PDF hasil scan dan foto
   di-OCR dengan Tesseract (program lokal, atau library `tesserocr` di Vercel) setelah halaman dirapikan
   (kemiringan kecil diluruskan, garis tabel dihapus). Bila gagal, alasannya ditampilkan terpisah: OCR belum
   tersedia pada server / proses gagal (coba lagi) / file terunggah tetapi teks tidak terbaca / file tidak
   ditemukan di storage — file tetap tersimpan dan data dapat diisi manual. Teks yang terbaca **belum** berarti
   jenis dokumen dikenali atau terverifikasi: bila nomor/tanggal berakhir tidak ditemukan (mis. yang diunggah
   ternyata daftar hadir), sistem menyatakan dokumen belum dapat diverifikasi.
3. **Hasil sementara** (nomor, tanggal terbit/mulai/berakhir, nama dokter untuk SIP) tampil
   dalam kolom yang dapat dikoreksi. Hasil OCR **bukan** data final.
   - Bila dokumen hanya mencantumkan durasi (mis. "berlaku 5 tahun") dan tanggal dasarnya jelas
     (tanggal mulai berlaku, atau "sejak tanggal ditetapkan" + tanggal terbit), tampil dua
     informasi terpisah: **Tanggal dasar terdeteksi** dan **Durasi terdeteksi**, berstatus
     *BELUM TERVERIFIKASI*. **Sistem tidak menghitung tanggal berakhir** dan tidak mengisinya;
     admin memeriksa dokumen asli lalu mengisi dan mengonfirmasi tanggal berakhir sendiri.
   - Bila tanggal berakhir tertulis eksplisit, parser mengisinya sebagai kandidat (tetap perlu konfirmasi).
   - Bila tanggal dasar tidak jelas, tidak ada informasi turunan: isi tanggal berakhir secara manual.
4. **Konfirmasi hasil dokumen** oleh admin → dokumen `VERIFIED`. **Tanggal berakhir wajib** untuk
   Izin Operasional dan SIP; dokumen yang masa berlakunya belum dapat dipastikan tidak dapat
   dikonfirmasi dan tetap "Perlu review" (tidak ada anggapan "berlaku tanpa batas waktu").
   Teks mentah OCR dan informasi durasi tetap disimpan apa adanya; field yang dikoreksi tercatat.
   Hanya tanggal berakhir final yang dikonfirmasi admin yang dipakai untuk menilai kedaluwarsa.

Aturan jawaban:

- **Simpan Draft**: boleh belum dijawab / belum upload / belum dikonfirmasi; file invalid tetap ditolak.
  Jawaban Ya pada butir 1/2 yang belum didukung dokumen terverifikasi disimpan sebagai jawaban
  **sementara (draft)**: ditandai "SEMENTARA, belum lolos legalitas", tidak membuat langkah Legalitas
  lengkap, dan ditolak oleh Simpan & Lanjutkan.
- **Simpan & Lanjutkan**: 8 butir wajib dijawab. Ya pada butir 1 wajib didukung Izin Operasional
  current yang sudah dikonfirmasi dengan tanggal berakhir ≥ hari ini; Ya pada butir 2 wajib
  didukung minimal satu SIP current yang dikonfirmasi dengan tanggal berakhir ≥ hari ini. Hasil
  OCR atau informasi durasi yang belum dikonfirmasi tidak pernah cukup. Bila lolos, lanjut ke halaman
  Aspek SDM: "Data Legalitas berhasil disimpan. Lanjutkan pengisian Aspek SDM." (status kredensial tidak berubah).
- **Izin kedaluwarsa** (tanggal berakhir terverifikasi < hari ini), atau **semua SIP sudah
  terverifikasi kedaluwarsa**: opsi Ya dinonaktifkan dan ditolak server (juga saat Simpan Draft). Tanggal berakhir = hari ini masih berlaku sampai akhir hari.

## 3d-1. SIP Dokter tanpa OCR + Template Excel Rekap SIP Dokter (revisi November 2026)

Atas arahan reviewer (format SIP tiap rumah sakit berbeda sehingga hasil baca otomatis tidak selalu akurat):

- **SIP pada Aspek Legalitas = lampiran bukti.** Upload dan Ganti file SIP **tidak** menjalankan OCR/ekstraksi; tidak ada
  status baca, jumlah halaman dibaca, jumlah SIP terbaca, atau tombol "Baca SIP"/"Lanjutkan membaca"/"Jalankan ulang
  ekstraksi" untuk SIP (rute `documents:baca_sip` dihapus; `proses_ekstraksi` menolak dokumen SIP). Tetap: upload, ganti,
  lihat/download, PDF gabungan berisi banyak SIP, validasi file, storage privat, hak akses, lampiran pada Export PDF.
  Alur daftar dokter lama: Nomor SIP + tanggal berakhir diisi petugas lalu dikonfirmasi (tanpa OCR).
- **Data historis tetap**: dokumen SIP lama, `HasilEkstraksi` (termasuk parser `sip_halaman/v1`), dan baris rekap bersumber
  SIP ("SIP hal. N") tidak dihapus — juga saat file SIP diganti.
- **A. Rekap SIP Dokter**: tombol **Download Template Excel** (`/kredensial/<id>/sdm/rekap-sip/template-excel/`,
  `Template_Rekap_SIP_Dokter.xlsx`, dibuat OpenPyXL) dan **Upload Excel Rekap SIP Dokter**. Format tetap empat kolom:
  `Nama Dokter | Jenis Dokter | Nomor SIP | Berlaku Sampai` (header baris 1, data mulai baris 2; Nomor SIP format teks;
  tanggal `DD/MM/YYYY`; dropdown Jenis Dokter = katalog website; spesialisasi di luar 17 resmi ditulis
  `Spesialis lain: <nama>` pada kolom yang sama). Template kosong, tanpa contoh data dan tanpa kolom nomor urut.
- **Import** (`apps/sdm/excel_rekap.py` + `rekap.impor_excel`): baris kosong diabaikan; semua kolom wajib; tanggal Excel atau
  teks DD/MM/YYYY; jenis dokter divalidasi; Nomor SIP duplikat (dalam file / dengan tabel) ditolak; SIP kedaluwarsa diterima
  dan ditandai; seluruh kesalahan ditampilkan dengan nomor baris Excel dan **tidak ada yang disimpan** bila ada kesalahan.
  File ditolak bila rusak, bukan template, berisi formula, macro/VBA, ActiveX, objek OLE, tautan eksternal, koneksi data,
  DTD/entity XML, lebih dari 2 MB, atau lebih dari 5.000 dokter. Tabel yang sudah berisi wajib memilih **Tambahkan** atau
  **Ganti seluruh baris**; file yang sama tidak dapat diimpor dua kali. Satu transaksi (kredensial dikunci, bulk insert);
  kegagalan di tengah membatalkan semuanya dan file yang terlanjur ditulis dihapus. Kolom **Sumber** menampilkan
  "Excel baris N" + nama file. Petugas tetap dapat mengedit, menambah, menghapus, lalu **mengonfirmasi** rekap; import
  **bukan** verifikasi keaslian SIP. Scoring, bobot, katalog, dan template PDF resmi tidak berubah (konfirmasi tetap
  `rekap.konfirmasi` + `hitung_jumlah`). Fitur SIP/Excel tanpa migrasi (nomor baris Excel disimpan di `DokterRekapSIP.halaman`); migrasi hanya dari lampiran PPK (3d-2).

## 3d-2. Lampiran Panduan Praktik Klinis (Legalitas RS butir 6)

Butir 6 "Merupakan jenis rumah sakit umum atau rumah sakit khusus": jawaban **Ya** menampilkan kolom **Upload Panduan
Praktik Klinis** (mekanisme dan desain sama dengan upload NPWP: upload, ganti file, lihat/download lewat view unduh).

- **Lampiran bukti saja, tanpa OCR**: `JenisDokumen.PANDUAN_PRAKTIK_KLINIS` (slug `panduan-praktik-klinis`, rute existing
  `documents:upload_bukti`), PDF/JPG/PNG maks. 10 MB, tersimpan di storage privat `legalitas/panduan_praktik_klinis/<acak>.<ext>`
  (tanpa URL publik), tercatat di tabel `documents_dokumen` (nama asli, tipe, ukuran, SHA-256, pengunggah). Satu dokumen current per
  kredensial; upload baru menggantikan, file lama tetap tersimpan sebagai riwayat.
- **Wajib untuk Ya**: file harus sudah diupload untuk menyimpan lengkap dan Generate PDF; Simpan Draft tetap diperbolehkan.
  Pengajuan dan PDF lama tetap dapat dibuka/diunduh, tetapi pengajuan ulang harus memenuhi aturan ini. Skor dan template resmi tetap.
- **Tidak**: kolom upload disembunyikan (server dan JS), **dokumen yang sudah tersimpan tidak dihapus**; Ya lagi menampilkannya.
- **Ekspor**: ikut Export PDF (lampiran kelompok legalitas), ZIP per Kanwil, dan ekspor monitoring (semua dokumen current/riwayat).
- Hanya Formulir RS; Formulir Pratama menolak slug ini (404).
- **Migrasi `documents.0008_panduan_praktik_klinis`** (aditif: pilihan jenis + constraint `dokumen_jenis_valid` dan
  `dokumen_bukti_current_unik`). Terapkan ke database SEBELUM kode ini dijalankan (tanpa migrasi, upload PPK ditolak constraint).
  Bila digabung dengan `security-hardening` yang berisi `documents.0008_log_akses_dokumen`, jalankan
  `python manage.py makemigrations --merge` (diuji: kedua 0008 + migrasi merge dapat di-migrate berurutan).

## 3e-0. Aspek SDM disederhanakan: Rekap SIP Dokter + jumlah (credential baru)

Atas masukan mentor, credential **baru** tidak lagi mengisi dokter satu per satu. Halaman `/kredensial/<id>/sdm/` berisi:
**A. Rekap SIP Dokter** (SATU dokumen PDF/JPG/JPEG/PNG berisi nama dokter + nomor SIP; PDF boleh multi-halaman),
**B. Jumlah Dokter** (dokter umum + 17 spesialis resmi; bilangan bulat >= 0, **tanpa batas maksimum**),
**C. Tenaga Kesehatan Lain**, **D. Tenaga Lainnya**, **E. Sertifikasi** (Ada/Ya - Tidak), dan **F. Ringkasan Nilai**.
Tidak ada kandidat dokter, Verifikasi Tahap 1/2, atau Review Final daftar dokter.

- **Aturan nilai tidak berubah**: dokter umum 1-5 = 1, 6 atau lebih = 2, 0 = PERLU KONFIRMASI (belum dapat
  Simpan & Lanjutkan); spesialis > 0 = Ada, 0 = Tidak. SDM maks 33 (bobot 4), Sarpras 57 (3), Aspek Lainnya 8 (2), total 319.
- **SDM lengkap** bila: Rekap SIP Dokter sudah diunggah, 18 jumlah terisi (0 = tidak ada), 14 pilihan Ya/Tidak terjawab, nilai dapat dihitung.
- **OCR** hanya informasi pendukung dan opsional (tombol "Baca teks otomatis"): tidak membuat dokter, tidak menilai, raw text tetap
  append-only. Dengan `OCR_DINONAKTIFKAN=1` unggah dan seluruh alur tetap berjalan (hasil baca "tidak terbaca otomatis" bukan masalah).
- **Credential lama** (punya daftar dokter FINAL / kandidat / dokumen daftar dokter) tetap memakai alur dan halaman lama,
  dapat dibuka, direview, dan PDF lama tetap dapat diunduh. Penentuan alur dari data yang ada (`AspekSDM.memakai_daftar_dokter`), bukan kolom penanda.
- **PDF resmi tidak berubah**: jumlah baru dipetakan ke kunci mapping yang sama; snapshot export menambah `mode_input` dan `rekap_sip`.
- Migrasi aditif: `documents.0006` (jenis `REKAP_SIP_DOKTER` + satu current per kredensial), `sdm.0003` (18 kolom `jumlah_*` nullable).

## 3e. Aspek SDM & daftar dokter aktif (Tahap 4) — alur LAMA (credential yang sudah memakai daftar dokter)

Halaman `/kredensial/<id>/sdm/` berisi section **A. Daftar Dokter Aktif**, **B. Tenaga Kesehatan**,
**C. Tenaga Lainnya**, **D. Sertifikasi**, dan **E. Ringkasan Nilai Aspek SDM**.

**Jumlah dokter umum dan dokter spesialis tidak diinput manual**: dihitung dari daftar dokter FINAL.

```
Upload daftar dokter (PDF multi-page / JPG / JPEG / PNG; boleh beberapa file)
  → ekstraksi lokal (PDF digital: text layer; scan/foto: Tesseract) → teks mentah (tidak pernah diubah)
  → parser → kandidat dokter (hasil OCR = USULAN)
  → Verifikasi Tahap 1: edit nama/kategori/spesialisasi/aktif, tambah dokter yang tidak terbaca,
    hapus baris yang bukan dokter, putuskan "Kemungkinan duplikat" (Gabungkan / Tetap pisah)
  → [Konfirmasi Verifikasi Tahap 1]  (snapshot tersimpan)
  → Review Final: Dokter Umum / Dokter Spesialis / Total Dokter Aktif + tabel + 17 spesialisasi
  → [KONFIRMASI DAFTAR DOKTER FINAL] (Verifikasi Tahap 2)  → daftar FINAL dipakai perhitungan SDM
```

- Kategori dokter: *Dokter umum*, *Dokter spesialis*, *Dokter lainnya (mis. dokter gigi)*, *Belum terklasifikasi*.
  Spesialis memilih salah satu dari **17 kategori resmi** atau *Spesialisasi lain* (ikut total dokter,
  tidak memengaruhi nilai kategori resmi).
- Parser hanya memberi **saran** dari gelar (`dr.`, `drg.`, `Sp.PD`, `Sp.THT-KL`, ...) atau kolom keterangan.
  Bila tidak yakin (gelar tidak dikenal, dua spesialisasi, gelar bertentangan dengan keterangan, `DR`
  huruf besar saja) → *Belum terklasifikasi* dengan catatan; tidak ditebak.
- Duplikat tidak pernah digabung otomatis. Gabungkan = baris ditandai *digabung* (tidak dihapus,
  tidak dihitung dua kali).
- Setelah Tahap 1, daftar terkunci; "Kembali ke Verifikasi Tahap 1" membuka lagi (snapshot lama tetap
  tersimpan). Daftar final juga dapat dibuka kembali; selama belum difinalkan ulang, SDM tidak lengkap.
- Upload/OCR terbatas `OCR_MAKS_HALAMAN_DAFTAR_DOKTER` halaman (default 30); bila PDF lebih panjang,
  halaman SDM menampilkan peringatan agar dokter di halaman sisanya ditambahkan manual.
- **Nilai jumlah dokter umum**: 1–5 = 1; **6 atau lebih = 2** (keputusan pemilik produk: >= 6); **0 = PERLU KONFIRMASI** (aturan belum
  ada, tidak diberi nilai); 0 juga belum ada aturan (PERLU KONFIRMASI).
- **Dokter spesialis** per 17 kategori: jumlah > 0 → Ada (1), 0 → Tidak (0); jumlah sebenarnya ditampilkan.
- Butir 3–8 tenaga kesehatan (Ada/Tidak), tenaga lainnya (Ya/Tidak), dan sertifikasi (Ya/Tidak) dipilih
  manual. "Dokter di Ruang gawat darurat" tidak disimpulkan dari daftar dokter.
- **Simpan Draft**: boleh belum upload, OCR belum selesai, tahap 1/2 belum selesai, pilihan belum lengkap.
- **Simpan & Lanjutkan**: semua pilihan manual dijawab, daftar dokter FINAL, jumlah dokter umum bukan 0
  (atau 0). Bila lolos, Nilai Aspek (a) dihitung dan dicatat, status kredensial tidak berubah, lalu
  lanjut ke halaman Sarana dan Prasarana: "Data SDM berhasil disimpan. Lanjutkan pengisian Aspek Sarana dan Prasarana."
- Hanya subtotal **Nilai Aspek (a)** yang dihitung. a × 4, total nilai akhir, /319, dan kategori
  belum dibuat (tahap scoring keseluruhan).

## 3f. Aspek Sarana dan Prasarana (Tahap 5)

Halaman `/kredensial/<id>/sarana-prasarana/` berisi **42 butir** bagian "C. Aspek Sarana dan Prasarana"
formulir resmi, dikelompokkan persis seperti formulir: **Bangunan** (8), **Ruangan** (19), **Prasarana di
ruang tunggu** (9), **Prasarana lainnya** (3), **Layanan tambahan lainnya** (3). Setiap butir memiliki satu
jawaban (radio); angka di samping pilihan adalah nilai menurut formulir. Pilihan selain Tidak/Ya:
Kepemilikan (Sewa/Pinjam Pakai 0, Milik 1), Akses jalan (Satu arah 0, Dua arah 1), Tempat parkir (Tidak ada 0,
roda dua 1, roda empat 1, roda dua dan empat 2).

- **Nilai Aspek (b)** = jumlah nilai pilihan terpilih; **maksimum 57** (Bangunan 10, Ruangan 27, Prasarana
  ruang tunggu 10, Prasarana lainnya 6, Layanan tambahan 4). Nilai selalu dihitung ulang di server dari kode
  jawaban; angka dari browser tidak dipakai.
- **Simpan Draft**: boleh kosong/sebagian; tidak mengisi nilai untuk butir yang belum dijawab; subtotal yang
  tampil hanya "sementara".
- **Simpan & Lanjutkan**: semua 42 butir wajib dijawab. Bila lolos, Nilai Aspek (b) dicatat, status
  kredensial tidak berubah, lalu lanjut ke halaman Aspek Lainnya: "Data Sarana dan Prasarana berhasil
  disimpan. Lanjutkan pengisian Aspek Lainnya."
- Setiap penyimpanan tercatat di **Log Sarana dan Prasarana** (butir yang berubah lama → baru, siapa,
  kapan); dapat dilihat di Admin Data (hanya-baca) dan ringkas di halaman Sarpras.
- Hanya subtotal **(b)** yang dihitung; b × 3, total nilai akhir, /319, dan kategori belum dibuat.

## 3g. Aspek Lainnya (Tahap 6)

Halaman `/kredensial/<id>/aspek-lainnya/` berisi **4 butir** bagian "D. Aspek Lainnya" formulir resmi, urut
sesuai formulir: **Standar pelayanan**, **Prosedur administrasi dan pelaporan**, **Kesediaan menggunakan
aplikasi PLKK**, **Kesediaan memasang logo PLKK dan media informasi**. Setiap butir: **Tidak = 0**, **Ya = 2**
(radio; tidak memilih = "Belum dijawab", yang **bukan** Tidak dan **bukan** nilai 0).

- **Nilai Aspek (c)** = jumlah nilai pilihan terpilih; **maksimum 8**. Selalu dihitung ulang di server dari
  kode jawaban; angka/field lain dari browser tidak dipakai.
- **Simpan Draft**: boleh kosong/sebagian/lengkap; nilai c tidak dicatat; subtotal yang tampil "sementara".
- **Simpan & Lanjutkan**: 4 butir wajib dijawab. Bila lolos, Nilai Aspek (c) dicatat, status kredensial tidak
  berubah, lalu menuju halaman Review: "Data Aspek Lainnya berhasil disimpan. Lanjutkan ke Review."
- Setiap penyimpanan yang mengubah data tercatat di **Log Aspek Lainnya** (append-only; Admin Data hanya-baca).
- Halaman ini hanya menghitung subtotal **(c)**; c × 2, total nilai akhir, /319, dan kategori ada di halaman Review.
- Setelah menarik perubahan Tahap 6 jalankan `manage.py migrate`: kredensial lama otomatis mendapat baris
  Aspek Lainnya kosong ("Belum dijawab"); data Tahap 1–5 tidak berubah.

## 3h. Review keseluruhan & nilai kredensial (Tahap 7)

Halaman `/kredensial/<id>/review/` (langkah 6 stepper) menampilkan **A. Identitas**, **B. Aspek Legalitas**,
**C. SDM**, **D. Sarana dan Prasarana**, **E. Aspek Lainnya**, dan **F. Hasil Akhir**, masing-masing dengan status
(Lengkap / Belum lengkap / PERLU KONFIRMASI), alasan, dan tautan **Edit**/**Perbaiki** ke halaman bagian itu.

Rumus (tabel penilaian akhir formulir resmi, halaman 4):

```
Total Nilai Akhir = (a × 4) + (b × 3) + (c × 2)        a maks. 33, b maks. 57, c maks. 8  → maks. 132 + 171 + 16 = 319
Nilai Kredensial  = (Total Nilai Akhir / 319) × 100%
Kategori          : > 75% = A;  50%–75% = B (tepat 50% dan tepat 75% termasuk B);  < 50% = C
```

- **Legalitas tidak dinilai dengan angka** dan tidak masuk pembilang maupun pembagi 319; Legalitas adalah prasyarat.
- Hasil akhir hanya **FINAL** bila: Identitas PLKK & Pemilik lengkap; Legalitas lengkap dan lolos aturan Tahap 3
  (tanggal hari ini); daftar dokter FINAL + semua pilihan SDM terjawab; tidak ada PERLU KONFIRMASI (mis. dokter umum
  **0** atau **6**); 42 butir Sarpras dan 4 butir Aspek Lainnya terjawab; dan nilai a/b/c sudah dicatat lewat
  **Simpan & Lanjutkan** masing-masing (sama dengan hitung ulang). Bila belum: **BELUM SIAP DINILAI** + daftar alasan;
  total, persentase, dan kategori tidak ditampilkan; bagian kosong tidak pernah dianggap 0.
- Semua angka dihitung ulang di server setiap kali halaman dibuka (tidak disimpan, tidak ada tabel baru). Halaman hanya
  menerima GET; POST/PUT/PATCH/DELETE ditolak (405), sehingga nilai/kategori tidak dapat dikirim dari browser.
- Kategori ditentukan dari persentase **eksak** (pecahan, tanpa float); persentase ditampilkan 2 desimal dengan koma
  (locale Indonesia), mis. `79,94%`.
- Membuka Review **tidak** mengubah status kredensial. Bila siap, halaman menampilkan "Siap untuk proses dokumen akhir" dan tombol
  **Generate PDF Resmi** pada bagian Dokumen Akhir / Arsip (Tahap 8, bagian 3i).

## 3i. Dokumen akhir: export PDF resmi, tanda tangan offline, arsip (Tahap 8)

```
Review FINAL → [Generate PDF Resmi] → PDF baru = template resmi + lapisan isian (versi v1, v2, ...)
  → unduh → cetak → tanda tangan MANUAL (Tim Penilai & Kepala Kantor Cabang) → scan menjadi PDF
  → upload "PDF bertanda tangan" pada versi yang sama → arsip/riwayat
```

- **Template resmi tidak pernah diubah.** File hanya dibaca (`rb`), hash SHA-256 dicek sebelum setiap export (berbeda →
  export ditolak), dan hasilnya selalu **file baru** di `storage/generated_pdf/<uuid>.pdf`. Isi template tidak
  dirasterisasi/digambar ulang: isian ditempel sebagai lapisan transparan di atasnya (4 halaman A4 tetap 4 halaman A4).
- **Hanya bila Review FINAL.** Tombol tampil aktif hanya bila Review "Siap dinilai"; server menghitung ulang Review saat
  tombol ditekan dan menolak dengan alasan yang sama seperti halaman Review (mis. Legalitas tidak valid, dokter umum 0,
  nilai belum dicatat). Nilai/total/persentase/kategori **tidak pernah** diterima dari browser.
- **Isi PDF** (koordinat terpusat di `apps/export_pdf/mapping.py`): Identitas PLKK & Pemilik (dari snapshot kredensial;
  e-mail kosong ditulis "-"), tanda ✓ pada Jenis/Status Kepemilikan, 8 butir Legalitas (Ya/Tidak), SDM (pilihan
  jumlah dokter umum + "jumlah dokter umum: N", 17 spesialisasi Ada/Tidak, 14 pilihan manual) beserta nilai per butir,
  42 butir Sarpras, 4 butir Aspek Lainnya, Nilai Aspek (a)/(b)/(c), tabel penilaian akhir (a/b/c, a×4, b×3, c×2, Total
  Nilai Akhir), Nilai Kredensial (mis. `79,94%`), dan ✓ pada kategori A/B/C di tabel kriteria. Margin bawah setiap
  halaman berisi catatan kendali dokumen kecil (kode faskes, periode, versi export, waktu, halaman) agar cetakan/scan
  dapat dicocokkan dengan versinya. Pilihan lain pada template tidak dihapus.
- **Blok tanda tangan dibiarkan kosong** (tempat/tanggal, nama, jabatan, tanda tangan). Sistem tidak membuat, menempel,
  atau memverifikasi tanda tangan.
- **Versi & snapshot.** Setiap export = versi baru (v1, v2, ...) dengan snapshot data & nilai saat itu, waktu, admin,
  SHA-256 PDF dan template. Export lama tidak pernah ditimpa dan tetap dapat diunduh. Revisi data setelah export → Review
  menghitung nilai baru → export berikutnya menjadi versi baru.
- **Teks terlalu panjang** diperkecil sampai batas minimum (alamat dibungkus ke 2 baris formulir), lalu dipotong dengan
  "..."; versi tersebut ditandai **PERLU REVIEW** beserta peringatannya. Teks tidak pernah keluar dari kotaknya.
- **PDF bertanda tangan**: hanya PDF (magic bytes + dapat dibuka pypdf; PDF berpassword ditolak), maks. 20 MB
  (`PDF_BERTANDA_TANGAN_UKURAN_MAKS_MB`) dan 20 halaman (`PDF_BERTANDA_TANGAN_MAKS_HALAMAN`), disimpan di
  `storage/signed_pdf/<uuid>.pdf`. Selalu terkait **satu versi export**. Mengganti file = revisi baru (revisi lama tetap
  ada di riwayat). Jumlah halaman berbeda dari PDF export, file identik dengan PDF export, atau upload ke versi yang bukan
  terbaru → diterima dengan **peringatan** (bukan dianggap sama diam-diam).
- **Arsip** tampil di halaman Review dan Ringkasan Kredensial: Versi, Dibuat, Oleh, Nilai, Kategori, PDF resmi, PDF
  bertanda tangan, Tanggal upload, Status (`Menunggu PDF bertanda tangan` / `PDF bertanda tangan sudah diupload`).
  Unduh tanpa login, dicek kredensial + versi (+ revisi) dari URL; tidak ada path storage yang terlihat.
- **Status kredensial mengikuti dokumen akhir**, ditetapkan server hanya setelah operasi berhasil (gagal → status tidak
  berubah): export berhasil → **Menunggu PDF bertanda tangan** (`WAITING_SIGNED_DOCUMENT`); upload PDF bertanda tangan
  berhasil untuk versi export **terbaru** → **Selesai** (`COMPLETED`). Export ulang setelah revisi data membuat versi
  terbaru yang belum bertanda tangan, sehingga status kembali ke Menunggu PDF bertanda tangan (riwayat export/PDF
  bertanda tangan lama tidak diubah); upload ke versi lama tidak menyelesaikan kredensial bila versi terbaru belum
  bertanda tangan. Kredensial berstatus ini **tetap dapat diedit**; bila data yang memengaruhi PDF/Review
  **benar-benar berubah dan tersimpan** (Identitas, Legalitas + dokumennya, SDM, Sarpras, Aspek Lainnya; Save Draft atau
  Simpan & Lanjutkan), status kembali ke **Sedang diisi** (`IN_PROGRESS`) dan riwayat export/PDF bertanda tangan tetap
  utuh; lalu Generate (→ Menunggu) dan upload versi terbaru (→ Selesai). Membuka halaman/Review, unduh, validasi gagal,
  atau menyimpan tanpa perubahan nilai tidak mengubah status. Upload bertanda tangan saat data sudah diedit tidak
  menyelesaikan kredensial. Counter dashboard memakai status ini. Status `READY_FOR_EXPORT` belum dipakai.
- **Keterbatasan SQLite (development saja):** beberapa permintaan Generate/Upload yang benar-benar bersamaan pada
  SQLite dapat menghasilkan HTTP 500 "database is locked" (data tetap konsisten, tanpa file yatim). Pada PostgreSQL
  (deployment demo berikutnya) baris kredensial dikunci `select_for_update` sehingga permintaan antre.
- Admin Data menampilkan export dan PDF bertanda tangan **hanya-baca**.

**Pemeriksaan wajib di localhost (Windows) sebelum dipakai resmi** — Cloud hanya memeriksa posisi secara otomatis
terhadap teks template, tidak pixel-perfect di printer/viewer Anda. Buat satu export dengan data uji, buka di viewer
PDF (mis. Edge/Acrobat) dan cetak di printer yang dipakai, lalu periksa:

1. 4 halaman A4, tidak ada skala/potongan saat dicetak ("Actual size"/100%);
2. setiap isian Identitas lurus dengan barisnya setelah ":", alamat panjang terbungkus di 2 baris tanpa keluar kotak;
3. tanda ✓ tepat di kiri pilihan yang benar (Jenis, Status Kepemilikan, Legalitas Ya/Tidak, SDM, Sarpras termasuk
   Tempat parkir 4 pilihan, Aspek Lainnya, kategori A/B/C);
4. angka nilai di tengah kolom "Nilai", termasuk butir yang terpotong halaman (Orthopedi hal. 1-2, Koran hal. 3-4:
   nilai di potongan sel pertama);
5. Nilai Aspek (a)/(b)/(c), tabel penilaian akhir, Total Nilai Akhir, Nilai Kredensial (`79,94%` dsb.) dan ✓ kategori;
6. blok tanda tangan halaman 4 benar-benar kosong dan cukup ruang untuk tanda tangan + nama + jabatan;
7. catatan kendali dokumen di margin bawah terbaca dan tidak terpotong printer;
8. teks sangat panjang (nama/alamat/telepon) tetap di dalam kotak dan versi ditandai PERLU REVIEW;
9. hasil scan bertanda tangan dapat diupload, diunduh kembali, dan riwayat revisinya tampil.

## 3d. OCR lokal (Tesseract) — opsional

Tidak ada layanan cloud/API pihak ketiga; dokumen tidak pernah dikirim ke luar komputer ini.
Tanpa Tesseract, PDF digital tetap terbaca dan dokumen scan/foto diisi manual.

1. Pasang **Tesseract OCR** untuk Windows (installer yang umum dipakai adalah build dari UB Mannheim;
   periksa sumber resmi di dokumentasi Tesseract) dan pilih juga data bahasa **Indonesian** (`ind`).
   Bila data bahasa tidak tersedia di installer, salin `ind.traineddata` ke folder `tessdata`.
2. Bila `tesseract` tidak ada di PATH, isi path lengkapnya di `.env`:
   `OCR_TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe`
3. Periksa: `tesseract --version` dan `tesseract --list-langs` (harus memuat `ind` dan `eng`).
   Bahasa dapat diubah lewat `OCR_TESSERACT_BAHASA` (default `ind+eng`).
4. Dokumen yang gagal sebelum Tesseract terpasang dapat diproses lagi dengan tombol
   **Jalankan ulang ekstraksi/OCR** (selama belum dikonfirmasi).
5. Server tanpa program `tesseract` (Vercel): `OCR_ENGINE=tesserocr` (default bila `VERCEL` ada) memakai paket
   `tesserocr` (wheel Linux berisi libtesseract) dan data bahasa `apps/ocr/tessdata` (identik dengan instalasi
   lokal di atas). Paket ini hanya dipasang di Linux; lihat docs/DEPLOY-VERCEL.md.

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

### 4a. Master PLKK aktif 11 Kanwil (sumber utama saat ini)

File lokal `data/raw/PLKK_AKTIF_11_KANWIL.xlsx` (tidak masuk Git: `data/raw/` di-ignore; jangan di-commit, jangan diunggah
ke GitHub/Vercel/Blob/cloud). Hirarki master: **Wilayah/Kanwil → Kantor Cabang → Faskes → Kode PLKK**. Hanya 4 kolom yang
dibaca dan disimpan (`nama_wilayah`, `nama_kantor`, `KODE PLKK (kode faskes)`, `NAMA PLKK (faskes)`); kolom lain (NO,
STATUS PKS) tidak dibaca. Path file tidak disimpan di database.

```powershell
# a) Simulasi + laporan rekonsiliasi (database tidak berubah)
.\.venv\Scripts\python.exe manage.py import_faskes "data/raw/PLKK_AKTIF_11_KANWIL.xlsx" --master-plkk --dry-run

# b) Import sungguhan (idempoten: aman dijalankan ulang)
.\.venv\Scripts\python.exe manage.py import_faskes "data/raw/PLKK_AKTIF_11_KANWIL.xlsx" --master-plkk
```

Aturan rekonsiliasi: **kode PLKK adalah identitas utama** (unik nasional; nama faskes tidak pernah dipakai sebagai kunci).
Faskes yang sudah ada dicocokkan lewat kode dengan primary key tetap; kantor cabang diisi/diperbarui; nama berbeda tidak ditimpa
tanpa `--perbarui-nama`; kode yang sama dengan wilayah berbeda dilaporkan sebagai konflik dan dilewati. **Tidak ada
penghapusan**: faskes lama yang tidak ada di file dilaporkan sebagai *existing-only* (tanpa kantor cabang, sehingga tidak muncul
di dropdown, tetapi record dan kredensialnya utuh); yang dipakai kredensial ditandai **PERLU KEPUTUSAN**. Satu kode dengan dua
lokasi di dalam file membatalkan import (tidak ada data tersimpan).

### 4b. Dataset klaim DKI Jakarta (cara lama, tetap didukung)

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
.\.venv\Scripts\python.exe manage.py test --exclude-tag dataset_asli   # cepat
.\.venv\Scripts\python.exe manage.py test --tag ocr_engine             # integrasi Tesseract asli
```

Sebagian besar test memakai file Excel sintetis di folder temporary. Test bertag
`dataset_asli` membaca dataset asli, sedangkan satu test di `apps/documents`, satu di `apps/sarpras`
(pembanding katalog Sarpras dengan bagian C formulir), dan satu di `apps/aspek_lainnya` (pembanding katalog
dengan bagian D) membaca PDF resmi; semuanya hanya membaca dan otomatis dilewati bila file tidak tersedia. Test dokumen memakai
PDF/JPG/PNG **sintetis** yang dibuat saat test berjalan, storage di folder temporary, dan
ekstraktor palsu (tidak bergantung pada OCR engine). Test export PDF (Tahap 8) membaca template resmi (hanya baca;
hash dicek sebelum/sesudah), menulis PDF hasil export dan "scan" sintetis hanya ke folder temporary, dan memeriksa
posisi mapping terhadap teks template dengan pypdfium2. Test daftar dokter hanya memakai nama dokter
**fiktif** (mis. "dr. Andi Fiktif"). Test bertag `ocr_engine` memakai Tesseract
asli dan otomatis dilewati bila belum terpasang; termasuk absensi/daftar hadir **sintetis** (PDF scan, JPG/PNG, foto
miring). Engine Vercel diuji di Linux: `OCR_ENGINE=tesserocr python manage.py test apps.ocr apps.documents`
(butuh `pip install -r requirements.txt` di Linux, yang memasang `tesserocr`).

---

## 7. Struktur project

```
config/                 settings, urls, wsgi/asgi
apps/
  core/                 abstract model bersama (created_at, updated_at)
  accounts/             custom User (Django admin + aktor audit sistem `system-demo`); tanpa login/logout
  faskes/               Wilayah, Faskes (+ klasifikasi cakupan RS), API dropdown, import_faskes,
                        pembaca XLSX streaming (xlsx_stream.py)
  kredensial/           Kredensial (snapshot, versi), IdentitasPLKK, IdentitasPemilik, AspekLegalitas,
                        services, aturan legalitas (legalitas.py), prasyarat & ringkasan Review (review.py),
                        stepper, dashboard, halaman identitas, legalitas & Review
  documents/            Dokumen, HasilEkstraksi (mentah), VerifikasiDokumen (terverifikasi), validasi
                        upload, storage privat, workflow, view upload/konfirmasi/unduh, system check
                        template PDF resmi
  ocr/                  engine ekstraksi lokal tanpa database: text layer PDF, Tesseract CLI,
                        render PDF scan, parser field, parser daftar dokter (parser_daftar_dokter.py)
  scoring/              aturan nilai murni: sdm.py (Nilai Aspek SDM a), sarpras.py (Nilai Aspek Sarpras b),
                        aspek_lainnya.py (Nilai Aspek Lainnya c), kredensial.py (a×4 + b×3 + c×2, /319, kategori)
  sdm/                  AspekSDM, KandidatDokter, VerifikasiDaftarDokter (snapshot Tahap 1/final),
                        DokterTerverifikasi, LogDaftarDokter; katalog 17 spesialisasi, deteksi duplikat,
                        services alur dua tahap, halaman SDM & Review Final
  sarpras/              AspekSarpras, LogSarpras; katalog 42 butir/pilihan/nilai (katalog.py), services,
                        halaman Sarana & Prasarana
  aspek_lainnya/        AspekLainnya, LogAspekLainnya; katalog 4 butir (katalog.py), services, halaman Aspek Lainnya
  export_pdf/           Dokumen akhir (Tahap 8): mapping.py (SATU-SATUNYA koordinat isian PDF), snapshot.py (Review
                        FINAL -> snapshot), overlay.py (reportlab + pypdf, template hanya dibaca), ExportPDF (versi +
                        snapshot), PDFBertandaTangan (revisi), validasi upload PDF, unduh admin, section arsip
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
docs/MONITORING.md      dashboard monitoring nasional (URL tersembunyi, login khusus, cara menyiapkan akun)
```

## 8. Database & deployment

**Lokal (default):** SQLite (`db.sqlite3`), file di folder `storage/`, OCR Tesseract. Tidak perlu `.env`.

**Database lewat URL:** set `DATABASE_URL=postgresql://USER:PASSWORD@HOST/DBNAME` (driver `psycopg` sudah ada di
`requirements.txt`; password dengan karakter khusus harus di-percent-encode). Tanpa `DATABASE_URL`, aplikasi memakai
SQLite; cara lama (`DB_ENGINE=postgresql` + `DB_NAME/DB_USER/...`) tetap didukung. Untuk URL non-lokal, `sslmode=require`
dipasang otomatis dan koneksi dibuat tanpa persistensi (`CONN_MAX_AGE=0`, tanpa server-side cursor) agar cocok dengan
pooler PostgreSQL serverless.

**Deployment demo (Vercel + Neon PostgreSQL + Vercel Blob private):** lihat
[docs/DEPLOY-VERCEL.md](docs/DEPLOY-VERCEL.md). Ringkasnya: `DOKUMEN_STORAGE=blob` memindahkan semua file (dokumen
upload, PDF hasil export, PDF bertanda tangan) ke Blob **private** tanpa URL publik; OCR di Vercel memakai engine
`tesserocr` (tanpa layanan luar) dan dapat dimatikan eksplisit dengan `OCR_DINONAKTIFKAN=1` (PDF digital tetap
terbaca, dokumen scan/foto diisi manual); batas upload diturunkan ke 4 MB
lewat `DOKUMEN_UKURAN_MAKS_MB` / `PDF_BERTANDA_TANGAN_UKURAN_MAKS_MB`. Data demo dibuat oleh
`manage.py seed_demo` (sintetis, tidak membaca Excel; aktor audit = `system-demo`). `ensure_demo_admin` tidak lagi
berguna selama `/admin/` tidak dipasang (disimpan untuk kemungkinan pemasangan ulang).

> Batasan yang diketahui (hanya relevan untuk **SQLite lokal**): penulisan serempak dari beberapa proses/tab dapat
> memunculkan `database is locked`. Deployment demo memakai PostgreSQL sehingga tidak terdampak.

## 8a. Download Semua Pengajuan (Monitoring)

Untuk uji lokal, terapkan migrasi monitoring sampai `0005_kuota_ekspor` pada database sintetis, set
`MONITORING_EKSPOR_AKTIF=True`, dan berikan `monitoring.ekspor_nasional` secara eksplisit kepada akun uji yang
sudah memiliki `monitoring.akses_monitoring`. Tidak ada pemberian otomatis. Soft-deleted memerlukan
izin `monitoring.kelola_draft` dan pilihan eksplisit.

Di **Monitoring Nasional → Download Semua Pengajuan**, pilih cakupan dan siapkan inventaris. Unduh setiap bagian
ZIP dan manifest/rekap induk; gunakan **Buat ulang bagian** untuk retry sambil mempertahankan inventaris. Inventaris
berlaku paling lama dua jam dalam sesi asal. Hasil parsial diberi penanda `PARSIAL`. Pembuatan paket tidak dapat
dilanjutkan setelah tab ditutup atau dimuat ulang. Arsip/hasil unduhan bukan snapshot atomik isi nasional.

Inventaris dibatasi delapan yang masih berlaku per akun dan enam percobaan inventaris per 15 detik, termasuk permintaan
invalid. Lease database menolak pembuatan inventaris atau stream bersamaan oleh akun yang sama; dua stream global
diizinkan. Kedaluwarsa secara otomatis menutup akses,
tetapi tidak otomatis menghapus metadata database. Operator harus menjadwalkan `python manage.py bersihkan_inventaris_ekspor`
setidaknya sekali sehari dari lingkungan privat yang disetujui: perintah ini menghapus hanya inventaris kedaluwarsa
beserta bagian dan kuota inventarisnya. Kuota akun tetap berlaku sampai reset. Tidak ada salinan ZIP atau file lampiran di database. Inventaris dapat memuat nama faskes
dan nama file sehingga harus diperlakukan sebagai data sensitif. Audit dipertahankan tanpa penghapusan otomatis;
retensi jangka panjang/arsip dan persetujuan penghapusannya harus ditetapkan pemilik sebelum aktivasi. Jangan
membersihkan tabel pengajuan, dokumen, atau audit melalui perintah ini.

ZIP maksimal 32 MiB; per bagian maksimum 40 lampiran, dengan anggaran isi 28 MiB dan cadangan 5 MiB per jawaban.
Lampiran di atas 24 MiB dan jawaban di atas 512 KiB dilaporkan gagal secara eksplisit. Inventaris dibatasi 2.000
pengajuan, 12.000 lampiran dan 1.500 bagian; jika melebihi batas, pecah cakupan menurut Kanwil/cabang/periode.
File asli yang telah diganti serta riwayat PDF resmi/bertanda tangan ikut bila opsi lampiran aktif. Jawaban terkini disimpan dalam Jawaban.json; riwayat snapshot PDF RS V1 dan Pratama dalam Snapshot-PDF.json (maksimum 1 MiB per pengajuan). Manifest memuat hash dan status PARSIAL bila versi hilang, dikecualikan atau gagal.
Kuota lampiran per inventaris adalah 18.000 request dan 1.024 MiB; per akun lintas inventaris 24.000 request dan 1.536 MiB per jendela tetap dua jam. Retry dan kegagalan dihitung. Seluruh ukuran file direservasi sebelum streaming tanpa refund, sehingga angka kuota bukan byte yang diterima browser.

Tes browser opt-in: dengan `playwright`, Chromium, dan `psutil` terpasang pada lingkungan pengujian, set
`PLKK_UJI_BROWSER=1` dan jalankan `python manage.py test apps.monitoring.tests.test_ekspor_browser`. Tes memakai
database uji dan emulator Blob loopback. Sebelum mengaktifkan fitur pada deployment, verifikasi proxy streaming
Vercel dengan store terisolasi, atur retensi inventaris sementara dan audit, dan lakukan provisioning akun terpisah.

## 9. Keamanan

- `data/raw/`, `storage/`, `*.sqlite3`, `.env`, dan virtualenv tidak masuk Git.
- Folder `storage/` **tidak** disajikan sebagai URL publik; dokumen hanya dapat dibuka melalui
  view unduh aplikasi (tanpa login) yang memeriksa kepemilikan kredensial. Nama file di disk
  berupa UUID (nama file asli hanya metadata tampilan). Folder dibuat otomatis saat upload pertama.
- OCR berjalan lokal; teks dokumen tidak ditulis ke log.
- **Tidak ada autentikasi pengguna** (lihat peringatan di atas). `/admin/` tidak dipasang (404); tidak ada halaman login yang dapat diakses.
- CSRF aktif; semua mutasi POST-only; skor/status/kepemilikan tidak pernah dipercaya dari body POST.

## Demo Formulir Pratama (PR25)

Panduan menjalankan demo SQLite/storage terisolasi, contoh sintetis dan skenario mentor:
[docs/PR25-DEMO-PRATAMA.md](docs/PR25-DEMO-PRATAMA.md).
Mapping lengkap workbook dan aturan skor 140 poin:
[docs/PR25-MAPPING-PRATAMA.md](docs/PR25-MAPPING-PRATAMA.md).
Gunakan launcher lokal pada panduan; jangan memakai konfigurasi `.env` Production untuk demo.
