"""Dashboard memuat SELURUH kredensial lewat halaman (sebelumnya hanya 10 terbaru; yang lebih lama tidak terjangkau)."""

from django.test import TestCase

from apps.kredensial.views import JUMLAH_PER_HALAMAN_DASHBOARD

from .base import DataUjiMixin


class DashboardHalamanTests(DataUjiMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.total = JUMLAH_PER_HALAMAN_DASHBOARD + 7
        self.semua = [self.buat_kredensial(faskes=self.buat_faskes(f"D{i:03d}", f"RS Dash {i:03d}")) for i in range(self.total)]

    def baris(self, response):
        return response.content.decode().count('data-label="Faskes"')

    def test_halaman_pertama_dan_kedua_memuat_semua_kredensial(self):
        h1 = self.client.get("/")
        h2 = self.client.get("/?page=2")
        self.assertEqual(self.baris(h1), JUMLAH_PER_HALAMAN_DASHBOARD)
        self.assertEqual(self.baris(h2), self.total - JUMLAH_PER_HALAMAN_DASHBOARD)
        self.assertContains(h1, "Berikutnya")
        self.assertContains(h2, "Sebelumnya")
        self.assertContains(h1, f"{self.total} kredensial")

    def test_kredensial_tertua_dapat_dijangkau_dari_dashboard(self):
        tertua = self.semua[0]
        self.assertNotContains(self.client.get("/"), f'href="/kredensial/{tertua.pk}/"')
        self.assertContains(self.client.get("/?page=2"), f'href="/kredensial/{tertua.pk}/"')

    def test_parameter_halaman_tidak_valid_aman(self):
        for q in ("?page=abc", "?page=0", "?page=-1", "?page=999999", "?page="):
            with self.subTest(q=q):
                self.assertEqual(self.client.get("/" + q).status_code, 200)

    def test_tanpa_pagination_bila_sedikit(self):
        from apps.kredensial.models import Kredensial

        Kredensial.objects.exclude(pk__in=[k.pk for k in self.semua[:3]]).delete()
        self.assertNotContains(self.client.get("/"), "Berikutnya")
