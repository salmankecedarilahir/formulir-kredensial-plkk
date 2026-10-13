"""Ekstraksi/OCR membutuhkan path lokal: storage tanpa `.path` (Vercel Blob) disalin ke file sementara yang
selalu dihapus. Semua memakai Blob palsu + ekstraktor palsu; tidak ada Tesseract/jaringan.
"""

import os
import tempfile
from pathlib import Path
from unittest import mock

from django.core.exceptions import SuspiciousFileOperation

from apps.documents import services
from apps.documents.models import StatusEkstraksi, StatusProses
from apps.ocr.engines import EkstraksiGagal

from .blob_palsu import BlobError, pasang_blob_palsu
from .fixtures import EkstraktorPalsu, pdf_teks, teks_izin, unggah
from .test_workflow import WorkflowTestBase


class EkstraktorPerekam(EkstraktorPalsu):
    """Merekam kondisi file lokal PADA SAAT dipanggil (file harus ada dan berisi byte dokumen)."""

    def ekstrak(self, path, tipe_file, *, paksa_ocr=False):
        self.path_dipanggil = path
        self.ada_saat_dipanggil = os.path.isfile(path)
        self.isi_saat_dipanggil = Path(path).read_bytes() if self.ada_saat_dipanggil else None
        return super().ekstrak(path, tipe_file, paksa_ocr=paksa_ocr)


class BerkasLokalFilesystemTests(WorkflowTestBase):
    """Localhost: FileSystemStorage punya path nyata -> dipakai langsung, tanpa salinan."""

    def test_filesystem_dipakai_langsung_tanpa_temp(self):
        dokumen = self.upload()
        with mock.patch("apps.documents.services.tempfile.mkstemp") as mkstemp:
            with services.berkas_lokal(dokumen.file) as path:
                self.assertEqual(Path(path), Path(self.media_root) / dokumen.file.name)
            mkstemp.assert_not_called()
        self.assertTrue(Path(self.media_root, dokumen.file.name).is_file())  # file asli TIDAK dihapus

    def test_ekstraksi_filesystem_tetap_bekerja(self):
        dokumen = self.upload()
        self.ekstraktor = EkstraktorPerekam(teks=teks_izin())
        hasil = services.proses_ekstraksi(dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.BERHASIL)
        self.assertEqual(Path(self.ekstraktor.path_dipanggil), Path(self.media_root) / dokumen.file.name)

    def test_path_tidak_valid_menjadi_ekstraksi_gagal(self):
        dokumen = self.upload()
        with mock.patch.object(type(dokumen.file), "path", new_callable=mock.PropertyMock, side_effect=SuspiciousFileOperation("x")):
            with self.assertRaises(EkstraksiGagal):
                with services.berkas_lokal(dokumen.file):
                    self.fail("tidak boleh masuk blok")


class BerkasLokalBlobTests(WorkflowTestBase):
    def setUp(self):
        super().setUp()
        self.store, self.adapter = pasang_blob_palsu(self)
        self.isi_pdf = pdf_teks(*teks_izin().splitlines())
        self.dokumen = self.upload(berkas=unggah("izin.pdf", self.isi_pdf, "application/pdf"))

    def test_dokumen_tersimpan_di_blob_bukan_filesystem(self):
        self.assertIn(self.dokumen.file.name, self.store.objek)
        self.assertFalse(Path(self.media_root, self.dokumen.file.name).exists())
        with self.assertRaises(NotImplementedError):
            self.dokumen.file.path

    def test_temp_dibuat_berisi_dokumen_dan_dihapus_setelah_sukses(self):
        with services.berkas_lokal(self.dokumen.file) as path:
            self.assertTrue(os.path.isfile(path))
            self.assertEqual(Path(path).read_bytes(), self.isi_pdf)
            self.assertTrue(path.endswith(".pdf"))
            self.assertTrue(os.path.basename(path).startswith("plkk-berkas-"))
            self.assertEqual(Path(path).parent, Path(tempfile.gettempdir()))
        self.assertFalse(os.path.exists(path))

    def test_temp_dihapus_saat_galat_di_dalam_blok(self):
        with self.assertRaises(RuntimeError):
            with services.berkas_lokal(self.dokumen.file) as path:
                raise RuntimeError("OCR meledak")
        self.assertFalse(os.path.exists(path))

    def test_temp_dihapus_bila_gagal_membaca_blob(self):
        self.store.gagal = {"get": BlobError("down")}
        dibuat = []
        asli = tempfile.mkstemp

        def rekam(*a, **kw):
            fd, path = asli(*a, **kw)
            dibuat.append(path)
            return fd, path

        with mock.patch("apps.documents.services.tempfile.mkstemp", side_effect=rekam):
            with self.assertRaises(OSError):
                with services.berkas_lokal(self.dokumen.file):
                    self.fail("tidak boleh masuk blok")
        self.assertEqual(len(dibuat), 1)
        self.assertFalse(os.path.exists(dibuat[0]))

    def test_file_hilang_di_blob_FileNotFoundError_dan_temp_bersih(self):
        self.store.objek.clear()
        with self.assertRaises(FileNotFoundError):
            with services.berkas_lokal(self.dokumen.file):
                self.fail("tidak boleh masuk blok")

    def test_proses_ekstraksi_memakai_path_temp_dan_membersihkannya(self):
        self.ekstraktor = EkstraktorPerekam(teks=teks_izin())
        hasil = services.proses_ekstraksi(self.dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.BERHASIL)
        self.assertTrue(self.ekstraktor.ada_saat_dipanggil)
        self.assertEqual(self.ekstraktor.isi_saat_dipanggil, self.isi_pdf)
        self.assertNotEqual(Path(self.ekstraktor.path_dipanggil).parent, Path(self.media_root))  # bukan path storage
        self.assertFalse(os.path.exists(self.ekstraktor.path_dipanggil))

    def test_temp_dihapus_walau_ekstraktor_gagal(self):
        self.ekstraktor = EkstraktorPerekam(galat=EkstraksiGagal("PDF tidak terbaca (uji)."))
        hasil = services.proses_ekstraksi(self.dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.GAGAL)
        self.assertIn("PDF tidak terbaca", hasil.pesan)
        self.assertFalse(os.path.exists(self.ekstraktor.path_dipanggil))
        self.dokumen.refresh_from_db()
        self.assertEqual(self.dokumen.status_proses, StatusProses.FAILED)

    def test_temp_dihapus_walau_galat_tak_terduga(self):
        self.ekstraktor = EkstraktorPerekam(galat=RuntimeError("meledak"))
        hasil = services.proses_ekstraksi(self.dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.GAGAL)
        self.assertFalse(os.path.exists(self.ekstraktor.path_dipanggil))

    def test_blob_down_saat_ekstraksi_dicatat_gagal_bukan_500(self):
        self.store.gagal = {"get": BlobError("down")}
        hasil = services.proses_ekstraksi(self.dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.GAGAL)
        self.assertNotIn("BlobError: down", hasil.pesan)  # tidak membawa isi galat SDK

    def test_ekstraktor_lokal_nyata_membaca_pdf_digital_dari_blob(self):
        from apps.ocr.engines import PdfTextLayer
        from apps.ocr.pipeline import EkstraktorLokal

        nyata = EkstraktorLokal(engine_ocr=mock.Mock(periksa=mock.Mock(side_effect=AssertionError("OCR tidak boleh dipakai"))), pdf_text_layer=PdfTextLayer())
        self.ekstraktor = nyata
        hasil = services.proses_ekstraksi(self.dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.BERHASIL)
        self.assertEqual(hasil.metode, "TEXT_LAYER_PDF")
        self.assertIn("KEPUTUSAN KEPALA DINAS", hasil.teks_mentah)
