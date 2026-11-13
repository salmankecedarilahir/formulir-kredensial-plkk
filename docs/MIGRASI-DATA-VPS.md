# Migrasi data Production ke VPS (Neon -> PostgreSQL VPS, Vercel Blob -> filesystem)

Status: **rancangan + alat yang sudah diuji dengan data sintetis.** Belum ada data Production yang dibaca atau dipindah. Setiap langkah yang
menyentuh Neon atau Vercel Blob Production memerlukan persetujuan terpisah dari pemilik dan mentor. Prasyarat: VPS privat sudah lulus
checklist di [DEPLOY-VPS.md](DEPLOY-VPS.md) bagian 10.

## 1. Prinsip

- **Sumber tetap utuh.** Neon dan Blob hanya DIBACA (`pg_dump`, list/head/get). Tidak ada tulis, hapus, atau migrasi skema di sana.
  Vercel Production tetap paused.
- **Tujuan selalu baru.** Restore ke database baru, salin ke folder baru. Tidak ada yang ditimpa (`restore-postgres.sh` dan
  `salin_blob_ke_filesystem` menolaknya).
- **Integritas dibuktikan, bukan diasumsikan.** Jumlah baris per tabel dan SHA-256 setiap berkas dibandingkan dengan nilai yang dicatat
  database (`Dokumen.sha256`/`ukuran_byte`, `ExportPDF.sha256`, `PDFBertandaTangan.sha256`).
- **Rahasia tidak ditulis.** Password Neon lewat `PGPASSFILE` (0600) atau prompt, token Blob hanya di environment shell sementara;
  keduanya tidak masuk berkas env server, riwayat Git, log, atau chat.

## 2. Urutan migrasi (jendela pemeliharaan)

1. **Bekukan penulisan**: Production sudah paused. Catat waktu mulai.
2. **Titik pemulihan Neon** (oleh pemilik di konsol Neon): buat branch/snapshot `pra-vps-<tanggal>` sebelum `pg_dump`.
3. **Dump Neon (baca-saja)** dari laptop/VPS, dengan klien `pg_dump` versi yang sama atau lebih baru dari server Neon, memakai
   **koneksi langsung (bukan pooler)**:
   `pg_dump --format=custom --no-owner --no-privileges --dbname="<URL-langsung-tanpa-password>" --file=neon-<stempel>.dump`
   (password dari `PGPASSFILE`). Lalu `sha256sum neon-<stempel>.dump > neon-<stempel>.dump.sha256` dan jumlah baris sumber:
   `psql -X -A -t -F '|' --dbname=... -f deploy/vps/sql/jumlah-baris.sql > neon-<stempel>.dump.baris.txt`.
4. **Restore ke database baru di VPS**: `deploy/vps/scripts/restore-postgres.sh neon-<stempel>.dump plkk_kredensial_migrasi`.
   Skrip memverifikasi SHA-256, menolak database yang sudah ada, restore dalam satu transaksi, lalu membandingkan jumlah baris.
   **Harus SAMA** dengan `.baris.txt`; selisih apa pun = berhenti dan selidiki.
5. **Skema**: `manage.py showmigrations` pada database hasil restore. Semua migrasi kode yang disetujui harus sudah `[X]`. Bila ada yang
   belum, itu temuan dan dibahas dulu (jangan langsung `migrate` pada data Production tanpa persetujuan).
6. **Dokumen Blob, dry-run** (token di shell sementara saja; `DB_NAME` = database hasil restore):
   `manage.py salin_blob_ke_filesystem --tujuan /var/lib/plkk/storage --dry-run --izinkan-baca-blob`.
   Ini hanya list + head, tanpa mengunduh isi. Hasilnya total ukuran (perencanaan disk), rujukan database yang tidak ada di Blob, dan
   berkas Blob tanpa rujukan.
7. **Salin + verifikasi**:
   `manage.py salin_blob_ke_filesystem --tujuan /var/lib/plkk/storage --manifest /var/backups/plkk/blob-manifest-<stempel>.jsonl --izinkan-baca-blob`.
   Per berkas: unduh, cocokkan ukuran dengan daftar Blob, cocokkan SHA-256 dan ukuran dengan database, tulis ke berkas sementara, baca
   ulang dari disk, lalu pasang tanpa menimpa (`os.link` atau `O_CREAT|O_EXCL`). Exit bukan 0 = migrasi **belum lengkap**.
   Aman diulang: berkas yang sudah benar dilewati (`sudah_ada_sama`), berkas berbeda tidak disentuh (`konflik_berkas_berbeda`).
8. **Verifikasi ulang tanpa Blob**: `manage.py salin_blob_ke_filesystem --mode verifikasi --tujuan /var/lib/plkk/storage --manifest <manifest>`.
9. **Kepemilikan browser**: `manage.py laporan_pemilik_browser` (hanya angka) untuk mengukur dampak cookie (bagian 4).
10. **Saklar fitur** disamakan dengan Production lama; `AUTH_WAJIB` tidak diubah tanpa keputusan pemilik.
11. **Ganti nama** `plkk_kredensial_migrasi` menjadi `plkk_kredensial` (atau arahkan `DB_NAME`), `systemctl restart plkk`, uji smoke
    dengan data asli secara baca-saja (buka beberapa kredensial, unduh dokumen, bandingkan dengan Production lama).
12. **Backup pertama** di VPS (database + dokumen) dan salinan di luar server.

### Status setiap berkas di manifest

| Status | Arti | Tindakan |
|---|---|---|
| `disalin` | baru disalin dan terverifikasi | - |
| `sudah_ada_sama` | sudah ada, SHA-256 sama | - |
| `diperiksa_dry_run` | hanya diperiksa (dry-run) | - |
| `konflik_berkas_berbeda` | tujuan sudah berisi berkas lain | selidiki manual; tidak pernah ditimpa |
| `tidak_ada_di_blob` | dirujuk database, tidak ada di Blob | selidiki (dokumen hilang di sumber) |
| `ukuran_blob_tidak_cocok` | ukuran unduhan beda dari daftar Blob | ulangi; bila tetap, selidiki |
| `tidak_cocok_database` | SHA-256/ukuran beda dari database | tidak dipasang; selidiki |
| `nama_tidak_aman` | jalur berbahaya (`..`, absolut, karakter aneh) | tidak diunduh |
| `gagal_baca_blob` / `gagal_tulis` | galat jaringan/disk (hanya nama kelas galat dicatat) | ulangi |
| `hilang_di_tujuan` / `berbeda_dengan_manifest_atau_database` | (mode verifikasi) | salin ulang / selidiki |
| `tidak_dikenal_di_tujuan` | berkas di folder tanpa rujukan/manifest | peringatan saja |

Manifest (JSON Lines, 0600) hanya berisi jalur logis (`legalitas/<uuid>.pdf` dan sejenisnya), ukuran, SHA-256, dan status. Tidak ada nama
file asli pengguna, token, URL berotorisasi, maupun isi dokumen.

## 3. Pengujian integritas yang wajib lulus

- [ ] SHA-256 dump Neon cocok sebelum restore (skrip menolak bila tidak).
- [ ] Jumlah baris per tabel: sumber = hasil restore (eksak, aplikasi berhenti).
- [ ] `salin_blob_ke_filesystem` exit 0; tidak ada status masalah; jumlah `disalin + sudah_ada_sama` = jumlah rujukan database unik.
- [ ] Mode verifikasi exit 0 setelah salin, dan lagi setelah restart server.
- [ ] Uji acak manual: 10 dokumen dibuka dari VPS dan dibandingkan dengan Production lama (isi sama).
- [ ] Nilai/skoring historis tidak dihitung ulang: `ExportPDF` menyimpan nilai final saat export dan hanya disalin apa adanya.

## 4. Risiko cookie `plkk_pemilik` saat hostname berubah

**Fakta dari kode** (`apps/kredensial/pemilik.py`):

- Saat saklar `KREDENSIAL_PER_BROWSER_AKTIF` hidup (dan `AUTH_WAJIB=False`), kepemilikan = token acak di cookie `plkk_pemilik`.
  Server hanya menyimpan SHA-256-nya di `Kredensial.pemilik_browser`.
- Cookie **host-only** (tanpa atribut `Domain`), `HttpOnly`, `SameSite=Lax`, `Secure`, berlaku 180 hari sejak draft terakhir dibuat.
- Kredensial yang bukan milik browser ini menjawab **404** pada semua route `kredensial/<pk>/...`; kredensial tanpa pemilik tidak dapat
  dibuka siapa pun selama saklar hidup.

**Akibat pindah hostname:** peramban tidak mengirim cookie host lama ke host baru. Semua kredensial yang terikat cookie menjadi
**tidak dapat dibuka siapa pun lewat web**. Datanya tetap utuh, dan ini **tidak membuka akses** ke kredensial orang lain (gagal tertutup).
Jumlah terdampak diukur dengan `manage.py laporan_pemilik_browser`.

| Skenario | Dampak | Tindakan |
|---|---|---|
| A. Hostname **sama persis** dipakai lagi (domain kustom milik pemilik, DNS dialihkan ke VPS, HTTPS valid) | cookie tetap terkirim; tidak ada dampak | tidak perlu transisi |
| B. Hostname lama `*.vercel.app` (tidak dapat dipindah) atau hostname baru | semua kredensial terikat cookie tidak dapat dibuka lewat web | putuskan salah satu opsi di bawah |
| Uji privat lewat `localhost:8443` | cookie uji terikat `localhost`; tidak terbawa ke hostname final | data uji harus fiktif dan dibuang, bukan dipromosikan |

**Opsi untuk skenario B (keputusan pemilik):**

1. **Terima** (direkomendasikan bila data Production masih demo/uji): kredensial lama tetap tersimpan sebagai arsip di database, dan
   pengguna membuat draft baru.
2. **Login** (`AUTH_WAJIB=True`, Google domain BPJS TK): model per browser **tidak berlaku lagi**, dan pengguna yang login melihat semua
   kredensial (perilaku lama mode login). Ini **memperluas** visibilitas dibanding mode per browser, sehingga harus diputuskan secara sadar.
   Juga perlu redirect URI baru di Google Cloud untuk hostname baru.
3. **Pemulihan per kasus oleh operator** (tidak dibangun): hanya dengan verifikasi identitas di luar aplikasi, token sekali pakai
   berumur pendek per satu kredensial, tercatat di audit, tidak dapat dipicu dari web. Sengaja **tidak diimplementasikan** karena
   setara mekanisme pengalihan kepemilikan. Butuh desain dan persetujuan terpisah bila memang diperlukan.

**Larangan desain:** jangan menambah atribut `Domain` ke cookie, karena cookie akan ikut terkirim ke subdomain lain, termasuk aplikasi lain
di VPS yang sama. Jangan menaruh PLKK di jalur (`/plkk`) pada hostname yang dipakai aplikasi lain, karena cookie host-only tetap terkirim
ke aplikasi itu. Gunakan **subdomain khusus** PLKK.

## 5. Rollback (database DAN dokumen, bukan hanya DNS)

| Kondisi | Rollback |
|---|---|
| Sebelum cutover (gagal di langkah 3-9) | hentikan; database `plkk_kredensial_migrasi` dan folder dokumen baru dibiarkan untuk diselidiki (tidak dihapus). Neon + Blob tidak pernah berubah, jadi Production lama tetap sumber kebenaran |
| Setelah cutover, belum ada data baru di VPS | `systemctl stop plkk`; kembali ke Vercel (resume oleh pemilik/mentor) dengan Neon + Blob yang utuh. Data VPS disimpan sebagai arsip |
| Setelah cutover, ADA data baru di VPS | hentikan VPS; ekspor baris dan berkas baru (`created_at` > waktu cutover; berkas lewat manifest/verifikasi) secara manual dan terkontrol ke sumber lama, hanya dengan persetujuan. Karena berisiko, persingkat masa pengamatan dan batasi operator di awal |
| Kerusakan data di VPS | restore backup terakhir ke database BARU + ekstrak arsip dokumen ke folder BARU (DEPLOY-VPS.md bagian 8), verifikasi, lalu tukar nama |

Neon (dengan branch `pra-vps-<tanggal>`), Blob, dan project Vercel **dipertahankan** minimal 2 minggu setelah VPS stabil. Penghapusan
apa pun di sana adalah keputusan terpisah.

## 6. Checklist sebelum migrasi data nyata

- [ ] Checklist uji privat DEPLOY-VPS.md bagian 10 lulus di VPS sebenarnya.
- [ ] Persetujuan tertulis pemilik + mentor untuk membaca Neon dan Blob Production, dengan jendela waktu.
- [ ] Hostname final diputuskan (skenario A atau B) dan dampak cookie diterima.
- [ ] Keputusan `AUTH_WAJIB` dan nilai semua saklar fitur Production tercatat.
- [ ] Branch/snapshot Neon `pra-vps-<tanggal>` dibuat dan terverifikasi.
- [ ] Disk VPS cukup: hasil dry-run Blob x 3 (data + backup + ruang kerja).
- [ ] Backup VPS (database + dokumen) dan salinan di luar server sudah diuji restore.
- [ ] Rencana rollback dibaca dan disetujui; nomor kontak dan waktu keputusan go/no-go jelas.
