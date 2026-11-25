# BURP SUITE SECURITY REPORT — Kredensialing PLKK

## 1. Status alat

| Pemeriksaan (25 Nov 2026) | Hasil |
|---|---|
| Burp Suite Community / Professional terpasang? | **TIDAK** — tidak ada di `%LOCALAPPDATA%\Programs`, `%ProgramFiles%`, maupun daftar aplikasi terpasang |
| Java | Ada (Temurin 11/17/25, Oracle JDK 25) — cukup untuk Burp bila dipasang |
| Lisensi Professional | Tidak ada; tidak dibeli (sesuai batasan) |

**Tidak ada pengujian Burp Suite yang dijalankan pada audit ini.** Burp Community tidak memiliki scanner otomatis maupun API headless, dan
memasang/mengoperasikan GUI-nya membutuhkan interaksi manusia. Tidak ada klaim hasil scanner.

Sebagai pengganti otomatis yang **sudah dijalankan** untuk kelas uji yang sama: Newman (132 request, 687 assertion — lihat
[POSTMAN-SECURITY-REPORT](POSTMAN-SECURITY-REPORT.md)), sweep Django test client (>900 kombinasi rute×metode×identitas + 80 varian path/header),
matriks 74 rute × 8 profil ([peta endpoint](security/peta-endpoint.md)), dan Chromium (CSP). Burp tetap diperlukan untuk eksplorasi manual
(Repeater/Intruder/Comparer) oleh tim IT Security.

## 2. Materi yang disiapkan

| Berkas | Isi |
|---|---|
| `security/burp/PLKK-burp-project-options.json` | Project options: scope HANYA `http://127.0.0.1:18081-18082`; eksklusi eksplisit `kredensialing.okem-bpjstk.tech`, `*.vercel.app`, `*.neon.tech`, `*.vercel-storage.com`; listener proxy loopback 8080; intercept mati |
| `security/burp/repeater/01…13-*.http` | 13 request mentah siap tempel ke Repeater/Intruder, masing-masing dengan target dan **hasil yang diharapkan** di baris komentar |

Nilai `{{…}}` (ID pengajuan, token cookie per browser, sandi akun sintetis) **tidak disimpan**; dicetak oleh server uji setiap kali dijalankan.

## 3. Langkah manual (Burp Community)

1. `python scripts/security/jalankan_postman.py --server-saja` → server ON `:18081` (pemeliharaan, = Production saat ini) dan OFF `:18082`
   (per browser) dengan DB + media sementara; catat JSON nilai sintetis yang dicetak.
2. Burp → *Project options* → *Load* `PLKK-burp-project-options.json`. Pastikan *Target → Scope* hanya 127.0.0.1:18081/18082.
3. Browser Burp (Chromium bawaan) → buka `http://127.0.0.1:18081/` dan `/pemeliharaan/masuk/`; login `plkkmonitor` (sandi sintetis).
4. Jalankan skenario per kategori. Saat menempel fixture tanpa body, akhiri header dengan baris kosong di Repeater:

| Kategori | Request | Alat Burp | Lulus bila |
|---|---|---|---|
| Authentication / maintenance bypass | 01, 02 + variasi path (`//`, `%2f`, `..%2f`, `;x`, huruf besar), header `X-Original-URL`, `X-Rewrite-URL`, method override | Repeater | Selalu 503/404, tanpa 200 |
| Session (fixation, hijack, expiry) | 03; ulangi request setelah `POST /pemeliharaan/keluar/`; tunggu > 30 mnt | Repeater, Comparer | Cookie sesi baru setelah login; replay 503 |
| Brute force / rate limit | 04 (pitchfork: IP × sandi) | Intruder (Community di-throttle) | 429 setelah 5/IP dan 10/akun; sandi benar pun ditolak |
| IDOR/BOLA, lintas KC/Kanwil | 05, 06, 07 (sniper ID berurutan) | Intruder, Comparer | 404 untuk semua ID bukan milik |
| CSRF | 08 | Repeater | 403 |
| Upload | 09 (polyglot, nama traversal, MIME palsu) | Repeater | Ditolak; tidak ada Dokumen baru |
| SQLi / XSS / parameter tampering | 10, ubah `wilayah`, `kantor`, `q`, `urut`, `aksi`, nilai radio skor | Repeater | 400/diabaikan; skor dihitung ulang server |
| Information disclosure / headers / Host | 12, 13; periksa header setiap respons | Repeater, Logger | 400/404, header lengkap, tanpa traceback |
| Monitoring & ZIP per Kanwil | 11; manipulasi `job`, `bagian`, `file`, `anggota` | Repeater | 404/403 untuk sesi/akun lain |

5. Simpan proyek Burp + ekspor *Issues*/*HTTP history* sebagai bukti; jangan arahkan Burp ke Production tanpa persetujuan tertulis pemilik.

## 4. Hasil

| Item | Status |
|---|---|
| Uji Burp manual | **NOT EXECUTED** (alat tidak terpasang; butuh GUI) |
| Scanner otomatis Burp Professional | **NOT EXECUTED / tidak tersedia** |
| Uji setara otomatis (Newman, test client, Chromium) | Dijalankan — lihat POSTMAN-SECURITY-REPORT dan SECURITY-REMEDIATION-REPORT |

Recovery: tidak ada executable Burp pada PATH, proses Burp, atau entri Burp pada daftar aplikasi Windows yang diperiksa. Java 17 terdeteksi.
Materi tetap tersedia untuk sesi manual di lingkungan sintetis; tidak ada hasil Burp baru.
