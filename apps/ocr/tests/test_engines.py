"""Adapter engine & pipeline ekstraksi lokal.

Test utama memakai engine OCR palsu / subprocess yang di-mock, sehingga tidak
membutuhkan Tesseract. Satu test integrasi (tag `ocr_engine`) memakai Tesseract
asli dan otomatis dilewati bila program tersebut tidak terpasang.
"""

import io
import shutil
import subprocess
from pathlib import Path
from unittest import mock, skipUnless

from django.conf import settings
from django.test import SimpleTestCase, override_settings, tag

from apps.documents.models import MetodeEkstraksi, TipeFile
from apps.documents.tests.fixtures import gambar, pdf_tanpa_teks, pdf_teks
from apps.ocr import pipeline
from apps.ocr.engines import (
    PESAN_SETUP_TESSERACT,
    EkstraksiGagal,
    EngineTidakTersedia,
    HasilOcrGambar,
    PdfTextLayer,
    TesseractCli,
    baca_tsv_tesseract,
)
from apps.ocr.pipeline import EkstraktorLokal

TSV_CONTOH = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    "1\t1\t0\t0\t0\t0\t0\t0\t100\t100\t-1\t\n"
    "5\t1\t1\t1\t1\t1\t0\t0\t10\t10\t90\tNOMOR\n"
    "5\t1\t1\t1\t1\t2\t0\t0\t10\t10\t80\t:\n"
    "5\t1\t1\t1\t1\t3\t0\t0\t10\t10\t70\t1/IO/2024\n"
    "5\t1\t1\t1\t2\t1\t0\t0\t10\t10\t60\tberlaku\n"
    "5\t1\t2\t1\t1\t1\t0\t0\t10\t10\t100\tJakarta\n"
)


def selesai(stdout=b"", stderr=b"", kode=0):
    return subprocess.CompletedProcess(args=[], returncode=kode, stdout=stdout, stderr=stderr)


class EnginePalsu:
    nama = "palsu"

    def __init__(self, teks="TEKS OCR FIKTIF", confidence=88.0, tersedia=True):
        self.teks = teks
        self.confidence = confidence
        self.tersedia = tersedia
        self.gambar = []

    def periksa(self):
        if not self.tersedia:
            raise EngineTidakTersedia("engine palsu tidak tersedia")
        return "palsu 1.0"

    def baca_gambar(self, gambar):
        self.gambar.append(gambar)
        return HasilOcrGambar(self.teks, self.confidence)


class TesseractTidakTersediaTests(SimpleTestCase):
    def test_tidak_ada_di_path_memberi_pesan_setup(self):
        with mock.patch("apps.ocr.engines.shutil.which", return_value=None):
            with self.assertRaisesMessage(EngineTidakTersedia, PESAN_SETUP_TESSERACT):
                TesseractCli().periksa()

    def test_path_konfigurasi_salah(self):
        with mock.patch("apps.ocr.engines.shutil.which", return_value=None):
            with self.assertRaisesMessage(EngineTidakTersedia, "OCR_TESSERACT_CMD"):
                TesseractCli(perintah="/tidak/ada/tesseract").periksa()

    def test_data_bahasa_belum_terpasang(self):
        keluaran = [selesai(b"tesseract 5.3.4\n leptonica-1.82"), selesai(b"List of available languages (2):\neng\nosd\n")]
        with (
            mock.patch("apps.ocr.engines.shutil.which", return_value="/usr/bin/tesseract"),
            mock.patch("apps.ocr.engines.subprocess.run", side_effect=keluaran),
        ):
            with self.assertRaisesMessage(EngineTidakTersedia, "ind"):
                TesseractCli(bahasa="ind+eng").periksa()

    def test_tersedia_mengembalikan_label_versi_dan_bahasa(self):
        keluaran = [selesai(b"tesseract v5.3.4.20240101\n"), selesai(b"List of available languages (3):\neng\nind\nosd\n")]
        with (
            mock.patch("apps.ocr.engines.shutil.which", return_value="/usr/bin/tesseract"),
            mock.patch("apps.ocr.engines.subprocess.run", side_effect=keluaran),
        ):
            self.assertEqual(TesseractCli(bahasa="ind+eng").periksa(), "tesseract 5.3.4.20240101 (ind+eng)")


class TesseractBacaGambarTests(SimpleTestCase):
    def setUp(self):
        patch_which = mock.patch("apps.ocr.engines.shutil.which", return_value="/usr/bin/tesseract")
        patch_which.start()
        self.addCleanup(patch_which.stop)

    def test_memanggil_tesseract_lokal_dengan_file_temporary_yang_dihapus(self):
        dipanggil = {}

        def palsu(args, **kwargs):
            dipanggil["args"] = args
            dipanggil["kwargs"] = kwargs
            dipanggil["file_ada_saat_ocr"] = Path(args[1]).is_file()
            return selesai(TSV_CONTOH.encode())

        from PIL import Image

        with mock.patch("apps.ocr.engines.subprocess.run", side_effect=palsu):
            hasil = TesseractCli(bahasa="ind+eng", timeout_detik=7).baca_gambar(Image.new("RGB", (20, 10), "white"))

        args = dipanggil["args"]
        self.assertEqual(args[0], "/usr/bin/tesseract")
        self.assertEqual(args[2:], ["stdout", "-l", "ind+eng", "--psm", "3", "tsv"])
        self.assertEqual(dipanggil["kwargs"]["timeout"], 7)
        self.assertTrue(dipanggil["file_ada_saat_ocr"])
        self.assertFalse(Path(args[1]).exists())  # gambar sementara sudah dihapus
        self.assertEqual(hasil.teks, "NOMOR : 1/IO/2024\nberlaku\n\nJakarta")
        self.assertEqual(hasil.confidence, 80.0)

    def test_timeout_dan_kode_keluar_gagal(self):
        from PIL import Image

        img = Image.new("RGB", (20, 10), "white")
        with mock.patch("apps.ocr.engines.subprocess.run", side_effect=subprocess.TimeoutExpired("tesseract", 5)):
            with self.assertRaisesMessage(EkstraksiGagal, "batas waktu"):
                TesseractCli(timeout_detik=5).baca_gambar(img)
        with mock.patch("apps.ocr.engines.subprocess.run", return_value=selesai(stderr=b"isi rahasia", kode=1)):
            with self.assertRaises(EkstraksiGagal) as ctx:
                TesseractCli().baca_gambar(img)
        self.assertNotIn("isi rahasia", str(ctx.exception))

    def test_tsv_kosong_atau_tidak_dikenal(self):
        self.assertEqual(baca_tsv_tesseract(""), HasilOcrGambar("", None))
        self.assertEqual(baca_tsv_tesseract("bukan\ttsv\n1\t2"), HasilOcrGambar("", None))


class PipelineTests(SimpleTestCase):
    def setUp(self):
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def tulis(self, nama, isi):
        path = self.tmp / nama
        path.write_bytes(isi)
        return path

    def test_konstanta_sama_dengan_pilihan_model(self):
        self.assertEqual(pipeline.METODE_TEXT_LAYER_PDF, MetodeEkstraksi.TEXT_LAYER_PDF)
        self.assertEqual(pipeline.METODE_OCR_LOKAL, MetodeEkstraksi.OCR_LOKAL)
        # XLSX (Rekap SIP Dokter) dibaca menjadi baris rekap, tidak melalui pipeline ekstraksi teks.
        self.assertEqual({pipeline.TIPE_PDF, pipeline.TIPE_JPEG, pipeline.TIPE_PNG}, set(TipeFile.values) - {TipeFile.XLSX})

    def test_pdf_digital_memakai_text_layer_tanpa_ocr(self):
        engine = EnginePalsu()
        path = self.tulis("a.pdf", pdf_teks("NOMOR : 1/IO/2024", "berlaku sampai dengan 31 Desember 2030"))

        hasil = EkstraktorLokal(engine_ocr=engine, minimal_karakter=10).ekstrak(path, "PDF")

        self.assertEqual(hasil.metode, pipeline.METODE_TEXT_LAYER_PDF)
        self.assertIn("31 Desember 2030", hasil.teks)
        self.assertTrue(hasil.engine.startswith("pypdf "))
        self.assertIsNone(hasil.confidence)
        self.assertEqual(engine.gambar, [])  # OCR tidak dipanggil

    def test_pdf_tanpa_text_layer_fallback_ke_ocr_lokal(self):
        engine = EnginePalsu(teks="HASIL OCR FIKTIF", confidence=75.5)
        path = self.tulis("scan.pdf", pdf_tanpa_teks())

        hasil = EkstraktorLokal(engine_ocr=engine, dpi=40, minimal_karakter=10).ekstrak(path, "PDF")

        self.assertEqual(hasil.metode, pipeline.METODE_OCR_LOKAL)
        self.assertEqual(hasil.teks, "HASIL OCR FIKTIF")
        self.assertEqual(hasil.confidence, 75.5)
        self.assertEqual(hasil.jumlah_halaman, 1)
        self.assertEqual(len(engine.gambar), 1)  # halaman dirender lokal (pypdfium2) lalu di-OCR

    def test_paksa_ocr_melewati_text_layer(self):
        engine = EnginePalsu(teks="HASIL OCR FIKTIF")
        path = self.tulis("a.pdf", pdf_teks("Dokumen ini ditandatangani secara elektronik (catatan footer fiktif)"))

        hasil = EkstraktorLokal(engine_ocr=engine, dpi=40, minimal_karakter=10).ekstrak(path, "PDF", paksa_ocr=True)

        self.assertEqual((hasil.metode, hasil.teks), (pipeline.METODE_OCR_LOKAL, "HASIL OCR FIKTIF"))
        self.assertEqual(len(engine.gambar), 1)

    def test_pdf_scan_tanpa_engine_ocr_gagal_dengan_pesan_setup(self):
        path = self.tulis("scan.pdf", pdf_tanpa_teks())
        with self.assertRaisesMessage(EngineTidakTersedia, "tidak tersedia"):
            EkstraktorLokal(engine_ocr=EnginePalsu(tersedia=False)).ekstrak(path, "PDF")

    def test_gambar_jpg_png_memakai_ocr_lokal(self):
        for tipe, format_ in (("PNG", "PNG"), ("JPEG", "JPEG")):
            with self.subTest(tipe=tipe):
                engine = EnginePalsu()
                path = self.tulis(f"g.{format_.lower()}", gambar(format_))
                hasil = EkstraktorLokal(engine_ocr=engine).ekstrak(path, tipe)
                self.assertEqual((hasil.metode, hasil.teks, hasil.engine), (pipeline.METODE_OCR_LOKAL, "TEKS OCR FIKTIF", "palsu 1.0"))

    @override_settings(OCR_TESSERACT_CMD="", OCR_ENGINE="tesseract-cli")  # tidak ada di PATH DAN OCR_TESSERACT_CMD kosong
    def test_default_tanpa_tesseract_gagal_rapi(self):
        path = self.tulis("g.png", gambar("PNG"))
        with mock.patch("apps.ocr.engines.shutil.which", return_value=None):
            with self.assertRaisesMessage(EngineTidakTersedia, PESAN_SETUP_TESSERACT):
                EkstraktorLokal().ekstrak(path, "PNG")

    def test_pdf_rusak(self):
        path = self.tulis("rusak.pdf", b"%PDF-1.4\nbukan pdf sungguhan")
        with self.assertRaises(EkstraksiGagal):
            PdfTextLayer().ekstrak(path, 5)


def tesseract_tersedia():
    """Tesseract dianggap tersedia bila ada di PATH atau OCR_TESSERACT_CMD menunjuk executable yang valid."""
    return bool(shutil.which("tesseract")) or (
        bool(settings.OCR_TESSERACT_CMD) and Path(settings.OCR_TESSERACT_CMD).is_file()
    )


@tag("ocr_engine")
@skipUnless(tesseract_tersedia(), "Tesseract tidak terpasang (test integrasi OCR dilewati)")
class TesseractAsliTests(SimpleTestCase):
    """Integrasi dengan Tesseract lokal sungguhan (dijalankan di localhost bila sudah dipasang)."""

    def test_ocr_gambar_sintetis(self):
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (900, 160), "white")
        try:
            font = ImageFont.load_default(size=48)
        except TypeError:  # Pillow lama
            font = ImageFont.load_default()
        ImageDraw.Draw(img).text((20, 40), "NOMOR 12345 UJI", fill="black", font=font)
        buffer = io.BytesIO()
        img.save(buffer, format="PNG")

        engine = TesseractCli(perintah=settings.OCR_TESSERACT_CMD, bahasa="eng")
        engine.periksa()
        hasil = engine.baca_gambar(img)

        self.assertIn("12345", hasil.teks)
