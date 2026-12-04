"""Mode VPS (DJANGO_LINGKUNGAN=vps): nilai aman, dan konfigurasi berbahaya DITOLAK saat start.

Settings diuji lewat subprocess (dimuat bersih per environment), memakai helper test_deploy_settings. Semua nilai dummy;
tidak ada koneksi ke database, Blob, maupun Vercel.
"""

import json
import re
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from apps.core.tests.test_deploy_settings import BASE, KUNCI_PANJANG, jalankan_python

TMP = Path(tempfile.gettempdir())
MEDIA = str(TMP / "plkk-uji-vps" / "storage")  # absolut dan di luar folder kode
STATIC = str(TMP / "plkk-uji-vps" / "static")

ENV_VPS = {
    "DJANGO_LINGKUNGAN": "vps",
    "DJANGO_SECRET_KEY": KUNCI_PANJANG,
    "DJANGO_ALLOWED_HOSTS": "plkk.example.test",
    "CSRF_TRUSTED_ORIGINS": "https://plkk.example.test",
    "DB_ENGINE": "postgresql",
    "DB_NAME": "plkk",
    "DB_USER": "plkk",
    "DB_HOST": "/var/run/postgresql",
    "DJANGO_MEDIA_ROOT": MEDIA,
    "DJANGO_STATIC_ROOT": STATIC,
}

KODE = (
    "import os, json; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings');"
    "from django.conf import settings as s;"
    "print(json.dumps({'DEBUG': s.DEBUG, 'PROXY': s.SECURE_PROXY_SSL_HEADER, 'HOSTS': s.ALLOWED_HOSTS, 'CSRF': s.CSRF_TRUSTED_ORIGINS,"
    "'SESSION_SECURE': s.SESSION_COOKIE_SECURE, 'CSRF_SECURE': s.CSRF_COOKIE_SECURE,"
    "'DB': {k: s.DATABASES['default'].get(k) for k in ('ENGINE','NAME','HOST','CONN_MAX_AGE')},"
    "'STORAGE': s.DOKUMEN_STORAGE, 'MEDIA': str(s.MEDIA_ROOT), 'STATIC': str(s.STATIC_ROOT),"
    "'OCR_ENGINE': s.OCR_ENGINE, 'OCR_BATAS': s.OCR_BATAS_WAKTU_TOTAL_DETIK, 'IP_HEADER': s.IP_KLIEN_HEADER,"
    "'LOGGING': bool(getattr(s, 'LOGGING', {}).get('loggers')), 'AUTH_WAJIB': s.AUTH_WAJIB}, default=str))"
)


def tanpa(env, *kunci):
    return {k: v for k, v in env.items() if k not in kunci}


class VpsSettingsAmanTests(SimpleTestCase):
    def nilai(self, env):
        hasil = jalankan_python(KODE, env)
        self.assertEqual(hasil.returncode, 0, hasil.stderr[-800:])
        return json.loads(hasil.stdout.strip().splitlines()[-1])

    def test_nilai_vps_aman(self):
        n = self.nilai(ENV_VPS)
        self.assertFalse(n["DEBUG"])  # DEBUG mati TANPA perlu DJANGO_DEBUG=False
        self.assertEqual(n["PROXY"], ["HTTP_X_FORWARDED_PROTO", "https"])
        self.assertEqual((n["HOSTS"], n["CSRF"]), (["plkk.example.test"], ["https://plkk.example.test"]))  # tanpa host Vercel
        self.assertTrue(n["SESSION_SECURE"] and n["CSRF_SECURE"])
        self.assertEqual((n["DB"]["ENGINE"], n["DB"]["HOST"], n["DB"]["CONN_MAX_AGE"]), ("django.db.backends.postgresql", "/var/run/postgresql", 60))
        self.assertEqual(n["STORAGE"], "filesystem")
        self.assertEqual((n["MEDIA"], n["STATIC"]), (MEDIA, STATIC))
        self.assertEqual((n["OCR_ENGINE"], n["OCR_BATAS"]), ("tesserocr", 150))  # 150 < timeout Gunicorn 180
        self.assertEqual(n["IP_HEADER"], "X-Real-IP")
        self.assertTrue(n["LOGGING"])
        self.assertFalse(n["AUTH_WAJIB"])  # tidak mengaktifkan login sepihak

    def test_database_url_lokal_diterima(self):
        env = {**tanpa(ENV_VPS, "DB_ENGINE", "DB_NAME", "DB_USER", "DB_HOST"), "DATABASE_URL": "postgresql://plkk:rahasia-uji@127.0.0.1:5432/plkk"}
        n = self.nilai(env)
        self.assertEqual((n["DB"]["ENGINE"], n["DB"]["HOST"]), ("django.db.backends.postgresql", "127.0.0.1"))

    def test_host_db_kosong_unix_socket_default_diterima(self):
        n = self.nilai({**ENV_VPS, "DB_HOST": ""})
        self.assertEqual(n["DB"]["HOST"], "")

    def test_header_ip_klien_dapat_diganti_eksplisit(self):
        self.assertEqual(self.nilai({**ENV_VPS, "DJANGO_IP_KLIEN_HEADER": "REMOTE_ADDR"})["IP_HEADER"], "REMOTE_ADDR")

    def test_lokal_dan_vercel_tidak_berubah(self):
        n = self.nilai({})
        self.assertTrue(n["DEBUG"])
        self.assertEqual(n["IP_HEADER"], "")  # perilaku Vercel lama
        self.assertEqual(Path(n["MEDIA"]), BASE / "storage")
        self.assertEqual(Path(n["STATIC"]), BASE / "staticfiles")
        self.assertEqual((n["OCR_ENGINE"], n["OCR_BATAS"]), ("tesseract-cli", 0))
        self.assertIsNone(n["PROXY"])

    def test_media_root_dapat_diatur_di_luar_mode_vps(self):
        self.assertEqual(self.nilai({"DJANGO_MEDIA_ROOT": MEDIA})["MEDIA"], MEDIA)

    def test_check_deploy_vps_hanya_peringatan_opsional(self):
        hasil = jalankan_python(None, ENV_VPS, "manage.py", "check", "--deploy")
        self.assertEqual(hasil.returncode, 0, hasil.stderr[-800:])
        keluaran = hasil.stdout + hasil.stderr
        self.assertNotIn("ERRORS:", keluaran)
        # HSTS dan redirect HTTPS ditangani Nginx/tahap publik; selain itu tidak boleh ada peringatan keamanan.
        self.assertLessEqual(set(re.findall(r"security\.W\d+", keluaran)), {"security.W004", "security.W008"}, keluaran[-1200:])


class VpsPagarPengamanTests(SimpleTestCase):
    """Setiap konfigurasi berbahaya membuat aplikasi menolak start, dengan pesan yang menyebut penyebabnya."""

    def tolak(self, env, potongan_pesan, *, hapus=()):
        hasil = jalankan_python(KODE, env, hapus=hapus)
        self.assertNotEqual(hasil.returncode, 0, "seharusnya ditolak: " + potongan_pesan)
        self.assertIn(potongan_pesan, hasil.stderr)
        for rahasia in (KUNCI_PANJANG, "rahasia-uji"):
            self.assertNotIn(rahasia, hasil.stderr + hasil.stdout)  # pesan galat tidak membocorkan nilai rahasia

    def test_debug_true_ditolak(self):
        self.tolak({**ENV_VPS, "DJANGO_DEBUG": "True"}, "DJANGO_DEBUG harus False")

    def test_lingkungan_tidak_dikenal_ditolak(self):
        self.tolak({**ENV_VPS, "DJANGO_LINGKUNGAN": "produksi"}, "DJANGO_LINGKUNGAN tidak dikenal")

    def test_tidak_boleh_bersama_vercel(self):
        self.tolak({**ENV_VPS, "VERCEL": "1"}, "tidak boleh dipakai bersama lingkungan Vercel")

    def test_secret_key_pendek_atau_bawaan_ditolak(self):
        self.tolak({**ENV_VPS, "DJANGO_SECRET_KEY": "pendek"}, "minimal 50 karakter")
        self.tolak({**ENV_VPS, "DJANGO_SECRET_KEY": "django-insecure-" + "a" * 60}, "minimal 50 karakter")

    def test_secret_key_kosong_ditolak(self):
        self.tolak(tanpa(ENV_VPS, "DJANGO_SECRET_KEY"), "DJANGO_SECRET_KEY")

    def test_allowed_hosts_wajib_eksplisit_dan_tanpa_wildcard(self):
        self.tolak(tanpa(ENV_VPS, "DJANGO_ALLOWED_HOSTS"), "DJANGO_ALLOWED_HOSTS wajib diisi")
        self.tolak({**ENV_VPS, "DJANGO_ALLOWED_HOSTS": "plkk.example.test,*"}, "wildcard")

    def test_origin_csrf_http_ditolak(self):
        self.tolak({**ENV_VPS, "CSRF_TRUSTED_ORIGINS": "http://plkk.example.test"}, "https://")

    def test_cookie_tanpa_secure_ditolak(self):
        self.tolak({**ENV_VPS, "SESSION_COOKIE_SECURE": "0"}, "SESSION_COOKIE_SECURE")
        self.tolak({**ENV_VPS, "CSRF_COOKIE_SECURE": "0"}, "CSRF_COOKIE_SECURE")

    def test_sqlite_ditolak(self):
        self.tolak(tanpa(ENV_VPS, "DB_ENGINE", "DB_NAME", "DB_USER", "DB_HOST"), "PostgreSQL")

    def test_database_jauh_ditolak_kecuali_diizinkan_eksplisit(self):
        jauh = {**tanpa(ENV_VPS, "DB_ENGINE", "DB_NAME", "DB_USER", "DB_HOST"), "DATABASE_URL": "postgresql://u:rahasia-uji@ep-contoh.neon.test/app"}
        self.tolak(jauh, "Host database bukan lokal")
        hasil = jalankan_python(KODE, {**jauh, "DJANGO_IZINKAN_DB_REMOTE": "1"})
        self.assertEqual(hasil.returncode, 0, hasil.stderr[-500:])

    def test_storage_blob_ditolak(self):
        self.tolak({**ENV_VPS, "DOKUMEN_STORAGE": "blob"}, "DOKUMEN_STORAGE harus 'filesystem'")

    def test_media_root_wajib_absolut_dan_di_luar_folder_kode(self):
        self.tolak(tanpa(ENV_VPS, "DJANGO_MEDIA_ROOT"), "DJANGO_MEDIA_ROOT wajib diisi")
        self.tolak({**ENV_VPS, "DJANGO_MEDIA_ROOT": "storage-relatif"}, "path absolut")
        self.tolak({**ENV_VPS, "DJANGO_MEDIA_ROOT": str(BASE / "storage")}, "di dalam folder kode")
