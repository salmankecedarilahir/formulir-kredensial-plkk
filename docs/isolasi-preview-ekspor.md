# Rencana isolasi Preview sebelum push — 21 November 2026

Status: USULAN, BELUM DITERAPKAN. Tidak ada persetujuan untuk mengubah konfigurasi cloud, push, PR, merge atau deploy dalam dokumen ini.

## Temuan read-only

- Dua proyek Vercel terhubung ke repository GitHub yang sama dan keduanya memiliki branch Production `main`: `formulir-kredensial-demo` dan `plkk-demo-pratama`. Deployment Preview pernah dibuat di keduanya. Pemeriksaan ini mencakup proyek yang terlihat pada tim Vercel saat ini; integrasi pada akun/tim lain belum dibuktikan.
- Pada proyek pertama, `DATABASE_URL` dan `BLOB_READ_WRITE_TOKEN` masing-masing satu entri terenkripsi untuk Production, Preview dan Development. Identitas resource Neon Production adalah `flat-sun-02295816`; store Blob terhubung proyek pertama adalah `formulir-kredensial-demo`. Scope bersama membuktikan eksposur credential yang sama, bukan identitas hasil inspeksi isi secret.
- Pada proyek kedua, `BLOB_READ_WRITE_TOKEN` juga memiliki scope Production, Preview dan Development; identitas store dari nilai token belum diverifikasi. Tidak ada `DATABASE_URL` dalam daftar env proyek kedua; jangan simpulkan bahwa seluruh jalur koneksi/resource sudah terisolasi.
- Keduanya mengonfigurasi Vercel Authentication `all_except_custom_domains`; bypass otomatis tersedia pada proyek pertama. Perlindungan akses bukan isolasi resource, dan cakupan domain kustom/bypass perlu pemeriksaan operator. Tidak ada request tulis ke Preview lama.
- Project build/install/ignore command disetel null; `vercel.json` memilih framework Django dan hanya mengecualikan `feat/formulir-plkb`, bukan branch ekspor. Log build Preview pertama yang diperiksa tidak memuat `manage.py migrate` atau `manage.py seed`, dan memuat collectstatic serta requirements; ini bukan bukti bahwa seluruh startup/versi Preview bebas efek samping. Tidak ada workflow Actions yang sudah terdaftar.

## Evaluasi opsi

A. Ignored Build Step Vercel preset `Only build production` pada kedua proyek yang terhubung: kontrol di proyek sebelum push, tidak mengubah env atau domain dan tidak menyebarkan deployment. Dampak: semua build Preview otomatis pada kedua proyek dihentikan sementara, termasuk branch lain; Production tetap diizinkan menurut perilaku preset. Vercel menyatakan build yang diabaikan dibatalkan pada langkah build dan masih dapat dihitung sebagai deployment. Tidak mencabut credential dari Preview lama dan tidak mencegah deploy manual. Ini opsi konservatif yang dipilih jika operator menerima dampaknya.

B. `git.deploymentEnabled` dengan `"feat/ekspor-nasional": false` di `vercel.json`: berdampak lebih sempit dan didokumentasikan mencegah deployment pada commit branch, tetapi saat ini aturan belum ada. Bukti yang tersedia belum memastikan penanganan push pertama dengan beberapa commit dan event pembukaan PR di kedua proyek; jangan menyatakannya cukup tanpa verifikasi. Tidak ada perubahan vercel.json dibuat.

C. Resource Neon/Blob sintetis khusus Preview: perlu membuktikan setiap scope dan kedua proyek serta menghindari pengubahan scope Production. Lebih banyak perubahan, tidak dipilih untuk gerbang push ini.

## Tindakan yang memerlukan persetujuan eksplisit

1. Sebelum mengubah: operator meninjau ulang kedua project ID, branch Production, nilai Ignore Build Step saat ini dan seluruh proyek/integrasi lain yang bisa menerima event Git. Catat baseline untuk rollback.
2. Hanya setelah persetujuan terpisah: pilih preset `Only build production` di Settings > Build and Deployment > Ignored Build Step pada **kedua** proyek. Jangan mengubah env, authentication, domain, database atau Blob. Jangan membuat deployment secara manual.
3. Baca kembali konfigurasi tersimpan dan buktikan proyek serta targetnya. Tentukan secara independen apakah event PR dari repository ini selalu bertarget Preview dan apakah integrasi lain dapat membuat deployment. Jika tidak dapat dibuktikan, tetap STOP sebelum push/PR dan minta konfirmasi penyedia atau operator; tidak melakukan push sebagai eksperimen pada Production.
4. Setelah keamanan dibuktikan dan izin yang dibutuhkan tersedia, push branch dan buka Draft PR; periksa status event/deployment dan CI. Jika ada deployment tak terduga, hentikan, jangan kirim request, laporkan operator. Preview lama tetap berisiko bila diakses dengan izin yang ada.
5. Setelah alasan pembatasan selesai, kembalikan setting kedua proyek ke nilai baseline hanya melalui persetujuan terpisah; jangan menganggap rollback pengaturan aman tanpa memeriksa dampak Preview.

Dokumentasi: https://vercel.com/docs/project-configuration/project-settings ; https://vercel.com/docs/project-configuration/git-configuration ; https://vercel.com/docs/deployment-protection .

## Metadata Blob tambahan

Daftar store tim menunjukkan `plkk-demo-blob` (0 B, 0 objek saat diperiksa) terhubung ke `plkk-demo-pratama`, sedangkan `formulir-kredensial-demo` (650,44 MB, 801 objek) terhubung ke proyek pertama. Ini adalah metadata koneksi store, bukan pembuktian bahwa setiap token terenkripsi efektif menunjuk ke store tersebut. Ukuran store bukan angka GB-month atau sisa kuota billing.

## Validasi CI lokal

- Workflow `.github/workflows/export-regression.yml` disiapkan untuk PR ke main dan push branch fitur, dengan service PostgreSQL 17 sementara, DATABASE_URL kosong, DB_HOST loopback, storage filesystem, flag ekspor default OFF dan tanpa secret atau langkah deploy. Suite monitoring mencakup otorisasi/flag, audit, kuota dan cutoff; browser opt-in tidak disertakan.
- YAML diparse dan struktur isolasinya diperiksa; Django check, makemigrations --check dan node --check lulus. Cluster lokal baru pada 127.0.0.1:55489 dibuat terpisah; tes PostgreSQL apps.monitoring dan apps.documents: 396 total, 387 lulus, 9 skip, 656,057 detik, tanpa kegagalan. Ini menjalankan perintah yang setara, bukan workflow GitHub Actions atau container Linux yang sesungguhnya.
- GitHub belum memiliki workflow terdaftar; status CI di GitHub belum diketahui. PR dan push tetap diblokir sampai kedua integrasi Preview dan seluruh penerima event diverifikasi aman.
