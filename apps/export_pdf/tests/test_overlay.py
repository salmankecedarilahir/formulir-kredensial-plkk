"""Rendering overlay (apps/export_pdf/overlay.py): teks panjang, karakter, isian tidak lengkap, dan sifat PDF hasil
(4 halaman A4, template tetap utuh, area tanda tangan kosong, tanda hanya pada pilihan terpilih). Data sintetis;
tanpa database. PDF hasil hanya di memori.
"""

import io
from unittest import skipUnless

from django.test import SimpleTestCase

from apps.export_pdf import mapping, overlay

from .base import TEMPLATE, TEMPLATE_ADA, render_area, sha256_bytes, teks_area, teks_halaman


def isian_contoh(**ubah):
    """Isian lengkap sintetis: pilihan pertama setiap butir, nilai 1, teks fiktif."""
    isian = {}
    for kunci, item in mapping.MAPPING.items():
        if isinstance(item, mapping.Pilihan):
            nilai = {"pilihan": next(iter(item.opsi))}
            if item.nilai is not None:
                nilai["nilai"] = 1
            isian[kunci] = nilai
        else:
            isian[kunci] = "Isian Fiktif"
    isian.update(ubah)
    return isian


class TeksTests(SimpleTestCase):
    def test_teks_pendek_tidak_diubah(self):
        ukuran, teks, terpotong = overlay.muat_satu_baris("RS Alfa", "Helvetica", 8.5, 6.0, 200)
        self.assertEqual((ukuran, teks, terpotong), (8.5, "RS Alfa", False))

    def test_teks_panjang_diperkecil_dulu(self):
        teks = "RUMAH SAKIT UMUM FIKTIF " * 4
        lebar = overlay.lebar_teks(teks.strip(), "Helvetica", 7.0)
        ukuran, hasil, terpotong = overlay.muat_satu_baris(teks.strip(), "Helvetica", 8.5, 6.0, lebar)
        self.assertFalse(terpotong)
        self.assertLess(ukuran, 8.5)
        self.assertGreaterEqual(ukuran, 6.0)
        self.assertLessEqual(overlay.lebar_teks(hasil, "Helvetica", ukuran), lebar)

    def test_teks_terlalu_panjang_dipotong_tidak_keluar_kotak(self):
        teks = "x" * 500
        ukuran, hasil, terpotong = overlay.muat_satu_baris(teks, "Helvetica", 8.5, 6.0, 100)
        self.assertTrue(terpotong)
        self.assertEqual(ukuran, 6.0)
        self.assertTrue(hasil.endswith(overlay.ELIPSIS))
        self.assertLessEqual(overlay.lebar_teks(hasil, "Helvetica", ukuran), 100)

    def test_multibaris_dibungkus(self):
        teks = "Jl. Contoh Fiktif No. 1 RT 01/RW 02 Kelurahan Sintetis Kecamatan Uji Kota Contoh"
        ukuran, baris, terpotong = overlay.muat_multibaris(teks, "Helvetica", 8.5, 6.0, 200, 2)
        self.assertFalse(terpotong)
        self.assertEqual(len(baris), 2)
        self.assertEqual(" ".join(baris), teks)
        for b in baris:
            self.assertLessEqual(overlay.lebar_teks(b, "Helvetica", ukuran), 200)

    def test_multibaris_menghormati_baris_baru(self):
        ukuran, baris, terpotong = overlay.muat_multibaris("Jl. Fiktif 1\nJakarta", "Helvetica", 8.5, 6.0, 280, 2)
        self.assertEqual((baris, terpotong, ukuran), (["Jl. Fiktif 1", "Jakarta"], False, 8.5))

    def test_multibaris_terlalu_panjang_dipotong(self):
        ukuran, baris, terpotong = overlay.muat_multibaris("kata " * 300, "Helvetica", 8.5, 6.0, 280, 2)
        self.assertTrue(terpotong)
        self.assertEqual(len(baris), 2)
        self.assertTrue(baris[-1].endswith(overlay.ELIPSIS))
        for b in baris:
            self.assertLessEqual(overlay.lebar_teks(b, "Helvetica", ukuran), 280)

    def test_kata_tanpa_spasi_dipecah(self):
        ukuran, baris, _ = overlay.muat_multibaris("A" * 200, "Helvetica", 8.5, 6.0, 100, 10)
        self.assertGreater(len(baris), 1)
        self.assertTrue(all(overlay.lebar_teks(b, "Helvetica", ukuran) <= 100 for b in baris))

    def test_bahasa_indonesia_angka_dan_simbol_dipertahankan(self):
        teks, diganti = overlay.bersihkan_teks("dr. Andi Fiktif, Sp.PD-KGEH · Jl. Café No. 5/7 (021) 555-0100 @ 79,94% & é")
        self.assertFalse(diganti)
        self.assertIn("Café", teks)
        self.assertIn("79,94%", teks)

    def test_karakter_di_luar_font_diganti_dan_dilaporkan(self):
        teks, diganti = overlay.bersihkan_teks("RS 東京 ✓ Fiktif\x00")
        self.assertTrue(diganti)
        self.assertEqual(teks, "RS ?? ? Fiktif")

    def test_spasi_dan_baris_baru_satu_baris(self):
        self.assertEqual(overlay.bersihkan_teks("  a\tb\r\nc  ")[0], "a b c")


@skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
class PDFHasilTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.template = TEMPLATE.read_bytes()
        cls.hasil = overlay.buat_pdf(cls.template, isian_contoh(**{"identitas.nama": "RS Alfa Fiktif", "nilai.a": "17"}),
                                     footer="Kode Faskes {K001} Halaman {halaman}/{jumlah}")  # fmt: skip

    def test_isian_tidak_lengkap_ditolak(self):
        isian = isian_contoh()
        del isian["sarpras.genset"]
        with self.assertRaisesMessage(overlay.GenerasiPDFGagal, "sarpras.genset"):
            overlay.buat_pdf(self.template, isian)

    def test_kunci_tidak_dikenal_ditolak(self):
        with self.assertRaises(overlay.GenerasiPDFGagal):
            overlay.buat_pdf(self.template, isian_contoh(**{"tanda_tangan.kepala": "palsu"}))

    def test_pilihan_tidak_valid_atau_nilai_hilang_ditolak(self):
        with self.assertRaises(overlay.GenerasiPDFGagal):
            overlay.buat_pdf(self.template, isian_contoh(**{"legalitas.npwp": {"pilihan": "MUNGKIN"}}))
        with self.assertRaises(overlay.GenerasiPDFGagal):
            overlay.buat_pdf(self.template, isian_contoh(**{"sarpras.genset": {"pilihan": "YA"}}))

    def test_template_rusak_ditolak(self):
        with self.assertRaises(overlay.GenerasiPDFGagal):
            overlay.buat_pdf(b"%PDF-1.4 rusak", isian_contoh())

    def test_pdf_valid_4_halaman_a4(self):
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(self.hasil.data), strict=False)
        template = PdfReader(io.BytesIO(self.template), strict=False)
        self.assertEqual(len(reader.pages), len(template.pages))
        self.assertEqual(len(reader.pages), 4)
        for halaman, asli in zip(reader.pages, template.pages):
            self.assertEqual(halaman.mediabox, asli.mediabox)
            self.assertEqual((float(halaman.mediabox.width), float(halaman.mediabox.height)), (595.0, 842.0))
        self.assertEqual(self.hasil.jumlah_halaman, 4)

    def test_pdf_dapat_dibuka_pdfium(self):
        import pypdfium2 as pdfium

        dokumen = pdfium.PdfDocument(self.hasil.data)
        self.assertEqual(len(dokumen), 4)
        dokumen.close()

    def test_teks_overlay_ada_di_posisi_mapping(self):
        nama = mapping.MAPPING["identitas.nama"]
        self.assertEqual(teks_area(self.hasil.data, 1, nama.kotak).strip(), "RS Alfa Fiktif")
        nilai_a = mapping.MAPPING["nilai.a"]
        self.assertEqual(teks_area(self.hasil.data, nilai_a.halaman, nilai_a.kotak).strip(), "17")

    def test_isi_template_tetap_ada(self):
        for halaman, potongan in (
            (1, "Formulir Kredensial PLKK Rumah Sakit"),
            (1, "A. ASPEK LEGALITAS"),
            (2, "Nilai Aspek (a)"),
            (3, "Ada untuk kendaraan roda dua dan empat"),
            (4, "Nilai Kredensial = (Total Nilai Akhir/319) * 100%"),
            (4, "(Nama Kepala Kantor Cabang)"),
        ):
            with self.subTest(potongan=potongan):
                self.assertIn(potongan, teks_halaman(self.hasil.data, halaman))
        # Semua teks template tetap ada pada halaman hasil (overlay hanya menambah).
        for halaman in range(1, 5):
            asli = teks_halaman(self.template, halaman).split()
            hasil = teks_halaman(self.hasil.data, halaman).split()
            for kata in set(asli):
                self.assertGreaterEqual(hasil.count(kata), asli.count(kata), f"halaman {halaman}: {kata!r} hilang")

    def test_area_tanda_tangan_tetap_kosong(self):
        for area in mapping.AREA_TANDA_TANGAN:
            self.assertEqual(teks_area(self.hasil.data, area.halaman, area.kotak), teks_area(self.template, area.halaman, area.kotak))
            self.assertEqual(
                render_area(self.hasil.data, area.halaman, area.kotak),
                render_area(self.template, area.halaman, area.kotak),
                "area tanda tangan berubah (ada yang digambar)",
            )

    def test_tanda_hanya_pada_pilihan_terpilih(self):
        isian = isian_contoh(**{"legalitas.npwp": {"pilihan": "TIDAK"}, "akhir.kategori": {"pilihan": "B"}})
        data = overlay.buat_pdf(self.template, isian).data
        for kunci, terpilih in (("legalitas.npwp", "TIDAK"), ("akhir.kategori", "B"), ("sarpras.tempat_parkir", "TIDAK_ADA")):
            for kode, tanda in mapping.MAPPING[kunci].opsi.items():
                with self.subTest(kunci=kunci, kode=kode):
                    sama = render_area(data, tanda.halaman, tanda.kotak) == render_area(self.template, tanda.halaman, tanda.kotak)
                    self.assertEqual(sama, kode != terpilih)

    def test_footer_aman_untuk_kurung_kurawal(self):
        footer = mapping.FOOTER[3]
        self.assertIn("Kode Faskes {K001} Halaman 4/4", teks_area(self.hasil.data, 4, footer.kotak))

    def test_template_bytes_tidak_berubah(self):
        sebelum = sha256_bytes(self.template)
        overlay.buat_pdf(self.template, isian_contoh())
        self.assertEqual(sha256_bytes(self.template), sebelum)

    def test_peringatan_bila_teks_dipotong(self):
        hasil = overlay.buat_pdf(self.template, isian_contoh(**{"identitas.alamat": "kata " * 300, "identitas.npwp": "9" * 400}))
        self.assertEqual(len(hasil.peringatan), 2)
        self.assertIn("Alamat", hasil.peringatan[0])
        self.assertIn("NPWP", hasil.peringatan[1])
        self.assertEqual(hasil.jumlah_halaman, 4)
