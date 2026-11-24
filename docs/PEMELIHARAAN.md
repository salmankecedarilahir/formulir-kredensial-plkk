# Mode pemeliharaan (PLKK_MAINTENANCE_MODE)

Saklar sementara untuk persiapan migrasi layanan. Website tetap online di Vercel; pengguna biasa melihat halaman
"Akses Sementara Dibatasi", sedangkan hanya akun `plkkmonitor` (Administrator Kredensialing PLKK) yang dapat memakai
aplikasi Kredensialing PLKK **dan** Monitoring Nasional dengan satu akun dan satu sesi.

Default `PLKK_MAINTENANCE_MODE=False`. Saklar dibaca saat proses Django dimulai, jadi perubahan nilai di Vercel baru
berlaku setelah deployment baru (redeploy).

## Perilaku saat True

Diputuskan di server pada setiap request oleh `apps.core.pemeliharaan.PemeliharaanMiddleware` (setelah
`SessionMiddleware`, `CsrfViewMiddleware` dan `AuthenticationMiddleware`). Tidak bergantung pada JavaScript.

| Request | Hasil |
| --- | --- |
| File statis (`/static/...`), health check `/sehat/` | Normal |
| `/pemeliharaan/`, `/pemeliharaan/masuk/`, `/pemeliharaan/keluar/`, `/pemeliharaan/ganti-akun/` | Halaman/aksi pemeliharaan (POST wajib CSRF) |
| `/<prefiks-monitoring>/masuk/` dan `/<prefiks-monitoring>/keluar/` | Normal (login/logout Monitoring) |
| Halaman utama dan alur Kredensialing PLKK (rute pada daftar di bawah), semua metode, oleh akun allowlist | Normal seperti sebelum pemeliharaan: buka, buat, isi, simpan/autosave, unggah lampiran, Export PDF individual (RS, Pratama, Faskes Baru, PLKB). CSRF, kepemilikan per browser (`plkk_pemilik`) dan seluruh pemeriksaan view tetap berlaku |
| Rute Monitoring lain, metode GET/HEAD/OPTIONS, oleh akun allowlist | Normal, tetap melewati pemeriksaan izin view Monitoring |
| POST `ekspor/mulai/` dan `ekspor/lapor/` oleh akun allowlist | Normal (hanya menulis audit/inventaris ekspor; tetap butuh izin ekspor + flag ekspor) |
| POST Monitoring lain (Hapus Draft / Pulihkan) | 503 — tidak ada data diubah selama pemeliharaan |
| Semua request lain (anonim, cookie cabang/faskes, akun lain, superuser, sesi lama, autosave, upload, submit, unduhan dokumen, API, PUT/PATCH/DELETE) | 503 + halaman pemeliharaan (JSON `{"galat": "PEMELIHARAAN"}` untuk klien JSON), view tidak dijalankan |
| Path tidak kanonik (`..`, `.`, `//`, backslash, karakter ter-encode `%`) atau path lain di bawah `/pemeliharaan/` | 503 (tidak ada bypass lewat penulisan URL; Vercel meneruskan PATH_INFO tanpa decode, jadi `%` ditolak seluruhnya) |

Akun allowlist = sesi Django yang login, akun aktif, username **persis** `plkkmonitor` (konstanta
`PLKK_MAINTENANCE_AKUN`, tidak dapat diubah lewat env; huruf besar/kecil dan karakter mirip ditolak), dan izin eksplisit
`monitoring.akses_monitoring`. Superuser tidak mendapat pengecualian. Tidak ada akun/izin yang dibuat atau diubah oleh fitur ini:
plkkmonitor **bukan** superuser/staff, tidak mendapat izin Django baru, dan Django Admin tetap tidak dipasang (`/admin/` 503).

### Akses Kredensialing PLKK untuk plkkmonitor (24 November 2026)

Setelah masuk di `/pemeliharaan/masuk/`, plkkmonitor diarahkan ke halaman utama Kredensialing PLKK (`/`); Monitoring Nasional
dibuka dengan sesi yang sama (tombol di navigasi aplikasi dan di halaman pemeliharaan). Aplikasi utama memang tanpa login
(`AUTH_WAJIB` mati), jadi tidak ada izin Django tambahan yang perlu diberikan: yang berubah hanya middleware.

- **Default-deny, berbasis nama rute** (`NAMESPACE_APLIKASI`, `RUTE_APLIKASI_TUNGGAL`, `RUTE_APLIKASI_DITOLAK` di
  `apps/core/pemeliharaan.py`): dibuka hanya namespace `kredensial`, `pratama`, `documents`, `sdm`, `sarpras`,
  `aspek_lainnya`, `export_pdf`, `plkb` (kecuali `kredensial:hapus`) serta `faskes:api_kantor` / `faskes:api_faskes`.
  Namespace atau rute baru otomatis ditolak sampai ditambahkan; `test_rute_aplikasi_sesuai_daftar_emas` menjaga daftar ini.
- **Tetap tertutup** walau plkkmonitor: hapus pengajuan (`kredensial:hapus`), pengelolaan klasifikasi faskes, `/akun/` (login
  Google), `/admin/`, rute tak dikenal, Hapus Draft / Pulihkan di Monitoring, dan semua pengguna lain (anonim, cookie cabang/faskes,
  akun Monitoring lain, superuser, username mirip, akun tanpa izin eksplisit/nonaktif, sesi lama).
- **Kepemilikan per browser** (`plkk_pemilik`) tidak berubah: pengajuan yang dibuat plkkmonitor milik browser itu; aktor audit =
  `plkkmonitor` (bukan `system-demo`). Pengajuan tersebut tercatat di sistem Production dan tampil di Monitoring.
- **Sesi (tanpa akses bila kedaluwarsa)**: batas diam (`MONITORING_IDLE_MENIT`, 30) dan batas mutlak (`MONITORING_SESI_MAKS_JAM`, 8)
  Monitoring berlaku juga di aplikasi. Sesi yang melewati batas, tanpa penanda waktu, atau yang sudah hilang di server **tidak
  memberi akses apa pun**: pengguna di-logout dan view tidak dijalankan (503 "Sesi administrator berakhir"; klien JSON menerima
  `{"galat": "PEMELIHARAAN", "sesi": "BERAKHIR"}`). Aktivitas di aplikasi menyegarkan jam diam (maks. 1 penulisan sesi/menit).
- **Menjaga sesi selama aktif**: `static/js/pemeliharaan_sesi.js` (hanya dimuat untuk sesi administrator) memanggil
  `POST /pemeliharaan/ping/` (ber-CSRF; 200 bila sesi sah, 401 bila tidak) tiap sepertiga batas diam (15-300 detik) **hanya bila
  ada aktivitas** (ketik/klik/gulir). Tab yang dibiarkan tanpa aktivitas tidak menjaga sesi, jadi tetap berakhir.
- **Isian tidak hilang saat login ulang**: salinan isian formulir (tanpa berkas, token CSRF, dan nomor revisi) disimpan di
  `sessionStorage` tab ini saat form dikirim dan saat sesi terdeteksi berakhir (ping 401 atau simpan otomatis gagal). Bila server
  menjawab 503 pada halaman aplikasi, halaman pemeliharaan menandai salinan itu "pulih"; setelah masuk ulang pengguna kembali ke
  halaman asal (`?next=`, hanya rute aplikasi pada daftar di atas; untuk POST dipakai path Referer sehaluan) dan isian dipulihkan
  dengan banner "dipulihkan dari browser ini". Salinan tidak ditandai "pulih" dibuang saat halaman dibuka. Batasan: berkas yang
  belum diunggah harus dipilih ulang; data hanya ada di tab/browser itu dan hilang saat tab ditutup; tidak dikirim ke server.
- Tombol Keluar di aplikasi memakai `/pemeliharaan/keluar/` (bukan `/akun/keluar/`).

Respons pemeliharaan: status 503, `Retry-After: 3600`, `Cache-Control: no-store, private`, `Vary: Cookie`,
`X-Robots-Tag: noindex`. Halaman hanya menampilkan username akun yang login (di-escape), tidak pernah token/sesi.
Tombol "Masuk" mengarah ke `/pemeliharaan/masuk/` sehingga awalan URL Monitoring tidak terungkap kepada pengunjung.
Halaman masuk pemeliharaan memakai form, pembatas percobaan (5 per 15 menit per klien) dan sesi yang sama dengan login
Monitoring; hanya akun allowlist yang dapat masuk di sana.

Saat False: middleware tidak melakukan apa pun dan semua rute `/pemeliharaan/` menjawab 404. `/sehat/` selalu ada
(JSON `{"status": "ok"}`, tanpa query database).

## Aktivasi di Production (hanya setelah backup + ekspor nasional terverifikasi)

1. Pastikan deployment Production memuat kode ini dengan saklar OFF dan sehat; `plkkmonitor` dapat login dan membuka
   Monitoring Nasional.
2. Pastikan backup PostgreSQL + Blob dan arsip ZIP nasional sudah diverifikasi, dan tidak ada pengisian yang masih harus diterima.
3. Tambahkan env `PLKK_MAINTENANCE_MODE=True` (target production, `--no-sensitive`) di proyek `formulir-kredensial-demo`.
4. Redeploy Production dari commit yang sama (CLI dari worktree bersih; lihat catatan Ignored Build Step di bawah).
5. Verifikasi: anonim/cabang melihat halaman pemeliharaan (503), POST ditolak, `plkkmonitor` membuka halaman utama
   Kredensialing PLKK **dan** Monitoring Nasional, deployment READY. Jika `plkkmonitor` gagal mengakses salah satunya: langsung
   jalankan rollback.

## Rollback / mematikan

- Tercepat: *Instant Rollback* ke deployment Production sebelum saklar dinyalakan (env saat build ikut deployment itu).
- Permanen: ubah env `PLKK_MAINTENANCE_MODE=False` (atau hapus env), lalu redeploy. Aplikasi kembali normal; sesi yang
  masih berlaku tetap dapat dipakai.
- Jangan menghapus pengguna atau mengubah izin sebagai cara pemeliharaan.

## Catatan Ignored Build Step (Vercel)

Proyek `formulir-kredensial-demo` memakai Ignored Build Step `[ "$VERCEL_ENV" != "production" ]` untuk menghentikan
build Preview. Pada 22 November 2026 deployment Production dari merge Git (`20924be`) ikut dibatalkan
(`buildSkipped: true`, tanpa log build). Production saat itu dideploy lewat `vercel deploy --prod` dari worktree bersih
pada commit `main`. Sampai setelan itu ditinjau, deploy Production dilakukan dengan cara yang sama.
