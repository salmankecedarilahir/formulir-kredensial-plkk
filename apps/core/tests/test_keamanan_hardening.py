"""Regression test security-hardening 2026-11-25 (docs/SECURITY-AUDIT.md). Semua akun, sandi, alamat IP, dan data FIKTIF.

Setiap kelas memetakan ke temuan/kontrol: header (#8/#17), gerbang Production wajib login (#5/#22), pembatas per akun (#25),
jejak audit autentikasi (#33), alamat klien (#11/#25), penelusuran bypass pemeliharaan (#22), CORS/CSRF (#14/#15),
kuota sumber daya (#12), konfigurasi produksi (#18/#20/#31) dan system check deploy.
"""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.checks import run_checks
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse

from apps.core import kuota
from apps.core.tests.test_pemeliharaan import ADMIN, HIDUP, MATI, TOKEN_CABANG, Dasar, masuk_pemeliharaan
from apps.core.tests.test_pemeliharaan_admin import semua_rute
from apps.documents import services as dokumen_services
from apps.documents.models import Dokumen, JenisDokumen
from apps.kredensial import pemilik, pin
from apps.kredensial.models import Kredensial
from apps.monitoring.models import LogAutentikasi, PercobaanLoginMonitoring
from apps.monitoring.tests.base import SANDI_UJI, akun, masuk

BASE_DIR = Path(settings.BASE_DIR)
SANDI_SALAH = "Sandi-Salah-Fiktif-0000!"


def pdf_mini():
    """PDF sah satu halaman kosong (dibuat pypdf), untuk uji upload."""
    import io

    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# #8 / #17 Header keamanan pada SEMUA respons
# ---------------------------------------------------------------------------


class HeaderKeamananTest(Dasar, TestCase):
    def periksa(self, r):
        csp = r["Content-Security-Policy"]
        for arahan in ("default-src 'self'", "script-src 'self'", "object-src 'none'", "frame-ancestors 'none'",
                       "base-uri 'none'", "form-action 'self'"):
            self.assertIn(arahan, csp)
        self.assertNotIn("unsafe-eval", csp)
        self.assertNotIn("script-src 'self' 'unsafe-inline'", csp)
        self.assertEqual(r["X-Frame-Options"], "DENY")
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        self.assertEqual(r["Cross-Origin-Resource-Policy"], "same-origin")
        self.assertIn("camera=()", r["Permissions-Policy"])

    @override_settings(**MATI)
    def test_halaman_biasa(self):
        r = self.client.get(reverse("kredensial:dashboard"))
        self.assertEqual(r.status_code, 200)
        self.periksa(r)
        self.assertIn("no-store", r["Cache-Control"])

    @override_settings(**HIDUP)
    def test_halaman_503_pemeliharaan_juga_lengkap(self):
        """Dulu: 503 dibuat sebelum XFrameOptionsMiddleware sehingga tanpa X-Frame-Options (bukti Production 2026-11-25)."""
        r = self.client.get("/kredensial/1/")
        self.assertEqual(r.status_code, 503)
        self.periksa(r)

    @override_settings(**HIDUP)
    def test_halaman_masuk_dan_sehat(self):
        for url in (reverse("pemeliharaan:masuk"), reverse("monitoring:masuk"), reverse("sehat")):
            self.periksa(self.client.get(url))

    def test_tidak_ada_script_inline_di_template(self):
        """CSP script-src 'self' tanpa 'unsafe-inline': template tidak boleh memuat <script> inline yang dieksekusi."""
        import re

        pelanggar = []
        for berkas in list((BASE_DIR / "templates").rglob("*.html")) + list((BASE_DIR / "apps").rglob("templates/**/*.html")):
            teks = berkas.read_text(encoding="utf-8")
            for tag in re.findall(r"<script\b[^>]*>", teks):
                if "src=" not in tag and "application/json" not in tag:
                    pelanggar.append(f"{berkas.relative_to(BASE_DIR)}: {tag}")
            if re.search(r"\son[a-z]+\s*=\s*\"", teks) or "javascript:" in teks:
                pelanggar.append(f"{berkas.relative_to(BASE_DIR)}: handler inline")
        self.assertEqual(pelanggar, [])


# ---------------------------------------------------------------------------
# #5 / #22 Gerbang "Production wajib login"
# ---------------------------------------------------------------------------


@override_settings(**dict(MATI, PLKK_TERTUTUP_TANPA_LOGIN=True))
class GerbangWajibLoginTest(Dasar, TestCase):
    """Saklar pemeliharaan MATI tetapi AUTH_WAJIB juga mati dan publik tidak diizinkan -> tetap tertutup kecuali plkkmonitor."""

    def test_anonim_dan_cookie_cabang_tertutup(self):
        klien = Client()
        klien.cookies[pemilik.NAMA_COOKIE] = TOKEN_CABANG
        for url in ("/", "/kredensial/baru/", f"/kredensial/{self.rs_cabang.pk}/", "/faskes/api/kantor/?wilayah=1"):
            self.assertEqual(klien.get(url).status_code, 503, url)
        self.assertEqual(klien.post("/kredensial/baru/", {}).status_code, 503)

    def test_sehat_dan_halaman_masuk_tetap_ada(self):
        self.assertEqual(self.client.get(reverse("sehat")).status_code, 200)
        self.assertEqual(self.client.get(reverse("pemeliharaan:masuk")).status_code, 200)
        self.assertEqual(self.client.get(reverse("monitoring:masuk")).status_code, 200)

    def test_plkkmonitor_tetap_bisa_bekerja(self):
        klien = Client()
        self.assertEqual(masuk_pemeliharaan(klien).status_code, 302)
        self.assertEqual(klien.get("/").status_code, 200)


class NilaiSettingsProduksiTest(TestCase):
    """Settings dievaluasi di proses terpisah dengan environment Vercel tiruan (tanpa rahasia nyata)."""

    def nilai(self, **env):
        kode = ("import json, django; from django.conf import settings as s; "
                "print(json.dumps([s.PLKK_TERTUTUP_TANPA_LOGIN, s.PLKK_MAINTENANCE_MODE, s.SESSION_COOKIE_NAME, s.DEBUG, "
                "s.SECURE_HSTS_SECONDS, s.IP_KLIEN_HEADER]))")
        dasar = {k: v for k, v in os.environ.items() if not k.startswith(("VERCEL", "PLKK_", "DJANGO_", "AUTH_", "DATABASE"))}
        dasar.update({"DJANGO_SETTINGS_MODULE": "config.settings", "DJANGO_SECRET_KEY": "uji-sintetis-" + "x" * 40,
                      "DJANGO_ALLOWED_HOSTS": "contoh.invalid", "DOKUMEN_STORAGE": "filesystem", **env})
        keluar = subprocess.run([sys.executable, "-c", kode], cwd=BASE_DIR, env=dasar, capture_output=True, text=True, check=True)
        return json.loads(keluar.stdout.strip().splitlines()[-1])

    def test_vercel_production_tanpa_login_tertutup(self):
        tertutup, maint, cookie, debug, hsts, _ = self.nilai(VERCEL="1", VERCEL_ENV="production", DJANGO_DEBUG="True")
        self.assertTrue(tertutup)
        self.assertFalse(debug)
        self.assertTrue(cookie.startswith("__Host-"))
        self.assertEqual(hsts, 0)  # edge Vercel sudah mengirim HSTS 2 tahun

    def test_override_eksplisit_membuka_publik(self):
        self.assertFalse(self.nilai(VERCEL="1", VERCEL_ENV="production", PLKK_IZINKAN_TANPA_LOGIN="True")[0])

    def test_preview_selalu_pemeliharaan_sampai_data_terisolasi(self):
        self.assertTrue(self.nilai(VERCEL="1", VERCEL_ENV="preview")[1])
        self.assertFalse(self.nilai(VERCEL="1", VERCEL_ENV="preview", PLKK_PREVIEW_DATA_TERISOLASI="True")[1])

    def test_server_non_vercel_hsts_dan_lokal_tidak_berubah(self):
        _, _, cookie, debug, hsts, ip = self.nilai(DJANGO_DEBUG="False")
        self.assertFalse(debug)
        self.assertEqual(hsts, 31536000)
        self.assertTrue(cookie.startswith("__Host-"))
        lokal = self.nilai(DJANGO_DEBUG="True")
        self.assertEqual((lokal[0], lokal[2]), (False, "sessionid"))


# ---------------------------------------------------------------------------
# #11 / #25 Alamat klien + pembatas per AKUN
# ---------------------------------------------------------------------------


class AlamatKlienTest(TestCase):
    def req(self, remote="203.0.113.9", **headers):
        return RequestFactory().get("/", REMOTE_ADDR=remote, **{f"HTTP_{k.upper().replace('-', '_')}": v for k, v in headers.items()})

    @override_settings(IP_KLIEN_HEADER="REMOTE_ADDR")
    def test_remote_addr_tidak_pernah_percaya_header(self):
        self.assertEqual(pin.alamat_klien(self.req(**{"x-real-ip": "198.51.100.1", "x-forwarded-for": "198.51.100.2"})),
                         "203.0.113.9")

    @override_settings(IP_KLIEN_HEADER="X-Real-IP")
    def test_header_hanya_dari_proxy_lokal(self):
        self.assertEqual(pin.alamat_klien(self.req(**{"x-real-ip": "198.51.100.1"})), "203.0.113.9")
        self.assertEqual(pin.alamat_klien(self.req(remote="127.0.0.1", **{"x-real-ip": "198.51.100.1"})), "198.51.100.1")
        self.assertEqual(pin.alamat_klien(self.req(remote="127.0.0.1", **{"x-forwarded-for": "198.51.100.7"})), "127.0.0.1")

    def test_kunci_akun_terpisah_dari_kunci_klien(self):
        self.assertNotEqual(pin.kunci_akun("plkkmonitor"), pin.kunci_klien(self.req(remote="plkkmonitor")))
        self.assertEqual(pin.kunci_akun(" PLKKmonitor "), pin.kunci_akun("plkkmonitor"))


@override_settings(IP_KLIEN_HEADER="", LOGIN_MAKS_GAGAL_PER_AKUN=10)
class PembatasPerAkunTest(TestCase):
    """Bukti temuan: dulu 5 gagal/klien saja -> dengan memutar IP, tebakan tak terbatas. Kini terkunci per akun."""

    @classmethod
    def setUpTestData(cls):
        cls.user = akun("pemantau-uji")

    def test_tebak_sandi_dari_banyak_ip_terkunci_per_akun(self):
        for i in range(10):
            r = masuk(Client(), sandi=SANDI_SALAH, HTTP_X_REAL_IP=f"198.51.100.{i + 1}")
            self.assertEqual(r.status_code, 200)
        klien = Client()
        r = masuk(klien, HTTP_X_REAL_IP="198.51.100.200")  # sandi BENAR dari IP baru pun ditolak
        self.assertEqual(r.status_code, 429)
        self.assertNotIn("_auth_user_id", klien.session.keys())
        self.assertTrue(LogAutentikasi.objects.filter(kejadian=LogAutentikasi.DITOLAK_PEMBATAS_AKUN, akun=self.user).exists())

    def test_username_tak_dikenal_diperlakukan_sama(self):
        for i in range(10):
            masuk(Client(), username="tidak-ada", sandi=SANDI_SALAH, HTTP_X_REAL_IP=f"198.51.100.{i + 1}")
        r = masuk(Client(), username="tidak-ada", sandi=SANDI_SALAH, HTTP_X_REAL_IP="198.51.100.201")
        self.assertEqual(r.status_code, 429)  # sama dengan akun nyata: tidak membocorkan keberadaan akun

    def test_berhasil_membersihkan_hitungan_akun(self):
        for i in range(9):
            masuk(Client(), sandi=SANDI_SALAH, HTTP_X_REAL_IP=f"198.51.100.{i + 1}")
        self.assertEqual(masuk(Client(), HTTP_X_REAL_IP="198.51.100.150").status_code, 302)
        self.assertFalse(PercobaanLoginMonitoring.objects.filter(kunci=pin.kunci_akun("pemantau-uji")).exists())

    def test_tabel_pembatas_galat_gagal_tertutup(self):
        with mock.patch("apps.monitoring.pembatas.PercobaanLoginMonitoring.objects.filter", side_effect=DatabaseError):
            self.assertTrue(__import__("apps.monitoring.pembatas", fromlist=["x"]).akun_terkunci("pemantau-uji"))


# ---------------------------------------------------------------------------
# #33 Jejak audit autentikasi
# ---------------------------------------------------------------------------


@override_settings(IP_KLIEN_HEADER="")
class JejakAuditAutentikasiTest(Dasar, TestCase):
    def test_masuk_berhasil_tercatat_dengan_sidik_sesi(self):
        klien = Client(HTTP_USER_AGENT="Peramban-Uji/1.0")
        self.assertEqual(masuk(klien, username=ADMIN, HTTP_X_REAL_IP="198.51.100.10").status_code, 302)
        log = LogAutentikasi.objects.get(kejadian=LogAutentikasi.MASUK_BERHASIL)
        self.assertEqual((log.pintu, log.akun, log.akun_username), (LogAutentikasi.PINTU_MONITORING, self.admin, ADMIN))
        self.assertEqual(log.sesi, hashlib.sha256(klien.session.session_key.encode()).hexdigest()[:16])
        self.assertEqual(log.agen, hashlib.sha256(b"Peramban-Uji/1.0").hexdigest()[:16])
        self.assertEqual(len(log.klien), 64)
        self.assertNotIn("198.51.100.10", str(list(LogAutentikasi.objects.values())))  # IP mentah tidak disimpan

    def test_gagal_tidak_menyimpan_teks_username_tak_dikenal_maupun_sandi(self):
        masuk(Client(), username=SANDI_UJI, sandi=SANDI_SALAH)  # sandi salah ketik di kolom username
        masuk(Client(), username=ADMIN, sandi=SANDI_SALAH)
        isi = str(list(LogAutentikasi.objects.values()))
        self.assertNotIn(SANDI_UJI, isi)
        self.assertNotIn(SANDI_SALAH, isi)
        gagal = list(LogAutentikasi.objects.filter(kejadian=LogAutentikasi.MASUK_GAGAL).values_list("akun_username", flat=True))
        self.assertEqual(sorted(gagal), ["", ADMIN])

    @override_settings(**HIDUP)
    def test_pintu_pemeliharaan_keluar_dan_ganti_akun_tercatat(self):
        klien = Client()
        self.assertEqual(masuk_pemeliharaan(klien).status_code, 302)
        klien.post(reverse("pemeliharaan:keluar"))
        kejadian = list(LogAutentikasi.objects.order_by("pk").values_list("kejadian", "pintu"))
        self.assertEqual(kejadian, [(LogAutentikasi.MASUK_BERHASIL, LogAutentikasi.PINTU_PEMELIHARAAN),
                                    (LogAutentikasi.KELUAR, LogAutentikasi.PINTU_PEMELIHARAAN)])

    def test_audit_tidak_tersedia_login_dibatalkan(self):
        klien = Client()
        with mock.patch("apps.monitoring.audit.LogAutentikasi.objects.create", side_effect=DatabaseError):
            r = masuk(klien, username=ADMIN)
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("_auth_user_id", klien.session.keys())
        self.assertEqual(klien.get(reverse("monitoring:dashboard")).status_code, 302)

    def test_sesi_kedaluwarsa_tercatat(self):
        klien = Client()
        masuk(klien, username=ADMIN)
        sesi = klien.session
        sesi["monitoring_aktivitas_terakhir"] = 0
        sesi.save()
        self.assertEqual(klien.get(reverse("monitoring:dashboard")).status_code, 302)
        self.assertTrue(LogAutentikasi.objects.filter(kejadian=LogAutentikasi.SESI_BERAKHIR, akun=self.admin).exists())


# ---------------------------------------------------------------------------
# #22 Penelusuran bypass pemeliharaan: SEMUA rute x metode x varian path
# ---------------------------------------------------------------------------


@override_settings(**HIDUP)
class PenelusuranBypassPemeliharaanTest(Dasar, TestCase):
    TERBUKA = {"pemeliharaan:halaman", "pemeliharaan:masuk", "pemeliharaan:keluar", "pemeliharaan:ganti_akun", "pemeliharaan:ping",
               "sehat", "monitoring:masuk", "monitoring:keluar"}

    def test_semua_rute_semua_metode_anonim_dan_cookie_cabang(self):
        klien_cabang = Client()
        klien_cabang.cookies[pemilik.NAMA_COOKIE] = TOKEN_CABANG
        lain = Client()
        lain.force_login(self.monitor_lain)  # akun berizin Monitoring tetapi bukan allowlist
        diperiksa = 0
        for nama, path in semua_rute():
            if nama in self.TERBUKA:
                continue
            for klien in (Client(), klien_cabang, lain):
                for metode in ("get", "post", "put", "patch", "delete", "options", "head"):
                    r = getattr(klien, metode)(path)
                    diperiksa += 1
                    if nama.startswith("monitoring:") and klien is lain:
                        self.assertIn(r.status_code, (302, 503), f"{metode.upper()} {path}")
                    else:
                        self.assertEqual(r.status_code, 503, f"{metode.upper()} {path} ({nama})")
        self.assertGreater(diperiksa, 900)

    def test_varian_path_dan_header_tidak_membuka(self):
        varian = ["/kredensial/1", "/kredensial//1/", "/static/../kredensial/1/", "/static/..%2fkredensial/1/",
                  "/kredensial/1/%2e%2e/", "/KREDENSIAL/1/", "/kredensial/1/;x", "/sehat/../kredensial/1/",
                  "/pemeliharaan/masuk/../../kredensial/1/", "/bpjstkoklokem/masuk/../ekspor/data/", "/kredensial%2f1/",
                  "/kredensial/1/%00", "/admin/", "/admin/login/", "/media/legalitas/x.pdf", "/storage/x.pdf"]
        for path in varian:
            for headers in ({}, {"HTTP_X_HTTP_METHOD_OVERRIDE": "GET"}, {"HTTP_X_ORIGINAL_URL": "/sehat/"},
                            {"HTTP_X_REWRITE_URL": "/sehat/"}, {"HTTP_X_FORWARDED_PREFIX": "/static"}):
                r = self.client.get(path, **headers)
                self.assertIn(r.status_code, (503, 404), f"{path} {headers}")
                self.assertNotEqual(r.status_code, 200)


# ---------------------------------------------------------------------------
# #14 / #15 CSRF dan CORS
# ---------------------------------------------------------------------------


@override_settings(**HIDUP)
class CsrfCorsTest(Dasar, TestCase):
    def test_post_aplikasi_tanpa_token_csrf_ditolak_untuk_admin(self):
        klien = Client(enforce_csrf_checks=True)
        self.assertEqual(masuk_pemeliharaan(klien).status_code, 302)
        for url in ("/kredensial/baru/", f"/kredensial/{self.rs_cabang.pk}/identitas/", reverse("pemeliharaan:ping"),
                    reverse("monitoring:ekspor_mulai")):
            self.assertEqual(klien.post(url, {}).status_code, 403, url)

    def test_tanpa_header_cors(self):
        for url in ("/", reverse("sehat"), reverse("monitoring:masuk"), reverse("pemeliharaan:masuk")):
            r = self.client.get(url, HTTP_ORIGIN="https://penyerang.invalid")
            self.assertFalse(r.has_header("Access-Control-Allow-Origin"), url)
            r = self.client.options(url, HTTP_ORIGIN="https://penyerang.invalid", HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST")
            self.assertFalse(r.has_header("Access-Control-Allow-Origin"), url)


# ---------------------------------------------------------------------------
# #12 Kuota sumber daya
# ---------------------------------------------------------------------------


@override_settings(**MATI)
class KuotaSumberDayaTest(Dasar, TestCase):
    def test_upload_melewati_kuota_ditolak_tanpa_menulis(self):
        k = self.rs_cabang
        with override_settings(KREDENSIAL_KUOTA_PENYIMPANAN_MB=1):
            Dokumen.objects.create(kredensial=k, jenis=JenisDokumen.SIP, file="legalitas/" + "a" * 32 + ".pdf",
                                   nama_file_asli="lama.pdf", tipe_file="PDF", ukuran_byte=1024 * 1024 - 10, sha256="0" * 64)
            sebelum = Dokumen.objects.count()
            with self.assertRaisesMessage(dokumen_services.DokumenError, "Kuota penyimpanan"):
                dokumen_services.upload_dokumen(kredensial=k, jenis=JenisDokumen.SIP, oleh=None,
                                                berkas=SimpleUploadedFile("sip.pdf", pdf_mini(), "application/pdf"))
            self.assertEqual(Dokumen.objects.count(), sebelum)

    def test_batas_pengajuan_per_browser(self):
        req = RequestFactory().post("/kredensial/baru/")
        req.user = type("Anon", (), {"is_authenticated": False})()
        req._pemilik_browser = pemilik.hash_token(TOKEN_CABANG)
        with override_settings(KREDENSIAL_MAKS_PENGAJUAN_PER_HARI=2, KREDENSIAL_PER_BROWSER_AKTIF=True, AUTH_WAJIB=False):
            kuota.pastikan_batas_pengajuan(req)  # 1 pengajuan milik browser ini
            Kredensial.objects.create(faskes=self.rs_2, periode=2027, pemilik_browser=req._pemilik_browser)
            with self.assertRaises(kuota.KuotaHabis):
                kuota.pastikan_batas_pengajuan(req)


@override_settings(KREDENSIAL_PER_BROWSER_AKTIF=False, PLKK_MAINTENANCE_MODE=False, DEBUG=False)
class IdRaksasaTest(TestCase):
    """Bukti temuan: /kredensial/<25 digit>/ -> HTTP 500 (OverflowError SQLite). Kini 404."""

    def test_id_di_luar_bigint_404(self):
        besar = "9" * 25
        c = Client(raise_request_exception=False)
        for url in (f"/kredensial/{besar}/", f"/kredensial/{besar}/legalitas/dokumen/1/unduh/",
                    f"/kredensial/1/legalitas/dokumen/{besar}/unduh/", f"/kredensial/{besar}/dokumen-akhir/v{besar}/unduh/",
                    f"/bpjstkoklokem/kanwil/{besar}/"):
            self.assertIn(c.get(url).status_code, (404, 302), url)


# ---------------------------------------------------------------------------
# System check deploy
# ---------------------------------------------------------------------------


class SystemCheckKeamananTest(TestCase):
    def ids(self, **kw):
        with override_settings(**kw):
            return {m.id for m in run_checks(include_deployment_checks=True) if m.id.startswith("core.")}

    def test_peringatan(self):
        self.assertIn("core.W001", self.ids(EM_VERCEL=False, DEBUG=False, IP_KLIEN_HEADER=""))
        self.assertNotIn("core.W001", self.ids(EM_VERCEL=False, DEBUG=False, IP_KLIEN_HEADER="X-Real-IP"))
        self.assertIn("core.W002", self.ids(EM_VERCEL=True, VERCEL_ENV="production", AUTH_WAJIB=False, PLKK_IZINKAN_TANPA_LOGIN=True))
        self.assertIn("core.W003", self.ids(AUTH_WAJIB=True, RBAC_CABANG_AKTIF=False))
        self.assertNotIn("core.W003", self.ids(AUTH_WAJIB=True, RBAC_CABANG_AKTIF=True))
