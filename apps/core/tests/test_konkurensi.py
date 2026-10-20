"""Klasifikasi konflik konkurensi PostgreSQL (SQLSTATE 40P01 / 40001) dan middleware 409.

Hanya deadlock dan serialization failure yang menjadi 409 "coba lagi"; galat database lain tetap galat nyata.
Perilaku nyata pada PostgreSQL diuji di apps/kredensial/tests/test_hapus_konkurensi.py. Semua data fiktif.
"""

from unittest import mock

import psycopg
from django.db import DatabaseError, IntegrityError, OperationalError
from django.test import TestCase
from django.urls import reverse

from apps.core.konkurensi import PESAN_KONFLIK, konflik_konkurensi, sqlstate
from apps.kredensial.tests.base import DataUjiMixin
from apps.kredensial import services as kredensial_services
from apps.sarpras.tests.base import jawaban_min


def galat_db(kode, kelas=OperationalError):
    """Galat Django seperti hasil membungkus galat psycopg (SQLSTATE ada di `__cause__`)."""
    asal = Exception("galat driver uji")
    asal.sqlstate = kode
    galat = kelas("galat database uji")
    galat.__cause__ = asal
    return galat


class KlasifikasiTests(TestCase):
    def test_sqlstate_dari_driver_psycopg_nyata(self):
        """Kelas galat psycopg 3 yang dipakai project memang membawa SQLSTATE yang diperiksa."""
        self.assertEqual(psycopg.errors.lookup("40P01").sqlstate, "40P01")  # DeadlockDetected
        self.assertEqual(psycopg.errors.lookup("40001").sqlstate, "40001")  # SerializationFailure
        galat = OperationalError("deadlock detected")
        galat.__cause__ = psycopg.errors.lookup("40P01")("deadlock detected")
        self.assertEqual(sqlstate(galat), "40P01")
        self.assertTrue(konflik_konkurensi(galat))

    def test_hanya_40P01_dan_40001_yang_konflik(self):
        for kode in ("40P01", "40001"):
            with self.subTest(kode=kode):
                self.assertTrue(konflik_konkurensi(galat_db(kode)))
        for kode in (None, "XX000", "23503", "23505", "53300", "57014", "40002"):
            with self.subTest(kode=kode):
                self.assertFalse(konflik_konkurensi(galat_db(kode)))
        self.assertFalse(konflik_konkurensi(IntegrityError("fk")))
        self.assertFalse(konflik_konkurensi(DatabaseError("tanpa sqlstate")))
        self.assertFalse(konflik_konkurensi(OperationalError("database is locked")))  # SQLite: bukan PostgreSQL

    def test_bukan_galat_database_tidak_pernah_konflik(self):
        palsu = RuntimeError("bukan database")
        palsu.sqlstate = "40P01"
        self.assertFalse(konflik_konkurensi(palsu))


class MiddlewareKonflikTests(DataUjiMixin, TestCase):
    """Konflik yang lolos dari view mana pun (mis. edit Sarpras kalah deadlock dengan hapus) -> 409, bukan 500."""

    def setUp(self):
        self.kredensial = self.buat_kredensial()
        self.url = reverse("sarpras:sarpras", args=[self.kredensial.pk])
        self.data = {"aksi": "simpan_draft", **{f"sarpras-{k}": v for k, v in jawaban_min().items()}}

    def test_deadlock_menjadi_409_dengan_pesan_dan_tercatat(self):
        for kode in ("40P01", "40001"):
            with self.subTest(kode=kode):
                with mock.patch("apps.sarpras.services.simpan_aspek_sarpras", side_effect=galat_db(kode)):
                    with self.assertLogs("apps.core.konkurensi", level="WARNING") as log:
                        response = self.client.post(self.url, self.data)
                self.assertEqual(response.status_code, 409)
                self.assertContains(response, PESAN_KONFLIK, status_code=409)
                self.assertIn(f"SQLSTATE {kode}", "".join(log.output))
                self.assertIn("sarpras:sarpras", "".join(log.output))

    def test_galat_database_lain_tetap_galat_nyata(self):
        for galat in (galat_db("XX000"), galat_db("23503", IntegrityError), DatabaseError("lain")):
            with self.subTest(galat=repr(galat)):
                with mock.patch("apps.sarpras.services.simpan_aspek_sarpras", side_effect=galat):
                    with self.assertRaises(type(galat)):  # tidak disulap menjadi 409
                        self.client.post(self.url, self.data)

    def test_galat_bukan_database_tidak_disentuh(self):
        with mock.patch("apps.sarpras.services.simpan_aspek_sarpras", side_effect=RuntimeError("meledak")):
            with self.assertRaises(RuntimeError):
                self.client.post(self.url, self.data)

    def test_tanpa_konflik_perilaku_tidak_berubah(self):
        response = self.client.post(self.url, self.data)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(kredensial_services.Kredensial.objects.filter(pk=self.kredensial.pk).exists())
