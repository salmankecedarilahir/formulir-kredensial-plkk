"""Pra-proses gambar sebelum OCR: garis tabel dihapus, teks tidak disentuh, kemiringan kecil diluruskan."""

from django.test import SimpleTestCase, override_settings
from PIL import Image, ImageChops, ImageDraw, ImageFont

from apps.ocr.engines import HasilOcrGambar
from apps.ocr.pipeline import EkstraktorLokal
from apps.ocr.praproses import hapus_garis_tabel, luruskan, perkiraan_dpi, rapikan_untuk_ocr

DPI = 300
BLOK = int(0.2 * DPI)  # 60 px: panjang blok deteksi garis


def kanvas(ukuran=(1200, 900)):
    return Image.new("L", ukuran, 255)


def tinta(gambar):
    """Jumlah piksel gelap."""
    return sum(gambar.point(lambda v: 1 if v < 128 else 0).getdata())


def font(ukuran=48):
    try:
        return ImageFont.load_default(size=ukuran)
    except TypeError:  # Pillow lama
        return ImageFont.load_default()


def tabel(gambar, kiri=100, atas=100, kolom=(0, 300, 700, 1000), baris=5, tinggi_baris=120, tebal=4):
    gambar_ = ImageDraw.Draw(gambar)
    lebar = kolom[-1]
    for r in range(baris + 1):
        y = atas + r * tinggi_baris
        gambar_.rectangle((kiri, y, kiri + lebar, y + tebal - 1), fill=0)
    for x in kolom:
        gambar_.rectangle((kiri + x, atas, kiri + x + tebal - 1, atas + baris * tinggi_baris), fill=0)
    return gambar


class HapusGarisTabelTests(SimpleTestCase):
    def test_garis_tabel_terhapus(self):
        gambar = tabel(kanvas())
        self.assertGreater(tinta(gambar), 20000)
        self.assertLess(tinta(hapus_garis_tabel(gambar, DPI)), 50)

    def test_teks_tidak_disentuh_termasuk_judul_tebal(self):
        gambar = kanvas()
        draw = ImageDraw.Draw(gambar)
        draw.text((80, 80), "DAFTAR HADIR TTD", fill=0, font=font(96), stroke_width=3, stroke_fill=0)
        draw.text((80, 300), "Andi Contoh 1/IO/2026 lllIII", fill=0, font=font(48))
        self.assertIsNone(ImageChops.difference(gambar, hapus_garis_tabel(gambar, DPI)).getbbox())

    def test_isi_sel_tetap_ada_setelah_garis_dihapus(self):
        gambar = tabel(kanvas())
        ImageDraw.Draw(gambar).text((130, 130), "Rina Fiktif", fill=0, font=font(48))
        teks_saja = kanvas()
        ImageDraw.Draw(teks_saja).text((130, 130), "Rina Fiktif", fill=0, font=font(48))
        hasil = hapus_garis_tabel(gambar, DPI)
        self.assertAlmostEqual(tinta(hasil), tinta(teks_saja), delta=tinta(teks_saja) * 0.1)

    def test_garis_pendek_kurang_dari_empat_blok_dibiarkan(self):
        for panjang in (1.3, 2.5, 3.5):  # mis. garis isian pendek
            with self.subTest(panjang=panjang):
                gambar = kanvas()
                ImageDraw.Draw(gambar).rectangle((120, 400, 120 + int(BLOK * panjang), 404), fill=0)
                self.assertIsNone(ImageChops.difference(gambar, hapus_garis_tabel(gambar, DPI)).getbbox())

    def test_baris_nomor_sip_tebal_tidak_terpotong(self):
        # Kaki huruf/angka tebal yang rapat ("S/2025") dulu terbaca sebagai garis dan diputihkan, sehingga Tesseract
        # melewatkan seluruh baris "Nomor SIP" pada SIP hasil scan.
        for ukuran, tebal in ((40, 2), (44, 2), (50, 2), (58, 2), (64, 2), (70, 1)):
            with self.subTest(ukuran=ukuran, tebal=tebal):
                gambar = kanvas((2400, 300))
                ImageDraw.Draw(gambar).text((60, 100), "Nomor SIP : 446/0107/SIP-RS/DINKES/2025", fill=0,
                                            font=font(ukuran), stroke_width=tebal, stroke_fill=0)
                self.assertIsNone(ImageChops.difference(gambar, hapus_garis_tabel(gambar, DPI)).getbbox())

    def test_gambar_kecil_tidak_diubah(self):
        gambar = kanvas((40, 20))
        self.assertIs(hapus_garis_tabel(gambar, DPI), gambar)


class LuruskanTests(SimpleTestCase):
    def test_tabel_miring_diluruskan(self):
        gambar = tabel(kanvas((1400, 1200)), kiri=150, atas=200, baris=7)
        for miring in (2.5, -3.0):
            with self.subTest(miring=miring):
                putar = gambar.rotate(miring, expand=True, fillcolor=255, resample=Image.BICUBIC)
                _, sudut = luruskan(putar)
                self.assertAlmostEqual(sudut, -miring, delta=0.5)

    def test_dokumen_lurus_tidak_diputar(self):
        gambar = tabel(kanvas((1400, 1200)), kiri=150, atas=200, baris=7)
        hasil, sudut = luruskan(gambar)
        self.assertEqual(sudut, 0.0)
        self.assertIs(hasil, gambar)

    def test_halaman_kosong_tidak_diputar(self):
        self.assertEqual(luruskan(kanvas())[1], 0.0)

    def test_perkiraan_dpi_dari_ukuran_a4(self):
        self.assertEqual(perkiraan_dpi(Image.new("L", (1240, 1754))), 150)
        self.assertEqual(perkiraan_dpi(Image.new("L", (40, 20))), 100)  # dibatasi bawah
        self.assertEqual(perkiraan_dpi(Image.new("L", (9000, 12000))), 600)  # dibatasi atas

    def test_rapikan_menghasilkan_abu_abu(self):
        self.assertEqual(rapikan_untuk_ocr(Image.new("RGB", (300, 200), "white")).mode, "L")


class EnginePencatat:
    def __init__(self):
        self.gambar = []

    def periksa(self):
        return "pencatat 1.0"

    def baca_gambar(self, gambar):
        self.gambar.append(gambar)
        return HasilOcrGambar("teks", 90.0)


class PipelinePraprosesTests(SimpleTestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "tabel.png"
        # Seukuran A4 150 DPI (tanpa metadata DPI: diperkirakan dari ukuran), garis 3 px seperti hasil scan.
        tabel(kanvas((1240, 1754)), tebal=3).convert("RGB").save(self.path)

    def test_aktif_garis_tabel_tidak_sampai_ke_engine(self):
        engine = EnginePencatat()
        EkstraktorLokal(engine_ocr=engine).ekstrak(self.path, "PNG")
        self.assertLess(tinta(engine.gambar[0]), 50)

    @override_settings(OCR_PRAPROSES=False)
    def test_dimatikan_gambar_dikirim_apa_adanya(self):
        engine = EnginePencatat()
        EkstraktorLokal(engine_ocr=engine).ekstrak(self.path, "PNG")
        self.assertEqual(engine.gambar[0].mode, "RGB")
        self.assertGreater(tinta(engine.gambar[0].convert("L")), 20000)
