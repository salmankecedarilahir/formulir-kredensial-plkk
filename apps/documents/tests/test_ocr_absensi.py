"""Skenario presentasi: dokumen ABSENSI (daftar hadir) diunggah lalu diperiksa dengan OCR.

Absensi bukan jenis dokumen yang didukung (hanya Izin Operasional, SIP, Daftar Dokter Aktif, Rekap SIP Dokter), jadi
yang diuji adalah kejujuran hasil: (1) teks terbaca atau tidak, (2) data utama jenis dokumen ditemukan atau tidak,
(3) verifikasi tetap menunggu konfirmasi admin. Setiap penyebab gagal harus dapat dibedakan pengguna. Semua data
fiktif; dokumen dibuat di memori; storage temporary.
"""

import importlib.util
from datetime import timedelta
from pathlib import Path
from unittest import mock, skipUnless

from django.conf import settings
from django.test import tag
from django.utils import timezone

from apps.documents import services
from apps.documents.models import Dokumen, HasilEkstraksi, JenisDokumen, StatusEkstraksi, StatusProses, StatusVerifikasi
from apps.documents.tests.fixtures import (
    KATA_ABSENSI,
    EkstraktorPalsu,
    absensi_gambar,
    absensi_scan_pdf,
    teks_izin,
    unggah,
)
from apps.documents.tests.test_views import DokumenViewTestBase, pesan
from apps.documents.tests.test_workflow import WorkflowTestBase
from apps.ocr.engines import EngineTidakTersedia
from apps.ocr.pipeline import EkstraktorLokal, HasilMentah
from apps.ocr.tests.test_engines import tesseract_tersedia
from apps.sdm.tests.test_jumlah import JumlahTestBase

TEKS_ABSENSI = (
    "DAFTAR HADIR\n"
    "Sosialisasi Kredensialing Fasilitas Kesehatan\n"
    "Hari/Tanggal : Selasa, 14 Oktober 2026\n"
    "No Nama Jabatan Kehadiran Paraf\n"
    "1 Andi Contoh Staf Kepesertaan Hadir\n"
    "2 Rina Fiktif Kepala Bidang Hadir\n"
)


class EkstraktorDenganCatatan(EkstraktorPalsu):
    def ekstrak(self, path, tipe_file, *, paksa_ocr=False):
        return HasilMentah(self.teks, "OCR_LOKAL", "palsu 1.0", 80.0, 2, "Batas waktu OCR server (35 detik) tercapai.")


class KategoriHasilEkstraksiTests(WorkflowTestBase):
    """Penyebab gagal disimpan di HasilEkstraksi.pesan dengan awalan yang membedakan kategori."""

    def test_ocr_tidak_tersedia(self):
        self.ekstraksi_gagal("Paket tesserocr belum terpasang (uji).")
        hasil = services.proses_ekstraksi(self.upload())
        self.assertEqual(hasil.pesan, f"{services.JUDUL_OCR_TIDAK_TERSEDIA} Paket tesserocr belum terpasang (uji).")

    def test_gagal_teknis(self):
        self.ekstraksi_error()
        hasil = services.proses_ekstraksi(self.upload())
        self.assertTrue(hasil.pesan.startswith(services.JUDUL_EKSTRAKSI_GAGAL))
        self.assertIn("PDF tidak dapat dibaca (uji).", hasil.pesan)

    def test_file_hilang_dari_storage(self):
        dokumen = self.upload()
        # Storage tanpa path lokal (Blob) melempar FileNotFoundError saat file disalin untuk OCR.
        with mock.patch("apps.documents.services.berkas_lokal", side_effect=FileNotFoundError("blob tidak ada")):
            hasil = services.proses_ekstraksi(dokumen)
        self.assertEqual(hasil.pesan, services.PESAN_FILE_TIDAK_ADA)

    def test_file_valid_tetapi_teks_tidak_terbaca(self):
        self.ekstraktor = EkstraktorPalsu(teks=" \n ", metode="OCR_LOKAL")
        hasil = services.proses_ekstraksi(self.upload())
        self.assertEqual((hasil.status, hasil.metode), (StatusEkstraksi.GAGAL, "OCR_LOKAL"))
        self.assertEqual(hasil.pesan, services.PESAN_TEKS_TIDAK_TERBACA)
        self.assertEqual(hasil.field_terparsing, {})  # tidak ada data karangan

    def test_galat_tak_terduga_tetap_berpesan_jelas(self):
        self.ekstraktor = EkstraktorPalsu(galat=MemoryError())
        hasil = services.proses_ekstraksi(self.upload())
        self.assertEqual(hasil.status, StatusEkstraksi.GAGAL)
        self.assertIn("galat tak terduga saat ekstraksi (MemoryError)", hasil.pesan)

    def test_catatan_hasil_parsial_disimpan(self):
        self.ekstraktor = EkstraktorDenganCatatan(teks=teks_izin())
        hasil = services.proses_ekstraksi(self.upload())
        self.assertEqual(hasil.status, StatusEkstraksi.BERHASIL)
        self.assertEqual(hasil.pesan, "Batas waktu OCR server (35 detik) tercapai.")
        self.assertEqual(hasil.jumlah_halaman, 2)


class PesanTigaTahapTests(WorkflowTestBase):
    """Teks terbaca != jenis dokumen dikenali != terverifikasi."""

    def test_absensi_di_slot_izin_terbaca_tetapi_tidak_dapat_diverifikasi(self):
        self.ekstraktor = EkstraktorPalsu(teks=TEKS_ABSENSI, metode="OCR_LOKAL")
        dokumen = self.upload()
        hasil = services.proses_ekstraksi(dokumen)

        self.assertEqual(hasil.status, StatusEkstraksi.BERHASIL)  # (1) teks terbaca
        self.assertFalse(services.data_utama_ditemukan(hasil))  # (2) data Izin Operasional tidak ditemukan
        level, teks = services.pesan_hasil_ekstraksi(dokumen, hasil)
        self.assertEqual(level, "warning")
        self.assertIn("Teks berhasil dibaca, tetapi data utama Surat Izin Operasional", teks)
        self.assertIn("belum dapat diverifikasi", teks)
        dokumen.refresh_from_db()
        self.assertEqual(dokumen.status_verifikasi, StatusVerifikasi.NEEDS_REVIEW)  # (3) tidak terverifikasi otomatis

    def test_izin_valid_terbaca_tetapi_tetap_menunggu_konfirmasi(self):
        dokumen = self.upload()
        hasil = services.proses_ekstraksi(dokumen)
        self.assertTrue(services.data_utama_ditemukan(hasil))
        level, teks = services.pesan_hasil_ekstraksi(dokumen, hasil)
        self.assertEqual(level, "success")
        self.assertIn("Dokumen BELUM terverifikasi", teks)
        dokumen.refresh_from_db()
        self.assertEqual(dokumen.status_verifikasi, StatusVerifikasi.NEEDS_REVIEW)

    def test_gagal_tidak_pernah_berupa_sukses(self):
        self.ekstraksi_gagal("Engine uji tidak tersedia.")
        dokumen = self.upload()
        level, teks = services.pesan_hasil_ekstraksi(dokumen, services.proses_ekstraksi(dokumen))
        self.assertEqual(level, "warning")
        self.assertTrue(teks.startswith(services.JUDUL_OCR_TIDAK_TERSEDIA))
        self.assertIn("diisi secara manual", teks)


class ProsesTerputusTests(WorkflowTestBase):
    def tandai_processing(self, dokumen, menit_lalu):
        Dokumen.objects.filter(pk=dokumen.pk).update(
            status_proses=StatusProses.PROCESSING, updated_at=timezone.now() - timedelta(minutes=menit_lalu)
        )
        dokumen.refresh_from_db()
        return dokumen

    def test_processing_baru_dianggap_berjalan_yang_lama_terputus(self):
        dokumen = self.upload()
        self.assertTrue(services.sedang_diproses(self.tandai_processing(dokumen, 0)))
        self.assertFalse(services.sedang_diproses(self.tandai_processing(dokumen, 6)))
        dokumen.status_proses = StatusProses.FAILED
        self.assertFalse(services.sedang_diproses(dokumen))

    def test_processing_terputus_dapat_diproses_ulang_sampai_selesai(self):
        dokumen = self.tandai_processing(self.upload(), 10)
        hasil = services.proses_ekstraksi(dokumen)
        dokumen.refresh_from_db()
        self.assertEqual((hasil.status, dokumen.status_proses), (StatusEkstraksi.BERHASIL, StatusProses.EXTRACTED))


class AbsensiLegalitasViewTests(DokumenViewTestBase):
    def test_upload_absensi_pesan_dan_kartu_memisahkan_baca_kenali_verifikasi(self):
        self.ekstraktor = EkstraktorPalsu(teks=TEKS_ABSENSI, metode="OCR_LOKAL", engine="palsu 1.0", confidence=88.0)

        response = self.upload("sip", berkas=unggah("absensi.png", absensi_gambar("PNG", dpi=40)), follow=True)

        dokumen = self.dokumen_terakhir(JenisDokumen.SIP)
        self.assertEqual(len(pesan(response)), 1)
        self.assertIn("File berhasil diupload dan teks berhasil dibaca, tetapi data utama Surat Izin Praktik", pesan(response)[0])
        self.assertContains(response, "tetapi nomor dan tanggal berakhir tidak ditemukan")
        self.assertContains(response, "DAFTAR HADIR")  # teks mentah yang benar-benar terbaca ditampilkan
        self.assertNotContains(response, "Data dokumen berhasil dikonfirmasi")
        self.assertEqual(dokumen.status_verifikasi, StatusVerifikasi.NEEDS_REVIEW)

    def test_ocr_tidak_tersedia_tampil_sebagai_alasan_utama(self):
        self.ekstraksi_gagal("OCR uji tidak tersedia.")
        response = self.upload(berkas=unggah("absensi.jpg", absensi_gambar("JPEG", dpi=40)), follow=True)
        self.assertContains(response, f"<strong>{services.JUDUL_OCR_TIDAK_TERSEDIA} OCR uji tidak tersedia.</strong>")
        self.assertNotContains(response, "teks berhasil")

    def test_proses_ulang_teks_tidak_terbaca(self):
        self.upload()
        dokumen = self.dokumen_terakhir()
        self.ekstraktor = EkstraktorPalsu(teks="", metode="OCR_LOKAL")
        response = self.client.post(self.url("proses", dokumen.pk), {"paksa_ocr": "1"}, follow=True)
        self.assertEqual(pesan(response)[-1], f"{services.PESAN_TEKS_TIDAK_TERBACA} Data dokumen dapat diisi secara manual dari dokumen asli.")

    def test_form_upload_membawa_batas_ukuran_untuk_browser(self):
        response = self.client.get(self.url_legalitas)
        # Upload Izin Operasional, SIP, dan bukti NPWP / BPJS Ketenagakerjaan.
        self.assertContains(response, f'data-maks-byte="{settings.DOKUMEN_UKURAN_MAKS_BYTE}"', count=4)
        self.assertContains(response, "js/batas_upload.js")


class RekapSipTerputusTests(JumlahTestBase):
    def test_baca_kembali_diizinkan_bila_proses_terputus(self):
        # Tombol "Baca teks otomatis" tidak lagi ditampilkan (rekap dibaca per baris); endpoint dan aturannya tetap.
        from apps.sdm.views import _panel_rekap

        dokumen = self.upload_rekap()
        Dokumen.objects.filter(pk=dokumen.pk).update(status_proses=StatusProses.PROCESSING, updated_at=timezone.now())
        self.assertFalse(_panel_rekap(Dokumen.objects.get(pk=dokumen.pk))["bisa_baca"])
        Dokumen.objects.filter(pk=dokumen.pk).update(updated_at=timezone.now() - timedelta(minutes=10))
        self.assertTrue(_panel_rekap(Dokumen.objects.get(pk=dokumen.pk))["bisa_baca"])

    def test_pesan_gagal_menyebut_penyebab(self):
        dokumen = self.upload_rekap()
        self.ekstraktor = EkstraktorPalsu(galat=EngineTidakTersedia("uji"))
        response = self.client.post(self.u("baca_teks_rekap_sip", dokumen.pk), follow=True)
        self.assertIn(f"Teks tidak terbaca otomatis: {services.JUDUL_OCR_TIDAK_TERSEDIA} uji", " ".join(pesan(response)))


def engine_ocr_tersedia():
    """Engine sesuai settings.OCR_ENGINE benar-benar terpasang (tesserocr di Linux/Vercel, program tesseract lokal)."""
    if settings.OCR_ENGINE == "tesserocr":
        return importlib.util.find_spec("tesserocr") is not None and Path(settings.OCR_TESSDATA_DIR).is_dir()
    return tesseract_tersedia()


@tag("ocr_engine")
@skipUnless(engine_ocr_tersedia(), "Engine OCR sesuai settings tidak terpasang (test absensi end-to-end dilewati)")
class AbsensiOcrNyataTests(DokumenViewTestBase):
    """Upload -> storage -> OCR SUNGGUHAN (engine settings) -> HasilEkstraksi -> halaman; tanpa ekstraktor palsu."""

    def setUp(self):
        super().setUp()
        self.ekstraktor = EkstraktorLokal()

    def assertKataTerbaca(self, teks, minimal=0.9):  # noqa: N802
        terbaca = [k for k in KATA_ABSENSI if k.lower() in teks.lower()]
        self.assertGreaterEqual(len(terbaca) / len(KATA_ABSENSI), minimal, f"terbaca {terbaca}")

    def test_pdf_scan_absensi_dua_halaman_terbaca_dan_tampil(self):
        response = self.upload("sip", berkas=unggah("absensi-scan.pdf", absensi_scan_pdf(2), "application/pdf"), follow=True)

        hasil = HasilEkstraksi.objects.get(dokumen=self.dokumen_terakhir(JenisDokumen.SIP))
        self.assertEqual((hasil.status, hasil.metode, hasil.jumlah_halaman), (StatusEkstraksi.BERHASIL, "OCR_LOKAL", 2))
        self.assertKataTerbaca(hasil.teks_mentah)
        self.assertIn("teks berhasil dibaca, tetapi data utama Surat Izin Praktik", pesan(response)[0])
        self.assertContains(response, "Halaman 2 dari 2")  # teks halaman kedua tampil di halaman web
        self.assertContains(response, hasil.engine)

    def test_foto_absensi_jpg_miring_berkualitas_rendah(self):
        isi = absensi_gambar("JPEG", dpi=130, miring=2.5, kualitas=35)
        self.upload(berkas=unggah("absensi-foto.jpg", isi, "image/jpeg"))
        hasil = HasilEkstraksi.objects.get(dokumen=self.dokumen_terakhir())
        self.assertEqual(hasil.status, StatusEkstraksi.BERHASIL)
        self.assertKataTerbaca(hasil.teks_mentah, minimal=0.8)

    def test_png_kosong_valid_tetapi_tidak_terbaca(self):
        from apps.documents.tests.fixtures import gambar

        response = self.upload(berkas=unggah("kosong.png", gambar("PNG", ukuran=(1000, 1400))), follow=True)
        hasil = HasilEkstraksi.objects.get(dokumen=self.dokumen_terakhir())
        self.assertEqual((hasil.status, hasil.pesan), (StatusEkstraksi.GAGAL, services.PESAN_TEKS_TIDAK_TERBACA))
        self.assertEqual(hasil.teks_mentah, "")
        self.assertIn(services.PESAN_TEKS_TIDAK_TERBACA, pesan(response)[0])
