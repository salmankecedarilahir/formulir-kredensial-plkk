"""Aturan murni faskes baru (apps.faskes.faskes_baru) + pemisahan master dari entri faskes baru. Data uji fiktif."""

from io import StringIO

from django.core.management import CommandError, call_command
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings

from apps.faskes import faskes_baru, klasifikasi
from apps.faskes.models import Faskes, KantorCabang, SumberFaskes, Wilayah
from apps.faskes.tests.test_master_plkk import MASTER, MasterBase


class AturanMurniTests(SimpleTestCase):
    def test_rekomendasi_sama_dengan_pemetaan_routing_existing(self):
        self.assertEqual(faskes_baru.REKOMENDASI, {j: klasifikasi.FORMULIR_PER_JENIS[j] for j in faskes_baru.LABEL_JENIS})
        self.assertEqual(faskes_baru.REKOMENDASI["RUMAH_SAKIT"], "RS")
        self.assertEqual({faskes_baru.REKOMENDASI[j] for j in faskes_baru.LABEL_JENIS if j != "RUMAH_SAKIT"}, {"PRATAMA"})
        self.assertEqual(
            list(faskes_baru.LABEL_JENIS.values()),
            ["Rumah Sakit", "Klinik", "Puskesmas", "Balai Pengobatan", "Praktik Dokter Bersama"],
        )
        self.assertEqual(set(faskes_baru.LABEL_FORMULIR.values()), {"Formulir Pratama", "Formulir Rumah Sakit"})

    def test_kombinasi_tidak_lazim(self):
        self.assertFalse(faskes_baru.kombinasi_tidak_lazim("RUMAH_SAKIT", "RS"))
        self.assertFalse(faskes_baru.kombinasi_tidak_lazim("PUSKESMAS", "PRATAMA"))
        self.assertTrue(faskes_baru.kombinasi_tidak_lazim("RUMAH_SAKIT", "PRATAMA"))
        self.assertTrue(faskes_baru.kombinasi_tidak_lazim("KLINIK", "RS"))
        self.assertIn("Klinik biasanya memakai Formulir Pratama", faskes_baru.pesan_kombinasi("KLINIK", "RS"))

    def test_rapikan_dan_galat_nama(self):
        self.assertEqual(faskes_baru.rapikan_nama("  Klinik \t Sehat\n Sentosa "), "Klinik Sehat Sentosa")
        self.assertEqual(faskes_baru.rapikan_nama(None), "")
        self.assertIsNone(faskes_baru.galat_nama("Klinik Sehat Sentosa"))
        self.assertIsNone(faskes_baru.galat_nama("RS Ibu & Anak \"Kasih\" (Cabang 2)"))
        self.assertIsNone(faskes_baru.galat_nama("K" * faskes_baru.NAMA_MAKS))
        for nama in ["", "ab", "K" * (faskes_baru.NAMA_MAKS + 1), "123", "Klinik\x07Sehat", "Klinik​Sehat"]:
            with self.subTest(nama=nama):
                self.assertIsNotNone(faskes_baru.galat_nama(nama))

    @override_settings(KLASIFIKASI_FASKES_AKTIF=True, FORMULIR_PRATAMA_AKTIF=True)
    def test_galat_pilihan(self):
        self.assertEqual(faskes_baru.galat_pilihan("KLINIK", "PRATAMA"), {})
        self.assertEqual(set(faskes_baru.galat_pilihan("", "")), {"jenis_faskes_baru", "formulir_faskes_baru"})
        for jenis in ["LAINNYA", "BELUM_DIVERIFIKASI", "klinik"]:
            self.assertIn("jenis_faskes_baru", faskes_baru.galat_pilihan(jenis, "RS"))
        with override_settings(FORMULIR_PRATAMA_AKTIF=False):
            self.assertIn("belum tersedia", faskes_baru.galat_pilihan("KLINIK", "PRATAMA")["formulir_faskes_baru"])
            self.assertEqual(faskes_baru.galat_pilihan("KLINIK", "RS"), {})

    def test_rapikan_dan_galat_kode(self):
        self.assertEqual(faskes_baru.rapikan_kode("  0012-ab  "), "0012-ab")  # nol di depan & huruf kecil dipertahankan
        self.assertEqual(faskes_baru.rapikan_kode(None), "")
        for kode in ["0001", "PPK-123456", "FN01234567890", "ab-1", "12.34/5", "K" * 29 + "1"]:
            with self.subTest(kode=kode):
                self.assertIsNone(faskes_baru.galat_kode(kode))
        salah = {
            "": "wajib diisi", "AB 12": "spasi", "A1": "minimal 3", "K" * 30 + "1": "maksimal 30",
            "KODE#1": "hanya boleh", "-123": "hanya boleh", "ABCDEF": "harus mengandung angka", "K\u00c91X": "hanya boleh",
        }
        for kode, potongan in salah.items():
            with self.subTest(kode=kode):
                self.assertIn(potongan, faskes_baru.galat_kode(kode) or "")

    def test_mirip(self):
        mirip = [
            ("RS Harapan Kita", "rs  harapan kita"),
            ("RS Harapan Kita", "RS. Harapan-Kita"),
            ("RS Harapan Kita", "Rumah Sakit Harapan Kita"),
            ("Klinik Sehat Sentosa", "Klinik Pratama Sehat Sentosa"),
            ("Klinik Sehat Sentosa", "Klinik Sehat Sentausa"),
        ]
        beda = [
            ("Klinik Sehat Sentosa", "Klinik Medika Utama"),
            ("RS Harapan Kita", "RS Bunda"),
            ("Puskesmas Kecamatan Satu", "Puskesmas Kecamatan Dua Belas"),
            ("Klinik", "RS"),
        ]
        for a, b in mirip:
            with self.subTest(a=a, b=b):
                self.assertTrue(faskes_baru.mirip(a, b))
        for a, b in beda:
            with self.subTest(a=a, b=b):
                self.assertFalse(faskes_baru.mirip(a, b))

    def test_kode_konfirmasi_berubah_bila_isi_peringatan_berubah(self):
        dasar = dict(kantor_id=1, nama="Klinik Sehat", jenis="KLINIK", formulir="RS", mirip_pk=[3, 1])
        kode = faskes_baru.kode_konfirmasi(**dasar)
        self.assertEqual(kode, faskes_baru.kode_konfirmasi(**{**dasar, "nama": " klinik  SEHAT", "mirip_pk": [1, 3]}))
        for ubah in [dict(kantor_id=2), dict(nama="Klinik Lain"), dict(jenis="PUSKESMAS"), dict(formulir="PRATAMA"),
                     dict(mirip_pk=[1])]:
            with self.subTest(ubah=ubah):
                self.assertNotEqual(kode, faskes_baru.kode_konfirmasi(**{**dasar, **ubah}))


class PemisahanMasterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = Wilayah.objects.create(nama="WILAYAH SINTETIS")
        cls.kantor = KantorCabang.objects.create(wilayah=cls.w, nama="KANTOR SINTETIS")
        cls.master = Faskes.objects.create(wilayah=cls.w, kantor=cls.kantor, kode_faskes="SIN-1", nama_faskes="RS SINTETIS")
        cls.baru = Faskes.objects.create(wilayah=cls.w, kantor=cls.kantor, kode_faskes="BARU-0000000A",
                                         nama_faskes="RS SINTETIS BARU", sumber=SumberFaskes.FASKES_BARU)

    def test_queryset_master_dan_faskes_baru(self):
        self.assertEqual(list(Faskes.objects.master()), [self.master])
        self.assertEqual(list(Faskes.objects.faskes_baru()), [self.baru])
        for aktif in (False, True):
            with self.subTest(klasifikasi=aktif), override_settings(KLASIFIKASI_FASKES_AKTIF=aktif):
                self.assertEqual(list(Faskes.objects.pilihan_kredensial()), [self.master])

    def test_default_sumber_master_termasuk_insert_tanpa_kolom(self):
        f = Faskes.objects.create(wilayah=self.w, kantor=self.kantor, kode_faskes="SIN-2", nama_faskes="RS DUA")
        self.assertEqual(f.sumber, SumberFaskes.MASTER)
        with connection.cursor() as c:  # kode versi lama tidak mengenal kolom sumber: default database berlaku
            c.execute(
                "INSERT INTO faskes_faskes (created_at, updated_at, wilayah_id, kantor_id, kode_faskes, nama_faskes, "
                "scope_rumah_sakit, jenis_faskes) VALUES (CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, %s, %s, 'SIN-3', 'RS TIGA', "
                "'BELUM_DIVERIFIKASI', 'BELUM_DIVERIFIKASI')",
                [self.w.pk, self.kantor.pk],
            )
        self.assertEqual(Faskes.objects.get(kode_faskes="SIN-3").sumber, SumberFaskes.MASTER)

    def test_laporan_klasifikasi_memisahkan_entri_faskes_baru(self):
        out = StringIO()
        call_command("laporan_klasifikasi_faskes", stdout=out)
        teks = out.getvalue()
        self.assertIn("Faskes master aktif: 1 ", teks)
        self.assertIn("Entri faskes baru (bukan master, belum diverifikasi): 1", teks)


class ImportMasterFaskesBaruTests(MasterBase):
    def setUp(self):
        super().setUp()
        self.w = Wilayah.objects.create(nama="DKI JAKARTA")
        self.kantor = KantorCabang.objects.create(wilayah=self.w, nama="JAKARTA PUSAT")
        self.baru = Faskes.objects.create(wilayah=self.w, kantor=self.kantor, kode_faskes="BARU-0000000B",
                                          nama_faskes="RS Alfa", sumber=SumberFaskes.FASKES_BARU)

    def test_import_tidak_menyentuh_dan_tidak_melaporkan_entri_faskes_baru(self):
        sebelum = Faskes.objects.filter(pk=self.baru.pk).values().get()
        output = self.impor()
        self.assertEqual(Faskes.objects.filter(pk=self.baru.pk).values().get(), sebelum)
        self.assertEqual(Faskes.objects.master().count(), 7)
        self.assertNotIn("BARU-0000000B", output)
        self.assertNotRegex(output, r"Existing only \(hanya di DB\): [1-9]")

    def test_kode_berawalan_cadangan_ditolak_sebagai_baris_tidak_valid(self):
        rows = [list(r) for r in MASTER] + [[8, "DKI JAKARTA", "JAKARTA PUSAT", "baru-123", "RS Palsu", "PKS"]]
        output = self.impor(rows=rows)
        self.assertIn("dicadangkan untuk kode sementara faskes baru", output)
        self.assertFalse(Faskes.objects.filter(nama_faskes="RS Palsu").exists())
        self.assertEqual(Faskes.objects.master().count(), 7)
        self.assertEqual(Faskes.objects.get(pk=self.baru.pk).kode_faskes, "BARU-0000000B")

    def test_kode_file_sama_dengan_kode_faskes_baru_menghentikan_import_tanpa_perubahan(self):
        # Kode faskes baru diisi pengguna dan kebetulan sama (tanpa beda huruf) dengan kode di file master berikutnya.
        manual = Faskes.objects.create(wilayah=self.w, kantor=self.kantor, kode_faskes="k002", nama_faskes="RS Beta Manual",
                                       sumber=SumberFaskes.FASKES_BARU)
        sebelum = list(Faskes.objects.order_by("pk").values())
        with self.assertRaisesMessage(CommandError, "sudah dipakai entri faskes baru"):
            self.impor()
        self.assertEqual(list(Faskes.objects.order_by("pk").values()), sebelum)
        self.assertEqual(Faskes.objects.get(pk=manual.pk).sumber, SumberFaskes.FASKES_BARU)
