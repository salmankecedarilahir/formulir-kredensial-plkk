"""Aplikasi demo TANPA autentikasi: tidak ada login/logout, aktor audit = user internal `system-demo`."""

from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase
from django.urls import NoReverseMatch, reverse

from apps.accounts.aktor import NAMA_AKTOR_SISTEM, USERNAME_AKTOR_SISTEM, get_system_actor, nama_tampil
from apps.faskes.models import Faskes, KantorCabang, Wilayah
from apps.kredensial.models import Kredensial

User = get_user_model()


class TanpaAutentikasiTests(TestCase):
    def test_root_langsung_dashboard_tanpa_login(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "kredensial/dashboard.html")
        self.assertEqual(response.request["PATH_INFO"], "/")

    def test_dashboard_tanpa_session_cookie(self):
        response = Client().get(reverse("kredensial:dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("sessionid", response.cookies)

    def test_halaman_utama_tanpa_login_200(self):
        for nama in ("kredensial:dashboard", "kredensial:baru"):
            with self.subTest(nama=nama):
                self.assertEqual(self.client.get(reverse(nama)).status_code, 200)

    def test_tidak_ada_route_login_logout_aplikasi(self):
        for nama in ("accounts:login", "accounts:logout"):
            with self.subTest(nama=nama), self.assertRaises(NoReverseMatch):
                reverse(nama)
        for url in ("/accounts/login/", "/accounts/logout/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_admin_django_tidak_dipasang_404(self):
        for url in ("/admin/", "/admin/login/", "/admin/logout/", "/admin/anything/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)
        with self.assertRaises(NoReverseMatch):
            reverse("admin:login")

    def test_ui_tanpa_login_logout_username_dan_tautan_admin(self):
        html = self.client.get("/").content.decode()
        for terlarang in ("Keluar", "Logout", "logout", "Masuk", "Username", "Password", "/admin/", "Admin Data"):
            with self.subTest(terlarang=terlarang):
                self.assertNotIn(terlarang, html)

    def test_aktor_sistem_tetap_ada_setelah_admin_dilepas(self):
        self.assertEqual(get_system_actor().get_username(), USERNAME_AKTOR_SISTEM)

    def test_csrf_tetap_aktif(self):
        klien = Client(enforce_csrf_checks=True)
        response = klien.post(reverse("kredensial:baru"), {"wilayah": "1"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Kredensial.objects.count(), 0)


class AktorSistemTests(TestCase):
    def test_dibuat_sekali_idempotent(self):
        a = get_system_actor()
        b = get_system_actor()
        self.assertEqual(a.pk, b.pk)
        self.assertEqual(User.objects.filter(username=USERNAME_AKTOR_SISTEM).count(), 1)

    def test_tidak_dapat_login_dan_bukan_staff(self):
        user = get_system_actor()
        self.assertFalse(user.is_active)
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertFalse(user.has_usable_password())
        self.assertFalse(Client().login(username=USERNAME_AKTOR_SISTEM, password=""))

    def test_draft_baru_hanya_menerima_periode_2027(self):
        wilayah = Wilayah.objects.create(nama="DKI JAKARTA")
        kantor = KantorCabang.objects.create(wilayah=wilayah, nama="JAKARTA UJI")
        faskes = Faskes.objects.create(wilayah=wilayah, kantor=kantor, kode_faskes="K001", nama_faskes="RS Alfa")
        for periode in (2026, 2028):
            response = self.client.post(reverse("kredensial:baru"), {"wilayah": wilayah.pk, "kantor": kantor.pk, "faskes": faskes.pk, "periode": periode})
            self.assertEqual(response.status_code, 200)
            self.assertIn("Periode kredensial baru harus 2027.", response.context["form"].errors["periode"])
            self.assertEqual(response.context["form"]["periode"].value(), "2027")
        response = self.client.post(reverse("kredensial:baru"), {"wilayah": wilayah.pk, "kantor": kantor.pk, "faskes": faskes.pk, "periode": 2027})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Kredensial.objects.count(), 1)
        self.assertEqual(Kredensial.objects.get().periode, 2027)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual({k.dibuat_oleh for k in Kredensial.objects.all()}, {get_system_actor()})


class NamaTampilTests(SimpleTestCase):
    def test_nama_tampil(self):
        self.assertEqual(nama_tampil(None), "")
        self.assertEqual(nama_tampil(User(username=USERNAME_AKTOR_SISTEM)), NAMA_AKTOR_SISTEM)
        self.assertEqual(nama_tampil(User(username="budi")), "budi")
