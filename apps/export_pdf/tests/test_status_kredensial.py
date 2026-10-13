"""Status kredensial mengikuti dokumen akhir (patch sinkronisasi status pasca Tahap 8).

    export PDF resmi berhasil                          -> WAITING_SIGNED_DOCUMENT ("Menunggu PDF bertanda tangan")
    upload PDF bertanda tangan berhasil (versi terbaru) -> COMPLETED ("Selesai")
    operasi gagal / membuka Review / unduh              -> status tidak berubah
    data kredensial BERUBAH (persisted) setelah itu     -> IN_PROGRESS (riwayat export/signed tetap utuh)

Transisi dilakukan server hanya setelah operasi sukses, di dalam transaksi yang sama dengan baris barunya.
Semua data fiktif (alur Tahap 2-7 dengan ekstraktor palsu, storage temporary, HARI_INI tetap).
"""

from unittest import mock

from django.db import IntegrityError
from django.urls import reverse

from apps.documents.storage import penyimpanan_dokumen
from apps.export_pdf import overlay, services
from apps.export_pdf.models import ExportPDF, PDFBertandaTangan
from apps.kredensial import services as kredensial_services
from apps.kredensial.models import Kredensial, StatusKredensial
from apps.sarpras.tests.base import jawaban_min as sarpras_min

from .base import sha256_path, unggah_pdf_ttd
from .test_export import ExportBase

S = StatusKredensial


class StatusBase(ExportBase):
    def status(self, kredensial=None):
        return self.segar(kredensial).status

    def dashboard(self):
        """{label status: jumlah} dari halaman Dashboard (konteks) setelah memastikan HTMLnya juga memuat label."""
        response = self.client.get(reverse("kredensial:dashboard"))
        self.assertEqual(response.status_code, 200)
        return dict(response.context["ringkasan_status"])

    def riwayat(self):
        """Sidik jari seluruh export + PDF bertanda tangan (hash file di disk, snapshot, baris) untuk perbandingan."""
        export = [
            (e.versi, e.sha256, sha256_path(self.path_file(e.file)), e.total_nilai_akhir, e.kategori, e.snapshot)
            for e in ExportPDF.objects.filter(kredensial=self.kredensial).order_by("versi")
        ]
        ttd = [
            (t.export.versi, t.revisi, t.sha256, sha256_path(self.path_file(t.file)), t.menggantikan_id, tuple(t.peringatan))
            for t in PDFBertandaTangan.objects.filter(export__kredensial=self.kredensial).select_related("export").order_by("export__versi", "revisi")
        ]
        return export, ttd


# ---------------------------------------------------------------------------
# Fungsi service murni
# ---------------------------------------------------------------------------


class TetapkanStatusDokumenAkhirTests(StatusBase):
    def test_menunggu_lalu_selesai_dan_idempoten(self):
        k = self.segar()
        self.assertTrue(kredensial_services.tetapkan_status_dokumen_akhir(k, terbaru_bertanda_tangan=False))
        self.assertEqual(k.status, S.WAITING_SIGNED_DOCUMENT)
        self.assertFalse(kredensial_services.tetapkan_status_dokumen_akhir(k, terbaru_bertanda_tangan=False))
        self.assertTrue(kredensial_services.tetapkan_status_dokumen_akhir(k, terbaru_bertanda_tangan=True))
        self.assertEqual(self.status(), S.COMPLETED)
        self.assertFalse(kredensial_services.tetapkan_status_dokumen_akhir(k, terbaru_bertanda_tangan=True))
        # Export ulang (versi terbaru belum bertanda tangan) mengembalikan ke Menunggu.
        self.assertTrue(kredensial_services.tetapkan_status_dokumen_akhir(k, terbaru_bertanda_tangan=False))
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)


# ---------------------------------------------------------------------------
# Keadaan awal dan kredensial belum lengkap
# ---------------------------------------------------------------------------


class KeadaanAwalDanBelumLengkapTests(StatusBase):
    def test_keadaan_awal_draft_dan_dashboard(self):
        self.assertEqual(self.status(), S.DRAFT)
        hitung = self.dashboard()
        self.assertEqual(hitung[S.DRAFT.label], 1)
        for status in (S.IN_PROGRESS, S.READY_FOR_EXPORT, S.WAITING_SIGNED_DOCUMENT, S.COMPLETED):
            self.assertEqual(hitung[status.label], 0, status)

    def test_identitas_lengkap_menjadi_in_progress(self):
        self.isi_identitas()
        self.assertEqual(self.status(), S.IN_PROGRESS)

    def test_kredensial_belum_lengkap_tidak_dapat_export_dan_status_tetap(self):
        self.isi_identitas()  # IN_PROGRESS, tetapi bagian lain belum lengkap
        response = self.generate()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.jumlah_export(), 0)
        self.assertEqual(self.status(), S.IN_PROGRESS)
        with self.assertRaises(services.ExportDitolak):
            self.export()
        self.assertEqual(self.status(), S.IN_PROGRESS)
        self.assertEqual(self.dashboard()[S.WAITING_SIGNED_DOCUMENT.label], 0)

    def test_draft_bukan_selesai_dan_membuka_review_tidak_mengubah_status(self):
        self.lengkapi()
        self.isi_sarpras(lengkap=False)  # hanya Save Draft: Review BELUM SIAP
        self.client.get(reverse("kredensial:review", args=[self.kredensial.pk]))
        self.client.get(reverse("kredensial:detail", args=[self.kredensial.pk]))
        self.assertEqual(self.status(), S.IN_PROGRESS)
        self.assertEqual(self.dashboard()[S.COMPLETED.label], 0)

    def test_review_siap_belum_mengubah_status_sebelum_generate(self):
        self.lengkapi()
        self.client.get(reverse("kredensial:review", args=[self.kredensial.pk]))
        self.assertEqual(self.status(), S.IN_PROGRESS)


# ---------------------------------------------------------------------------
# Export berhasil / gagal
# ---------------------------------------------------------------------------


class ExportStatusTests(StatusBase):
    def setUp(self):
        super().setUp()
        self.lengkapi()

    def test_export_berhasil_menunggu_pdf_bertanda_tangan(self):
        response = self.generate()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.jumlah_export(), 1)
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)
        hitung = self.dashboard()
        self.assertEqual(hitung[S.WAITING_SIGNED_DOCUMENT.label], 1)
        self.assertEqual(hitung[S.IN_PROGRESS.label], 0)
        self.assertEqual(hitung[S.COMPLETED.label], 0)

    def test_dashboard_menampilkan_badge_menunggu(self):
        self.export()
        response = self.client.get(reverse("kredensial:dashboard"))
        self.assertContains(response, "badge--waiting_signed_document")
        self.assertContains(response, S.WAITING_SIGNED_DOCUMENT.label)

    def test_export_dari_draft_dengan_identitas_lengkap_juga_menunggu(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=S.DRAFT)  # Review final tidak mensyaratkan IN_PROGRESS
        self.export()
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)

    def assertTanpaEfek(self, status=S.IN_PROGRESS):
        self.assertEqual(self.jumlah_export(), 0)
        self.assertEqual(self.file_generated(), [])
        self.assertEqual(self.status(), status)
        self.assertEqual(self.dashboard()[status.label], 1)

    def test_generasi_gagal_status_tidak_berubah(self):
        with mock.patch("apps.export_pdf.services.overlay.buat_pdf", side_effect=overlay.GenerasiPDFGagal("uji")):
            self.generate()
        self.assertTanpaEfek()

    def test_penyimpanan_gagal_status_tidak_berubah(self):
        with mock.patch.object(penyimpanan_dokumen(), "save", side_effect=OSError("disk penuh (uji)")):
            with self.assertRaises(services.ExportError):
                self.export()
        self.assertTanpaEfek()

    def test_database_gagal_status_tidak_berubah(self):
        with mock.patch("apps.export_pdf.services.ExportPDF.objects.create", side_effect=IntegrityError("uji")):
            with self.assertRaises(services.ExportError):
                self.export()
        self.assertTanpaEfek()

    def test_gagal_menetapkan_status_membatalkan_export_dan_file(self):
        # Kegagalan DI LANGKAH status: baris ExportPDF yang sudah dibuat ikut rollback dan file dihapus.
        with mock.patch("apps.export_pdf.services.kredensial_services.tetapkan_status_dokumen_akhir", side_effect=RuntimeError("uji")):
            with self.assertRaises(RuntimeError):
                self.export()
        self.assertTanpaEfek()

    def test_template_berubah_status_tidak_berubah(self):
        from django.test import override_settings

        with override_settings(OFFICIAL_PDF_TEMPLATE_SHA256="0" * 64):
            with self.assertRaises(services.TemplateTidakValid):
                self.export()
        self.assertTanpaEfek()

    def test_export_gagal_setelah_export_sukses_mempertahankan_status_menunggu(self):
        self.export()
        with mock.patch("apps.export_pdf.services.overlay.buat_pdf", side_effect=overlay.GenerasiPDFGagal("uji")):
            self.generate()
        self.assertEqual(self.jumlah_export(), 1)
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)


# ---------------------------------------------------------------------------
# PDF bertanda tangan berhasil / gagal
# ---------------------------------------------------------------------------


class SignedStatusTests(StatusBase):
    def setUp(self):
        super().setUp()
        self.lengkapi()
        self.v1 = self.export()

    def test_upload_valid_selesai(self):
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)
        response = self.upload_ttd()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(PDFBertandaTangan.objects.count(), 1)
        self.assertEqual(self.status(), S.COMPLETED)
        hitung = self.dashboard()
        self.assertEqual(hitung[S.COMPLETED.label], 1)
        self.assertEqual(hitung[S.WAITING_SIGNED_DOCUMENT.label], 0)
        self.assertContains(self.client.get(reverse("kredensial:dashboard")), "badge--completed")

    def test_upload_tidak_valid_status_tetap_menunggu(self):
        for nama, berkas in (
            ("fake", unggah_pdf_ttd(isi=b"bukan pdf sama sekali")),
            ("rusak", unggah_pdf_ttd(isi=b"%PDF-1.4\nrusak total\n")),
            ("kosong", unggah_pdf_ttd(isi=b"")),
        ):
            with self.subTest(nama):
                self.upload_ttd(berkas=berkas)
                self.assertEqual(PDFBertandaTangan.objects.count(), 0)
                self.assertEqual(self.file_signed(), [])
                self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)
        self.assertEqual(self.dashboard()[S.COMPLETED.label], 0)

    def test_penyimpanan_gagal_status_tetap_menunggu(self):
        with mock.patch.object(penyimpanan_dokumen(), "save", side_effect=OSError("disk penuh (uji)")):
            self.upload_ttd()
        self.assertEqual(PDFBertandaTangan.objects.count(), 0)
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)

    def test_database_gagal_status_tetap_menunggu(self):
        with mock.patch("apps.export_pdf.services.PDFBertandaTangan.objects.create", side_effect=IntegrityError("uji")):
            self.upload_ttd()
        self.assertEqual(PDFBertandaTangan.objects.count(), 0)
        self.assertEqual(self.file_signed(), [])
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)

    def test_gagal_menetapkan_status_membatalkan_revisi_dan_file(self):
        with mock.patch("apps.export_pdf.services.kredensial_services.tetapkan_status_dokumen_akhir", side_effect=RuntimeError("uji")):
            with self.assertRaises(RuntimeError):
                services.upload_pdf_bertanda_tangan(self.v1, unggah_pdf_ttd(), oleh=self.admin)
        self.assertEqual(PDFBertandaTangan.objects.count(), 0)
        self.assertEqual(self.file_signed(), [])
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)

    def test_upload_gagal_setelah_selesai_tidak_menurunkan_status(self):
        self.upload_ttd()
        self.assertEqual(self.status(), S.COMPLETED)
        self.upload_ttd(berkas=unggah_pdf_ttd(isi=b"bukan pdf"))
        self.assertEqual(PDFBertandaTangan.objects.count(), 1)
        self.assertEqual(self.status(), S.COMPLETED)

    def test_revisi_pengganti_tetap_selesai_dan_riwayat_utuh(self):
        self.upload_ttd(berkas=unggah_pdf_ttd(jumlah_halaman=3))  # revisi 1 (peringatan halaman berbeda)
        self.assertEqual(self.status(), S.COMPLETED)
        sebelum = self.riwayat()
        self.upload_ttd(berkas=unggah_pdf_ttd(jumlah_halaman=4))  # revisi 2 menggantikan revisi 1
        self.assertEqual(self.status(), S.COMPLETED)
        export, ttd = self.riwayat()
        self.assertEqual(export, sebelum[0])
        self.assertEqual(ttd[0], sebelum[1][0])  # revisi 1 tidak berubah
        self.assertEqual([t[1] for t in ttd], [1, 2])
        self.assertEqual(ttd[1][4], PDFBertandaTangan.objects.get(revisi=1).pk)  # menggantikan revisi 1
        self.assertEqual(self.dashboard()[S.COMPLETED.label], 1)


# ---------------------------------------------------------------------------
# Export ulang / versi lama
# ---------------------------------------------------------------------------


class ExportUlangStatusTests(StatusBase):
    def setUp(self):
        super().setUp()
        self.lengkapi()
        self.v1 = self.export()
        self.upload_ttd()  # v1 bertanda tangan -> COMPLETED

    def test_export_ulang_setelah_selesai_kembali_menunggu_tanpa_merusak_riwayat(self):
        self.assertEqual(self.status(), S.COMPLETED)
        sebelum = self.riwayat()
        self.isi_sarpras(sarpras_min())  # revisi data yang sah (Simpan & Lanjutkan)
        self.assertEqual(self.status(), S.IN_PROGRESS)  # dokumen lama tidak lagi mewakili data terkini
        self.export()  # v2
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)
        export, ttd = self.riwayat()
        self.assertEqual(export[0], sebelum[0][0])  # v1: hash, file, snapshot, skor utuh
        self.assertEqual(ttd, sebelum[1])  # PDF bertanda tangan v1 utuh
        self.assertEqual([e[0] for e in export], [1, 2])
        self.assertNotEqual(export[1][1], export[0][1])
        hitung = self.dashboard()
        self.assertEqual((hitung[S.WAITING_SIGNED_DOCUMENT.label], hitung[S.COMPLETED.label]), (1, 0))

    def test_v2_bertanda_tangan_selesai_lagi(self):
        self.isi_sarpras(sarpras_min())
        v2 = self.export()
        self.upload_ttd(versi=v2.versi)
        self.assertEqual(self.status(), S.COMPLETED)
        self.assertEqual(PDFBertandaTangan.objects.filter(export=v2).count(), 1)
        self.assertEqual(PDFBertandaTangan.objects.filter(export=self.v1).count(), 1)

    def test_upload_ke_versi_lama_tidak_menyelesaikan_bila_versi_terbaru_belum_bertanda_tangan(self):
        self.isi_sarpras(sarpras_min())
        self.export()  # v2 terbaru, belum bertanda tangan -> WAITING
        self.upload_ttd(versi=1)  # revisi baru untuk v1 (versi lama)
        self.assertEqual(PDFBertandaTangan.objects.filter(export=self.v1).count(), 2)
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)

    def test_upload_ke_versi_lama_tidak_menurunkan_bila_versi_terbaru_sudah_bertanda_tangan(self):
        self.isi_sarpras(sarpras_min())
        v2 = self.export()
        self.upload_ttd(versi=v2.versi)
        self.assertEqual(self.status(), S.COMPLETED)
        self.upload_ttd(versi=1)
        self.assertEqual(self.status(), S.COMPLETED)

    def test_edit_data_tanpa_export_ulang_kembali_in_progress_tanpa_export_baru(self):
        self.isi_sarpras(sarpras_min())
        self.isi_lainnya()
        self.assertEqual(self.status(), S.IN_PROGRESS)
        self.assertEqual(self.jumlah_export(), 1)  # tidak ada export otomatis


# ---------------------------------------------------------------------------
# Tetap dapat diedit setelah export / selesai
# ---------------------------------------------------------------------------


class TetapDapatDieditTests(StatusBase):
    URL = (
        ("kredensial:identitas", "get"),
        ("kredensial:legalitas", "get"),
        ("sdm:sdm", "get"),
        ("sarpras:sarpras", "get"),
        ("aspek_lainnya:aspek_lainnya", "get"),
    )

    def setUp(self):
        super().setUp()
        self.lengkapi()

    def assertDapatDiedit(self):
        for nama, _ in self.URL:
            with self.subTest(halaman=nama, status=self.status()):
                response = self.client.get(reverse(nama, args=[self.kredensial.pk]))
                self.assertEqual(response.status_code, 200)  # bukan redirect "tidak dapat diubah"
        self.isi_sarpras(sarpras_min(), lengkap=False)  # Save Draft tetap diterima (dan mengubah data -> IN_PROGRESS)
        self.assertEqual(self.status(), S.IN_PROGRESS)
        self.assertIsNone(self.segar().aspek_sarpras.nilai_aspek_b)  # Save Draft mengosongkan nilai tercatat
        self.isi_sarpras()  # kembalikan: Simpan & Lanjutkan
        self.assertTrue(self.segar().formulir_bisa_diedit)
        self.assertTrue(self.segar().identitas_bisa_diedit)

    def test_menunggu_pdf_bertanda_tangan_dapat_diedit(self):
        self.export()
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)
        self.assertDapatDiedit()

    def test_selesai_dapat_diedit(self):
        self.export()
        self.upload_ttd()
        self.assertEqual(self.status(), S.COMPLETED)
        self.assertDapatDiedit()

    def test_simpan_lanjutkan_identitas_tanpa_perubahan_tidak_mengubah_status(self):
        self.export()
        self.isi_identitas()  # isian identik: bukan perubahan
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)
        self.upload_ttd()
        self.isi_identitas()
        self.assertEqual(self.status(), S.COMPLETED)

    def test_ready_for_export_belum_dipakai_dan_tetap_terkunci(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=S.READY_FOR_EXPORT)
        self.assertFalse(self.segar().formulir_bisa_diedit)
        response = self.client.get(reverse("sarpras:sarpras", args=[self.kredensial.pk]))
        self.assertEqual(response.status_code, 302)


# ---------------------------------------------------------------------------
# Kompatibilitas kredensial yang sudah ada (data sebelum patch ini)
# ---------------------------------------------------------------------------


class KompatibilitasKredensialLamaTests(StatusBase):
    def test_kredensial_lama_dengan_export_tetapi_status_in_progress_tetap_berfungsi(self):
        self.lengkapi()
        v1 = self.export()
        # Simulasi data sebelum patch: export sudah ada, status masih IN_PROGRESS.
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=S.IN_PROGRESS)
        for nama in ("kredensial:dashboard",):
            self.assertEqual(self.client.get(reverse(nama)).status_code, 200)
        for nama in ("kredensial:review", "kredensial:detail", "kredensial:identitas"):
            self.assertEqual(self.client.get(reverse(nama, args=[self.kredensial.pk])).status_code, 200)
        self.assertEqual(self.dashboard()[S.IN_PROGRESS.label], 1)
        self.assertEqual(self.client.get(reverse("export_pdf:unduh", args=[self.kredensial.pk, v1.versi])).status_code, 200)
        # Status lama IN_PROGRESS tidak dapat dibedakan dari "data sudah diedit setelah export", jadi upload bertanda
        # tangan TIDAK menyelesaikannya; export ulang (data saat ini) -> Menunggu -> upload -> Selesai.
        self.upload_ttd()
        self.assertEqual(PDFBertandaTangan.objects.count(), 1)
        self.assertEqual(self.status(), S.IN_PROGRESS)
        v2 = self.export()
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)
        self.upload_ttd(versi=v2.versi)
        self.assertEqual(self.status(), S.COMPLETED)

    def test_kredensial_lama_tanpa_export_tidak_terpengaruh(self):
        lain = self.buat_kredensial(faskes=self.buat_faskes("K777", "RS Lama Fiktif"))
        self.assertEqual(self.status(lain), S.DRAFT)
        self.lengkapi()
        self.export()
        self.assertEqual(self.status(lain), S.DRAFT)  # kredensial lain tidak tersentuh
        self.assertEqual(self.status(), S.WAITING_SIGNED_DOCUMENT)

    def test_hitungan_dashboard_semua_status_bersamaan(self):
        k2 = self.buat_kredensial(faskes=self.buat_faskes("K778", "RS Dua Fiktif"))
        k3 = self.buat_kredensial(faskes=self.buat_faskes("K779", "RS Tiga Fiktif"))
        k4 = self.buat_kredensial(faskes=self.buat_faskes("K780", "RS Empat Fiktif"))
        Kredensial.objects.filter(pk=k2.pk).update(status=S.IN_PROGRESS)
        Kredensial.objects.filter(pk=k3.pk).update(status=S.WAITING_SIGNED_DOCUMENT)
        Kredensial.objects.filter(pk=k4.pk).update(status=S.COMPLETED)
        self.lengkapi()
        self.export()  # kredensial utama -> WAITING
        hitung = self.dashboard()
        self.assertEqual(hitung[S.DRAFT.label], 0)
        self.assertEqual(hitung[S.IN_PROGRESS.label], 1)
        self.assertEqual(hitung[S.WAITING_SIGNED_DOCUMENT.label], 2)
        self.assertEqual(hitung[S.COMPLETED.label], 1)
        self.assertEqual(sum(hitung.values()), Kredensial.objects.count())
        self.upload_ttd()
        hitung = self.dashboard()
        self.assertEqual((hitung[S.WAITING_SIGNED_DOCUMENT.label], hitung[S.COMPLETED.label]), (1, 2))
