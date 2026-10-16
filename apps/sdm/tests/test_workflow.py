"""Alur daftar dokter di layer service: upload -> OCR -> kandidat -> Tahap 1 -> Tahap 2 -> perhitungan.

Nama dokter FIKTIF, storage temporary, ekstraktor palsu (tanpa Tesseract).
"""

from pathlib import Path
from unittest import mock

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, override_settings

from apps.documents import services as dokumen_services

from apps.documents.models import AppendOnlyError, Dokumen, HasilEkstraksi, JenisDokumen, MetodeEkstraksi, StatusProses
from apps.documents.tests.fixtures import EkstraktorPalsu, unggah
from apps.ocr.pipeline import EkstraktorLokal
from apps.scoring import sdm as aturan
from apps.sdm import katalog, services
from apps.sdm.models import (
    AksiLog,
    DokterTerverifikasi,
    JawabanSDM,
    KandidatDokter,
    LogDaftarDokter,
    StatusDaftarDokter,
    StatusKandidat,
    SumberKandidat,
    TahapVerifikasi,
    VerifikasiDaftarDokter,
)

from .base import (
    BELUM,
    LAINNYA,
    SPESIALIS,
    UMUM,
    SDMTestCase,
    daftar_dokter_umum,
    jawaban_manual,
    teks_daftar,
    unggah_pdf_daftar,
    unggah_png,
)


class BatasHalamanTests(SimpleTestCase):
    @override_settings(OCR_MAKS_HALAMAN=5, OCR_MAKS_HALAMAN_DAFTAR_DOKTER=30)
    def test_batas_halaman_daftar_dokter_lebih_besar_dari_legalitas(self):
        self.assertEqual(dokumen_services.buat_ekstraktor(JenisDokumen.DAFTAR_DOKTER_AKTIF).maks_halaman, 30)
        self.assertEqual(dokumen_services.buat_ekstraktor(JenisDokumen.SIP).maks_halaman, 5)
        self.assertEqual(dokumen_services.buat_ekstraktor().maks_halaman, 5)


class UploadDanEkstraksiTests(SDMTestCase):
    def test_upload_daftar_dokter_valid_tersimpan_privat_dengan_nama_uuid(self):
        dokumen, hasil, kandidat = self.upload_daftar(berkas=unggah_pdf_daftar("../Daftar Dokter <RS>.pdf"))

        self.assertEqual((dokumen.kredensial, dokumen.jenis), (self.kredensial, JenisDokumen.DAFTAR_DOKTER_AKTIF))
        self.assertEqual(dokumen.nama_file_asli, "Daftar Dokter <RS>.pdf")
        self.assertRegex(dokumen.file.name, r"^daftar_dokter/[0-9a-f]{32}\.pdf$")
        self.assertTrue((Path(self.media_root) / dokumen.file.name).is_file())
        self.assertEqual(dokumen.diupload_oleh, self.admin)
        self.assertEqual(dokumen.status_proses, StatusProses.EXTRACTED)
        self.assertEqual(len(kandidat), 8)
        log = LogDaftarDokter.objects.filter(kredensial=self.kredensial).values_list("aksi", flat=True)
        self.assertEqual(set(log), {AksiLog.UPLOAD, AksiLog.EKSTRAKSI})

    def test_file_invalid_ditolak_tanpa_dokumen(self):
        for berkas in (unggah("daftar.docx", b"PK\x03\x04isi"), unggah("daftar.pdf", b""), unggah("daftar.pdf", b"\x89PNG\r\n\x1a\nxx")):
            with self.subTest(nama=berkas.name), self.assertRaises(ValidationError):
                services.upload_daftar_dokter(kredensial=self.kredensial, berkas=berkas, oleh=self.admin)
        self.assertFalse(Dokumen.objects.exists())

    def test_pdf_digital_dibaca_lewat_text_layer_tanpa_ocr(self):
        engine_ocr = mock.Mock()  # tidak boleh dipanggil untuk PDF digital
        ekstraktor = EkstraktorLokal(engine_ocr=engine_ocr, maks_halaman=30)
        with mock.patch("apps.documents.services.buat_ekstraktor", return_value=ekstraktor):
            _, hasil, kandidat = self.upload_daftar(
                berkas=unggah_pdf_daftar(
                    "daftar.pdf", ["DAFTAR DOKTER AKTIF (FIKTIF)", "1 dr. Andi Fiktif", "2 dr. Dedi Uji, Sp.PD"]
                )
            )
        engine_ocr.periksa.assert_not_called()
        self.assertEqual(hasil.metode, MetodeEkstraksi.TEXT_LAYER_PDF)
        self.assertEqual([(k.nama, k.kategori, k.spesialisasi) for k in kandidat],
                         [("dr. Andi Fiktif", UMUM, ""), ("dr. Dedi Uji, Sp.PD", SPESIALIS, "PENYAKIT_DALAM")])  # fmt: skip

    def test_gambar_daftar_dokter_di_ocr_dan_confidence_tersimpan(self):
        self.ekstraktor = EkstraktorPalsu(teks=teks_daftar("dr. Andi Fiktif"), metode=MetodeEkstraksi.OCR_LOKAL, confidence=87.5)
        dokumen, hasil, kandidat = self.upload_daftar(berkas=unggah_png())
        self.assertEqual((dokumen.tipe_file, hasil.metode), ("PNG", MetodeEkstraksi.OCR_LOKAL))
        self.assertEqual(kandidat[0].confidence, 87.5)

    def test_multi_halaman_pdf_dibaca_semua_halaman(self):
        ekstraktor = EkstraktorLokal(engine_ocr=mock.Mock(), maks_halaman=30)
        halaman = [["DAFTAR DOKTER AKTIF (FIKTIF) halaman 1", "1 dr. Andi Fiktif"], ["halaman 2", "2 dr. Budi Contoh"], ["halaman 3", "3 dr. Citra Sintetis, Sp.M"]]
        with mock.patch("apps.documents.services.buat_ekstraktor", return_value=ekstraktor):
            _, hasil, kandidat = self.upload_daftar(berkas=unggah_pdf_daftar("daftar.pdf", *halaman))
        self.assertEqual(hasil.jumlah_halaman, 3)
        self.assertEqual([k.nama for k in kandidat], ["dr. Andi Fiktif", "dr. Budi Contoh", "dr. Citra Sintetis, Sp.M"])

    def test_beberapa_dokumen_semua_current_dan_kandidat_dari_masing_masing(self):
        d1, _, k1 = self.upload_daftar(teks_daftar("dr. Andi Fiktif", "dr. Budi Contoh"))
        d2, _, k2 = self.upload_daftar(teks_daftar("dr. Citra Sintetis, Sp.M"), berkas=unggah_png("hal-2.png"))

        self.assertEqual(set(services.dokumen_daftar_dokter(self.kredensial)), {d1, d2})
        self.assertEqual({k.dokumen for k in k1}, {d1})
        self.assertEqual({k.dokumen for k in k2}, {d2})
        self.assertEqual(len(self.dipakai()), 3)

    def test_ocr_gagal_file_tetap_ada_tanpa_kandidat_lalu_dapat_diulang(self):
        self.ekstraksi_gagal()
        dokumen, hasil, kandidat = self.upload_daftar()
        self.assertEqual((dokumen.status_proses, kandidat), (StatusProses.FAILED, []))

        self.ekstraktor = EkstraktorPalsu(teks=teks_daftar("dr. Andi Fiktif"))
        hasil, kandidat = services.proses_daftar_dokter(dokumen, oleh=self.admin)
        self.assertEqual([k.nama for k in kandidat], ["dr. Andi Fiktif"])
        self.assertEqual(dokumen.hasil_ekstraksi.count(), 2)  # percobaan gagal tetap tersimpan

    def test_ekstraksi_ulang_ditolak_bila_kandidat_sudah_ada(self):
        dokumen, _, _ = self.upload_daftar()
        with self.assertRaisesMessage(services.SDMError, "sudah memiliki kandidat"):
            services.proses_daftar_dokter(dokumen, oleh=self.admin)
        self.assertEqual(len(self.dipakai()), 8)

    def test_keluarkan_dokumen_kandidat_ditandai_dihapus_file_tetap(self):
        dokumen, _, _ = self.upload_daftar()
        services.keluarkan_dokumen(dokumen, oleh=self.admin)
        dokumen.refresh_from_db()
        self.assertFalse(dokumen.is_current)
        self.assertTrue((Path(self.media_root) / dokumen.file.name).is_file())
        self.assertEqual(self.dipakai(), [])
        self.assertEqual(len(self.kandidat(status=StatusKandidat.DIHAPUS)), 8)


class RawImmutableTests(SDMTestCase):
    def test_raw_ocr_tidak_dapat_diubah_dan_tidak_berubah_saat_kandidat_diedit(self):
        _, hasil, kandidat = self.upload_daftar()
        teks_awal, field_awal = hasil.teks_mentah, hasil.field_terparsing

        self.ubah(kandidat[0], nama="dr. Andi Fiktif Koreksi", kategori=SPESIALIS, spesialisasi="MATA")

        hasil.refresh_from_db()
        self.assertEqual((hasil.teks_mentah, hasil.field_terparsing), (teks_awal, field_awal))
        hasil.teks_mentah = "diubah"
        with self.assertRaises(AppendOnlyError):
            hasil.save()
        with self.assertRaises(AppendOnlyError):
            HasilEkstraksi.objects.filter(pk=hasil.pk).update(teks_mentah="x")
        with self.assertRaises(AppendOnlyError):
            hasil.delete()

    def test_nilai_saran_ocr_pada_kandidat_dikunci(self):
        self.upload_daftar()
        kandidat = self.kandidat()[0]
        kandidat.nama_ocr = "diubah"
        with self.assertRaises(AppendOnlyError):
            kandidat.save()
        kandidat = self.kandidat()[0]
        kandidat.kategori_saran = SPESIALIS
        with self.assertRaises(AppendOnlyError):
            kandidat.save()


class KandidatTests(SDMTestCase):
    def setUp(self):
        super().setUp()
        _, self.hasil, _ = self.upload_daftar()

    def test_kandidat_dibuat_dari_parser_dengan_saran_dan_sumber(self):
        data = [(k.nama, k.kategori, k.spesialisasi, k.spesialisasi_lainnya, k.sumber) for k in self.kandidat()]
        self.assertEqual(
            data,
            [
                ("dr. Andi Fiktif", UMUM, "", "", SumberKandidat.OCR),
                ("dr. Budi Contoh", UMUM, "", "", SumberKandidat.OCR),
                ("dr. Citra Sintetis", UMUM, "", "", SumberKandidat.OCR),
                ("dr. Dedi Uji, Sp.PD", SPESIALIS, "PENYAKIT_DALAM", "", SumberKandidat.OCR),
                ("dr. Eka Fiktif, Sp.PD-KGEH", SPESIALIS, "PENYAKIT_DALAM", "", SumberKandidat.OCR),
                ("dr. Fajar Contoh, Sp.M", SPESIALIS, "MATA", "", SumberKandidat.OCR),
                ("dr. Gita Sintetis, Sp.A", SPESIALIS, "LAINNYA", "Anak", SumberKandidat.OCR),
                ("drg. Hana Uji", LAINNYA, "", "", SumberKandidat.OCR),
            ],
        )
        k = self.kandidat()[3]
        self.assertEqual((k.nama_ocr, k.kategori_saran, k.hasil_ekstraksi, k.nomor_baris), (k.nama, SPESIALIS, self.hasil, 6))
        self.assertFalse(k.diedit_manual)

    def test_kandidat_tidak_otomatis_final(self):
        aspek = self.aspek()
        self.assertEqual(aspek.status_daftar_dokter, StatusDaftarDokter.TAHAP_1)
        self.assertIsNone(aspek.daftar_final)
        self.assertFalse(VerifikasiDaftarDokter.objects.exists())
        self.assertIsNone(services.ringkasan_final(aspek))
        self.assertEqual(services.evaluasi_sdm(self.kredensial).butir[0].status, aturan.STATUS_BELUM_LENGKAP)

    def test_edit_nama(self):
        k = self.kandidat()[0]
        self.assertEqual(self.ubah(k, nama="  dr.  Andi   Fiktif Benar "), 1)
        k.refresh_from_db()
        self.assertEqual((k.nama, k.nama_ocr), ("dr. Andi Fiktif Benar", "dr. Andi Fiktif"))
        self.assertTrue(k.diedit_manual)
        self.assertEqual(k.field_diubah, ["nama"])
        log = LogDaftarDokter.objects.get(aksi=AksiLog.UBAH_KANDIDAT)
        self.assertEqual((log.kandidat, log.oleh), (k, self.admin))
        self.assertEqual((log.data["sebelum"]["nama"], log.data["sesudah"]["nama"]), ("dr. Andi Fiktif", "dr. Andi Fiktif Benar"))

    def test_edit_kategori(self):
        k = self.kandidat()[7]  # drg. -> dokter lainnya
        self.ubah(k, kategori=UMUM)
        k.refresh_from_db()
        self.assertEqual((k.kategori, k.kategori_saran, k.field_diubah), (UMUM, LAINNYA, ["kategori"]))
        # Kategori bukan spesialis -> spesialisasi selalu dikosongkan.
        sp = self.kandidat()[3]
        self.ubah(sp, kategori=UMUM)
        sp.refresh_from_db()
        self.assertEqual((sp.kategori, sp.spesialisasi), (UMUM, ""))

    def test_edit_spesialisasi(self):
        k = self.kandidat()[3]
        self.ubah(k, spesialisasi="JANTUNG_PEMBULUH_DARAH")
        k.refresh_from_db()
        self.assertEqual((k.spesialisasi, k.spesialisasi_saran), ("JANTUNG_PEMBULUH_DARAH", "PENYAKIT_DALAM"))
        self.ubah(k, spesialisasi="LAINNYA", spesialisasi_lainnya="Kedokteran nuklir")
        k.refresh_from_db()
        self.assertEqual((k.spesialisasi, k.spesialisasi_lainnya), ("LAINNYA", "Kedokteran nuklir"))
        # Nilai di luar pilihan tidak tersimpan.
        self.ubah(k, kategori="PALSU", spesialisasi="PALSU")
        k.refresh_from_db()
        self.assertEqual((k.kategori, k.spesialisasi), (BELUM, ""))

    def test_nama_kosong_ditolak(self):
        with self.assertRaisesMessage(services.SDMError, "Nama dokter wajib diisi."):
            self.ubah(self.kandidat()[0], nama="  ")

    def test_tambah_dokter_manual(self):
        k = services.tambah_dokter_manual(
            self.kredensial, {"nama": "dr. Joko Manual Fiktif", "kategori": SPESIALIS, "spesialisasi": "PARU", "status_aktif": True},
            oleh=self.admin,
        )  # fmt: skip
        self.assertEqual((k.sumber, k.nama_ocr, k.dokumen, k.kategori, k.spesialisasi), (SumberKandidat.MANUAL, "", None, SPESIALIS, "PARU"))
        self.assertEqual(LogDaftarDokter.objects.filter(aksi=AksiLog.TAMBAH_MANUAL, kandidat=k).count(), 1)
        self.assertEqual(len(self.dipakai()), 9)

    def test_hapus_kandidat_salah_tidak_menghapus_baris_dan_dapat_dipulihkan(self):
        k = self.kandidat()[0]
        services.hapus_kandidat(self.kredensial, k, oleh=self.admin)
        k.refresh_from_db()
        self.assertEqual(k.status, StatusKandidat.DIHAPUS)
        self.assertEqual(len(self.dipakai()), 7)
        self.assertTrue(KandidatDokter.objects.filter(pk=k.pk).exists())
        services.pulihkan_kandidat(self.kredensial, k, oleh=self.admin)
        k.refresh_from_db()
        self.assertEqual(k.status, StatusKandidat.DIPAKAI)


class DuplikatTests(SDMTestCase):
    TEKS = teks_daftar(
        "dr. Andi Fiktif",
        "DR.  ANDI   FIKTIF",  # beda kapitalisasi/spasi tetapi "DR" huruf besar: belum terklasifikasi
        "dr. Budi Contoh, Sp.PD",
        "dr. budi contoh , sp.pd",
        "dr. Citra Sintetis",
        "dr. Citra Sintetis, Sp.M",
        "dr. Dedi Fiktif Sintetis",
        "dr. Dedy Fiktif Sintetis",
        "dr. Eka Uji",
    )

    def setUp(self):
        super().setUp()
        self.upload_daftar(self.TEKS)

    def pasangan(self):
        return {(d.a.nama, d.b.nama): d.jenis for d in services.duplikat_belum_diputuskan(self.kredensial)}

    def test_duplikat_exact_kapitalisasi_whitespace_dan_gelar_terdeteksi(self):
        self.assertEqual(
            self.pasangan(),
            {
                ("dr. Andi Fiktif", "DR. ANDI FIKTIF"): "SAMA",
                ("dr. Budi Contoh, Sp.PD", "dr. budi contoh , sp.pd"): "SAMA",
                ("dr. Citra Sintetis", "dr. Citra Sintetis, Sp.M"): "GELAR_BERBEDA",
                ("dr. Dedi Fiktif Sintetis", "dr. Dedy Fiktif Sintetis"): "MIRIP",
            },
        )

    def test_exact_setelah_normalisasi(self):
        teks = teks_daftar("dr. Fina Uji", "dr. Fina Uji")
        self.upload_daftar(teks, berkas=unggah_png())
        self.assertEqual(self.pasangan().get(("dr. Fina Uji", "dr. Fina Uji")), "SAMA")

    def test_duplikat_tidak_digabung_otomatis(self):
        self.assertEqual(len(self.dipakai()), 9)
        self.assertFalse(self.kandidat(status=StatusKandidat.DIGABUNG))
        masalah = services.masalah_tahap_1(self.kredensial)
        self.assertTrue(any("kemungkinan duplikat belum diputuskan" in m for m in masalah))
        with self.assertRaises(services.SDMTidakValid):
            services.konfirmasi_tahap_1(self.kredensial, oleh=self.admin)

    def test_gabungkan_duplikat(self):
        a, b = self.kandidat_nama("dr. Budi Contoh, Sp.PD"), self.kandidat_nama("dr. budi contoh , sp.pd")
        services.gabungkan_duplikat(self.kredensial, dipertahankan=a, digabung=b, oleh=self.admin)
        b.refresh_from_db()
        self.assertEqual((b.status, b.digabung_ke), (StatusKandidat.DIGABUNG, a))
        self.assertNotIn(("dr. Budi Contoh, Sp.PD", "dr. budi contoh , sp.pd"), self.pasangan())
        log = LogDaftarDokter.objects.get(aksi=AksiLog.GABUNG_DUPLIKAT)
        self.assertEqual((log.kandidat, log.kandidat_lain), (b, a))
        self.assertEqual(len(self.dipakai()), 8)

    def test_tetap_pisah(self):
        a, b = self.kandidat_nama("dr. Citra Sintetis"), self.kandidat_nama("dr. Citra Sintetis, Sp.M")
        services.tetap_pisah(self.kredensial, b, a, oleh=self.admin)
        services.tetap_pisah(self.kredensial, a, b, oleh=self.admin)  # idempoten
        self.assertNotIn(("dr. Citra Sintetis", "dr. Citra Sintetis, Sp.M"), self.pasangan())
        self.assertEqual(LogDaftarDokter.objects.filter(aksi=AksiLog.TETAP_PISAH).count(), 1)
        self.assertEqual(len(self.dipakai()), 9)  # keduanya tetap dihitung

    def test_semua_duplikat_diputuskan_lalu_tahap_1_lolos_dan_tidak_double_count(self):
        def k(nama):
            return self.kandidat_nama(nama)

        andi_besar = k("DR. ANDI FIKTIF")
        services.gabungkan_duplikat(self.kredensial, dipertahankan=k("dr. Andi Fiktif"), digabung=andi_besar, oleh=self.admin)
        services.gabungkan_duplikat(self.kredensial, dipertahankan=k("dr. Budi Contoh, Sp.PD"), digabung=k("dr. budi contoh , sp.pd"), oleh=self.admin)
        services.tetap_pisah(self.kredensial, k("dr. Citra Sintetis"), k("dr. Citra Sintetis, Sp.M"), oleh=self.admin)
        services.gabungkan_duplikat(self.kredensial, dipertahankan=k("dr. Dedi Fiktif Sintetis"), digabung=k("dr. Dedy Fiktif Sintetis"), oleh=self.admin)

        snapshot = services.konfirmasi_tahap_1(self.kredensial, oleh=self.admin)
        self.assertEqual(snapshot.ringkasan["total"], 6)
        self.assertEqual(snapshot.ringkasan["dokter_umum"], 4)  # Andi, Citra, Dedi, Eka
        self.assertEqual(snapshot.dokter.count(), 9)  # baris digabung tetap tercatat untuk audit

    def test_pasangan_kredensial_lain_ditolak(self):
        lain = self.buat_kredensial(faskes=self.buat_faskes("K002", "RS Beta"))
        self.upload_daftar(teks_daftar("dr. Andi Fiktif"), kredensial=lain)
        milik_lain = self.kandidat(kredensial=lain)[0]
        milik_sendiri = self.kandidat_nama("dr. Andi Fiktif")
        with self.assertRaises(services.SDMError):
            services.gabungkan_duplikat(self.kredensial, dipertahankan=milik_sendiri, digabung=milik_lain, oleh=self.admin)
        with self.assertRaises(services.SDMError):
            services.tetap_pisah(self.kredensial, milik_sendiri, milik_lain, oleh=self.admin)
        milik_lain.refresh_from_db()
        self.assertEqual(milik_lain.status, StatusKandidat.DIPAKAI)


class VerifikasiDuaTahapTests(SDMTestCase):
    def setUp(self):
        super().setUp()
        self.upload_daftar()

    def test_tahap_1_membuat_snapshot_dan_mengunci_salinan_kerja(self):
        k = self.kandidat()[0]
        self.ubah(k, nama="dr. Andi Fiktif Koreksi")
        services.hapus_kandidat(self.kredensial, self.kandidat()[1], oleh=self.admin)

        snapshot = services.konfirmasi_tahap_1(self.kredensial, oleh=self.admin)

        self.assertEqual((snapshot.tahap, snapshot.diverifikasi_oleh, snapshot.kredensial), (TahapVerifikasi.TAHAP_1, self.admin, self.kredensial))
        self.assertEqual(snapshot.dokter.count(), 8)
        baris = snapshot.dokter.get(kandidat=k)
        self.assertEqual((baris.nama_ocr, baris.nama, baris.diedit_manual, baris.field_diubah), ("dr. Andi Fiktif", "dr. Andi Fiktif Koreksi", True, ["nama"]))
        self.assertEqual(snapshot.dokter.filter(status_kandidat=StatusKandidat.DIHAPUS).count(), 1)
        self.assertEqual(snapshot.ringkasan["total"], 7)
        self.assertEqual(len(snapshot.dokumen_sumber), 1)
        self.assertEqual(self.aspek().status_daftar_dokter, StatusDaftarDokter.MENUNGGU_REVIEW)
        self.assertTrue(LogDaftarDokter.objects.filter(aksi=AksiLog.VERIFIKASI_TAHAP_1, verifikasi=snapshot, oleh=self.admin).exists())
        # Salinan kerja terkunci setelah Tahap 1.
        for aksi in (
            lambda: self.ubah(self.kandidat()[2], nama="dr. Lain"),
            lambda: services.tambah_dokter_manual(self.kredensial, {"nama": "dr. Baru Fiktif", "kategori": UMUM}, oleh=self.admin),
            lambda: services.hapus_kandidat(self.kredensial, self.kandidat()[2], oleh=self.admin),
            lambda: services.upload_daftar_dokter(kredensial=self.kredensial, berkas=unggah_png(), oleh=self.admin),
        ):
            with self.assertRaisesMessage(services.SDMError, "Kembali ke Verifikasi Tahap 1"):
                aksi()

    def test_tahap_1_ditolak_bila_masih_ada_belum_terklasifikasi(self):
        services.tambah_dokter_manual(self.kredensial, {"nama": "dr. Tanpa Kategori", "kategori": BELUM, "status_aktif": True}, oleh=self.admin)
        services.tambah_dokter_manual(self.kredensial, {"nama": "dr. Spesialis Kosong", "kategori": SPESIALIS, "status_aktif": True}, oleh=self.admin)
        with self.assertRaises(services.SDMTidakValid) as ctx:
            services.konfirmasi_tahap_1(self.kredensial, oleh=self.admin)
        pesan = " ".join(ctx.exception.errors["__all__"])
        self.assertIn("Belum terklasifikasi: dr. Tanpa Kategori", pesan)
        self.assertIn("belum dipilih spesialisasinya: dr. Spesialis Kosong", pesan)
        self.assertFalse(VerifikasiDaftarDokter.objects.exists())

    def test_belum_terklasifikasi_tidak_aktif_boleh_tersisa(self):
        services.tambah_dokter_manual(self.kredensial, {"nama": "dr. Tidak Aktif Fiktif", "kategori": BELUM, "status_aktif": False}, oleh=self.admin)
        snapshot = services.konfirmasi_tahap_1(self.kredensial, oleh=self.admin)
        self.assertEqual(snapshot.ringkasan["total"], 8)  # tidak aktif tidak dihitung

    def test_tahap_1_ditolak_tanpa_dokumen(self):
        lain = self.buat_kredensial(faskes=self.buat_faskes("K002", "RS Beta"))
        services.tambah_dokter_manual(lain, {"nama": "dr. Manual Fiktif", "kategori": UMUM, "status_aktif": True}, oleh=self.admin)
        with self.assertRaises(services.SDMTidakValid) as ctx:
            services.konfirmasi_tahap_1(lain, oleh=self.admin)
        self.assertIn("Belum ada dokumen daftar dokter", ctx.exception.errors["__all__"][0])

    def test_tahap_2_tidak_bisa_sebelum_tahap_1(self):
        with self.assertRaisesMessage(services.SDMError, "Verifikasi Tahap 1 belum dikonfirmasi"):
            services.konfirmasi_final(self.kredensial, tahap_1="", oleh=self.admin)
        self.assertIsNone(self.aspek().daftar_final)

    def test_tahap_2_finalisasi_menyalin_snapshot_tahap_1(self):
        tahap_1 = services.konfirmasi_tahap_1(self.kredensial, oleh=self.admin)
        final = services.konfirmasi_final(self.kredensial, tahap_1=tahap_1.pk, oleh=self.admin)

        aspek = self.aspek()
        self.assertEqual((aspek.status_daftar_dokter, aspek.daftar_final), (StatusDaftarDokter.FINAL, final))
        self.assertEqual((final.tahap, final.berdasarkan, final.diverifikasi_oleh), (TahapVerifikasi.FINAL, tahap_1, self.admin))
        self.assertEqual(
            list(final.dokter.values_list("kandidat_id", "nama", "kategori", "spesialisasi", "status_aktif", "status_kandidat")),
            list(tahap_1.dokter.values_list("kandidat_id", "nama", "kategori", "spesialisasi", "status_aktif", "status_kandidat")),
        )
        self.assertTrue(LogDaftarDokter.objects.filter(aksi=AksiLog.VERIFIKASI_FINAL, verifikasi=final).exists())
        with self.assertRaisesMessage(services.SDMError, "sudah final"):
            services.konfirmasi_final(self.kredensial, tahap_1=tahap_1.pk, oleh=self.admin)

    def test_tahap_2_ditolak_bila_snapshot_yang_direview_sudah_berubah(self):
        lama = services.konfirmasi_tahap_1(self.kredensial, oleh=self.admin)
        services.kembali_ke_tahap_1(self.kredensial, oleh=self.admin)
        baru = services.konfirmasi_tahap_1(self.kredensial, oleh=self.admin)
        with self.assertRaisesMessage(services.SDMError, "sudah berubah"):
            services.konfirmasi_final(self.kredensial, tahap_1=lama.pk, oleh=self.admin)
        services.konfirmasi_final(self.kredensial, tahap_1=baru.pk, oleh=self.admin)

    def test_final_immutable_dan_histori_tetap_saat_dibuka_kembali(self):
        final = self.finalkan()
        baris = final.dokter.first()
        baris.nama = "diubah"
        with self.assertRaises(AppendOnlyError):
            baris.save()
        with self.assertRaises(AppendOnlyError):
            DokterTerverifikasi.objects.filter(verifikasi=final).update(nama="x")
        with self.assertRaises(AppendOnlyError):
            DokterTerverifikasi.objects.filter(verifikasi=final).delete()
        with self.assertRaises(AppendOnlyError):
            final.delete()

        services.kembali_ke_tahap_1(self.kredensial, oleh=self.admin)
        aspek = self.aspek()
        self.assertEqual((aspek.status_daftar_dokter, aspek.daftar_final), (StatusDaftarDokter.TAHAP_1, None))
        self.assertEqual(VerifikasiDaftarDokter.objects.filter(kredensial=self.kredensial).count(), 2)  # histori utuh
        self.assertEqual(final.dokter.count(), 8)
        log = LogDaftarDokter.objects.get(aksi=AksiLog.KEMBALI_TAHAP_1)
        self.assertEqual(log.data["daftar_final"], final.pk)

    def test_snapshot_tidak_dapat_dimasukkan_ke_kredensial_lain(self):
        final = self.finalkan()
        lain = self.buat_kredensial(faskes=self.buat_faskes("K002", "RS Beta"))
        self.upload_daftar(kredensial=lain)
        services.konfirmasi_tahap_1(lain, oleh=self.admin)
        # Id snapshot milik kredensial A dikirim untuk kredensial B -> ditolak.
        with self.assertRaisesMessage(services.SDMError, "sudah berubah"):
            services.konfirmasi_final(lain, tahap_1=final.berdasarkan_id, oleh=self.admin)
        with self.assertRaises(services.SDMError):
            services.simpan_perubahan_kandidat(lain, [(self.kandidat()[0], {"nama": "dr. Penyusup"})], oleh=self.admin)


class PerhitunganTests(SDMTestCase):
    def test_jumlah_umum_spesialis_total_dan_17_kategori(self):
        final = self.finalkan()
        ringkasan = services.ringkasan_final(self.aspek())
        self.assertEqual((ringkasan["dokter_umum"], ringkasan["dokter_spesialis"], ringkasan["dokter_lainnya"]), (3, 4, 1))
        self.assertEqual(ringkasan["total"], 8)
        self.assertEqual(ringkasan["per_spesialisasi"]["PENYAKIT_DALAM"], 2)
        self.assertEqual(ringkasan["per_spesialisasi"]["MATA"], 1)
        self.assertEqual(ringkasan["per_spesialisasi"]["THT_KL"], 0)
        self.assertEqual(set(ringkasan["per_spesialisasi"]), set(katalog.KODE_SPESIALISASI_RESMI))
        self.assertEqual((ringkasan["spesialis_lain"], ringkasan["spesialisasi_lain"]), (1, {"Anak": 1}))
        self.assertEqual(final.ringkasan, ringkasan)

        hasil = services.evaluasi_sdm(self.kredensial)
        butir = {b.kode: b for b in hasil.butir}
        self.assertEqual((butir["spesialis_PENYAKIT_DALAM"].nilai, butir["spesialis_PENYAKIT_DALAM"].keterangan), (1, "Ada"))
        self.assertEqual((butir["spesialis_THT_KL"].nilai, butir["spesialis_THT_KL"].keterangan), (0, "Tidak"))
        self.assertEqual(sum(b.nilai for k, b in butir.items() if k.startswith("spesialis_")), 2)  # Anak tidak ikut

    def test_semua_17_kategori_resmi_ada(self):
        nama = ["Andi", "Bayu", "Cahya", "Dimas", "Elok", "Farah", "Gilang", "Hesti", "Irfan", "Jihan", "Kevin",
                "Laras", "Mahes", "Nadia", "Oscar", "Putri", "Rizal"]  # fmt: skip
        gelar = ["PD", "B", "M", "THT-KL", "N", "JP", "KJ", "P", "OT", "U", "BS", "BTKV", "BM", "An", "KFR", "Rad", "GK"]
        baris = [f"dr. {n} Fiktif, Sp.{g}" for n, g in zip(nama, gelar, strict=True)]
        self.finalkan(teks_daftar("dr. Umum Fiktif", *baris))
        ringkasan = services.ringkasan_final(self.aspek())
        self.assertEqual(ringkasan["per_spesialisasi"], {kode: 1 for kode in katalog.KODE_SPESIALISASI_RESMI})
        hasil = services.evaluasi_sdm(self.kredensial)
        self.assertEqual(sum(b.nilai for b in hasil.butir if b.kode.startswith("spesialis_")), 17)

    def test_tidak_aktif_dan_digabung_tidak_dihitung(self):
        self.upload_daftar()
        self.ubah(self.kandidat()[0], status_aktif=False)
        services.tambah_dokter_manual(self.kredensial, {"nama": "dr. Andi Fiktif", "kategori": UMUM, "status_aktif": True}, oleh=self.admin)
        manual = self.kandidat(sumber=SumberKandidat.MANUAL)[0]
        services.gabungkan_duplikat(self.kredensial, dipertahankan=self.kandidat()[0], digabung=manual, oleh=self.admin)
        self.finalkan()
        self.assertEqual(services.ringkasan_final(self.aspek())["dokter_umum"], 2)

    def test_dokter_umum_1_sampai_5_bernilai_1(self):
        self.finalkan(daftar_dokter_umum(5))
        hasil = services.evaluasi_sdm(self.kredensial)
        self.assertEqual((hasil.butir[0].nilai, hasil.butir[0].status), (1, aturan.STATUS_FINAL))

    def test_dokter_umum_lebih_dari_6_bernilai_2(self):
        self.finalkan(daftar_dokter_umum(7))
        hasil = services.evaluasi_sdm(self.kredensial)
        self.assertEqual((hasil.butir[0].nilai, hasil.butir[0].status), (2, aturan.STATUS_FINAL))

    def test_dokter_umum_tepat_6_needs_review_dan_tidak_final(self):
        self.finalkan(daftar_dokter_umum(6))
        hasil = services.evaluasi_sdm(self.kredensial, jawaban=jawaban_manual())
        self.assertEqual(services.ringkasan_final(self.aspek())["dokter_umum"], 6)
        self.assertEqual((hasil.butir[0].nilai, hasil.butir[0].status), (None, aturan.STATUS_PERLU_KONFIRMASI))
        self.assertFalse(hasil.final)
        self.assertIsNone(hasil.nilai_aspek)
        self.assertIn("Perlu konfirmasi aturan jumlah dokter umum tepat 6", hasil.pesan)


class SimpanAspekSDMTests(SDMTestCase):
    def test_draft_belum_lengkap_diperbolehkan(self):
        aspek = services.simpan_aspek_sdm(self.kredensial, {"apoteker": JawabanSDM.YA}, oleh=self.admin, lengkap=False)
        self.assertEqual((aspek.apoteker, aspek.perawat), (JawabanSDM.YA, JawabanSDM.BELUM_DIJAWAB))
        self.assertIsNone(aspek.nilai_aspek_a)
        self.assertFalse(services.sdm_lengkap(self.kredensial))

    def test_pilihan_manual_tersimpan_dan_dinilai(self):
        self.finalkan()
        jawaban = jawaban_manual(JawabanSDM.TIDAK, apoteker=JawabanSDM.YA, dokter_ruang_gawat_darurat=JawabanSDM.YA,
                                 tenaga_kebersihan=JawabanSDM.YA, sertifikasi_hiperkes=JawabanSDM.YA)  # fmt: skip
        aspek = services.simpan_aspek_sdm(self.kredensial, jawaban, oleh=self.admin, lengkap=True)
        # dokter umum 3 -> 1; PD + Mata -> 2; apoteker + dokter IGD -> 2; kebersihan -> 1; hiperkes -> 1
        self.assertEqual(aspek.nilai_aspek_a, 7)
        self.assertEqual(aspek.rincian_nilai["status"], aturan.STATUS_FINAL)
        self.assertEqual((aspek.daftar_final_dinilai, aspek.dinilai_oleh), (aspek.daftar_final, self.admin))
        self.assertTrue(services.sdm_lengkap(self.kredensial))
        self.kredensial.refresh_from_db()
        self.assertEqual(self.kredensial.status, "DRAFT")  # status kredensial tidak diubah oleh SDM

    def test_dokter_igd_tidak_disimpulkan_dari_daftar_dokter(self):
        self.finalkan()
        aspek = self.aspek()
        self.assertEqual(aspek.dokter_ruang_gawat_darurat, JawabanSDM.BELUM_DIJAWAB)
        hasil = services.evaluasi_sdm(self.kredensial)
        self.assertIsNone({b.kode: b for b in hasil.butir}["dokter_ruang_gawat_darurat"].nilai)

    def test_lanjut_membutuhkan_daftar_final(self):
        self.upload_daftar()
        with self.assertRaises(services.SDMTidakValid) as ctx:
            services.simpan_aspek_sdm(self.kredensial, jawaban_manual(), oleh=self.admin, lengkap=True)
        self.assertIn("Daftar dokter aktif belum FINAL", ctx.exception.errors["__all__"][0])
        services.konfirmasi_tahap_1(self.kredensial, oleh=self.admin)
        with self.assertRaises(services.SDMTidakValid):
            services.simpan_aspek_sdm(self.kredensial, jawaban_manual(), oleh=self.admin, lengkap=True)
        self.assertEqual(self.aspek().apoteker, JawabanSDM.BELUM_DIJAWAB)  # tidak ada yang tersimpan sebagian

    def test_lanjut_membutuhkan_semua_pilihan_manual(self):
        self.finalkan()
        with self.assertRaises(services.SDMTidakValid) as ctx:
            services.simpan_aspek_sdm(
                self.kredensial, jawaban_manual(perawat=JawabanSDM.BELUM_DIJAWAB, sertifikasi_btls=JawabanSDM.BELUM_DIJAWAB),
                oleh=self.admin, lengkap=True,
            )  # fmt: skip
        self.assertEqual(set(ctx.exception.errors), {"perawat", "sertifikasi_btls"})
        self.assertEqual(ctx.exception.errors["perawat"], ["Pilih Ada atau Tidak."])
        self.assertEqual(ctx.exception.errors["sertifikasi_btls"], ["Pilih Ya atau Tidak."])

    def test_lanjut_ditolak_bila_dokter_umum_tepat_6(self):
        self.finalkan(daftar_dokter_umum(6))
        with self.assertRaises(services.SDMTidakValid) as ctx:
            services.simpan_aspek_sdm(self.kredensial, jawaban_manual(), oleh=self.admin, lengkap=True)
        self.assertEqual(ctx.exception.errors["__all__"], ["Jumlah dokter umum perlu dikonfirmasi sebelum dapat dilanjutkan."])
        self.assertIsNone(self.aspek().nilai_aspek_a)
        self.assertFalse(services.sdm_lengkap(self.kredensial))
        # Draft tetap boleh.
        services.simpan_aspek_sdm(self.kredensial, jawaban_manual(), oleh=self.admin, lengkap=False)
        self.assertEqual(self.aspek().apoteker, JawabanSDM.YA)

    def test_lanjut_ditolak_bila_dokter_umum_0(self):
        self.finalkan(teks_daftar("dr. Spesialis Fiktif, Sp.PD"))
        with self.assertRaises(services.SDMTidakValid) as ctx:
            services.simpan_aspek_sdm(self.kredensial, jawaban_manual(), oleh=self.admin, lengkap=True)
        self.assertEqual(ctx.exception.errors["__all__"], ["Jumlah dokter umum perlu dikonfirmasi sebelum dapat dilanjutkan."])

    def test_nilai_tercatat_dikosongkan_saat_draft_atau_daftar_dibuka_kembali(self):
        self.finalkan()
        services.simpan_aspek_sdm(self.kredensial, jawaban_manual(), oleh=self.admin, lengkap=True)
        self.assertIsNotNone(self.aspek().nilai_aspek_a)
        services.kembali_ke_tahap_1(self.kredensial, oleh=self.admin)
        self.assertIsNone(self.aspek().nilai_aspek_a)
        self.assertFalse(services.sdm_lengkap(self.kredensial))

    def test_nilai_tidak_dikenal_ditolak_juga_saat_draft(self):
        with self.assertRaises(services.SDMTidakValid):
            services.simpan_aspek_sdm(self.kredensial, {"apoteker": "MUNGKIN"}, oleh=self.admin, lengkap=False)

    def test_constraint_database_menolak_nilai_tidak_valid(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            type(self.aspek()).objects.filter(kredensial=self.kredensial).update(apoteker="MUNGKIN")
        self.upload_daftar()
        with self.assertRaises(IntegrityError), transaction.atomic():
            KandidatDokter.objects.filter(kredensial=self.kredensial).update(kategori=UMUM, spesialisasi="MATA")

    def test_kredensial_terkunci_tidak_dapat_diubah(self):
        self.upload_daftar()
        type(self.kredensial).objects.filter(pk=self.kredensial.pk).update(status="READY_FOR_EXPORT")
        self.kredensial.refresh_from_db()
        with self.assertRaises(services.SDMError):
            services.simpan_aspek_sdm(self.kredensial, jawaban_manual(), oleh=self.admin, lengkap=False)
        with self.assertRaises(services.SDMError):
            services.konfirmasi_tahap_1(self.kredensial, oleh=self.admin)
