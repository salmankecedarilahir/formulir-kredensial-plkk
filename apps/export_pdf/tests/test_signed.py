"""Upload PDF bertanda tangan (Tahap 8): hanya PDF valid, terkait versi export tertentu, riwayat append-only,
hash, storage privat, unduh admin-only, dan peringatan jumlah halaman. "Scan" = PDF sintetis kosong.
"""

from pathlib import Path
from unittest import mock

from django.test import Client, override_settings
from django.urls import reverse

from apps.accounts.aktor import get_system_actor
from apps.documents.models import AppendOnlyError
from apps.export_pdf import services
from apps.export_pdf.models import SUBFOLDER_SIGNED, ExportPDF, PDFBertandaTangan, StatusExport

from .base import gambar_png, pdf_kosong, sha256_bytes, sha256_path, unggah_pdf_ttd
from .test_export import ExportBase, pesan_redirect


class SignedBase(ExportBase):
    def setUp(self):
        super().setUp()
        self.lengkapi()
        self.v1 = self.export()

    def ttd(self, export=None):
        return list(PDFBertandaTangan.objects.filter(export=export or self.v1).order_by("revisi"))

    def assertDitolak(self, response, potongan):
        self.assertEqual(response.status_code, 302)
        self.assertIn(potongan, " ".join(pesan_redirect(self.client, response)))
        self.assertEqual(PDFBertandaTangan.objects.count(), 0)
        self.assertEqual(self.file_signed(), [])


class ValidasiUploadTests(SignedBase):
    def test_pdf_valid_diterima(self):
        response = self.upload_ttd()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("kredensial:review", args=[self.kredensial.pk]) + "#dokumen-akhir")
        dokumen = PDFBertandaTangan.objects.get()
        self.assertEqual((dokumen.export, dokumen.revisi, dokumen.jumlah_halaman), (self.v1, 1, 4))
        self.assertTrue(dokumen.jumlah_halaman_sesuai)
        self.assertEqual(dokumen.peringatan, [])
        self.assertIn("berhasil diupload (revisi 1, 4 halaman)", " ".join(pesan_redirect(self.client, response)))

    def test_hanya_pdf(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        for nama, isi in (("scan.png", gambar_png()), ("scan.jpg", b"\xff\xd8\xff" + b"0" * 50), ("scan.docx", b"PK\x03\x04")):
            with self.subTest(nama=nama):
                self.assertDitolak(self.upload_ttd(berkas=SimpleUploadedFile(nama, isi)), "Hanya file PDF")

    def test_pdf_palsu_ditolak(self):
        for isi in (b"MZ\x90\x00 executable palsu", b"bukan pdf sama sekali", b"<html>%PDF-1.4</html>"):
            with self.subTest(isi=isi[:10]):
                self.assertDitolak(self.upload_ttd(berkas=unggah_pdf_ttd("scan.pdf", isi)), "Isi file tidak sesuai dengan format .pdf")

    def test_pdf_rusak_ditolak(self):
        self.assertDitolak(self.upload_ttd(berkas=unggah_pdf_ttd("scan.pdf", b"%PDF-1.4\nrusak tanpa struktur")), "rusak")

    def test_pdf_berpassword_ditolak(self):
        self.assertDitolak(self.upload_ttd(berkas=unggah_pdf_ttd(isi=pdf_kosong(4, password="rahasia"))), "password")

    def test_file_kosong_ditolak(self):
        self.assertDitolak(self.upload_ttd(berkas=unggah_pdf_ttd(isi=b"")), "0 byte")

    def test_tanpa_file_ditolak(self):
        response = self.client.post(reverse("export_pdf:upload_ttd", args=[self.kredensial.pk, 1]), {})
        self.assertDitolak(response, "Pilih file PDF bertanda tangan")

    @override_settings(PDF_BERTANDA_TANGAN_UKURAN_MAKS_BYTE=1024 * 1024)
    def test_terlalu_besar_ditolak(self):
        besar = pdf_kosong(4) + b"%" + b"0" * (1024 * 1024)
        self.assertDitolak(self.upload_ttd(berkas=unggah_pdf_ttd(isi=besar)), "Ukuran file melebihi batas 1 MB")

    @override_settings(PDF_BERTANDA_TANGAN_MAKS_HALAMAN=5)
    def test_jumlah_halaman_tidak_wajar_ditolak(self):
        self.assertDitolak(self.upload_ttd(berkas=unggah_pdf_ttd(jumlah_halaman=6)), "6 halaman (maks. 5)")

    def test_nama_file_path_traversal_aman(self):
        self.upload_ttd(berkas=unggah_pdf_ttd("..\\..\\..\\etc/passwd.pdf"))
        dokumen = PDFBertandaTangan.objects.get()
        self.assertEqual(dokumen.nama_file_asli, "passwd.pdf")
        self.assertDiStoragePrivat(dokumen.file, SUBFOLDER_SIGNED)
        self.assertNotIn("passwd", dokumen.file.name)

    def test_peringatan_jumlah_halaman_berbeda(self):
        response = self.upload_ttd(berkas=unggah_pdf_ttd(jumlah_halaman=3))
        dokumen = PDFBertandaTangan.objects.get()
        self.assertEqual(dokumen.jumlah_halaman, 3)
        self.assertFalse(dokumen.jumlah_halaman_sesuai)
        self.assertEqual(len(dokumen.peringatan), 1)
        self.assertIn("Jumlah halaman PDF bertanda tangan (3) berbeda dari PDF hasil export v1 (4 halaman)", dokumen.peringatan[0])
        self.assertIn("berbeda dari PDF hasil export", " ".join(pesan_redirect(self.client, response)))
        halaman = self.client.get(reverse("kredensial:review", args=[self.kredensial.pk]))
        self.assertContains(halaman, "halaman berbeda")

    def test_peringatan_file_identik_dengan_pdf_export(self):
        isi = self.path_file(self.v1.file).read_bytes()
        self.upload_ttd(berkas=unggah_pdf_ttd(isi=isi))
        dokumen = PDFBertandaTangan.objects.get()
        self.assertTrue(any("identik dengan PDF hasil export" in p for p in dokumen.peringatan))


class VersiUploadTests(SignedBase):
    def test_terkait_versi_yang_tepat(self):
        v2 = self.export()
        self.upload_ttd(versi=1, data={"export": v2.pk, "versi": 2, "kredensial": 999})  # field POST diabaikan
        dokumen = PDFBertandaTangan.objects.get()
        self.assertEqual(dokumen.export, self.v1)
        self.assertEqual(ExportPDF.objects.get(pk=self.v1.pk).status, StatusExport.SIGNED_UPLOADED)
        self.assertEqual(ExportPDF.objects.get(pk=v2.pk).status, StatusExport.GENERATED)
        self.assertTrue(any("versi export terbaru adalah v2" in p for p in dokumen.peringatan))

    def test_versi_tidak_ada_atau_kredensial_lain_404(self):
        self.assertEqual(self.upload_ttd(versi=2).status_code, 404)
        lain = self.buat_kredensial(faskes=self.buat_faskes("K999", "RS Beta Fiktif"))
        self.assertEqual(self.upload_ttd(versi=1, kredensial=lain).status_code, 404)
        self.assertEqual(PDFBertandaTangan.objects.count(), 0)
        self.assertEqual(self.file_signed(), [])

    def test_service_menolak_berkas_tidak_valid_sebelum_menulis(self):
        from django.core.exceptions import ValidationError

        with self.assertRaises(ValidationError):
            services.upload_pdf_bertanda_tangan(self.v1, unggah_pdf_ttd(isi=b"MZ"), oleh=self.admin)
        self.assertEqual(self.file_signed(), [])

    def test_upload_dan_arsip_tanpa_login_bisa(self):
        self.client.logout()
        response = self.upload_ttd()
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("login", response.url)
        dokumen = PDFBertandaTangan.objects.get()
        self.assertEqual((dokumen.diupload_oleh, dokumen.diupload_oleh_nama), (get_system_actor(), "Sistem"))
        self.assertEqual(ExportPDF.objects.get(pk=self.v1.pk).status, StatusExport.SIGNED_UPLOADED)
        arsip = self.client.get(reverse("kredensial:detail", args=[self.kredensial.pk]))
        self.assertEqual(arsip.status_code, 200)

    def test_csrf_tetap_aktif_untuk_generate_dan_upload(self):
        klien = Client(enforce_csrf_checks=True)
        for url in (
            reverse("export_pdf:generate", args=[self.kredensial.pk]),
            reverse("export_pdf:upload_ttd", args=[self.kredensial.pk, 1]),
        ):
            with self.subTest(url=url):
                self.assertEqual(klien.post(url, {"berkas": unggah_pdf_ttd()}).status_code, 403)
        self.assertEqual(PDFBertandaTangan.objects.count(), 0)
        self.assertEqual(self.jumlah_export(), 1)  # hanya v1 dari setUp

    def test_hanya_post(self):
        self.assertEqual(self.client.get(reverse("export_pdf:upload_ttd", args=[self.kredensial.pk, 1])).status_code, 405)


class RiwayatUploadTests(SignedBase):
    def test_ganti_membuat_revisi_baru_tanpa_menimpa(self):
        self.upload_ttd(berkas=unggah_pdf_ttd("scan-1.pdf", jumlah_halaman=4))
        r1 = self.ttd()[0]
        isi_r1 = self.path_file(r1.file).read_bytes()
        self.upload_ttd(berkas=unggah_pdf_ttd("scan-2.pdf", isi=pdf_kosong(4, ukuran=(600, 850))))
        r1_lama, r2 = self.ttd()
        self.assertEqual((r1_lama.revisi, r2.revisi), (1, 2))
        self.assertEqual(r2.menggantikan, r1_lama)
        self.assertNotEqual(r1_lama.file.name, r2.file.name)
        self.assertEqual(self.path_file(r1_lama.file).read_bytes(), isi_r1)  # file lama tidak ditimpa
        self.assertEqual(r1_lama.sha256, r1.sha256)
        self.assertEqual(ExportPDF.objects.get(pk=self.v1.pk).pdf_bertanda_tangan_terakhir(), r2)
        self.assertEqual(len(self.file_signed()), 2)
        # Riwayat tampil di arsip.
        response = self.client.get(reverse("kredensial:review", args=[self.kredensial.pk]))
        self.assertContains(response, "Riwayat PDF bertanda tangan v1 (2 revisi")
        self.assertContains(response, reverse("export_pdf:unduh_ttd", args=[self.kredensial.pk, 1, 1]))
        self.assertContains(response, reverse("export_pdf:unduh_ttd", args=[self.kredensial.pk, 1, 2]))

    def test_riwayat_append_only(self):
        self.upload_ttd()
        dokumen = PDFBertandaTangan.objects.get()
        dokumen.nama_file_asli = "ubah.pdf"
        with self.assertRaises(AppendOnlyError):
            dokumen.save()
        with self.assertRaises(AppendOnlyError):
            PDFBertandaTangan.objects.filter(pk=dokumen.pk).update(sha256="0" * 64)
        with self.assertRaises(AppendOnlyError):
            PDFBertandaTangan.objects.all().delete()
        with self.assertRaises(AppendOnlyError):
            dokumen.delete()

    def test_hash_ukuran_dan_audit_disimpan(self):
        isi = pdf_kosong(4)
        self.upload_ttd(berkas=unggah_pdf_ttd(isi=isi))
        dokumen = PDFBertandaTangan.objects.get()
        self.assertEqual(dokumen.sha256, sha256_bytes(isi))
        self.assertEqual(dokumen.sha256, sha256_path(self.path_file(dokumen.file)))
        self.assertEqual(dokumen.ukuran_byte, len(isi))
        self.assertEqual((dokumen.diupload_oleh, dokumen.diupload_oleh_nama), (self.admin, self.admin.username))
        self.assertIsNotNone(dokumen.diupload_pada)

    def test_file_di_storage_privat(self):
        self.upload_ttd()
        self.assertDiStoragePrivat(PDFBertandaTangan.objects.get().file, SUBFOLDER_SIGNED)

    def test_storage_gagal_tidak_meninggalkan_baris(self):
        from apps.documents.storage import penyimpanan_dokumen

        with mock.patch.object(penyimpanan_dokumen(), "save", side_effect=OSError("disk penuh (uji)")):
            response = self.upload_ttd()
        self.assertDitolak(response, "gagal disimpan")

    def test_storage_gagal_setelah_chunk_pertama_file_parsial_dihapus(self):
        berkas = unggah_pdf_ttd()
        chunks_asli = berkas.chunks
        panggilan = 0

        def potongan_gagal(*args, **kwargs):
            nonlocal panggilan
            panggilan += 1
            if panggilan == 1:  # pembacaan hash saat validasi masih berhasil
                yield from chunks_asli(*args, **kwargs)
            else:  # penulisan storage gagal setelah file dibuat
                yield b"%PDF-file-parsial"
                raise OSError("disk penuh setelah chunk pertama (uji)")

        with mock.patch.object(berkas, "chunks", potongan_gagal):
            with self.assertRaisesMessage(services.ExportError, "gagal disimpan ke storage"):
                services.upload_pdf_bertanda_tangan(self.v1, berkas, oleh=self.admin)
        self.assertEqual(PDFBertandaTangan.objects.count(), 0)
        self.assertEqual(self.file_signed(), [])

    def test_peringatan_revisi_lama_tetap_terlihat_setelah_pengganti_normal(self):
        for jumlah in (3, 5):
            self.upload_ttd(berkas=unggah_pdf_ttd(jumlah_halaman=jumlah))
        lama = self.ttd()
        self.upload_ttd(berkas=unggah_pdf_ttd(jumlah_halaman=4))
        self.assertTrue(self.ttd()[-1].jumlah_halaman_sesuai)
        for halaman in ("review", "detail"):
            response = self.client.get(reverse(f"kredensial:{halaman}", args=[self.kredensial.pk]))
            for dokumen in lama:
                with self.subTest(halaman=halaman, revisi=dokumen.revisi):
                    self.assertContains(response, dokumen.peringatan[0])
            self.assertContains(response, "halaman berbeda", count=2)

    def test_database_gagal_file_dihapus(self):
        with mock.patch("apps.export_pdf.services.PDFBertandaTangan.objects.create", side_effect=RuntimeError("uji")):
            with self.assertRaises(RuntimeError):
                services.upload_pdf_bertanda_tangan(self.v1, unggah_pdf_ttd(), oleh=self.admin)
        self.assertEqual(self.file_signed(), [])

    def test_ui_status_dan_tanggal_upload(self):
        self.upload_ttd()
        response = self.client.get(reverse("kredensial:review", args=[self.kredensial.pk]))
        self.assertContains(response, StatusExport.SIGNED_UPLOADED.label)
        self.assertContains(response, "Unduh bertanda tangan")
        self.assertContains(response, "Ganti (revisi baru)")


class UnduhSignedTests(SignedBase):
    def setUp(self):
        super().setUp()
        self.upload_ttd()
        self.dokumen = PDFBertandaTangan.objects.get()
        self.url = reverse("export_pdf:unduh_ttd", args=[self.kredensial.pk, 1, 1])

    def test_admin_dapat_unduh(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(response["Cache-Control"], "no-store, private")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(b"".join(response.streaming_content), self.path_file(self.dokumen.file).read_bytes())
        self.assertNotIn(str(Path(self.media_root)), response["Content-Disposition"])

    def test_unduh_tanpa_login_bisa(self):
        self.client.logout()
        response = self.client.get(self.url)
        self.addCleanup(response.close)  # Windows: tutup file sebelum folder TEMP dibersihkan.
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(response["Cache-Control"], "no-store, private")

    def test_lintas_versi_dan_kredensial_404(self):
        self.export()  # v2 tanpa PDF bertanda tangan
        self.assertEqual(self.client.get(reverse("export_pdf:unduh_ttd", args=[self.kredensial.pk, 2, 1])).status_code, 404)
        self.assertEqual(self.client.get(reverse("export_pdf:unduh_ttd", args=[self.kredensial.pk, 1, 2])).status_code, 404)
        lain = self.buat_kredensial(faskes=self.buat_faskes("K999", "RS Beta Fiktif"))
        self.assertEqual(self.client.get(reverse("export_pdf:unduh_ttd", args=[lain.pk, 1, 1])).status_code, 404)
