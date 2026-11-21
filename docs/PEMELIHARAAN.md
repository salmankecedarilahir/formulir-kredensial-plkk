# Mode pemeliharaan (PLKK_MAINTENANCE_MODE)

Saklar sementara untuk persiapan migrasi layanan. Website tetap online di Vercel; pengguna biasa melihat halaman
"Akses Sementara Dibatasi", sedangkan hanya akun `plkkmonitor` yang dapat membuka Monitoring Nasional.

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
| Rute Monitoring lain, metode GET/HEAD/OPTIONS, oleh akun allowlist | Normal, tetap melewati pemeriksaan izin view Monitoring |
| POST `ekspor/mulai/` dan `ekspor/lapor/` oleh akun allowlist | Normal (hanya menulis audit/inventaris ekspor; tetap butuh izin ekspor + flag ekspor) |
| POST Monitoring lain (Hapus Draft / Pulihkan) | 503 — tidak ada data diubah selama pemeliharaan |
| Semua request lain (anonim, cookie cabang/faskes, akun lain, superuser, sesi lama, autosave, upload, submit, unduhan dokumen, API, PUT/PATCH/DELETE) | 503 + halaman pemeliharaan (JSON `{"galat": "PEMELIHARAAN"}` untuk klien JSON), view tidak dijalankan |
| Path tidak kanonik (`..`, `.`, `//`, backslash, karakter ter-encode `%`) atau path lain di bawah `/pemeliharaan/` | 503 (tidak ada bypass lewat penulisan URL; Vercel meneruskan PATH_INFO tanpa decode, jadi `%` ditolak seluruhnya) |

Akun allowlist = sesi Django yang login, akun aktif, username **persis** `plkkmonitor` (konstanta
`PLKK_MAINTENANCE_AKUN`, tidak dapat diubah lewat env; huruf besar/kecil dan karakter mirip ditolak), dan izin eksplisit
`monitoring.akses_monitoring`. Superuser tidak mendapat pengecualian. Tidak ada akun/izin yang dibuat atau diubah oleh fitur ini.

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
5. Verifikasi: anonim/cabang melihat halaman pemeliharaan (503), POST ditolak, `plkkmonitor` tetap membuka Monitoring,
   deployment READY. Jika `plkkmonitor` gagal mengakses Monitoring: langsung jalankan rollback.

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
