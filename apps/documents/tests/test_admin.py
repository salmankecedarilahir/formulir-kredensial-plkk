"""Admin dokumen hanya-baca: aturan workflow & histori tidak dapat dilewati lewat Admin Data."""

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.documents import services
from apps.documents.models import Dokumen, HasilEkstraksi, JenisDokumen, VerifikasiDokumen
from apps.kredensial.models import AspekLegalitas

from .fixtures import DokumenTestMixin, unggah_pdf


@override_settings(ROOT_URLCONF="apps.core.tests.urls_admin")
class DokumenAdminTests(DokumenTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        superuser = get_user_model().objects.create_superuser("super", password="x")
        self.client.force_login(superuser)
        self.kredensial = self.buat_kredensial()
        self.dokumen = services.upload_dokumen(
            kredensial=self.kredensial, jenis=JenisDokumen.IZIN_OPERASIONAL, berkas=unggah_pdf(), oleh=superuser
        )
        services.proses_ekstraksi(self.dokumen)
        services.konfirmasi_dokumen(
            self.dokumen, {"nomor": "1/IO/2025", "tanggal_berakhir": self.hari_ini}, oleh=superuser
        )

    def test_halaman_admin_dapat_dibuka_dan_hanya_baca(self):
        for model, obj in (
            (Dokumen, self.dokumen),
            (HasilEkstraksi, HasilEkstraksi.objects.get()),
            (VerifikasiDokumen, VerifikasiDokumen.objects.get()),
        ):
            nama = model._meta.model_name
            with self.subTest(model=nama):
                self.assertEqual(self.client.get(reverse(f"admin:documents_{nama}_changelist")).status_code, 200)
                ubah = self.client.get(reverse(f"admin:documents_{nama}_change", args=[obj.pk]))
                self.assertEqual(ubah.status_code, 200)
                self.assertNotContains(ubah, 'name="_save"')
                self.assertEqual(self.client.get(reverse(f"admin:documents_{nama}_add")).status_code, 403)
                self.assertEqual(self.client.post(reverse(f"admin:documents_{nama}_delete", args=[obj.pk]), {"post": "yes"}).status_code, 403)
        self.assertEqual(Dokumen.objects.count(), 1)

    def test_tautan_file_lewat_view_unduh_bukan_url_media(self):
        response = self.client.get(reverse("admin:documents_dokumen_change", args=[self.dokumen.pk]))
        self.assertContains(response, reverse("documents:unduh", args=[self.kredensial.pk, self.dokumen.pk]))
        self.assertNotContains(response, "/media/")

    def test_aspek_legalitas_hanya_baca_di_admin_kredensial(self):
        url = reverse("admin:kredensial_kredensial_change", args=[self.kredensial.pk])
        response = self.client.get(url)

        self.assertContains(response, "Surat Izin Operasional")
        self.assertNotContains(response, 'name="aspek_legalitas-0-izin_operasional"')
        self.assertEqual(AspekLegalitas.objects.get(kredensial=self.kredensial).izin_operasional, "BELUM_DIJAWAB")
