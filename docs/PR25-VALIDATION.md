# PR25 — hasil validasi lokal

Status: **A. DEMO READY — ALUR TERINTEGRASI BERFUNGSI**. Bukan Production readiness atau izin migration/deployment.
Tanggal validasi: 23 Oktober 2026, sebelum 17.00 WIB.

## Identitas dan lingkungan

- Base dan HEAD saat implementasi: `cf7fc3686cbfb8eced5d218ea783de5dcc9299db`.
- Branch kerja: `feat/formulir-pratama-terintegrasi`; ref PR24 `feat/klasifikasi-jenis-faskes` tetap pada base tersebut.
- Finalisasi disiapkan untuk commit lokal pada branch PR25. Identitas commit akhir diperiksa melalui `git log -1`; tidak ada push, PR remote baru, merge atau deployment.
- Python 3.12.5, Django 5.2.18, psycopg 3.3.6; 50/50 pins cocok, `pip check` PASS. Requirements tidak berubah.
- SQLite 3.45.3; database demo `C:\Users\Salman Rafi\AppData\Local\Temp\pr25-pratama-1np7uk9_\pratama.sqlite3`.
- Tests memakai database terpisah in-memory. Tidak membaca `.env`, tidak menggunakan SQLite existing di repository, Neon, Vercel Preview, recovery, clone, atau Blob.
- Source runner PR24 tetap SHA-256 `c77c973c3954a7a06fe6677185a9313b27216de71447a5df626a965d30db488e`.
- Katalog `apps/pratama/workbook.json` dikecualikan dari konversi akhir baris Git melalui `.gitattributes`: versi katalog dihitung dari byte mentah. Byte Git/staging dan working tree harus identik SHA-256 `9683744e648b91ecf2fa09ef9af899b67613b3caf3f2a211e527a6ae50b81ca8`, sama dengan default migration. Ini menjaga checkout Linux/Windows tanpa mengubah katalog atau versi.

## Hasil akhir

| Pemeriksaan | PASS | FAIL/ERROR | SKIP | Catatan |
|---|---:|---:|---:|---|
| Full suite `test apps` | **1.419** | **0 / 0** | **19** | 1.438 tests, 548,251 detik |
| Focused Pratama | **34** | **0 / 0** | **0** | Termasuk mapping workbook, routing, persistensi, validasi, flags, isolasi dan preservasi migration |
| Pemeriksaan ulang finalisasi | **151** | **0 / 0** | **0** | Pratama + identitas RS + klasifikasi/routing + scoring RS; 71,328 detik |
| Modul Blob/OCR + Pratama | **95** | **0 / 0** | **1** | 96 tests, 18,471 detik; subset/overlap full suite, jangan dijumlahkan |
| Django system checks | PASS | 0 issue | — | Settings lokal terisolasi |
| Migration checks | PASS | 0 | — | No changes detected; tidak ada migration pending di demo |
| `git diff --check` | PASS | 0 | — | Tidak ada whitespace error |
| Dependency pins / pip check | 50/50 / PASS | 0 | — | Tidak install atau mengganti pin |

19 skip: 3 race klasifikasi PostgreSQL, 9 race hapus PostgreSQL, 5 race PIN/export PostgreSQL, serta 2 integrasi Tesseract asli. Tidak diklaim sebagai hasil pengujian PostgreSQL/OCR.

Kegagalan yang ditemukan selama pengembangan sudah diselesaikan sebelum full run akhir: kebijakan penghapusan Pratama sekarang menolak eksplisit sebelum perubahan data; harness menjaga settings/demo berbeda dari defaults yang diuji subprocess suite existing. Guard direktori dan SQLite tetap fail-closed.

## Perilaku yang diverifikasi

- Lima jenis terverifikasi dirutekan backend: RS ke RS; keempat jenis Pratama ke satu formulir Pratama.
- Jenis belum diverifikasi dan LAINNYA ditolak pada mode klasifikasi ON; tidak ada inferensi nama.
- POST yang mencoba memilih jenis formulir/jenis faskes lain tidak dapat mengganti pilihan backend.
- Endpoint RS untuk record Pratama ditolak (404; metode yang memang tidak didukung menghasilkan 405); endpoint Pratama untuk RS ditolak.
- Nama/Jenis readonly dan tampering ditolak; email, pilihan, tanggal, required fields dan optimistic revision divalidasi.
- Draft parsial tidak menjadi skor nol atau kategori final palsu. Skor penuh 140; minimum pilihan sumber 4; batas 50/75% diuji sebelum pembulatan.
- Jawaban legalitas tidak menaikkan/menurunkan skor karena tidak memiliki bobot pada sumber.
- Flag OFF memblokir pembuatan/pengisian Pratama, tetapi hasil historis tetap bisa dibaca. Semantik eligibility RS legacy saat klasifikasi OFF dipertahankan.
- Perubahan klasifikasi master mengunci edit Pratama tanpa mengganti snapshot/histori; otorisasi/audit klasifikasi PR24 tetap berlaku.
- Migration preservation test memeriksa **4.401 faskes dan tujuh histori sintetis**, seluruh field lama/digest tetap sama; historis menjadi penanda RS/kosong tanpa membuat jawaban Pratama atau mengubah timestamps lama.
- DB demo memiliki 44 migration records; dua migration PR25 additive di atas 42 migration base PR24.

## HTTP dan browser nyata

`scripts/pratama_http_smoke.py --port 8025 --periode 2026` hanya menerima loopback, mematikan proxy, memverifikasi banner/fixture sintetis sebelum POST, dan menolak redirect keluar loopback.

| Jenis | Hasil |
|---|---|
| Rumah Sakit | Formulir RS opened, credential 8 |
| Klinik | Saved/reopened 140/140 A, credential 9 |
| Puskesmas | Saved/reopened 140/140 A, credential 10 |
| Balai pengobatan | Saved/reopened 140/140 A, credential 11 |
| Praktik dokter bersama | Saved/reopened 140/140 A, credential 12 |
| Belum diverifikasi | Rejected without guessing; tidak membuat credential |

Browser Edge headless dengan profil baru dan host resolution dibatasi loopback menguji dropdown berjenjang, enam opsi faskes, kode/jenis otomatis, Jenis readonly, dan **native button submit**. Pengujian ulang finalisasi pada 23 Oktober 2026 pukul 11:24 WIB memverifikasi **Klinik dan Puskesmas masing-masing 140→136→140**, tersimpan dan dibuka kembali; identitas tidak berubah. Bukan hanya pemanggilan service atau HTTP POST buatan.

Sepuluh pemeriksaan browser finalisasi PASS: dua pemilihan faskes, empat simpan/buka ulang, akses RS, serta tiga penolakan URL silang RS/Pratama. Sebelum/sesudah tetap enam master, 12 kredensial, tujuh histori dan 44 migration records. Digest seluruh histori awal dan scope tetap identik. Bukti hanya berisi metadata fixture sintetis di `presentation-verification.json` pada direktori demo; profil browser dan database tidak masuk Git.

Audit viewport CDP: 390px form (scrollWidth 390), 360px hasil (scrollWidth 360), 1280px desktop (client/scrollWidth 1265). Tidak ada overflow horizontal halaman.
Screenshot/evidence visual disimpan di direktori demo, termasuk `form-mobile-cdp.png`, `result-mobile-cdp.png`, `result-desktop-cdp.png`, `browser-ui-score-136.png`.

Demo akhir: enam faskes, 12 kredensial sintetis, termasuk tujuh histori awal, empat Pratama lengkap dan satu draft RS baru; lima log klasifikasi sintetis. Tidak diklaim sebagai database Production 4.401/7.

## Batasan dan keamanan rilis

- C91 label pilihan skor 0 kosong: diperlihatkan secara eksplisit, tidak diisi label buatan. Angka 0 tersedia pada D91; konfirmasi label tetap diperlukan.
- Belum ada OCR/upload/verifikasi dokumen, PDF resmi/tanda tangan atau penghapusan Pratama. Isian lengkap bukan keputusan kelayakan atau dokumen resmi.
- PostgreSQL-specific locking/concurrency untuk PR25 belum diuji. Keberhasilan scratch PR24 tidak menggantikan pengujian migration PR25.
- Flag klasifikasi dan Pratama default OFF di settings utama. Tidak ada flag Production diubah.
- Sebelum deployment apa pun diperlukan proses migration/release terpisah. Runner PR24 tidak mencakup graph PR25 dan tidak boleh dijalankan dari checkout PR25 ini.
- Dua direktori scratch awal yang tidak dipakai sudah dihapus setelah verifikasi path/marker. Demo aktif dan screenshot dipertahankan.
- Tidak ada akses Neon, migration Production, perubahan Vercel/Blob, push, merge, atau deploy. Commit lokal source/test/migration/dokumentasi diotorisasi khusus pada finalisasi PR25; branch PR24 tetap pada base yang disetujui.

Panduan: [demo mentor](PR25-DEMO-PRATAMA.md), [mapping workbook lengkap](PR25-MAPPING-PRATAMA.md).
