# Dashboard Monitoring Nasional

Halaman **hanya-baca** untuk administrator: rekap seluruh pengajuan Kredensial PLKK (RS, Pratama, Faskes Baru, PLKB) dari semua kantor
cabang. Alamat: `/bpjstkoklokem/` (ubah lewat `MONITORING_URL_PREFIKS`). Tidak ada tautan ke halaman ini dari menu, halaman utama, atau
mana pun; tidak ada `robots.txt`/sitemap.

> **URL tersembunyi bukan pengaman.** Yang melindungi data adalah **login khusus + izin eksplisit** di bawah. Mengetahui alamatnya tidak
> memberi akses apa pun.

## Yang ditampilkan dan tidak

| Ditampilkan | Tidak pernah ditampilkan |
|---|---|
| Faskes unik, PLKB unik, total pengajuan, pengajuan ulang; rincian per jenis dan status | email, telepon, NPWP, nama pemilik/pimpinan, alamat |
| Per pengajuan: nama faskes, kode, wilayah, kantor cabang, jenis formulir, periode, nomor pengajuan, status, dibuat, terakhir disimpan, ID | isi/berkas dokumen, PDF, ekspor, jawaban formulir, skor |
| Filter wilayah, kantor cabang, jenis, periode, status; pencarian nama/kode/kantor; 50 baris per halaman | tautan ke halaman kredensial, unduhan, atau UUID PLKB penuh (hanya 8 karakter awal) |

Pencarian hanya menjangkau nama faskes, kode, dan nama kantor. Wilayah demo fiktif (`seed_demo`) tidak dihitung, sama seperti dashboard utama.

### Definisi angka

- **Total pengajuan** = jumlah baris (pengajuan ulang ikut dihitung). **Pengajuan ulang** = pengajuan bernomor > 1.
- **Faskes unik** = `COUNT(DISTINCT faskes)` pada RS/Pratama/Faskes Baru: satu faskes dengan 5 pengajuan dihitung 1.
- **PLKB unik** = `COUNT(DISTINCT kantor cabang + nama PLKB)`; PLKB bukan Faskes dan aturan duplikatnya sama dengan aturan pembuatan PLKB.
- Rincian per jenis saling lepas (**Faskes Baru** = faskes yang diketik pengguna karena tidak ada di master, apa pun formulirnya); jumlah
  pengajuan per jenis = total pengajuan. Angka unik per jenis **tidak** dijumlahkan menjadi angka unik keseluruhan.
- **Status** dibaca dari field aktual: `Kredensial.status`; untuk PLKB dihitung sama dengan `KredensialPLKB.status` (selesai → Siap export,
  sudah disimpan → Sedang diisi, selain itu Draft).
- **Terakhir disimpan** = perubahan terbaru pada baris pengajuan *atau* bagian isiannya (identitas, legalitas, SDM, sarpras, aspek lainnya,
  formulir Pratama). Tidak membaca isi isiannya.

## Monitoring bertingkat: Nasional → Kanwil → Kantor Cabang

Navigasi hanya-baca di dalam dashboard yang sama (izin `monitoring.akses_monitoring`, login dan sesi yang sama; tanpa API JSON):

| Tingkat | URL (di bawah awalan) | Isi |
|---|---|---|
| Nasional | `/` bagian **Pengajuan per Kanwil** | Semua Kanwil (termasuk yang belum punya pengajuan): total pengajuan, faskes & PLKB unik, pengajuan ulang, jumlah per status (Draft, Sedang diisi, Siap export PDF, Menunggu PDF bertanda tangan, Selesai), draft dihapus. Urutan bawaan terbanyak dulu; `?urut=nama` untuk abjad. Mengikuti filter dashboard. |
| Kanwil | `kanwil/<id>/` | Kartu ringkasan Kanwil + tabel semua Kantor Cabang Kanwil itu (kolom sama) + baris **Belum terpetakan ke Kantor Cabang** bila ada. Filter Cari/Jenis/Periode/Status. |
| Kantor Cabang | `kanwil/<id>/cabang/<id>/` atau `kanwil/<id>/belum-terpetakan/` | Ringkasan + daftar pengajuan (nama faskes, kode, jenis/formulir, periode, nomor pengajuan, status, dibuat, terakhir disimpan, ID), satu baris per pengajuan, pencarian + filter, 50 baris per halaman (server-side). |

Breadcrumb `Monitoring Nasional › Kanwil › Kantor Cabang` dan tombol **Kembali ke Nasional** / **Kembali ke Kanwil** membawa filter
Cari/Jenis/Periode/Status yang valid. ID Kanwil/cabang yang tidak ada, wilayah demo, cabang milik Kanwil lain, atau ID di luar batas
integer menjawab 404 tanpa data. Halaman rincian tidak memiliki aksi tulis (Hapus Draft tetap hanya di daftar dashboard nasional).

**Pemetaan** (tanpa tabel/kolom/migrasi baru, data historis tidak diubah):
- Kanwil = master `Wilayah`. RS/Pratama/Faskes Baru: Kanwil = `faskes.wilayah`, Kantor Cabang = `faskes.kantor` (relasi master saat ini,
  sama dengan filter Wilayah/Kantor cabang dashboard). PLKB: `wilayah` dan `kantor` yang dipilih saat pengajuan.
- **Belum terpetakan ke Kantor Cabang** = faskes lama tanpa Kantor Cabang di master terbaru, atau Kantor Cabang yang berada di Kanwil lain
  daripada Kanwil faskes/PLKB-nya. Tetap dihitung pada total Kanwil-nya (tidak hilang dan tidak masuk cabang Kanwil lain).
- Kanwil adalah foreign key wajib, sehingga pengajuan tanpa Kanwil tidak mungkin ada; selisih "jumlah seluruh Kanwil − total nasional"
  tetap dihitung dan ditampilkan (peringatan kuning bila ≠ 0).

**Aturan hitung** sama dengan statistik nasional di atas: pengajuan ulang = pengajuan baru (ikut total), faskes unik dan PLKB unik tidak
bertambah karena pengajuan ulang, draft yang di-soft-delete tidak dihitung pada angka aktif tetapi tampil di kolom **Draft dihapus**.
"Faskes & PLKB unik" = faskes unik + PLKB unik. Setiap halaman menampilkan baris **Rekonsiliasi**: jumlah Kanwil = total nasional;
jumlah cabang + belum terpetakan = total Kanwil (total Kanwil/cabang di kartu dihitung TERPISAH lewat `queries.statistik`).

**Kinerja:** angka per Kanwil/cabang berasal dari empat query `GROUP BY (Kanwil, Kantor Cabang)` (aktif/dihapus × Kredensial/PLKB) yang
memakai indeks foreign key yang sudah ada; jumlah query tidak bergantung pada banyaknya Kanwil/cabang/pengajuan (diuji). Daftar cabang
memakai pagination database 50 baris. Tidak ada indeks atau migrasi baru.

## Desain autentikasi

- Akun Django biasa, **terpisah** dari cookie `plkk_pemilik` dan dari login Google (`AUTH_WAJIB`); tidak mengubah kantor cabang: mereka tetap
  tanpa login.
- Hanya akun **aktif** dengan izin `monitoring.akses_monitoring` yang diberikan **secara eksplisit** (langsung atau lewat grup).
  **Superuser tanpa pemberian eksplisit pun ditolak.** Izin dicek pada setiap request: akun yang dinonaktifkan atau dicabut izinnya
  kehilangan akses seketika, dan mengganti sandi mengakhiri semua sesi lama.
- Satu pesan untuk semua kegagalan masuk ("Username atau password salah."): tidak membedakan akun tidak ada, sandi salah, atau tanpa izin.
- Sesi Django: cookie `HttpOnly`, `Secure` (di luar DEBUG), `SameSite=Lax`, **berakhir saat browser ditutup**, setelah **30 menit** tanpa
  aktivitas (`MONITORING_IDLE_MENIT`), dan paling lama **8 jam** sejak masuk (`MONITORING_SESI_MAKS_JAM`). Kunci sesi diputar saat masuk.
- Keluar: `POST` + CSRF; sesi dihapus di server (cookie lama yang disalin tidak berlaku lagi).
- Formulir masuk: CSRF, tanpa parameter `next` (tidak ada pengalihan terbuka), sandi tidak pernah di URL, di-render ulang, atau di
  laporan galat (`sensitive_post_parameters`); tidak memakai `localStorage`.
- **Pembatas percobaan:** maksimal 5 kali gagal per klien per 15 menit (tabel `monitoring_percobaanloginmonitoring`, lintas instance);
  setelah itu sandi benar pun ditolak (HTTP 429) sampai jendela berakhir. Yang disimpan hanya HMAC alamat klien + waktu, tanpa username/sandi.
  Bila tabelnya belum ada, masuk **gagal tertutup** (503). Alamat klien memakai `apps.kredensial.pin.kunci_klien`, sehingga aturan IP VPS
  (`DJANGO_IP_KLIEN_HEADER`/`X-Real-IP`) ikut berlaku otomatis.
- Semua respons: `Cache-Control: no-store`, `X-Robots-Tag: noindex, nofollow, noarchive`, `Vary: Cookie`.
- Log hanya memuat ID akun dan sidik klien, **tidak pernah** username atau sandi yang diketik.

## Menyiapkan akun (provisioning)

Tidak ada akun dan tidak ada sandi di kode atau Git. Akun dibuat **sekali, oleh pemilik**, dengan perintah:

```powershell
# Dari folder proyek, dengan DATABASE_URL (koneksi direct) tujuan terpasang di PROSES itu saja.
# Sandi acak 192-bit ditulis ke berkas BARU di luar folder proyek (perintah menolak path di dalam repo atau berkas yang sudah ada).
python manage.py siapkan_akun_monitoring --berkas-sandi C:\Rahasia\sandi-monitoring.txt
```

Akun dibuat dengan username `plkkmonitor` (ubah lewat `--username`), aktif, bukan staff, bukan superuser, hanya berizin monitoring. Sandi
disimpan **hanya sebagai hash PBKDF2 standar Django**; sandi tidak dicetak ke layar, log, atau riwayat shell.

Penyerahan sandi yang aman:

1. Simpan folder tujuan di drive terenkripsi yang hanya dapat dibaca akun Anda (di Windows izin `0600` tidak berlaku; di Linux berkas dibuat `0600`).
2. Buka berkas, salin sandi **langsung ke pengelola sandi**, lalu **hapus berkas**. Jangan mengirim sandi lewat chat/email/tangkapan layar.
3. **Sandi tidak dapat dipulihkan** dari database (hanya hash). Bila hilang, buat yang baru dengan `--reset-sandi`.

| Perintah | Fungsi |
|---|---|
| `--cek` | Status akun (aktif, izin) tanpa mengubah apa pun dan tanpa menampilkan sandi/hash |
| `--reset-sandi --berkas-sandi PATH` | Ganti sandi akun yang sudah ada, aktifkan kembali, akhiri semua sesi lama |
| `--sandi-dari-env NAMA_VARIABEL` | Pakai sandi buatan sendiri dari variabel lingkungan (tidak dicetak). Minimal 16 karakter, lolos validator proyek, tidak memuat username atau kata tebakan umum (`password`, `sandi`, `admin`, `plkk`, `bpjs`, ...), minimal 3 jenis karakter kecuali frasa ≥ 24 karakter |
| `--nonaktifkan` | Tutup akses (sesi yang terbuka tidak berlaku lagi pada request berikutnya) |

Menjalankan perintah pada akun yang sudah ada **tidak mengubah sandi** tanpa `--reset-sandi`. Akun staff/superuser tidak pernah dipakai ulang.

## Rilis ke Production (belum dilakukan)

- **Migrasi `monitoring.0001_initial`**: aditif (satu tabel kecil `monitoring_percobaanloginmonitoring` + indeks; model izin tidak memiliki
  tabel). `migrate` juga menambah baris `auth_permission`/`django_content_type` untuk izin baru. Tidak mengubah/menghapus data lama.
  Jalankan **sebelum** kode dirilis (prosedur sama dengan `plkb.0002`: titik pemulihan Neon + backup, `migrate --plan` hanya berisi
  `monitoring.0001`, koneksi direct). Kode lama tetap kompatibel dengan skema baru.
- Tanpa migrasi, halaman masuk menjawab 503 dan tidak ada yang bisa masuk (gagal tertutup); halaman publik tidak terpengaruh.
- Buat akun **setelah** migrasi dan deploy, dengan perintah di atas.
- Rollback: kembalikan kode (Instant Rollback); jangan membalik migrasi (tabelnya tidak berbahaya). Menonaktifkan akses cepat: `--nonaktifkan`.
- Variabel opsional: `MONITORING_URL_PREFIKS` (default `bpjstkoklokem`; satu segmen, huruf/angka/`-`/`_`), `MONITORING_IDLE_MENIT`, `MONITORING_SESI_MAKS_JAM`.

## Hapus Draft (soft delete) dan Pulihkan

Untuk membersihkan draft ganda/salah dari daftar nasional **tanpa memusnahkan data**.

- **Siapa:** hanya akun monitoring yang juga diberi izin eksplisit `monitoring.kelola_draft`, langsung atau lewat grup. Superuser
  tidak otomatis mendapatkannya. Akun lain (termasuk akun monitoring tanpa izin itu) tidak melihat kolom Aksi, dan URL aksi menjawab 403.
- **Apa:** hanya pengajuan berstatus **Draft** (RS, Pratama, Faskes Baru, PLKB, termasuk pengajuan ulang). Status diperiksa ulang
  di server setelah baris pengajuan dikunci (`SELECT … FOR UPDATE`). Klik ganda/dua admin bersamaan menghasilkan satu penghapusan.
- **Cara:** Daftar pengajuan → tombol **Hapus Draft** → halaman konfirmasi (nama, jenis, periode, nomor pengajuan, ID, status,
  wilayah/kantor) → centang konfirmasi, isi alasan bila perlu → **Hapus Draft** (POST + CSRF). GET hanya menampilkan konfirmasi.
- **Efek:** baris penanda di tabel `monitoring_draftdihapus`. Pengajuan, isian, lampiran (file di Blob), skor, status, nomor
  pengajuan, dan kepemilikan browser **tidak diubah**. Pengajuan lain dari faskes yang sama tidak tersentuh, dan nomor berikutnya
  tetap melanjutkan.
  - Draft hilang dari daftar dan statistik aktif monitoring, serta dari dashboard cabang.
  - Kartu **Draft dihapus** dan baris "Total tercatat = aktif + draft dihapus" menjaga angka historis tetap dapat direkonsiliasi.
  - Semua route `kredensial/<pk>/…` dan `plkb/<uuid>/…` (lihat, ubah, unggah, unduh, PDF, hapus permanen) menjawab **410 "Draft ini
    sudah dihapus"** untuk browser pemiliknya. Browser lain tetap 404, seperti sebelumnya.
- **Pulihkan:** tab **Draft Dihapus** → **Pulihkan** → konfirmasi. Penanda dihapus dan draft kembali persis seperti saat dihapus.
- **Audit:** setiap hapus/pulihkan dicatat di `monitoring_logdraftmonitoring` (waktu, aksi, ID, jenis, nama, kode, periode, nomor,
  status, akun, HMAC klien, alasan). Log tanpa foreign key ke pengajuan, sehingga tetap ada walau pengajuannya kelak dihapus permanen.
- **Batas yang diketahui:**
  - Permintaan simpan dari cabang yang SUDAH berjalan pada detik yang sama dengan Hapus Draft masih dapat selesai. Untuk PLKB
    hal ini dicegah karena simpan mengunci baris lalu memeriksa ulang. Isian yang sempat tersimpan tidak hilang dan ikut kembali
    saat dipulihkan.
  - UUID PLKB lengkap muncul di tautan aksi, hanya untuk akun berizin kelola.

Memberi/mencabut izin (tidak mengubah sandi, status aktif, atau izin lain; menolak akun staff/superuser/nonaktif/tanpa izin akses):

```powershell
python manage.py izin_kelola_draft_monitoring --cek     # status plkkmonitor
python manage.py izin_kelola_draft_monitoring --beri
python manage.py izin_kelola_draft_monitoring --cabut
```

Rilis:
1. Migrasi `monitoring.0002_draft_dihapus` lebih dulu. Migrasi ini aditif: dua tabel baru + indeks, tanpa ALTER pada tabel lama;
   `migrate` menambah satu baris izin. Ikuti prosedur `monitoring.0001`: backup segar + uji pulih, `migrate --plan` hanya berisi
   0002, koneksi direct.
2. Rilis kode. Kode lama tetap kompatibel dengan skema baru. Kode baru TANPA migrasi akan galat di dashboard dan rute pengajuan,
   jadi urutan ini wajib.
3. Beri izin: `izin_kelola_draft_monitoring --beri`.

Rollback: cabut izin (`--cabut`), atau kembalikan kode (Instant Rollback). Jangan membalik migrasi. Catatan: setelah rollback kode,
draft yang masih ditandai dihapus akan tampil dan dapat disunting lagi oleh kode lama.

## Batasan yang diketahui

- **Satu akun bersama**: jejak "siapa yang melihat" tidak dapat dibedakan per orang, dan tidak ada 2FA. Untuk jangka panjang: akun per orang
  (atau login Google domain BPJS dengan daftar izin) + 2FA. Tidak dikerjakan di sini agar tidak mengubah autentikasi besar-besaran.
- Dashboard menampilkan nama faskes dan kantor cabang (data organisasi, bukan data pribadi). Jangan menambah kolom/ekspor yang memuat data
  pribadi tanpa mekanisme otorisasi tambahan.
- Tidak ada API JSON: satu-satunya endpoint data adalah halaman dashboard (lebih sedikit permukaan serangan).

## Pengujian

```powershell
python manage.py test apps.monitoring    # keamanan, dashboard, provisioning akun, hapus draft (izin, CSRF, semua jenis, statistik, audit, cabang, Blob sintetis, balapan PostgreSQL), rekap Kanwil/cabang (test_kanwil)
```

`test_keamanan.py` menelusuri **setiap** pola URL di bawah awalan monitoring: view baru yang lupa dilindungi akan menggagalkan test.

### Hasil validasi lokal Monitoring Kanwil (20 November 2026)

- Monitoring SQLite: 167 tes, lulus (3 dilewati); termasuk keamanan dan Hapus Draft.
- Monitoring PostgreSQL 18.7 scratch di localhost: 167 tes, lulus (1 dilewati).
- Regresi penuh SQLite: 1.977 tes, lulus (43 dilewati). Tes pengajuan ulang terpisah: 21 tes, lulus (2 dilewati).
- Edge headless dengan database sintetis lokal: 33/33 pemeriksaan lulus, termasuk navigasi desktop/HP, filter, pagination, dan konsol.
- `manage.py check`, `makemigrations --check --dry-run`, dan `git diff --check`: lulus.
- Tes kinerja memeriksa jumlah query tetap ketika Kanwil, cabang, dan pengajuan bertambah (tanpa N+1).
