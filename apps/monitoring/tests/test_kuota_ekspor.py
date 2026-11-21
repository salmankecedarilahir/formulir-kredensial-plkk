import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.monitoring import kuota_ekspor as kuota
from apps.monitoring.models import EksporMonitoring, KuotaAkunEkspor, KuotaInventarisEkspor

from .base import akun


def _job(actor):
    now = timezone.now()
    return EksporMonitoring.objects.create(akun=actor, sesi="sintetis", waktu=now, berakhir=now + timedelta(hours=2), filter={}, jumlah=1)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class KuotaTests(TestCase):
    def test_request_akun_isolasi_reset_dan_kedaluwarsa(self):
        a, b = akun("a"), akun("b")
        pertama, berikutnya = _job(a), _job(a)
        with patch.object(kuota, "REQUEST_AKUN", 2):
            self.assertIsNone(kuota.hitung_request(a.pk, pertama))
            self.assertIsNone(kuota.hitung_request(a.pk, None))  # unknown/unauthorized job still costs account request
            self.assertEqual(kuota.hitung_request(a.pk, berikutnya).kode, "KUOTA_REQUEST_AKUN")
            self.assertIsNone(kuota.hitung_request(b.pk, _job(b)))
            self.assertEqual(KuotaInventarisEkspor.objects.get(ekspor=pertama).request, 1)
            KuotaAkunEkspor.objects.filter(akun=a).update(hingga=timezone.now() - timedelta(seconds=1))
            self.assertIsNone(kuota.hitung_request(a.pk, berikutnya))
            self.assertEqual(KuotaAkunEkspor.objects.get(akun=a).request, 1)
        EksporMonitoring.objects.filter(pk=berikutnya.pk).update(berakhir=timezone.now())
        self.assertEqual(kuota.reservasi_byte(a.pk, berikutnya, 1).kode, "BAGIAN_TIDAK_TERSEDIA")

    def test_byte_inventaris_tidak_reset_dan_file_kecil_masih_bisa_dipesan(self):
        a = akun("a")
        job = _job(a)
        with patch.object(kuota, "BYTE_INVENTARIS", 9):
            self.assertIsNone(kuota.reservasi_byte(a.pk, job, 6))
            self.assertEqual(kuota.reservasi_byte(a.pk, job, 4).kode, "KUOTA_BYTE_INVENTARIS")
            self.assertIsNone(kuota.reservasi_byte(a.pk, job, 3))
            KuotaAkunEkspor.objects.filter(akun=a).update(hingga=timezone.now())
            self.assertEqual(kuota.reservasi_byte(a.pk, job, 1).kode, "KUOTA_BYTE_INVENTARIS")
            self.assertEqual(KuotaInventarisEkspor.objects.get(ekspor=job).byte, 9)
            self.assertIsNone(kuota.reservasi_byte(a.pk, _job(a), 1))
            self.assertEqual(KuotaAkunEkspor.objects.get(akun=a).byte, 1)

    def test_referensi_lintas_akun_tidak_mutasi_inventaris_pemilik(self):
        a, b = akun("a"), akun("b")
        job = _job(a)
        self.assertEqual(kuota.hitung_request(b.pk, job).kode, "BAGIAN_TIDAK_TERSEDIA")
        self.assertEqual(kuota.reservasi_byte(b.pk, job, 1).kode, "BAGIAN_TIDAK_TERSEDIA")
        self.assertFalse(KuotaInventarisEkspor.objects.filter(ekspor=job).exists())
        self.assertEqual(KuotaAkunEkspor.objects.get(akun=b).byte, 0)


@skipUnless(connection.vendor == "postgresql", "Memerlukan PostgreSQL untuk konkurensi nyata.")
@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class KuotaPostgresTests(TransactionTestCase):
    def test_dua_koneksi_satu_akun_dua_inventaris_tidak_melampaui_byte(self):
        a = akun("a")
        jobs = [_job(a), _job(a)]
        gate = Barrier(2)

        def worker(job):
            try:
                gate.wait(timeout=10)
                self.assertIsNone(kuota.hitung_request(a.pk, job))
                return kuota.reservasi_byte(a.pk, job, 7)
            finally:
                close_old_connections()

        with patch.object(kuota, "BYTE_AKUN", 7), ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(worker, jobs))
        self.assertEqual(sum(v is None for v in result), 1)
        self.assertEqual(next(v.kode for v in result if v), "KUOTA_BYTE_AKUN")
        limits = KuotaAkunEkspor.objects.get(akun=a)
        self.assertEqual((limits.request, limits.byte), (2, 7))

    def test_lima_proses_hanya_dua_request_dan_satu_reservasi_byte(self):
        a = akun("a")
        job = _job(a)
        db = connection.settings_dict
        # All workers are attached explicitly to Django's test database, never the original DSN.
        env = dict(os.environ, DATABASE_URL="", DB_ENGINE="postgresql", DB_NAME=db["NAME"], DB_USER=db["USER"] or "",
                   DB_PASSWORD=db["PASSWORD"] or "", DB_HOST=db["HOST"] or "", DB_PORT=str(db["PORT"] or "5432"),
                   SLOT_START=str(time.time() + 5))
        script = """
import os, sys, time, django
django.setup()
from apps.monitoring import kuota_ekspor as k
from apps.monitoring.models import EksporMonitoring
k.REQUEST_INVENTARIS, k.BYTE_INVENTARIS = 2, 5
job = EksporMonitoring.objects.get(pk=sys.argv[1])
time.sleep(max(0, float(os.environ['SLOT_START']) - time.time()))
r = k.hitung_request(job.akun_id, job) or k.reservasi_byte(job.akun_id, job, 5)
print(r.kode if r else 'OK')
"""
        processes = [subprocess.Popen([sys.executable, "-c", script, str(job.pk)], env=env,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(5)]
        results = []
        try:
            for process in processes:
                out, err = process.communicate(timeout=30)
                self.assertEqual(process.returncode, 0, err)
                results.append(out.strip())
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                process.communicate()
        self.assertCountEqual(results, ["OK", "KUOTA_BYTE_INVENTARIS", *["KUOTA_REQUEST_INVENTARIS"] * 3])
        self.assertEqual(KuotaAkunEkspor.objects.get(akun=a).request, 5)
        self.assertEqual(KuotaInventarisEkspor.objects.get(ekspor=job).byte, 5)
