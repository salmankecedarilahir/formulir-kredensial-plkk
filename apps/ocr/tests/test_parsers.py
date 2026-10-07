"""Parser field dari teks mentah. Semua teks uji FIKTIF."""

from datetime import date

from django.test import SimpleTestCase

from apps.ocr.parsers import (
    cari_durasi_tahun,
    cari_tanggal,
    parse,
    parse_izin_operasional,
    parse_sip,
    parse_tanggal,
    tambah_tahun_kurang_sehari,
)


class ParseTanggalTests(SimpleTestCase):
    def test_format_indonesia(self):
        for teks, harapan in (
            ("31 Januari 2028", date(2028, 1, 31)),
            ("1 Pebruari 2027", date(2027, 2, 1)),
            ("12 Agt 2026", date(2026, 8, 12)),
            ("5 Nopember 2025", date(2025, 11, 5)),
            ("31-01-2028", date(2028, 1, 31)),
            ("31/01/2028", date(2028, 1, 31)),
            ("31.01.2028", date(2028, 1, 31)),
            ("2028-01-31", date(2028, 1, 31)),
        ):
            with self.subTest(teks=teks):
                self.assertEqual(parse_tanggal(teks), harapan)

    def test_numerik_selalu_hari_bulan_dan_tanggal_mustahil_diabaikan(self):
        self.assertEqual(parse_tanggal("03/04/2027"), date(2027, 4, 3))  # 3 April, bukan 4 Maret
        for teks in ("31/02/2025", "12/13/2025", "32 Januari 2025", "1 Januari 1800", "3l Januari 2O28"):
            with self.subTest(teks=teks):
                self.assertIsNone(parse_tanggal(teks))

    def test_lebih_dari_satu_tanggal_tidak_ditebak(self):
        self.assertIsNone(parse_tanggal("1 Januari 2025 atau 2 Januari 2025"))
        self.assertEqual(len(cari_tanggal("1 Januari 2025 dan 2026-02-03")), 2)


class ParserIzinOperasionalTests(SimpleTestCase):
    TEKS = (
        "KEPUTUSAN KEPALA DINAS CONTOH (FIKTIF)\n"
        "NOMOR : 503/0001/IO/UJI/2023\n"
        "Menimbang Undang-Undang Nomor 44 Tahun 2009 tentang Contoh\n"
        "Izin ini berlaku mulai tanggal 1 Februari 2023 sampai dengan tanggal 31 Januari 2028.\n"
        "Ditetapkan di Kota Contoh\npada tanggal 15 Januari 2023\n"
    )

    def test_mengambil_nomor_dan_semua_tanggal(self):
        hasil = parse_izin_operasional(self.TEKS)

        self.assertEqual(hasil["nomor"], "503/0001/IO/UJI/2023")  # bukan rujukan "Nomor 44 Tahun 2009"
        self.assertEqual(hasil["tanggal_terbit"], "2023-01-15")
        self.assertEqual(hasil["tanggal_mulai_berlaku"], "2023-02-01")
        self.assertEqual(hasil["tanggal_berakhir"], "2028-01-31")
        self.assertEqual(hasil["catatan"], [])

    def test_variasi_kata_kunci_berakhir(self):
        for kalimat in (
            "berlaku s.d. 31-12-2029",
            "berlaku s/d tanggal 31 Desember 2029",
            "berlaku hingga 31 Desember 2029",
            "Masa berlaku sampai : 31/12/2029",
            "Tanggal berakhir : 2029-12-31",
        ):
            with self.subTest(kalimat=kalimat):
                self.assertEqual(parse_izin_operasional(f"Nomor : 1/X/2024\n{kalimat}")["tanggal_berakhir"], "2029-12-31")

    def test_tanggal_tidak_ditemukan_tidak_ditebak(self):
        hasil = parse_izin_operasional("Nomor : 1/IO/2020\nberlaku selama 5 (lima) tahun\nDitetapkan tanggal 2 Mei 2020")

        self.assertIsNone(hasil["tanggal_berakhir"])
        self.assertEqual(hasil["tanggal_terbit"], "2020-05-02")
        self.assertIn("durasi", hasil["catatan"][0])

    def test_tanggal_tanpa_kata_kunci_diabaikan(self):
        hasil = parse_izin_operasional("Nomor : 1/IO/2020\nJakarta, 31 Desember 2029")
        self.assertIsNone(hasil["tanggal_berakhir"])

    def test_kandidat_berakhir_berbeda_dikosongkan_dengan_catatan(self):
        hasil = parse_izin_operasional("Nomor : 9/X/2021\nberlaku sampai 31 Desember 2025\nberlaku hingga 30 Desember 2026")

        self.assertIsNone(hasil["tanggal_berakhir"])
        self.assertTrue(any("beberapa kandidat" in c for c in hasil["catatan"]))

    def test_teks_kosong(self):
        hasil = parse_izin_operasional("")
        self.assertEqual(
            {k: v for k, v in hasil.items() if k != "catatan"},
            {"nomor": None, "tanggal_terbit": None, "tanggal_mulai_berlaku": None, "tanggal_berakhir": None, "saran": {}},
        )


class ParserSipTests(SimpleTestCase):
    def test_mengambil_nama_nomor_dan_tanggal(self):
        teks = (
            "SURAT IZIN PRAKTIK DOKTER (FIKTIF)\n"
            "Nomor SIP : 446/123/SIP/UJI/2024\n"
            "Nama : dr. Contoh Fiktif\n"
            "Nama Rumah Sakit : RS Fiktif\n"
            "Berlaku s.d. 30-06-2029\n"
            "Tgl terbit: 01/07/2024\n"
        )
        hasil = parse_sip(teks)

        self.assertEqual(hasil["nama_dokter"], "dr. Contoh Fiktif")
        self.assertEqual(hasil["nomor"], "446/123/SIP/UJI/2024")
        self.assertEqual(hasil["tanggal_terbit"], "2024-07-01")
        self.assertEqual(hasil["tanggal_berakhir"], "2029-06-30")

    def test_sip_tanpa_tanggal_berakhir(self):
        hasil = parse_sip("Nomor : 1/SIP/2024\nNama : dr. Uji")
        self.assertIsNone(hasil["tanggal_berakhir"])
        self.assertEqual(hasil["nama_dokter"], "dr. Uji")

    def test_parse_berdasarkan_jenis(self):
        nama, hasil = parse("SIP", "Nomor : 1/SIP/2024")
        self.assertEqual(nama, "sip/v2")
        self.assertEqual(hasil["nomor"], "1/SIP/2024")


class ParserDurasiTests(SimpleTestCase):
    """"Berlaku N tahun": field tanggal_berakhir TIDAK pernah diisi; saran hanya bila tanggal dasar jelas."""

    def test_durasi_tanpa_tanggal_dasar_tidak_dihitung(self):
        for teks in (
            "Nomor : 1/IO/2023\nIzin ini berlaku 5 tahun.",
            # Ada tanggal terbit, tetapi durasi tidak menyebut dihitung sejak penetapan.
            "Nomor : 1/IO/2023\nberlaku selama 5 (lima) tahun\nDitetapkan di Kota Contoh pada tanggal 15 Januari 2023",
        ):
            with self.subTest(teks=teks):
                hasil = parse_izin_operasional(teks)
                self.assertIsNone(hasil["tanggal_berakhir"])
                self.assertEqual(hasil["saran"], {})
                self.assertIn("tanggal dasarnya tidak jelas", hasil["catatan"][-1])

    def test_durasi_dengan_tanggal_mulai_berlaku_menghasilkan_saran_terpisah(self):
        hasil = parse_izin_operasional(
            "Nomor : 1/IO/2023\nIzin berlaku mulai tanggal 1 Februari 2023.\nIzin ini berlaku selama 5 (lima) tahun."
        )

        self.assertIsNone(hasil["tanggal_berakhir"])  # nilai dokumen tetap kosong
        self.assertEqual(hasil["tanggal_mulai_berlaku"], "2023-02-01")
        self.assertEqual(
            hasil["saran"]["tanggal_berakhir"],
            {
                "nilai": "2028-01-31",
                "dasar": "tanggal_mulai_berlaku",
                "tanggal_dasar": "2023-02-01",
                "durasi_tahun": 5,
                "keterangan": "Tanggal mulai berlaku 01-02-2023 + 5 tahun - 1 hari = 31-01-2028",
            },
        )
        self.assertIn("SARAN", hasil["catatan"][-1])

    def test_durasi_sejak_tanggal_ditetapkan_memakai_tanggal_terbit(self):
        hasil = parse_izin_operasional(
            "Nomor : 1/IO/2023\nIzin ini berlaku selama 5 (lima) tahun sejak tanggal ditetapkan.\n"
            "Ditetapkan di Kota Contoh\npada tanggal 15 Januari 2023"
        )
        saran = hasil["saran"]["tanggal_berakhir"]
        self.assertEqual((saran["dasar"], saran["nilai"]), ("tanggal_terbit", "2028-01-14"))
        self.assertIsNone(hasil["tanggal_berakhir"])

    def test_durasi_ambigu_tidak_dihitung(self):
        for teks in (
            "Nomor : 1/IO/2023\nberlaku selama 5 (enam) tahun terhitung sejak tanggal 1 Maret 2024",
            "Nomor : 1/IO/2023\nberlaku 5 tahun terhitung mulai 1 Januari 2024\nberlaku 3 tahun",
        ):
            with self.subTest(teks=teks):
                hasil = parse_izin_operasional(teks)
                self.assertEqual(hasil["saran"], {})
                self.assertIsNone(hasil["tanggal_berakhir"])

    def test_tanggal_berakhir_eksplisit_tidak_diganti_saran(self):
        hasil = parse_izin_operasional(
            "Nomor : 1/IO/2023\nberlaku selama 5 tahun terhitung mulai 1 Januari 2024 "
            "sampai dengan tanggal 31 Desember 2028"
        )
        self.assertEqual(hasil["tanggal_berakhir"], "2028-12-31")
        self.assertEqual(hasil["saran"], {})

    def test_tanggal_kabisat_dan_kata_bilangan(self):
        hasil = parse_izin_operasional("Nomor : 1/IO/2024\nberlaku selama lima tahun terhitung sejak tanggal 29 Februari 2024")
        self.assertEqual(hasil["saran"]["tanggal_berakhir"]["nilai"], "2029-02-28")

    def test_frasa_bukan_durasi_tidak_dianggap_durasi(self):
        self.assertEqual(cari_durasi_tahun("berlaku sampai dengan 31 Desember tahun 2028"), [])
        self.assertEqual(cari_durasi_tahun("Undang-Undang Nomor 44 Tahun 2009"), [])
        self.assertEqual([t for t, _ in cari_durasi_tahun("masa berlaku 3 (tiga) tahun")], [3])

    def test_saran_untuk_sip(self):
        hasil = parse_sip("Nomor SIP : 1/SIP/2024\nNama : dr. Uji\nSIP ini berlaku 5 (lima) tahun terhitung mulai tanggal 1 Juli 2024")

        self.assertIsNone(hasil["tanggal_berakhir"])
        self.assertNotIn("tanggal_mulai_berlaku", hasil)  # bukan field SIP; hanya dasar saran
        self.assertEqual(hasil["saran"]["tanggal_berakhir"]["nilai"], "2029-06-30")

    def test_tambah_tahun_kurang_sehari(self):
        self.assertEqual(tambah_tahun_kurang_sehari(date(2023, 2, 1), 5), date(2028, 1, 31))
        self.assertEqual(tambah_tahun_kurang_sehari(date(2024, 2, 29), 1), date(2025, 2, 28))
        self.assertEqual(tambah_tahun_kurang_sehari(date(2024, 1, 1), 1), date(2024, 12, 31))
