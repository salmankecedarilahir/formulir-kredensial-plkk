"""Konfigurasi Gunicorn untuk VPS (dipakai: gunicorn --config deploy/vps/gunicorn.conf.py config.wsgi:application).

Semua nilai dapat disetel lewat environment (EnvironmentFile systemd, /etc/plkk/plkk.env); default aman untuk VPS kecil.
Gunicorn mendengarkan HANYA unix socket: tidak ada port TCP yang terbuka, sehingga header X-Real-IP yang dipasang Nginx
tidak dapat dipalsukan dari jaringan (lihat apps.kredensial.pin.alamat_klien).
"""

import os

proc_name = "plkk"
bind = os.environ.get("GUNICORN_BIND", "unix:/run/plkk/plkk.sock")
umask = 0o007  # socket dapat diakses pemilik + grup Nginx saja

# Worker "sync" (satu permintaan per proses): OCR (tesserocr) dan pembuatan PDF memakai CPU/RAM sendiri-sendiri dan library
# Tesseract tidak dirancang untuk dipakai bersama antar thread. 2 worker cocok untuk VPS 2-4 GB; naikkan setelah ukur RAM.
workers = int(os.environ.get("GUNICORN_WORKERS", "2"))
worker_class = "sync"
threads = 1

# OCR satu dokumen dibatasi OCR_BATAS_WAKTU_TOTAL_DETIK=150 (config.settings, mode vps); timeout worker sedikit di atasnya
# agar OCR berhenti dengan pesan jelas lebih dulu daripada worker dimatikan paksa.
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "180"))
graceful_timeout = 30

# Daur ulang worker berkala: membatasi pertumbuhan memori jangka panjang (library PDF/OCR). Jitter agar tidak serentak.
max_requests = int(os.environ.get("GUNICORN_MAX_REQUESTS", "500"))
max_requests_jitter = 50

# File detak worker di memori (hindari I/O disk); /dev/shm tidak ada di semua lingkungan.
worker_tmp_dir = "/dev/shm" if os.path.isdir("/dev/shm") else None

# Batas ukuran permintaan (sama dengan default Gunicorn; ditulis eksplisit agar terlihat saat ditinjau).
limit_request_line = 4094
limit_request_fields = 100
limit_request_field_size = 8190

# Log ke stdout/stderr -> journald (journalctl -u plkk). Format akses TANPA query string (%(U)s = path saja), tanpa
# Referer/User-Agent, agar tidak mencatat data yang tidak perlu. Isi dokumen/formulir tidak pernah masuk log.
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOGLEVEL", "info")
access_log_format = '%(h)s "%(m)s %(U)s" %(s)s %(b)s %(L)s'
capture_output = True
