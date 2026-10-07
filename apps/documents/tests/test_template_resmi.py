import hashlib
import tempfile
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.test import SimpleTestCase, override_settings
from pypdf import PdfReader

from apps.documents.checks import check_template_pdf_resmi, sha256_file


class TemplatePdfResmiCheckTests(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "template.pdf"

    def jalankan_check(self, sha256=""):
        with override_settings(OFFICIAL_PDF_TEMPLATE_PATH=self.path, OFFICIAL_PDF_TEMPLATE_SHA256=sha256):
            return [m.id for m in check_template_pdf_resmi(None)]

    def test_peringatan_jika_template_belum_ada(self):
        self.assertEqual(self.jalankan_check(), ["documents.W001"])

    def test_error_jika_kosong_atau_bukan_pdf(self):
        self.path.write_bytes(b"")
        self.assertEqual(self.jalankan_check(), ["documents.E002"])
        self.path.write_bytes(b"<html>bukan pdf</html>")
        self.assertEqual(self.jalankan_check(), ["documents.E002"])

    def test_tanpa_hash_cukup_file_pdf_tersedia(self):
        self.path.write_bytes(b"%PDF-1.4 isi uji")
        self.assertEqual(self.jalankan_check(), [])

    def test_hash_cocok_dan_tidak_cocok(self):
        isi = b"%PDF-1.4 isi uji"
        self.path.write_bytes(isi)
        hash_asli = hashlib.sha256(isi).hexdigest()
        self.assertEqual(self.jalankan_check(hash_asli), [])

        self.path.write_bytes(isi + b" diubah")
        self.assertEqual(self.jalankan_check(hash_asli), ["documents.E001"])


@skipUnless(Path(settings.OFFICIAL_PDF_TEMPLATE_PATH).is_file(), "template PDF resmi belum tersedia")
class TemplatePdfResmiAsliTests(SimpleTestCase):
    """Validasi file template resmi yang sebenarnya (hanya dibaca)."""

    def test_template_resmi_utuh_dan_dapat_dibaca(self):
        path = Path(settings.OFFICIAL_PDF_TEMPLATE_PATH)

        self.assertEqual(sha256_file(path), settings.OFFICIAL_PDF_TEMPLATE_SHA256)
        self.assertEqual(check_template_pdf_resmi(None), [])

        reader = PdfReader(path, strict=True)
        self.assertFalse(reader.is_encrypted)
        self.assertEqual(len(reader.pages), 4)
        self.assertIn("Formulir Kredensial PLKK Rumah Sakit", reader.pages[0].extract_text())
        # Tetap utuh setelah dibaca.
        self.assertEqual(sha256_file(path), settings.OFFICIAL_PDF_TEMPLATE_SHA256)
