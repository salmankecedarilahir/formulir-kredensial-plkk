"""Hanya launcher scripts/pratama_local.py: SQLite baru, loopback, tanpa .env/Neon/Blob."""
import json
import os
from pathlib import Path
import tempfile
from django.core.exceptions import ImproperlyConfigured

if os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"):
    raise ImproperlyConfigured("Settings demo lokal dilarang pada Vercel.")
_directory = os.environ.get("PRATAMA_LOCAL_DIR", "")
_root = Path(_directory)
_temp = Path(tempfile.gettempdir()).resolve()
if (not _directory or not _root.is_absolute() or not _root.is_dir() or _root.is_symlink()
        or _root.resolve().parent != _temp or not _root.name.startswith("pr25-pratama-")):
    raise ImproperlyConfigured("Direktori disposable PR25 belum diverifikasi. Gunakan launcher lokal.")
_root = _root.resolve()  # Windows TEMP may be an 8.3 alias; compare physical paths consistently.
_marker = _root / "isolation.json"
if _marker.is_symlink() or not _marker.is_file():
    raise ImproperlyConfigured("Marker isolasi tidak tersedia.")
_identity = json.loads(_marker.read_text(encoding="utf-8"))
if _identity.get("purpose") != "PR25_SYNTHETIC_ONLY" or _identity.get("directory") != str(_root.resolve()):
    raise ImproperlyConfigured("Identitas scratch tidak sesuai.")
if (_root / "pratama.sqlite3").is_symlink():
    raise ImproperlyConfigured("Database demo tidak boleh berupa symlink.")

# Clear inherited application config before settings import. No connection strings are read or logged.
_keep = {"SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "TEMP", "TMP", "PATH", "USERPROFILE",
         "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH", "HOME"}
for _key in tuple(os.environ):
    if _key.upper() not in _keep:
        del os.environ[_key]
os.environ.update(PYTHON_DOTENV_DISABLED="1", PYTHONDONTWRITEBYTECODE="1", DJANGO_SETTINGS_MODULE="config.settings_pratama_local",
                  DJANGO_SECRET_KEY="pr25-synthetic-local-only-" + _identity["id"], DJANGO_DEBUG="True")
from .settings import *  # noqa: F403,E402

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": _root / "pratama.sqlite3",
                         "TEST": {"NAME": ":memory:"}}}
MEDIA_ROOT = _root / "storage"
STATIC_ROOT = _root / "staticfiles"
DOKUMEN_STORAGE = "filesystem"
OCR_DINONAKTIFKAN = True
AUTH_WAJIB = False
KLASIFIKASI_FASKES_AKTIF = True
FORMULIR_PRATAMA_AKTIF = True
HAPUS_KREDENSIAL_AKTIF = False
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "testserver"]
PRATAMA_LOCAL_ISOLATED = True
PRATAMA_LOCAL_DIRECTORY = _root
# Existing regressions assume feature switches default OFF; individual Pratama tests opt in.
TEST_RUNNER = "apps.pratama.testing.LocalTestRunner"
