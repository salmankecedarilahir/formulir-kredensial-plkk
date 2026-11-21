# Gerbang release ekspor nasional — audit 21 November 2026

Status: BLOCKED — RELEASE GATE. Dokumen ini tidak mengizinkan merge, deployment, migrasi atau perubahan Production. HEAD audit: 56437a4. Rilis awal wajib MONITORING_EKSPOR_AKTIF=False; aktivasi memerlukan gerbang terpisah.

## Bukti dan blocker

- Push/PR ditahan: Vercel project formulir-kredensial-demo memiliki deployment Preview Git sebelumnya; DATABASE_URL dan BLOB_READ_WRITE_TOKEN masing-masing satu entri dengan target Production, Preview dan Development. Preview berpotensi menulis data nyata melalui aplikasi, walaupun tidak ditemukan workflow Actions dan migrasi tidak dijalankan oleh konfigurasi repository. Isolasi atau pencegahan Preview harus dibuktikan sebelum push; jangan mengubah environment Production sebagai jalan pintas.
- Neon project flat-sun-02295816, branch primary/default main br-mute-river-b8gynxkn; free_v3, history_retention_seconds 21600 (enam jam), snapshots API kosong. Ada branch backup lama 16 November, tidak membuktikan pemulihan terkini. Jangan membuat branch salinan, dump atau restore tanpa persetujuan. Operator harus memverifikasi titik pemulihan yang masih tersedia, metode restore dan bukti uji pemulihan terisolasi yang telah disetujui, akses, waktu/RPO/RTO, dan referensinya sebelum deployment. Pemulihan database tidak memulihkan Blob; nilai kesiapan Blob secara terpisah. Free plan dapat membatasi jendela oleh volume perubahan; konfirmasi kondisi aktual.
- GitHub API melaporkan nol workflow Actions. CI hijau belum ada; tentukan dan jalankan checks yang diwajibkan sebelum merge.
- Penggunaan Vercel terkini belum diverifikasi; baseline historis bukan angka terkini. Operator harus memeriksa storage, operasi, transfer dan CPU beserta proyeksi dampak upload cabang sebelum release.

## Review migrasi monitoring

- 0003 bergantung pada monitoring.0002 dan user model: membuat LogEksporMonitoring, SlotEksporMonitoring, EksporMonitoring dan BagianEksporMonitoring. Indeks waktu audit, ekspor_id, berakhir dan FK; constraint unik (ekspor, nomor); klaim dan ekspor_id nullable; JSON rencana/filter dan rincian; defaults Python untuk UUID, waktu, rincian. Permission ekspor_nasional dibuat melalui post_migrate, tidak ada assignment ke user/group dalam migrasi. Akun superuser Django tetap harus memiliki permission eksplisit pada pemeriksaan ekspor.
- 0004 bergantung pada 0003: SlotGlobalEkspor, primary key nomor, lease default now, klaim nullable.
- 0005 bergantung pada 0004 dan user model: KuotaAkunEkspor dan KuotaInventarisEkspor, one-to-one dengan cascade, request/byte default nol dan lease akun default now. Tidak ada backfill data pengajuan.
- Total tujuh tabel baru, tanpa ALTER tabel pengajuan atau dokumen. FK dan pembuatan permission/content type masih mengambil lock metadata pada tabel terkait; Django PostgreSQL menjalankan migrasi atomik bila didukung. Durasi dan dampak lock pada beban aktual belum diukur. Review migrate --plan pada target yang terverifikasi serta jadwal, lock timeout dan observabilitas oleh operator; jangan jalankan di Production sebelum persetujuan. Kode lama biasanya kompatibel dengan tabel tambahan tetapi validasi deployment/schema tetap wajib.
- Reverse menghapus tabel dan data inventaris, kuota serta audit; jangan reverse sebagai rollback rutin. Bila migrasi berhasil tetapi deployment gagal, rollback aplikasi dan pertahankan schema; pertimbangkan penulisan baru, audit dan kompatibilitas. Bila migrasi gagal, hentikan, periksa django_migrations dan transaksi/lock sebelum memutuskan forward fix; jangan mengasumsikan status atau menjalankan ulang secara buta.

## Cleanup dan retensi

- Inventaris berlaku dua jam; command bersihkan_inventaris_ekspor menghapus inventaris kedaluwarsa dalam batch 100 beserta bagian/kuota terkait, mempertahankan audit; transaksi dan pengecekan masa berlaku digunakan. Lease global 65 detik, kuota akun jendela dua jam; baris akun tetap sampai akun dihapus. Tidak ada scheduler dalam repository. Kegagalan cleanup membutuhkan alert, retry idempotent dan pemantauan pertumbuhan; command tidak otomatis menghapus audit. Tentukan operator dan jadwal, serta verifikasi interaksi unduhan aktif pada lingkungan terisolasi.
- Pemilik data menentukan retensi audit, perlindungan dan penghapusan. Scheduler dan keputusan retensi adalah gerbang flag ON; flag OFF menghindari job baru, tetapi data existing tetap perlu pengelolaan.

## Runbook operator

1. Sebelum merge: tinjau diff dan konfigurasi Preview yang aman; buktikan backup/restore dan Blob; pastikan CI yang benar berjalan hijau; tinjau plan migrasi; periksa kapasitas dan domain/DNS secara read-only; siapkan persetujuan terpisah dan penanggung jawab. Pastikan flag Production OFF berdasarkan konfigurasi efektif, bukan asumsi.
2. Setelah persetujuan khusus: merge terkontrol, pantau build Vercel. Jalankan migrasi hanya dengan prosedur dan target yang diverifikasi serta disetujui; urutan 0003, 0004, 0005. Verifikasi schema dan catatan migrasi; hentikan jika berbeda dari plan.
3. Setelah deploy: flag OFF; akses langsung endpoint ekspor ditolak; verifikasi monitoring dan error secara non-destruktif. Simpan formulir/upload adalah operasi tulis: lakukan hanya dengan persetujuan terpisah dan fixture yang disetujui, jangan menulis data nyata sebagai smoke test. Pantau error, kapasitas, dan tidak berubahnya data historis dengan metode yang disetujui.
4. Rollback aplikasi ke deployment yang disetujui; flag tetap OFF. Rollback kode tidak membatalkan database. Pertahankan tabel baru/audit, evaluasi perubahan data setelah migrasi dan dampak restore sebelum tindakan pemulihan. Jangan reverse atau restore Production tanpa persetujuan terpisah.
5. Flag ON: perlu persetujuan pemilik data, penetapan izin eksplisit tanpa pemberian otomatis, scheduler tervalidasi, retensi, kapasitas, penanganan PARSIAL dan buffering Vercel. Tidak ada aktivasi dalam release awal.

Referensi: https://neon.com/blog/new-usage-based-pricing ; https://neon.com/blog/announcing-point-in-time-restore ; https://vercel.com/docs/vercel-blob/usage-and-pricing .

## Hasil regresi lokal HEAD 56437a4

- Django check: lulus; makemigrations --check --dry-run: tidak ada perubahan; node --check dan git diff --check: lulus.
- SQLite apps.monitoring + apps.documents: 396 tes total, 381 lulus, 15 skip, 286,827 detik. Skip mencakup browser opt-in, PostgreSQL, OCR dan pengujian khusus OS. Pesan error yang disimulasikan oleh tes bukan kegagalan suite.
- Browser opt-in: 4 dari 5 lulus dalam run pertama, satu error karena psutil tidak tersedia. Setelah memasang psutil 7.2.2 di storage/release-test-deps, tes RSS 1/10/20 MiB yang gagal diulang dan lulus (10,132 detik). Gzip, chunked, Content-Length, ZIP dan hash termasuk empat tes yang lulus pertama. Ini hasil lokal, bukan runtime Production.
- PostgreSQL tidak dijalankan: psql/pg_ctl/initdb tidak tersedia dan daemon Docker tidak berjalan. Hasil runtime Vercel dan PostgreSQL pada dokumen rencana sebelumnya adalah historis, bukan hasil baru.
- Vercel CLI usage gagal dengan Costs not found (404); cron list melaporkan tidak ada cron. Tidak ada workflow GitHub Actions berdasarkan API repository. Tidak ada PR untuk branch ini pada saat pemeriksaan.
