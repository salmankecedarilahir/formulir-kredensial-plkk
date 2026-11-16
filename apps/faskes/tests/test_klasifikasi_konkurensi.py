"""Klasifikasi jenis faskes bersamaan pada PostgreSQL NYATA: dua request HTTP (thread + transaksi sungguhan).

Khusus PostgreSQL (penguncian baris SELECT ... FOR UPDATE): di SQLite kelas ini di-skip. Jalankan dengan DATABASE_URL ke
PostgreSQL LOKAL/scratch; jangan pernah ke database Production. Semua data fiktif.

Setiap skenario menjeda satu request SETELAH kunci baris faskes diperoleh, menjalankan request kedua (yang harus
menunggu kunci), lalu melepas jeda. Yang diperiksa: tidak ada HTTP 500, hasil konsisten (satu pemenang, log sesuai),
dan tidak ada transaksi menggantung.
"""

from unittest import mock, skipUnless

from django.db import connection
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse

from apps.faskes import klasifikasi
from apps.faskes.models import Faskes, JenisFaskes, KantorCabang, LogKlasifikasiFaskes, Wilayah
from apps.kredensial import services as kredensial_services
from apps.kredensial.models import PERIODE_KREDENSIAL_BARU, Kredensial
from apps.kredensial.tests.test_hapus_konkurensi import Jeda, _RaceBase

from .test_klasifikasi import petugas

POSTGRESQL = connection.vendor == "postgresql"


@skipUnless(POSTGRESQL, "race condition hanya bermakna pada PostgreSQL (penguncian baris)")
@override_settings(KLASIFIKASI_FASKES_AKTIF=True, KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=True, AUTH_WAJIB=True)
class KlasifikasiBersamaanTests(TransactionTestCase):
    # Alat thread/HTTP dipakai ulang dari test race hapus kredensial (tanpa mewarisi fixture SDM-nya).
    jalankan = _RaceBase.jalankan
    menunggu_lock = _RaceBase.menunggu_lock
    tunggu = _RaceBase.tunggu

    def setUp(self):
        super().setUp()
        self.hasil = {}
        wilayah = Wilayah.objects.create(nama="WILAYAH UJI")
        self.kantor = KantorCabang.objects.create(wilayah=wilayah, nama="KANTOR UJI")
        self.faskes = Faskes.objects.create(wilayah=wilayah, kantor=self.kantor, kode_faskes="UJI-001", nama_faskes="FASKES FIKTIF")
        self.satu, self.dua = petugas("satu"), petugas("dua")
        self.url = reverse("faskes:klasifikasi", args=[self.faskes.pk])

    def tearDown(self):
        with connection.cursor() as c:
            c.execute(
                "select count(*) from pg_stat_activity where datname = current_database() "
                "and state like 'idle in transaction%%' and pid <> pg_backend_pid()"
            )
            self.assertEqual(c.fetchone()[0], 0, "ada transaksi menggantung")
        super().tearDown()

    def klien(self, user):
        klien = Client(raise_request_exception=False)
        klien.force_login(user)
        return klien

    def post(self, nama, user, url, data):
        klien = self.klien(user)
        return self.jalankan(nama, lambda: klien.post(url, data))

    def data(self, jenis, *, jenis_diharapkan=JenisFaskes.BELUM_DIVERIFIKASI, log_diharapkan=0):
        return {
            "jenis": jenis,
            "alasan": f"Uji bersamaan {jenis}.",
            "jenis_diharapkan": jenis_diharapkan,
            "log_diharapkan": log_diharapkan,
        }

    def kode(self):
        return {nama: getattr(r, "status_code", repr(r)) for nama, r in self.hasil.items()}

    def test_dua_petugas_menyimpan_bersamaan_satu_menang_satu_409(self):
        jeda = Jeda("a")
        with mock.patch.object(klasifikasi, "log_terakhir_id", jeda.fungsi(klasifikasi.log_terakhir_id)):
            a = self.post("a", self.satu, self.url, self.data(JenisFaskes.KLINIK))
            self.assertTrue(jeda.masuk.wait(15), "request a tidak sampai titik jeda")
            b = self.post("b", self.dua, self.url, self.data(JenisFaskes.PUSKESMAS))
            self.assertTrue(self.menunggu_lock(), "request b seharusnya menunggu kunci baris faskes")
            jeda.lanjut.set()
            self.tunggu(a, b)

        self.assertEqual(self.kode(), {"a": 302, "b": 409})
        f = Faskes.objects.get(pk=self.faskes.pk)
        self.assertEqual(f.jenis_faskes, JenisFaskes.KLINIK)
        log = LogKlasifikasiFaskes.objects.get()
        self.assertEqual((log.jenis_sebelum, log.jenis_sesudah, log.aktor), (JenisFaskes.BELUM_DIVERIFIKASI, JenisFaskes.KLINIK, self.satu))

    def test_klasifikasi_menang_lebih_dulu_buat_kredensial_bersamaan_ditolak(self):
        klasifikasi.klasifikasikan(
            faskes_id=self.faskes.pk, jenis_baru=JenisFaskes.RUMAH_SAKIT, alasan="Awal.", user=self.satu,
            jenis_diharapkan=JenisFaskes.BELUM_DIVERIFIKASI, log_diharapkan=0, asal="uji",
        )
        log_awal = LogKlasifikasiFaskes.objects.get().pk
        jeda = Jeda("klasifikasi")
        with mock.patch.object(klasifikasi, "log_terakhir_id", jeda.fungsi(klasifikasi.log_terakhir_id)):
            a = self.post(
                "klasifikasi", self.satu, self.url,
                self.data(JenisFaskes.KLINIK, jenis_diharapkan=JenisFaskes.RUMAH_SAKIT, log_diharapkan=log_awal),
            )
            self.assertTrue(jeda.masuk.wait(15))
            # Form "Buat Kredensial" masih melihat RS (belum dikunci); service mengunci baris dan memeriksa ulang.
            b = self.post("buat", self.dua, reverse("kredensial:baru"), {
                "wilayah": self.faskes.wilayah_id, "kantor": self.kantor.pk, "faskes": self.faskes.pk,
                "kode_faskes": "UJI-001", "periode": PERIODE_KREDENSIAL_BARU,
            })
            self.assertTrue(self.menunggu_lock(), "buat kredensial seharusnya menunggu kunci baris faskes")
            jeda.lanjut.set()
            self.tunggu(a, b)

        self.assertEqual(self.kode(), {"klasifikasi": 302, "buat": 200})
        self.assertIn("Pratama", self.hasil["buat"].content.decode())
        self.assertFalse(Kredensial.objects.exists())
        self.assertEqual(Faskes.objects.get(pk=self.faskes.pk).jenis_faskes, JenisFaskes.KLINIK)

    def test_buat_kredensial_menang_lebih_dulu_klasifikasi_menunggu_lalu_berhasil_kredensial_utuh(self):
        klasifikasi.klasifikasikan(
            faskes_id=self.faskes.pk, jenis_baru=JenisFaskes.RUMAH_SAKIT, alasan="Awal.", user=self.satu,
            jenis_diharapkan=JenisFaskes.BELUM_DIVERIFIKASI, log_diharapkan=0, asal="uji",
        )
        log_awal = LogKlasifikasiFaskes.objects.get().pk
        jeda = Jeda("buat")
        asli = kredensial_services.nomor_pengajuan_berikutnya  # dipanggil setelah baris faskes dikunci
        with mock.patch.object(kredensial_services, "nomor_pengajuan_berikutnya", jeda.fungsi(asli)):
            b = self.post("buat", self.dua, reverse("kredensial:baru"), {
                "wilayah": self.faskes.wilayah_id, "kantor": self.kantor.pk, "faskes": self.faskes.pk,
                "kode_faskes": "UJI-001", "periode": PERIODE_KREDENSIAL_BARU,
            })
            self.assertTrue(jeda.masuk.wait(15))
            a = self.post(
                "klasifikasi", self.satu, self.url,
                self.data(JenisFaskes.KLINIK, jenis_diharapkan=JenisFaskes.RUMAH_SAKIT, log_diharapkan=log_awal),
            )
            self.assertTrue(self.menunggu_lock(), "klasifikasi seharusnya menunggu kunci baris faskes")
            jeda.lanjut.set()
            self.tunggu(a, b)

        self.assertEqual(self.kode(), {"buat": 302, "klasifikasi": 302})
        kredensial = Kredensial.objects.get()
        # Kredensial yang terbentuk saat faskes masih RS tetap utuh (historis), walau faskes kini Klinik.
        self.assertEqual((kredensial.faskes_id, kredensial.nama_faskes_snapshot), (self.faskes.pk, "FASKES FIKTIF"))
        self.assertEqual(Faskes.objects.get(pk=self.faskes.pk).jenis_faskes, JenisFaskes.KLINIK)
        self.assertEqual(LogKlasifikasiFaskes.objects.count(), 2)
