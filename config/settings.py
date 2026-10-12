"""
Settings project Kredensial PLKK.

Default ditujukan untuk development di localhost (SQLite, DEBUG aktif).
Semua nilai yang berbeda antar-lingkungan dibaca dari environment variable
(opsional lewat file .env, lihat .env.example) sehingga perpindahan ke
PostgreSQL / server tidak memerlukan perubahan kode.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Keamanan dasar
# ---------------------------------------------------------------------------

DEBUG = env_bool("DJANGO_DEBUG", default=True)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY wajib diisi jika DJANGO_DEBUG=False.")
    # Hanya untuk development lokal.
    SECRET_KEY = "django-insecure-dev-only-ganti-di-env"

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")


# ---------------------------------------------------------------------------
# Aplikasi
# ---------------------------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Aplikasi project
    "apps.core",
    "apps.accounts",
    "apps.faskes",
    "apps.kredensial",
    "apps.documents",
    "apps.ocr",
    "apps.scoring",
    "apps.sdm",
    "apps.sarpras",
    "apps.aspek_lainnya",
    "apps.export_pdf",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Semua halaman wajib login sebagai admin, kecuali yang ditandai @login_not_required.
    "apps.accounts.middleware.AdminRequiredMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# ---------------------------------------------------------------------------
# Database
# Default SQLite untuk localhost. Untuk PostgreSQL set DB_ENGINE=postgresql
# beserta DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, DB_PORT (perlu paket psycopg).
# ---------------------------------------------------------------------------

DB_ENGINE = os.environ.get("DB_ENGINE", "sqlite").strip().lower()

if DB_ENGINE == "sqlite":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.environ.get("DB_NAME") or BASE_DIR / "db.sqlite3",
        }
    }
elif DB_ENGINE == "postgresql":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("DB_NAME", "plkk_kredensial"),
            "USER": os.environ.get("DB_USER", ""),
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            "HOST": os.environ.get("DB_HOST", "localhost"),
            "PORT": os.environ.get("DB_PORT", "5432"),
            "CONN_MAX_AGE": int(os.environ.get("DB_CONN_MAX_AGE", "60")),
        }
    }
else:
    raise ImproperlyConfigured(f"DB_ENGINE tidak dikenal: {DB_ENGINE!r} (pilihan: sqlite, postgresql)")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ---------------------------------------------------------------------------
# Autentikasi
# ---------------------------------------------------------------------------

AUTH_USER_MODEL = "accounts.User"

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "kredensial:dashboard"
LOGOUT_REDIRECT_URL = "accounts:login"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# ---------------------------------------------------------------------------
# Internasionalisasi
# ---------------------------------------------------------------------------

LANGUAGE_CODE = "id"
TIME_ZONE = "Asia/Jakarta"
USE_I18N = True
USE_TZ = True


# ---------------------------------------------------------------------------
# Static files
# ---------------------------------------------------------------------------

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"


# ---------------------------------------------------------------------------
# Cakupan Kredensial PLKK Rumah Sakit
#
# Faskes yang ditandai NON_RUMAH_SAKIT tidak pernah dapat dipakai. Selama
# klasifikasi masih diverifikasi bertahap, faskes BELUM_DIVERIFIKASI tetap
# boleh dipilih; set False untuk mode ketat (hanya RUMAH_SAKIT).
# ---------------------------------------------------------------------------

KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI = env_bool("KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI", default=True)


# ---------------------------------------------------------------------------
# Penyimpanan dokumen (upload, PDF hasil generate, PDF bertanda tangan)
#
# Seluruh dokumen disimpan di folder storage/ (tidak masuk Git). Dokumen
# kredensial bersifat sensitif sehingga MEDIA_URL sengaja TIDAK disajikan
# secara publik di urls.py; unduhan hanya lewat view yang wajib login admin
# (apps/documents/views.py). Subfolder dibuat otomatis saat upload pertama.
# ---------------------------------------------------------------------------

MEDIA_ROOT = BASE_DIR / "storage"
MEDIA_URL = "/media/"

# Batas ukuran satu file dokumen yang diupload (PDF/JPG/JPEG/PNG).
DOKUMEN_UKURAN_MAKS_BYTE = int(os.environ.get("DOKUMEN_UKURAN_MAKS_MB", "10")) * 1024 * 1024

# PDF bertanda tangan (hasil scan formulir 4 halaman setelah ditandatangani manual, Tahap 8).
# Batas ukuran lebih longgar dari dokumen biasa karena scan berwarna/beresolusi tinggi bisa besar.
PDF_BERTANDA_TANGAN_UKURAN_MAKS_BYTE = int(os.environ.get("PDF_BERTANDA_TANGAN_UKURAN_MAKS_MB", "20")) * 1024 * 1024
# Jumlah halaman yang masih wajar untuk formulir 4 halaman; lebih dari ini ditolak (salah pilih file).
PDF_BERTANDA_TANGAN_MAKS_HALAMAN = int(os.environ.get("PDF_BERTANDA_TANGAN_MAKS_HALAMAN", "20"))


# ---------------------------------------------------------------------------
# Ekstraksi teks / OCR (LOCAL-FIRST)
#
# Semua pemrosesan berjalan di komputer ini: teks digital PDF dibaca dengan
# pypdf; PDF hasil scan dan gambar di-OCR dengan program Tesseract lokal.
# Tidak ada layanan cloud/API pihak ketiga. Bila Tesseract belum terpasang,
# ekstraksi gagal dengan rapi dan admin mengisi data dokumen secara manual.
# ---------------------------------------------------------------------------

# Adapter ekstraksi (diganti ekstraktor palsu pada test).
OCR_EKSTRAKTOR = "apps.ocr.pipeline.EkstraktorLokal"
# Path program tesseract bila tidak ada di PATH, mis. C:\Program Files\Tesseract-OCR\tesseract.exe
OCR_TESSERACT_CMD = os.environ.get("OCR_TESSERACT_CMD", "").strip()
# Bahasa Tesseract: ind (Indonesia) + eng; data bahasa harus terpasang.
OCR_TESSERACT_BAHASA = os.environ.get("OCR_TESSERACT_BAHASA", "ind+eng").strip() or "ind+eng"
OCR_TIMEOUT_DETIK = int(os.environ.get("OCR_TIMEOUT_DETIK", "60"))
# Hanya halaman awal yang diproses (izin/SIP biasanya 1-3 halaman).
OCR_MAKS_HALAMAN = int(os.environ.get("OCR_MAKS_HALAMAN", "5"))
# Daftar dokter aktif dapat multi-page. Halaman setelah batas ini tidak dibaca dan
# halaman SDM menampilkan peringatan agar dokter di halaman tersebut ditambahkan manual.
OCR_MAKS_HALAMAN_DAFTAR_DOKTER = int(os.environ.get("OCR_MAKS_HALAMAN_DAFTAR_DOKTER", "30"))
OCR_DPI = 300
# Text layer PDF dianggap usable bila memuat minimal sekian huruf/angka; bila tidak -> OCR.
OCR_MIN_KARAKTER_TEKS_PDF = 30


# ---------------------------------------------------------------------------
# Template PDF resmi (IMMUTABLE)
#
# File ini dimasukkan manual dan tidak boleh diubah oleh aplikasi. Hash SHA-256
# di bawah adalah referensi integritas file resmi (divalidasi 2026-10-07:
# PDF 1.4, 4 halaman A4, tidak terenkripsi, tanpa field form). Bila file
# tertimpa/berubah, `manage.py check` gagal dengan error documents.E001.
# Hash hanya boleh diganti bila memang ada template resmi versi baru.
# ---------------------------------------------------------------------------

OFFICIAL_PDF_TEMPLATE_PATH = BASE_DIR / "templates" / "official" / "Formulir_Kredensial_PLKK_Rumah_Sakit.pdf"
OFFICIAL_PDF_TEMPLATE_SHA256 = "483cf49d24a07b11c86e3c1087614663716a46f0d01f1e44be61f360fcdabe88"
