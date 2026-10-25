import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid
from django.conf import settings
from django.test import SimpleTestCase


class LocalIsolationTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.temporary = tempfile.TemporaryDirectory(prefix="pr25-pratama-")
        cls.directory = Path(cls.temporary.name).resolve()
        cls.temp_parent = Path(tempfile.gettempdir()).resolve()
        (cls.directory / "isolation.json").write_text(json.dumps(dict(
            purpose="PR25_SYNTHETIC_ONLY", id=uuid.uuid4().hex, directory=str(cls.directory))), encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        try:
            if cls.directory.parent != cls.temp_parent or cls.directory.is_symlink():
                raise AssertionError("Refuse cleanup outside the newly created test directory")
            cls.temporary.cleanup()
        finally:
            super().tearDownClass()

    def run_local(self, code=None, args=(), extra=None):
        keep = {"SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "TEMP", "TMP", "PATH", "USERPROFILE",
                "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH", "HOME"}
        env = {k: v for k, v in os.environ.items() if k.upper() in keep}
        env.update(extra or {})
        argv = [sys.executable, "-I", "-B"]
        argv += ["-c", code] if code else [str(settings.BASE_DIR / "scripts/pratama_local.py"), *args]
        return subprocess.run(argv, capture_output=True, text=True, env=env, timeout=30)

    def test_menolak_direktori_repository_sebelum_database_dibuka(self):
        p = self.run_local(args=("check", "--directory", str(settings.BASE_DIR)))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("Direktori disposable PR25 belum diverifikasi", p.stderr)

    def test_menolak_vercel_dan_tidak_membuat_scratch(self):
        p = self.run_local(args=("check", "--directory", str(settings.BASE_DIR)), extra={"VERCEL": "1"})
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("Dilarang", p.stderr)

    def test_settings_mengabaikan_url_sintetis_berbahaya_dan_tidak_membaca_dotenv(self):
        code = "\n".join([
            "import sys,os,json",
            f"sys.path.insert(0,{str(settings.BASE_DIR)!r})",
            "import dotenv.main",
            "def denied(*a,**kw): raise RuntimeError('DOTENV_READ_FORBIDDEN')",
            "dotenv.main.DotEnv.__init__=denied",
            "from django.conf import settings as s",
            "print(json.dumps({'engine':s.DATABASES['default']['ENGINE'],'name':str(s.DATABASES['default']['NAME']),"
            "'dotenv':os.environ.get('PYTHON_DOTENV_DISABLED'),'url_present':'DATABASE_URL' in os.environ,"
            "'blob_present':'BLOB_READ_WRITE_TOKEN' in os.environ,'storage':s.DOKUMEN_STORAGE,'auth':s.AUTH_WAJIB}))",
        ])
        p = self.run_local(code=code, extra={"DJANGO_SETTINGS_MODULE": "config.settings_pratama_local",
            "PRATAMA_LOCAL_DIR": str(self.directory),
            "DATABASE_URL": "postgresql://synthetic:synthetic@blocked.invalid/not_allowed",
            "BLOB_READ_WRITE_TOKEN": "synthetic-not-a-token", "DOKUMEN_STORAGE": "blob", "AUTH_WAJIB": "True"})
        self.assertEqual(p.returncode, 0, p.stderr)
        result = json.loads(p.stdout)
        self.assertEqual(result["engine"], "django.db.backends.sqlite3")
        self.assertEqual(Path(result["name"]).resolve(), self.directory / "pratama.sqlite3")
        self.assertEqual(result["dotenv"], "1")
        self.assertFalse(result["url_present"] or result["blob_present"] or result["auth"])
        self.assertEqual(result["storage"], "filesystem")
