"""Adapter PenyimpananBlobPrivat (Vercel Blob PRIVATE) diuji dengan klien PALSU di memori: tidak ada store, token,
maupun jaringan nyata. Mencakup operasi dasar, jalur galat, alur export PDF + PDF bertanda tangan, dan pemilihan backend.
"""

import importlib.metadata
import inspect
import io
import re
import subprocess
import sys
import types
from pathlib import Path
from unittest import mock

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from apps.documents import storage
from apps.export_pdf.models import ExportPDF, PDFBertandaTangan
from apps.export_pdf.tests.base import pdf_kosong
from apps.export_pdf.tests.test_export import ExportBase

from .blob_palsu import BlobError, PenyimpananPalsu, pasang_blob_palsu

UUID_PDF = r"^generated_pdf/[0-9a-f]{32}\.pdf$"
BASE_DIR = Path(__file__).resolve().parents[3]


class AdapterDasarTests(SimpleTestCase):
    def setUp(self):
        self.store = PenyimpananPalsu()
        self.adapter = storage.PenyimpananBlobPrivat(pabrik_klien=self.store.klien)

    def test_save_open_exists_size_delete(self):
        nama = self.adapter.save("generated_pdf/abc.pdf", ContentFile(b"%PDF isi"))
        self.assertEqual(nama, "generated_pdf/abc.pdf")  # jalur logis tidak berubah
        self.assertTrue(self.adapter.exists(nama))
        self.assertEqual(self.adapter.size(nama), len(b"%PDF isi"))
        with self.adapter.open(nama, "rb") as f:
            self.assertEqual(f.read(), b"%PDF isi")
        self.adapter.delete(nama)
        self.assertFalse(self.adapter.exists(nama))

    def test_semua_panggilan_private_dan_tanpa_nama_acak(self):
        self.adapter.save("signed_pdf/x.pdf", ContentFile(b"data"))
        self.adapter.open("signed_pdf/x.pdf").close()
        put = [kw for op, kw in self.store.panggilan if op == "put"][0]
        get = [kw for op, kw in self.store.panggilan if op == "get"][0]
        self.assertEqual((put["access"], put["add_random_suffix"], put["overwrite"]), ("private", False, False))
        self.assertEqual(put["content_type"], "application/pdf")
        self.assertEqual((get["access"], get["use_cache"]), ("private", False))

    def test_tidak_ada_url_publik(self):
        with self.assertRaises(NotImplementedError):
            self.adapter.url("generated_pdf/x.pdf")

    def test_tidak_ada_path_lokal(self):
        with self.assertRaises(NotImplementedError):
            self.adapter.path("generated_pdf/x.pdf")

    def test_open_tidak_ada_FileNotFoundError(self):
        with self.assertRaises(FileNotFoundError):
            self.adapter.open("generated_pdf/tidak-ada.pdf")

    def test_size_tidak_ada_FileNotFoundError(self):
        with self.assertRaises(FileNotFoundError):
            self.adapter.size("generated_pdf/tidak-ada.pdf")

    def test_delete_tidak_ada_diabaikan(self):
        self.adapter.delete("generated_pdf/tidak-ada.pdf")

    def test_open_mode_tulis_ditolak(self):
        with self.assertRaises(ValueError):
            self.adapter.open("generated_pdf/x.pdf", "wb")

    def test_get_available_name_tanpa_jaringan(self):
        self.assertEqual(self.adapter.get_available_name("legalitas\\a\\b.pdf"), "legalitas/a/b.pdf")
        self.assertEqual(self.store.panggilan, [])

    def test_save_bukan_overwrite(self):
        self.adapter.save("generated_pdf/a.pdf", ContentFile(b"1"))
        with self.assertRaises(OSError):
            self.adapter.save("generated_pdf/a.pdf", ContentFile(b"2"))
        self.assertEqual(self.store.objek["generated_pdf/a.pdf"], b"1")

    def test_galat_dipetakan_ke_OSError_tanpa_membocorkan_rahasia(self):
        rahasia = "vercel_blob_rw_TOKEN_RAHASIA_123"
        for operasi, aksi in (
            ("put", lambda: self.adapter.save("generated_pdf/a.pdf", ContentFile(b"x"))),
            ("get", lambda: self.adapter.open("generated_pdf/a.pdf")),
            ("head", lambda: self.adapter.exists("generated_pdf/a.pdf")),
            ("delete", lambda: self.adapter.delete("generated_pdf/a.pdf")),
        ):
            with self.subTest(operasi=operasi):
                self.store.objek["generated_pdf/a.pdf"] = b"x"
                self.store.gagal = {operasi: BlobError(f"401 token {rahasia} https://store.private.blob.example/a?sig=abc")}
                with self.assertRaises(OSError) as ctx:
                    aksi()
                self.assertNotIsInstance(ctx.exception, FileNotFoundError)
                teks = str(ctx.exception)
                self.assertNotIn(rahasia, teks)
                self.assertNotIn("sig=abc", teks)
                self.assertIn("BlobError", teks)
                self.assertIsNone(ctx.exception.__cause__)  # galat asli (berisi URL/token) tidak ikut terbawa

    def test_upload_besar_dikirim_utuh_dari_chunk(self):
        isi = b"A" * (3 * 1024 * 1024 + 7)
        self.adapter.save("generated_pdf/besar.pdf", ContentFile(isi))
        self.assertEqual(self.store.objek["generated_pdf/besar.pdf"], isi)


class PemilihanBackendTests(SimpleTestCase):
    def test_default_filesystem(self):
        self.assertIsInstance(storage.buat_penyimpanan("filesystem"), storage.PenyimpananDokumenPrivat)
        self.assertIsInstance(storage.penyimpanan_dokumen(), storage.PenyimpananDokumenPrivat)

    def test_blob(self):
        self.assertIsInstance(storage.buat_penyimpanan("blob"), storage.PenyimpananBlobPrivat)

    def test_sdk_tidak_diimport_saat_backend_filesystem(self):
        kode = "import sys; import apps.documents.storage as s; s.penyimpanan_dokumen(); print('vercel' in sys.modules)"
        import os

        env = {k: v for k, v in os.environ.items() if k != "DOKUMEN_STORAGE"}
        env.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
        hasil = subprocess.run([sys.executable, "-c", f"import django; django.setup(); {kode}"], capture_output=True, text=True, env=env)
        self.assertEqual(hasil.returncode, 0, hasil.stderr[-500:])
        self.assertEqual(hasil.stdout.strip(), "False")

    def test_klien_nyata_dibuat_malas_dan_memakai_sdk(self):
        fake = mock.MagicMock()
        modul = mock.MagicMock(BlobClient=fake)
        with mock.patch.dict(sys.modules, {"vercel": mock.MagicMock(), "vercel.blob": modul}):
            storage.PenyimpananBlobPrivat()._klien()
        fake.assert_called_once_with()


class KontrakSdkVercelTests(SimpleTestCase):
    """KONTRAK dengan SDK `vercel` NYATA (tanpa jaringan): permukaan yang dipakai adapter harus ada.

    Test ini TIDAK PERNAH skip. SDK tidak terpasang atau API-nya berubah (mis. `BlobClient` dihapus pada vercel 0.12.0,
    penyebab AUDIT-001) harus membuat test GAGAL, bukan lolos diam-diam.
    """

    def sdk(self):
        try:
            from vercel.blob import BlobClient
            from vercel.blob.errors import BlobNotFoundError
        except ImportError as exc:
            self.fail(f"SDK vercel tidak kompatibel dengan adapter (vercel.blob.BlobClient tidak dapat diimpor): {exc}")
        return BlobClient, BlobNotFoundError

    def test_blobclient_dan_operasi_yang_dipakai_adapter_ada(self):
        BlobClient, _ = self.sdk()
        for nama in ("put", "get", "head", "delete"):
            self.assertTrue(callable(getattr(BlobClient, nama, None)), f"BlobClient.{nama} tidak ada")
        self.assertTrue(hasattr(BlobClient, "__enter__") and hasattr(BlobClient, "__exit__"))

    def test_parameter_yang_dipakai_adapter_diterima_sdk(self):
        BlobClient, _ = self.sdk()
        butuh = {
            "put": {"access", "content_type", "add_random_suffix", "overwrite"},  # lihat PenyimpananBlobPrivat._save
            "get": {"access", "use_cache"},  # lihat PenyimpananBlobPrivat._open
        }
        for nama, parameter in butuh.items():
            ada = set(inspect.signature(getattr(BlobClient, nama)).parameters)
            self.assertFalse(parameter - ada, f"BlobClient.{nama} tidak lagi menerima: {sorted(parameter - ada)}")

    def test_galat_tidak_ditemukan_sdk_dikenali_adapter(self):
        _, BlobNotFoundError = self.sdk()
        self.assertTrue(storage._galat_tidak_ditemukan(BlobNotFoundError()))
        self.assertFalse(storage._galat_tidak_ditemukan(RuntimeError("x")))

    def test_klien_sdk_nyata_dibuat_adapter_dan_galat_sdk_dipetakan(self):
        """Adapter + kelas SDK nyata: BlobNotFoundError -> FileNotFoundError; galat lain -> OSError (tanpa jaringan)."""
        BlobClient, BlobNotFoundError = self.sdk()
        adapter = storage.PenyimpananBlobPrivat()
        self.assertIsInstance(adapter._klien(), BlobClient)
        with mock.patch.object(BlobClient, "get", side_effect=BlobNotFoundError()):
            with self.assertRaises(FileNotFoundError):
                adapter.open("generated_pdf/tidak-ada.pdf")
        with mock.patch.object(BlobClient, "get", side_effect=RuntimeError("rahasia https://x?sig=abc")):
            with self.assertRaises(OSError) as ctx:
                adapter.open("generated_pdf/a.pdf")
        self.assertNotIsInstance(ctx.exception, FileNotFoundError)
        self.assertNotIn("sig=abc", str(ctx.exception))

    def test_versi_sdk_terpasang_sama_dengan_pin_requirements(self):
        """requirements.txt mem-PIN persis; lingkungan yang menyimpang (mis. 0.12.x) tidak boleh lolos diam-diam."""
        pin = re.search(r"^vercel==(\S+)", (BASE_DIR / "requirements.txt").read_text(encoding="utf-8"), re.M)
        self.assertIsNotNone(pin, "vercel harus di-pin persis (==) di requirements.txt")
        self.assertEqual(importlib.metadata.version("vercel"), pin.group(1))


class SdkTidakKompatibelTests(SimpleTestCase):
    """SDK yang API-nya berubah (BlobClient hilang) harus berakhir sebagai OSError terkendali, bukan exception mentah."""

    def test_blobclient_hilang_menjadi_OSError(self):
        modul = types.ModuleType("vercel.blob")  # tanpa BlobClient, seperti vercel 0.12.x
        with mock.patch.dict(sys.modules, {"vercel": types.ModuleType("vercel"), "vercel.blob": modul}):
            adapter = storage.PenyimpananBlobPrivat()
            with self.assertRaises(OSError) as ctx:
                adapter.open("generated_pdf/a.pdf")
            self.assertNotIsInstance(ctx.exception, FileNotFoundError)
            self.assertIn("ImportError", str(ctx.exception))
            with self.assertRaises(OSError):
                adapter.save("generated_pdf/a.pdf", ContentFile(b"x"))


class AlurExportBlobTests(ExportBase):
    """Export PDF resmi + PDF bertanda tangan sepenuhnya di atas Blob palsu."""

    def setUp(self):
        super().setUp()
        self.store, self.adapter = pasang_blob_palsu(self)
        self.lengkapi()

    def blob(self, awalan):
        return sorted(n for n in self.store.objek if n.startswith(awalan + "/"))

    def test_generate_tersimpan_di_blob_dengan_path_uuid_dan_bisa_diunduh(self):
        export = self.export()
        self.assertRegex(export.file.name, UUID_PDF)
        self.assertEqual(self.blob("generated_pdf"), [export.file.name])
        self.assertEqual(len(self.blob("daftar_dokter")), 1)  # dokumen upload SDM juga lewat Blob, bukan filesystem
        self.assertEqual(self.file_generated(), [])  # tidak ada file di filesystem
        self.assertEqual(self.store.tipe[export.file.name], "application/pdf")
        response = self.client.get(reverse("export_pdf:unduh", args=[self.kredensial.pk, export.versi]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), self.store.objek[export.file.name])
        self.assertTrue(response["Cache-Control"].startswith("no-store"))
        self.assertNotIn("blob.example", str(response.headers))  # tidak ada URL Blob yang bocor

    def test_pdf_bertanda_tangan_alur_penuh(self):
        export = self.export()
        isi = pdf_kosong(4)
        response = self.upload_ttd(berkas=SimpleUploadedFile("scan.pdf", isi, content_type="application/pdf"))
        self.assertEqual(response.status_code, 302)
        ttd = PDFBertandaTangan.objects.get(export=export)
        self.assertRegex(ttd.file.name, r"^signed_pdf/[0-9a-f]{32}\.pdf$")
        self.assertEqual(self.store.objek[ttd.file.name], isi)
        self.assertEqual(self.file_signed(), [])
        unduh = self.client.get(reverse("export_pdf:unduh_ttd", args=[self.kredensial.pk, 1, ttd.revisi]))
        self.assertEqual(unduh.status_code, 200)
        self.assertEqual(b"".join(unduh.streaming_content), isi)

    def test_unduh_tanpa_login_bisa_dan_blob_tetap_private(self):
        export = self.export()
        self.client.logout()
        response = self.client.get(reverse("export_pdf:unduh", args=[self.kredensial.pk, export.versi]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), self.store.objek[export.file.name])
        # Aplikasi yang membaca Blob dan mengirim response; URL/token Blob tidak bocor ke klien.
        self.assertNotIn("Location", response)
        self.assertNotIn("blob", response["Content-Disposition"].lower())
        self.assertEqual(response["Cache-Control"], "no-store, private")

    def test_file_hilang_di_blob_menjadi_404(self):
        export = self.export()
        self.store.objek.clear()
        response = self.client.get(reverse("export_pdf:unduh", args=[self.kredensial.pk, export.versi]))
        self.assertEqual(response.status_code, 404)

    def test_blob_down_saat_generate_tidak_membuat_baris(self):
        self.store.gagal = {"put": BlobError("down")}
        response = self.generate()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ExportPDF.objects.count(), 0)
        self.assertEqual(self.blob("generated_pdf"), [])

    def test_gagal_simpan_baris_membersihkan_blob(self):
        with mock.patch.object(ExportPDF.objects, "create", side_effect=IntegrityError("bentrok")):
            self.generate()
        self.assertEqual(ExportPDF.objects.count(), 0)
        self.assertEqual(self.blob("generated_pdf"), [])  # tidak ada blob yatim

    def test_gagal_bersih_blob_tidak_menutupi_galat_asli(self):
        self.store.gagal = {"delete": BlobError("delete gagal")}
        with mock.patch.object(ExportPDF.objects, "create", side_effect=IntegrityError("bentrok")):
            response = self.generate()
        self.assertEqual(response.status_code, 302)  # tetap penolakan ramah, bukan 500
        self.assertEqual(ExportPDF.objects.count(), 0)

    def test_blob_down_saat_upload_ttd_tidak_membuat_baris(self):
        self.export()
        self.store.gagal = {"put": BlobError("down")}
        response = self.upload_ttd()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(PDFBertandaTangan.objects.count(), 0)


class DokumenUploadBlobTests(TestCase):
    """Upload dokumen (storage `Dokumen.file`) lewat Blob palsu; nama logis tetap `<subfolder>/<uuid>.<ext>`."""

    def test_nama_internal_tetap_uuid(self):
        self.assertRegex(storage.nama_file_internal("legalitas", "pdf"), r"^legalitas/[0-9a-f]{32}\.pdf$")

    def test_bytesio_dan_contentfile_tersimpan(self):
        store = PenyimpananPalsu()
        adapter = storage.PenyimpananBlobPrivat(pabrik_klien=store.klien)
        nama = adapter.save(storage.nama_file_internal("daftar_dokter", "pdf"), ContentFile(io.BytesIO(b"abc").getvalue()))
        self.assertRegex(nama, r"^daftar_dokter/[0-9a-f]{32}\.pdf$")
        self.assertEqual(store.objek[nama], b"abc")
