"""Mode OCR demo (OCR_DINONAKTIFKAN=1): Tesseract TIDAK dijalankan, tidak ada keberhasilan palsu, PDF digital tetap
terbaca, dan pesan eksplisit sampai ke admin. Default lokal = OCR aktif seperti biasa.
"""

import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase, override_settings

from apps.documents import services
from apps.documents.models import StatusEkstraksi, StatusProses
from apps.documents.tests.fixtures import gambar, pdf_tanpa_teks, pdf_teks, teks_izin, unggah
from apps.ocr.engines import PESAN_OCR_DINONAKTIFKAN, EngineTidakTersedia, OcrDinonaktifkan, TesseractCli
from apps.ocr.pipeline import EkstraktorLokal
from apps.documents.tests.test_workflow import WorkflowTestBase


def tulis_temp(isi, ekstensi):
    berkas = tempfile.NamedTemporaryFile(suffix=ekstensi, delete=False)
    berkas.write(isi)
    berkas.close()
    return Path(berkas.name)


class PengaturanTests(SimpleTestCase):
    @override_settings(OCR_ENGINE="tesseract-cli")  # lingkungan uji Linux dapat memakai OCR_ENGINE=tesserocr
    def test_default_lokal_ocr_aktif(self):
        self.assertIs(settings.OCR_DINONAKTIFKAN, False)
        self.assertIsInstance(EkstraktorLokal().engine_ocr, TesseractCli)

    @override_settings(OCR_DINONAKTIFKAN=True)
    def test_mode_demo_memakai_engine_nonaktif(self):
        self.assertIsInstance(EkstraktorLokal().engine_ocr, OcrDinonaktifkan)

    @override_settings(OCR_DINONAKTIFKAN=True)
    def test_engine_eksplisit_tetap_dihormati(self):
        palsu = mock.Mock()
        self.assertIs(EkstraktorLokal(engine_ocr=palsu).engine_ocr, palsu)

    def test_pesan_jelas_dan_jujur(self):
        self.assertIn("OCR otomatis tidak tersedia pada deployment demo", PESAN_OCR_DINONAKTIFKAN)
        self.assertIn("verifikasi", PESAN_OCR_DINONAKTIFKAN)
        self.assertIn("manual", PESAN_OCR_DINONAKTIFKAN)


@override_settings(OCR_DINONAKTIFKAN=True)
class EkstraktorModeDemoTests(SimpleTestCase):
    def setUp(self):
        patch = mock.patch.object(subprocess, "run", side_effect=AssertionError("Tesseract/subprocess tidak boleh dijalankan"))
        patch.start()
        self.addCleanup(patch.stop)
        popen = mock.patch.object(subprocess, "Popen", side_effect=AssertionError("subprocess tidak boleh dijalankan"))
        popen.start()
        self.addCleanup(popen.stop)

    def path(self, isi, ekstensi):
        p = tulis_temp(isi, ekstensi)
        self.addCleanup(p.unlink)
        return str(p)

    def test_pdf_digital_tetap_terbaca_tanpa_ocr(self):
        hasil = EkstraktorLokal().ekstrak(self.path(pdf_teks(*teks_izin().splitlines()), ".pdf"), "PDF")
        self.assertEqual(hasil.metode, "TEXT_LAYER_PDF")
        self.assertIn("KEPUTUSAN KEPALA DINAS", hasil.teks)

    def test_pdf_scan_ditolak_dengan_pesan_eksplisit(self):
        with self.assertRaises(EngineTidakTersedia) as ctx:
            EkstraktorLokal().ekstrak(self.path(pdf_tanpa_teks(), ".pdf"), "PDF")
        self.assertEqual(str(ctx.exception), PESAN_OCR_DINONAKTIFKAN)

    def test_paksa_ocr_pada_pdf_digital_ditolak(self):
        with self.assertRaises(EngineTidakTersedia):
            EkstraktorLokal().ekstrak(self.path(pdf_teks(*teks_izin().splitlines()), ".pdf"), "PDF", paksa_ocr=True)

    def test_gambar_ditolak_dengan_pesan_eksplisit(self):
        for tipe, ekstensi, format_ in (("PNG", ".png", "PNG"), ("JPEG", ".jpg", "JPEG")):
            with self.subTest(tipe=tipe):
                with self.assertRaises(EngineTidakTersedia) as ctx:
                    EkstraktorLokal().ekstrak(self.path(gambar(format_), ekstensi), tipe)
                self.assertEqual(str(ctx.exception), PESAN_OCR_DINONAKTIFKAN)

    def test_engine_nonaktif_tidak_pernah_menghasilkan_teks(self):
        engine = OcrDinonaktifkan()
        with self.assertRaises(EngineTidakTersedia):
            engine.periksa()
        with self.assertRaises(EngineTidakTersedia):
            engine.baca_gambar(object())


@override_settings(OCR_DINONAKTIFKAN=True)
class AlurDokumenModeDemoTests(WorkflowTestBase):
    """Lewat service nyata (EkstraktorLokal asli, bukan ekstraktor palsu): hasil GAGAL + pesan sampai ke UI."""

    def setUp(self):
        super().setUp()
        self.ekstraktor = EkstraktorLokal()  # EkstraktorLokal nyata, mode demo
        run = mock.patch.object(subprocess, "run", side_effect=AssertionError("Tesseract tidak boleh dijalankan"))
        run.start()
        self.addCleanup(run.stop)

    def test_scan_gagal_jujur_dan_bisa_diisi_manual(self):
        dokumen = self.upload(berkas=unggah("scan.pdf", pdf_tanpa_teks(), "application/pdf"))
        hasil = services.proses_ekstraksi(dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.GAGAL)
        # Penyebab dibedakan: OCR tidak tersedia di server (bukan galat teknis / teks tidak terbaca).
        self.assertEqual(hasil.pesan, f"{services.JUDUL_OCR_TIDAK_TERSEDIA} {PESAN_OCR_DINONAKTIFKAN}")
        self.assertEqual(hasil.teks_mentah, "")
        self.assertEqual(hasil.field_terparsing, {})  # tidak ada data karangan
        dokumen.refresh_from_db()
        self.assertEqual(dokumen.status_proses, StatusProses.FAILED)

    def test_pdf_digital_berhasil(self):
        dokumen = self.upload(berkas=unggah("izin.pdf", pdf_teks(*teks_izin().splitlines()), "application/pdf"))
        hasil = services.proses_ekstraksi(dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.BERHASIL)
        self.assertEqual(hasil.metode, "TEXT_LAYER_PDF")

    def test_gambar_gagal_dengan_pesan(self):
        dokumen = self.upload(berkas=unggah("foto.png", gambar("PNG"), "image/png"))
        hasil = services.proses_ekstraksi(dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.GAGAL)
        # Penyebab dibedakan: OCR tidak tersedia di server (bukan galat teknis / teks tidak terbaca).
        self.assertEqual(hasil.pesan, f"{services.JUDUL_OCR_TIDAK_TERSEDIA} {PESAN_OCR_DINONAKTIFKAN}")


def jalankan_env(**env):
    import os

    e = {k: v for k, v in os.environ.items() if k not in {"OCR_DINONAKTIFKAN"}}
    e.update(env)
    e.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    return subprocess.run(
        [sys.executable, "-c", "import django; django.setup(); from django.conf import settings as s; print(s.OCR_DINONAKTIFKAN)"],
        capture_output=True, text=True, env=e, cwd=settings.BASE_DIR,
    )


class EnvOcrTests(SimpleTestCase):
    def test_env_menyalakan_mode_demo(self):
        self.assertEqual(jalankan_env(OCR_DINONAKTIFKAN="1").stdout.strip(), "True")

    def test_env_kosong_default_aktif(self):
        self.assertEqual(jalankan_env().stdout.strip(), "False")
