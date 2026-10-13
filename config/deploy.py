"""Helper konfigurasi deployment (fungsi murni, tanpa efek samping; diuji di apps/core/tests).

    buat_databases       DATABASE_URL -> PostgreSQL; tanpa DATABASE_URL -> konfigurasi lokal existing
                         (SQLite default, atau PostgreSQL lewat DB_ENGINE/DB_* seperti sebelumnya)
    host_vercel          hostname deployment yang disediakan Vercel (system environment variables), tanpa hardcode

Rahasia (password database, token) tidak pernah ditulis ke log oleh modul ini.
"""

from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured

HOST_LOKAL = {"localhost", "127.0.0.1", "::1", "host.docker.internal"}
SKEMA_POSTGRES = {"postgres", "postgresql", "pgsql"}

# Variabel sistem Vercel berisi hostname TANPA skema (mis. "nama-project-abc.vercel.app").
VARIABEL_HOST_VERCEL = ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL")


def _host_bersih(nilai):
    nilai = (nilai or "").strip()
    if "://" in nilai:
        nilai = urlsplit(nilai).netloc
    return nilai.strip("/")


def host_vercel(environ):
    """Hostname deployment Vercel dari environment (urut, tanpa duplikat). Kosong di luar Vercel."""
    hasil = []
    for nama in VARIABEL_HOST_VERCEL:
        host = _host_bersih(environ.get(nama))
        if host and host not in hasil:
            hasil.append(host)
    return hasil


def database_dari_url(url):
    """Konfigurasi DATABASES['default'] dari DATABASE_URL PostgreSQL.

    - user/password di-percent-decode (karakter khusus aman);
    - parameter query (mis. sslmode, channel_binding) diteruskan ke driver lewat OPTIONS;
    - sslmode=require bila tidak ditentukan dan host bukan lokal;
    - CONN_MAX_AGE=0 dan DISABLE_SERVER_SIDE_CURSORS=True (serverless / pooler transaksi);
    - prepare_threshold=None: tanpa prepared statement (aman untuk PgBouncer mode transaksi).
    """
    bagian = urlsplit(url)
    if bagian.scheme not in SKEMA_POSTGRES:
        raise ImproperlyConfigured("DATABASE_URL harus berskema postgresql:// (atau postgres://).")
    nama = unquote(bagian.path.lstrip("/"))
    if not bagian.hostname or not nama:
        raise ImproperlyConfigured("DATABASE_URL tidak lengkap: host dan nama database wajib ada.")
    opsi = {kunci: nilai for kunci, nilai in parse_qsl(bagian.query, keep_blank_values=False)}
    if "sslmode" not in opsi and bagian.hostname not in HOST_LOKAL:
        opsi["sslmode"] = "require"
    opsi["prepare_threshold"] = None
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": nama,
        "USER": unquote(bagian.username or ""),
        "PASSWORD": unquote(bagian.password or ""),
        "HOST": bagian.hostname,
        "PORT": str(bagian.port or 5432),
        "CONN_MAX_AGE": 0,
        "DISABLE_SERVER_SIDE_CURSORS": True,
        "OPTIONS": opsi,
    }


def buat_databases(environ, base_dir):
    """DATABASES: DATABASE_URL (PostgreSQL) bila ada; selain itu konfigurasi lokal existing (SQLite default)."""
    url = (environ.get("DATABASE_URL") or "").strip()
    if url:
        return {"default": database_dari_url(url)}

    engine = environ.get("DB_ENGINE", "sqlite").strip().lower()
    if engine == "sqlite":
        return {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": environ.get("DB_NAME") or Path(base_dir) / "db.sqlite3"}}
    if engine == "postgresql":
        return {
            "default": {
                "ENGINE": "django.db.backends.postgresql",
                "NAME": environ.get("DB_NAME", "plkk_kredensial"),
                "USER": environ.get("DB_USER", ""),
                "PASSWORD": environ.get("DB_PASSWORD", ""),
                "HOST": environ.get("DB_HOST", "localhost"),
                "PORT": environ.get("DB_PORT", "5432"),
                "CONN_MAX_AGE": int(environ.get("DB_CONN_MAX_AGE", "60")),
            }
        }
    raise ImproperlyConfigured(f"DB_ENGINE tidak dikenal: {engine!r} (pilihan: sqlite, postgresql)")
