"""Real row-lock/unique-constraint races on an isolated local PostgreSQL database only."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless

from django.db import close_old_connections, connection
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse

from apps.faskes.models import KantorCabang, Wilayah
from apps.plkb.models import KredensialPLKB


@skipUnless(connection.vendor == "postgresql", "Race penguncian baris memerlukan PostgreSQL scratch")
@override_settings(PLKB_AKTIF=True, AUTH_WAJIB=False, KREDENSIAL_PER_BROWSER_AKTIF=True)
class ConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.w = Wilayah.objects.create(nama="WILAYAH RACE SINTETIS")
        self.k = KantorCabang.objects.create(wilayah=self.w, nama="KANTOR RACE SINTETIS")
        self.data = dict(wilayah=self.w.pk, kantor=self.k.pk, nama="PLKB Race Sintetis", periode=2027)

    def race(self, url, data, cookies=None):
        barrier = Barrier(2)

        def worker(_):
            close_old_connections()
            try:
                client = Client()
                if cookies:
                    client.cookies.update(cookies)
                barrier.wait(timeout=10)
                return client.post(url, data).status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            return sorted(pool.map(worker, range(2)))

    def test_racing_creation_makes_two_numbered_submissions(self):
        # Create the shared audit actor first; the race here targets the PLKB numbering under the office row lock.
        from apps.accounts.aktor import get_system_actor
        get_system_actor()
        self.assertEqual(self.race(reverse("plkb:baru"), self.data), [302, 302])
        self.assertEqual(sorted(KredensialPLKB.objects.values_list("nomor_pengajuan", flat=True)), [1, 2])

    def test_racing_edits_do_not_lose_updates(self):
        owner = Client()
        owner.post(reverse("plkb:baru"), self.data)
        self.assertEqual(KredensialPLKB.objects.count(), 1)
        record = KredensialPLKB.objects.get()
        codes = self.race(reverse("plkb:formulir", args=[record.pk]),
                          {"revisi": 0, "aksi": "draft", "alamat": "Alamat race"}, owner.cookies)
        self.assertEqual(codes, [302, 409])
        record.refresh_from_db()
        self.assertEqual(record.revisi, 1)
