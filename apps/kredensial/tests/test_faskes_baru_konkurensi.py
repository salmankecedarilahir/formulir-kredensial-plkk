"""Faskes baru dikirim bersamaan pada PostgreSQL NYATA (thread + transaksi sungguhan). Data fiktif.

Khusus PostgreSQL (SELECT ... FOR UPDATE pada Kantor Cabang): di SQLite kelas ini di-skip. Jalankan dengan DATABASE_URL ke
PostgreSQL LOKAL/scratch; jangan pernah ke database Production.

Request "a" dijeda SETELAH kunci Kantor Cabang diperoleh; request "b" (faskes baru yang sama) harus menunggu kunci itu.

Periode: form "Buat Kredensial Baru" hanya menerima PERIODE_KREDENSIAL_BARU (2027), jadi skenario lewat HTTP memakai periode itu.
Skenario "periode berbeda" tidak lagi dapat dikirim lewat form; kunci baris-nya ada di `services.buat_kredensial_faskes_baru`,
sehingga skenario itu diuji langsung pada layanan (dua periode valid secara model, 2026 dan 2027).
"""

from unittest import mock, skipUnless

from django.db import connection
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse

from apps.faskes.models import Faskes, KantorCabang, Wilayah
from apps.kredensial import services
from apps.kredensial.models import PERIODE_KREDENSIAL_BARU, Kredensial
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

    def post(self, nama, periode):
        data = dict(
            wilayah=self.wilayah.pk, kantor=self.kantor.pk, faskes="baru", periode=periode,
            nama_faskes_baru="Klinik Bersamaan Fiktif", jenis_faskes_baru="KLINIK", formulir_faskes_baru="PRATAMA",
        )
        klien = Client(raise_request_exception=False)
        return self.jalankan(nama, lambda: klien.post(reverse("kredensial:baru"), data))

    def layanan(self, nama, periode):
        """Panggil layanan langsung (tanpa form) di thread sendiri; hasilnya Kredensial atau exception yang dilempar."""
        return self.jalankan(
            nama,
            lambda: services.buat_kredensial_faskes_baru(
                kantor=self.kantor, nama="Klinik Bersamaan Fiktif", jenis="KLINIK", formulir="PRATAMA", periode=periode
            ),
        )

    def balapan(self, periode_a, periode_b, kirim=None):
        kirim = kirim or self.post
        jeda = Jeda("a")
        with mock.patch.object(services, "_entri_faskes_baru", jeda.fungsi(services._entri_faskes_baru)):
            a = kirim("a", periode_a)
            self.assertTrue(jeda.masuk.wait(15), "request a tidak sampai titik jeda")
            b = kirim("b", periode_b)
            self.assertTrue(self.menunggu_lock(), "request b seharusnya menunggu kunci Kantor Cabang")
            jeda.lanjut.set()
            self.tunggu(a, b)
        return {nama: getattr(r, "status_code", r.__class__.__name__) for nama, r in self.hasil.items()}

    def test_pengiriman_ganda_periode_sama_dua_pengajuan_satu_entri(self):
        """Faskes baru yang sama, periode sama, bersamaan: satu entri faskes, dua pengajuan bernomor 1 dan 2 (tanpa galat)."""
        status = self.balapan(PERIODE_KREDENSIAL_BARU, PERIODE_KREDENSIAL_BARU)
        self.assertEqual(status, {"a": 302, "b": 302}, status)
        self.assertEqual(Faskes.objects.faskes_baru().count(), 1)
        self.assertEqual(sorted(Kredensial.objects.values_list("versi", flat=True)), [1, 2])
        self.assertEqual(Kredensial.objects.values("faskes_id").distinct().count(), 1)

    def test_periode_berbeda_bersamaan_memakai_satu_entri(self):
        """Dua periode berbeda, faskes baru yang sama, bersamaan: satu entri faskes, dua kredensial (lewat layanan, bukan form)."""
        lama = PERIODE_KREDENSIAL_BARU - 1
        status = self.balapan(lama, PERIODE_KREDENSIAL_BARU, kirim=self.layanan)
        self.assertEqual(status, {"a": "Kredensial", "b": "Kredensial"}, status)  # tidak ada exception pada kedua sisi
        self.assertEqual(Faskes.objects.faskes_baru().count(), 1)
        self.assertEqual(
            sorted(Kredensial.objects.values_list("periode", "faskes__sumber")),
            [(lama, "FASKES_BARU"), (PERIODE_KREDENSIAL_BARU, "FASKES_BARU")],
        )
        self.assertEqual(Kredensial.objects.values("faskes_id").distinct().count(), 1)
