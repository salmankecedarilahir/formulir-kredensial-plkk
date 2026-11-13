"""Berkas deployment VPS (deploy/vps/, requirements-vps.txt): properti keamanan dijaga lewat test statis.

Tidak menjalankan Nginx/systemd/PostgreSQL (itu diverifikasi di Linux terpisah; lihat docs/DEPLOY-VPS.md). Di sini yang dijaga:
header alamat klien ditimpa Nginx, /media/ tertutup, hanya loopback, skrip audit tidak memuat perintah pengubah, skrip
backup tidak menghapus, contoh environment diterima oleh pagar pengaman aplikasi, dan Vercel (requirements.txt) tidak tersentuh.
"""

import json
import re
import runpy
import shutil
import subprocess
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from apps.core.tests.test_deploy_settings import KUNCI_PANJANG, jalankan_python

BASE = Path(settings.BASE_DIR)
VPS = BASE / "deploy" / "vps"


def baca(*bagian):
    return (VPS.joinpath(*bagian)).read_text(encoding="utf-8")


def tanpa_komentar(teks):
    return "\n".join(b for b in teks.splitlines() if not b.lstrip().startswith("#"))


class BerkasAdaTests(SimpleTestCase):
    def test_semua_berkas_ada(self):
        for rel in (
            "gunicorn.conf.py", "plkk.env.example", "nginx/plkk-private.conf", "systemd/plkk.service", "systemd/plkk-backup.service",
            "systemd/plkk-backup.timer", "scripts/audit-readonly.sh", "scripts/backup-postgres.sh", "scripts/backup-dokumen.sh", "scripts/restore-postgres.sh",
            "sql/jumlah-baris.sql",
        ):
            self.assertTrue((VPS / rel).is_file(), rel)
        for rel in ("docs/DEPLOY-VPS.md", "docs/MIGRASI-DATA-VPS.md", "requirements-vps.txt"):
            self.assertTrue((BASE / rel).is_file(), rel)

    def test_akhir_baris_lf_dan_aturan_gitattributes(self):
        for berkas in VPS.rglob("*"):
            if berkas.is_file():
                self.assertNotIn(b"\r\n", berkas.read_bytes(), f"{berkas.name} berakhir baris CRLF")
        self.assertIn("deploy/vps/** text eol=lf", (BASE / ".gitattributes").read_text(encoding="utf-8"))


class DependensiTests(SimpleTestCase):
    def test_gunicorn_di_pin_dan_vercel_tidak_tersentuh(self):
        vps = (BASE / "requirements-vps.txt").read_text(encoding="utf-8")
        self.assertIn("-r requirements.txt", vps)
        self.assertRegex(vps, r"(?m)^gunicorn==\d+\.\d+\.\d+")
        utama = (BASE / "requirements.txt").read_text(encoding="utf-8")
        self.assertNotIn("gunicorn", utama.lower())  # build Vercel tidak menarik paket khusus VPS


class GunicornTests(SimpleTestCase):
    def test_konfigurasi_aman(self):
        konf = runpy.run_path(str(VPS / "gunicorn.conf.py"))
        self.assertTrue(konf["bind"].startswith("unix:"))  # tidak ada port TCP
        self.assertEqual((konf["worker_class"], konf["threads"]), ("sync", 1))
        self.assertGreater(konf["timeout"], 150)  # di atas OCR_BATAS_WAKTU_TOTAL_DETIK default mode vps
        self.assertGreater(konf["max_requests"], 0)
        # Format log akses tanpa query string (%(q)s), User-Agent (%(a)s), Referer (%(f)s), dan header lain.
        for terlarang in ("%(q)s", "%(a)s", "%(f)s", "%(r)s", "%({"):
            self.assertNotIn(terlarang, konf["access_log_format"])
        self.assertEqual((konf["accesslog"], konf["errorlog"]), ("-", "-"))  # ke journald


class NginxTests(SimpleTestCase):
    def setUp(self):
        self.teks = baca("nginx", "plkk-private.conf")
        self.aktif = tanpa_komentar(self.teks)

    def test_hanya_loopback_dan_tidak_membajak_server_lain(self):
        listen = re.findall(r"(?m)^\s*listen\s+([^;]+);", self.aktif)
        self.assertEqual(listen, ["127.0.0.1:8443 ssl"])
        self.assertNotIn("default_server", self.aktif)
        self.assertNotRegex(self.aktif, r"listen\s+(80|443|0\.0\.0\.0|\[::\]|\*)")

    def test_header_alamat_klien_ditimpa_bukan_ditambah(self):
        self.assertIn("proxy_set_header X-Real-IP       $remote_addr;", self.aktif)
        self.assertIn("proxy_set_header X-Forwarded-For $remote_addr;", self.aktif)
        self.assertNotIn("$proxy_add_x_forwarded_for", self.aktif)  # akan menambah ke header buatan klien
        self.assertIn("proxy_set_header X-Forwarded-Proto https;", self.aktif)  # skema tetap, bukan dari klien
        self.assertNotRegex(self.aktif, r"X-Forwarded-Proto\s+\$")
        self.assertIn("proxy_set_header Host $http_host;", self.aktif)

    def test_media_tidak_pernah_disajikan(self):
        self.assertRegex(self.aktif, r"location \^~ /media/ \{\s*return 404;")
        self.assertNotIn("/var/lib/plkk", self.aktif)  # tidak ada alias/root ke folder dokumen
        self.assertEqual(re.findall(r"(?m)^\s*alias\s+([^;]+);", self.aktif), ["/opt/plkk/static/"])

    def test_batas_dan_pengerasan(self):
        self.assertIn("server_tokens off;", self.aktif)
        ukuran = int(re.search(r"client_max_body_size\s+(\d+)m;", self.aktif).group(1))
        self.assertGreaterEqual(ukuran, 20)  # >= batas PDF bertanda tangan (20 MB)
        self.assertIn("TLSv1.2 TLSv1.3", self.aktif)
        self.assertIn("limit_req zone=plkk_umum", self.aktif)
        self.assertNotIn("proxy_cache ", self.aktif.replace("proxy_cache off;", ""))  # halaman per-browser tidak boleh di-cache
        # Log tanpa query string dan tanpa User-Agent/Referer.
        self.assertNotIn("$request_uri", self.aktif)
        self.assertNotIn("$http_user_agent", self.aktif)
        self.assertNotIn("$http_referer", self.aktif)

    def test_timeout_proxy_di_atas_timeout_gunicorn(self):
        konf = runpy.run_path(str(VPS / "gunicorn.conf.py"))
        baca_detik = int(re.search(r"proxy_read_timeout\s+(\d+)s;", self.aktif).group(1))
        self.assertGreater(baca_detik, konf["timeout"])

    def test_nama_global_diawali_plkk_agar_tidak_bentrok(self):
        for nama in re.findall(r"(?m)^\s*(?:upstream|limit_req_zone .*zone=|limit_conn_zone .*zone=|log_format)\s*([A-Za-z0-9_]+)", self.aktif):
            self.assertTrue(nama.startswith("plkk_"), nama)


class SystemdTests(SimpleTestCase):
    def setUp(self):
        self.unit = tanpa_komentar(baca("systemd", "plkk.service"))

    def test_tidak_berjalan_sebagai_root_dan_memakai_envfile(self):
        self.assertRegex(self.unit, r"(?m)^User=plkk$")
        self.assertNotRegex(self.unit, r"(?m)^User=root")
        self.assertIn("EnvironmentFile=/etc/plkk/plkk.env", self.unit)
        self.assertIn("/opt/plkk/venv/bin/gunicorn --config /opt/plkk/app/deploy/vps/gunicorn.conf.py config.wsgi:application", self.unit)

    def test_pengerasan_dan_batas_sumber_daya(self):
        for arahan in ("NoNewPrivileges=true", "ProtectSystem=strict", "ProtectHome=true", "PrivateTmp=true", "PrivateDevices=true", "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6"):
            self.assertIn(arahan, self.unit)
        self.assertRegex(self.unit, r"(?m)^MemoryMax=\d+M$")
        self.assertRegex(self.unit, r"(?m)^ReadWritePaths=/var/lib/plkk$")  # satu-satunya folder tulis

    def test_tidak_ada_rahasia_dalam_unit(self):
        for berkas in (VPS / "systemd").iterdir():
            self.assertNotRegex(berkas.read_text(encoding="utf-8"), r"(?i)(SECRET|PASSWORD|TOKEN)\s*=\s*\S")

    def test_backup_timer_tidak_diaktifkan_otomatis_dan_tidak_menghapus(self):
        servis = tanpa_komentar(baca("systemd", "plkk-backup.service"))
        self.assertNotRegex(servis, r"\b(rm|find|delete)\b")


class ContohEnvTests(SimpleTestCase):
    def aktif(self):
        hasil = {}
        for baris in baca("plkk.env.example").splitlines():
            if baris.strip() and not baris.lstrip().startswith("#"):
                kunci, _, nilai = baris.partition("=")
                hasil[kunci.strip()] = nilai.strip()
        return hasil

    def test_tidak_mengaktifkan_login_dan_tidak_membuka_debug(self):
        env = self.aktif()
        self.assertEqual(env["DJANGO_LINGKUNGAN"], "vps")
        self.assertEqual(env["AUTH_WAJIB"], "False")  # tidak mengaktifkan login sepihak
        self.assertNotIn("DJANGO_DEBUG", env)
        self.assertNotIn("DJANGO_IZINKAN_DB_REMOTE", env)
        self.assertNotIn("BLOB_READ_WRITE_TOKEN", env)  # token Blob tidak disimpan di server

    def test_tanpa_rahasia_nyata(self):
        env = self.aktif()
        self.assertTrue(env["DJANGO_SECRET_KEY"].startswith("GANTI"))
        self.assertEqual(env["HAPUS_DRAFT_SECRET"], "")
        self.assertNotRegex(baca("plkk.env.example"), r"postgres(ql)?://[^\s:]+:[^\s@]+@")  # tidak ada URL dengan password

    def test_diterima_pagar_pengaman_aplikasi(self):
        """Contoh env harus benar-benar bisa dipakai: hanya rahasia/jalur khusus mesin yang diganti."""
        env = self.aktif()
        tmp = Path(tempfile.gettempdir()) / "plkk-uji-contoh-env"
        env.update({"DJANGO_SECRET_KEY": KUNCI_PANJANG, "DJANGO_MEDIA_ROOT": str(tmp / "storage"), "DJANGO_STATIC_ROOT": str(tmp / "static")})
        hasil = jalankan_python(
            "import os, json; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings');"
            "from django.conf import settings as s; print(json.dumps([s.DEBUG, s.AUTH_WAJIB, s.IP_KLIEN_HEADER, s.OCR_ENGINE]))",
            env,
        )
        self.assertEqual(hasil.returncode, 0, hasil.stderr[-600:])
        self.assertEqual(json.loads(hasil.stdout.strip().splitlines()[-1]), [False, False, "X-Real-IP", "tesserocr"])


MUTASI = re.compile(
    r"(?<![\w-])(rm|mv|cp|chmod|chown|mkdir|touch|ln|dd|kill|pkill|killall|useradd|usermod|userdel|passwd|curl|wget|scp|rsync|tee|"
    r"systemctl\s+(start|stop|restart|reload|enable|disable|mask|unmask|daemon-reload|edit|set-)|"
    r"service\s+\S+\s+(start|stop|restart|reload)|apt(-get)?\s+(install|remove|purge|update|upgrade|dist-upgrade|autoremove)|"
    r"dpkg\s+-i|pip3?\s+install|ufw\s+(allow|deny|enable|disable|delete|reset|route)|iptables\s+-[AIDFPXR]|nft\s+(add|delete|flush)|"
    r"sed\s+-[a-zA-Z]*i|truncate|shred|mount|umount|swapoff|swapon\s+/|reboot|shutdown|halt)(?![\w-])"
)


class SkripTests(SimpleTestCase):
    def test_sintaks_bash_valid(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash tidak tersedia")
        for nama in ("audit-readonly.sh", "backup-postgres.sh", "backup-dokumen.sh", "restore-postgres.sh"):
            hasil = subprocess.run([bash, "-n", str(VPS / "scripts" / nama)], capture_output=True, text=True, timeout=30)
            self.assertEqual(hasil.returncode, 0, f"{nama}: {hasil.stderr}")

    def test_skrip_dapat_dieksekusi_di_git(self):
        """systemd menjalankan skrip backup langsung (ExecStart): tanpa bit eksekusi -> Permission denied di VPS."""
        git = shutil.which("git")
        if not git:
            self.skipTest("git tidak tersedia")
        hasil = subprocess.run([git, "-C", str(BASE), "ls-files", "-s", "deploy/vps/scripts"], capture_output=True, text=True, timeout=30)
        mode = {baris.split()[-1]: baris.split()[0] for baris in hasil.stdout.splitlines() if baris.strip()}
        if not mode:
            self.skipTest("berkas belum ter-track di git (bukan checkout git)")
        for nama, m in mode.items():
            self.assertEqual(m, "100755", f"{nama} harus executable di git")

    def test_skrip_audit_tidak_memuat_perintah_pengubah(self):
        kode = tanpa_komentar(baca("scripts", "audit-readonly.sh"))
        kode = re.sub(r'"[^"\n]*"', '""', kode)  # abaikan teks di dalam tanda kutip (pesan untuk pengguna)
        kode = re.sub(r"'[^'\n]*'", "''", kode)
        kode = re.sub(r"\bgetent\s+(passwd|group)\b", "getent DB", kode)  # `getent passwd/group` hanya MEMBACA database pengguna
        self.assertEqual([m[0] for m in MUTASI.findall(kode)], [], "skrip audit tidak boleh memuat perintah yang mengubah server")
        # Pengalihan keluaran hanya ke /dev/null atau ke stderr/stdout (tidak pernah menulis berkas).
        sisa = re.sub(r"(\d?>/dev/null|\d>&\d|>&\d|&>/dev/null)", "", kode)
        self.assertNotRegex(sisa, r"(?<![<-])>{1,2}\s*[\w$/.]")
        self.assertIn('PAKAI_SUDO="sudo -n"', baca("scripts", "audit-readonly.sh"))  # sudo hanya non-interaktif
        self.assertNotRegex(kode, r"\bsudo\b")  # di luar teks berkutip, sudo hanya lewat $PAKAI_SUDO ("sudo -n")

    def test_skrip_audit_tidak_membaca_rahasia(self):
        kode = tanpa_komentar(baca("scripts", "audit-readonly.sh"))
        for terlarang in ("printenv", "env |", "/proc/*/environ", "id_rsa", ".ssh/", "shadow", "ps aux", "ps -ef", "args", "cat /etc/nginx"):
            self.assertNotIn(terlarang, kode, terlarang)

    def test_skrip_backup_tidak_pernah_menghapus_atau_menimpa(self):
        for nama, penjaga in (("backup-postgres.sh", '[ ! -e "$berkas" ]'), ("backup-dokumen.sh", '[ ! -e "$b" ]')):
            kode = tanpa_komentar(baca("scripts", nama))
            self.assertNotRegex(kode, r"(?<![\w-])(rm|unlink|shred|truncate)(?![\w-])", nama)
            self.assertNotRegex(kode, r"(?i)\bDROP\b|\bDELETE\b|\bTRUNCATE\b|--delete|--remove-files", nama)
            self.assertIn(penjaga, kode, nama)  # menolak menimpa berkas yang sudah ada
            self.assertIn("mv -n", kode, nama)
            self.assertNotRegex(kode, r"(?<![\w-])mv\s+(?!-n)", nama)

    def test_unit_backup_menjalankan_database_lalu_dokumen(self):
        servis = tanpa_komentar(baca("systemd", "plkk-backup.service"))
        exec_ = re.findall(r"(?m)^ExecStart=(\S+)", servis)
        self.assertEqual([Path(e).name for e in exec_], ["backup-postgres.sh", "backup-dokumen.sh"])
        self.assertIn("ReadWritePaths=/var/backups/plkk", servis)

    def test_skrip_restore_hanya_ke_database_baru(self):
        kode = tanpa_komentar(baca("scripts", "restore-postgres.sh"))
        self.assertIn("sudah ada. Skrip ini tidak menimpa database", kode)
        self.assertLess(kode.index("CREATE DATABASE"), kode.index("DROP DATABASE IF EXISTS"))  # hanya membersihkan yang baru dibuatnya
        self.assertEqual(len(re.findall(r"DROP DATABASE", kode)), 1)
        self.assertNotIn("--clean", kode)  # pg_restore --clean menghapus objek existing
        self.assertIn("--single-transaction", kode)

    def test_hitung_baris_gagal_tertutup_dan_tanpa_libxml(self):
        """Regresi: query_to_xml gagal di PostgreSQL tanpa libxml, psql tetap exit 0, dua hasil kosong dianggap 'SAMA'."""
        sql = "\n".join(b for b in baca("sql", "jumlah-baris.sql").splitlines() if not b.lstrip().startswith("--"))
        self.assertNotIn("query_to_xml", sql)
        self.assertIn("\\gexec", sql)
        for nama in ("backup-postgres.sh", "restore-postgres.sh"):
            kode = tanpa_komentar(baca("scripts", nama))
            baris_psql = [b for b in kode.splitlines() if '"$SQL_BARIS"' in b]
            self.assertTrue(baris_psql, nama)
            for b in baris_psql:
                self.assertIn("ON_ERROR_STOP=1", b, nama)
                self.assertNotIn("| tee", b, nama)
            self.assertRegex(kode, r"\[ -s ", nama)  # hasil kosong = gagal, bukan cocok
        restore = tanpa_komentar(baca("scripts", "restore-postgres.sh"))
        self.assertRegex(restore, r"(?s)BERBEDA.*exit 4")  # selisih jumlah baris = exit bukan 0

    def test_sql_jumlah_baris_hanya_select(self):
        sql = tanpa_komentar(baca("sql", "jumlah-baris.sql").replace("--", "#"))
        self.assertNotRegex(sql, r"(?i)\b(insert|update|delete|drop|alter|create|truncate|grant)\b")
