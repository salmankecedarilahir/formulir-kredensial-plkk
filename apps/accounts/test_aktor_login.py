"""Aktor audit mengikuti pengguna yang login; mode demo (tanpa login) tetap memakai aktor sistem `system-demo`."""

from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from apps.accounts.aktor import USERNAME_AKTOR_SISTEM, aktor_untuk, get_system_actor, nama_tampil
from apps.aspek_lainnya.models import AspekLainnya
from apps.aspek_lainnya.tests.base import AspekLainnyaTestMixin, jawaban_maks
from apps.faskes.models import Faskes, KantorCabang, Wilayah
from apps.kredensial.models import PERIODE_KREDENSIAL_BARU, Kredensial

User = get_user_model()
EMAIL = "budi@bpjsketenagakerjaan.go.id"
KONFIG = {"AUTH_WAJIB": True, "GOOGLE_OAUTH_CLIENT_ID": "id-uji", "GOOGLE_OAUTH_CLIENT_SECRET": "rahasia-uji"}


def request_dengan(user=None):
    from django.contrib.auth.models import AnonymousUser

    request = RequestFactory().get("/")
    request.user = user or AnonymousUser()
    return request


class AktorUntukTests(TestCase):
    def test_pengguna_login_dipakai(self):
        user = User.objects.create(username=EMAIL, email=EMAIL)
        self.assertEqual(aktor_untuk(request_dengan(user)), user)

    def test_anonim_memakai_aktor_sistem(self):
        self.assertEqual(aktor_untuk(request_dengan()), get_system_actor())
        self.assertEqual(aktor_untuk(request_dengan()).get_username(), USERNAME_AKTOR_SISTEM)

    def test_pengguna_nonaktif_tidak_dipakai(self):
        user = User.objects.create(username=EMAIL, email=EMAIL, is_active=False)
        self.assertEqual(aktor_untuk(request_dengan(user)), get_system_actor())

    def test_request_tanpa_atribut_user(self):
        self.assertEqual(aktor_untuk(object()), get_system_actor())

    def test_nama_tampil_pengguna_login_adalah_emailnya(self):
        self.assertEqual(nama_tampil(User(username=EMAIL)), EMAIL)


@override_settings(**KONFIG)
class AuditPenggunaLoginTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username=EMAIL, email=EMAIL)
        self.client.force_login(self.user)
        wilayah = Wilayah.objects.create(nama="DKI JAKARTA")
        self.kantor = KantorCabang.objects.create(wilayah=wilayah, nama="JAKARTA UJI")
        self.faskes = Faskes.objects.create(wilayah=wilayah, kantor=self.kantor, kode_faskes="K001", nama_faskes="RS Alfa")
        self.wilayah = wilayah

    def test_kredensial_dibuat_atas_nama_pengguna_login(self):
        response = self.client.post(reverse("kredensial:baru"), {"wilayah": self.wilayah.pk, "kantor": self.kantor.pk, "faskes": self.faskes.pk, "periode": PERIODE_KREDENSIAL_BARU})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Kredensial.objects.get().dibuat_oleh, self.user)
        self.assertFalse(User.objects.filter(username=USERNAME_AKTOR_SISTEM).exists())  # aktor sistem tidak perlu dibuat


@override_settings(**KONFIG)
class AuditAspekLainnyaTests(AspekLainnyaTestMixin, TestCase):
    def test_simpan_tercatat_atas_nama_pengguna_login(self):
        user = User.objects.create(username=EMAIL, email=EMAIL)
        self.client.force_login(user)
        data = {f"lainnya-{kode}": pilihan for kode, pilihan in jawaban_maks().items()}
        response = self.client.post(self.url, {**data, "aksi": "simpan_draft"})
        self.assertEqual(response.status_code, 302)
        aspek = AspekLainnya.objects.get(kredensial=self.kredensial)
        self.assertEqual(aspek.diperbarui_oleh, user)


class ModeDemoAktorTests(TestCase):
    def test_tanpa_login_kredensial_dibuat_atas_nama_sistem(self):
        wilayah = Wilayah.objects.create(nama="DKI JAKARTA")
        kantor = KantorCabang.objects.create(wilayah=wilayah, nama="JAKARTA UJI")
        faskes = Faskes.objects.create(wilayah=wilayah, kantor=kantor, kode_faskes="K001", nama_faskes="RS Alfa")
        self.client.post(reverse("kredensial:baru"), {"wilayah": wilayah.pk, "kantor": kantor.pk, "faskes": faskes.pk, "periode": PERIODE_KREDENSIAL_BARU})
        self.assertEqual(Kredensial.objects.get().dibuat_oleh, get_system_actor())
