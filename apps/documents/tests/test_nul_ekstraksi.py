"""Teks hasil ekstraksi yang mengandung NUL (0x00) tidak boleh membuat penyimpanan gagal (AUDIT-003).

PostgreSQL (produksi/Neon) menolak NUL pada kolom teks/JSON dengan DataError, sedangkan SQLite (default test) menerimanya.
Test ini dijalankan pada database mana pun yang dipakai suite: pada SQLite ia memastikan perilaku aplikasi (NUL dibuang,
karakter lain utuh); bila suite dijalankan terhadap PostgreSQL (DATABASE_URL), ia juga membuktikan tidak ada DataError.
"""

from apps.documents import services
from apps.documents.models import HasilEkstraksi, JenisDokumen, StatusEkstraksi
from apps.ocr.pipeline import EkstraktorLokal, bersihkan_nul

from .fixtures import EkstraktorPalsu, pdf_teks, teks_izin, unggah
from .test_workflow import WorkflowTestBase


class BersihkanNulTests(WorkflowTestBase):
    def test_nul_dibuang(self):
        self.assertEqual(bersihkan_nul("abc\x00def"), "abcdef")
        self.assertEqual(bersihkan_nul("\x00\x00a\x00"), "a")

    def test_karakter_lain_tidak_disentuh(self):
        sampel = "Nomor: 503/1\tTab\nBaris üé 中文 \U0001f600 \x01\x1f   \r\n  spasi  "
        self.assertEqual(bersihkan_nul(sampel), sampel)

    def test_none_dan_kosong(self):
        self.assertEqual(bersihkan_nul(None), "")
        self.assertEqual(bersihkan_nul(""), "")


class EkstraksiDenganNulTests(WorkflowTestBase):
    def test_teks_dengan_nul_tersimpan_tanpa_nul_dan_parser_tetap_jalan(self):
        bersih = teks_izin()
        self.ekstraktor = EkstraktorPalsu(teks=bersih.replace("NOMOR", "NO\x00MOR").replace("Izin ini", "Iz\x00in ini"))
        dokumen = self.upload()

        hasil = services.proses_ekstraksi(dokumen)

        self.assertEqual(hasil.status, StatusEkstraksi.BERHASIL)
        self.assertEqual(hasil.teks_mentah, bersih)  # hanya NUL yang hilang
        tersimpan = HasilEkstraksi.objects.get(pk=hasil.pk)
        self.assertNotIn("\x00", tersimpan.teks_mentah)
        self.assertNotIn("\\u0000", str(tersimpan.field_terparsing))

    def test_hanya_nul_dan_spasi_menjadi_gagal_rapi_bukan_galat_database(self):
        self.ekstraktor = EkstraktorPalsu(teks="\x00 \x00\n\x00")
        dokumen = self.upload()

        hasil = services.proses_ekstraksi(dokumen)

        self.assertEqual(hasil.status, StatusEkstraksi.GAGAL)
        self.assertEqual(hasil.pesan, "Tidak ada teks yang terbaca dari dokumen.")  # bukan "galat tak terduga (DataError)"
        self.assertNotIn("\x00", HasilEkstraksi.objects.get(pk=hasil.pk).teks_mentah)

    def test_ekstraktor_nyata_pypdf_pdf_dengan_nul(self):
        """Jalur nyata: text layer PDF (pypdf) yang memuat NUL -> HasilEkstraksi BERHASIL tanpa DataError."""
        isi = pdf_teks("SURAT IZIN OPERASIONAL abc\x00def", "NOMOR : 503/0001/IO/UJI/2025", "berlaku sampai 31 Desember 2030")
        dokumen = self.upload(berkas=unggah("izin-nul.pdf", isi, "application/pdf"))

        hasil = services.proses_ekstraksi(dokumen, ekstraktor=EkstraktorLokal())

        self.assertEqual(hasil.status, StatusEkstraksi.BERHASIL, hasil.pesan)
        tersimpan = HasilEkstraksi.objects.get(pk=hasil.pk)
        self.assertNotIn("\x00", tersimpan.teks_mentah)
        self.assertIn("abcdef", tersimpan.teks_mentah)
        self.assertIn("503/0001/IO/UJI/2025", tersimpan.teks_mentah)

    def test_dokumen_rekap_sip_dengan_nul(self):
        """Jalur SDM (Rekap SIP) memakai pipeline yang sama."""
        from apps.sdm import services as sdm_services
        from apps.sdm.tests.test_jumlah import unggah_rekap

        self.ekstraktor = EkstraktorPalsu(teks="REKAP SIP DOKTER\x00 dr. Andi Fiktif 446/0001/SIP/UJI/2024")
        dokumen = sdm_services.upload_rekap_sip(kredensial=self.kredensial, berkas=unggah_rekap(), oleh=self.admin)
        self.assertEqual(dokumen.jenis, JenisDokumen.REKAP_SIP_DOKTER)

        hasil = sdm_services.ekstrak_teks_rekap_sip(dokumen)

        self.assertEqual(hasil.status, StatusEkstraksi.BERHASIL)
        self.assertNotIn("\x00", HasilEkstraksi.objects.get(pk=hasil.pk).teks_mentah)
