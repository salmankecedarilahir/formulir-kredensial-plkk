"""Aturan nilai Aspek Lainnya (apps/scoring/aspek_lainnya.py) dan service, tanpa HTTP."""

from unittest import mock

from django.db import IntegrityError, transaction
from django.test import SimpleTestCase

from apps.aspek_lainnya import katalog, services
from apps.aspek_lainnya.models import AksiLogAspekLainnya, AspekLainnya, LogAspekLainnya
from apps.documents.models import AppendOnlyError
from apps.kredensial.models import Kredensial, StatusKredensial
from apps.scoring import aspek_lainnya as aturan
from apps.scoring.sdm import NilaiButir

from .base import BELUM, AspekLainnyaTestCase, jawaban, jawaban_maks, jawaban_min


def hitung(data):
    return aturan.hitung_nilai_aspek_lainnya(butir=katalog.SEMUA_BUTIR, jawaban=data, belum_dijawab=BELUM)


class NilaiAspekLainnyaTests(SimpleTestCase):
    def test_semua_belum_dijawab_belum_lengkap_tanpa_nilai(self):
        hasil = hitung(jawaban())
        self.assertEqual(hasil.status, aturan.STATUS_BELUM_LENGKAP)
        self.assertFalse(hasil.final)
        self.assertIsNone(hasil.nilai_aspek)  # BUKAN 0
        self.assertEqual(hasil.subtotal_sementara, 0)
        self.assertEqual(hasil.nilai_maks, 8)
        self.assertIn("4 butir belum dijawab.", hasil.pesan)
        self.assertTrue(all(b.nilai is None for b in hasil.butir))

    def test_jawaban_kosong_dan_none_dianggap_belum_dijawab(self):
        self.assertEqual(hitung({}).status, aturan.STATUS_BELUM_LENGKAP)
        butir = hitung({"standar_pelayanan": None, "kesediaan_aplikasi_plkk": ""}).butir
        self.assertEqual([b.status for b in butir], [aturan.STATUS_BELUM_LENGKAP] * 4)

    def test_belum_dijawab_berbeda_dari_tidak(self):
        tidak = hitung(jawaban_min())
        belum = hitung(jawaban())
        self.assertEqual((tidak.status, tidak.nilai_aspek), (aturan.STATUS_FINAL, 0))
        self.assertEqual((belum.status, belum.nilai_aspek), (aturan.STATUS_BELUM_LENGKAP, None))
        satu_belum = hitung(jawaban_min(kesediaan_logo_media_informasi=BELUM))
        self.assertIsNone(satu_belum.nilai_aspek)
        self.assertEqual(satu_belum.butir[3].status, aturan.STATUS_BELUM_LENGKAP)
        self.assertIsNone(satu_belum.butir[3].nilai)
        self.assertEqual(satu_belum.butir[0].nilai, 0)

    def test_sebagian_hanya_subtotal_sementara(self):
        hasil = hitung(jawaban(standar_pelayanan="YA", kesediaan_aplikasi_plkk="TIDAK"))
        self.assertFalse(hasil.final)
        self.assertIsNone(hasil.nilai_aspek)
        self.assertEqual(hasil.subtotal_sementara, 2)
        self.assertIn("2 butir belum dijawab.", hasil.pesan)

    def test_semua_minimum_menghasilkan_0(self):
        hasil = hitung(jawaban_min())
        self.assertTrue(hasil.final)
        self.assertEqual(hasil.nilai_aspek, 0)
        self.assertEqual(hasil.pesan, ())

    def test_semua_maksimum_menghasilkan_8(self):
        hasil = hitung(jawaban_maks())
        self.assertTrue(hasil.final)
        self.assertEqual(hasil.nilai_aspek, 8)
        self.assertEqual([b.nilai for b in hasil.butir], [2, 2, 2, 2])

    def test_kombinasi_dihitung_manual(self):
        # Standar pelayanan Ya 2, Prosedur Tidak 0, Aplikasi PLKK Ya 2, Logo & media Tidak 0 -> 4
        data = jawaban(
            standar_pelayanan="YA",
            prosedur_administrasi_pelaporan="TIDAK",
            kesediaan_aplikasi_plkk="YA",
            kesediaan_logo_media_informasi="TIDAK",
        )
        hasil = hitung(data)
        self.assertEqual(hasil.nilai_aspek, 4)
        self.assertEqual([b.nilai for b in hasil.butir], [2, 0, 2, 0])
        self.assertEqual(hitung(jawaban_min(prosedur_administrasi_pelaporan="YA")).nilai_aspek, 2)
        self.assertEqual(hitung(jawaban_maks(standar_pelayanan="TIDAK")).nilai_aspek, 6)

    def test_kode_tidak_dikenal_ditolak(self):
        for salah in ("ya", "2", "MILIK", "SEWA_PINJAM_PAKAI"):
            with self.subTest(jawaban=salah), self.assertRaises(aturan.JawabanTidakDikenal):
                hitung(jawaban_maks(standar_pelayanan=salah))

    def test_pilihan_tanpa_nilai_perlu_konfirmasi_tidak_final(self):
        butir = katalog.SEMUA_BUTIR[0]
        tanpa_nilai = katalog.Butir(butir.kode, butir.nomor, butir.label, (katalog.Pilihan("TIDAK", "Tidak", 0), katalog.Pilihan("YA", "Ya", None)))
        hasil = aturan.hitung_nilai_aspek_lainnya(
            butir=(tanpa_nilai, *katalog.SEMUA_BUTIR[1:]), jawaban=jawaban_maks(), belum_dijawab=BELUM
        )
        self.assertEqual(hasil.status, aturan.STATUS_PERLU_KONFIRMASI)
        self.assertIsNone(hasil.nilai_aspek)
        self.assertEqual(hasil.subtotal_sementara, 6)
        self.assertIn("Perlu konfirmasi aturan nilai: Standar pelayanan - Ya", hasil.pesan)

    def test_modul_tidak_menghitung_bobot_atau_nilai_akhir(self):
        for nama in dir(aturan):
            self.assertNotRegex(nama.lower(), r"bobot|tertimbang|akhir|persen|kategori|319")


class ValidasiServiceTests(SimpleTestCase):
    def test_draft_boleh_belum_dijawab(self):
        self.assertEqual(services.validasi_jawaban(jawaban(), lengkap=False), {})
        self.assertEqual(services.validasi_jawaban({}, lengkap=False), {})
        self.assertEqual(services.validasi_jawaban(jawaban(standar_pelayanan="YA"), lengkap=False), {})

    def test_pilihan_tidak_valid_ditolak_juga_saat_draft(self):
        for lengkap in (False, True):
            errors = services.validasi_jawaban(jawaban_maks(kesediaan_aplikasi_plkk="ADA"), lengkap=lengkap)
            self.assertEqual(errors, {"kesediaan_aplikasi_plkk": ["Pilihan tidak valid."]})

    def test_lanjut_wajib_semua_butir(self):
        errors = services.validasi_jawaban(jawaban_maks(standar_pelayanan=BELUM), lengkap=True)
        self.assertEqual(errors, {"standar_pelayanan": ["Pilih salah satu jawaban."]})
        self.assertEqual(len(services.validasi_jawaban(jawaban(), lengkap=True)), 4)
        self.assertEqual(services.validasi_jawaban(jawaban_min(), lengkap=True), {})

    def test_lanjut_ditolak_bila_ada_perlu_konfirmasi(self):
        hasil_palsu = aturan.HasilNilaiAspekLainnya(
            butir=(NilaiButir("standar_pelayanan", "Standar pelayanan", None, aturan.STATUS_PERLU_KONFIRMASI, "Perlu konfirmasi"),),
            status=aturan.STATUS_PERLU_KONFIRMASI,
            nilai_aspek=None,
            subtotal_sementara=0,
            nilai_maks=8,
        )
        with mock.patch.object(services, "evaluasi_aspek_lainnya", return_value=hasil_palsu):
            errors = services.validasi_jawaban(jawaban_maks(), lengkap=True)
        self.assertEqual(errors, {"standar_pelayanan": ["Perlu konfirmasi"]})

    def test_kunci_di_luar_katalog_diabaikan(self):
        data = jawaban_maks(nilai_aspek_c="8", kredensial_id="99", subtotal="100")
        self.assertEqual(services.validasi_jawaban(data, lengkap=True), {})
        self.assertEqual(services.evaluasi_aspek_lainnya(jawaban=data).nilai_aspek, 8)


class SimpanAspekLainnyaTests(AspekLainnyaTestCase):
    def muat(self):
        return AspekLainnya.objects.get(kredensial=self.kredensial)

    def test_kredensial_baru_punya_baris_kosong(self):
        aspek = AspekLainnya.objects.get(kredensial=self.kredensial)
        self.assertEqual(set(aspek.jawaban().values()), {BELUM})
        self.assertIsNone(aspek.nilai_aspek_c)
        self.assertFalse(services.aspek_lainnya_lengkap(self.kredensial))

    def test_draft_kosong_sebagian_dan_lengkap_boleh(self):
        for data in (jawaban(), jawaban(standar_pelayanan="YA"), jawaban_maks()):
            with self.subTest(data=data):
                aspek = services.simpan_aspek_lainnya(self.kredensial, data, oleh=self.admin, lengkap=False)
                self.assertEqual(aspek.jawaban(), data)
                self.assertIsNone(aspek.nilai_aspek_c)  # draft tidak pernah mencatat nilai final

    def test_lanjut_mencatat_c_dari_server_dan_status_tetap(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.IN_PROGRESS)
        self.kredensial.refresh_from_db()
        aspek = services.simpan_aspek_lainnya(self.kredensial, jawaban_maks(standar_pelayanan="TIDAK"), oleh=self.admin, lengkap=True)
        self.assertEqual(aspek.nilai_aspek_c, 6)
        self.assertEqual(aspek.rincian_nilai["nilai_aspek"], 6)
        self.assertEqual(aspek.rincian_nilai["nilai_maks"], 8)
        self.assertEqual([b["nilai"] for b in aspek.rincian_nilai["butir"]], [0, 2, 2, 2])
        self.assertEqual(aspek.dinilai_oleh, self.admin)
        self.assertIsNotNone(aspek.dinilai_pada)
        self.assertEqual(Kredensial.objects.get(pk=self.kredensial.pk).status, StatusKredensial.IN_PROGRESS)
        self.assertTrue(services.aspek_lainnya_lengkap(self.kredensial))

    def test_lanjut_belum_lengkap_ditolak_tanpa_menyimpan(self):
        with self.assertRaises(services.AspekLainnyaTidakValid) as ctx:
            services.simpan_aspek_lainnya(self.kredensial, jawaban_maks(kesediaan_logo_media_informasi=BELUM), oleh=self.admin, lengkap=True)
        self.assertEqual(ctx.exception.errors, {"kesediaan_logo_media_informasi": ["Pilih salah satu jawaban."]})
        self.assertEqual(set(self.muat().jawaban().values()), {BELUM})
        self.assertFalse(LogAspekLainnya.objects.exists())

    def test_draft_setelah_lanjut_mengosongkan_nilai_tercatat(self):
        services.simpan_aspek_lainnya(self.kredensial, jawaban_maks(), oleh=self.admin, lengkap=True)
        services.simpan_aspek_lainnya(self.kredensial, jawaban_maks(), oleh=self.admin, lengkap=False)
        aspek = self.muat()
        self.assertIsNone(aspek.nilai_aspek_c)
        self.assertEqual(aspek.rincian_nilai, {})
        self.assertIsNone(aspek.dinilai_oleh)

    def test_kredensial_terkunci_tidak_dapat_diubah(self):
        for status in (StatusKredensial.READY_FOR_EXPORT, StatusKredensial.WAITING_SIGNED_DOCUMENT, StatusKredensial.COMPLETED):
            with self.subTest(status=status):
                Kredensial.objects.filter(pk=self.kredensial.pk).update(status=status)
                self.kredensial.refresh_from_db()
                for lengkap in (False, True):
                    with self.assertRaises(services.AspekLainnyaError):
                        services.simpan_aspek_lainnya(self.kredensial, jawaban_maks(), oleh=self.admin, lengkap=lengkap)
                self.assertEqual(set(self.muat().jawaban().values()), {BELUM})
        self.assertFalse(LogAspekLainnya.objects.exists())

    def test_check_constraint_database_menolak_kode_asing(self):
        with transaction.atomic(), self.assertRaises(IntegrityError):
            AspekLainnya.objects.filter(kredensial=self.kredensial).update(standar_pelayanan="ADA")
        with transaction.atomic(), self.assertRaises(IntegrityError):
            LogAspekLainnya.objects.create(kredensial=self.kredensial, aksi="HAPUS")


class AuditAspekLainnyaTests(AspekLainnyaTestCase):
    def test_log_mencatat_perubahan_siapa_kapan_dan_nilai(self):
        services.simpan_aspek_lainnya(self.kredensial, jawaban(standar_pelayanan="YA"), oleh=self.admin, lengkap=False)
        services.simpan_aspek_lainnya(self.kredensial, jawaban_maks(), oleh=self.admin, lengkap=True)
        lanjut, draft = LogAspekLainnya.objects.filter(kredensial=self.kredensial)  # terbaru dulu
        self.assertEqual(draft.aksi, AksiLogAspekLainnya.SIMPAN_DRAFT)
        self.assertEqual(draft.perubahan, {"standar_pelayanan": [BELUM, "YA"]})
        self.assertIsNone(draft.nilai_aspek_c)
        self.assertEqual(draft.oleh, self.admin)
        self.assertIsNotNone(draft.pada)
        self.assertEqual(lanjut.aksi, AksiLogAspekLainnya.SIMPAN_LANJUT)
        self.assertEqual(set(lanjut.perubahan), {"prosedur_administrasi_pelaporan", "kesediaan_aplikasi_plkk", "kesediaan_logo_media_informasi"})
        self.assertEqual((lanjut.nilai_aspek_c, lanjut.nilai_sebelumnya), (8, None))

    def test_draft_tanpa_perubahan_tidak_menambah_log(self):
        services.simpan_aspek_lainnya(self.kredensial, jawaban(), oleh=self.admin, lengkap=False)
        self.assertFalse(LogAspekLainnya.objects.exists())
        services.simpan_aspek_lainnya(self.kredensial, jawaban(standar_pelayanan="YA"), oleh=self.admin, lengkap=False)
        services.simpan_aspek_lainnya(self.kredensial, jawaban(standar_pelayanan="YA"), oleh=self.admin, lengkap=False)
        self.assertEqual(LogAspekLainnya.objects.count(), 1)

    def test_lanjut_tanpa_perubahan_tetap_dicatat(self):
        services.simpan_aspek_lainnya(self.kredensial, jawaban_maks(), oleh=self.admin, lengkap=True)
        services.simpan_aspek_lainnya(self.kredensial, jawaban_maks(), oleh=self.admin, lengkap=True)
        terbaru = LogAspekLainnya.objects.first()
        self.assertEqual((terbaru.aksi, terbaru.perubahan, terbaru.nilai_sebelumnya), (AksiLogAspekLainnya.SIMPAN_LANJUT, {}, 8))
        # Draft yang hanya membatalkan nilai tercatat juga dicatat.
        services.simpan_aspek_lainnya(self.kredensial, jawaban_maks(), oleh=self.admin, lengkap=False)
        self.assertEqual(LogAspekLainnya.objects.first().nilai_sebelumnya, 8)
        self.assertEqual(LogAspekLainnya.objects.count(), 3)

    def test_log_append_only(self):
        services.simpan_aspek_lainnya(self.kredensial, jawaban_maks(), oleh=self.admin, lengkap=True)
        log = LogAspekLainnya.objects.get()
        log.nilai_aspek_c = 0
        with self.assertRaises(AppendOnlyError):
            log.save()
        with self.assertRaises(AppendOnlyError):
            log.delete()
        with self.assertRaises(AppendOnlyError):
            LogAspekLainnya.objects.update(nilai_aspek_c=0)
        with self.assertRaises(AppendOnlyError):
            LogAspekLainnya.objects.all().delete()
        self.assertEqual(LogAspekLainnya.objects.get().nilai_aspek_c, 8)
