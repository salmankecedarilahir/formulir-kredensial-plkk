"""Formulir RS untuk faskes baru: alur pengisian existing sampai PDF resmi, tanpa perubahan alur RS. Data sintetis."""

from unittest import skipUnless

from django.test import override_settings
from django.urls import reverse

from apps.export_pdf import mapping
from apps.export_pdf.tests.base import PERSENTASE_STANDAR, TEMPLATE_ADA, ExportTestBase, teks_area
from apps.kredensial import services

NAMA = "RS Harapan Baru Sintetis"
KODE = "0071-RSHB"  # diisi pengguna; nol di depan dipertahankan


@skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
@override_settings(FASKES_BARU_AKTIF=True)
class ExportFaskesBaruTests(ExportTestBase):
    def buat_kredensial(self, faskes=None, periode=2026):
        if faskes is not None:
            return super().buat_kredensial(faskes, periode)
        return services.buat_kredensial_faskes_baru(
            kantor=self.kantor, nama=NAMA, kode=KODE, jenis="RUMAH_SAKIT", formulir="RS", periode=periode,
            dibuat_oleh=self.admin,
        )

    def test_isi_review_dan_pdf_resmi_memuat_nama_faskes_baru(self):
        self.assertTrue(self.kredensial.is_faskes_baru)
        self.lengkapi()
        review = self.buka()
        self.assertContains(review, NAMA)
        self.assertContains(review, "Faskes Baru / Belum Diverifikasi")
        export = self.export()
        self.assertEqual(export.snapshot["kredensial"]["nama_faskes"], NAMA)
        self.assertEqual(export.snapshot["kredensial"]["kode_faskes"], KODE)
        self.assertEqual(export.snapshot["nilai"]["persentase_tampil"], PERSENTASE_STANDAR)
        data = self.path_file(export.file).read_bytes()
        item = mapping.MAPPING["identitas.nama"]
        self.assertEqual(teks_area(data, item.halaman, item.kotak).strip(), NAMA)
        arsip = self.client.get(reverse("kredensial:detail", args=[self.kredensial.pk]))
        self.assertContains(arsip, NAMA)
        self.assertEqual(self.segar().jenis_formulir, "RS")
