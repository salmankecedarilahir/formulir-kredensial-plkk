"""Nilai kredensial keseluruhan (apps/scoring/kredensial.py): rumus formulir, pembagi 319, kategori A/B/C,
presisi (tanpa float biner), dan pembulatan tampilan. Fungsi murni: tanpa database."""

from decimal import Decimal
from fractions import Fraction

from django.test import SimpleTestCase

from apps.aspek_lainnya import katalog as katalog_lainnya
from apps.sarpras import katalog as katalog_sarpras
from apps.scoring import kredensial as aturan
from apps.sdm import katalog as katalog_sdm

A, B, C = aturan.KATEGORI_A, aturan.KATEGORI_B, aturan.KATEGORI_C


def hitung(a, b, c, **kwargs):
    return aturan.hitung_nilai_kredensial(a=a, b=b, c=c, **kwargs)


def kombinasi_untuk_total(total):
    """(a, b, c) sah dengan a*4 + b*3 + c*2 == total (untuk menguji batas total integer)."""
    for a in range(aturan.NILAI_MAKS_A + 1):
        for c in range(aturan.NILAI_MAKS_C + 1):
            sisa = total - a * 4 - c * 2
            if sisa >= 0 and sisa % 3 == 0 and sisa // 3 <= aturan.NILAI_MAKS_B:
                return a, sisa // 3, c
    raise AssertionError(f"tidak ada kombinasi untuk total {total}")


class KonstantaFormulirTests(SimpleTestCase):
    def test_bobot_sesuai_formulir(self):
        self.assertEqual((aturan.BOBOT_SDM, aturan.BOBOT_SARPRAS, aturan.BOBOT_LAINNYA), (4, 3, 2))

    def test_maksimum_a_33_sama_dengan_katalog_sdm(self):
        # 1 butir jumlah dokter umum (maks. 2) + 17 spesialisasi resmi (maks. 1) + 14 pilihan manual (maks. 1)
        self.assertEqual(aturan.NILAI_MAKS_A, 33)
        self.assertEqual(2 + len(katalog_sdm.SPESIALISASI_RESMI) + len(katalog_sdm.ITEM_MANUAL), aturan.NILAI_MAKS_A)

    def test_maksimum_b_57_sama_dengan_katalog_sarpras(self):
        self.assertEqual(aturan.NILAI_MAKS_B, 57)
        self.assertEqual(katalog_sarpras.NILAI_MAKS, aturan.NILAI_MAKS_B)

    def test_maksimum_c_8_sama_dengan_katalog_aspek_lainnya(self):
        self.assertEqual(aturan.NILAI_MAKS_C, 8)
        self.assertEqual(katalog_lainnya.NILAI_MAKS, aturan.NILAI_MAKS_C)

    def test_maksimum_berbobot_132_171_16_total_319(self):
        hasil = hitung(None, None, None, alasan_belum_siap=["uji"])
        self.assertEqual([k.nilai_berbobot_maks for k in hasil.komponen], [132, 171, 16])
        self.assertEqual(sum(k.nilai_berbobot_maks for k in hasil.komponen), 319)
        self.assertEqual(aturan.NILAI_MAKSIMUM, 319)

    def test_kriteria_sesuai_formulir(self):
        self.assertEqual(aturan.KRITERIA, (("A", "> 75%"), ("B", "50% - 75%"), ("C", "< 50%")))


class RumusTests(SimpleTestCase):
    def test_nilai_berbobot_a_kali_4_b_kali_3_c_kali_2(self):
        hasil = hitung(25, 40, 6)
        self.assertTrue(hasil.is_final)
        self.assertEqual((hasil.a, hasil.b, hasil.c), (25, 40, 6))
        self.assertEqual(hasil.weighted_a, 100)
        self.assertEqual(hasil.weighted_b, 120)
        self.assertEqual(hasil.weighted_c, 12)
        self.assertEqual(hasil.total, 100 + 120 + 12)

    def test_pembagi_tetap_319_tidak_bergantung_data(self):
        for a, b, c in ((0, 0, 0), (1, 2, 2), (33, 57, 8), (10, 0, 8)):
            hasil = hitung(a, b, c)
            self.assertEqual(hasil.maksimum, 319)
            self.assertEqual(hasil.persentase_exact, Fraction(hasil.total * 100, 319))

    def test_persentase_eksak(self):
        hasil = hitung(25, 40, 6)  # total 232
        self.assertEqual(hasil.persentase_exact, Fraction(23200, 319))
        self.assertIsInstance(hasil.persentase_exact, Fraction)
        self.assertEqual(hasil.persentase_tampil, Decimal("72.73"))
        self.assertEqual(hasil.kategori, B)

    def test_maksimum_319_100_persen_a(self):
        hasil = hitung(33, 57, 8)
        self.assertEqual((hasil.weighted_a, hasil.weighted_b, hasil.weighted_c), (132, 171, 16))
        self.assertEqual(hasil.total, 319)
        self.assertEqual(hasil.persentase_exact, 100)
        self.assertEqual(hasil.persentase_tampil, Decimal("100.00"))
        self.assertEqual(hasil.kategori, A)

    def test_total_0_hipotetis_lengkap_0_persen_c(self):
        # Hanya bila ketiga nilai FINAL bernilai 0 (bukan karena data kosong).
        hasil = hitung(0, 0, 0)
        self.assertTrue(hasil.is_final)
        self.assertEqual((hasil.total, hasil.persentase_exact, hasil.kategori), (0, 0, C))

    def test_contoh_245_dari_319(self):
        hasil = hitung(*kombinasi_untuk_total(245))
        self.assertEqual(hasil.total, 245)
        self.assertEqual(hasil.persentase_tampil, Decimal("76.80"))
        self.assertEqual(hasil.kategori, A)

    def test_legalitas_tidak_ada_di_pembilang_maupun_pembagi(self):
        # Fungsi hanya menerima a, b, c: tidak ada parameter legalitas, dan total = a*4 + b*3 + c*2 persis.
        with self.assertRaises(TypeError):
            aturan.hitung_nilai_kredensial(a=1, b=1, c=1, legalitas=8)
        hasil = hitung(1, 1, 1)
        self.assertEqual(hasil.total, 4 + 3 + 2)
        self.assertEqual(hasil.persentase_exact, Fraction(900, 319))
        self.assertEqual([k.kode for k in hasil.komponen], ["a", "b", "c"])


class BatasTotalIntegerTests(SimpleTestCase):
    """Total akhir adalah integer 0-319: batas praktis yang benar-benar dapat terjadi."""

    KASUS = (
        (0, C),
        (159, C),  # 49.84% < 50
        (160, B),  # 50.16%
        (239, B),  # 74.92% < 75
        (240, A),  # 75.24% > 75
        (319, A),  # 100%
    )

    def test_kategori_per_total(self):
        for total, kategori in self.KASUS:
            with self.subTest(total=total):
                hasil = hitung(*kombinasi_untuk_total(total))
                self.assertEqual(hasil.total, total)
                self.assertEqual(hasil.kategori, kategori)
                self.assertEqual(aturan.kategori_kredensial(aturan.persentase_kredensial(total)), kategori)

    def test_nilai_persentase_batas(self):
        self.assertLess(aturan.persentase_kredensial(159), 50)
        self.assertGreater(aturan.persentase_kredensial(160), 50)
        self.assertLess(aturan.persentase_kredensial(239), 75)
        self.assertGreater(aturan.persentase_kredensial(240), 75)
        self.assertEqual(aturan.bulatkan_persentase(aturan.persentase_kredensial(239)), Decimal("74.92"))
        self.assertEqual(aturan.bulatkan_persentase(aturan.persentase_kredensial(159)), Decimal("49.84"))

    def test_semua_total_konsisten_dengan_perbandingan_integer(self):
        # Pembanding independen tanpa pecahan: p > 75 <=> total*100 > 75*319, dst.
        for total in range(0, 320):
            harapan = A if total * 100 > 75 * 319 else (B if total * 100 >= 50 * 319 else C)
            self.assertEqual(aturan.kategori_kredensial(aturan.persentase_kredensial(total)), harapan, total)


class KategoriHelperTests(SimpleTestCase):
    def test_tepat_50_adalah_b(self):
        self.assertEqual(aturan.kategori_kredensial(Decimal("50")), B)
        self.assertEqual(aturan.kategori_kredensial(50), B)
        self.assertEqual(aturan.kategori_kredensial(Fraction(50)), B)

    def test_tepat_75_adalah_b(self):
        self.assertEqual(aturan.kategori_kredensial(Decimal("75")), B)
        self.assertEqual(aturan.kategori_kredensial(Decimal("75.000")), B)
        self.assertEqual(aturan.kategori_kredensial(75), B)

    def test_sedikit_di_atas_75_adalah_a(self):
        self.assertEqual(aturan.kategori_kredensial(Decimal("75.0000000000000000000001")), A)
        self.assertEqual(aturan.kategori_kredensial(Fraction(75) + Fraction(1, 10**30)), A)
        self.assertEqual(aturan.kategori_kredensial(Decimal("100")), A)

    def test_sedikit_di_bawah_50_adalah_c(self):
        self.assertEqual(aturan.kategori_kredensial(Decimal("49.9999999999999999999999")), C)
        self.assertEqual(aturan.kategori_kredensial(Fraction(50) - Fraction(1, 10**30)), C)
        self.assertEqual(aturan.kategori_kredensial(0), C)

    def test_di_antara_50_dan_75_adalah_b(self):
        for p in ("50.0000000001", "62.5", "74.9999999999"):
            self.assertEqual(aturan.kategori_kredensial(Decimal(p)), B, p)

    def test_float_ditolak(self):
        for nilai in (75.0, 50.0, 0.1, True):
            with self.assertRaises(TypeError):
                aturan.kategori_kredensial(nilai)
        with self.assertRaises(ValueError):
            aturan.kategori_kredensial(Decimal("NaN"))


class PembulatanTampilanTests(SimpleTestCase):
    def test_tampilan_dua_desimal_half_up(self):
        self.assertEqual(aturan.bulatkan_persentase(Decimal("76.804")), Decimal("76.80"))
        self.assertEqual(aturan.bulatkan_persentase(Decimal("76.805")), Decimal("76.81"))

    def test_tampilan_dibulatkan_tidak_mengubah_kategori(self):
        # Tampilan sama-sama 75.00, tetapi kategori dari nilai eksak berbeda.
        bawah, atas = Decimal("74.996"), Decimal("75.004")
        self.assertEqual(aturan.bulatkan_persentase(bawah), Decimal("75.00"))
        self.assertEqual(aturan.bulatkan_persentase(atas), Decimal("75.00"))
        self.assertEqual(aturan.kategori_kredensial(bawah), B)
        self.assertEqual(aturan.kategori_kredensial(atas), A)
        # 49.996 tampil 50.00 tetapi tetap C.
        self.assertEqual(aturan.bulatkan_persentase(Decimal("49.996")), Decimal("50.00"))
        self.assertEqual(aturan.kategori_kredensial(Decimal("49.996")), C)

    def test_hasil_memakai_nilai_eksak_bukan_tampilan(self):
        hasil = hitung(*kombinasi_untuk_total(239))
        self.assertEqual(hasil.persentase_tampil, Decimal("74.92"))
        self.assertNotEqual(Fraction(hasil.persentase_tampil), hasil.persentase_exact)  # tampilan != eksak
        self.assertEqual(hasil.kategori, aturan.kategori_kredensial(hasil.persentase_exact))


class BelumSiapTests(SimpleTestCase):
    def test_nilai_none_tidak_dianggap_0(self):
        for a, b, c in ((None, 57, 8), (33, None, 8), (33, 57, None), (None, None, None)):
            with self.subTest(a=a, b=b, c=c):
                hasil = hitung(a, b, c)
                self.assertFalse(hasil.is_final)
                self.assertIsNone(hasil.total)
                self.assertIsNone(hasil.persentase_exact)
                self.assertIsNone(hasil.persentase_tampil)
                self.assertIsNone(hasil.kategori)
                self.assertTrue(hasil.alasan_belum_siap)

    def test_alasan_prasyarat_menahan_hasil_walau_abc_ada(self):
        hasil = hitung(33, 57, 8, alasan_belum_siap=["Legalitas belum lengkap."])
        self.assertFalse(hasil.is_final)
        self.assertEqual((hasil.total, hasil.kategori), (None, None))
        self.assertEqual(hasil.alasan_belum_siap, ("Legalitas belum lengkap.",))
        # Nilai berbobot per aspek tetap informatif (deterministik), bukan hasil akhir.
        self.assertEqual(hasil.weighted_a, 132)

    def test_nilai_di_luar_rentang_atau_bukan_integer_ditolak(self):
        for kwargs in ({"a": 34, "b": 0, "c": 0}, {"a": 0, "b": 58, "c": 0}, {"a": 0, "b": 0, "c": 9}, {"a": -1, "b": 0, "c": 0}):
            with self.assertRaises(ValueError):
                aturan.hitung_nilai_kredensial(**kwargs)
        for kwargs in ({"a": 1.0, "b": 0, "c": 0}, {"a": "33", "b": 0, "c": 0}, {"a": True, "b": 0, "c": 0}):
            with self.assertRaises(TypeError):
                aturan.hitung_nilai_kredensial(**kwargs)
        with self.assertRaises(ValueError):
            aturan.persentase_kredensial(320)
