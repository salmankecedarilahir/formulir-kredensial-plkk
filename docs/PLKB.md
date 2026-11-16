# Formulir Kredensial PLKB — audit sumber dan implementasi lokal

## Sumber otoritatif

- Berkas lokal: `data/raw/formulir-kredensialing-plkb.xlsx` (tidak dibundel/diunggah ke Git atau deployment).
- SHA-256: `9d20f952aa942357f08f5aaf16635a13c841455537e49586e1d278751462b0d9`.
- Satu worksheet **PLKB**, visible. Dimensi tersimpan A1:Z979; seluruh isi nonkosong berada di A1:E148.
- Merge cells diperiksa, termasuk E35:E37, E57:E60 dan seluruh sel Nilai gabungan. Satu pilihan per indikator,
  bukan penjumlahan semua baris pilihan. A24:A27 adalah satu persyaratan ruang dengan tiga subbutir.
- Tidak ada formula aktif (`data_type=f`), data validation/dropdown Excel, defined names, sheet/baris/kolom
  tersembunyi, external links, drawing atau kontrol tertanam. Pilihan adalah teks dalam sel, bukan validasi Excel.
- Rekap C129:C131, E129:E132, E134 dan subtotal E44/E102/E125 kosong; tidak ada cached result untuk dibandingkan.
  Rumus sumber adalah **teks** E128 dan A134. Audit tidak mengubah atau menyimpan ulang workbook asli.
- Ejaan sumber dipertahankan (mis. `adminsitrasi`, `adminitrasi`, `kendaran`, `kepuasaan`, `LPKK`).

## Inventaris identitas dan pengesahan

| Sel label | Isian |
|---|---|
| B5 | Nama PLKB (diisi manual saat membuat draft; ditampilkan kembali tanpa kode faskes) |
| B6, C6:E7 | Alamat, dua baris pada sumber; satu teks multibaris di web |
| B8 | Kode Pos |
| B9 | Nomor Telepon |
| B10 | Alamat e-mail |
| B11 | NPWP |
| B12, C12:C14 | Status Kepemilikan: Pemerintah pusat / Pemerintah daerah / Swasta |
| B17 | Nama Pemilik/Pimpinan |
| B18 | Nomor Telepon/Handphone pemilik |
| B19 | Alamat e-mail pemilik |
| B141 | Nama Kab/Kota, tanggal (dua input mengikuti satu label sumber) |
| B142, B147 | Tim Penilai, Nama Tim Penilai |
| B148 | Jabatan tim penilai |
| D142, D147, D148 | Menyetujui; Nama Kepala Kantor Cabang; jabatan tetap Kepala |

Tidak ada jenis RS/Pratama, nomor identitas pimpinan, kode faskes, dokter, atau isian medis tambahan pada sumber ini.
Kanwil, Kantor Cabang, dan periode adalah metadata proses aplikasi, menggunakan relasi dan rentang tahun existing
(2000–2100). Pengesahan administratif opsional, tidak dibuatkan nama pejabat atau tanda tangan.

## A. Legalitas — 9 jawaban Ya / Tidak, tanpa skor

| Sel label | Indikator |
|---|---|
| B22 / D22 | Surat Izin Operasional |
| B23 / D23 | Nomor Pokok Wajib Pajak (NPWP) |
| B25 / D25 | Paling sedikit memiliki ruang — a. ruang kantor/adminitrasi |
| B26 / D26 | Paling sedikit memiliki ruang — b. ruang teori |
| B27 / D27 | Paling sedikit memiliki ruang — c. ruang praktik |
| B28 / D28 | Memiliki program pelatihan kerja berbasis kompetensi kerja bagi penyandang disabilitas |
| B29 / D29 | Memiliki sistem evaluasi pembelajaran |
| B30 / D30 | Memberikan sertifikat pelatihan dan/atau sertifikat kompetensi kerja |
| B31 / D31 | Pekerja terdaftar sebagai Peserta BPJS Ketenagakerjaan |

Workbook tidak memberi bobot atau rumus veto kelayakan pada A. Jawaban Tidak tetap dicatat dan ditampilkan;
aplikasi tidak mengarang pengurangan skor ataupun keputusan penolakan legalitas.

## B. SDM — 4 indikator

Nilai pilihan terdapat di kolom D pada baris yang sama dengan pilihan C. Nilai maksimum aspek **12**; bobot **4** (D129).

| Sel label / pilihan | Indikator | Pilihan → nilai |
|---|---|---|
| B35 / C35:C37 | Jumlah instruktur | 1 - 3 → 2; 3 - 6 → 4; > 6 → 6 |
| B38 / C38:C39 | Tenaga adminsitrasi | Tidak → 0; Ya → 2 |
| B40 / C40:C41 | Tenaga keamanan | Tidak → 0; Ya → 2 |
| B42 / C42:C43 | Tenaga kebersihan | Tidak → 0; Ya → 2 |

## C. Sarana dan Prasarana — 24 indikator

Nilai maksimum aspek **48**; bobot **3** (D130). Kolom D memuat nilai pilihan C pada baris yang sama.

| Kelompok | Sel label / pilihan | Indikator | Pilihan → nilai |
|---|---|---|---|
| Bangunan (A48) | B49 / C49:C50 | Kepemilikan | Sewa → 0; Milik → 2 |
| Bangunan | B51 / C51:C52 | Berada di jalan utama | Tidak → 0; Ya → 2 |
| Bangunan | B53 / C53:C54 | Akses jalan | Satu arah → 0; Dua arah → 2 |
| Bangunan | B55 / C55:C56 | Dilewati kendaran umum | Tidak → 0; Ya → 2 |
| Bangunan | B57 / C57:C60 | Tempat parkir | Tidak ada → 0; Ada untuk kendaraan roda dua → 1; Ada untuk kendaraan roda empat → 1; Ada untuk kendaraan roda dua dan empat → 2 |
| Bangunan | B61 / C61:C62 | Sarana air bersih | Tidak → 0; Ya → 2 |
| Bangunan | B63 / C63:C64 | Genset | Tidak → 0; Ya → 2 |
| Ruangan (A65) | B66 / C66:C67 | Ruang tunggu | Tidak → 0; Ya → 2 |
| Ruangan | B68 / C68:C69 | Ruang kelas | Tidak → 0; Ya → 2 |
| Ruangan | B70 / C70:C71 | Ruang adminitrasi dan manajemen | Tidak → 0; Ya → 2 |
| Ruangan | B72 / C72:C73 | Ruang bengkel/workshop/praktek | Tidak → 0; Ya → 2 |
| Ruangan | B74 / C74:C75 | Toilet | Tidak → 0; Ya → 2 |
| Ruangan | B76 / C76:C77 | Kantin | Tidak → 0; Ya → 2 |
| Prasarana Penunjang (A78) | B79 / C79:C80 | Dispenser/tempat minum | Tidak → 0; Ya → 2 |
| Prasarana Penunjang | B81 / C81:C82 | Pendingin ruangan | Tidak → 0; Ya → 2 |
| Prasarana Penunjang | B83 / C83:C84 | Tempat sampah | Tidak → 0; Ya → 2 |
| Prasarana Penunjang | B85 / C85:C86 | Televisi | Tidak → 0; Ya → 2 |
| Prasarana Penunjang | B87 / C87:C88 | Koran dan/atau majalah | Tidak → 0; Ya → 2 |
| Prasarana Penunjang | B89 / C89:C90 | Sistem kepuasaan pelayanan | Tidak → 0; Ya → 2 |
| Prasarana Penunjang | B91 / C91:C92 | Jaringan internet (Wi-Fi) | Tidak → 0; Ya → 2 |
| Prasarana Penunjang | B93 / C93:C94 | Alat Pemadam Api Ringan (APAR) | Tidak → 0; Ya → 2 |
| Layanan tambahan lainnya (A95) | B96 / C96:C97 | Pelatihan daring | Tidak → 0; Ya → 2 |
| Layanan tambahan lainnya | B98 / C98:C99 | Memberikan sertifikat pelatihan | Tidak → 0; Ya → 2 |
| Layanan tambahan lainnya | B100 / C100:C101 | Informasi pasar kerja | Tidak → 0; Ya → 2 |

Nama lengkap kelompok A78: “Prasarana Penunjang (di ruangan yang dapat diakses oleh peserta)”.

## D. Aspek Lainnya — 9 indikator, kelompok Legal (A105)

Nilai maksimum aspek **25**; bobot **2** (D131).

| Sel label / pilihan | Indikator | Pilihan → nilai |
|---|---|---|
| B107 / C107:C108 | Standar pelayanan | Tidak → 0; Ya → 2 |
| B109 / C109:C110 | Prosedur administrasi dan pelaporan | Tidak → 0; Ya → 2 |
| B111 / C111:C112 | Kesediaan memasang logo LPKK dan media informasi | Tidak → 0; Ya → 2 |
| B113 / C113:C114 | Jumlah hari operasional | < 5 hari seminggu → 1; 5 - 7 hari seminggu → 2 |
| B115 / C115:C116 | Jam operasional | < 8 jam per hari → 1; 8 - 24 jam per hari → 2 |
| B117 / C117:C118 | Jumlah program pelatihan kerja berbasis kompetensi kerja bagi penyandang disabilitas | 1 - 4 → 1; > 4 → 4 |
| B119 / C119:C120 | Memiliki sistem evaluasi pembelajaran | Tidak → 0; Ada → 3 |
| B121 / C121:C122 | Terdaftar pada Sistem Informasi Ketenagakerjaan | Tidak → 0; Ada → 4 |
| B123 / C123:C124 | Terakreditasi dari lembaga akreditasi | Tidak → 0; Ada → 4 |

## Audit perhitungan dan temuan

1. Subtotal a = jumlah satu nilai pilihan per 4 indikator SDM; b = 24 indikator Sarpras; c = 9 indikator Lainnya.
2. E128 menyatakan `(t) = (r) x (s)`; D129:D131 berisi 4, 3, 2. Total = **a × 4 + b × 3 + c × 2**.
3. Maksimum aktual = **12 × 4 + 48 × 3 + 25 × 2 = 242**, konsisten dengan teks A134.
4. Minimum aktual = **2 × 4 + 0 × 3 + 3 × 2 = 14**; bukan nol. Semua pilihan terendah menghasilkan 5,79%.
5. B137:C139: A **>75%**, B **50%–75% inklusif**, C **<50%**. Perbandingan memakai rasio eksak sebelum
   pembulatan tampilan dua desimal. Total 120 → C; 121 → B; 181 → B; 182 → A. Tepat 75% = 181,5/242,
   tidak dapat dicapai oleh total integer, tetapi batas inklusif tetap diterapkan sesuai sumber.
6. **Ambiguitas C35:C36:** `1 - 3` dan `3 - 6` tumpang tindih untuk jumlah instruktur 3. Dampaknya memilih
   pilihan pertama/kedua berbeda 2 × 4 = **8 nilai akhir** (≈3,31 poin persentase), dapat mengubah kategori.
   Aplikasi mempertahankan pilihan sumber sebagai radio; tidak menyediakan input jumlah yang dikonversi otomatis
   atau mengubah rentang menjadi 1–2/4–6. Penilai menentukan pilihan sumber. Temuan dicatat pada hasil/PDF.
7. Sumber tidak menyediakan pilihan nol instruktur atau nol program. Tidak ditambahkan pilihan baru/otomatis nol.
8. B111 menyebut “LPKK”; tidak dikoreksi diam-diam menjadi PLKK/PLKB. Tidak ada ketidaksesuaian material
   pada penyebut, bobot, atau batas kategori. Tidak ada formula aktif Excel yang dapat dinyatakan “lulus recalculation”.

## Model dan kebijakan aplikasi

- Satu tabel baru `plkb_kredensialplkb`, UUID PK, FK PROTECT ke Wilayah/KantorCabang existing; tidak berelasi ke
  `Faskes` atau `Kredensial` RS/Pratama. Tidak ada master PLKB nasional.
- Nama manual NFKC + normalisasi spasi, 3–255 karakter, harus mengandung huruf, tanpa markup/control/directional
  characters; kunci SHA-256 nama casefold. Sejak migrasi `plkb.0002`: `nomor_pengajuan` (1, 2, 3, ...; DEFAULT 1 untuk
  baris lama) dan UNIQUE `(kantor, nama_kunci, periode, nomor_pengajuan)`.
- Pengajuan ulang untuk kantor + nama + periode yang sama dibuat sebagai record baru bernomor berikutnya (di bawah kunci
  Kantor Cabang; constraint unik pengaman terakhir), dari browser mana pun. Pesan informasi tidak memuat UUID, nama
  pemilik, jawaban, atau tautan milik browser lain; record lain tidak dibaca maupun diubah.
- Nama Kanwil/Kantor disnapshot; riwayat tidak mengikuti perubahan nama master. Identitas dokumen tidak diubah saat edit.
- JSON identitas/jawaban hanya menerima kode katalog. Nilai kiriman klien tidak dipakai; scoring PLKB mandiri.
- `versi_katalog` adalah hash katalog terstruktur; versi berbeda ditolak, bukan dinilai ulang diam-diam.
- Optimistic revision + row lock mencegah tab basi menimpa jawaban. POST lengkap memerlukan 9 identitas tersisa,
  9 legalitas dan 37 indikator; simpan draft menerima parsial. Ini kebijakan kelengkapan aplikasi, bukan validasi Excel.
- Mode browser memakai fungsi/cookie existing `plkk_pemilik`; database hanya menyimpan hash. Seluruh detail/form/
  hasil/PDF dibatasi query server. UUID bukan bukti kepemilikan. Login mendatang memakai middleware dan aktor existing.
- Dashboard menampilkan seksi PLKB tersendiri saat ON; statistik Kredensial/status menyertakan PLKB yang terlihat oleh
  browser, sedangkan statistik Wilayah/Faskes tidak memasukkan PLKB.
- `PLKB_AKTIF=False` default: menu, create, API kantor PLKB dan edit tertutup; dashboard tidak melakukan SQL PLKB
  sehingga kode OFF kompatibel sebelum migrasi. Hasil/detail/PDF yang sudah ada tetap dapat dibaca dengan kebijakan
  privasi existing lewat URL tersimpan, bukan menjadi publik saat flag berubah.
- PDF read-only dihitung dari konteks hasil yang sama, memvalidasi ulang kelengkapan, tidak menulis Blob/database.
  Tampilan mengikuti urutan sumber, logo BPJS existing dan ruang pengesahan; PDF RS/Pratama tidak diubah.

## Migrasi dan release

- `apps/plkb/migrations/0001_initial.py`: **CreateModel saja**, bergantung `faskes.0008` dan custom user. Tidak ada
  ALTER/backfill/DELETE pada tabel existing. Reversing migration membuang dokumen PLKB: jangan reverse setelah dipakai.
- Fase ini hanya lokal/scratch sintetis. Jangan menjalankan migrate, pengujian tulis, atau aktivasi pada Production/
  Preview yang memakai database Production. Environment Vercel tidak diubah.
- Release berikutnya memerlukan persetujuan pemilik. Urutan yang direncanakan: review → migrasi aditif terkontrol →
  deploy flag OFF → verifikasi → persetujuan aktivasi flag. Dokumen ini bukan persetujuan untuk menjalankan langkah tersebut.
- `vercel.json` menetapkan `git.deploymentEnabled["feat/formulir-plkb"]=false` khusus branch review ini, sesuai
  [Git Configuration Vercel](https://vercel.com/docs/project-configuration/git-configuration#git.deploymentenabled).
  Push/PR tidak memicu deployment otomatis. Aturan ini tidak mengubah environment Vercel atau aturan branch main.
  Jangan merge PR selama fase ini.

## Verifikasi

- `apps/plkb/tests/test_scoring.py`: audit silang setiap indikator/opsi/bobot ke workbook lokal, maksimum/minimum,
  batas kategori, jawaban parsial dan nilai tidak sah.
- `test_workflow.py`, `test_safety.py`: alur HTTP, field manual, relasi wilayah/kantor, flag, anti-IDOR, privasi,
  duplikasi, snapshot, stale edit, hasil/PDF, input dan pagination.
- `test_concurrency.py`: dua create/edit serempak pada PostgreSQL scratch.
- Full suite serial SQLite terisolasi: **1.657 tes, OK (skipped=23)**, 357,863 detik. Meliputi seluruh regresi existing.
- Tes PLKB SQLite pada snapshot final: **37 tes, OK (skipped=2)**; dua tes race hanya berjalan pada PostgreSQL.
- Coverage PLKB (branch coverage, tidak memasukkan tests/migrations): **93%**; scoring **100%**, PDF **99%**.
- PostgreSQL scratch lokal 17: **37 tes, seluruhnya lulus tanpa skip**, termasuk dua race dan audit migrasi aditif. Cluster dimatikan
  setelah pengujian. Audit membandingkan seluruh data dan kolom tabel existing sebelum/sesudah migrasi PLKB.
- Chromium UAT: **13 pemeriksaan PASS**, tanpa JavaScript error. Mencakup input manual, reset kantor, respons lambat
  yang tidak boleh mengembalikan kantor lama, fallback GET saat fetch gagal, simpan/buka draft, lengkap, PDF, private
  lintas browser, dashboard, flag OFF, serta routing RS/Pratama dan tombol Faskes Baru existing.
- Overflow horizontal diuji pada halaman create/form/hasil di lebar **320, 390, 768, 1440 px**, semuanya bersih.
- Django system check: **0 issues**. `makemigrations --check --dry-run`: **No changes detected** setelah
  `plkb.0001_initial` ditambahkan. Tidak ada perubahan migrasi existing.
- Setelah aturan no-deploy branch ditambahkan, **32 tes konfigurasi deployment existing** dijalankan dan lulus.
- [Screenshot desktop/mobile dan render PDF](screenshots/plkb/README.md) hanya memakai data sintetis lokal.
- Dependensi coverage/Playwright/render hanya dipasang ke tooling sementara di luar repo; `requirements.txt` aplikasi
  tidak berubah. Runtime PLKB memakai Django, reportlab, Pillow, dan static assets existing.

### Menjalankan ulang UAT lokal

Dengan venv project dan Playwright tersedia pada interpreter developer:

```powershell
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe scripts/plkb_uat.py --output "$env:TEMP"
```

Runner membuat direktori scratch unik, membersihkan variabel environment aplikasi, mematikan dotenv, mengikat
server hanya ke `127.0.0.1`, memigrasikan **SQLite scratch sintetis saja**, dan menghentikan server setelah selesai.
Screenshot/PDF/report tersedia di direktori yang dicetak. Jangan mengarahkannya ke Production/Preview.

### Kesiapan

**GO untuk review implementasi lokal.** Struktur, pilihan, bobot dan kategori mengikuti workbook tanpa konversi
jumlah instruktur yang dikarang. Mentor tetap perlu meninjau temuan C35:C36 (rentang tumpang tindih), yang tidak
dikoreksi diam-diam. Merge, migrasi Production, deploy dan aktivasi `PLKB_AKTIF` menunggu persetujuan release pemilik.
