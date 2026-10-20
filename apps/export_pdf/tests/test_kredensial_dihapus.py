"""Export PDF resmi untuk kredensial yang sudah dihapus (mis. hapus menang race): ditolak terkendali, tanpa file/baris.

Race nyata dengan dua transaksi PostgreSQL diuji di apps/kredensial/tests/test_hapus_konkurensi.py.
"""

from pathlib import Path
from unittest import mock, skipUnless

from django.urls import reverse

from apps.export_pdf import services
from apps.export_pdf.models import SUBFOLDER_GENERATED, ExportPDF
from apps.kredensial import services as kredensial_services
from apps.kredensial.models import Kredensial

from .base import TEMPLATE_ADA, ExportTestBase


@skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
class ExportKredensialDihapusTests(ExportTestBase):
    def file_generated(self):
        folder = Path(self.media_root) / SUBFOLDER_GENERATED
        return [p for p in folder.rglob("*") if p.is_file()] if folder.exists() else []

    def test_service_menolak_tanpa_file_maupun_baris(self):
        self.lengkapi()
        basi = self.segar()  # objek yang dipegang request export sebelum hapus selesai
        kredensial_services.hapus_kredensial(basi.pk)

        with mock.patch.object(services, "baca_template", wraps=services.baca_template) as baca:
            with self.assertRaisesMessage(services.KredensialSudahDihapus, "sudah dihapus"):
                services.buat_export(basi, oleh=self.admin)
        baca.assert_not_called()  # berhenti sebelum PDF disusun / storage disentuh
        self.assertIsInstance(services.KredensialSudahDihapus("x"), services.ExportError)
        self.assertEqual(ExportPDF.objects.count(), 0)
        self.assertEqual(self.file_generated(), [])
        self.assertFalse(Kredensial.objects.filter(pk=basi.pk).exists())

    def test_view_kembali_ke_dashboard_dengan_pesan_bukan_500(self):
        self.lengkapi()
        with mock.patch.object(services, "buat_export", side_effect=services.KredensialSudahDihapus("Kredensial sudah dihapus.")):
            response = self.generate(follow=True)
        self.assertEqual(response.redirect_chain, [(reverse("kredensial:dashboard"), 302)])
        self.assertTrue(any("sudah dihapus" in str(m) for m in response.context["messages"]))

    def test_export_normal_tidak_berubah(self):
        self.lengkapi()
        export = self.export()
        self.assertEqual(export.versi, 1)
        self.assertEqual(len(self.file_generated()), 1)
