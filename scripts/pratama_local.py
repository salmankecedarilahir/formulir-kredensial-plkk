"""Launcher demo PR25; tidak membaca .env dan tidak dapat memilih backend selain scratch SQLite."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import uuid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "serve", "check", "migrate", "migration-check", "test"])
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--port", type=int, default=8025)
    parser.add_argument("labels", nargs="*")
    args = parser.parse_args()
    if os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"):
        parser.error("Dilarang menjalankan demo lokal pada Vercel.")
    if args.action == "init":
        if args.directory:
            parser.error("init selalu membuat direktori baru; tidak menerima database existing.")
        directory = Path(tempfile.mkdtemp(prefix="pr25-pratama-"))
        marker = dict(purpose="PR25_SYNTHETIC_ONLY", id=uuid.uuid4().hex, directory=str(directory.resolve()))
        (directory / "isolation.json").write_text(json.dumps(marker), encoding="utf-8")
    else:
        if args.directory is None:
            parser.error("--directory wajib menunjuk direktori baru yang dilaporkan init.")
        directory = args.directory
    keep = {"SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "TEMP", "TMP", "PATH", "USERPROFILE",
            "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH", "HOME"}
    for key in tuple(os.environ):
        if key.upper() not in keep:
            del os.environ[key]
    os.environ.update(PYTHON_DOTENV_DISABLED="1", PYTHONDONTWRITEBYTECODE="1",
                      DJANGO_SETTINGS_MODULE="config.settings_pratama_local", PRATAMA_LOCAL_DIR=str(directory))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import django
    django.setup()
    from django.core.management import call_command
    print("DEMO_DIRECTORY=" + str(directory.resolve()), flush=True)
    if args.action == "init":
        call_command("migrate", interactive=False, verbosity=0)
        call_command("seed_pratama_demo")
    elif args.action == "serve":
        if not 1024 <= args.port <= 65535:
            parser.error("Port harus 1024–65535.")
        call_command("runserver", f"127.0.0.1:{args.port}", use_reloader=False)
    elif args.action == "check":
        call_command("check")
    elif args.action == "migrate":
        call_command("migrate", interactive=False)
    elif args.action == "migration-check":
        call_command("makemigrations", check=True, dry_run=True)
        call_command("migrate", check=True, interactive=False)
    else:
        call_command("test", *(args.labels or ["apps.pratama"]), interactive=False, verbosity=1)


if __name__ == "__main__":
    main()
