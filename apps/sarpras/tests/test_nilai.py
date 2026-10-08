"""Aturan nilai Aspek Sarpras (apps/scoring/sarpras.py) dan validasi service, tanpa HTTP."""

from unittest import mock

from django.db import IntegrityError, transaction
from django.test import SimpleTestCase

from apps.kredensial.models import Kredensial, StatusKredensial
from apps.sarpras import katalog, services
from apps.sarpras.models import AksiLogSarpras, AspekSarpras, LogSarpras
from apps.scoring import sarpras as aturan

from .base import BELUM, SarprasTestCase, jawaban, jawaban_maks, jawaban_min


def hitung(data):
    return aturan.hitung_nilai_aspek_sarpras(kelompok=katalog.KELOMPOK, jawaban=data, belum_dijawab=BELUM)


class NilaiSarprasTests(SimpleTestCase):
    def test_semua_belum_dijawab_belum_lengkap_tanpa_nilai(self):
        hasil = hitung(jawaban())
        self.assertEqual(hasil.status, aturan.STATUS_BELUM_LENGKAP)
        self.assertIsNone(hasil.nilai_aspek)
        self.assertEqual(hasil.subtotal_sementara, 0)
        self.assertEqual(hasil.nilai_maks, 57)
        self.assertIn("42 butir belum dijawab.", hasil.pesan)
        self.assertTrue(all(k.nilai is None for k in hasil.kelompok))

    def test_jawaban_kosong_dan_none_dianggap_belum_dijawab(self):
        self.assertEqual(hitung({}).status, aturan.STATUS_BELUM_LENGKAP)
        self.assertEqual(hitung({"genset": None, "ambulans": ""}).butir[6].status, aturan.STATUS_BELUM_LENGKAP)

    def test_sebagian_hanya_subtotal_sementara_bukan_final(self):
        hasil = hitung(jawaban(genset="YA", ambulans="YA", kepemilikan="MILIK"))
        self.assertFalse(hasil.final)
        self.assertIsNone(hasil.nilai_aspek)
        self.assertEqual(hasil.subtotal_sementara, 2 + 2 + 1)
        self.assertIn("39 butir belum dijawab.", hasil.pesan)

    def test_semua_minimum_menghasilkan_0(self):
        hasil = hitung(jawaban_min())
        self.assertTrue(hasil.final)
        self.assertEqual(hasil.nilai_aspek, 0)
        self.assertEqual([k.nilai for k in hasil.kelompok], [0, 0, 0, 0, 0])

    def test_semua_maksimum_menghasilkan_57(self):
        hasil = hitung(jawaban_maks())
        self.assertTrue(hasil.final)
        self.assertEqual(hasil.nilai_aspek, 57)
        self.assertEqual([k.nilai for k in hasil.kelompok], [10, 27, 10, 6, 4])
        self.assertEqual(hasil.pesan, ())

    def test_kombinasi_dihitung_manual(self):
        # Bangunan: Milik 1, jalan utama Tidak 0, Satu arah 0, kendaraan umum Ya 1, parkir roda empat 1,
        #           air bersih Ya 1, genset Ya 2, SPPL Tidak 0                                   -> 6
        # Ruangan: semua Tidak kecuali pemeriksaan 2, gawat darurat 2, laboratorium 1, toilet 1   -> 6
        # Prasarana ruang tunggu: sistem antrian 2, WIFI 1, lainnya Tidak                         -> 3
        # Prasarana lainnya: ambulans 2, gas medik Tidak, APAR 2                                  -> 4
        # Layanan tambahan: homecare Tidak, telemedicine 1, pendaftaran daring 1                  -> 2
        data = jawaban_min(
            kepemilikan="MILIK",
            dilewati_kendaraan_umum="YA",
            tempat_parkir="RODA_EMPAT",
            sarana_air_bersih="YA",
            genset="YA",
            ruang_pemeriksaan="YA",
            ruang_gawat_darurat="YA",
            ruang_laboratorium="YA",
            toilet_pasien="YA",
            sistem_antrian="YA",
            jaringan_internet_wifi="YA",
            ambulans="YA",
            apar="YA",
            telemedicine="YA",
            pendaftaran_antrian_daring="YA",
        )
        hasil = hitung(data)
        self.assertEqual([k.nilai for k in hasil.kelompok], [6, 6, 3, 4, 2])
        self.assertEqual(hasil.nilai_aspek, 21)

    def test_kombinasi_kedua_semua_ya_bernilai_1_saja(self):
        nilai_1 = {b.kode for b in katalog.SEMUA_BUTIR if b.nilai_maks == 1}
        data = jawaban_min(**{kode: katalog.BUTIR[kode].pilihan[-1].kode for kode in nilai_1})
        self.assertEqual(len(nilai_1), 27)
        self.assertEqual(hitung(data).nilai_aspek, 27)

    def test_nilai_setiap_pilihan_tempat_parkir(self):
        for kode, nilai in (("TIDAK_ADA", 0), ("RODA_DUA", 1), ("RODA_EMPAT", 1), ("RODA_DUA_DAN_EMPAT", 2)):
            with self.subTest(pilihan=kode):
                self.assertEqual(hitung(jawaban_min(tempat_parkir=kode)).nilai_aspek, nilai)

    def test_nilai_setiap_pilihan_setiap_butir_sesuai_katalog(self):
        for butir in katalog.SEMUA_BUTIR:
            for pilihan in butir.pilihan:
                with self.subTest(butir=butir.kode, pilihan=pilihan.kode):
                    hasil = hitung(jawaban_min(**{butir.kode: pilihan.kode}))
                    self.assertEqual(hasil.nilai_aspek, pilihan.nilai)

    def test_kode_di_luar_pilihan_butir_ditolak_tidak_pernah_dinilai(self):
        for salah in ("MILIK", "2", "ADA", "ya", BELUM + "X"):
            with self.subTest(jawaban=salah), self.assertRaises(aturan.JawabanTidakDikenal):
                hitung(jawaban_min(genset=salah))

    def test_pilihan_tanpa_nilai_dikonfirmasi_perlu_konfirmasi(self):
        """Katalog sintetis: pilihan dengan nilai None tidak pernah dihitung sebagai nilai final."""
        butir = katalog.Butir("x", 1, "Butir uji", (katalog.Pilihan("A", "A", 0), katalog.Pilihan("B", "B", None)))
        kelompok = (katalog.Kelompok("uji", "Uji", (butir,)),)
        hasil = aturan.hitung_nilai_aspek_sarpras(kelompok=kelompok, jawaban={"x": "B"}, belum_dijawab=BELUM)
        self.assertEqual(hasil.status, aturan.STATUS_PERLU_KONFIRMASI)
        self.assertIsNone(hasil.nilai_aspek)
        self.assertIn("Perlu konfirmasi aturan nilai: Butir uji - B", hasil.pesan)
        self.assertEqual(
            aturan.hitung_nilai_aspek_sarpras(kelompok=kelompok, jawaban={"x": "A"}, belum_dijawab=BELUM).nilai_aspek, 0
        )


def _katalog_genset_perlu_konfirmasi():
    kelompok = list(katalog.KELOMPOK)
    bangunan = kelompok[0]
    butir = [
        katalog.Butir(b.kode, b.nomor, b.label, (b.pilihan[0], katalog.Pilihan("YA", "Ya", None))) if b.kode == "genset" else b
        for b in bangunan.butir
    ]
    kelompok[0] = katalog.Kelompok(bangunan.kode, bangunan.label, tuple(butir))
    return tuple(kelompok)


class ServiceSarprasTests(SarprasTestCase):
    def test_aspek_sarpras_kosong_dibuat_bersama_kredensial(self):
        aspek = AspekSarpras.objects.get(kredensial=self.kredensial)
        self.assertEqual(list(aspek.jawaban()), list(katalog.ITEM))
        self.assertEqual(set(aspek.jawaban().values()), {BELUM})
        self.assertIsNone(aspek.nilai_aspek_b)

    def test_kredensial_tanpa_baris_mendapat_baris_kosong(self):
        AspekSarpras.objects.filter(kredensial=self.kredensial).delete()
        self.assertFalse(services.sarpras_lengkap(self.kredensial))
        aspek = services.aspek_sarpras(self.kredensial)
        self.assertEqual(aspek.belum_dijawab(), list(katalog.ITEM))

    def test_draft_kosong_dan_sebagian_boleh(self):
        services.simpan_aspek_sarpras(self.kredensial, jawaban(), oleh=self.admin, lengkap=False)
        aspek = services.simpan_aspek_sarpras(self.kredensial, jawaban(genset="YA"), oleh=self.admin, lengkap=False)
        self.assertEqual(aspek.genset, "YA")
        self.assertEqual(len(aspek.belum_dijawab()), 41)
        self.assertIsNone(aspek.nilai_aspek_b)
        self.assertFalse(services.sarpras_lengkap(self.kredensial))

    def test_lanjut_belum_lengkap_ditolak_dan_tidak_menyimpan(self):
        with self.assertRaises(services.SarprasTidakValid) as ctx:
            services.simpan_aspek_sarpras(self.kredensial, jawaban_maks(genset=BELUM), oleh=self.admin, lengkap=True)
        self.assertEqual(ctx.exception.errors, {"genset": [services.PESAN_WAJIB]})
        self.assertEqual(self.aspek().kepemilikan, BELUM)

    def test_lanjut_lengkap_mencatat_nilai_b_dan_status_tidak_berubah(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.IN_PROGRESS)
        self.kredensial.refresh_from_db()
        aspek = services.simpan_aspek_sarpras(self.kredensial, jawaban_maks(), oleh=self.admin, lengkap=True)
        self.assertEqual(aspek.nilai_aspek_b, 57)
        self.assertEqual(aspek.rincian_nilai["nilai_aspek"], 57)
        self.assertEqual(aspek.rincian_nilai["nilai_maks"], 57)
        self.assertEqual(len(aspek.rincian_nilai["butir"]), 42)
        self.assertEqual(aspek.dinilai_oleh, self.admin)
        self.assertIsNotNone(aspek.dinilai_pada)
        self.assertTrue(services.sarpras_lengkap(self.kredensial))
        self.assertEqual(Kredensial.objects.get(pk=self.kredensial.pk).status, StatusKredensial.IN_PROGRESS)

    def test_draft_setelah_lanjut_mengosongkan_nilai_tercatat(self):
        services.simpan_aspek_sarpras(self.kredensial, jawaban_maks(), oleh=self.admin, lengkap=True)
        aspek = services.simpan_aspek_sarpras(self.kredensial, jawaban_maks(genset=BELUM), oleh=self.admin, lengkap=False)
        self.assertIsNone(aspek.nilai_aspek_b)
        self.assertEqual(aspek.rincian_nilai, {})
        self.assertIsNone(aspek.dinilai_pada)
        self.assertFalse(services.sarpras_lengkap(self.kredensial))

    def test_kode_tidak_valid_ditolak_service_meski_form_dilewati(self):
        for salah in ("MILIK", "2", "ya", "<script>"):
            with self.subTest(jawaban=salah), self.assertRaises(services.SarprasTidakValid) as ctx:
                services.simpan_aspek_sarpras(self.kredensial, jawaban(genset=salah), oleh=self.admin, lengkap=False)
            self.assertEqual(ctx.exception.errors, {"genset": [services.PESAN_PILIHAN_TIDAK_VALID]})
        self.assertEqual(self.aspek().genset, BELUM)

    def test_kunci_di_luar_katalog_diabaikan(self):
        aspek = services.simpan_aspek_sarpras(
            self.kredensial,
            jawaban_maks(nilai_aspek_b=0, kredensial_id=999, subtotal=1),
            oleh=self.admin,
            lengkap=True,
        )
        self.assertEqual(aspek.nilai_aspek_b, 57)
        self.assertEqual(aspek.kredensial_id, self.kredensial.pk)

    def test_kredensial_terkunci_ditolak_service(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.READY_FOR_EXPORT)
        self.kredensial.refresh_from_db()
        with self.assertRaises(services.SarprasError):
            services.simpan_aspek_sarpras(self.kredensial, jawaban_maks(), oleh=self.admin, lengkap=False)
        self.assertEqual(self.aspek().genset, BELUM)

    def test_aturan_perlu_konfirmasi_memblokir_lanjut_tetapi_draft_boleh(self):
        with mock.patch.object(katalog, "KELOMPOK", _katalog_genset_perlu_konfirmasi()):
            errors = services.validasi_jawaban(jawaban_maks(), lengkap=True)
            self.assertEqual(errors, {"genset": ["Perlu konfirmasi aturan nilai: Genset - Ya"]})
            with self.assertRaises(services.SarprasTidakValid):
                services.simpan_aspek_sarpras(self.kredensial, jawaban_maks(), oleh=self.admin, lengkap=True)
            self.assertIsNone(self.aspek().nilai_aspek_b)
            aspek = services.simpan_aspek_sarpras(self.kredensial, jawaban_maks(), oleh=self.admin, lengkap=False)
            self.assertEqual(aspek.genset, "YA")
            self.assertFalse(services.sarpras_lengkap(self.kredensial))
            self.assertEqual(services.validasi_jawaban(jawaban_maks(genset="TIDAK"), lengkap=True), {})

    def test_log_mencatat_perubahan_lama_ke_baru(self):
        services.simpan_aspek_sarpras(self.kredensial, jawaban(genset="YA"), oleh=self.admin, lengkap=False)
        services.simpan_aspek_sarpras(self.kredensial, jawaban(genset="YA"), oleh=self.admin, lengkap=False)  # tanpa perubahan
        services.simpan_aspek_sarpras(self.kredensial, jawaban_maks(genset="TIDAK"), oleh=self.admin, lengkap=True)
        services.simpan_aspek_sarpras(self.kredensial, jawaban_maks(genset="TIDAK"), oleh=self.admin, lengkap=False)

        log = list(LogSarpras.objects.filter(kredensial=self.kredensial).order_by("pk"))
        self.assertEqual(
            [l.aksi for l in log], [AksiLogSarpras.SIMPAN_DRAFT, AksiLogSarpras.SIMPAN_LANJUT, AksiLogSarpras.SIMPAN_DRAFT]
        )
        self.assertEqual(log[0].perubahan, {"genset": [BELUM, "YA"]})
        self.assertEqual(log[1].perubahan["genset"], ["YA", "TIDAK"])
        self.assertEqual(len(log[1].perubahan), 42)
        self.assertEqual(log[1].nilai_aspek_b, 55)
        self.assertEqual((log[2].perubahan, log[2].nilai_aspek_b, log[2].nilai_sebelumnya), ({}, None, 55))
        self.assertTrue(all(l.oleh == self.admin for l in log))


    def test_check_constraint_database_menolak_kode_tidak_sah(self):
        for kode, salah in (("genset", "MILIK"), ("tempat_parkir", "YA"), ("kepemilikan", "X")):
            with self.subTest(butir=kode), self.assertRaises(IntegrityError), transaction.atomic():
                AspekSarpras.objects.filter(kredensial=self.kredensial).update(**{kode: salah})
