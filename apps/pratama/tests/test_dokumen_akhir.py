"""Dokumen akhir Formulir Pratama, alur sama dengan RS: Generate PDF Resmi (versi berurutan, append-only) ->
"Menunggu PDF bertanda tangan" -> upload PDF bertanda tangan -> "Selesai"; edit data -> "Sedang diisi" lagi.
Data fiktif; storage temporary dari test runner."""
import io

from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from pypdf import PdfReader

from apps.export_pdf.models import ExportPDF
from apps.export_pdf.tests.base import pdf_kosong
from apps.faskes.models import Faskes, JenisFaskes, KantorCabang, Wilayah
from apps.kredensial.models import Kredensial, StatusKredensial
from apps.pratama import katalog

from .test_pdf import IDENTITAS
from .test_pratama import dokumen_lengkap, jawaban_max, jawaban_total


@override_settings(KLASIFIKASI_FASKES_AKTIF=True, FORMULIR_PRATAMA_AKTIF=True, AUTH_WAJIB=False)
class DokumenAkhirPratamaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        w = Wilayah.objects.create(nama="KANWIL SINTETIS")
        kantor = KantorCabang.objects.create(wilayah=w, nama="KANTOR SINTETIS")
        cls.data_buat = dict(wilayah=w.pk, kantor=kantor.pk, periode=2027)
        cls.faskes = Faskes.objects.create(wilayah=w, kantor=kantor, kode_faskes="SINT-KLN", nama_faskes="KLINIK SINTETIS",
                                           jenis_faskes=JenisFaskes.KLINIK)

    def setUp(self):
        dokumen_lengkap(self)
        self.client.post(reverse("kredensial:baru"), {**self.data_buat, "faskes": self.faskes.pk})
        self.k = Kredensial.objects.get(faskes=self.faskes)

    def url(self, nama, *args):
        return reverse(nama, args=[self.k.pk, *args])

    def isi(self, jawaban=None):
        self.k.refresh_from_db()
        legalitas = {i["kode"]: "YA" for i in katalog.LEGALITAS}
        data = {**IDENTITAS, **legalitas, **(jawaban or jawaban_max()), "revisi": str(self.k.pratama.revisi),
                "aksi": "selesai"}
        self.assertRedirects(self.client.post(self.url("pratama:formulir"), data), self.url("pratama:hasil"))

    def status(self):
        self.k.refresh_from_db()
        return self.k.status

    def generate(self, **ekstra):
        return self.client.post(self.url("export_pdf:generate"), {"kembali": "review", **ekstra})

    def upload_ttd(self, versi, jumlah_halaman):
        berkas = SimpleUploadedFile("formulir-ttd.pdf", pdf_kosong(jumlah_halaman), content_type="application/pdf")
        return self.client.post(self.url("export_pdf:upload_ttd", versi), {"berkas": berkas, "kembali": "review"})

    def test_alur_lengkap_sampai_selesai_seperti_rs(self):
        self.isi()
        self.assertEqual(self.status(), StatusKredensial.IN_PROGRESS)
        hasil = self.client.get(self.url("pratama:hasil"))
        self.assertContains(hasil, f'action="{self.url("export_pdf:generate")}"')
        self.assertContains(hasil, "Belum ada PDF resmi yang dibuat")

        # Nilai/total tidak pernah dibaca dari POST: dihitung ulang di server.
        r = self.generate(total="1", kategori="C", persentase="1")
        self.assertRedirects(r, self.url("pratama:hasil") + "#dokumen-akhir", fetch_redirect_response=False)
        export = ExportPDF.objects.get(kredensial=self.k)
        self.assertEqual((export.versi, export.total_nilai_akhir, export.nilai_maksimum, export.kategori,
                          export.persentase_tampil, export.persentase_exact), (1, 140, 140, "A", "100,00%", "100"))
        self.assertEqual((export.nilai_a, export.nilai_b, export.nilai_c), (8, 28, 12))
        self.assertEqual((export.nilai_berbobot_a, export.nilai_berbobot_b, export.nilai_berbobot_c), (32, 84, 24))
        self.assertEqual(export.nama_file, "Formulir_Kredensial_Pratama_SINT-KLN_2027_v1.pdf")
        self.assertEqual(export.snapshot["jenis_formulir"], "PRATAMA")
        self.assertEqual(export.snapshot["identitas"]["kepala_kantor"], "Kepala Sintetis")
        from apps.monitoring.ekspor_snapshot import _satu

        projected = _satu(export.snapshot, {"pratama": {"identitas": self.k.pratama.identitas, "jawaban": self.k.pratama.jawaban}})
        self.assertEqual(projected["snapshot"], export.snapshot)
        self.assertIs(projected["berbeda_dari_jawaban_sekarang"], False)
        self.assertEqual(export.template_sha256, katalog.SUMBER["workbook_sha256"])
        self.assertEqual(self.status(), StatusKredensial.WAITING_SIGNED_DOCUMENT)
        self.assertContains(self.client.get(reverse("kredensial:dashboard")), "Menunggu PDF bertanda tangan")

        unduh = self.client.get(self.url("export_pdf:unduh", 1))
        isi = b"".join(unduh.streaming_content)
        self.assertEqual(unduh.status_code, 200)
        reader = PdfReader(io.BytesIO(isi))
        self.assertEqual(len(reader.pages), export.jumlah_halaman)
        self.assertIn("Formulir Kredensialing PLKK Pratama", reader.pages[0].extract_text())

        r = self.upload_ttd(1, export.jumlah_halaman)
        self.assertRedirects(r, self.url("pratama:hasil") + "#dokumen-akhir", fetch_redirect_response=False)
        self.assertEqual(self.status(), StatusKredensial.COMPLETED)
        self.assertEqual(self.client.get(self.url("export_pdf:unduh_ttd", 1, 1)).status_code, 200)
        hasil = self.client.get(self.url("pratama:hasil"))
        self.assertContains(hasil, "Unduh bertanda tangan")
        self.assertContains(hasil, '<span class="badge badge--completed">Selesai</span>', html=True)

    def test_edit_setelah_export_kembali_sedang_diisi_lalu_export_ulang(self):
        self.isi()
        self.generate()
        self.upload_ttd(1, ExportPDF.objects.get(kredensial=self.k).jumlah_halaman)
        self.assertEqual(self.status(), StatusKredensial.COMPLETED)

        self.isi(jawaban_total(103))  # data berubah
        self.assertEqual(self.status(), StatusKredensial.IN_PROGRESS)
        self.generate()
        v2 = ExportPDF.objects.get(kredensial=self.k, versi=2)
        self.assertEqual((v2.total_nilai_akhir, v2.kategori), (103, "B"))
        self.assertEqual(ExportPDF.objects.get(kredensial=self.k, versi=1).total_nilai_akhir, 140)  # riwayat tetap
        self.assertEqual(self.status(), StatusKredensial.WAITING_SIGNED_DOCUMENT)
        # Upload untuk versi lama tidak menyelesaikan kredensial.
        self.upload_ttd(1, v2.jumlah_halaman)
        self.assertEqual(self.status(), StatusKredensial.WAITING_SIGNED_DOCUMENT)
        self.upload_ttd(2, v2.jumlah_halaman)
        self.assertEqual(self.status(), StatusKredensial.COMPLETED)

    def test_simpan_tanpa_perubahan_tidak_mengubah_status(self):
        self.isi()
        self.generate()
        self.isi()
        self.assertEqual(self.status(), StatusKredensial.WAITING_SIGNED_DOCUMENT)

    def test_isian_belum_lengkap_tidak_membuat_export(self):
        r = self.generate()
        self.assertRedirects(r, self.url("pratama:hasil") + "#dokumen-akhir", fetch_redirect_response=False)
        self.assertFalse(ExportPDF.objects.exists())
        pesan = [str(m) for m in get_messages(r.wsgi_request)]
        self.assertTrue(any("isian Pratama belum siap" in p and "Isian belum lengkap" in p for p in pesan), pesan)
        self.assertNotEqual(self.status(), StatusKredensial.WAITING_SIGNED_DOCUMENT)
        hasil = self.client.get(self.url("pratama:hasil"))
        self.assertContains(hasil, "data-generate-nonaktif")
        self.assertContains(hasil, "Isian belum lengkap")

    def test_formulir_pratama_nonaktif_generate_dan_upload_404_unduh_tetap(self):
        self.isi()
        self.generate()
        with override_settings(FORMULIR_PRATAMA_AKTIF=False):
            self.assertEqual(self.generate().status_code, 404)
            self.assertEqual(self.upload_ttd(1, 4).status_code, 404)
            self.assertEqual(self.client.get(self.url("export_pdf:unduh", 1)).status_code, 200)
        self.assertEqual(ExportPDF.objects.filter(kredensial=self.k).count(), 1)

    def test_tetap_bisa_diedit_saat_menunggu_dan_selesai(self):
        self.isi()
        self.generate()
        self.assertEqual(self.client.get(self.url("pratama:formulir")).status_code, 200)
        self.upload_ttd(1, ExportPDF.objects.get(kredensial=self.k).jumlah_halaman)
        self.assertEqual(self.client.get(self.url("pratama:formulir")).status_code, 200)
