"""Regresi: `response.close()` dari cleanup test tidak boleh menutup koneksi database milik test (config/testrunner.py).

Gejala lama (hanya PostgreSQL): `self.addCleanup(response.close)` pada unduhan FileResponse membuat `request_finished` memanggil
`close_old_connections()` saat transaksi test masih terbuka; koneksi tertutup dan test BERIKUTNYA gagal di setUp dengan
"the connection is closed" (53 error pada suite PostgreSQL sebelum perbaikan). Test data memakai data fiktif.
"""

from unittest import mock

from django.core import signals
from django.db import connection
from django.db.backends.base.base import BaseDatabaseWrapper
from django.http import FileResponse, HttpResponse
from django.test import SimpleTestCase, TestCase


class CloseResponsTidakMenutupKoneksiTests(SimpleTestCase):
    def test_close_tidak_memeriksa_koneksi(self):
        for respons in (HttpResponse(b"x"), FileResponse(open(__file__, "rb"))):
            with mock.patch.object(BaseDatabaseWrapper, "close_if_unusable_or_obsolete") as periksa:
                respons.close()
            periksa.assert_not_called()

    def test_sinyal_request_finished_tersambung_kembali(self):
        """Di luar close() cleanup test, perilaku Django tetap: setiap request_finished memeriksa koneksi (produksi)."""
        HttpResponse(b"x").close()
        with mock.patch.object(BaseDatabaseWrapper, "close_if_unusable_or_obsolete") as periksa:
            signals.request_finished.send(sender=None)
        self.assertTrue(periksa.called)

    def test_sinyal_tersambung_kembali_walau_close_melempar_galat(self):
        with mock.patch("config.testrunner._close_asli", side_effect=RuntimeError("galat penutup")):
            with self.assertRaises(RuntimeError):
                HttpResponse(b"x").close()
        with mock.patch.object(BaseDatabaseWrapper, "close_if_unusable_or_obsolete") as periksa:
            signals.request_finished.send(sender=None)
        self.assertTrue(periksa.called)


class UrutanTestTidakRusakTests(TestCase):
    """Dua test berurutan (urut abjad): yang pertama mendaftarkan cleanup penutup respons streaming, yang kedua memakai
    database. Sebelum perbaikan, pada PostgreSQL yang kedua gagal "the connection is closed" (di SQLite selalu lulus)."""

    def test_a_cleanup_menutup_respons_streaming(self):
        respons = FileResponse(open(__file__, "rb"))
        self.addCleanup(respons.close)

    def test_b_database_masih_dapat_dipakai(self):
        with connection.cursor() as cursor:
            cursor.execute("select 1")
            self.assertEqual(cursor.fetchone()[0], 1)
