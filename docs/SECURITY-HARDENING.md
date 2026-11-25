# SECURITY HARDENING — perubahan, konfigurasi, rilis, dan rencana autentikasi permanen

Branch `security-hardening` (dari `main` 393c6bf). **Belum di-merge dan belum dideploy.** Semua saklar baru default aman dan tidak
mengubah perilaku Production saat ini (pemeliharaan ON) kecuali header keamanan dan pembatas login yang lebih ketat.

## 1. Perubahan kode

| Area | Berkas | Ringkasan |
|---|---|---|
| Header keamanan | `apps/core/keamanan.py` (`HeaderKeamananMiddleware`, paling luar), `static/js/pemeliharaan_pulih.js`, `templates/pemeliharaan/halaman.html` | CSP ketat tanpa inline script, Permissions-Policy, CORP, XFO & `no-store` juga pada 503 |
| ID URL | `apps/core/keamanan.py` (`BatasIdUrlMiddleware`) | ID > BIGINT → 404 (bukan 500) |
| Gerbang wajib login | `config/settings.py` (`PLKK_IZINKAN_TANPA_LOGIN`, `PLKK_TERTUTUP_TANPA_LOGIN`), `apps/core/pemeliharaan.py::aktif` | Production Vercel tanpa SSO tetap tertutup walau pemeliharaan dimatikan |
| Pengaman Preview | `config/settings.py` (`VERCEL_ENV`, `PLKK_PREVIEW_DATA_TERISOLASI`), `vercel.json` | Preview pemeliharaan kecuali ditandai terisolasi; DEBUG paksa mati di semua target Vercel selain Development; Git deploy branch ini dinonaktifkan |
| Login admin | `apps/monitoring/autentikasi.py`, `pembatas.py`, `audit.py`, `views.py`, `apps/core/pemeliharaan.py` | Satu alur masuk untuk 2 pintu; pembatas per klien + per akun; audit wajib |
| Audit | `apps/monitoring/models.py::LogAutentikasi`, migrasi `monitoring/0006_log_autentikasi.py`, perintah `laporan_autentikasi` | Jejak autentikasi tanpa sandi/IP mentah |
| Alamat klien | `apps/kredensial/pin.py` (`IP_KLIEN_HEADER`, `kunci_akun`, `sidik_agen`) | Sama dengan branch VPS; header tak dipercaya di luar proxy |
| RBAC | `apps/accounts/models.py::PenugasanAkses`, migrasi `accounts/0002_penugasan_akses.py`, `apps/accounts/cakupan.py`, perintah `kelola_penugasan`; penyaringan di `kredensial/views.py`, `plkb/services.py`, `plkb/views.py`, `faskes/views.py` | KC/KANWIL/PUSAT, default-deny |
| Kuota | `apps/core/kuota.py`; dipanggil di `documents/services.py`, `export_pdf/services.py`, `kredensial/views.py`, `plkb/views.py` | 150 MB/pengajuan, 50 pengajuan/pembuat/24 jam |
| Cookie | `config/settings.py` | `__Host-plkk_sesi` di produksi; HSTS 1 tahun di luar Vercel |
| Akun | `apps/accounts/management/commands/periksa_akun.py` | Laporan akun berisiko; nonaktifkan hanya atas perintah pemilik |
| System check | `apps/core/checks.py` (`core.W001–W004`, tag deploy) | Konfigurasi berisiko terdeteksi `check --deploy` |
| SAST | `apps/faskes/xlsx_stream.py` | Anotasi `# nosec` beralasan (CLI tepercaya) |
| CI | `.github/workflows/security.yml`, `scripts/security/*` | Secret scan, pip-audit, bandit, deploy check, regression, Newman |
| Uji | `apps/core/tests/test_keamanan_hardening.py`, `test_csp_browser.py`, `apps/accounts/test_cakupan.py`, `security/postman/*`, `security/burp/*` | Lihat REMEDIATION §3 |

Fitur bisnis tidak diubah: scoring, template PDF resmi (SHA-256 tetap; `documents.E001`), Monitoring Nasional, satu ZIP utuh per Kanwil
(diuji di Chromium), Hapus Draft, autosave, upload, Export PDF.

## 2. Saklar dan environment baru

| Variabel | Default | Arti |
|---|---|---|
| `PLKK_IZINKAN_TANPA_LOGIN` | `False` di Vercel Production, `True` di tempat lain | `True` = izinkan aplikasi publik tanpa login (TIDAK disarankan; memicu `core.W002`) |
| `PLKK_PREVIEW_DATA_TERISOLASI` | `False` | `True` hanya setelah env DB/Blob Preview menunjuk data uji terpisah |
| `RBAC_CABANG_AKTIF` | `False` | Aktifkan RBAC (efektif hanya dengan `AUTH_WAJIB=True`) |
| `KREDENSIAL_KUOTA_PENYIMPANAN_MB` | `150` | Kuota byte per pengajuan (0 = tanpa batas) |
| `KREDENSIAL_MAKS_PENGAJUAN_PER_HARI` | `50` | Pengajuan baru per pembuat per 24 jam (0 = tanpa batas) |
| `LOGIN_MAKS_GAGAL_PER_AKUN` | `10` | Kegagalan per akun per 15 menit sebelum 429 |
| `DJANGO_IP_KLIEN_HEADER` | kosong (Vercel) | VPS: `X-Real-IP` (Nginx menimpa) atau `REMOTE_ADDR` |
| `SESSION_COOKIE_NAME` | `__Host-plkk_sesi` (DEBUG mati) | Ganti hanya untuk uji HTTP lokal |

## 3. Urutan rilis yang disarankan (butuh persetujuan + security review)

1. Review kode oleh tim IT Security + pemilik (Draft PR). Jalankan `docs/SECURITY-RETEST-CHECKLIST.md` di proyek Vercel **uji terisolasi**.
2. Backup segar PG + Blob dan uji pulih (prosedur rilis sebelumnya).
3. Migrasi aditif ke Neon **sebelum** kode: `accounts.0002_penugasan_akses` (1 tabel kosong) dan `monitoring.0006_log_autentikasi`
   (1 tabel kosong). Tanpa `monitoring.0006`, login admin **gagal tertutup (503)** — disengaja.
4. Deploy kode (pemeliharaan tetap ON). Semua sesi lama berakhir sekali karena nama cookie sesi berubah → `plkkmonitor` masuk ulang.
5. Verifikasi Production read-only: header CSP pada `/`, `/pemeliharaan/masuk/`, `/<prefiks>/masuk/`, `/sehat/`; login `plkkmonitor`;
   `manage.py laporan_autentikasi --hari 1` menunjukkan `MASUK_BERHASIL`.
6. Tindakan infra pemilik (§5). 7. Baru setelah SSO + RBAC aktif dan uji ulang lulus: pertimbangkan mematikan pemeliharaan.

Rollback (pemilik): pilih deployment sebelumnya yang terkonfirmasi tetap dalam pemeliharaan. Migrasi aditif tidak perlu dibalik (kode lama mengabaikan tabel baru).

**Catatan merge:** branch `feat/sso-pilot-bpjs` juga membuat `accounts.0002` — bila keduanya digabung, buat migrasi merge.

## 4. Rekomendasi autentikasi permanen: SSO internal + MFA + RBAC

### 4.1 Identitas (SSO)

- Pakai IdP resmi BPJS Ketenagakerjaan. Jalur tercepat yang sudah ada di kode: **Google Workspace OIDC** (`apps/accounts/oauth.py`: verifikasi
  tanda tangan/issuer/audience/nonce oleh Authlib, `email_verified`, domain persis + `hd`). Jalur jangka panjang: IdP internal (Entra ID /
  Keycloak / AD FS) via OIDC dengan klaim `acr`/`amr`.
- Identitas dikunci pada `sub` (bukan email) — sudah disiapkan di `feat/sso-pilot-bpjs` (`IdentitasGoogle`), gabungkan sebelum go-live.
- `AUTH_WAJIB=True`; halaman masuk sandi hanya untuk akun break-glass.

### 4.2 MFA

- Wajib di IdP: Google Workspace **2-Step Verification enforced** untuk OU pengguna PLKK (atau kebijakan MFA IdP internal). Minta admin
  Workspace mengonfirmasi tertulis; aplikasi tidak dapat memverifikasi 2SV dari ID token Google.
- Untuk IdP internal: tolak login tanpa `amr` berisi `mfa`/`otp`/`hwk` (validasi di callback).
- Akun break-glass lokal (pengganti `plkkmonitor`): sandi acak ≥20 karakter di password manager, TOTP aplikasi (pekerjaan lanjutan),
  hanya dipakai saat IdP gagal, setiap pemakaian ditinjau dari `LogAutentikasi`.

### 4.3 RBAC (sudah diimplementasikan di branch, saklar `RBAC_CABANG_AKTIF`)

| Peran | Cakupan lihat | Tulis | Monitoring / ekspor | Hapus Draft |
|---|---|---|---|---|
| Kantor Cabang | Pengajuan faskes/PLKB kantornya | Ya (kantornya) | Tidak | Tidak |
| Kanwil | Seluruh KC dalam Kanwil | Tidak (default; keputusan terbuka) | Rekap Kanwil (pekerjaan lanjutan) | Tidak |
| Kantor Pusat | Nasional | Tidak | Ya bila diberi izin eksplisit `monitoring.akses_monitoring` / `ekspor_nasional` | Hanya `kelola_draft` |
| Administrator sistem | — | — | Izin eksplisit, akun bernama + MFA | `kelola_draft` |

Provisioning: `manage.py kelola_penugasan --tetapkan <email> --peran KC --kantor <id>`; tahap berikut sinkron dari direktori HR/IdP (grup →
peran). Tinjau akses per triwulan; cabut saat mutasi pegawai.

Kedua migrasi baru hanya menambah tabel. Tidak ada pemindahan pemilik, perubahan cookie kepemilikan, atau penulisan ulang pengajuan
historis. Sebelum pilot SSO, pemilik harus memverifikasi pemetaan pengajuan RS/Pratama/PLKB historis ke KC/Kanwil dan penugasan pengguna.
Pengajuan tanpa pemetaan valid dapat tidak terlihat bagi KC/Kanwil; jangan mengalihkan kepemilikan otomatis dari cookie atau email.

### 4.4 Sesi

Idle 30 menit, absolut 8 jam (sudah untuk admin), re-autentikasi untuk aksi sensitif (ekspor nasional, Hapus Draft) — pekerjaan lanjutan.

## 5. Tindakan infrastruktur (pemilik sistem; tidak dilakukan audit ini)

1. **Preview:** Neon branch + Blob store terpisah; hapus target `development`/`preview` dari env Production; set `PLKK_PREVIEW_DATA_TERISOLASI`
   hanya setelahnya; hapus deployment Preview/Production lama yang tidak diperlukan sebagai rollback.
2. **Automation bypass secret Vercel:** rotasi; catat pemakai.
3. **Neon:** role aplikasi DML-saja; owner hanya untuk migrasi; pertimbangkan IP allow (Neon Scale) atau koneksi lewat Vercel saja; nonaktifkan Neon Auth bila tak dipakai.
4. **Akun:** nonaktifkan `admin-demo` (`manage.py periksa_akun --nonaktifkan admin-demo --konfirmasi`); ganti `plkkmonitor` dengan akun bernama + MFA setelah SSO.
5. **Vercel Firewall:** rate limit untuk `POST /pemeliharaan/masuk/` dan `POST /<prefiks>/masuk/`; pertimbangkan Attack Mode saat insiden.
6. **GitHub:** aktifkan Dependabot alerts; tinjau kolaborator `write`; proteksi branch bila paket memungkinkan.
7. **Sesi:** jadwalkan `manage.py clearsessions` harian.
8. **Log:** retensi log Production lebih panjang (paket/drain) — log ±1 jam tidak cukup untuk investigasi.

## 6. Prosedur rotasi secret (bila ada indikasi kebocoran)

Tidak ada secret yang ditemukan bocor di repo/riwayat. Prosedur siaga:

| Secret | Langkah | Dampak |
|---|---|---|
| `DATABASE_URL` (owner Neon) | Reset sandi role di Neon → perbarui env Vercel (Production, Sensitive) → redeploy → perbarui `.env.neon` laptop → uji `/sehat/` + login | Koneksi lama putus |
| `BLOB_READ_WRITE_TOKEN` | Buat token baru di store → env → redeploy → cabut token lama | Tidak ada data hilang |
| `DJANGO_SECRET_KEY` | Nilai baru (≥50 karakter acak) → env → redeploy | Semua sesi & token CSRF berakhir; HMAC pembatas berganti |
| `HAPUS_DRAFT_SECRET` | PIN 10 digit baru oleh pemilik → env → redeploy | — |
| Sandi `plkkmonitor` | **Hanya oleh pemilik** (`ganti_sandi_plkkmonitor.py`, getpass) | Sesi lama berakhir |
| Automation bypass Vercel | Regenerate di pengaturan Deployment Protection | Alat otomasi perlu nilai baru |

## 7. Keputusan terbuka untuk pemilik

1. Aturan tulis Kanwil/Pusat pada RBAC. 2. Retensi `LogAutentikasi`/log ekspor (usul: 1 tahun). 3. Nilai kuota (150 MB, 50/hari).
4. Waktu nonaktif `admin-demo`. 5. IdP final (Google Workspace vs IdP internal) dan kebijakan MFA. 6. Konfirmasi dua sesi 24 Nov 20:59:21.
