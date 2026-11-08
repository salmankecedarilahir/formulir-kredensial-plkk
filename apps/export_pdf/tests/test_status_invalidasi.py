"""Data kredensial berubah SETELAH dokumen akhir dibuat -> status kembali IN_PROGRESS; riwayat tetap utuh.

Titik sentral: apps.kredensial.services.tandai_data_berubah (dipanggil service tiap section HANYA setelah perubahan
persisted yang memengaruhi PDF/Review, di dalam transaksi penyimpanan yang sama). Hanya Kredensial.status saat ini
yang berubah; ExportPDF dan PDFBertandaTangan lama tidak disentuh.

Semua data fiktif (alur Tahap 2-7 dengan ekstraktor palsu, storage temporary, HARI_INI tetap).
"""

from unittest import mock

from django.urls import reverse

from apps.aspek_lainnya.tests.base import jawaban_min as lainnya_min
from apps.documents import services as dokumen_services
from apps.documents.models import JenisDokumen
from apps.documents.tests.fixtures import unggah_pdf
from apps.export_pdf.models import ExportPDF, PDFBertandaTangan
from apps.kredensial import services as kredensial_services
from apps.kredensial.models import JawabanLegalitas, Kredensial, StatusKredensial
from apps.kredensial.tests.base import IDENTITAS_LENGKAP
from apps.sarpras.tests.base import jawaban_min as sarpras_min
from apps.sdm import services as sdm_services
from apps.sdm.tests.base import jawaban_manual

from .test_status_kredensial import StatusBase

S = StatusKredensial
PENYUNTING = ("identitas", "legalitas", "sdm", "sarpras", "lainnya")


class DataBerubahBase(StatusBase):
    """Kredensial lengkap dengan export v1; `SELESAI` menentukan apakah v1 sudah bertanda tangan."""

    SELESAI = True
    STATUS_AWAL = S.COMPLETED

    def setUp(self):
        super().setUp()
        self.lengkapi()
        self.v1 = self.export()
        if self.SELESAI:
            self.upload_ttd()
        self.assertEqual(self.status(), self.STATUS_AWAL)
        self.riwayat_awal = self.riwayat()

    # --- penyunting section: masing-masing benar-benar mengubah data tersimpan --------------------------------
    def post_identitas(self, aksi="simpan_lanjut", **ubah):
        url = reverse("kredensial:identitas", args=[self.kredensial.pk])
        return self.client.post(url, {"aksi": aksi, **IDENTITAS_LENGKAP, **ubah})

    def ubah_identitas(self):
        self.post_identitas(**{"plkk-nomor_telepon": "(021) 999-0000"})

    def ubah_legalitas(self):
        self.isi_legalitas(npwp=JawabanLegalitas.YA)  # butir 3: Ya disertai file NPWP (diupload helper)

    def ubah_sdm(self):
        sdm_services.simpan_aspek_sdm(self.segar(), jawaban_manual(apoteker="TIDAK"), oleh=self.admin, lengkap=True)

    def ubah_sarpras(self):
        self.isi_sarpras(sarpras_min())

    def ubah_lainnya(self):
        self.isi_lainnya(lainnya_min())

    def kembalikan_data_standar(self):
        """Tulis ulang data standar (nilai sama dengan awal), lalu pulihkan status awal; riwayat dokumen tidak disentuh."""
        self.post_identitas()
        self.isi_legalitas()
        sdm_services.simpan_aspek_sdm(self.segar(), jawaban_manual(), oleh=self.admin, lengkap=True)
        self.isi_sarpras()
        self.isi_lainnya()
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=self.STATUS_AWAL)

    def assertRiwayatUtuh(self):
        self.assertEqual(self.riwayat(), self.riwayat_awal)
        for e in ExportPDF.objects.filter(kredensial=self.kredensial):
            response = self.client.get(reverse("export_pdf:unduh", args=[self.kredensial.pk, e.versi]))
            self.assertEqual(response.status_code, 200)
            response.close()
        for t in PDFBertandaTangan.objects.filter(export__kredensial=self.kredensial).select_related("export"):
            response = self.client.get(reverse("export_pdf:unduh_ttd", args=[self.kredensial.pk, t.export.versi, t.revisi]))
            self.assertEqual(response.status_code, 200)
            response.close()


class DataBerubahMixin:
    def test_edit_tiap_section_yang_berhasil_mengembalikan_in_progress(self):
        for nama in PENYUNTING:
            with self.subTest(section=nama):
                getattr(self, f"ubah_{nama}")()
                self.assertEqual(self.status(), S.IN_PROGRESS)
                self.assertRiwayatUtuh()  # export + PDF bertanda tangan lama: baris, hash file, snapshot, unduhan
                self.kembalikan_data_standar()

    def test_save_draft_dengan_perubahan_juga_mengubah_status(self):
        self.isi_sarpras(sarpras_min(), lengkap=False)
        self.assertEqual(self.status(), S.IN_PROGRESS)

    def test_save_draft_jawaban_identik_mengosongkan_nilai_dan_mengubah_status(self):
        # Save Draft membatalkan nilai tercatat -> Review BELUM SIAP, sehingga dokumen lama tidak lagi mewakili data.
        self.isi_sarpras(lengkap=False)
        self.assertIsNone(self.segar().aspek_sarpras.nilai_aspek_b)
        self.assertEqual(self.status(), S.IN_PROGRESS)

    def test_simpan_tanpa_perubahan_nilai_tidak_dianggap_edit(self):
        self.post_identitas()
        self.post_identitas(aksi="simpan_draft")
        self.isi_legalitas()
        sdm_services.simpan_aspek_sdm(self.segar(), jawaban_manual(), oleh=self.admin, lengkap=True)
        self.isi_sarpras()
        self.isi_lainnya()
        self.assertEqual(self.status(), self.STATUS_AWAL)
        self.assertRiwayatUtuh()

    def test_validasi_gagal_status_tetap(self):
        pk = self.kredensial.pk
        gagal = (
            ("kredensial:identitas", {"aksi": "simpan_lanjut", **IDENTITAS_LENGKAP, "plkk-email": "bukan-email"}),
            ("sarpras:sarpras", {"aksi": "simpan_lanjut", "sarpras-tempat_parkir": "RODA_TIGA"}),
            ("aspek_lainnya:aspek_lainnya", {"aksi": "simpan_lanjut", "lainnya-standar_pelayanan": "MUNGKIN"}),
            ("sdm:sdm", {"aksi": "simpan_lanjut", "sdm-apoteker": "ENTAH"}),
            ("kredensial:legalitas", {"aksi": "simpan_lanjut", "legalitas-izin_operasional": "MUNGKIN"}),
        )
        for nama, data in gagal:
            with self.subTest(halaman=nama):
                response = self.client.post(reverse(nama, args=[pk]), data)
                self.assertEqual(response.status_code, 200)  # form kembali dengan error
                self.assertEqual(self.status(), self.STATUS_AWAL)
        with self.assertRaises(sdm_services.SDMTidakValid):
            sdm_services.simpan_aspek_sdm(self.segar(), jawaban_manual(apoteker="ENTAH"), oleh=self.admin, lengkap=True)
        self.assertEqual(self.status(), self.STATUS_AWAL)
        self.assertRiwayatUtuh()

    def test_db_gagal_membatalkan_perubahan_data_dan_status(self):
        with mock.patch("apps.sarpras.services.LogSarpras.objects.create", side_effect=RuntimeError("uji")):
            with self.assertRaises(RuntimeError):
                self.isi_sarpras(sarpras_min())
        self.assertEqual(self.status(), self.STATUS_AWAL)  # rollback: data dan status konsisten
        self.assertEqual(self.segar().aspek_sarpras.nilai_aspek_b, 57)

    def test_membuka_halaman_dan_unduh_tidak_mengubah_status(self):
        pk = self.kredensial.pk
        self.client.get(reverse("kredensial:dashboard"))
        for nama in ("kredensial:review", "kredensial:detail", "kredensial:identitas", "kredensial:legalitas", "sdm:sdm",
                     "sarpras:sarpras", "aspek_lainnya:aspek_lainnya", "sdm:review"):
            self.client.get(reverse(nama, args=[pk]))
        self.assertRiwayatUtuh()  # unduh unsigned (+ signed bila ada)
        self.assertEqual(self.status(), self.STATUS_AWAL)

    def test_ekstraksi_dan_daftar_dokter_belum_final_tidak_mengubah_status(self):
        dokumen = dokumen_services.upload_dokumen(
            kredensial=self.segar(), jenis=JenisDokumen.DAFTAR_DOKTER_AKTIF, berkas=unggah_pdf(), oleh=self.admin
        )
        dokumen_services.proses_ekstraksi(dokumen)  # OCR/ekstraksi bukan data final kredensial
        self.assertEqual(self.status(), self.STATUS_AWAL)

    def test_dokumen_legalitas_baru_dan_konfirmasi_berbeda_mengubah_status(self):
        izin = dokumen_services.upload_dokumen(
            kredensial=self.segar(), jenis=JenisDokumen.IZIN_OPERASIONAL, berkas=unggah_pdf(), oleh=self.admin
        )
        self.assertEqual(self.status(), S.IN_PROGRESS)  # izin current baru: belum terverifikasi
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=self.STATUS_AWAL)
        data = {"nomor": "503/1/IO", "tanggal_berakhir": self.hari_ini.replace(year=self.hari_ini.year + 3)}
        dokumen_services.konfirmasi_dokumen(izin, data, oleh=self.admin)
        self.assertEqual(self.status(), S.IN_PROGRESS)  # data terverifikasi baru
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=self.STATUS_AWAL)
        dokumen_services.konfirmasi_dokumen(izin, data, oleh=self.admin)  # konfirmasi ulang IDENTIK
        self.assertEqual(self.status(), self.STATUS_AWAL)
        dokumen_services.konfirmasi_dokumen(izin, {**data, "nomor": "503/2/IO"}, oleh=self.admin)  # nilai berbeda
        self.assertEqual(self.status(), S.IN_PROGRESS)

    def test_daftar_dokter_final_dibuka_kembali_mengubah_status(self):
        sdm_services.kembali_ke_tahap_1(self.segar(), oleh=self.admin)
        self.assertEqual(self.status(), S.IN_PROGRESS)

    def test_alur_penuh_edit_export_ulang_signed_terbaru(self):
        self.ubah_sarpras()
        self.assertEqual(self.status(), S.IN_PROGRESS)
        self.assertEqual(self.client.get(reverse("kredensial:review", args=[self.kredensial.pk])).status_code, 200)
        self.assertEqual(self.status(), S.IN_PROGRESS)  # Review tidak mengubah status
        v2 = self.export()
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)
        self.upload_ttd(versi=v2.versi)
        self.assertEqual(self.status(), S.COMPLETED)
        export, ttd = self.riwayat()
        self.assertEqual(export[0], self.riwayat_awal[0][0])  # v1 utuh
        self.assertEqual(ttd[: len(self.riwayat_awal[1])], self.riwayat_awal[1])  # signed lama utuh
        self.assertEqual([e[0] for e in export], [1, 2])

    def test_upload_signed_ke_export_lama_saat_data_sudah_berubah_tidak_menyelesaikan(self):
        self.ubah_sarpras()  # data berubah setelah v1
        self.assertEqual(self.status(), S.IN_PROGRESS)
        self.upload_ttd(versi=1)  # signed untuk v1 (versi terbaru, tetapi data sudah berubah)
        self.assertEqual(self.status(), S.IN_PROGRESS)  # BUKAN Selesai
        self.assertGreaterEqual(PDFBertandaTangan.objects.filter(export=self.v1).count(), 1)
        v2 = self.export()
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)
        self.upload_ttd(versi=1)  # signed ke versi lama sementara v2 belum bertanda tangan
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)
        self.upload_ttd(versi=v2.versi)
        self.assertEqual(self.status(), S.COMPLETED)

    def test_dashboard_mengikuti_status_baru(self):
        self.assertEqual(self.dashboard()[self.STATUS_AWAL.label], 1)
        self.ubah_lainnya()
        hitung = self.dashboard()
        self.assertEqual((hitung[S.IN_PROGRESS.label], hitung[S.WAITING_SIGNED_DOCUMENT.label], hitung[S.COMPLETED.label]), (1, 0, 0))
        v2 = self.export()
        self.assertEqual(self.dashboard()[S.WAITING_SIGNED_DOCUMENT.label], 1)
        self.upload_ttd(versi=v2.versi)
        self.assertEqual(self.dashboard()[S.COMPLETED.label], 1)

    def test_status_lain_tidak_diubah_oleh_edit(self):
        for status in (S.DRAFT, S.IN_PROGRESS):
            Kredensial.objects.filter(pk=self.kredensial.pk).update(status=status)
            self.ubah_sarpras()
            self.isi_sarpras()
            self.assertEqual(self.status(), status)
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=S.READY_FOR_EXPORT)
        self.assertFalse(kredensial_services.tandai_data_berubah(self.segar()))  # READY_FOR_EXPORT tanpa transisi baru
        self.assertEqual(self.status(), S.READY_FOR_EXPORT)


class DataBerubahDariSelesaiTests(DataBerubahMixin, DataBerubahBase):
    SELESAI = True
    STATUS_AWAL = S.COMPLETED


class DataBerubahDariMenungguTests(DataBerubahMixin, DataBerubahBase):
    SELESAI = False
    STATUS_AWAL = S.WAITING_SIGNED_DOCUMENT


class TandaiDataBerubahUnitTests(StatusBase):
    def test_hanya_waiting_dan_completed_diubah_dan_objek_basi_aman(self):
        pk = self.kredensial.pk
        for awal, harap in (
            (S.DRAFT, False),
            (S.IN_PROGRESS, False),
            (S.READY_FOR_EXPORT, False),
            (S.WAITING_SIGNED_DOCUMENT, True),
            (S.COMPLETED, True),
        ):
            with self.subTest(awal=awal):
                Kredensial.objects.filter(pk=pk).update(status=S.COMPLETED if harap else awal)
                basi = Kredensial.objects.get(pk=pk)
                basi.status = S.DRAFT  # objek di memori basi: yang menentukan hanya status di DB
                Kredensial.objects.filter(pk=pk).update(status=awal)
                self.assertEqual(kredensial_services.tandai_data_berubah(basi), harap)
                self.assertEqual(self.status(), S.IN_PROGRESS if harap else awal)
