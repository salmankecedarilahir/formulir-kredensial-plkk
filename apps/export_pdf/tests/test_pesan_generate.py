"""Pesan sukses Generate PDF tidak mengulang skor/kategori. Export, snapshot, dan PDF tetap memakai skor yang sama;
Review/Detail/Arsip tidak diubah pada patch ini."""

import re
from unittest import skipUnless

from django.urls import reverse

from apps.export_pdf.models import ExportPDF

from .base import PERSENTASE_STANDAR, TEMPLATE_ADA, TOTAL_STANDAR, ExportTestBase


@skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
class PesanGenerateTests(ExportTestBase):
    def generate_ikuti(self, kembali="review"):
        self.lengkapi()
        return self.client.post(reverse("export_pdf:generate", args=[self.kredensial.pk]), {"kembali": kembali}, follow=True)

    def test_pesan_sukses_tanpa_skor_persentase_kategori(self):
        response = self.generate_ikuti()
        pesan = [str(m) for m in response.context["messages"]]
        sukses = next(p for p in pesan if "berhasil dibuat" in p)
        self.assertIn("PDF resmi export v1 berhasil dibuat.", sukses)
        for terlarang in ("nilai", "kategori", "%", PERSENTASE_STANDAR, str(TOTAL_STANDAR), "319", "skor", "score"):
            self.assertNotIn(terlarang, sukses.lower())
        self.assertIsNone(re.search(r"\d+,\d+", sukses))

    def test_pesan_sukses_dari_halaman_detail_juga_tanpa_skor(self):
        response = self.generate_ikuti(kembali="detail")
        sukses = next(str(m) for m in response.context["messages"] if "berhasil dibuat" in str(m))
        for terlarang in ("nilai", "kategori", "%"):
            self.assertNotIn(terlarang, sukses.lower())

    def test_skor_tetap_tersimpan_di_export_dan_snapshot_dan_review_tidak_berubah(self):
        response = self.generate_ikuti()
        export = ExportPDF.objects.get(kredensial=self.kredensial, versi=1)
        # Skor backend tetap tersimpan persis seperti sebelumnya.
        self.assertEqual((export.total_nilai_akhir, export.nilai_maksimum), (TOTAL_STANDAR, 319))
        self.assertEqual(export.persentase_tampil, PERSENTASE_STANDAR)
        self.assertEqual(export.kategori, "A")
        self.assertEqual(export.snapshot["nilai"]["total"], TOTAL_STANDAR)
        # Review (hasil akhir) tidak diubah pada patch ini: skor akhir tetap tampil.
        html = response.content.decode()
        self.assertIn("data-total>255 / 319<", html)
        self.assertIn("data-persentase>79,94%<", html)

    def test_pesan_peringatan_dan_penolakan_tetap(self):
        # Penolakan (Review belum siap) tidak berubah dan tidak memuat skor.
        response = self.client.post(reverse("export_pdf:generate", args=[self.kredensial.pk]), {}, follow=True)
        pesan = " ".join(str(m) for m in response.context["messages"])
        self.assertIn("PDF resmi belum dapat dibuat", pesan)
        self.assertEqual(ExportPDF.objects.count(), 0)
