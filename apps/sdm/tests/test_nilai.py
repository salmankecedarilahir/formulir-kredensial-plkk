"""Aturan nilai Aspek SDM (apps/scoring/sdm.py): fungsi murni, tanpa database."""

from django.test import SimpleTestCase

from apps.scoring import sdm as aturan
from apps.sdm import katalog

TOTAL_MAKS = 2 + 17 + 6 + 3 + 5


def manual(nilai="YA", **ubah):
    data = {nama: nilai for nama in katalog.ITEM_MANUAL}
    data.update(ubah)
    return [(nama, nama, data[nama], "Ya") for nama in katalog.ITEM_MANUAL]


def hitung(jumlah_umum, per_spesialisasi=None, jawaban=None):
    per = {kode: 0 for kode in katalog.KODE_SPESIALISASI_RESMI} if per_spesialisasi is None else per_spesialisasi
    return aturan.hitung_nilai_aspek_sdm(
        jumlah_dokter_umum=jumlah_umum,
        jumlah_per_spesialisasi=per,
        spesialisasi_resmi=katalog.SPESIALISASI_RESMI,
        jawaban_manual=jawaban or manual(),
    )


class NilaiDokterUmumTests(SimpleTestCase):
    def test_1_sampai_5_bernilai_1(self):
        for jumlah in range(1, 6):
            with self.subTest(jumlah=jumlah):
                self.assertEqual(aturan.nilai_jumlah_dokter_umum(jumlah)[:2], (1, aturan.STATUS_FINAL))

    def test_lebih_dari_6_bernilai_2(self):
        for jumlah in (7, 8, 27, 100):
            with self.subTest(jumlah=jumlah):
                self.assertEqual(aturan.nilai_jumlah_dokter_umum(jumlah)[:2], (2, aturan.STATUS_FINAL))

    def test_0_perlu_konfirmasi_tanpa_nilai(self):
        nilai, status, keterangan = aturan.nilai_jumlah_dokter_umum(0)
        self.assertIsNone(nilai)  # bukan 1 dan bukan 2
        self.assertEqual(status, aturan.STATUS_PERLU_KONFIRMASI)
        self.assertEqual(keterangan, "Perlu konfirmasi aturan jumlah dokter umum 0 (belum ada aturan penilaian)")

    def test_0_belum_ada_aturan_dan_none_belum_lengkap(self):
        self.assertEqual(aturan.nilai_jumlah_dokter_umum(0)[:2], (None, aturan.STATUS_PERLU_KONFIRMASI))
        self.assertEqual(aturan.nilai_jumlah_dokter_umum(None)[:2], (None, aturan.STATUS_BELUM_LENGKAP))


class NilaiAspekSDMTests(SimpleTestCase):
    def test_subtotal_a_semua_ada(self):
        per = {kode: 2 for kode in katalog.KODE_SPESIALISASI_RESMI}
        hasil = hitung(8, per)
        self.assertTrue(hasil.final)
        self.assertEqual(hasil.nilai_aspek, TOTAL_MAKS)  # 33

    def test_subtotal_a_campuran(self):
        per = {kode: 0 for kode in katalog.KODE_SPESIALISASI_RESMI}
        per.update(PENYAKIT_DALAM=3, MATA=1)
        jawaban = manual("TIDAK", apoteker="YA", perawat="YA", tenaga_keamanan="YA", sertifikasi_acls="YA")
        hasil = hitung(3, per, jawaban)
        self.assertTrue(hasil.final)
        self.assertEqual(hasil.nilai_aspek, 1 + 2 + 2 + 1 + 1)  # dokter umum 1-5, PD+Mata, apoteker+perawat, keamanan, ACLS

    def test_spesialisasi_di_luar_17_tidak_ikut_nilai(self):
        per = {kode: 0 for kode in katalog.KODE_SPESIALISASI_RESMI}
        per["LAINNYA"] = 5  # diabaikan: hanya 17 kategori resmi yang dibaca
        hasil = hitung(2, per, manual("TIDAK"))
        self.assertEqual(hasil.nilai_aspek, 1)
        self.assertEqual(len([b for b in hasil.butir if b.kode.startswith("spesialis_")]), 17)

    def test_dokter_umum_6_atau_lebih_bernilai_2_dan_final(self):
        for jumlah in (6, 7, 100):
            self.assertEqual(aturan.nilai_jumlah_dokter_umum(jumlah)[:2], (2, aturan.STATUS_FINAL))

    def test_dokter_umum_0_membuat_a_tidak_final(self):
        hasil = hitung(0)
        self.assertFalse(hasil.final)
        self.assertEqual(hasil.status, aturan.STATUS_PERLU_KONFIRMASI)
        self.assertIsNone(hasil.nilai_aspek)
        self.assertIn("Perlu konfirmasi aturan jumlah dokter umum 0 (belum ada aturan penilaian)", hasil.pesan)

    def test_belum_lengkap_tanpa_daftar_final_atau_jawaban(self):
        hasil = aturan.hitung_nilai_aspek_sdm(
            jumlah_dokter_umum=None,
            jumlah_per_spesialisasi=None,
            spesialisasi_resmi=katalog.SPESIALISASI_RESMI,
            jawaban_manual=manual("BELUM_DIJAWAB"),
        )
        self.assertEqual((hasil.status, hasil.nilai_aspek), (aturan.STATUS_BELUM_LENGKAP, None))
        hasil = hitung(3, jawaban=manual(perawat="BELUM_DIJAWAB"))
        self.assertEqual((hasil.status, hasil.nilai_aspek), (aturan.STATUS_BELUM_LENGKAP, None))

    def test_nilai_ada_tidak(self):
        self.assertEqual(aturan.nilai_ada(3)[:2], (1, aturan.STATUS_FINAL))
        self.assertEqual(aturan.nilai_ada(0)[:2], (0, aturan.STATUS_FINAL))
        self.assertEqual(aturan.nilai_jawaban_manual("YA")[0], 1)
        self.assertEqual(aturan.nilai_jawaban_manual("TIDAK")[0], 0)
        self.assertIsNone(aturan.nilai_jawaban_manual("BELUM_DIJAWAB")[0])
