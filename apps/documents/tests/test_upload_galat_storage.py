"""Upload dokumen legalitas / Rekap SIP saat storage gagal, dan jalur sukses penuh (upload -> storage -> baris -> ekstraksi).

Regresi bug nyata: upload Surat Izin Operasional menjawab "Server Error (500)". Penyebab (log runtime Production): storage Blob
gagal menulis (OSError dari adapter) pada `upload_dokumen` -> tidak ditangkap oleh view -> HTTP 500, padahal belum ada file
maupun baris yang tersimpan. Kini kegagalan menulis menjadi pesan jelas di halaman (redirect), tanpa file/baris yatim dan
tanpa membocorkan detail internal. Galat database yang tidak terduga tetap 500 (sengaja: bukan galat storage).
"""

from unittest import mock

from django.db import IntegrityError
from django.urls import reverse

from apps.documents import services
from apps.documents.models import Dokumen, HasilEkstraksi, JenisDokumen, StatusEkstraksi, StatusProses
from apps.kredensial.models import StatusKredensial
from apps.ocr.pipeline import EkstraktorLokal
from apps.sdm.tests.test_jumlah import unggah_rekap

from .blob_palsu import BlobError, pasang_blob_palsu
from .fixtures import pdf_tanpa_teks, teks_izin, unggah, unggah_pdf
from .test_workflow import WorkflowTestBase

RAHASIA = "vercel_blob_rw_TOKEN_RAHASIA_123"


def pesan(response):
    return [str(m) for m in response.context["messages"]]


class UploadStorageGagalTests(WorkflowTestBase):
    def setUp(self):
        super().setUp()
        self.store, self.adapter = pasang_blob_palsu(self)
        self.store.gagal = {"put": BlobError(f"401 token {RAHASIA} https://store.private.blob.example/x?sig=abc")}
        self.url_izin = reverse("documents:upload", args=[self.kredensial.pk, "izin-operasional"])
        self.url_legalitas = reverse("kredensial:legalitas", args=[self.kredensial.pk])

    def assertTidakAdaYatim(self):
        self.assertEqual(Dokumen.objects.count(), 0)
        self.assertEqual(self.store.objek, {})

    def test_service_storage_gagal_menjadi_DokumenError_bukan_OSError(self):
        with self.assertLogs("apps.documents.services", level="ERROR") as log:
            with self.assertRaises(services.DokumenError) as ctx:
                self.upload()
        self.assertEqual(str(ctx.exception), services.PESAN_STORAGE_UPLOAD_GAGAL)
        self.assertIsNone(ctx.exception.__cause__)  # galat asli (token/URL) tidak ikut terbawa
        self.assertNotIn(RAHASIA, "".join(log.output))
        self.assertIn("OSError", "".join(log.output))  # hanya nama kelas galat yang dicatat
        self.assertTidakAdaYatim()

    def test_view_upload_izin_storage_gagal_redirect_dengan_pesan_bukan_500(self):
        response = self.client.post(self.url_izin, {"izin-berkas": unggah_pdf()}, follow=True)

        self.assertEqual(response.redirect_chain, [(self.url_legalitas, 302)])
        self.assertEqual(response.status_code, 200)
        self.assertIn(services.PESAN_STORAGE_UPLOAD_GAGAL, pesan(response))
        isi = response.content.decode() + "".join(pesan(response))
        self.assertNotIn(RAHASIA, isi)
        self.assertNotIn("sig=abc", isi)
        self.assertNotIn("blob.example", isi)
        self.assertTidakAdaYatim()
        self.assertEqual(self.kredensial.__class__.objects.get(pk=self.kredensial.pk).status, StatusKredensial.DRAFT)  # status tidak berubah

    def test_view_ganti_dokumen_storage_gagal_dokumen_lama_tetap_current(self):
        self.store.gagal = {}
        lama = self.upload()
        self.store.gagal = {"put": BlobError("down")}
        url = reverse("documents:ganti", args=[self.kredensial.pk, lama.pk])

        response = self.client.post(url, {f"ganti{lama.pk}-berkas": unggah_pdf("baru.pdf", "baru")}, follow=True)

        self.assertIn(services.PESAN_STORAGE_UPLOAD_GAGAL, pesan(response))
        lama.refresh_from_db()
        self.assertTrue(lama.is_current)  # dokumen lama tidak digantikan bila file baru gagal disimpan
        self.assertEqual(Dokumen.objects.count(), 1)

    def test_view_rekap_sip_storage_gagal_redirect_dengan_pesan_bukan_500(self):
        url = reverse("sdm:upload_rekap_sip", args=[self.kredensial.pk])

        response = self.client.post(url, {"rekap-berkas": unggah_rekap()}, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn(services.PESAN_STORAGE_UPLOAD_GAGAL, pesan(response))
        self.assertTidakAdaYatim()

    def test_pulih_setelah_storage_normal_kembali(self):
        self.client.post(self.url_izin, {"izin-berkas": unggah_pdf()})
        self.assertEqual(Dokumen.objects.count(), 0)
        self.store.gagal = {}
        response = self.client.post(self.url_izin, {"izin-berkas": unggah_pdf()})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Dokumen.objects.count(), 1)

    def test_filesystem_oserror_juga_menjadi_pesan_bukan_500(self):
        """Backend filesystem (lokal): disk penuh/izin ditolak (OSError) mendapat perlakuan sama."""
        from apps.documents import storage

        with mock.patch.object(storage.PenyimpananBlobPrivat, "_save", side_effect=OSError(28, "No space left on device")):
            response = self.client.post(self.url_izin, {"izin-berkas": unggah_pdf()}, follow=True)
        self.assertIn(services.PESAN_STORAGE_UPLOAD_GAGAL, pesan(response))
        self.assertNotIn("No space left", response.content.decode())


class UploadBersihkanFileYatimTests(WorkflowTestBase):
    """Baris database gagal dibuat setelah file tersimpan: file dibersihkan; gagal membersihkan tidak menutupi galat asli."""

    def setUp(self):
        super().setUp()
        self.store, self.adapter = pasang_blob_palsu(self)

    def test_integrity_error_membersihkan_file(self):
        with mock.patch.object(Dokumen.objects, "create", side_effect=IntegrityError("bentrok")):
            with self.assertRaisesMessage(services.DokumenError, "sedang diubah bersamaan"):
                self.upload()
        self.assertEqual(self.store.objek, {})

    def test_gagal_menghapus_file_tidak_menutupi_galat_asli(self):
        self.store.gagal = {"delete": BlobError("hapus gagal")}
        with mock.patch.object(Dokumen.objects, "create", side_effect=IntegrityError("bentrok")):
            with self.assertLogs("apps.documents.services", level="ERROR") as log:
                with self.assertRaisesMessage(services.DokumenError, "sedang diubah bersamaan"):  # bukan OSError dari delete
                    self.upload()
        self.assertEqual(len(self.store.objek), 1)  # file yatim tak dapat dihapus: dicatat di log agar dapat dibersihkan
        self.assertIn("yatim", "".join(log.output))

    def test_galat_database_tak_terduga_tetap_diteruskan(self):
        """Bukan galat storage: tetap exception (HTTP 500 di view), tetapi file dibersihkan."""
        from django.db.utils import OperationalError

        with mock.patch.object(Dokumen.objects, "create", side_effect=OperationalError("koneksi putus")):
            with self.assertRaises(OperationalError):
                self.upload()
        self.assertEqual(self.store.objek, {})


class UploadJalurSuksesTests(WorkflowTestBase):
    """Jalur nyata tanpa 500: upload -> storage -> baris Dokumen -> ekstraksi (ekstraktor NYATA) -> halaman Legalitas."""

    def setUp(self):
        super().setUp()
        self.store, _ = pasang_blob_palsu(self)
        self.url_izin = reverse("documents:upload", args=[self.kredensial.pk, "izin-operasional"])
        self.url_legalitas = reverse("kredensial:legalitas", args=[self.kredensial.pk])

    def post(self, nama, isi, tipe="application/pdf"):
        """Upload lewat view dengan pipeline ekstraksi NYATA (pypdf; OCR mati seperti deployment demo), bukan ekstraktor palsu."""
        with self.settings(OCR_DINONAKTIFKAN=True):
            self.ekstraktor = EkstraktorLokal()  # dibuat di bawah override agar engine OCR = OcrDinonaktifkan
            return self.client.post(self.url_izin, {"izin-berkas": unggah(nama, isi, tipe)}, follow=True)

    def test_pdf_digital_text_layer_berhasil_diekstraksi(self):
        from .fixtures import pdf_teks

        isi = pdf_teks(*teks_izin().splitlines())
        response = self.post("izin.pdf", isi)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain[0][1], 302)
        dokumen = Dokumen.objects.get()
        self.assertEqual(dokumen.jenis, JenisDokumen.IZIN_OPERASIONAL)
        self.assertIn(dokumen.file.name, self.store.objek)  # file ada di storage
        self.assertEqual(self.store.objek[dokumen.file.name], isi)  # byte tidak berubah
        hasil = HasilEkstraksi.objects.get(dokumen=dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.BERHASIL)
        self.assertIn("503/0001/IO/UJI/2025", hasil.teks_mentah)
        self.assertEqual(dokumen.status_proses, StatusProses.EXTRACTED)
        self.assertTrue(any("teks berhasil diekstraksi" in m for m in pesan(response)))

    def test_pdf_scan_ocr_nonaktif_fallback_manual_bukan_500(self):
        response = self.post("scan.pdf", pdf_tanpa_teks())

        self.assertEqual(response.status_code, 200)
        dokumen = Dokumen.objects.get()
        hasil = HasilEkstraksi.objects.get(dokumen=dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.GAGAL)
        self.assertIn("OCR otomatis tidak tersedia", hasil.pesan)
        self.assertEqual(dokumen.status_proses, StatusProses.FAILED)
        self.assertTrue(any("OCR" in m for m in pesan(response)))  # pesan fallback jelas bagi admin
        self.assertContains(response, "Konfirmasi")  # form isi manual tersedia

    def test_gambar_ocr_nonaktif_fallback_manual_bukan_500(self):
        from .fixtures import gambar

        response = self.post("scan.png", gambar("PNG"), "image/png")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(HasilEkstraksi.objects.get().status, StatusEkstraksi.GAGAL)

    def test_pdf_digital_dengan_nul_tetap_berhasil(self):
        from .fixtures import pdf_teks

        isi = pdf_teks("SURAT IZIN OPERASIONAL abc\x00def", "NOMOR : 503/0001/IO/UJI/2025")
        response = self.post("izin-nul.pdf", isi)
        self.assertEqual(response.status_code, 200)
        hasil = HasilEkstraksi.objects.get()
        self.assertEqual(hasil.status, StatusEkstraksi.BERHASIL)
        self.assertNotIn("\x00", hasil.teks_mentah)

    def test_file_rusak_ditolak_validasi_tanpa_menyentuh_storage(self):
        with self.settings(OCR_DINONAKTIFKAN=True):
            response = self.post("rusak.pdf", b"%PDF-1.4\ngarbage")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Dokumen.objects.count(), 0)
        self.assertEqual([op for op, _ in self.store.panggilan if op == "put"], [])
