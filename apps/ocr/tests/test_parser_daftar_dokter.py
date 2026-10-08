"""Parser daftar dokter: kandidat per baris, saran kategori/spesialisasi, tanpa menebak. Nama FIKTIF."""

from django.test import SimpleTestCase

from apps.ocr import parsers
from apps.ocr.parser_daftar_dokter import parse_baris, parse_daftar_dokter
from apps.sdm import katalog

UMUM, SPESIALIS, LAINNYA, BELUM = (
    katalog.DOKTER_UMUM,
    katalog.DOKTER_SPESIALIS,
    katalog.DOKTER_LAINNYA,
    katalog.BELUM_TERKLASIFIKASI,
)


def saran(baris):
    hasil = parse_baris(baris)
    return (hasil["kategori"], hasil["spesialisasi"]) if hasil else None


class ParserDaftarDokterTests(SimpleTestCase):
    def test_terdaftar_pada_parser_dokumen(self):
        nama, hasil = parsers.parse("DAFTAR_DOKTER_AKTIF", "1 dr. Andi Fiktif\n2 dr. Budi Contoh, Sp.PD")
        self.assertEqual(nama, "daftar_dokter_aktif/v1")
        self.assertEqual([d["nama"] for d in hasil["dokter"]], ["dr. Andi Fiktif", "dr. Budi Contoh, Sp.PD"])
        self.assertEqual([d["nomor_baris"] for d in hasil["dokter"]], [1, 2])

    def test_judul_header_tanggal_dan_tanda_tangan_bukan_kandidat(self):
        teks = (
            "DAFTAR DOKTER AKTIF RS ALFA (FIKTIF)\nNo  Nama Dokter  Spesialisasi  Status\n"
            "1  dr. Andi Fiktif  Umum  Aktif\nJakarta, 1 Januari 2026\n14 Januari 2026\nDirektur\n"
        )
        hasil = parse_daftar_dokter(teks)
        self.assertEqual([d["nama"] for d in hasil["dokter"]], ["dr. Andi Fiktif"])
        self.assertEqual(hasil["jumlah_baris"], 6)

    def test_gelar_dokter_umum_dan_spesialis_17_kategori(self):
        kasus = {
            "dr. Andi Fiktif": (UMUM, ""),
            "dr. A Fiktif, Sp.PD": (SPESIALIS, "PENYAKIT_DALAM"),
            "dr. A Fiktif, Sp.PD-KGEH": (SPESIALIS, "PENYAKIT_DALAM"),
            "dr. A Fiktif, Sp.B": (SPESIALIS, "BEDAH"),
            "dr. A Fiktif, Sp.B(K)Onk": (SPESIALIS, "BEDAH"),
            "dr. A Fiktif, Sp.M": (SPESIALIS, "MATA"),
            "dr. A Fiktif, Sp.THT-KL": (SPESIALIS, "THT_KL"),
            "dr. A Fiktif, Sp.N": (SPESIALIS, "SARAF"),
            "dr. A Fiktif, Sp.JP": (SPESIALIS, "JANTUNG_PEMBULUH_DARAH"),
            "dr. A Fiktif, Sp.KJ": (SPESIALIS, "KEDOKTERAN_JIWA"),
            "dr. A Fiktif, Sp.P": (SPESIALIS, "PARU"),
            "dr. A Fiktif, Sp.OT": (SPESIALIS, "ORTHOPEDI_TRAUMATOLOGI"),
            "dr. A Fiktif, Sp.U": (SPESIALIS, "UROLOGI"),
            "dr. A Fiktif, Sp.BS": (SPESIALIS, "BEDAH_SARAF"),
            "dr. A Fiktif, Sp.BTKV": (SPESIALIS, "BEDAH_THORAX_KARDIAK_VASKULER"),
            "drg. A Fiktif, Sp.BM": (SPESIALIS, "BEDAH_MULUT"),
            "dr. A Fiktif, Sp.An-TI": (SPESIALIS, "ANASTESI"),
            "dr. A Fiktif, Sp.KFR": (SPESIALIS, "KEDOKTERAN_FISIK_REHABILITASI"),
            "dr. A Fiktif, Sp.Rad": (SPESIALIS, "RADIOLOGI"),
            "dr. A Fiktif, Sp.GK": (SPESIALIS, "GIZI_KLINIK"),
            "DR. A FIKTIF, SP.PD": (SPESIALIS, "PENYAKIT_DALAM"),
            "dr. A Fiktif, SpOG": (SPESIALIS, katalog.SPESIALISASI_LAINNYA),
        }
        for baris, harapan in kasus.items():
            with self.subTest(baris=baris):
                self.assertEqual(saran(f"1 {baris}"), harapan)
        self.assertEqual(len({s for _, s in kasus.values()} & set(katalog.KODE_SPESIALISASI_RESMI)), 17)

    def test_spesialis_di_luar_17_kategori_disarankan_lainnya_dengan_label(self):
        hasil = parse_baris("1 dr. Gita Sintetis, Sp.A")
        self.assertEqual((hasil["kategori"], hasil["spesialisasi"], hasil["spesialisasi_lainnya"]), (SPESIALIS, "LAINNYA", "Anak"))

    def test_tidak_yakin_menjadi_belum_terklasifikasi_bukan_tebakan(self):
        for baris in (
            "1 dr. Indra Uji, Sp.XYZ",  # gelar tidak dikenal
            "2 dr. Joko Fiktif, Sp.PD, Sp.JP",  # dua spesialisasi
            "3 DR. EKA CONTOH",  # "Dr" huruf besar saja: bisa doktor (S3)
            "4 dr. Nina Uji, Sp.PD   Bedah",  # gelar bertentangan dengan kolom keterangan
            "5 Kurnia Fiktif Sintetis",  # tanpa gelar dan tanpa keterangan
        ):
            with self.subTest(baris=baris):
                hasil = parse_baris(baris)
                self.assertEqual(hasil["kategori"], BELUM)
                self.assertEqual(hasil["spesialisasi"], "")
                self.assertTrue(hasil["catatan"])

    def test_dokter_gigi_tanpa_spesialis_adalah_dokter_lainnya(self):
        self.assertEqual(saran("1 drg. Fiktif Satu"), (LAINNYA, ""))

    def test_kolom_keterangan_dipisah_dari_nama(self):
        hasil = parse_baris("12  dr. Lina Sintetis  Penyakit Dalam  Aktif")
        self.assertEqual(hasil["nama"], "dr. Lina Sintetis")
        self.assertEqual((hasil["kategori"], hasil["spesialisasi"]), (SPESIALIS, "PENYAKIT_DALAM"))
        hasil = parse_baris("3 | dr. Oki Fiktif | Umum")
        self.assertEqual((hasil["nama"], hasil["kategori"]), ("dr. Oki Fiktif", UMUM))
        # Teks OCR satu spasi: nomor SIP dan kata keterangan di ujung dipotong dari nama.
        hasil = parse_baris("11 dr. Kiki Uji Sp.An-TI 446/123/SIP/UJI/2024")
        self.assertEqual(hasil["nama"], "dr. Kiki Uji Sp.An-TI")
        hasil = parse_baris("16 dr. Oki Fiktif Umum")
        self.assertEqual(hasil["nama"], "dr. Oki Fiktif")

    def test_status_tidak_aktif_terdeteksi(self):
        hasil = parse_baris("13 dr. Mira Fiktif   Tidak Aktif")
        self.assertFalse(hasil["status_aktif"])
        self.assertTrue(parse_baris("14 dr. Nanda Fiktif   Aktif")["status_aktif"])

    def test_kata_spesialis_tidak_terbaca_sebagai_gelar(self):
        hasil = parse_baris("1 Lina Sintetis   Spesialis Mata")
        self.assertEqual((hasil["kategori"], hasil["spesialisasi"]), (SPESIALIS, "MATA"))
        self.assertEqual(hasil["gelar"], [])

    def test_teks_tanpa_dokter(self):
        hasil = parse_daftar_dokter("Halaman kosong\n\n")
        self.assertEqual(hasil["dokter"], [])
        self.assertTrue(hasil["catatan"])

    def test_drg_sp_bm_dan_bmm_termasuk_saran_bedah_mulut(self):
        for gelar in ("Sp.BM", "SpBM", "Sp.BMM", "SpBMM"):
            with self.subTest(gelar=gelar):
                hasil = parse_baris(f"drg. Fiktif Dua, {gelar}")
                self.assertEqual((hasil["kategori"], hasil["spesialisasi"]), (SPESIALIS, "BEDAH_MULUT"))
                self.assertNotEqual(hasil["kategori"], UMUM)

    def test_spesialisasi_gigi_tidak_dikenal_tidak_dipaksa_ke_kategori_resmi(self):
        hasil = parse_baris("drg. Fiktif Lima, Sp.Ort")
        self.assertEqual((hasil["kategori"], hasil["spesialisasi"]), (BELUM, ""))
        self.assertTrue(hasil["catatan"])

    def test_dokter_medis_sp_b_tetap_disarankan_bedah(self):
        self.assertEqual(saran("dr. Fiktif Empat, Sp.B"), (SPESIALIS, "BEDAH"))
