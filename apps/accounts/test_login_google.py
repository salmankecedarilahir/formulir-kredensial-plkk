"""Login Google khusus domain email BPJS Ketenagakerjaan.

Google dipalsukan (tanpa jaringan): yang diuji adalah aturan domain di server, penjaga login (AUTH_WAJIB), pembuatan akun,
keamanan redirect `next`, dan bahwa mode demo (AUTH_WAJIB mati) tidak berubah. Semua nilai dummy.
"""

from unittest import mock

from authlib.integrations.base_client.errors import OAuthError
from django.contrib.auth import get_user_model
from django.http import HttpResponseRedirect
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.accounts import oauth
from apps.core.tests.test_deploy_settings import ENV_PRODUKSI, jalankan_python

User = get_user_model()
DOMAIN = "bpjsketenagakerjaan.go.id"
# .env developer boleh berisi nilai login; python-dotenv tidak menimpa variabel yang sudah ada (walau kosong).
NETRAL_DOTENV = {"AUTH_WAJIB": "False", "AUTH_DOMAIN_DIIZINKAN": "bpjsketenagakerjaan.go.id", "GOOGLE_OAUTH_CLIENT_ID": "", "GOOGLE_OAUTH_CLIENT_SECRET": "", "GOOGLE_OAUTH_REDIRECT_URI": ""}
KONFIG = {"AUTH_WAJIB": True, "GOOGLE_OAUTH_CLIENT_ID": "id-uji", "GOOGLE_OAUTH_CLIENT_SECRET": "rahasia-uji", "AUTH_DOMAIN_DIIZINKAN": DOMAIN}


def info(email=f"budi@{DOMAIN}", verified=True, hd=DOMAIN, **lain):
    data = {"email": email, "email_verified": verified, "given_name": "Budi", "family_name": "Santoso", **lain}
    if hd is not None:
        data["hd"] = hd
    return data


class KlienPalsu:
    """Pengganti klien Authlib: tidak ada jaringan."""

    def __init__(self, userinfo=None, galat=None):
        self.userinfo, self.galat, self.redirect_args = userinfo, galat, None

    def authorize_redirect(self, request, redirect_uri, **kwargs):
        self.redirect_args = (redirect_uri, kwargs)
        return HttpResponseRedirect("https://accounts.google.test/auth")

    def authorize_access_token(self, request, **kwargs):
        if self.galat:
            raise self.galat
        return {"userinfo": self.userinfo}


def pakai_klien(klien):
    return mock.patch("apps.accounts.oauth.klien_google", return_value=klien)


@override_settings(**KONFIG)
class AturanDomainTests(SimpleTestCase):
    def test_domain_persis_terverifikasi_diizinkan(self):
        self.assertTrue(oauth.email_diizinkan(info()))
        self.assertTrue(oauth.email_diizinkan(info(email=f"  Budi.S@{DOMAIN.upper()} ", hd=DOMAIN.upper())))

    def test_semua_varian_yang_tidak_boleh_ditolak(self):
        ditolak = {
            "gmail biasa": info(email="budi@gmail.com", hd=None),
            "domain lain, hd benar": info(email="budi@gmail.com", hd=DOMAIN),
            "domain tiruan (sufiks)": info(email=f"budi@{DOMAIN}.evil.com", hd=DOMAIN),
            "domain tiruan (awalan)": info(email=f"budi@evil{DOMAIN}", hd=DOMAIN),
            "subdomain": info(email=f"budi@sub.{DOMAIN}", hd=DOMAIN),
            "titik di akhir": info(email=f"budi@{DOMAIN}.", hd=DOMAIN),
            "dua @": info(email=f"budi@evil.com@{DOMAIN}", hd=DOMAIN),
            "email dengan spasi": info(email=f"bu di@{DOMAIN}", hd=DOMAIN),
            "tanpa nama lokal": info(email=f"@{DOMAIN}", hd=DOMAIN),
            "email belum terverifikasi": info(verified=False),
            "verified bukan boolean": info(verified="true"),
            "tanpa email_verified": {k: v for k, v in info().items() if k != "email_verified"},
            "tanpa hd (bukan akun Workspace)": info(hd=None),
            "hd domain lain": info(hd="gmail.com"),
            "tanpa email": {"email_verified": True, "hd": DOMAIN},
            "kosong": {},
        }
        for nama, userinfo in ditolak.items():
            with self.subTest(nama):
                self.assertFalse(oauth.email_diizinkan(userinfo))

    @override_settings(AUTH_DOMAIN_DIIZINKAN="")
    def test_domain_belum_dikonfigurasi_menolak_semua(self):
        self.assertFalse(oauth.email_diizinkan(info()))


@override_settings(**KONFIG)
class PenjagaLoginTests(TestCase):
    def test_halaman_dialihkan_ke_masuk_dengan_next(self):
        for url in ("/", "/kredensial/baru/", "/kredensial/1/", "/kredensial/1/review/", "/kredensial/1/dokumen-akhir/generate/",
                    "/kredensial/1/legalitas/dokumen/", "/faskes/", "/admin/", "/media/x.pdf", "/tidak-ada/"):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith(reverse("accounts:masuk")), response["Location"])

    def test_post_tanpa_login_dialihkan_dan_tidak_menyimpan(self):
        from apps.kredensial.models import Kredensial

        response = self.client.post(reverse("kredensial:baru"), {"wilayah": "1"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse("accounts:masuk"))  # POST: tanpa next
        self.assertEqual(Kredensial.objects.count(), 0)

    def test_next_dibawa_untuk_get(self):
        self.assertEqual(self.client.get("/kredensial/baru/?a=1")["Location"], reverse("accounts:masuk") + "?next=%2Fkredensial%2Fbaru%2F%3Fa%3D1")

    def test_halaman_masuk_dan_static_tidak_dijaga(self):
        response = self.client.get(reverse("accounts:masuk"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Masuk dengan Google")
        self.assertContains(response, f"@{DOMAIN}")
        self.assertNotEqual(self.client.get("/static/css/app.css").status_code, 302)

    def test_pengguna_masuk_boleh_mengakses(self):
        user = User.objects.create(username=f"a@{DOMAIN}", email=f"a@{DOMAIN}")
        self.client.force_login(user)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertContains(self.client.get("/"), "Keluar")
        self.assertContains(self.client.get("/"), f"a@{DOMAIN}")

    def test_user_nonaktif_tidak_dianggap_masuk(self):
        user = User.objects.create(username=f"a@{DOMAIN}", email=f"a@{DOMAIN}")
        self.client.force_login(user)
        User.objects.filter(pk=user.pk).update(is_active=False)
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_aktor_sistem_tidak_bisa_masuk(self):
        from apps.accounts.aktor import get_system_actor

        sistem = get_system_actor()
        self.assertFalse(sistem.is_active)
        self.assertFalse(sistem.has_usable_password())
        self.assertFalse(self.client.login(username=sistem.username, password=""))


class ModeDemoTidakBerubahTests(TestCase):
    """AUTH_WAJIB mati (default): semua halaman tetap terbuka, tanpa tombol Keluar."""

    def test_default_mati(self):
        from django.conf import settings

        self.assertFalse(settings.AUTH_WAJIB)

    def test_halaman_terbuka_tanpa_login(self):
        for url in ("/", "/kredensial/baru/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        self.assertNotContains(self.client.get("/"), "Keluar")

    def test_mode_demo_rute_login_404_bukan_halaman_belum_dikonfigurasi(self):
        """Mode demo (tanpa login): tidak ada halaman login yang dapat diakses sama sekali."""
        for nama in ("accounts:masuk", "accounts:google_mulai", "accounts:google_callback"):
            with self.subTest(nama):
                self.assertEqual(self.client.get(reverse(nama)).status_code, 404)

    @override_settings(AUTH_WAJIB=True, GOOGLE_OAUTH_CLIENT_ID="", GOOGLE_OAUTH_CLIENT_SECRET="")
    def test_halaman_masuk_tanpa_konfigurasi_503_tanpa_tombol(self):
        response = self.client.get(reverse("accounts:masuk"))
        self.assertEqual(response.status_code, 503)
        self.assertNotContains(response, "Masuk dengan Google", status_code=503)
        self.assertContains(response, "belum dikonfigurasi", status_code=503)


@override_settings(**KONFIG)
class AlurGoogleTests(TestCase):
    def test_mulai_mengarahkan_ke_google_dengan_petunjuk_domain(self):
        klien = KlienPalsu()
        with pakai_klien(klien):
            response = self.client.get(reverse("accounts:google_mulai"))
        self.assertEqual(response.status_code, 302)
        uri, kwargs = klien.redirect_args
        self.assertTrue(uri.endswith("/akun/google/callback/"))
        self.assertEqual(kwargs, {"hd": DOMAIN, "prompt": "select_account"})

    @override_settings(GOOGLE_OAUTH_REDIRECT_URI="https://tetap.example.test/akun/google/callback/")
    def test_redirect_uri_tetap_dari_env(self):
        klien = KlienPalsu()
        with pakai_klien(klien):
            self.client.get(reverse("accounts:google_mulai"))
        self.assertEqual(klien.redirect_args[0], "https://tetap.example.test/akun/google/callback/")

    def callback(self, klien, client=None):
        with pakai_klien(klien):
            return (client or self.client).get(reverse("accounts:google_callback"))

    def test_sukses_membuat_akun_dan_masuk(self):
        response = self.callback(KlienPalsu(info()))
        self.assertRedirects(response, reverse("kredensial:dashboard"), fetch_redirect_response=False)
        user = User.objects.get(username=f"budi@{DOMAIN}")
        self.assertEqual((user.email, user.first_name, user.last_name), (f"budi@{DOMAIN}", "Budi", "Santoso"))
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertFalse(user.has_usable_password())
        self.assertEqual(self.client.get("/").status_code, 200)  # sesi aktif

    def test_login_kedua_memakai_akun_yang_sama(self):
        self.callback(KlienPalsu(info()))
        self.callback(KlienPalsu(info()), client=Client())
        self.assertEqual(User.objects.filter(username=f"budi@{DOMAIN}").count(), 1)

    def test_email_huruf_besar_dinormalisasi_ke_akun_yang_sama(self):
        self.callback(KlienPalsu(info()))
        self.callback(KlienPalsu(info(email=f"BUDI@{DOMAIN.upper()}", hd=DOMAIN)), client=Client())
        self.assertEqual(User.objects.filter(username__iexact=f"budi@{DOMAIN}").count(), 1)

    def test_domain_salah_ditolak_403_tanpa_membuat_akun_atau_sesi(self):
        jumlah = User.objects.count()
        for nama, userinfo in {"gmail": info(email="x@gmail.com", hd=None), "tiruan": info(email=f"x@{DOMAIN}.evil.com"), "belum verifikasi": info(verified=False)}.items():
            with self.subTest(nama):
                klien = Client()
                response = self.callback(KlienPalsu(userinfo), client=klien)
                self.assertEqual(response.status_code, 403)
                self.assertContains(response, f"@{DOMAIN}", status_code=403)
                self.assertEqual(User.objects.count(), jumlah)
                self.assertEqual(klien.get("/").status_code, 302)  # tetap belum masuk

    def test_gagal_oauth_400(self):
        response = self.callback(KlienPalsu(galat=OAuthError(error="access_denied")))
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "gagal atau dibatalkan", status_code=400)
        self.assertEqual(User.objects.count(), 0)

    def test_google_tidak_terjangkau_502_bukan_500(self):
        import requests

        for galat in (requests.exceptions.ConnectionError("putus"), requests.exceptions.Timeout("lambat")):
            with self.subTest(galat=type(galat).__name__):
                klien = KlienPalsu(galat=galat)

                def gagal_redirect(*args, _g=galat, **kwargs):
                    raise _g

                klien.authorize_redirect = gagal_redirect
                with pakai_klien(klien):
                    mulai = self.client.get(reverse("accounts:google_mulai"))
                    callback = self.client.get(reverse("accounts:google_callback"))
                for response in (mulai, callback):
                    self.assertEqual(response.status_code, 502)
                    self.assertContains(response, "tidak dapat dihubungi", status_code=502)
        self.assertEqual(User.objects.count(), 0)

    def test_token_tanpa_userinfo_ditolak(self):
        self.assertEqual(self.callback(KlienPalsu(None)).status_code, 403)

    def test_akun_nonaktif_ditolak(self):
        User.objects.create(username=f"budi@{DOMAIN}", email=f"budi@{DOMAIN}", is_active=False)
        response = self.callback(KlienPalsu(info()))
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "dinonaktifkan", status_code=403)
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_next_internal_dipakai_setelah_login(self):
        with pakai_klien(KlienPalsu()):
            self.client.get(reverse("accounts:google_mulai") + "?next=/kredensial/baru/")
        response = self.callback(KlienPalsu(info()))
        self.assertEqual(response["Location"], "/kredensial/baru/")

    def test_next_luar_tidak_dipakai_open_redirect(self):
        for jahat in ("https://evil.example.test/", "//evil.example.test/", "javascript:alert(1)", "/\\evil.example.test"):
            with self.subTest(jahat=jahat):
                klien = Client()
                with pakai_klien(KlienPalsu()):
                    klien.get(reverse("accounts:google_mulai"), {"next": jahat})
                response = self.callback(KlienPalsu(info()), client=klien)
                self.assertEqual(response["Location"], reverse("kredensial:dashboard"))

    def test_halaman_masuk_untuk_pengguna_yang_sudah_masuk_langsung_redirect(self):
        self.callback(KlienPalsu(info()))
        self.assertEqual(self.client.get(reverse("accounts:masuk"))["Location"], reverse("kredensial:dashboard"))

    def test_keluar_hanya_post_dan_mengakhiri_sesi(self):
        self.callback(KlienPalsu(info()))
        self.assertEqual(self.client.get(reverse("accounts:keluar")).status_code, 405)
        self.assertEqual(self.client.get("/").status_code, 200)
        response = self.client.post(reverse("accounts:keluar"))
        self.assertRedirects(response, reverse("accounts:masuk"), fetch_redirect_response=False)
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_keluar_menolak_tanpa_csrf(self):
        klien = Client(enforce_csrf_checks=True)
        klien.force_login(User.objects.create(username=f"a@{DOMAIN}", email=f"a@{DOMAIN}"))
        self.assertEqual(klien.post(reverse("accounts:keluar")).status_code, 403)

    def test_callback_tanpa_konfigurasi_503(self):
        with override_settings(GOOGLE_OAUTH_CLIENT_ID=""):
            self.assertEqual(self.client.get(reverse("accounts:google_callback")).status_code, 503)
            self.assertEqual(self.client.get(reverse("accounts:google_mulai")).status_code, 503)


class KonfigurasiSettingsTests(SimpleTestCase):
    KODE = "import os; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings'); from django.conf import settings as s; print(s.AUTH_WAJIB, s.AUTH_DOMAIN_DIIZINKAN)"

    def test_default_mode_demo_dan_domain_bpjstk(self):
        hasil = jalankan_python(self.KODE, NETRAL_DOTENV)
        self.assertEqual(hasil.returncode, 0, hasil.stderr)
        self.assertEqual(hasil.stdout.split(), ["False", DOMAIN])

    def test_auth_wajib_tanpa_kredensial_google_gagal_cepat(self):
        hasil = jalankan_python(self.KODE, {**ENV_PRODUKSI, **NETRAL_DOTENV, "AUTH_WAJIB": "True"})
        self.assertNotEqual(hasil.returncode, 0)
        self.assertIn("GOOGLE_OAUTH_CLIENT_ID", hasil.stderr)

    def test_auth_wajib_dengan_kredensial_lengkap_valid(self):
        env = {**ENV_PRODUKSI, "AUTH_WAJIB": "True", "GOOGLE_OAUTH_CLIENT_ID": "id", "GOOGLE_OAUTH_CLIENT_SECRET": "rahasia"}
        hasil = jalankan_python(self.KODE, env)
        self.assertEqual(hasil.returncode, 0, hasil.stderr)
        self.assertEqual(hasil.stdout.split(), ["True", DOMAIN])


@override_settings(SESSION_EXPIRE_AT_BROWSER_CLOSE=True, **KONFIG)
class SesiTidakDisimpanTests(TestCase):
    def masuk(self, client=None):
        klien = client or self.client
        with pakai_klien(KlienPalsu(info())):
            return klien.get(reverse("accounts:google_callback"))

    def test_cookie_sesi_hilang_saat_browser_ditutup(self):
        response = self.masuk()
        cookie = response.cookies["sessionid"]
        self.assertEqual(cookie["max-age"], "")  # bukan cookie persisten: tanpa Max-Age
        self.assertEqual(cookie["expires"], "")  # dan tanpa Expires
        self.assertTrue(cookie["httponly"])

    def test_sesi_di_server_punya_batas_umur(self):
        from django.conf import settings

        self.masuk()
        self.assertEqual(self.client.session.get_expiry_age(), settings.SESSION_COOKIE_AGE)
        self.assertLessEqual(settings.SESSION_COOKIE_AGE, 8 * 3600)

    def test_halaman_tidak_disimpan_cache(self):
        self.masuk()
        for url in ("/", "/kredensial/baru/"):
            with self.subTest(url=url):
                kontrol = self.client.get(url)["Cache-Control"]
                self.assertIn("no-store", kontrol)
                self.assertIn("private", kontrol)
        self.assertIn("no-store", Client().get("/")["Cache-Control"])  # juga pada pengalihan ke halaman masuk
        self.assertIn("no-store", Client().get(reverse("accounts:masuk"))["Cache-Control"])

    def test_cookie_sesi_lama_tidak_berlaku_di_browser_baru(self):
        self.masuk()
        self.assertEqual(self.client.get("/").status_code, 200)
        browser_baru = Client()  # tanpa cookie sesi = browser ditutup lalu dibuka lagi
        self.assertEqual(browser_baru.get("/").status_code, 302)

    def test_keluar_menghapus_sesi_di_server(self):
        self.masuk()
        kunci = self.client.session.session_key
        self.client.post(reverse("accounts:keluar"))
        from django.contrib.sessions.models import Session

        self.assertFalse(Session.objects.filter(session_key=kunci).exists())

    def test_cookie_lama_dicuri_tidak_berlaku_setelah_keluar(self):
        self.masuk()
        cookie_lama = self.client.cookies["sessionid"].value
        self.client.post(reverse("accounts:keluar"))
        penyerang = Client()
        penyerang.cookies["sessionid"] = cookie_lama
        self.assertEqual(penyerang.get("/").status_code, 302)


class SesiSettingsTests(SimpleTestCase):
    KODE = "import os; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings'); from django.conf import settings as s; print(s.SESSION_EXPIRE_AT_BROWSER_CLOSE, s.SESSION_COOKIE_AGE)"

    def test_default_mode_login_sesi_hilang_saat_browser_ditutup_umur_8_jam(self):
        env = {**ENV_PRODUKSI, "AUTH_WAJIB": "True", "GOOGLE_OAUTH_CLIENT_ID": "id", "GOOGLE_OAUTH_CLIENT_SECRET": "rahasia"}
        hasil = jalankan_python(self.KODE, env)
        self.assertEqual(hasil.returncode, 0, hasil.stderr)
        self.assertEqual(hasil.stdout.split(), ["True", str(8 * 3600)])

    def test_mode_demo_tidak_berubah(self):
        hasil = jalankan_python(self.KODE, NETRAL_DOTENV)
        self.assertEqual(hasil.stdout.split()[0], "False")

    def test_umur_sesi_dapat_diatur(self):
        env = {**ENV_PRODUKSI, "AUTH_WAJIB": "True", "GOOGLE_OAUTH_CLIENT_ID": "id", "GOOGLE_OAUTH_CLIENT_SECRET": "rahasia", "SESSION_MAKS_JAM": "2"}
        self.assertEqual(jalankan_python(self.KODE, env).stdout.split()[1], str(2 * 3600))
