"""Faskes baru dikirim bersamaan pada PostgreSQL NYATA: dua request HTTP (thread + transaksi sungguhan). Data fiktif.

Khusus PostgreSQL (SELECT ... FOR UPDATE pada Kantor Cabang): di SQLite kelas ini di-skip. Jalankan dengan DATABASE_URL ke
PostgreSQL LOKAL/scratch; jangan pernah ke database Production.

Request "a" dijeda SETELAH kunci Kantor Cabang diperoleh; request "b" (faskes baru yang sama) harus menunggu kunci itu.
"""

from unittest import mock, skipUnless

from django.db import connection
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse

from apps.faskes.models import Faskes, KantorCabang, Wilayah
from apps.kredensial import services
from apps.kredensial.models import Kredensial
from apps.kredensial.tests.test_hapus_konkurensi import Jeda, _RaceBase

POSTGRESQL = connection.vendor == "postgresql"


@skipUnless(POSTGRESQL, "race condition hanya bermakna pada PostgreSQL (penguncian baris)")
@override_settings(FASKES_BARU_AKTIF=True, KLASIFIKASI_FASKES_AKTIF=True, FORMULIR_PRATAMA_AKTIF=True, AUTH_WAJIB=False)
class FaskesBaruBersamaanTests(TransactionTestCase):
    jalankan = _RaceBase.jalankan
    menunggu_lock = _RaceBase.menunggu_lock
    tunggu = _RaceBase.tunggu

    def setUp(self):
        super().setUp()
        self.hasil = {}
        self.wilayah = Wilayah.objects.create(nama="WILAYAH UJI")
        self.kantor = KantorCabang.objects.create(wilayah=self.wilayah, nama="KANTOR UJI")

    def tearDown(self):
        with connection.cursor() as c:
            c.execute(
                "select count(*) from pg_stat_activity where datname = current_database() "
                "and state like 'idle in transaction%%' and pid <> pg_backend_pid()"
            )
            self.assertEqual(c.fetchone()[0], 0, "ada transaksi menggantung")
        super().tearDown()

    def post(self, nama, periode, kantor=None, nama_faskes="Klinik Bersamaan Fiktif"):
        data = dict(
            wilayah=self.wilayah.pk, kantor=(kantor or self.kantor).pk, faskes="baru", periode=periode,
            nama_faskes_baru=nama_faskes, kode_faskes="KBF-0001", jenis_faskes_baru="KLINIK", formulir_faskes_baru="PRATAMA",
        )
        klien = Client(raise_request_exception=False)
        return self.jalankan(nama, lambda: klien.post(reverse("kredensial:baru"), data))

    def balapan(self, periode_a, periode_b):
        jeda = Jeda("a")
        with mock.patch.object(services, "_entri_faskes_baru", jeda.fungsi(services._entri_faskes_baru)):
            a = self.post("a", periode_a)
            self.assertTrue(jeda.masuk.wait(15), "request a tidak sampai titik jeda")
            b = self.post("b", periode_b)
            self.assertTrue(self.menunggu_lock(), "request b seharusnya menunggu kunci Kantor Cabang")
            jeda.lanjut.set()
            self.tunggu(a, b)
        return {nama: getattr(r, "status_code", repr(r)) for nama, r in self.hasil.items()}

    def test_pengiriman_ganda_periode_sama_satu_draft(self):
        status = self.balapan(2026, 2026)
        self.assertEqual(status, {"a": 302, "b": 200}, status)
        self.assertIn("sudah ada", self.hasil["b"].content.decode())
        self.assertEqual(Faskes.objects.faskes_baru().count(), 1)
        self.assertEqual(Kredensial.objects.count(), 1)

    def test_periode_berbeda_bersamaan_memakai_satu_entri(self):
        status = self.balapan(2026, 2027)
        self.assertEqual(status, {"a": 302, "b": 302}, status)
        self.assertEqual(Faskes.objects.faskes_baru().count(), 1)
        self.assertEqual(
            sorted(Kredensial.objects.values_list("periode", "faskes__sumber")), [(2026, "FASKES_BARU"), (2027, "FASKES_BARU")]
        )
        self.assertEqual(Kredensial.objects.values("faskes_id").distinct().count(), 1)

    def test_kode_sama_bersamaan_di_kantor_berbeda_satu_menang_satu_pesan_validasi(self):
        # Kunci Kantor Cabang tidak saling menunggu; yang kedua tertahan di indeks unik kode lalu ditolak dengan pesan.
        kantor_lain = KantorCabang.objects.create(wilayah=self.wilayah, nama="KANTOR UJI DUA")
        jeda = Jeda("a")
        with mock.patch.object(services, "_buat_draft", jeda.fungsi(services._buat_draft)):
            a = self.post("a", 2026)
            self.assertTrue(jeda.masuk.wait(15), "request a tidak sampai titik jeda (entri sudah di-insert)")
            b = self.post("b", 2026, kantor=kantor_lain, nama_faskes="Klinik Lain Fiktif")
            self.assertTrue(self.menunggu_lock(), "request b seharusnya menunggu indeks unik kode faskes")
            jeda.lanjut.set()
            self.tunggu(a, b)
        status = {nama: getattr(r, "status_code", repr(r)) for nama, r in self.hasil.items()}
        self.assertEqual(status, {"a": 302, "b": 200}, status)
        self.assertIn("sudah digunakan faskes baru lain", self.hasil["b"].content.decode())
        self.assertEqual(list(Faskes.objects.faskes_baru().values_list("kode_faskes", "nama_faskes")),
                         [("KBF-0001", "Klinik Bersamaan Fiktif")])
        self.assertEqual(Kredensial.objects.count(), 1)
