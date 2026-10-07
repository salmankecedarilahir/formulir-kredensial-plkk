"""Integrasi Tesseract asli untuk daftar dokter (otomatis dilewati bila Tesseract tidak terpasang).

Gambar dibuat saat test berjalan dan hanya berisi nama FIKTIF; tidak ada file yang disimpan.
"""

from unittest import skipUnless

from django.conf import settings
from django.test import SimpleTestCase, tag

from apps.ocr.engines import TesseractCli
from apps.ocr.parser_daftar_dokter import parse_daftar_dokter
from apps.ocr.tests.test_engines import tesseract_tersedia


@tag("ocr_engine")
@skipUnless(tesseract_tersedia(), "Tesseract tidak terpasang (test integrasi OCR dilewati)")
class TesseractDaftarDokterTests(SimpleTestCase):
    def test_ocr_gambar_daftar_dokter_sintetis(self):
        from PIL import Image, ImageDraw, ImageFont

        baris = ["DAFTAR DOKTER AKTIF FIKTIF", "1 dr. Andi Fiktif", "2 dr. Budi Contoh, Sp.PD"]
        img = Image.new("RGB", (1400, 90 * len(baris) + 40), "white")
        try:
            font = ImageFont.load_default(size=48)
        except TypeError:  # Pillow lama
            font = ImageFont.load_default()
        gambar = ImageDraw.Draw(img)
        for i, teks in enumerate(baris):
            gambar.text((30, 30 + 90 * i), teks, fill="black", font=font)

        engine = TesseractCli(perintah=settings.OCR_TESSERACT_CMD, bahasa="eng")
        engine.periksa()
        hasil = parse_daftar_dokter(engine.baca_gambar(img).teks)

        nama = " ".join(d["nama"] for d in hasil["dokter"])
        self.assertIn("Andi", nama)
        self.assertIn("Budi", nama)
