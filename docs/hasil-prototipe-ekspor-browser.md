# Hasil eksperimen browser sintetis

> Catatan historis: eksperimen awal di bawah dipertahankan. Pengujian implementasi end-to-end sekarang ada pada
> `apps/monitoring/tests/test_ekspor_browser.py` dan menguji ZIP yang benar-benar diekstrak serta RSS proses.

Status: **belum membuktikan kelayakan atau ketidaklayakan ekspor browser end-to-end**. Tidak ada fitur ekspor aplikasi yang diimplementasikan. Rancangan worker pada `desain-ekspor-nasional.md` tetap salah satu alternatif, bukan keputusan bahwa browser mustahil.

## Percobaan lokal

`scripts/prototipe_browser_sintetis.py` memakai HTTP loopback, byte sintetis, Chromium headless dan heap JavaScript V8 dibatasi 64 MiB. Browser mengunduh satu per satu, melakukan SHA-256, mencoba ulang sekali, menghitung sukses/gagal, dan menggabungkan Blob di memori. Tidak ada data, database, kredensial, jaringan Vercel atau Blob Production. Pengukuran heap `performance.memory.usedJSHeapSize` **bukan** peak RSS proses browser: tidak mencakup seluruh memori native, Blob, page cache, atau memori sistem. Membatasi V8 bukan berarti seluruh browser dibatasi 64 MiB.

Hasil satu run pada Chromium 156.0.8078.4 di Windows:

| Berkas sintetis | Berhasil / gagal | Percobaan ulang | Waktu browser | Heap JS puncak teramati |
|---|---:|---:|---:|---:|
| 1 × 1 MiB | 1 / 0 | 0 | 33 ms | 2.1 MB |
| 20 × 1 MiB | 20 / 0 | 0 | 522 ms | 22.1 MB |
| 200 × 256 KiB | 198 / 2 | 3 | 2048 ms | 29.3 MB |
| 1 × 10 MiB | 1 / 0 | 0 | 86 ms | 11.5 MB |

Pada kasus 200 file satu respons 503 sementara berhasil pada retry; satu 503 permanen dan satu timeout tetap gagal setelah retry. Hash tiap file yang diterima cocok dengan byte sumber, dan sukses + gagal sama dengan 200. Waktu loopback bukan estimasi latensi nasional. Kasus ini **bukan 200 pengajuan dengan data model**. Eksperimen tidak menghasilkan ZIP, manifest arsip atau endpoint aplikasi; tidak menguji resume setelah halaman tertutup, checksum sumber Blob nyata, database, keamanan, atau Vercel. File 10 MiB mendekati default dokumen biasa; PDF bertanda tangan default dapat mencapai 20 MiB. Ukuran konfigurasi deployment aktual tidak diverifikasi.

Eksperimen terpisah menggunakan klien Blob sintetis dan `tracemalloc`: `PenyimpananBlobPrivat.open()` atas file 20 MiB menghasilkan puncak alokasi Python 20.972.825 byte, sebelum pembacaan oleh pemanggil. Ini mengonfirmasi adapter saat ini mematerialisasi setidaknya satu file utuh; bukan pengukuran RSS total atau runtime Vercel. Dokumentasi SDK terbaru menyebut `stream_blob` untuk streaming, tetapi paket yang terpasang pada proyek (`vercel==0.11.6`) tidak memilikinya. Upgrade tidak bisa disimpulkan aman karena proyek bergantung pada `BlobClient` yang berubah pada versi lain; perlu adapter baru, pin yang diuji dan tes regresi storage.

Dokumentasi Vercel menyatakan respons nonstreaming maksimal 4,5 MB; streaming dikecualikan dari batas ukuran respons tetapi durasi pengiriman tetap dihitung. `vercel.json` proyek menetapkan durasi 60 detik. Performa streaming WSGI Django yang sebenarnya di deployment belum diuji. Referensi: https://vercel.com/docs/functions/limitations dan https://vercel.com/docs/vercel-blob/python-sdk-reference .

## VPS

Worktree persiapan VPS `C:\Games\formulir_kredensial-vps` berisi `docs/DEPLOY-VPS.md`, yang menyatakan belum ada instalasi di VPS dan bahwa audit RAM serta layanan sesungguhnya belum dilakukan. Konfigurasi persiapan itu mewajibkan filesystem lokal dan secara default menolak Neon remote, sehingga bukan worker siap pakai yang dapat langsung membaca Production. Tidak ada SSH, perubahan layanan, atau pemeriksaan server yang dilakukan. Ketersediaan VPS, ruang disk, kapasitas dan konektivitas belum diketahui.

## Pekerjaan minimum sebelum memilih atau merilis

1. Uji ZIP sungguhan yang dibagi berdasarkan batas byte/jumlah, termasuk ekstraksi, hash dan manifest, serta pengukuran RSS seluruh proses browser di perangkat target dan penanganan kehabisan memori/disk.
2. Uji transport streaming Blob privat yang kompatibel dengan aplikasi dan Vercel dengan storage uji terisolasi, termasuk file 20 MiB, pemutusan, timeout, backpressure, peak RSS dan auth/CSRF. Jangan mengubah Production untuk pengujian.
3. Implementasikan inventaris dan serialisasi lengkap seluruh model dengan izin eksplisit, audit, isolasi job, filter, retry, rekonsiliasi, dan data soft-delete sesuai kebijakan; uji integrasi SQLite dan PostgreSQL. Browser tetap memungkinkan, tetapi belum ada bukti bahwa rancangan lengkap aman dan memenuhi semua syarat.
4. Jika browser gagal uji yang terukur, minta operator memeriksa VPS secara baca-saja: RAM/disk bebas dan batas layanan, akses jaringan privat dan cara otorisasi yang disetujui. Jangan menganggap worker atau gateway sudah tersedia.

Tidak ada batas paket yang disetujui atau divalidasi untuk Production; hasil 20–50 MiB di satu mesin tidak menetapkan batas aman.
