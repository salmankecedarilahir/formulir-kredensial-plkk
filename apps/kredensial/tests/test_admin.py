from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.kredensial.models import Kredensial

from .base import DataUjiMixin


@override_settings(ROOT_URLCONF="apps.core.tests.urls_admin")
class KredensialAdminTests(DataUjiMixin, TestCase):
    def setUp(self):
        self.root = get_user_model().objects.create_superuser("root", password="x")
        self.client.force_login(self.root)
        self.kredensial = self.buat_kredensial()

    def test_kredensial_tidak_dapat_dibuat_dari_admin(self):
        # Pembuatan hanya lewat alur aplikasi agar snapshot, cakupan RS, dan versi selalu diterapkan.
        self.assertEqual(self.client.get(reverse("admin:kredensial_kredensial_add")).status_code, 403)

    def test_halaman_ubah_menampilkan_data_tetap_dan_identitas(self):
        response = self.client.get(reverse("admin:kredensial_kredensial_change", args=[self.kredensial.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "RS Alfa")
        self.assertContains(response, "Identitas PLKK")
        # Faskes dan snapshot tidak berupa input yang dapat diedit.
        for nama in ("faskes", "nama_faskes_snapshot", "kode_faskes_snapshot", "wilayah_snapshot", "periode", "versi"):
            self.assertNotContains(response, f'name="{nama}"')

    def test_daftar_kredensial(self):
        response = self.client.get(reverse("admin:kredensial_kredensial_changelist"))
        self.assertContains(response, "RS Alfa")
        self.assertContains(response, "K001")

    def test_tidak_ada_perubahan_faskes_lewat_post_admin(self):
        lain = self.buat_faskes("K002", "RS Beta")
        self.client.post(
            reverse("admin:kredensial_kredensial_change", args=[self.kredensial.pk]),
            {"faskes": lain.pk, "status": "DRAFT", "nama_faskes_snapshot": "PALSU"},
        )
        self.assertEqual(Kredensial.objects.get(pk=self.kredensial.pk).faskes, self.faskes)
