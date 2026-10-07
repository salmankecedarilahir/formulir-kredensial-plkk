"""Validasi file upload (fungsi murni; tidak ada yang ditulis ke storage)."""

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, override_settings

from apps.documents.models import TipeFile
from apps.documents.storage import nama_file_internal, penyimpanan_dokumen
from apps.documents.validators import nama_file_aman, periksa_file_upload

from .fixtures import gambar, pdf_tanpa_teks, pdf_teks, unggah


class FileValidTests(SimpleTestCase):
    def test_pdf_jpg_jpeg_png_valid(self):
        for nama, isi, tipe in (
            ("izin.pdf", pdf_teks("uji"), TipeFile.PDF),
            ("scan.PDF", pdf_tanpa_teks(), TipeFile.PDF),
            ("foto.jpg", gambar("JPEG"), TipeFile.JPEG),
            ("foto.JPEG", gambar("JPEG"), TipeFile.JPEG),
            ("foto.png", gambar("PNG"), TipeFile.PNG),
        ):
            with self.subTest(nama=nama):
                info = periksa_file_upload(unggah(nama, isi))
                self.assertEqual(info.tipe_file, tipe)
                self.assertEqual(info.ukuran, len(isi))
                self.assertEqual(len(info.sha256), 64)
                self.assertEqual(info.nama_asli, nama)


class FileDitolakTests(SimpleTestCase):
    def kode_error(self, berkas, **kwargs):
        with self.assertRaises(ValidationError) as ctx:
            periksa_file_upload(berkas, **kwargs)
        return ctx.exception.code

    def test_tanpa_file(self):
        self.assertEqual(self.kode_error(None), "wajib")

    def test_file_kosong(self):
        for nama in ("kosong.pdf", "kosong.png"):
            with self.subTest(nama=nama):
                self.assertEqual(self.kode_error(unggah(nama, b"")), "kosong")

    def test_format_tidak_didukung(self):
        for nama in ("dokumen.docx", "skrip.exe", "catatan.txt", "gambar.gif", "tanpa_ekstensi", "izin.pdf.exe", ".pdf"):
            with self.subTest(nama=nama):
                self.assertEqual(self.kode_error(unggah(nama, pdf_teks("x"))), "format")

    def test_isi_tidak_sesuai_ekstensi(self):
        for nama, isi in (
            ("palsu.pdf", b"<html><script>alert(1)</script></html>"),
            ("palsu.pdf", gambar("PNG")),
            ("palsu.png", gambar("JPEG")),
            ("palsu.jpg", gambar("PNG")),
            ("palsu.jpg", b"MZ\x90\x00 executable"),
            ("izin.php.pdf", b"<?php echo 1; ?>"),
        ):
            with self.subTest(nama=nama, awal=isi[:8]):
                self.assertEqual(self.kode_error(unggah(nama, isi)), "isi_tidak_sesuai")

    def test_struktur_rusak(self):
        self.assertEqual(self.kode_error(unggah("rusak.pdf", b"%PDF-1.4\nsisa file rusak tanpa objek")), "pdf_rusak")
        png_rusak = gambar("PNG")[:40]
        self.assertEqual(self.kode_error(unggah("rusak.png", png_rusak)), "gambar_rusak")

    def test_melebihi_batas_ukuran(self):
        isi = pdf_teks("uji")
        self.assertEqual(self.kode_error(unggah("besar.pdf", isi), ukuran_maks=len(isi) - 1), "terlalu_besar")
        with override_settings(DOKUMEN_UKURAN_MAKS_BYTE=10):
            self.assertEqual(self.kode_error(unggah("besar.pdf", isi)), "terlalu_besar")


class NamaFileAmanTests(SimpleTestCase):
    def test_komponen_path_dan_karakter_kontrol_dibuang(self):
        for asli, aman in (
            ("../../etc/passwd.pdf", "passwd.pdf"),
            ("..\\..\\Windows\\system32\\izin.pdf", "izin.pdf"),
            ("C:\\Users\\admin\\Desktop\\izin.pdf", "izin.pdf"),
            ("izin\x00.pdf", "izin.pdf"),
            ("izin\r\n.pdf", "izin.pdf"),
            ("   ", "dokumen"),
            ("..", "dokumen"),
        ):
            with self.subTest(asli=asli):
                self.assertEqual(nama_file_aman(asli), aman)

    def test_nama_panjang_dipotong_dengan_ekstensi_tetap(self):
        nama = nama_file_aman("a" * 500 + ".pdf")
        self.assertLessEqual(len(nama), 200)
        self.assertTrue(nama.endswith(".pdf"))

    def test_nama_internal_storage_tidak_memakai_nama_user(self):
        nama = nama_file_internal("legalitas/sip", "pdf")
        self.assertRegex(nama, r"^legalitas/sip/[0-9a-f]{32}\.pdf$")

    def test_storage_tidak_memiliki_url_publik(self):
        with self.assertRaises(NotImplementedError):
            penyimpanan_dokumen().url("legalitas/sip/x.pdf")
