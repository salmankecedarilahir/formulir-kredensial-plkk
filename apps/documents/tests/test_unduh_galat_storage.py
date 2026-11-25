"""Unduhan file (PDF export, PDF bertanda tangan, dokumen legalitas/SDM) saat storage sehat, file hilang, dan storage gagal.

Regresi AUDIT-001: galat storage/SDK (OSError dari adapter Blob) dahulu menjadi HTTP 500 mentah karena view hanya
menangkap FileNotFoundError dan ValueError. Kini: file ada -> 200 (isi + header benar); file tidak ada -> 404;
storage/SDK gagal -> 503 yang jelas (tanpa membocorkan detail). Semua di atas Blob PALSU (tanpa jaringan).
"""

import hashlib
import sys
import types
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.documents.models import Dokumen
from apps.documents.views import PESAN_STORAGE_GAGAL
from apps.export_pdf.models import PDFBertandaTangan
from apps.export_pdf.tests.base import pdf_kosong
from apps.export_pdf.tests.test_export import ExportBase

from .blob_palsu import BlobError, pasang_blob_palsu

RAHASIA = "vercel_blob_rw_TOKEN_RAHASIA_123"


class UnduhGalatStorageTests(ExportBase):
    def setUp(self):
        super().setUp()
        self.store, self.adapter = pasang_blob_palsu(self)
        self.lengkapi()
        k = self.kredensial.pk
        self.export_ = self.export()
        self.isi_ttd = pdf_kosong(4)
        self.upload_ttd(berkas=SimpleUploadedFile("scan.pdf", self.isi_ttd, content_type="application/pdf"))
        self.ttd = PDFBertandaTangan.objects.get(export=self.export_)
        self.dokumen = Dokumen.objects.filter(kredensial=self.kredensial).first()  # dokumen daftar dokter (lewat Blob)
        self.url = {
            "export": reverse("export_pdf:unduh", args=[k, self.export_.versi]),
            "bertanda_tangan": reverse("export_pdf:unduh_ttd", args=[k, self.export_.versi, self.ttd.revisi]),
            "dokumen": reverse("documents:unduh", args=[k, self.dokumen.pk]),
        }

    def isi_di_blob(self, nama):
        return {
            "export": self.store.objek[self.export_.file.name],
            "bertanda_tangan": self.store.objek[self.ttd.file.name],
            "dokumen": self.store.objek[self.dokumen.file.name],
        }[nama]

    def test_file_ada_200_isi_dan_header_benar(self):
        for nama, url in self.url.items():
            with self.subTest(nama):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                isi = b"".join(response.streaming_content)
                self.assertEqual(hashlib.sha256(isi).hexdigest(), hashlib.sha256(self.isi_di_blob(nama)).hexdigest())  # byte tidak berubah
                self.assertEqual(response["Content-Type"], "application/pdf")
                self.assertTrue(response["Content-Disposition"].startswith("inline; filename="))
                self.assertEqual(response["Cache-Control"], "no-store, private")
                self.assertEqual(response["X-Content-Type-Options"], "nosniff")
                # CSP boleh menyebut skema blob: lokal; URL atau token storage privat tetap tak boleh dikirim.
                self.assertNotIn("Location", response)
                self.assertNotRegex(str(response.headers).lower(), r"https?://[^\s\"']*blob\.")
                self.assertNotIn(RAHASIA, str(response.headers))

    def test_file_hilang_di_storage_404(self):
        self.store.objek.clear()
        for nama, url in self.url.items():
            with self.subTest(nama):
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_storage_gagal_503_bukan_500_dan_tidak_membocorkan_detail(self):
        self.store.gagal = {"get": BlobError(f"401 token {RAHASIA} https://store.private.blob.example/a?sig=abc")}
        for nama, url in self.url.items():
            with self.subTest(nama), self.assertLogs("apps.documents.views", level="ERROR") as log:
                response = self.client.get(url)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.content.decode(), PESAN_STORAGE_GAGAL)
                self.assertEqual(response["Retry-After"], "30")
                self.assertEqual(response["Cache-Control"], "no-store, private")
                self.assertNotIn(RAHASIA, response.content.decode() + str(response.headers) + "".join(log.output))
                self.assertNotIn("sig=abc", response.content.decode() + "".join(log.output))
                self.assertIn("OSError", "".join(log.output))  # hanya nama kelas galat yang dicatat

    def test_sdk_tidak_kompatibel_503_bukan_500(self):
        """SDK dengan API berubah (BlobClient hilang, seperti vercel 0.12.x): unduhan -> 503, bukan HTTP 500."""
        self.adapter._pabrik_klien = None  # pakai jalur impor SDK nyata, bukan klien palsu
        modul = types.ModuleType("vercel.blob")
        with mock.patch.dict(sys.modules, {"vercel": types.ModuleType("vercel"), "vercel.blob": modul}):
            for nama, url in self.url.items():
                with self.subTest(nama), self.assertLogs("apps.documents.views", level="ERROR"):
                    self.assertEqual(self.client.get(url).status_code, 503)

    def test_pulih_setelah_storage_normal_kembali(self):
        self.store.gagal = {"get": BlobError("down")}
        self.assertEqual(self.client.get(self.url["export"]).status_code, 503)
        self.store.gagal = {}
        self.assertEqual(self.client.get(self.url["export"]).status_code, 200)

    def test_kredensial_lain_tetap_404(self):
        """Kepemilikan tetap dicek sebelum storage dibaca (tidak ada pembacaan storage untuk kredensial lain)."""
        lain = self.buat_kredensial(faskes=self.buat_faskes("K998", "RS Lain Fiktif"))
        self.store.panggilan.clear()
        url = reverse("export_pdf:unduh", args=[lain.pk, self.export_.versi])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual([op for op, _ in self.store.panggilan if op == "get"], [])
