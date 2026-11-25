"""Jalankan Postman Collection keamanan dengan Newman terhadap DUA server lokal terisolasi (data SINTETIS), lalu ringkas hasil.

    python scripts/security/jalankan_postman.py [--ci] [--laporan <berkas.json>]

1. Folder sementara: database SQLite baru + MEDIA_ROOT baru (tidak menyentuh db.sqlite3/storage/ pemilik maupun Production).
2. migrate + seed_keamanan.py (akun/sandi/token acak per run; tidak ditulis ke repo).
3. Server A port 18081 = pemeliharaan ON (konfigurasi Production saat ini); server B port 18082 = pemeliharaan OFF + per browser.
   DEBUG=False (halaman galat produksi), header IP klien dipercaya seperti edge Vercel (uji pembatas per IP/akun).
4. `npx newman@6.2.1 run` dengan environment dari seed lewat --env-var (bukan berkas); reporter JSON ke folder sementara.
5. Exit 1 bila ada assertion gagal. Berkas collection/environment di security/postman/ tetap tanpa nilai rahasia.
"""

import argparse
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KODE = ROOT  # checkout yang dijalankan servernya (--repo)
POSTMAN = ROOT / "security" / "postman"
NEWMAN = "newman@6.2.1"


def env_server(tmp, *, maintenance):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("VERCEL", "PLKK_", "DATABASE", "BLOB", "AUTH_", "DJANGO_"))}
    env.update({
        "PYTHONPATH": os.pathsep.join([str(Path(__file__).resolve().parent), str(KODE)]),
        "DJANGO_SETTINGS_MODULE": "postman_settings", "PLKK_UJI_MEDIA_ROOT": str(tmp / "media"),
        "DB_ENGINE": "sqlite", "DB_NAME": str(tmp / "uji.sqlite3"), "DATABASE_URL": "",
        "DJANGO_DEBUG": "False", "DJANGO_SECRET_KEY": "uji-lokal-" + secrets.token_urlsafe(40),
        "DJANGO_ALLOWED_HOSTS": "127.0.0.1,localhost", "SESSION_COOKIE_SECURE": "False", "CSRF_COOKIE_SECURE": "False",
        "SESSION_COOKIE_NAME": "sessionid", "DOKUMEN_STORAGE": "filesystem", "OCR_DINONAKTIFKAN": "1", "AUTH_WAJIB": "False",
        "DJANGO_IP_KLIEN_HEADER": "", "KREDENSIAL_PER_BROWSER_AKTIF": "True", "PLKB_AKTIF": "True", "FORMULIR_PRATAMA_AKTIF": "True",
        "FASKES_BARU_AKTIF": "True", "MONITORING_EKSPOR_AKTIF": "True", "PLKK_MAINTENANCE_MODE": "True" if maintenance else "False",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    return env


def tunggu(port, batas=60):
    akhir = time.time() + batas
    while time.time() < akhir:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/sehat/", timeout=3) as r:  # nosec B310 - localhost
                if r.status == 200:
                    return
        except OSError:
            time.sleep(0.5)
    raise RuntimeError(f"Server uji port {port} tidak siap.")


def port_bebas(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ci", action="store_true")
    ap.add_argument("--laporan", help="salin ringkasan JSON (tanpa nilai rahasia) ke berkas ini")
    ap.add_argument("--repo", help="jalankan server dari checkout lain (mis. baseline sebelum perbaikan); default repo ini")
    ap.add_argument("--server-saja", action="store_true", help="hanya seed + nyalakan server untuk uji manual Burp/Postman GUI")
    args = ap.parse_args()
    global KODE
    KODE = Path(args.repo).resolve() if args.repo else ROOT
    for port in (18081, 18082):
        if not port_bebas(port):
            sys.exit(f"Port {port} sudah dipakai; hentikan proses itu dulu.")
    tmp = Path(tempfile.mkdtemp(prefix="plkk-postman-"))
    (tmp / "media").mkdir()
    secret = "uji-lokal-" + secrets.token_urlsafe(40)
    env_on, env_off = env_server(tmp, maintenance=True), env_server(tmp, maintenance=False)
    env_on["DJANGO_SECRET_KEY"] = env_off["DJANGO_SECRET_KEY"] = secret  # sesi hasil seed berlaku di kedua server
    py = sys.executable
    server = []
    try:
        subprocess.run([py, "manage.py", "migrate", "--noinput", "-v", "0"], cwd=KODE, env=env_off, check=True)
        subprocess.run([py, str(Path(__file__).resolve().parent / "seed_keamanan.py"), str(tmp / "seed.json")], cwd=KODE, env=env_off,
                       check=True)
        seed = json.loads((tmp / "seed.json").read_text(encoding="utf-8"))
        for port, env in ((18081, env_on), (18082, env_off)):
            log = open(tmp / f"server-{port}.log", "w", encoding="utf-8")
            server.append((subprocess.Popen([py, "manage.py", "runserver", f"127.0.0.1:{port}", "--noreload"], cwd=KODE, env=env,
                                            stdout=log, stderr=subprocess.STDOUT), log))
        tunggu(18081)
        tunggu(18082)
        if args.server_saja:
            # Mode manual (Burp Suite / Postman GUI): nilai di bawah SINTETIS dan hanya berlaku untuk server lokal sementara ini.
            print("Server uji siap: pemeliharaan ON http://127.0.0.1:18081 | OFF http://127.0.0.1:18082")
            print("Isi environment Postman / catatan Burp dengan nilai sintetis berikut (berlaku sampai Ctrl+C):")
            print(json.dumps(seed, indent=1))
            try:
                while all(p.poll() is None for p, _ in server):
                    time.sleep(1)
            except KeyboardInterrupt:
                pass
            return 0
        npx = shutil.which("npx") or shutil.which("npx.cmd")
        if npx is None:
            sys.exit("npx tidak ditemukan; Newman belum dijalankan.")
        cmd = [npx, "-y", NEWMAN, "run", str(POSTMAN / "PLKK-Security.postman_collection.json"),
               "-e", str(POSTMAN / "PLKK-Test.postman_environment.json"), "--reporters", "cli,json",
               "--reporter-json-export", str(tmp / "newman.json"), "--timeout-request", "60000", "--color", "off",
               "--disable-unicode", "--ignore-redirects"]
        for k, v in seed.items():
            cmd += ["--env-var", f"{k}={v}"]
        hasil = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        keluaran = hasil.stdout
        for rahasia in (seed["adminPass"], seed["pemantauPass"], seed["superPass"], seed["korbanPass"], seed["tokenA"], seed["tokenB"]):
            keluaran = keluaran.replace(rahasia, "***")
        (tmp / "newman-cli.txt").write_text(keluaran, encoding="utf-8")
        berkas_laporan = tmp / "newman.json"
        if not berkas_laporan.is_file():
            sys.exit(f"Newman tidak menghasilkan laporan (exit {hasil.returncode}).")
        laporan = json.loads(berkas_laporan.read_text(encoding="utf-8"))
        run = laporan["run"]
        gagal = [{"item": (f.get("source") or {}).get("name"), "assertion": f["error"].get("test"),
                  "jenis": f["error"].get("name")}
                  for f in run["failures"]]
        ringkas = {"newman": NEWMAN, "request": run["stats"]["requests"], "assertion": run["stats"]["assertions"],
                   "folder": [f["name"] for f in json.loads((POSTMAN / "PLKK-Security.postman_collection.json").read_text(encoding="utf-8"))["item"]],
                   "gagal": gagal}
        print(json.dumps(ringkas, indent=1, ensure_ascii=False))
        if args.laporan:
            Path(args.laporan).write_text(json.dumps(ringkas, indent=1, ensure_ascii=False), encoding="utf-8")
        if not args.ci:
            print(f"Log lokal (data sintetis): {tmp / 'newman-cli.txt'}")
        tidak_lengkap = any(not stat["total"] or stat["pending"] or stat["failed"]
                            for stat in (ringkas["request"], ringkas["assertion"]))
        return 1 if gagal or tidak_lengkap or hasil.returncode else 0
    finally:
        for proses, log in server:
            proses.terminate()
            try:
                proses.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proses.kill()
            log.close()
        if args.ci:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
