# SECURITY REMEDIATION REPORT — Kredensialing PLKK

Gabungan audit 35 kontrol ([SECURITY-AUDIT](SECURITY-AUDIT.md)), uji API Newman ([POSTMAN](POSTMAN-SECURITY-REPORT.md)), dan materi Burp
Suite ([BURP](BURP-SUITE-SECURITY-REPORT.md)). Tanggal 25 November 2026. Branch `security-hardening`, belum di-merge/deploy.

## 1. Angka utama

| Ukuran | Nilai |
|---|---|
| Pola URL / endpoint diperiksa | **74** (seluruh URLconf) — matriks 74 × 8 profil = 592 pengukuran, 0 HTTP 500 |
| Sweep bypass pemeliharaan | 74 rute × 7 metode × 3 identitas (>900 request) + 80 varian path/header — 0 lolos |
| Newman | 132 request, 687 assertion — sebelum: **134 gagal**; sesudah: **0 gagal** |
| Test baru keamanan | 40 (hardening) + 8 (RBAC) + 3 (browser CSP) |
| Temuan | CRITICAL 1 · HIGH 3 · MEDIUM 7 · LOW 6 · INFO 5 |
| Diperbaiki di kode | 9 (H-01, H-02, M-01, M-03, M-06, L-01, L-03, L-06, I-01) |
| Sebagian (butuh aktivasi/infra) | 3 (C-01, H-03, M-05) |
| Terbuka (butuh pemilik/infra) | 6 (M-02, M-04, M-07, L-02, L-04, L-05) + 4 INFO dicatat |
| 35 kontrol | Sebelum: PASS 10 · PARTIAL 16 · FAIL 8 · NOT VERIFIED 1 → Sesudah: PASS 18 · PARTIAL 15 · FAIL 1 · NOT VERIFIED 1 |

## 2. Kerentanan yang diperbaiki — bukti sebelum / sesudah

| Temuan | Sebelum (bukti) | Sesudah (bukti) |
|---|---|---|
| H-01 brute force terdistribusi | Newman `main`: sandi benar dari IP baru **diterima (302)** setelah 10 gagal dari 10 IP | Newman: **429**; `PembatasPerAkunTest` 4/4 |
| H-02 tanpa audit login | Forensik: 48 sesi tanpa asal; log ±1 jam | `LogAutentikasi` + gagal-tertutup; `JejakAuditAutentikasiTest` 5/5 |
| M-01 header | Production: tanpa CSP/Permissions-Policy; 503 tanpa XFO; Newman `main` 132 gagal header | Newman 0 gagal; Chromium 0 pelanggaran CSP (16 halaman, login, Monitoring, ZIP) |
| M-03 resource abuse | Upload/versi/pengajuan tanpa batas | Kuota 150 MB/pengajuan, 50/24 jam; `KuotaSumberDayaTest` |
| M-06 IP header | Header selalu dipercaya | `IP_KLIEN_HEADER`; `AlamatKlienTest`; `core.W001` |
| L-01 ID raksasa | `/kredensial/<25 digit>/` → **500** (probe lokal) | 404; `IdRaksasaTest`, Newman |
| L-03 cookie | `sessionid` | `__Host-plkk_sesi` (produksi); `NilaiSettingsProduksiTest` |
| L-06 DEBUG Preview | Hanya dipaksa mati di Production; uji regresi baru gagal pada 4 nilai lingkungan Vercel | Dipaksa mati juga di Preview/target tidak dikenal; `SettingsProduksiTests`, exit 0 |
| C-01 (sebagian) | Pemeliharaan OFF = aplikasi publik tanpa login | Gerbang wajib login Production; RBAC KC/Kanwil/Pusat siap (`test_cakupan` 8/8) |
| H-03 (sebagian) | Preview baru = aplikasi penuh berdata Production | Preview baru selalu pemeliharaan |

## 3. Hasil pengujian

| Uji | Lingkungan | Sebelum (`main` 393c6bf) | Sesudah (`security-hardening`) |
|---|---|---|---|
| Suite penuh Django | SQLite, Windows, Python 3.12.5, deps ter-pin | 2128 test, OK (51 skip; bukti audit awal) | 2.172 tes: 2.118 lulus, 54 skip, exit 0. Run Claude sebelumnya: 25 failure, 4 error. |
| Suite penuh Django | PostgreSQL 17.2, klaster loopback baru | — | 2.172 tes: 2.147 lulus, 25 skip, exit 0. Run Claude sebelumnya: 27 failure, 4 error. |
| Regresi keamanan | SQLite | — | 252 tes lulus, exit 0 |
| Browser (Chromium, Playwright 1.64.1) | `PLKK_UJI_BROWSER=1` | — | 12 tes lulus, exit 0; CSP, Monitoring, ZIP per Kanwil |
| Newman | 2 server loopback, fixture sintetis baru | 134/687 assertion gagal | 132/132 request, 687/687 assertion, 0 pending, exit 0 |
| Matriks URL (GET, test client) | SQLite sintetis | — | 74 × 8 = 592, 0 HTTP 500; cakupan lintas KC 404, tanpa penugasan 403 |
| pip-audit 2.10.1 | PyPI + OSV | 0 advisori | 0 advisori pada kedua sumber, exit 0 |
| bandit 1.8.6 (`-ll -ii`) | apps, config | 3 Medium (B314, CLI tepercaya) | 0 temuan pada ambang ini, exit 0 |
| Secret scan | Seluruh ref lokal dan Git index | — | 170 commit, 1.632 blob, exit 0; kontrol negatif `.env`/token sintetis terdeteksi tanpa mencetak nilainya |
| `manage.py check` / `makemigrations --check --dry-run` | SQLite sintetis | — | Exit 0 / 0; 2 migrasi aditif, tidak ada migrasi tambahan |
| `manage.py check --deploy --fail-level ERROR` | Vercel Production tiruan, SQLite sintetis, pemeliharaan ON | — | Exit 0; hanya `security.W004`/`W008` (HSTS/redirect diserahkan ke edge; tidak dibuktikan oleh Django check) |
| JS / GitHub Actions | Node 26 dan actionlint 1.7.12 | — | `node --check` 10 file, 0 gagal; kedua workflow lolos actionlint |

### Recovery sesi Claude

- Worktree `security-hardening` dipulihkan dari perubahan unstaged dan untracked di `393c6bf` (tidak ada staged diff saat diperiksa).
  Log, koleksi, matriks, dan laporan awal masih tersedia. Output `b09f8xam5` (PostgreSQL), `buhik0m3n` (SQLite), dan `b7zvqnlfv`
  (pemantauan kedua suite) semuanya `[killed]`, tanpa
  exit final per task. Log suite terpisah akhirnya mencatat `FAILED`. Banyak kegagalan berasal dari proses Windows yang keluar
  dengan `0xC0000142`; assertion unduhan juga salah menganggap skema CSP `blob:` sebagai URL storage. Assertion itu diperbaiki,
  dengan pengecekan token, URL storage, dan redirect tetap aktif. Untuk paralel di Windows, worker Django sekarang menerapkan
  pengaturan uji yang sama dengan induk agar penutupan respons streaming tidak menutup koneksi transaksi uji PostgreSQL.
  Regresi akhir SQLite memakai direktori scratch tersendiri untuk mencegah benturan nama klon sementara pada worker Windows.
- Exit 127 dapat direproduksi: command hook Zero memakai path Windows ber-backslash dan spasi tanpa quoting; Git Bash membaca
  command yang tidak ada. Dengan path POSIX dikutip, hook mulai tetapi `jq` tidak tersedia pada PATH. RTK 0.40.0 bekerja untuk
  input sintetis; fungsinya rewrite output, bukan scanning. Konfigurasi global tetap. Tidak ada perintah Zero yang dijalankan;
  pemeriksaan defensif dilaksanakan secara eksplisit (lihat tabel di atas).
- Pemeriksaan GET terhadap metadata proyek `formulir-kredensial-demo` dan `plkk-demo-pratama`: keduanya menetapkan `main` sebagai
  Production branch dan Ignored Build Step untuk deployment non-Production. `vercel.json` menonaktifkan deploy Git branch ini.
  Keduanya memakai Vercel Authentication dengan pengecualian domain kustom; proyek utama masih punya satu automation bypass dan
  target DB/Blob Preview. Ini memverifikasi penghalang push untuk branch ini, bukan isolasi Preview atau retest deployment lama.

## 4. Risiko yang belum terselesaikan

| # | Risiko | Pemilik tindakan | Sebelum buka akses KC? |
|---|---|---|---|
| 1 | SSO belum aktif, RBAC belum diaktifkan & diisi (C-01) | Pemilik + admin IdP | **WAJIB** |
| 2 | MFA belum ditegakkan; akun admin bersama `plkkmonitor` | Pemilik + admin Workspace | **WAJIB** |
| 3 | Preview/Development memakai DB/Blob Production; deployment lama; bypass secret (H-03) | Pemilik (Vercel/Neon) | **WAJIB** |
| 4 | Superuser dorman `admin-demo` (M-02) | Pemilik | **WAJIB** |
| 5 | Role DB owner untuk aplikasi (M-04) | Pemilik (Neon) | Sangat disarankan |
| 6 | Unduhan dokumen tidak diaudit (M-07) | Pengembangan lanjutan | Sangat disarankan |
| 7 | Tanpa WAF/rate limit edge (L-04); retensi log 1 jam | Pemilik (Vercel) | Disarankan |
| 8 | Secret Production di laptop (L-05); sesi tak dibersihkan (L-02) | Pemilik | Disarankan |
| 9 | Vektor pembobolan tim IT Security belum diketahui | Tim IT Security | **WAJIB** (konfirmasi tertutup) |

Hitungan belum tuntas (termasuk mitigasi sebagian): **1 Critical, 1 High, 4 Medium, 3 Low**. M-06 tetap membutuhkan verifikasi sumber IP
di edge Vercel dan konfigurasi eksplisit `DJANGO_IP_KLIEN_HEADER` di VPS. Kuota aplikasi bukan pengganti pembatasan edge/belanja;
klasifikasi faskes dan Monitoring tetap jalur izin eksplisit yang perlu ditinjau saat provisioning.

## 5. Pemeriksaan yang belum dijalankan

- Burp Suite (tidak terpasang) — manual, langkah di BURP-SUITE-SECURITY-REPORT §3.
- Uji di proyek Vercel uji terisolasi (header edge, `x-real-ip`, cookie `__Host-` lewat HTTPS asli, cache CDN).
- Uji alur SSO Google nyata + RBAC end-to-end (butuh OAuth client & akun uji domain).
- Kesegaran backup Production dan uji pulih pada hari audit (kontrol 34).
- Konsol Neon/Vercel Blob (IP allow, PITR, aturan store) dan daftar anggota tim Vercel.

## 6. Kesiapan penetration testing ulang

Materi VAPT ulang tersedia untuk IT Security di lingkungan terisolasi (localhost atau proyek uji dengan DB/Blob sintetis),
menggunakan `docs/SECURITY-RETEST-CHECKLIST.md`, koleksi Postman, dan materi Burp. Burp manual dan SSO/RBAC dengan IdP uji belum dijalankan.

**Belum siap untuk membuka akses kantor cabang di Production** sampai butir WAJIB pada §4 selesai, kode di-review dan dideploy dengan
migrasi, lalu uji ulang IT Security lulus. Hasil test otomatis tidak menjamin aplikasi aman 100%.
