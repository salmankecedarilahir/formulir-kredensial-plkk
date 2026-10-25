# PR25 — demo Formulir Pratama terintegrasi

Branch `feat/formulir-pratama-terintegrasi`, dari PR24 `cf7fc3686cbfb8eced5d218ea783de5dcc9299db`.
Tidak memerlukan merge PR24, Vercel Preview, Neon, Blob, atau credential Production.

## Menjalankan dengan aman

Gunakan launcher di bawah, **jangan gunakan `manage.py` biasa untuk demo ini**: `.env` developer dapat berisi target database lain.
Launcher membuat SQLite baru dan storage baru di Temp, memakai marker isolasi, mengabaikan environment aplikasi serta `.env`, dan hanya melayani loopback. Tidak menerima URL database.

Interpreter yang telah diverifikasi pada sesi implementasi: Python 3.12.5, Django 5.2.18, seluruh requirements terpasang pada venv terisolasi berikut. Venv dan runner PR24 tidak diubah.

```powershell
Set-Location C:\Games\formulir_kredensial
$pr25Python = 'C:\Users\Salman Rafi\AppData\Local\Temp\pr24-migration-env-510adf472b10490abc20ef24be6f0700\venv\Scripts\python.exe'

# Membuat direktori dan database BARU setiap kali; tidak menghapus atau memakai database existing.
& $pr25Python -I -B scripts/pratama_local.py init

# Salin nilai DEMO_DIRECTORY dari keluaran init, tanpa mengubah .env.
$pr25Directory = 'SALIN_PATH_DEMO_DIRECTORY_DI_SINI'
& $pr25Python -I -B scripts/pratama_local.py serve --directory $pr25Directory --port 8025
```

Buka `http://127.0.0.1:8025/`. Tidak ada service persisten atau system PATH yang diubah. Hentikan server dengan Ctrl+C.
Untuk komputer lain tanpa venv tersebut, buat venv baru di luar repository lalu install `requirements.txt` persis; jangan memakai `.venv` yang dependensinya belum diperiksa. Jalankan launcher dengan interpreter venv baru tersebut.

## Demo yang sudah disiapkan pada sesi ini

Direktori: `C:\Users\Salman Rafi\AppData\Local\Temp\pr25-pratama-1np7uk9_`.
Awal fixture: **6 faskes sintetis, 7 histori RS sintetis** periode 2000–2006. Bukan dataset 4.401 faskes / tujuh kredensial Production.
Setelah HTTP smoke, ada **12 kredensial sintetis**: tujuh histori, satu draft RS dan empat Pratama lengkap. Tujuh histori awal tetap ada.

| Contoh | URL lokal siap dibuka |
|---|---|
| RS, draft baru | `http://127.0.0.1:8025/kredensial/8/identitas/` |
| Klinik, 140/140 A | `http://127.0.0.1:8025/kredensial/9/pratama/hasil/` |
| Puskesmas, 140/140 A | `http://127.0.0.1:8025/kredensial/10/pratama/hasil/` |
| Balai pengobatan, 140/140 A | `http://127.0.0.1:8025/kredensial/11/pratama/hasil/` |
| Praktik dokter bersama, 140/140 A | `http://127.0.0.1:8025/kredensial/12/pratama/hasil/` |

ID tersebut hanya untuk direktori siap-demo ini. `init` baru memulai kembali dari fixture enam/tujuh dan ID dapat berbeda setelah pengisian.

## Persiapan dua menit sebelum presentasi

1. Buka dashboard dan pastikan banner **DEMO LOKAL — DATA SINTETIS** terlihat. Siapkan tab RS, Klinik dan Puskesmas dari tabel di atas; kedua hasil Pratama sudah dikembalikan ke **140/140**.
2. Jangan menutup proses server atau membiarkan laptop sleep. Tidak perlu internet atau login untuk demo lokal ini. Jangan membuka Preview untuk pengujian database.
3. Jika server berhenti, jalankan kembali dari PowerShell, tanpa `init` dan tanpa menyentuh `.env`:

```powershell
Set-Location C:\Games\formulir_kredensial
$pr25Python = 'C:\Users\Salman Rafi\AppData\Local\Temp\pr24-migration-env-510adf472b10490abc20ef24be6f0700\venv\Scripts\python.exe'
$pr25Directory = 'C:\Users\Salman Rafi\AppData\Local\Temp\pr25-pratama-1np7uk9_'
& $pr25Python -I -B scripts/pratama_local.py serve --directory $pr25Directory --port 8025
```

Biarkan jendela itu terbuka. Bila direktori Temp sudah hilang, gunakan prosedur `init` di awal panduan, lalu HTTP smoke pada fixture baru. ID URL setelah pembuatan ulang harus diperiksa kembali, bukan diasumsikan.

## Skenario presentasi mentor — lima menit

| Waktu | Urutan klik | Penjelasan sederhana |
|---|---|---|
| 0:00–0:30 | Dashboard → tunjukkan banner dan daftar kredensial | “Ini demo dengan data buatan. RS dan Pratama berada dalam aplikasi yang sama; data Production tidak dipakai.” |
| 0:30–1:10 | **Buat Kredensial Baru** → wilayah **DEMO SINTETIS PR25** → **KANTOR DEMO SINTETIS** → **Rumah Sakit**, periode **2026** → **Buat Draft Kredensial** → **Buka kredensial yang sudah ada** → **Identitas PLKK** | “Faskes dipilih dari master database. RS tetap menggunakan formulir RS. Periode yang sama tidak membuat duplikat.” Tab RS yang sudah disiapkan dapat dipakai bila perlu mempercepat. |
| 1:10–2:40 | Kembali ke **Buat Kredensial Baru**, pilih wilayah/kantor yang sama → **Klinik**, periode **2026** → **Buat Draft Kredensial** → **Buka kredensial yang sudah ada**. Pada hasil, klik **Buka / lanjutkan pengisian** → tunjukkan **Jenis: Klinik** yang terkunci → cari **Dokter umum**, ubah pilihan radio `> 1` menjadi `1` (skor tidak ditampilkan saat mengisi) → **Simpan isian lengkap & lihat hasil** → muat ulang | “Klasifikasi terverifikasi menentukan formulir di server. Jawaban disimpan; skor dihitung ulang otomatis, dari 140 menjadi **136/140**. Jenis tidak bisa diganti sembarang.” Buka pengisian lagi untuk menunjukkan pilihan `1` tetap tersimpan. |
| 2:40–4:00 | Buka tab hasil **Puskesmas** → **Buka / lanjutkan pengisian** → tunjukkan **Jenis: Pusat kesehatan masyarakat** → ubah Dokter umum dengan cara yang sama → **Simpan isian lengkap & lihat hasil** → muat ulang | “Puskesmas memakai formulir Pratama yang sama, dengan identitas, jawaban, dan hasil tersendiri.” Total menjadi **136/140** dan tetap tersimpan. |
| 4:00–4:35 | **Buat Kredensial Baru** → wilayah/kantor demo → **Klinik bernama demikian, BELUM diverifikasi** → periode **2026** → **Buat Draft Kredensial** | “Nama mengandung kata Klinik tidak cukup. Sistem menolak sampai jenis diverifikasi petugas berwenang.” |
| 4:35–5:00 | Kembali ke hasil Klinik/Puskesmas dan dashboard | “Maksimum workbook 140. Histori RS tetap ada. Ini isian dan penilaian; belum merupakan persetujuan resmi atau PDF bertanda tangan.” |

**Setelah latihan/presentasi:** bila ingin mengembalikan contoh lengkap, buka masing-masing form Klinik dan Puskesmas, kembalikan Dokter umum ke pilihan `> 1`, lalu simpan lengkap. Total kembali **140/140**. Buka ulang form setelah setiap penyimpanan; jangan memakai tab lama karena pemeriksaan revisi menolak penimpaan data.

Untuk memperlihatkan pembuatan draft yang benar-benar baru, gunakan periode **2027** yang belum dipakai, lalu **Simpan draft** dengan isian parsial. Hasil parsial tidak menampilkan skor akhir palsu. Contoh 2026 di atas sengaja digunakan agar demonstrasi lima menit tidak perlu mengisi ulang seluruh 38 butir.

Balai Pengobatan dan Praktik Dokter Bersama juga memakai formulir yang sama; hasil lengkapnya tersedia pada tabel URL. Opsional: buka `/kredensial/9/sdm/` untuk menunjukkan endpoint RS menolak record Pratama.

Untuk periode yang sudah dibuat, aplikasi menampilkan tautan kredensial existing dan tidak membuat duplikat. Gunakan periode lain atau `init` baru; jangan reset database pengguna.

## Pengujian dan pengisian contoh melalui HTTP

```powershell
& $pr25Python -I -B scripts/pratama_local.py check --directory $pr25Directory
& $pr25Python -I -B scripts/pratama_local.py migration-check --directory $pr25Directory
& $pr25Python -I -B scripts/pratama_local.py test apps.pratama --directory $pr25Directory
& $pr25Python -I -B scripts/pratama_local.py test apps --directory $pr25Directory

# Opsional: server lokal sedang berjalan, fixture baru, periode belum ada.
# Membuat 1 draft RS + 4 Pratama lengkap dengan 140/140; menolak jenis belum diverifikasi.
& $pr25Python -I -B scripts/pratama_http_smoke.py --port 8025 --periode 2026
```

Tests memakai database terpisah in-memory. Migration preservation test membuat **4.401 master dan tujuh histori sintetis**, lalu memeriksa seluruh field lama/digest sebelum dan sesudah migration. Itu bukti preservasi pada fixture, bukan audit baru atas Production.

## Fitur dan batasan

- Semua 38 butir penilaian, lima legalitas, identitas dan blok pengesahan workbook dipetakan; lihat [mapping lengkap](PR25-MAPPING-PRATAMA.md).
- Maksimum 140 = SDM 8×4 + Sarpras 28×3 + Lainnya 12×2. Skor dihitung server, kategori memakai nilai eksak sebelum pembulatan.
- C91 tidak memiliki label pilihan skor 0. UI menyatakannya secara eksplisit dan tidak mengarang label Tidak. Butuh konfirmasi pemilik workbook; angka skornya sendiri tersedia.
- Workbook tidak memiliki formula sel/validasi Excel; kelengkapan dan batas panjang input adalah kebijakan aplikasi yang didokumentasikan. Legalitas tidak diberi aturan kelulusan tambahan.
- Satu jenis formulir per kredensial dan snapshot jenis saat dibuat. Histori lama mendapat penanda RS; tidak direklasifikasi menurut master sekarang. Perubahan klasifikasi master mengunci edit Pratama tetapi mempertahankan hasil historis.
- Revisi form mencegah tab lama menimpa simpanan baru. Versi katalog berbeda menolak rescoring otomatis.
- Belum ada upload/verifikasi dokumen Pratama, OCR, PDF resmi Pratama, tanda tangan atau penghapusan Pratama. Label Isian lengkap bukan persetujuan resmi/status selesai bertanda tangan.
- `FORMULIR_PRATAMA_AKTIF` baru default OFF; pengisian Pratama memerlukan juga `KLASIFIKASI_FASKES_AKTIF`. Keduanya hanya diaktifkan di settings demo lokal. Hasil tersimpan tetap dapat dibaca bila flag OFF.
- Semantik PR24 dipertahankan: saat klasifikasi OFF, eligibility RS lama mengikuti scope; unknown dapat mengikuti aturan legacy, **tanpa menetapkan jenis master**. Saat ON, unknown ditolak. Non-RS definitif tidak pernah dialihkan ke form RS.
- Otorisasi perubahan klasifikasi tetap mensyaratkan AUTH_WAJIB=True, login aktif dan izin eksplisit. Fixture lokal mencatat lima klasifikasi melalui service audit PR24 dengan petugas sintetis; tidak memberi kemampuan klasifikasi pada pengunjung demo.
- PostgreSQL row-lock concurrency harus diuji terpisah pada scratch PostgreSQL sebelum rilis; SQLite tidak membuktikan perilaku locking Production.
- Dua migration baru hanya dijalankan secara lokal. Tidak ada migration Neon, merge, push atau deployment.
- Flag OFF tidak membuat deploy PR25 aman pada schema lama: sebelum deployment apa pun, faskes.0005 dan kedua migration PR25 harus diterapkan melalui proses rilis yang diotorisasi terpisah. Runner PR24 yang sudah direview tidak mencakup migration PR25.

## Usulan PR25

Judul: **Integrasikan satu Formulir Pratama berbasis workbook dengan routing klasifikasi faskes**.
Base review bertumpuk: `feat/klasifikasi-jenis-faskes`. Jangan merge otomatis atau deploy Preview yang berbagi database Production.
Perubahan PR25 membuat checkout ini berbeda dari approved checkout runner PR24; jangan menjalankan runner Production dari branch ini.
