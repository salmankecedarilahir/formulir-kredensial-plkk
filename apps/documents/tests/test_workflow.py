"""Workflow dokumen di layer service: upload -> ekstraksi -> koreksi -> konfirmasi.

Semua file sintetis, storage temporary, ekstraktor palsu, tanggal hari ini tetap (HARI_INI).
"""

import os
from datetime import date, timedelta
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.documents import services
from apps.documents.masa_berlaku import StatusBerlaku, status_berlaku
from apps.documents.models import (
    Dokumen,
    HasilEkstraksi,
    JenisDokumen,
    MetodeEkstraksi,
    StatusDokumen,
    StatusEkstraksi,
    StatusProses,
    StatusVerifikasi,
    VerifikasiDokumen,
)
from apps.kredensial.models import Kredensial, StatusKredensial
from apps.ocr.pipeline import EkstraktorLokal

from .fixtures import HARI_INI, DokumenTestMixin, EkstraktorPalsu, gambar, teks_izin, teks_sip, unggah, unggah_pdf

IZIN = JenisDokumen.IZIN_OPERASIONAL
SIP = JenisDokumen.SIP


class WorkflowTestBase(DokumenTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.kredensial = self.buat_kredensial()

    def upload(self, jenis=IZIN, berkas=None, kredensial=None, **kwargs):
        return services.upload_dokumen(
            kredensial=kredensial or self.kredensial,
            jenis=jenis,
            berkas=berkas or unggah_pdf(),
            oleh=self.admin,
            **kwargs,
        )

    def path_file(self, dokumen):
        return Path(self.media_root) / dokumen.file.name

    def data_izin(self, **ubah):
        data = {
            "nomor": "503/0001/IO/UJI/2025",
            "tanggal_terbit": date(2024, 12, 2),
            "tanggal_mulai_berlaku": date(2025, 1, 1),
            "tanggal_berakhir": date(2030, 12, 31),
        }
        data.update(ubah)
        return data


class MasaBerlakuTests(TestCase):
    def test_aturan_tanggal_berakhir_terhadap_hari_ini(self):
        acuan = date(2026, 10, 7)
        for berakhir, harapan in (
            (acuan + timedelta(days=1), StatusBerlaku.BERLAKU),
            (acuan, StatusBerlaku.BERLAKU),  # berlaku sampai akhir hari
            (acuan - timedelta(days=1), StatusBerlaku.EXPIRED),
        ):
            with self.subTest(berakhir=berakhir):
                self.assertEqual(status_berlaku(berakhir, terverifikasi=True, tanggal_acuan=acuan), harapan)

    def test_belum_terverifikasi_atau_tanpa_tanggal_tidak_ditebak(self):
        acuan = date(2026, 10, 7)
        self.assertEqual(
            status_berlaku(date(2030, 1, 1), terverifikasi=False, tanggal_acuan=acuan), StatusBerlaku.BELUM_DIPASTIKAN
        )
        self.assertEqual(status_berlaku(None, terverifikasi=True, tanggal_acuan=acuan), StatusBerlaku.BELUM_DIPASTIKAN)
        self.assertEqual(
            status_berlaku(None, tanpa_tanggal_berakhir=True, terverifikasi=True, tanggal_acuan=acuan),
            StatusBerlaku.BERLAKU,
        )


class UploadTests(WorkflowTestBase):
    def test_izin_tersimpan_ke_kredensial_yang_benar_dengan_nama_internal_uuid(self):
        lain = self.buat_kredensial(faskes=self.buat_faskes("K002", "RS Beta"))

        dokumen = self.upload(berkas=unggah("../../Izin Operasional <RS>.pdf", unggah_pdf().read()))

        self.assertEqual(dokumen.kredensial, self.kredensial)
        self.assertEqual(lain.dokumen.count(), 0)
        self.assertEqual(dokumen.jenis, IZIN)
        self.assertEqual(dokumen.nama_file_asli, "Izin Operasional <RS>.pdf")
        self.assertRegex(dokumen.file.name, r"^legalitas/izin_operasional/[0-9a-f]{32}\.pdf$")
        self.assertNotIn("Izin", dokumen.file.name)
        path = self.path_file(dokumen)
        self.assertTrue(path.is_file())
        self.assertTrue(str(path.resolve()).startswith(str(Path(self.media_root).resolve())))
        self.assertEqual((dokumen.status_proses, dokumen.status_verifikasi), (StatusProses.UPLOADED, StatusVerifikasi.NEEDS_REVIEW))
        self.assertEqual((dokumen.diupload_oleh, dokumen.is_current), (self.admin, True))
        self.assertEqual(dokumen.ukuran_byte, path.stat().st_size)

    def test_sip_tersimpan_ke_kredensial_yang_benar_dan_boleh_lebih_dari_satu(self):
        sip1 = self.upload(SIP, unggah("sip-a.png", gambar("PNG")))
        sip2 = self.upload(SIP, unggah("sip-b.jpg", gambar("JPEG")))

        self.assertEqual([sip1.kredensial, sip2.kredensial], [self.kredensial, self.kredensial])
        self.assertRegex(sip1.file.name, r"^legalitas/sip/[0-9a-f]{32}\.png$")
        self.assertRegex(sip2.file.name, r"^legalitas/sip/[0-9a-f]{32}\.jpg$")
        self.assertEqual(Dokumen.objects.filter(kredensial=self.kredensial, jenis=SIP, is_current=True).count(), 2)

    def test_file_invalid_tidak_menulis_apa_pun(self):
        with self.assertRaises(ValidationError):
            self.upload(berkas=unggah("palsu.pdf", b"<html></html>"))
        self.assertEqual(Dokumen.objects.count(), 0)
        self.assertEqual(list(Path(self.media_root).rglob("*.*")), [])

    def test_kegagalan_database_tidak_meninggalkan_file_yatim(self):
        from unittest import mock

        with mock.patch.object(Dokumen.objects, "create", side_effect=RuntimeError("db mati")):
            with self.assertRaises(RuntimeError):
                self.upload()
        self.assertEqual(list(Path(self.media_root).rglob("*.pdf")), [])

    def test_upload_ulang_izin_tidak_menghapus_histori(self):
        lama = self.upload(berkas=unggah_pdf("izin-lama.pdf"))
        services.proses_ekstraksi(lama)
        services.konfirmasi_dokumen(lama, self.data_izin(), oleh=self.admin)

        baru = self.upload(berkas=unggah_pdf("izin-baru.pdf"))

        lama.refresh_from_db()
        self.assertFalse(lama.is_current)
        self.assertIsNotNone(lama.diganti_pada)
        self.assertTrue(self.path_file(lama).is_file())  # file lama tetap ada
        self.assertEqual(lama.verifikasi.count(), 1)  # data verifikasi lama tetap ada
        self.assertEqual(lama.hasil_ekstraksi.count(), 1)
        self.assertTrue(baru.is_current)
        self.assertEqual(baru.menggantikan, lama)
        self.assertNotEqual(baru.file.name, lama.file.name)
        self.assertEqual(Dokumen.objects.filter(kredensial=self.kredensial, jenis=IZIN).count(), 2)

    def test_ganti_sip_tertentu_hanya_menonaktifkan_sip_tersebut(self):
        sip_a = self.upload(SIP)
        sip_b = self.upload(SIP)

        pengganti = self.upload(SIP, menggantikan=sip_a)

        sip_a.refresh_from_db()
        sip_b.refresh_from_db()
        self.assertFalse(sip_a.is_current)
        self.assertTrue(sip_b.is_current)
        self.assertEqual(pengganti.menggantikan, sip_a)
        self.assertTrue(self.path_file(sip_a).is_file())

    def test_hanya_satu_izin_current_dijaga_database(self):
        self.upload()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Dokumen.objects.create(
                kredensial=self.kredensial, jenis=IZIN, file="x.pdf", nama_file_asli="x.pdf", tipe_file="PDF",
                ukuran_byte=1, sha256="0" * 64,
            )  # fmt: skip

    def test_tidak_dapat_mengganti_dokumen_kredensial_lain(self):
        lain = self.buat_kredensial(faskes=self.buat_faskes("K002", "RS Beta"))
        sip_lain = self.upload(SIP, kredensial=lain)

        with self.assertRaises(services.DokumenError):
            self.upload(SIP, menggantikan=sip_lain)
        sip_lain.refresh_from_db()
        self.assertTrue(sip_lain.is_current)
        self.assertEqual(self.kredensial.dokumen.count(), 0)

    def test_kredensial_terkunci_menolak_upload(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.COMPLETED)
        self.kredensial.refresh_from_db()
        with self.assertRaises(services.DokumenError):
            self.upload()
        self.assertEqual(list(Path(self.media_root).rglob("*.pdf")), [])


class EkstraksiTests(WorkflowTestBase):
    def test_berhasil_menyimpan_hasil_mentah_dan_usulan_parser(self):
        dokumen = self.upload()

        hasil = services.proses_ekstraksi(dokumen)

        dokumen.refresh_from_db()
        self.assertEqual(dokumen.status_proses, StatusProses.EXTRACTED)
        self.assertEqual(dokumen.status_verifikasi, StatusVerifikasi.NEEDS_REVIEW)  # belum final
        self.assertEqual(dokumen.status_dokumen(), StatusDokumen.NEEDS_REVIEW)
        self.assertEqual(hasil.status, StatusEkstraksi.BERHASIL)
        self.assertEqual(hasil.metode, MetodeEkstraksi.TEXT_LAYER_PDF)
        self.assertEqual(hasil.teks_mentah, teks_izin())
        self.assertEqual(hasil.field_terparsing["tanggal_berakhir"], "2030-12-31")
        self.assertEqual(hasil.parser, "izin_operasional/v1")
        self.assertEqual(self.ekstraktor.panggilan, [(str(self.path_file(dokumen)), "PDF")])
        # Hasil OCR belum menjadi dasar keputusan.
        self.assertEqual(dokumen.status_berlaku(), StatusBerlaku.BELUM_DIPASTIKAN)

    def test_gagal_file_tetap_ada_dan_review_manual_tersedia(self):
        self.ekstraksi_gagal("Tesseract OCR belum terpasang (uji).")
        dokumen = self.upload(berkas=unggah("scan.png", gambar("PNG")))

        hasil = services.proses_ekstraksi(dokumen)

        dokumen.refresh_from_db()
        self.assertEqual(dokumen.status_proses, StatusProses.FAILED)
        self.assertEqual(dokumen.status_dokumen(), StatusDokumen.FAILED)
        self.assertTrue(self.path_file(dokumen).is_file())
        self.assertEqual((hasil.status, hasil.metode), (StatusEkstraksi.GAGAL, MetodeEkstraksi.TIDAK_ADA))
        self.assertIn("Tesseract", hasil.pesan)

        # Manual: admin mengisi data sendiri lalu konfirmasi.
        verifikasi = services.konfirmasi_dokumen(dokumen, self.data_izin(), oleh=self.admin)
        dokumen.refresh_from_db()
        self.assertEqual(dokumen.status_verifikasi, StatusVerifikasi.VERIFIED)
        self.assertIsNone(verifikasi.hasil_ekstraksi)
        self.assertTrue(verifikasi.berbeda_dari_ekstraksi)

    def test_error_tak_terduga_ditangkap(self):
        self.ekstraktor = EkstraktorPalsu(galat=ZeroDivisionError("boom"))
        dokumen = self.upload()
        with self.assertLogs("apps.documents.services", level="WARNING"):
            hasil = services.proses_ekstraksi(dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.GAGAL)
        self.assertIn("ZeroDivisionError", hasil.pesan)

    def test_keluaran_adapter_tidak_valid_dicatat_gagal(self):
        self.ekstraktor = EkstraktorPalsu(teks=teks_izin(), metode="CLOUD_API")
        dokumen = self.upload()
        hasil = services.proses_ekstraksi(dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.GAGAL)
        self.assertIn("metode tidak dikenal", hasil.pesan)

        self.ekstraktor = EkstraktorPalsu(teks=teks_izin(), engine="x" * 500)
        self.assertEqual(len(services.proses_ekstraksi(dokumen).engine), 100)

    def test_teks_kosong_dianggap_gagal(self):
        self.ekstraktor = EkstraktorPalsu(teks="   \n ", metode="OCR_LOKAL")
        dokumen = self.upload()
        hasil = services.proses_ekstraksi(dokumen)
        self.assertEqual((hasil.status, hasil.metode), (StatusEkstraksi.GAGAL, MetodeEkstraksi.OCR_LOKAL))

    def test_file_hilang_dari_storage_gagal_dengan_rapi(self):
        dokumen = self.upload()
        os.remove(self.path_file(dokumen))
        self.ekstraktor = EkstraktorLokal()  # adapter asli: membaca file dari disk (tanpa OCR untuk PDF)

        hasil = services.proses_ekstraksi(dokumen)

        self.assertEqual(hasil.status, StatusEkstraksi.GAGAL)
        dokumen.refresh_from_db()
        self.assertEqual(dokumen.status_proses, StatusProses.FAILED)

    def test_teks_mentah_tidak_ditulis_ke_log(self):
        rahasia = "NAMA-PASIEN-FIKTIF-RAHASIA"
        self.ekstraktor = EkstraktorPalsu(teks=f"{teks_izin()}\n{rahasia}")
        dokumen = self.upload()
        with self.assertLogs("apps.documents.services", level="INFO") as log:
            services.proses_ekstraksi(dokumen)
        self.assertNotIn(rahasia, "\n".join(log.output))
        self.assertNotIn("sampai dengan", "\n".join(log.output))

    def test_ekstraksi_ulang_menambah_hasil_baru_tanpa_menimpa(self):
        self.ekstraksi_gagal()
        dokumen = self.upload()
        pertama = services.proses_ekstraksi(dokumen)
        self.ekstraktor = EkstraktorPalsu(teks=teks_izin())

        kedua = services.proses_ekstraksi(dokumen)

        self.assertEqual(dokumen.hasil_ekstraksi.count(), 2)
        pertama.refresh_from_db()
        self.assertEqual(pertama.status, StatusEkstraksi.GAGAL)
        self.assertEqual(kedua.status, StatusEkstraksi.BERHASIL)

    def test_tidak_ada_ekstraksi_ulang_untuk_dokumen_terverifikasi_atau_tidak_current(self):
        dokumen = self.upload()
        services.konfirmasi_dokumen(dokumen, self.data_izin(), oleh=self.admin)
        with self.assertRaises(services.DokumenError):
            services.proses_ekstraksi(dokumen)
        lama = self.upload(SIP)
        self.upload(SIP, menggantikan=lama)
        lama.refresh_from_db()
        with self.assertRaises(services.DokumenError):
            services.proses_ekstraksi(lama)


class KonfirmasiTests(WorkflowTestBase):
    def setUp(self):
        super().setUp()
        self.dokumen = self.upload()
        self.hasil = services.proses_ekstraksi(self.dokumen)

    def test_raw_tetap_utuh_setelah_koreksi_dan_verified_terpisah(self):
        mentah_sebelum = (self.hasil.teks_mentah, dict(self.hasil.field_terparsing))

        verifikasi = services.konfirmasi_dokumen(
            self.dokumen, self.data_izin(tanggal_berakhir=date(2029, 6, 30), nomor="503/0001/IO/UJI/2025-REV"), oleh=self.admin
        )

        self.hasil.refresh_from_db()
        self.assertEqual((self.hasil.teks_mentah, self.hasil.field_terparsing), mentah_sebelum)
        self.assertEqual(HasilEkstraksi.objects.count(), 1)
        self.assertEqual(verifikasi.tanggal_berakhir, date(2029, 6, 30))
        self.assertEqual(self.hasil.field_terparsing["tanggal_berakhir"], "2030-12-31")  # OCR tetap
        self.assertEqual(verifikasi.hasil_ekstraksi, self.hasil)
        self.assertEqual(verifikasi.nilai_ekstraksi["tanggal_berakhir"], "2030-12-31")
        self.assertEqual(set(verifikasi.field_dikoreksi), {"nomor", "tanggal_berakhir"})
        self.assertTrue(verifikasi.berbeda_dari_ekstraksi)
        self.assertEqual(verifikasi.diverifikasi_oleh, self.admin)
        self.assertIsNotNone(verifikasi.diverifikasi_pada)
        self.dokumen.refresh_from_db()
        self.assertEqual(self.dokumen.status_verifikasi, StatusVerifikasi.VERIFIED)
        self.assertEqual(self.dokumen.verifikasi_terakhir, verifikasi)

    def test_tanpa_koreksi_tercatat_sama_dengan_ocr(self):
        verifikasi = services.konfirmasi_dokumen(self.dokumen, self.data_izin(), oleh=self.admin)
        self.assertEqual(verifikasi.field_dikoreksi, [])
        self.assertFalse(verifikasi.berbeda_dari_ekstraksi)

    def test_hasil_ekstraksi_dan_verifikasi_append_only(self):
        verifikasi = services.konfirmasi_dokumen(self.dokumen, self.data_izin(), oleh=self.admin)
        self.hasil.teks_mentah = "diubah"
        with self.assertRaises(ValueError):
            self.hasil.save()
        verifikasi.nomor = "diubah"
        with self.assertRaises(ValueError):
            verifikasi.save()

    def test_konfirmasi_ulang_menyimpan_riwayat(self):
        pertama = services.konfirmasi_dokumen(self.dokumen, self.data_izin(), oleh=self.admin)
        kedua = services.konfirmasi_dokumen(self.dokumen, self.data_izin(tanggal_berakhir=date(2026, 1, 1)), oleh=self.admin)

        self.assertEqual(VerifikasiDokumen.objects.filter(dokumen=self.dokumen).count(), 2)
        self.dokumen.refresh_from_db()
        self.assertEqual(self.dokumen.verifikasi_terakhir, kedua)
        self.assertNotEqual(pertama.pk, kedua.pk)
        self.assertEqual(self.dokumen.status_dokumen(), StatusDokumen.EXPIRED)  # 2026-01-01 < HARI_INI

    def test_status_gabungan_mengikuti_tanggal_terverifikasi(self):
        for berakhir, status in (
            (HARI_INI + timedelta(days=1), StatusDokumen.VERIFIED),
            (HARI_INI, StatusDokumen.VERIFIED),
            (HARI_INI - timedelta(days=1), StatusDokumen.EXPIRED),
        ):
            with self.subTest(berakhir=berakhir):
                services.konfirmasi_dokumen(self.dokumen, self.data_izin(tanggal_berakhir=berakhir), oleh=self.admin)
                self.dokumen.refresh_from_db()
                self.assertEqual(self.dokumen.status_dokumen(), status)

    def test_izin_tanpa_tanggal_berakhir_ditolak(self):
        with self.assertRaises(services.DokumenError):
            services.konfirmasi_dokumen(self.dokumen, self.data_izin(tanggal_berakhir=None), oleh=self.admin)
        self.dokumen.refresh_from_db()
        self.assertEqual(self.dokumen.status_verifikasi, StatusVerifikasi.NEEDS_REVIEW)

    def test_sip_masa_berlaku_wajib_dipastikan(self):
        self.ekstraktor = EkstraktorPalsu(teks=teks_sip())
        sip = self.upload(SIP)
        services.proses_ekstraksi(sip)
        dasar = {"nama_dokter": "dr. Contoh Fiktif", "nomor": "446/1/SIP/2024", "tanggal_terbit": None}

        with self.assertRaises(services.DokumenError):
            services.konfirmasi_dokumen(sip, {**dasar, "tanggal_berakhir": None}, oleh=self.admin)
        with self.assertRaises(services.DokumenError):
            services.konfirmasi_dokumen(
                sip, {**dasar, "tanggal_berakhir": date(2030, 1, 1), "tanpa_tanggal_berakhir": True}, oleh=self.admin
            )
        verifikasi = services.konfirmasi_dokumen(
            sip, {**dasar, "tanggal_berakhir": None, "tanpa_tanggal_berakhir": True}, oleh=self.admin
        )
        sip.refresh_from_db()
        self.assertTrue(verifikasi.tanpa_tanggal_berakhir)
        self.assertEqual(sip.status_berlaku(), StatusBerlaku.BERLAKU)

    def test_nilai_awal_form_dari_ocr_lalu_dari_data_terverifikasi(self):
        awal = services.nilai_awal_koreksi(self.dokumen)
        self.assertEqual(awal["tanggal_berakhir"], date(2030, 12, 31))
        services.konfirmasi_dokumen(self.dokumen, self.data_izin(tanggal_berakhir=date(2028, 2, 29)), oleh=self.admin)
        self.dokumen.refresh_from_db()
        self.assertEqual(services.nilai_awal_koreksi(self.dokumen)["tanggal_berakhir"], date(2028, 2, 29))

    def test_dokumen_tidak_current_tidak_dapat_dikonfirmasi(self):
        self.upload()  # menggantikan izin
        self.dokumen.refresh_from_db()
        with self.assertRaises(services.DokumenError):
            services.konfirmasi_dokumen(self.dokumen, self.data_izin(), oleh=self.admin)
