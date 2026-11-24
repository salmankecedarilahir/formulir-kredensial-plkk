"""Mode pemeliharaan (PLKK_MAINTENANCE_MODE): hanya akun allowlist (plkkmonitor) yang dapat membuka aplikasi dan Monitoring Nasional.

Semua akun, sandi, cookie, dan data FIKTIF. Skenario 1-20 sesuai daftar uji rilis pemeliharaan; akses plkkmonitor ke aplikasi
Kredensialing PLKK (alur formulir, Export PDF, daftar rute) diuji di test_pemeliharaan_admin.py.
"""

import re

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse

from apps.core import pemeliharaan
from apps.documents.models import Dokumen
from apps.kredensial import pemilik
from apps.kredensial.models import Kredensial
from apps.monitoring.models import DraftDihapus, LogEksporMonitoring, PercobaanLoginMonitoring
from apps.monitoring.tests.base import SANDI_UJI, DataMonitoring, akun
from apps.plkb.models import KredensialPLKB

PRODUCTION = dict(AUTH_WAJIB=False, KREDENSIAL_PER_BROWSER_AKTIF=True, PLKB_AKTIF=True)
HIDUP = dict(PRODUCTION, PLKK_MAINTENANCE_MODE=True)
MATI = dict(PRODUCTION, PLKK_MAINTENANCE_MODE=False)
ADMIN = "plkkmonitor"
TOKEN_CABANG = "C" * 43
TOKEN_FASKES = "F" * 43
JUDUL = "Akses Sementara Dibatasi"


def izin(codename):
    return Permission.objects.get(content_type__app_label="monitoring", codename=codename)


def token_dari(response):
    return re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', response.content.decode()).group(1)


def masuk_pemeliharaan(klien, username=ADMIN, sandi=SANDI_UJI):
    """Masuk lewat halaman masuk pemeliharaan sungguhan (CSRF ditegakkan bila klien enforce_csrf_checks)."""
    token = token_dari(klien.get(reverse("pemeliharaan:masuk")))
    return klien.post(reverse("pemeliharaan:masuk"), {"csrfmiddlewaretoken": token, "username": username, "password": sandi})


def sidik(data):
    """Sidik data yang tidak boleh berubah selama pemeliharaan (jumlah + kolom status/skor)."""
    return (
        list(Kredensial.objects.order_by("pk").values_list("pk", "status", "updated_at", "pemilik_browser")),
        list(KredensialPLKB.objects.order_by("pk").values_list("pk", "selesai", "revisi", "updated_at")),
        Dokumen.objects.count(), DraftDihapus.objects.count(), get_user_model().objects.count(),
        sorted(get_user_model().objects.get(username=ADMIN).user_permissions.values_list("codename", flat=True)),
    )


class Dasar(DataMonitoring):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        cls.rs_cabang = cls.rs(cls.rs_1)
        Kredensial.objects.filter(pk=cls.rs_cabang.pk).update(pemilik_browser=pemilik.hash_token(TOKEN_CABANG))
        cls.plkb_faskes = cls.plkb(cls.w_a, cls.k_a1, "PLKB Sintetis Satu")
        KredensialPLKB.objects.filter(pk=cls.plkb_faskes.pk).update(pemilik_browser=pemilik.hash_token(TOKEN_FASKES))
        cls.admin = akun(ADMIN)
        cls.admin.user_permissions.add(izin("kelola_draft"))
        cls.monitor_lain = akun("pemantau-lain")

    def assertPemeliharaan(self, response, *, json=False):
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response["Retry-After"], pemeliharaan.RETRY_AFTER_DETIK)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("private", response["Cache-Control"])
        self.assertIn("Cookie", response["Vary"])
        self.assertIn("noindex", response["X-Robots-Tag"])
        if json:
            self.assertEqual(response.json()["galat"], "PEMELIHARAAN")
        elif response.request["REQUEST_METHOD"] != "HEAD":
            self.assertContains(response, JUDUL, status_code=503)


# 1 + 19 -----------------------------------------------------------------------------------------------------------------

@override_settings(**MATI)
class SaklarMatiTests(Dasar, TestCase):
    def test_01_flag_off_aplikasi_normal(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get(reverse("kredensial:baru")).status_code, 200)
        self.assertEqual(self.client.get(reverse("monitoring:masuk")).status_code, 200)
        self.client.cookies[pemilik.NAMA_COOKIE] = TOKEN_CABANG
        self.assertIn(self.client.get(reverse("kredensial:detail", args=[self.rs_cabang.pk])).status_code, (200, 302))

    def test_01_rute_pemeliharaan_tidak_ada_saat_mati(self):
        for url in ("/pemeliharaan/", reverse("pemeliharaan:masuk")):
            self.assertEqual(self.client.get(url).status_code, 404, url)
        for url in (reverse("pemeliharaan:keluar"), reverse("pemeliharaan:ganti_akun"), reverse("pemeliharaan:masuk")):
            self.assertEqual(self.client.post(url).status_code, 404, url)

    def test_sehat_selalu_tersedia_tanpa_data(self):
        r = self.client.get("/sehat/")
        self.assertEqual((r.status_code, r.json()), (200, {"status": "ok"}))
        self.assertIn("no-cache", r["Cache-Control"])

    def test_19_flag_off_mengembalikan_akses_normal(self):
        with override_settings(PLKK_MAINTENANCE_MODE=True):
            self.assertEqual(self.client.get("/").status_code, 503)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.client.force_login(self.monitor_lain)
        self.assertEqual(self.client.get(reverse("kredensial:baru")).status_code, 200)


# 2-20 -------------------------------------------------------------------------------------------------------------------

@override_settings(**HIDUP)
class SaklarHidupTests(Dasar, TestCase):
    def test_02_anonim_dibatasi_dan_awalan_monitoring_tidak_terungkap(self):
        for url in ("/", reverse("kredensial:baru"), reverse("plkb:baru"), "/pemeliharaan/", "/tidak-ada/",
                    f"/{self._prefiks()}/", reverse("monitoring:dashboard"), reverse("monitoring:ekspor")):
            with self.subTest(url=url):
                r = self.client.get(url)
                self.assertPemeliharaan(r)
                self.assertContains(r, reverse("pemeliharaan:masuk"), status_code=503)
                self.assertNotContains(r, self._prefiks(), status_code=503)
                self.assertNotContains(r, "Anda masuk sebagai", status_code=503)
        self.assertPemeliharaan(self.client.head("/"))

    def test_03_cabang_dengan_cookie_pemilik_dibatasi(self):
        self.client.cookies[pemilik.NAMA_COOKIE] = TOKEN_CABANG
        for url in (reverse("kredensial:detail", args=[self.rs_cabang.pk]), reverse("kredensial:identitas", args=[self.rs_cabang.pk]),
                    reverse("kredensial:legalitas", args=[self.rs_cabang.pk]), reverse("kredensial:review", args=[self.rs_cabang.pk])):
            with self.subTest(url=url):
                self.assertPemeliharaan(self.client.get(url))

    def test_04_faskes_plkb_dengan_cookie_pemilik_dibatasi(self):
        self.client.cookies[pemilik.NAMA_COOKIE] = TOKEN_FASKES
        for url in (reverse("plkb:detail", args=[self.plkb_faskes.pk]), reverse("plkb:formulir", args=[self.plkb_faskes.pk]),
                    reverse("plkb:hasil", args=[self.plkb_faskes.pk])):
            with self.subTest(url=url):
                self.assertPemeliharaan(self.client.get(url))

    def test_05_akun_monitoring_lain_dibatasi(self):
        # Halaman masuk Monitoring tetap terbuka, tetapi setelah masuk akun non-allowlist tetap ditahan di halaman pemeliharaan.
        r = self.client.post(reverse("monitoring:masuk"), {"username": "pemantau-lain", "password": SANDI_UJI})
        self.assertRedirects(r, reverse("monitoring:dashboard"), fetch_redirect_response=False)
        r = self.client.get(reverse("monitoring:dashboard"))
        self.assertPemeliharaan(r)
        self.assertContains(r, "Anda masuk sebagai", status_code=503)
        self.assertContains(r, "pemantau-lain", status_code=503)
        self.assertContains(r, "Ganti Akun", status_code=503)
        self.assertNotContains(r, "Buka Monitoring Nasional", status_code=503)
        # Halaman masuk pemeliharaan menolak akun non-allowlist dengan pesan umum.
        klien = Client()
        r = masuk_pemeliharaan(klien, "pemantau-lain")
        self.assertContains(r, "Username atau password salah", status_code=200)
        self.assertNotIn("_auth_user_id", klien.session)

    def test_05_superuser_tanpa_allowlist_tidak_mendapat_bypass(self):
        get_user_model().objects.create_superuser("admin-uji", password=SANDI_UJI)
        su = get_user_model().objects.get(username="admin-uji")
        su.user_permissions.add(izin("akses_monitoring"))
        self.client.force_login(su)
        self.assertPemeliharaan(self.client.get(reverse("monitoring:dashboard")))
        self.assertPemeliharaan(self.client.get("/"))

    def test_05_plkkmonitor_superuser_tanpa_izin_eksplisit_ditolak(self):
        User = get_user_model()
        User.objects.filter(username=ADMIN).update(is_superuser=True, is_staff=True)
        self.admin.user_permissions.clear()
        self.client.force_login(User.objects.get(username=ADMIN))
        self.assertPemeliharaan(self.client.get(reverse("monitoring:dashboard")))

    def test_06_07_plkkmonitor_masuk_dan_membuka_monitoring(self):
        klien = Client(enforce_csrf_checks=True)
        r = masuk_pemeliharaan(klien)
        self.assertRedirects(r, reverse("kredensial:dashboard"), fetch_redirect_response=False)  # halaman utama Kredensialing
        self.assertIn("no-store", r["Cache-Control"])
        r = klien.get(reverse("monitoring:dashboard"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Monitoring")
        self.assertIn("Cookie", r["Vary"])
        self.assertEqual(klien.get(reverse("monitoring:kanwil", args=[self.w_a.pk])).status_code, 200)
        # Halaman utama kini terbuka untuk akun allowlist; halaman pemeliharaan menawarkan kedua area.
        self.assertEqual(klien.get("/").status_code, 200)
        r = klien.get(reverse("pemeliharaan:halaman"))
        self.assertPemeliharaan(r)
        self.assertContains(r, "Buka Monitoring Nasional", status_code=503)
        self.assertContains(r, "Buka Kredensialing PLKK", status_code=503)
        self.assertContains(r, ADMIN, status_code=503)
        # Halaman masuk Monitoring biasa juga tetap dapat dipakai plkkmonitor.
        klien2 = Client(enforce_csrf_checks=True)
        token = token_dari(klien2.get(reverse("monitoring:masuk")))
        r = klien2.post(reverse("monitoring:masuk"), {"csrfmiddlewaretoken": token, "username": ADMIN, "password": SANDI_UJI})
        self.assertRedirects(r, reverse("monitoring:dashboard"), fetch_redirect_response=False)
        self.assertEqual(klien2.get(reverse("monitoring:dashboard")).status_code, 200)

    def test_06_masuk_tetap_wajib_csrf_dan_dibatasi_pembatas(self):
        klien = Client(enforce_csrf_checks=True)
        klien.get(reverse("pemeliharaan:masuk"))
        r = klien.post(reverse("pemeliharaan:masuk"), {"username": ADMIN, "password": SANDI_UJI})
        self.assertEqual(r.status_code, 403)
        self.assertNotIn("_auth_user_id", klien.session)
        for _ in range(5):
            self.client.post(reverse("pemeliharaan:masuk"), {"username": ADMIN, "password": "salah-salah-salah"})
        r = self.client.post(reverse("pemeliharaan:masuk"), {"username": ADMIN, "password": SANDI_UJI})
        self.assertEqual(r.status_code, 429)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertTrue(PercobaanLoginMonitoring.objects.exists())

    def test_08_akun_nonaktif_ditolak(self):
        klien = Client()
        masuk_pemeliharaan(klien)
        self.assertEqual(klien.get(reverse("monitoring:dashboard")).status_code, 200)
        get_user_model().objects.filter(username=ADMIN).update(is_active=False)
        self.assertPemeliharaan(klien.get(reverse("monitoring:dashboard")))
        r = masuk_pemeliharaan(Client())
        self.assertContains(r, "Username atau password salah", status_code=200)

    def test_09_username_mirip_tidak_lolos(self):
        for nama in ("PLKKMONITOR", "Plkkmonitor", "plkkmonitor2", "xplkkmonitor", "plkkmonitor.", "рlkkmonitor"):
            with self.subTest(nama=nama):
                PercobaanLoginMonitoring.objects.all().delete()  # tiap nama diuji dengan kuota pembatas yang segar
                user = akun(nama)
                self.assertFalse(pemeliharaan.akun_diizinkan(user))
                klien = Client()
                klien.force_login(user)
                self.assertPemeliharaan(klien.get(reverse("monitoring:dashboard")))
                r = masuk_pemeliharaan(Client(), nama)
                self.assertContains(r, "Username atau password salah", status_code=200)

    def test_10_sesi_lama_dibatasi(self):
        with override_settings(PLKK_MAINTENANCE_MODE=False):
            r = self.client.post(reverse("monitoring:masuk"), {"username": "pemantau-lain", "password": SANDI_UJI})
            self.assertEqual(self.client.get(reverse("monitoring:dashboard")).status_code, 200)
        self.assertPemeliharaan(self.client.get(reverse("monitoring:dashboard")))
        self.assertPemeliharaan(self.client.get("/"))

    def test_11_12_13_autosave_upload_submit_diblokir_tanpa_perubahan(self):
        awal = sidik(self)
        self.client.cookies[pemilik.NAMA_COOKIE] = TOKEN_CABANG
        pk = self.rs_cabang.pk
        # 11. Simpan otomatis (fetch dari static/js/formulir.js) -> JSON 503.
        r = self.client.post(reverse("kredensial:identitas", args=[pk]), {"aksi": "SIMPAN_DRAFT", "nama_plkk": "Ubah"},
                             HTTP_X_REQUESTED_WITH="XMLHttpRequest", HTTP_ACCEPT="application/json")
        self.assertPemeliharaan(r, json=True)
        # 12. Upload dokumen.
        berkas = SimpleUploadedFile("izin.pdf", b"%PDF-1.4 fiktif", content_type="application/pdf")
        r = self.client.post(reverse("documents:upload", kwargs={"pk": pk, "jenis": "izin_operasional"}), {"file": berkas})
        self.assertPemeliharaan(r)
        # 13. Submit / buat pengajuan baru (RS dan PLKB) dan simpan formulir PLKB.
        self.assertPemeliharaan(self.client.post(reverse("kredensial:baru"), {"faskes": self.rs_2.pk, "periode": 2027}))
        self.assertPemeliharaan(self.client.post(reverse("plkb:baru"), {"nama": "PLKB Baru"}))
        self.client.cookies[pemilik.NAMA_COOKIE] = TOKEN_FASKES
        self.assertPemeliharaan(self.client.post(reverse("plkb:formulir", args=[self.plkb_faskes.pk]), {"aksi": "selesai"}))
        self.assertPemeliharaan(self.client.post(reverse("kredensial:hapus", args=[pk]), {}))
        self.assertEqual(sidik(self), awal)

    def test_14_api_langsung_ditolak(self):
        r = self.client.get(reverse("plkb:api_kantor"), {"wilayah": self.w_a.pk}, HTTP_ACCEPT="application/json")
        self.assertPemeliharaan(r, json=True)
        for metode in ("put", "patch", "delete", "options"):
            with self.subTest(metode=metode):
                self.assertPemeliharaan(getattr(self.client, metode)(reverse("kredensial:identitas", args=[self.rs_cabang.pk])))
        r = self.client.get(reverse("monitoring:ekspor_data"), {"job": "x", "bagian": "1"}, HTTP_ACCEPT="application/json")
        self.assertPemeliharaan(r, json=True)

    def test_14_tidak_ada_bypass_lewat_penulisan_url(self):
        p = self._prefiks()
        for url in ("/static/../kredensial/baru/", "/static/%2e%2e/kredensial/baru/", f"//{p}/", f"/{p}//", f"/{p}/./",
                    f"/{p}/masuk/../", "/pemeliharaan/../kredensial/baru/", "/sehat/../", "/sehat//",
                    "/pemeliharaan/tidak-ada/", "/pemeliharaan/masuk/x/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 503)
        self.assertPemeliharaan(self.client.post("/static/../kredensial/baru/", {}))

    def test_14_path_ter_encode_ditolak_di_middleware(self):
        """Simulasi PATH_INFO tanpa decode (perilaku Vercel): `..%2f` tetap literal dan harus ditolak, bukan diteruskan."""
        lewat = []
        mw = pemeliharaan.PemeliharaanMiddleware(lambda request: lewat.append(request.path_info))
        for path in ("/static/..%2fkredensial/baru/", "/pemeliharaan/..%2fkredensial/baru/", "/sehat/%2e%2e/",
                     f"/{self._prefiks()}/masuk/..%2f", "/%70emeliharaan/"):
            request = RequestFactory().get("/")
            request.path_info = request.path = path
            request.user = AnonymousUser()
            self.assertEqual(mw(request).status_code, 503, path)
        self.assertEqual(lewat, [])

    def test_allowlist_tetap_tunduk_pada_izin_monitoring(self):
        klien = Client()
        masuk_pemeliharaan(klien)
        # Ekspor OFF -> view ekspor tetap menolak (403 TANPA_IZIN) walau middleware meloloskan.
        with override_settings(MONITORING_EKSPOR_AKTIF=False):
            self.assertEqual(klien.get(reverse("monitoring:ekspor")).status_code, 403)
        # Hapus Draft / Pulihkan (mengubah data) ditolak selama pemeliharaan walau akun punya kelola_draft.
        d = self.rs(self.rs_2)
        r = klien.post(reverse("monitoring:draft_hapus", args=["kredensial", str(d.pk)]), {"konfirmasi": "on"})
        self.assertPemeliharaan(r)
        self.assertFalse(DraftDihapus.objects.exists())
        self.assertEqual(klien.get(reverse("monitoring:draft_hapus", args=["kredensial", str(d.pk)])).status_code, 200)
        # Izin monitoring dicabut -> akun allowlist pun ditolak.
        self.admin.user_permissions.remove(izin("akses_monitoring"))
        self.assertPemeliharaan(klien.get(reverse("monitoring:dashboard")))
        self.assertFalse(LogEksporMonitoring.objects.exists())

    def test_15_ganti_akun(self):
        klien = Client(enforce_csrf_checks=True)
        masuk_pemeliharaan(klien, ADMIN)
        halaman = klien.get("/")
        self.assertEqual(klien.post(reverse("pemeliharaan:ganti_akun")).status_code, 403)  # tanpa CSRF
        self.assertIn("_auth_user_id", klien.session)
        r = klien.post(reverse("pemeliharaan:ganti_akun"), {"csrfmiddlewaretoken": token_dari(halaman)})
        self.assertRedirects(r, reverse("pemeliharaan:masuk"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", klien.session)
        self.assertEqual(klien.get(reverse("pemeliharaan:masuk")).status_code, 200)
        self.assertEqual(klien.get(reverse("pemeliharaan:ganti_akun")).status_code, 405)

    def test_16_keluar(self):
        klien = Client(enforce_csrf_checks=True)
        masuk_pemeliharaan(klien, ADMIN)
        halaman = klien.get("/")  # halaman pemeliharaan (akun allowlist) memuat form Keluar ber-CSRF
        r = klien.post(reverse("pemeliharaan:keluar"), {"csrfmiddlewaretoken": token_dari(halaman)})
        self.assertRedirects(r, reverse("pemeliharaan:halaman"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", klien.session)
        self.assertPemeliharaan(klien.get(reverse("monitoring:dashboard")))
        self.assertEqual(klien.get(reverse("pemeliharaan:keluar")).status_code, 405)
        # Keluar Monitoring biasa juga tetap berfungsi.
        masuk_pemeliharaan(klien, ADMIN)
        token = klien.cookies["csrftoken"].value
        r = klien.post(reverse("monitoring:keluar"), {"csrfmiddlewaretoken": token})
        self.assertRedirects(r, reverse("monitoring:masuk"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", klien.session)

    def test_17_static_tetap_lewat_dan_logo_dipakai(self):
        lewat = []
        mw = pemeliharaan.PemeliharaanMiddleware(lambda request: lewat.append(request.path) or self._ok())
        for path in ("/static/images/bpjs-ketenagakerjaan-logo.webp", "/static/css/app.css", "/sehat/"):
            request = RequestFactory().get(path)
            request.user = AnonymousUser()
            self.assertEqual(mw(request).status_code, 200, path)
        self.assertEqual(len(lewat), 3)
        r = self.client.get("/")
        self.assertContains(r, "/static/images/bpjs-ketenagakerjaan-logo.webp", status_code=503)
        self.assertEqual(self.client.get("/sehat/").json(), {"status": "ok"})

    def test_18_tidak_ada_cache_sensitif_dan_tanpa_rahasia(self):
        klien = Client()
        klien.force_login(self.monitor_lain)
        r = klien.get("/")
        self.assertPemeliharaan(r)
        isi = r.content.decode()
        self.assertNotIn(klien.cookies["sessionid"].value, isi)
        self.assertNotIn("sessionid", isi)
        for url in (reverse("pemeliharaan:masuk"),):
            r = self.client.get(url)
            self.assertIn("no-store", r["Cache-Control"])
            self.assertIn("private", r["Cache-Control"])
        r = Client().get(reverse("monitoring:masuk"))
        self.assertIn("Cookie", r["Vary"])

    def test_20_tidak_ada_data_berubah_dari_semua_percobaan(self):
        awal = sidik(self)
        for token in (TOKEN_CABANG, TOKEN_FASKES, None):
            klien = Client()
            if token:
                klien.cookies[pemilik.NAMA_COOKIE] = token
            for url in (reverse("kredensial:baru"), reverse("plkb:baru"), reverse("kredensial:identitas", args=[self.rs_cabang.pk]),
                        reverse("plkb:formulir", args=[self.plkb_faskes.pk])):
                self.assertEqual(klien.post(url, {"aksi": "SIMPAN_DRAFT"}).status_code, 503)
        self.assertEqual(sidik(self), awal)

    @staticmethod
    def _ok():
        from django.http import HttpResponse
        return HttpResponse("ok")

    @staticmethod
    def _prefiks():
        from django.conf import settings
        return settings.MONITORING_URL_PREFIKS


class AkunDiizinkanTests(TestCase):
    def test_hanya_username_persis_aktif_dengan_izin(self):
        user = akun(ADMIN)
        self.assertTrue(pemeliharaan.akun_diizinkan(user))
        self.assertFalse(pemeliharaan.akun_diizinkan(akun("lain-tanpa-izin", izin=False)))
        tanpa = akun("tanpa-izin-x", izin=False)
        self.assertFalse(pemeliharaan.akun_diizinkan(tanpa))
        user.is_active = False
        self.assertFalse(pemeliharaan.akun_diizinkan(user))
        self.assertFalse(pemeliharaan.akun_diizinkan(None))

    def test_jalur_kanonik(self):
        self.assertTrue(pemeliharaan._jalur_kanonik("/"))
        self.assertTrue(pemeliharaan._jalur_kanonik("/kredensial/1/"))
        self.assertTrue(pemeliharaan._jalur_kanonik("/static/css/app.css"))
        for path in ("/static/../x/", "/a/./b/", "//x/", "/x//", "/a\\b/", "/a\x00/", "/static/..%2fkredensial/",
                     "/pemeliharaan/..%2F", "/a%2e%2e/"):
            self.assertFalse(pemeliharaan._jalur_kanonik(path), path)
