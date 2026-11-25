"""Konfigurasi deployment: DATABASE_URL (PostgreSQL) vs SQLite lokal, pengaturan keamanan produksi, host Vercel,
dan berkas konfigurasi (vercel.json, .vercelignore, .gitignore, requirements).

Pengaturan settings diuji lewat subprocess (settings dimuat bersih per environment). Semua nilai dummy.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config.deploy import buat_databases, database_dari_url, host_vercel

BASE = Path(settings.BASE_DIR)
KUNCI_PANJANG = "kunci-uji-produksi-" + "x7Q2m9Zp" * 8  # >= 50 karakter, bukan 'django-insecure-'


class DatabaseUrlTests(SimpleTestCase):
    def test_tanpa_database_url_sqlite_lokal(self):
        db = buat_databases({}, BASE)["default"]
        self.assertEqual(db["ENGINE"], "django.db.backends.sqlite3")
        self.assertEqual(Path(db["NAME"]), BASE / "db.sqlite3")
        self.assertEqual(buat_databases({"DATABASE_URL": "   "}, BASE)["default"]["ENGINE"], "django.db.backends.sqlite3")

    def test_db_name_sqlite_tetap_didukung(self):
        db = buat_databases({"DB_NAME": "lain.sqlite3"}, BASE)["default"]
        self.assertEqual((db["ENGINE"], db["NAME"]), ("django.db.backends.sqlite3", "lain.sqlite3"))

    def test_db_engine_postgresql_lama_tetap_didukung(self):
        db = buat_databases({"DB_ENGINE": "postgresql", "DB_NAME": "x", "DB_USER": "u", "DB_PASSWORD": "p", "DB_HOST": "h"}, BASE)["default"]
        self.assertEqual((db["ENGINE"], db["NAME"], db["HOST"], db["PORT"]), ("django.db.backends.postgresql", "x", "h", "5432"))

    def test_db_engine_tidak_dikenal_ditolak(self):
        with self.assertRaises(ImproperlyConfigured):
            buat_databases({"DB_ENGINE": "mysql"}, BASE)

    def test_database_url_postgresql_valid(self):
        db = buat_databases({"DATABASE_URL": "postgresql://pengguna:rahasia@ep-contoh.example-pooler.neon.test:5433/nama_db"}, BASE)["default"]
        self.assertEqual(db["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual((db["NAME"], db["USER"], db["PASSWORD"], db["HOST"], db["PORT"]), ("nama_db", "pengguna", "rahasia", "ep-contoh.example-pooler.neon.test", "5433"))

    def test_database_url_menimpa_pengaturan_lokal(self):
        db = buat_databases({"DATABASE_URL": "postgresql://u:p@h.example/d", "DB_ENGINE": "sqlite"}, BASE)["default"]
        self.assertEqual(db["ENGINE"], "django.db.backends.postgresql")

    def test_skema_postgres_diterima_dan_port_default(self):
        db = database_dari_url("postgres://u:p@h.example/d")
        self.assertEqual((db["ENGINE"], db["PORT"]), ("django.db.backends.postgresql", "5432"))

    def test_password_dan_user_percent_decoding(self):
        db = database_dari_url("postgresql://us%40er:p%40ss%3Aw%2Frd%23%25@h.example/d")
        self.assertEqual(db["USER"], "us@er")
        self.assertEqual(db["PASSWORD"], "p@ss:w/rd#%")

    def test_opsi_produksi_serverless(self):
        db = database_dari_url("postgresql://u:p@ep-contoh.neon.test/d")
        self.assertEqual(db["OPTIONS"]["sslmode"], "require")  # host non-lokal tanpa sslmode -> require
        self.assertEqual(db["CONN_MAX_AGE"], 0)
        self.assertIs(db["DISABLE_SERVER_SIDE_CURSORS"], True)
        self.assertIsNone(db["OPTIONS"]["prepare_threshold"])  # tanpa prepared statement (pooler transaksi)

    def test_sslmode_eksplisit_dan_parameter_query_diteruskan(self):
        db = database_dari_url("postgresql://u:p@h.example/d?sslmode=verify-full&channel_binding=require")
        self.assertEqual(db["OPTIONS"]["sslmode"], "verify-full")
        self.assertEqual(db["OPTIONS"]["channel_binding"], "require")

    def test_host_lokal_tanpa_ssl_paksa(self):
        for host in ("localhost", "127.0.0.1"):
            with self.subTest(host=host):
                self.assertNotIn("sslmode", database_dari_url(f"postgresql://u:p@{host}:55432/d")["OPTIONS"])

    def test_url_tidak_valid_ditolak_tanpa_membocorkan_rahasia(self):
        for url in ("mysql://u:RAHASIA123@h/d", "postgresql://u:RAHASIA123@/d", "postgresql://u:RAHASIA123@h/"):
            with self.subTest(url=url.split("@")[0]):
                with self.assertRaises(ImproperlyConfigured) as ctx:
                    database_dari_url(url)
                self.assertNotIn("RAHASIA123", str(ctx.exception))


class HostVercelTests(SimpleTestCase):
    def test_tanpa_variabel_vercel_kosong(self):
        self.assertEqual(host_vercel({}), [])

    def test_hostname_dari_system_env_tanpa_skema_dan_tanpa_duplikat(self):
        env = {
            "VERCEL_URL": "proyek-abc123.vercel.app",
            "VERCEL_BRANCH_URL": "https://proyek-git-cabang.vercel.app/",
            "VERCEL_PROJECT_PRODUCTION_URL": "proyek-abc123.vercel.app",
        }
        self.assertEqual(host_vercel(env), ["proyek-abc123.vercel.app", "proyek-git-cabang.vercel.app"])


def jalankan_python(kode, env_tambahan=None, *argumen, hapus=()):
    """Jalankan Python bersih dengan environment terkontrol; kembalikan CompletedProcess."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO_", "VERCEL", "DEMO_", "BLOB_")) and k not in {
        "DATABASE_URL", "DOKUMEN_STORAGE", "OCR_DINONAKTIFKAN", "OCR_ENGINE", "OCR_BATAS_WAKTU_TOTAL_DETIK", "CSRF_TRUSTED_ORIGINS", "SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE",
        "DB_ENGINE", "DB_NAME", "DB_HOST", "DB_USER", "DB_PASSWORD", "DB_PORT", "SECURE_SSL_REDIRECT", "SECURE_HSTS_SECONDS", *hapus}}
    env.update(env_tambahan or {})
    return subprocess.run([sys.executable, *argumen] if not kode else [sys.executable, "-c", kode], cwd=BASE, env=env, capture_output=True, text=True, timeout=120)


KODE_NILAI = (
    "import os, json; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings');"
    "from django.conf import settings as s;"
    "print(json.dumps({'DEBUG': s.DEBUG, 'ALLOWED_HOSTS': s.ALLOWED_HOSTS, 'CSRF': s.CSRF_TRUSTED_ORIGINS,"
    "'PROXY': s.SECURE_PROXY_SSL_HEADER, 'SESSION_SECURE': s.SESSION_COOKIE_SECURE, 'CSRF_SECURE': s.CSRF_COOKIE_SECURE,"
    "'DB': {k: s.DATABASES['default'].get(k) for k in ('ENGINE','NAME','HOST','CONN_MAX_AGE','DISABLE_SERVER_SIDE_CURSORS')},"
    "'DB_SSL': s.DATABASES['default'].get('OPTIONS', {}).get('sslmode'),"
    "'STORAGE': s.DOKUMEN_STORAGE, 'OCR_OFF': s.OCR_DINONAKTIFKAN, 'LOGGING': bool(getattr(s, 'LOGGING', {}).get('loggers')),"
    "'OCR_ENGINE': s.OCR_ENGINE, 'OCR_BATAS': s.OCR_BATAS_WAKTU_TOTAL_DETIK,"
    "'SSL_REDIRECT': s.SECURE_SSL_REDIRECT}, default=str))"
)

ENV_PRODUKSI = {
    "VERCEL": "1",
    "VERCEL_ENV": "production",
    "DJANGO_SECRET_KEY": KUNCI_PANJANG,
    "DJANGO_ALLOWED_HOSTS": "demo.example.test",
    "CSRF_TRUSTED_ORIGINS": "https://demo.example.test",
    "VERCEL_URL": "proyek-abc123.vercel.app",
    "DATABASE_URL": "postgresql://u:p%40ss@ep-contoh.neon.test:5432/app",
    "DOKUMEN_STORAGE": "blob",
    "OCR_DINONAKTIFKAN": "1",
}


class SettingsProduksiTests(SimpleTestCase):
    def nilai(self, env):
        hasil = jalankan_python(KODE_NILAI, env)
        self.assertEqual(hasil.returncode, 0, hasil.stderr[-600:])
        return json.loads(hasil.stdout.strip().splitlines()[-1])

    def test_default_lokal_tetap_nyaman(self):
        n = self.nilai({})
        self.assertTrue(n["DEBUG"])
        self.assertEqual(n["DB"]["ENGINE"], "django.db.backends.sqlite3")
        self.assertEqual(n["ALLOWED_HOSTS"], ["localhost", "127.0.0.1"])
        self.assertEqual(n["CSRF"], [])
        self.assertIsNone(n["PROXY"])
        self.assertFalse(n["SESSION_SECURE"] or n["CSRF_SECURE"])
        self.assertEqual((n["STORAGE"], n["OCR_OFF"]), ("filesystem", False))
        self.assertEqual((n["OCR_ENGINE"], n["OCR_BATAS"]), ("tesseract-cli", 0))  # program Tesseract lokal, tanpa batas total
        self.assertFalse(n["LOGGING"])  # logging default Django tidak diubah di lokal

    def test_vercel_production_aman(self):
        n = self.nilai(ENV_PRODUKSI)
        self.assertFalse(n["DEBUG"])
        self.assertEqual(n["PROXY"], ["HTTP_X_FORWARDED_PROTO", "https"])
        self.assertTrue(n["SESSION_SECURE"] and n["CSRF_SECURE"])
        self.assertEqual(n["ALLOWED_HOSTS"], ["demo.example.test", "proyek-abc123.vercel.app"])
        self.assertEqual(n["CSRF"], ["https://demo.example.test", "https://proyek-abc123.vercel.app"])
        self.assertEqual((n["DB"]["ENGINE"], n["DB"]["HOST"], n["DB"]["CONN_MAX_AGE"], n["DB"]["DISABLE_SERVER_SIDE_CURSORS"]),
                         ("django.db.backends.postgresql", "ep-contoh.neon.test", 0, True))
        self.assertEqual(n["DB_SSL"], "require")
        self.assertEqual((n["STORAGE"], n["OCR_OFF"]), ("blob", True))
        # Vercel tidak menyediakan program tesseract: engine library + batas waktu di bawah maxDuration fungsi.
        self.assertEqual((n["OCR_ENGINE"], n["OCR_BATAS"]), ("tesserocr", 35))
        self.assertTrue(n["LOGGING"])

    def test_ocr_engine_tidak_dikenal_ditolak(self):
        hasil = jalankan_python(KODE_NILAI, {**ENV_PRODUKSI, "OCR_ENGINE": "layanan-cloud"})
        self.assertNotEqual(hasil.returncode, 0)
        self.assertIn("OCR_ENGINE tidak dikenal", hasil.stderr)

    def test_debug_tidak_bisa_menyala_di_vercel_production(self):
        self.assertFalse(self.nilai({**ENV_PRODUKSI, "DJANGO_DEBUG": "True"})["DEBUG"])

    def test_debug_tidak_bisa_menyala_di_vercel_preview_atau_env_tidak_dikenal(self):
        for env in ("preview", " PREVIEW ", "", "custom"):
            with self.subTest(env=env):
                n = self.nilai({**ENV_PRODUKSI, "VERCEL_ENV": env, "DJANGO_DEBUG": "True"})
                self.assertFalse(n["DEBUG"])
                self.assertTrue(n["SESSION_SECURE"] and n["CSRF_SECURE"])

    def test_vercel_development_memerlukan_opt_in_debug(self):
        env = {**ENV_PRODUKSI, "VERCEL_ENV": "development"}
        self.assertFalse(self.nilai(env)["DEBUG"])
        self.assertTrue(self.nilai({**env, "DJANGO_DEBUG": "True"})["DEBUG"])

    def test_debug_mati_otomatis_di_vercel_tanpa_variabel_debug(self):
        env = {k: v for k, v in ENV_PRODUKSI.items() if k != "VERCEL_ENV"}
        self.assertFalse(self.nilai(env)["DEBUG"])

    def test_hostname_tidak_di_hardcode(self):
        env = {**ENV_PRODUKSI}
        for k in ("DJANGO_ALLOWED_HOSTS", "CSRF_TRUSTED_ORIGINS", "VERCEL_URL"):
            env.pop(k)
        n = self.nilai(env)
        self.assertEqual(n["ALLOWED_HOSTS"], ["localhost", "127.0.0.1"])
        self.assertEqual(n["CSRF"], [])

    def test_debug_mati_tanpa_secret_key_gagal(self):
        hasil = jalankan_python(KODE_NILAI, {"DJANGO_DEBUG": "False"})
        self.assertNotEqual(hasil.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY", hasil.stderr)

    def test_vercel_tanpa_secret_key_gagal(self):
        hasil = jalankan_python(KODE_NILAI, {"VERCEL": "1", "VERCEL_ENV": "production"})
        self.assertNotEqual(hasil.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY", hasil.stderr)

    def test_vercel_debug_eksplisit_tetap_tanpa_secret_key_bawaan(self):
        hasil = jalankan_python(KODE_NILAI, {"VERCEL": "1", "VERCEL_ENV": "preview", "DJANGO_DEBUG": "True"})
        self.assertNotEqual(hasil.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY", hasil.stderr)

    def test_storage_tidak_dikenal_ditolak(self):
        hasil = jalankan_python(KODE_NILAI, {"DOKUMEN_STORAGE": "ftp"})
        self.assertNotEqual(hasil.returncode, 0)
        self.assertIn("DOKUMEN_STORAGE", hasil.stderr)

    def test_database_url_rahasia_tidak_muncul_di_error(self):
        hasil = jalankan_python(KODE_NILAI, {"DATABASE_URL": "mysql://u:RAHASIA-XYZ-789@h/d"})
        self.assertNotEqual(hasil.returncode, 0)
        self.assertNotIn("RAHASIA-XYZ-789", hasil.stderr + hasil.stdout)

    def test_check_deploy_hanya_peringatan_opsional(self):
        hasil = jalankan_python(None, ENV_PRODUKSI, "manage.py", "check", "--deploy")
        self.assertEqual(hasil.returncode, 0, hasil.stderr[-800:])
        keluaran = hasil.stdout + hasil.stderr
        self.assertNotIn("ERRORS:", keluaran)
        import re

        diizinkan = {"security.W004", "security.W008"}  # HSTS dan SSL redirect: opsional (Vercel sudah mengalihkan HTTP->HTTPS)
        self.assertLessEqual(set(re.findall(r"security\.W\d+", keluaran)), diizinkan, keluaran[-1200:])

    def test_collectstatic_dry_run_berhasil(self):
        hasil = jalankan_python(None, ENV_PRODUKSI, "manage.py", "collectstatic", "--noinput", "--dry-run")
        self.assertEqual(hasil.returncode, 0, hasil.stderr[-800:])
        self.assertIn("app.css", hasil.stdout + hasil.stderr)


class BerkasKonfigurasiTests(SimpleTestCase):
    def baris(self, nama):
        return {b.strip() for b in (BASE / nama).read_text(encoding="utf-8").splitlines() if b.strip() and not b.startswith("#")}

    def test_vercel_json_valid_dan_menyertakan_template(self):
        konfigurasi = json.loads((BASE / "vercel.json").read_text(encoding="utf-8"))
        fungsi = konfigurasi["functions"]["config/wsgi.py"]
        self.assertTrue((BASE / "config" / "wsgi.py").is_file())
        self.assertIn("templates/**", fungsi["includeFiles"])  # templates/official/*.pdf dan templates/base.html
        self.assertTrue((BASE / "templates" / "official" / "Formulir_Kredensial_PLKK_Rumah_Sakit.pdf").is_file())
        self.assertIsInstance(konfigurasi["regions"], list)
        self.assertNotIn("builds", konfigurasi)  # deteksi Django otomatis; tidak ada api/index.py
        self.assertFalse((BASE / "api").exists())

    def test_wsgi_entrypoint_terdeteksi(self):
        self.assertEqual(settings.WSGI_APPLICATION, "config.wsgi.application")

    def test_vercelignore_dan_gitignore_menutup_data_sensitif(self):
        for nama in (".vercelignore", ".gitignore"):
            baris = self.baris(nama)
            for pola in ("data/raw/" if nama == ".gitignore" else "data/", "storage/", "*.sqlite3", ".env"):
                self.assertIn(pola, baris, f"{nama} harus memuat {pola}")
        vercelignore = self.baris(".vercelignore")
        for terlarang in ("templates/", "templates/official/", "*.pdf", "apps/", "config/", "static/"):
            self.assertNotIn(terlarang, vercelignore, "jangan meng-exclude berkas runtime")

    def test_requirements_memuat_driver_dan_sdk(self):
        isi = (BASE / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("psycopg[binary]", isi)
        self.assertIn("vercel", isi)

    def test_requirements_semua_dipin_persis(self):
        """Build harus dapat diulang: tidak ada rentang (>=, <, ~=, *) maupun paket tanpa versi (AUDIT-004)."""
        baris = [
            b.split("#", 1)[0].strip()
            for b in (BASE / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if b.split("#", 1)[0].strip()
        ]
        self.assertGreater(len(baris), 10)
        for b in baris:
            with self.subTest(requirement=b):
                # Penanda platform opsional (mis. tesserocr hanya Linux) tetap harus versi persis.
                self.assertRegex(
                    b, r'^[A-Za-z0-9_.\-]+(\[[A-Za-z0-9_,\-]+\])?==[0-9][A-Za-z0-9_.+!\-]*( ; sys_platform == "[a-z0-9]+")?$'
                )
        nama = {b.split("==")[0].split("[")[0].lower().replace("_", "-") for b in baris}
        for wajib in ("django", "pypdf", "psycopg", "vercel", "pillow", "reportlab", "pypdfium2", "tesserocr"):
            self.assertIn(wajib, nama)

    def test_versi_python_ditetapkan(self):
        self.assertEqual((BASE / ".python-version").read_text(encoding="utf-8").strip(), "3.12")
