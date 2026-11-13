# Deploy Kredensial PLKK ke VPS (mode privat)

Status dokumen: **persiapan**. Berkas konfigurasi dan skrip di `deploy/vps/` sudah diuji di Linux lokal (WSL, Python 3.12, PostgreSQL 16,
tesserocr). **Belum ada yang dipasang di VPS.** Setiap langkah yang menyentuh VPS memerlukan persetujuan terpisah dari pemilik.
Migrasi data Production (Neon + Vercel Blob) dibahas di [MIGRASI-DATA-VPS.md](MIGRASI-DATA-VPS.md).

## 1. Arsitektur

```
Peramban -- tunnel SSH --> Nginx 127.0.0.1:8443 (TLS self-signed, /static, /media -> 404)
                                  |  unix socket /run/plkk/plkk.sock (hanya Nginx yang dapat tersambung)
                                  v
                           Gunicorn (systemd: plkk.service, user plkk) -> Django (DJANGO_LINGKUNGAN=vps)
                                  |-- PostgreSQL lokal (unix socket, peer auth, tanpa password)
                                  `-- /var/lib/plkk/storage (dokumen, 0700, hanya dibaca lewat view aplikasi)
```

Tidak ada port publik yang dibuka, dan Nginx existing di VPS tidak diubah: PLKK hanya menambah satu berkas di `conf.d/` yang mendengarkan di
loopback, tanpa `default_server`, dan semua nama globalnya diawali `plkk_`.

| Jalur | Isi | Pemilik / mode |
|---|---|---|
| `/opt/plkk/app` | checkout Git (kode) | pengguna deploy, dibaca `plkk` |
| `/opt/plkk/venv` | virtualenv Python 3.12 (`requirements-vps.txt`) | pengguna deploy |
| `/opt/plkk/static` | hasil `collectstatic` (`DJANGO_STATIC_ROOT`), disajikan Nginx | dapat dibaca Nginx |
| `/var/lib/plkk/storage` | dokumen (`DJANGO_MEDIA_ROOT`) | `plkk`, 0700 (`StateDirectory`) |
| `/etc/plkk/plkk.env` | environment + rahasia | `root:plkk`, 0640 |
| `/run/plkk/plkk.sock` | socket Gunicorn | `plkk:<grup Nginx>`, 0770 |
| `/var/backups/plkk/{pg,dokumen}` | backup | `plkk`, 0700 |

## 2. Berkas di repository

| Berkas | Fungsi |
|---|---|
| `requirements-vps.txt` | `requirements.txt` + `gunicorn==26.2.0` (dipisah agar build Vercel tidak berubah) |
| `deploy/vps/gunicorn.conf.py` | unix socket, 2 worker `sync`, timeout 180 s, daur ulang worker, log akses tanpa query string |
| `deploy/vps/plkk.env.example` | contoh `/etc/plkk/plkk.env` tanpa rahasia (nilai `GANTI-...`) |
| `deploy/vps/nginx/plkk-private.conf` | Nginx privat (loopback 8443), header klien ditimpa, `/media/` 404 |
| `deploy/vps/systemd/plkk.service` | service Gunicorn dengan pengerasan + batas memori |
| `deploy/vps/systemd/plkk-backup.{service,timer}` | backup harian database lalu dokumen (tidak aktif sampai diaktifkan) |
| `deploy/vps/scripts/audit-readonly.sh` | audit VPS baca-saja (dijalankan pemilik) |
| `deploy/vps/scripts/backup-postgres.sh` | `pg_dump` + SHA-256 + jumlah baris + uji baca; tidak pernah menghapus/menimpa |
| `deploy/vps/scripts/backup-dokumen.sh` | arsip folder dokumen + manifest SHA-256 per berkas; tidak pernah menghapus/menimpa |
| `deploy/vps/scripts/restore-postgres.sh` | restore HANYA ke database baru, verifikasi SHA-256, bandingkan jumlah baris |
| `deploy/vps/sql/jumlah-baris.sql` | jumlah baris eksak per tabel (baca-saja) |
| `apps/documents/management/commands/salin_blob_ke_filesystem.py` | salin Blob -> filesystem + verifikasi (lihat MIGRASI-DATA-VPS.md) |
| `apps/kredensial/management/commands/laporan_pemilik_browser.py` | jumlah kredensial yang terikat cookie browser (hanya angka) |

## 3. Mode `DJANGO_LINGKUNGAN=vps` dan pagar pengamannya

Dengan `DJANGO_LINGKUNGAN=vps`, `config/settings.py` mengubah default dan **menolak start** (`ImproperlyConfigured`) bila konfigurasi berbahaya.
Perilaku localhost dan Vercel tidak berubah (variabel kosong = perilaku lama; diuji di `apps/core/tests/test_vps_settings.py`).

| Aspek | Perilaku di mode vps |
|---|---|
| `DEBUG` | default mati; `DJANGO_DEBUG=True` **ditolak** |
| `DJANGO_SECRET_KEY` | wajib, minimal 50 karakter, bukan `django-insecure...` |
| `DJANGO_ALLOWED_HOSTS` | wajib diisi eksplisit; `*` ditolak |
| `CSRF_TRUSTED_ORIGINS` | hanya `https://...` |
| Cookie sesi/CSRF | `Secure` wajib (mematikannya ditolak) |
| Proxy HTTPS | `SECURE_PROXY_SSL_HEADER` aktif (Nginx menetapkan `X-Forwarded-Proto https` sendiri) |
| Database | wajib PostgreSQL; host harus lokal (`""`, `localhost`, `127.0.0.1`, `::1`, atau jalur socket `/...`). Host jauh (mis. Neon) ditolak kecuali `DJANGO_IZINKAN_DB_REMOTE=1` |
| Dokumen | `DOKUMEN_STORAGE=filesystem` wajib (aplikasi di VPS tidak boleh menyentuh Vercel Blob); `DJANGO_MEDIA_ROOT` wajib, absolut, di luar folder kode |
| Static | `DJANGO_STATIC_ROOT` (absolut bila diisi) |
| OCR | default `OCR_ENGINE=tesserocr`, `OCR_BATAS_WAKTU_TOTAL_DETIK=150` (< timeout Gunicorn 180 < timeout Nginx 190) |
| Alamat klien (pembatas PIN) | default `DJANGO_IP_KLIEN_HEADER=X-Real-IP` (lihat bagian 4) |
| Login | **tidak diubah**: `AUTH_WAJIB` tetap mengikuti env (contoh env: `False`). Mengaktifkan login = keputusan pemilik |

## 4. Keamanan alamat klien (pembatas percobaan PIN hapus draft)

Rantainya, dan setiap mata rantainya diuji:

1. **Nginx menimpa** `X-Real-IP` dan `X-Forwarded-For` dengan `$remote_addr`. Jangan pernah memakai `$proxy_add_x_forwarded_for`, yang
   menambah ke header buatan klien (`apps/core/tests/test_deploy_vps_berkas.py` menjaga ini).
2. **Gunicorn hanya mendengarkan unix socket** (`gunicorn.conf.py`). Socket berada di `/run/plkk` (0750) dengan mode 0770, jadi hanya
   proses dengan grup Nginx yang dapat tersambung. Lewat unix socket `REMOTE_ADDR` bernilai kosong (dibuktikan di Linux).
3. **`apps.kredensial.pin.alamat_klien`** pada mode vps hanya membaca `X-Real-IP`, dan hanya bila sambungan datang dari proxy lokal
   (`REMOTE_ADDR` kosong/loopback). Sambungan dari alamat lain memakai alamat sambungan itu sendiri. `X-Forwarded-For` tidak pernah dipakai.
   Hasilnya, klien tidak dapat berganti "identitas" untuk menghindari batas per klien. Batas global 20 percobaan per 15 menit tetap berlaku.

## 5. Langkah setup VPS privat (BELUM dijalankan; butuh persetujuan)

0. **Audit baca-saja** oleh pemilik: `bash deploy/vps/scripts/audit-readonly.sh` (opsional `--sudo`, memakai `sudo -n`, tidak meminta
   password). Tentukan dari hasilnya: grup worker Nginx (isi `Group=` di `plkk.service`), port 8443 bebas, RAM/swap cukup, folder
   `/opt/plkk` dan user `plkk` belum ada.
1. Pengguna dan folder:
   `sudo adduser --system --group --home /var/lib/plkk --no-create-home plkk`;
   `sudo install -d -o <deploy> /opt/plkk /opt/plkk/static`; `sudo install -d -o plkk -g plkk -m 0700 /var/backups/plkk`;
   `sudo install -d -m 0750 -g plkk /etc/plkk`.
2. Paket (bila belum ada): `python3.12 python3.12-venv postgresql postgresql-client nginx`. tesserocr **tidak** butuh paket sistem
   (wheel membawa libtesseract 5.5.1; data bahasa di `apps/ocr/tessdata`).
3. Kode: `git clone` ke `/opt/plkk/app` (checkout commit yang disetujui), `python3.12 -m venv /opt/plkk/venv`,
   `/opt/plkk/venv/bin/pip install -r /opt/plkk/app/requirements-vps.txt`.
4. PostgreSQL (peer auth lewat unix socket, tanpa password):
   `sudo -u postgres createuser plkk` dan `sudo -u postgres createdb -O plkk plkk_kredensial`.
5. Environment: salin `deploy/vps/plkk.env.example` ke `/etc/plkk/plkk.env` (`root:plkk`, 0640) lalu isi `DJANGO_SECRET_KEY` di server.
   Saklar fitur disamakan dengan Production lama (dibaca pemilik). Jangan mengisi `BLOB_READ_WRITE_TOKEN` di berkas ini.
6. Migrasi dan static (sebagai `plkk`, dengan env tersebut):
   `sudo -u plkk bash -c 'set -a; . /etc/plkk/plkk.env; set +a; cd /opt/plkk/app && /opt/plkk/venv/bin/python manage.py check --deploy'`,
   lalu dengan cara yang sama `migrate` dan `collectstatic --noinput` (folder static harus dapat ditulis pengguna yang menjalankannya). `check --deploy` hanya boleh memunculkan W004 (HSTS) dan W008 (redirect HTTPS),
   yang memang ditangani pada tahap publik.
7. Sertifikat self-signed untuk uji privat:
   `sudo install -d -m 0750 /etc/ssl/plkk` lalu
   `sudo openssl req -x509 -newkey rsa:2048 -nodes -days 90 -subj /CN=localhost -keyout /etc/ssl/plkk/plkk-privat.key -out /etc/ssl/plkk/plkk-privat.crt`.
8. systemd: salin `plkk.service` ke `/etc/systemd/system/`, sesuaikan `Group=`, lalu `systemctl daemon-reload`, `systemctl start plkk`
   (belum `enable` sampai uji lulus), dan periksa `journalctl -u plkk -n 50`.
9. Nginx: salin `plkk-private.conf` ke `/etc/nginx/conf.d/`, jalankan **`sudo nginx -t`**, dan reload hanya bila lulus.
   Konfigurasi situs lain tidak diubah.
10. Akses dari laptop: `ssh -L 8443:127.0.0.1:8443 <user>@<vps>`, lalu buka `https://localhost:8443`.
    `DJANGO_ALLOWED_HOSTS=localhost` dan `CSRF_TRUSTED_ORIGINS=https://localhost:8443`.

## 6. OCR di Linux

- Engine `tesserocr==2.11.0` (wheel manylinux, libtesseract 5.5.1) dengan data bahasa `ind` + `eng` dari `apps/ocr/tessdata`.
- Diuji di Linux dengan dokumen fiktif: PDF digital, PDF scan, JPG, PNG, absensi multi-halaman, batas waktu, berkas rusak, dan tidak ada
  isi dokumen di log. Hasil terukur dicatat di laporan pengujian PR.
- Satu worker memproses satu dokumen pada satu waktu (`sync`). `MemoryHigh`/`MemoryMax` di `plkk.service` adalah titik awal dan
  disesuaikan setelah audit RAM VPS.

## 7. Logging

- Django (`DEBUG=False`) dan Gunicorn menulis ke stdout/stderr, ditangkap journald: `journalctl -u plkk`.
- Log akses Gunicorn dan Nginx **tanpa query string, User-Agent, dan Referer**. Isi dokumen tidak pernah dicatat.
- Nginx: `/var/log/nginx/plkk-access.log` dan `plkk-error.log` (rotasi mengikuti logrotate Nginx bawaan).

## 8. Backup dan restore

- `plkk-backup.service` menjalankan **database dulu, lalu dokumen**. Unggahan menulis berkas sebelum barisnya, sehingga setiap berkas yang
  dirujuk dump sudah ada di arsip. Pengecualian: draft yang dihapus di antara kedua langkah; untuk migrasi/cutover, aplikasi dihentikan dulu.
- Hasil: `/var/backups/plkk/pg/<db>-<stempel>.dump` (+ `.sha256`, `.baris.txt`) dan
  `/var/backups/plkk/dokumen/storage-<stempel>.tar.gz` (+ `.tar.gz.sha256`, manifest `.sha256` per berkas). Semua mode 0600.
- Skrip **tidak pernah menghapus atau menimpa** backup. Pemangkasan dilakukan manual setelah memastikan salinan di luar server ada, mis.
  `find /var/backups/plkk -name '*.dump' -mtime +30 -print` (tinjau dulu, baru hapus secara sadar).
- **Salinan di luar server** (wajib sebelum data nyata ada): media terenkripsi milik pemilik, tidak di Git dan tidak di layanan publik.
- Aktifkan timer hanya setelah uji restore berhasil: `systemctl enable --now plkk-backup.timer`.

**Restore (latihan atau pemulihan), tidak pernah menimpa database aktif:**

1. `deploy/vps/scripts/restore-postgres.sh <berkas.dump> plkk_restore_<tanggal>`: memverifikasi SHA-256, menolak bila database tujuan
   sudah ada, restore dalam satu transaksi, lalu membandingkan jumlah baris dengan `.baris.txt`. Hasilnya gagal-tertutup:
   exit 0 = jumlah sama; exit 3 = hitungan kosong; exit 4 = jumlah berbeda (database baru dibiarkan untuk diperiksa, jangan dipakai).
   Penghitung memakai `\gexec` milik psql, sehingga tidak bergantung pada PostgreSQL dengan libxml.
2. Dokumen: ekstrak arsip ke folder BARU, `sha256sum -c storage-<stempel>.sha256` di folder itu, lalu
   `manage.py salin_blob_ke_filesystem --mode verifikasi --tujuan <folder>` dengan `DB_NAME` = database hasil restore. Perintah ini
   mencocokkan setiap berkas dengan `sha256`/`ukuran_byte` di database.
3. Pergantian ke hasil restore (manual, sadar): `systemctl stop plkk`, ganti nama database lama menjadi `..._lama_<tanggal>`
   (`ALTER DATABASE ... RENAME TO ...`), lalu ganti nama hasil restore menjadi `plkk_kredensial`; lakukan hal yang sama untuk folder dokumen
   (`mv`, bukan salin-timpa), lalu `systemctl start plkk`. Database dan folder lama disimpan sampai pemilik memutuskan.

## 9. Pembaruan kode dan rollback kode

1. Backup (bagian 8).
2. `git fetch` dan checkout **commit/tag yang disetujui** di `/opt/plkk/app`.
3. `pip install -r requirements-vps.txt`, `manage.py migrate --plan` (tinjau), `migrate`, `collectstatic --noinput`, `check --deploy`.
4. `systemctl restart plkk` lalu uji smoke.

Rollback kode = checkout commit sebelumnya + `systemctl restart plkk`. Bila pembaruan menjalankan migrasi database yang tidak kompatibel
mundur, rollback kode juga memerlukan restore database dari backup langkah 1 (bagian 8), bukan sekadar checkout.

## 10. Checklist uji privat (sebelum data nyata)

- [ ] `audit-readonly.sh` ditinjau; grup Nginx, port, RAM, disk, swap jelas; tidak ada benturan folder/user.
- [ ] `check --deploy` hanya W004/W008; `systemctl status plkk` aktif; `nginx -t` lulus.
- [ ] Lewat tunnel: dashboard 200, static termuat, `/media/...` 404, POST tanpa CSRF 403, Host asing 400.
- [ ] Alur RS, Pratama, dan PLKB dengan data fiktif: buat draft, upload, OCR scan, PDF, export berlampiran, PDF bertanda tangan.
- [ ] Kepemilikan browser: kredensial browser A 404 dari browser B (bila saklar hidup).
- [ ] Uji header palsu: `X-Forwarded-For` acak tidak mengubah hitungan percobaan PIN.
- [ ] Backup lalu restore ke database baru, jumlah baris sama, dokumen terverifikasi.
- [ ] Pengukuran RAM saat OCR paralel 2 worker; sesuaikan `MemoryMax`/`GUNICORN_WORKERS`.

## 11. Yang BELUM diuji (harus diuji di VPS privat)

- Runtime Nginx dan systemd sungguhan (di lokal hanya dicek secara statis; Gunicorn dan unix socket diuji di Linux).
- Kinerja dan memori pada spesifikasi VPS yang sebenarnya, bersama aplikasi lain yang sudah berjalan di sana.
- Restore dump dari Neon (versi server PostgreSQL Neon harus dicek; `pg_dump` klien harus versi yang sama atau lebih baru).
