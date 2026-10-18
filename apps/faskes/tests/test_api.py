from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.faskes.models import Faskes, KantorCabang, Wilayah


class ApiFaskesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_user("admin", password="x", is_staff=True)
        cls.jakarta = Wilayah.objects.create(nama="DKI JAKARTA")
        cls.lain = Wilayah.objects.create(nama="WILAYAH LAIN")
        # Faskes master aktif harus punya kantor cabang; tanpa kantor = legacy dan tidak pernah tampil di API.
        cls.kantor = KantorCabang.objects.create(wilayah=cls.jakarta, nama="JAKARTA UJI")
        cls.kantor_lain = KantorCabang.objects.create(wilayah=cls.lain, nama="LAIN UJI")
        Faskes.objects.create(wilayah=cls.jakarta, kantor=cls.kantor, kode_faskes="K002", nama_faskes="RS Beta")
        Faskes.objects.create(wilayah=cls.jakarta, kantor=cls.kantor, kode_faskes="K001", nama_faskes="RS Alfa")
        Faskes.objects.create(wilayah=cls.lain, kantor=cls.kantor_lain, kode_faskes="K999", nama_faskes="RS Luar")
        cls.url = reverse("faskes:api_faskes")

    def test_hanya_faskes_pada_wilayah_terpilih_terurut_nama(self):
        self.client.force_login(self.admin)
        response = self.client.get(self.url, {"wilayah": self.jakarta.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [(f["nama"], f["kode"]) for f in response.json()["results"]],
            [("RS Alfa", "K001"), ("RS Beta", "K002")],
        )

    def test_label_membedakan_nama_yang_sama(self):
        Faskes.objects.create(wilayah=self.jakarta, kantor=self.kantor, kode_faskes="K003", nama_faskes="RS Alfa")
        self.client.force_login(self.admin)

        response = self.client.get(self.url, {"wilayah": self.jakarta.pk})

        self.assertEqual(
            [f["label"] for f in response.json()["results"]],
            ["RS Alfa (K001)", "RS Alfa (K003)", "RS Beta"],
        )

    def test_parameter_wilayah_tidak_valid(self):
        self.client.force_login(self.admin)
        for nilai in ["", "abc", "-1", "0"]:
            response = self.client.get(self.url, {"wilayah": nilai})
            self.assertEqual(response.status_code, 400, nilai)

    def test_tanpa_login_bisa(self):
        response = self.client.get(self.url, {"wilayah": self.jakarta.pk})
        self.assertEqual(response.status_code, 200)
