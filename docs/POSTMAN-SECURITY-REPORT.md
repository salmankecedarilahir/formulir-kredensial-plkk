# POSTMAN / NEWMAN SECURITY REPORT — Kredensialing PLKK

## 1. Alat

| | |
|---|---|
| Postman (GUI) | Tidak terpasang. Collection dapat diimpor ke Postman bila nanti dipasang (format v2.1). |
| Postman cloud | **Tidak dipakai** — tidak ada data dikirim ke layanan Postman. |
| Runner | **Newman 6.2.1** (CLI open-source Postman) via `npx`, dijalankan lokal |
| Collection | `security/postman/PLKK-Security.postman_collection.json` (dibangkitkan `scripts/security/buat_postman.py`) |
| Environment | `security/postman/PLKK-Test.postman_environment.json` — hanya `baseOn`, `baseOff`, `prefix`; semua ID/token/sandi **kosong**, diisi runner per run dengan nilai sintetis lewat `--env-var` |
| Runner otomatis | `python scripts/security/jalankan_postman.py` (juga job CI `api-security`) |

Target: dua server Django lokal terisolasi (DB SQLite + MEDIA sementara, `DEBUG=False`):
`:18081` pemeliharaan ON (konfigurasi Production saat ini) dan `:18082` pemeliharaan OFF + kepemilikan per browser (konfigurasi sebelum
22 Nov). Tidak ada request ke Production, Vercel, Neon, atau Blob.

## 2. Isi collection — 132 request, 6 folder

| Folder | Request | Cakupan |
|---|---|---|
| 01 Pemeliharaan ON – anonim & cookie cabang | 43 | Request tanpa login & dengan cookie cabang ke dashboard, RS, Pratama, PLKB, dokumen privat, export PDF, API, submit/autosave/upload/generate/hapus, Monitoring, ekspor, ZIP per Kanwil, Hapus Draft, `/admin/`, login Google, PUT/DELETE, traversal, header override, health check, open redirect, kebocoran awalan Monitoring |
| 02 Pemeliharaan ON – plkkmonitor | 19 | Login (CSRF, session fixation, atribut cookie), kepemilikan tetap berlaku, rute terlarang, Monitoring, ZIP, job palsu, Hapus Draft diblokir, CSRF hilang/salah, TRACE, ID raksasa, keluar, replay cookie, sesi kedaluwarsa |
| 03 akun lain, superuser, brute force | 20 | Akun Monitoring non-allowlist, superuser tanpa izin eksplisit, 5 gagal/IP → 429, 10 gagal/akun dari IP berbeda → sandi benar 429 |
| 04 Pemeliharaan OFF – IDOR/BOLA | 26 | Browser A → 20 objek milik B (RS, Pratama, PLKB, dokumen, tukar ID dokumen, export, PDF ttd, ubah jawaban, upload, generate, hapus), kredensial tanpa pemilik, tanpa cookie, cookie injeksi |
| 05 input, injeksi, metode, error | 16 | SQLi, ID tidak valid/raksasa/negatif, UUID rusak, XSS reflektif, metode tak diizinkan, 404 tanpa debug, CORS preflight, Host header palsu |
| 06 Monitoring tanpa login | 8 | Semua halaman Monitoring → 302 masuk; POST tanpa CSRF; GET keluar → 405 |

Assertion otomatis pada **setiap** respons (collection-level): header keamanan (CSP, XFO, nosniff, Permissions-Policy), tanpa CORS terbuka,
tanpa traceback/nama secret/stack, bukan galat 5xx (kecuali 503 pemeliharaan), `Cache-Control` no-store/private. Ditambah assertion status
dan isi per request.

## 3. Hasil

| Run | Kode | Request | Assertion | Gagal |
|---|---|---|---|---|
| Sebelum perbaikan | `main` 393c6bf | 132 | 687 | **134** |
| Sesudah perbaikan | `security-hardening` | 132 | 687 | **0** |

Run konfirmasi recovery (`--ci`, 25 November 2026): Newman exit **0**, 132 request dan 687 assertion, masing-masing 0 gagal dan 0 pending.
Koleksi memakai fixture sintetis baru pada kedua port loopback. Runner menolak exit nonnol, laporan hilang, dan hasil gagal/pending.

Kegagalan sebelum perbaikan (`security/postman/hasil/newman-baseline-main-393c6bf.json`):

| Assertion | Jumlah | Arti |
|---|---|---|
| `[umum] header keamanan lengkap` | 132 | Tidak ada CSP/Permissions-Policy; 503 tanpa X-Frame-Options (M-01) |
| `brute force terdistribusi: SANDI BENAR dari IP baru -> 429` | 1 | **Sandi benar diterima (302) setelah 10 tebakan salah dari 10 IP** (H-01) |
| `Host header palsu -> 400` (Cache-Control) | 1 | Respons 400 tanpa `Cache-Control` (dicakup header default) |

Semua uji kontrol akses lain (bypass pemeliharaan, IDOR, CSRF, SQLi, XSS, metode, Monitoring tanpa login) **sudah lulus pada kode lama** —
artinya kerentanan utama aplikasi bukan pada implementasi pengecekan, melainkan pada desain tanpa autentikasi (C-01, di luar jangkauan
uji per browser) dan kontrol akun admin (H-01/H-02).

Satu ekspektasi collection disesuaikan setelah run pertama: `DELETE /kredensial/<id>/` tanpa token mendapat 403 (CSRF ditegakkan sebelum
pengecekan metode) — perilaku benar; ekspektasi diubah menjadi 403/405.

## 4. Cara menjalankan ulang

```
python scripts/security/buat_postman.py           # bila collection diubah
python scripts/security/jalankan_postman.py       # exit 1 bila ada assertion gagal
python scripts/security/jalankan_postman.py --repo <checkout lain>   # bandingkan versi
python scripts/security/jalankan_postman.py --server-saja            # untuk Postman GUI / Burp manual
```

## 5. Belum dicakup

- Alur SSO/RBAC lewat Newman (login Google tidak dapat diotomasi tanpa IdP uji); dicakup `apps/accounts/test_cakupan.py` dan profil `RBAC-*`
  di [peta endpoint](security/peta-endpoint.md).
- Upload multipart file nyata via Newman (dicakup test Django `test_validasi_upload`, Burp request 09).
- Ekspor ZIP per Kanwil end-to-end (dicakup Chromium `apps/monitoring/tests/test_ekspor_browser.py`).
