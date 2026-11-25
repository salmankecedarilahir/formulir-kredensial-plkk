# THREAT MODEL — Kredensialing PLKK

Versi 25 November 2026 (security-hardening). Metode: STRIDE per komponen + pohon serangan untuk skenario "tim IT Security berhasil
membobol". Dibaca bersama [SECURITY-AUDIT](SECURITY-AUDIT.md).

## 1. Aset

| Aset | Klasifikasi | Lokasi |
|---|---|---|
| Isian pengajuan RS/Pratama/PLKB (identitas pimpinan, legalitas, SDM, skor) | Rahasia internal | Neon PostgreSQL `public.*` |
| Dokumen asli (izin operasional, SIP dokter, NPWP, BPJS TK, rekap SIP, daftar dokter), PDF export & bertanda tangan | Data pribadi + rahasia | Vercel Blob **private** (`legalitas/`, `generated_pdf/`, `signed_pdf/`, …) |
| Monitoring Nasional & ZIP per Kanwil (agregasi seluruh pengajuan + lampiran) | Rahasia, nilai tinggi | View `apps/monitoring` |
| Akun `plkkmonitor` (izin akses/ekspor/kelola_draft), akun `admin-demo` (superuser) | Kredensial berhak tinggi | `accounts_user` |
| Secret: `DJANGO_SECRET_KEY`, `DATABASE_URL` (owner), `BLOB_READ_WRITE_TOKEN`, `HAPUS_DRAFT_SECRET`, automation bypass Vercel | Rahasia | Vercel env, laptop pemilik (`.env.neon`, `C:\PLKK-Backup-Rahasia`) |
| Template PDF resmi + scoring | Integritas | Repo (`templates/official`, SHA-256 dicek `documents.E001`) |
| Backup PG + Blob | Rahasia | Laptop pemilik (BitLocker) |

## 2. Aktor

| Aktor | Kemampuan | Kepercayaan |
|---|---|---|
| Pengunjung internet anonim | HTTP ke domain publik, botnet/rotasi IP | Tidak dipercaya |
| Petugas Kantor Cabang (target pengguna) | Browser kantor, jaringan dengan filter | Dipercaya untuk KC-nya saja |
| Petugas Kanwil / Kantor Pusat | Sama, cakupan lebih luas, hanya-baca | Dipercaya sesuai peran |
| Administrator (`plkkmonitor`) | Monitoring, ekspor nasional, Hapus Draft, aplikasi saat pemeliharaan | Dipercaya penuh, akun bersama |
| Anggota tim Vercel / pemegang bypass secret | Semua deployment `*.vercel.app` (termasuk Preview lama berdata Production) | Dipercaya terbatas |
| Kolaborator GitHub (write) | Push ke branch apa pun, termasuk `main` | Dipercaya terbatas |
| Penyerang dengan akses laptop pemilik | `.env.neon` (owner DB), backup, alat migrasi | Ancaman tingkat tinggi |
| Tim IT Security (pentester) | Teknik di atas, legal | Penguji |

## 3. Batas kepercayaan dan alur data

```
[Browser KC/anonim] --HTTPS--> [Vercel Edge: TLS, HSTS, DDoS] --> [Vercel Function: Django WSGI]
                                         |                                  |-- psycopg TLS --> [Neon PostgreSQL (owner role)]
                                         |                                  |-- HTTPS Bearer --> [Vercel Blob private]
[*.vercel.app deployment lama] --SSO Vercel--> [Function kode lama] ------- (Neon + Blob Production yang SAMA)
[Laptop pemilik] --5432/HTTPS SQL--> [Neon]   --Blob API--> [Blob]   --vercel CLI--> [Deploy Production]
[GitHub repo private] --(Git deploy dinonaktifkan oleh Ignored Build Step)--> [Vercel]
```

Batas utama: (B1) internet ↔ Function; (B2) Function ↔ Neon/Blob; (B3) Vercel Authentication ↔ deployment lama; (B4) laptop ↔ Production;
(B5) GitHub ↔ Vercel.

## 4. STRIDE per komponen

| Komponen | S (spoofing) | T (tampering) | R (repudiation) | I (info disclosure) | D (DoS) | E (elevation) |
|---|---|---|---|---|---|---|
| Aplikasi utama (tanpa login) | **Siapa pun = "browser pemilik"** (C-01) | Isi/skor pengajuan faskes mana pun dapat dibuat (C-01) | Aktor = `system-demo` untuk semua (tanpa jejak orang) | Per browser mencegah IDOR (lulus uji) | Upload/versi tanpa batas → Blob penuh (M-03, diperbaiki kuota) | Cookie bearer 180 hari = akses permanen |
| Pemeliharaan + `plkkmonitor` | Tebak sandi terdistribusi (H-01, diperbaiki per akun) | — | Login tanpa jejak (H-02, diperbaiki) | Halaman 503 tidak bocor awalan | Penguncian 15 mnt oleh penyerang (trade-off) | Allowlist username + izin eksplisit; superuser tidak otomatis |
| Monitoring + ekspor ZIP | Sama dengan atas | Hapus Draft hanya izin `kelola_draft` | Ekspor & draft diaudit | ZIP berisi semua lampiran Kanwil → nilai tinggi | Kuota ekspor per akun/inventaris | — |
| Preview/deployment lama | Pemegang bypass/akses tim | Kode lama menulis ke data Production (H-03) | — | DEBUG Preview tak diketahui (L-06) | — | Kode lama tanpa pemeliharaan |
| Neon | Kredensial owner tersebar (dev/preview/laptop) | DDL oleh role aplikasi (M-04) | Tidak ada audit DB | — | — | BYPASSRLS |
| Blob | Token sama untuk semua lingkungan | Token RW dapat menimpa/menghapus | — | Store private (tanpa URL publik) | Kuota 1 GB | — |
| GitHub/CI | Kolaborator write | Push langsung ke `main` (tanpa proteksi) | Commit tak ditandatangani | Repo private | — | Workflow default read-only |

## 5. Pohon serangan: "bagaimana tim IT Security dapat membobol?" (hipotesis, belum dikonfirmasi)

| # | Jalur | Prasyarat | Bukti/penilaian audit | Mitigasi branch |
|---|---|---|---|---|
| A | Pakai aplikasi tanpa login sebelum 22 Nov (buat/isi pengajuan sebagai KC mana pun) | Tidak ada | **Mungkin** — by design (C-01) | Gerbang wajib login + RBAC |
| B | Tebak/curangi sandi `plkkmonitor` lewat `/pemeliharaan/masuk/` atau `/<prefiks>/masuk/` | Rotasi IP, sandi lemah | Mungkin; tidak dapat dibuktikan/disangkal (H-02) | Pembatas per akun + audit; MFA disarankan |
| C | Akses deployment `*.vercel.app` lama berdata Production | Akses tim Vercel / bypass secret | Tidak ada bukti; perlu cek daftar anggota & bypass | Guard Preview; pemilik hapus deployment lama |
| D | Bypass mode pemeliharaan (path/metode/header) | — | **Tidak ditemukan** (sweep >900 kombinasi, 80 varian, Production read-only) | Header lengkap pada 503 |
| E | IDOR antar browser / tukar ID dokumen | Cookie korban | Tidak ditemukan (Newman 04: 22 kasus 404) | — |
| F | XSS/CSRF untuk mencuri aksi admin | Konten jahat di pengajuan | Tidak ditemukan; kini juga CSP | CSP |
| G | Kebocoran secret (repo, log, laptop) | Akses repo/laptop | Repo & riwayat bersih; laptop menyimpan owner DB | Prosedur rotasi (SECURITY-HARDENING §6) |
| H | Kolaborator GitHub mendorong kode berbahaya | Akses write | Deploy Git dinonaktifkan; deploy via CLI pemilik | Tinjau kolaborator; CI security |

## 6. Asumsi dan keputusan terbuka

- Edge Vercel menimpa `x-real-ip`/`X-Forwarded-For` (dasar pembatas per IP) — NOT VERIFIED di Production.
- Aturan bisnis RBAC (Kanwil boleh mengisi? Pusat boleh mengekspor?) belum diputuskan pemilik; default branch = least privilege
  (hanya KC menulis; Kanwil & Pusat hanya-baca).
- MFA diasumsikan ditegakkan di IdP (Google Workspace 2-Step Verification atau IdP internal BPJS) — belum dikonfirmasi admin Workspace.
