from datetime import timedelta
import os
import subprocess
import sys
from unittest import skipUnless

from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.utils import timezone


class GlobalLeaseTests(TestCase):
    def test_batas_global_dan_lease_kedaluwarsa(self):
        from apps.monitoring.batas_global import ambil, lepas
        from apps.monitoring.models import SlotGlobalEkspor

        pertama = ambil()
        kedua = ambil()
        self.assertIsNotNone(pertama)
        self.assertIsNotNone(kedua)
        self.assertIsNone(ambil())
        lepas(pertama)
        ketiga = ambil()
        self.assertIsNotNone(ketiga)
        lepas(pertama)  # claim lama tidak boleh melepas pemegang baru
        self.assertIsNone(ambil())
        SlotGlobalEkspor.objects.filter(klaim=ketiga).update(sampai=timezone.now() - timedelta(seconds=1))
        self.assertIsNotNone(ambil())


class ProsesGlobalTests(TransactionTestCase):
    @skipUnless(connection.vendor == "postgresql", "Membutuhkan PostgreSQL sintetis")
    def test_lima_proses_bersaing_maksimal_dua_berhasil(self):
        from apps.monitoring.models import SlotGlobalEkspor

        for nomor in (1, 2):
            SlotGlobalEkspor.objects.create(nomor=nomor)
        conf = connection.settings_dict
        env = os.environ.copy()
        env.update(DATABASE_URL="", DB_ENGINE="postgresql", DB_NAME=conf["NAME"], DB_USER=conf["USER"],
                   DB_PASSWORD=conf["PASSWORD"], DB_HOST=conf["HOST"], DB_PORT=str(conf["PORT"]))
        code = ("import time,django; django.setup(); "
                "from apps.monitoring.batas_global import ambil,lepas; "
                "time.sleep(1); k=ambil(); print('YA' if k else 'TIDAK',flush=True); "
                "time.sleep(5); lepas(k) if k else None")
        processes = [subprocess.Popen([sys.executable, "-c", code], env=env, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True) for _ in range(5)]
        results = [p.communicate(timeout=30) for p in processes]
        self.assertTrue(all(p.returncode == 0 for p in processes), results)
        self.assertEqual(sum(out.strip() == "YA" for out, _ in results), 2)
