"""Admin SDM hanya-baca, baris AspekSDM dibuat bersama kredensial, dan halaman detail."""

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.sdm.models import AspekSDM, JawabanSDM, StatusDaftarDokter

from .base import SDMTestMixin


class AspekSDMModelTests(SDMTestMixin, TestCase):
    def test_baris_aspek_sdm_kosong_dibuat_bersama_kredensial(self):
        aspek = AspekSDM.objects.get(kredensial=self.kredensial)
        self.assertEqual(set(aspek.jawaban().values()), {JawabanSDM.BELUM_DIJAWAB})
        self.assertEqual(len(aspek.jawaban()), 14)
        self.assertEqual(aspek.status_daftar_dokter, StatusDaftarDokter.TAHAP_1)
        self.assertIsNone(aspek.nilai_aspek_a)

    def test_detail_menampilkan_ringkasan_sdm(self):
        self.client.force_login(self.admin)
        self.finalkan()
        response = self.client.get(reverse("kredensial:detail", args=[self.kredensial.pk]))
        self.assertContains(response, "Aspek SDM")
        self.assertContains(response, "Isi SDM")
        self.assertEqual(response.context["ringkasan_sdm"]["total"], 8)


@override_settings(ROOT_URLCONF="apps.core.tests.urls_admin")
class AdminSDMTests(SDMTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.root = get_user_model().objects.create_superuser("root", password="x")
        self.client.force_login(self.root)
        self.finalkan()

    def test_admin_hanya_baca(self):
        for model in ("aspeksdm", "kandidatdokter", "verifikasidaftardokter", "logdaftardokter"):  # baris dokter: inline
            with self.subTest(model=model):
                self.assertEqual(self.client.get(reverse(f"admin:sdm_{model}_add")).status_code, 403)
        for model in ("aspeksdm", "kandidatdokter", "verifikasidaftardokter", "logdaftardokter"):
            with self.subTest(model=model):
                self.assertEqual(self.client.get(reverse(f"admin:sdm_{model}_changelist")).status_code, 200)
        kandidat = self.kandidat()[0]
        url = reverse("admin:sdm_kandidatdokter_change", args=[kandidat.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"nama": "dr. Diubah Admin"})
        kandidat.refresh_from_db()
        self.assertEqual(kandidat.nama, "dr. Andi Fiktif")
        self.assertEqual(self.client.post(reverse("admin:sdm_kandidatdokter_delete", args=[kandidat.pk]), {"post": "yes"}).status_code, 403)
