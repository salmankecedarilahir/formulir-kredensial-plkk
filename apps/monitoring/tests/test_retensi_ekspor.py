from datetime import timedelta
from io import StringIO
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless

from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.monitoring.models import BagianEksporMonitoring, EksporMonitoring, LogEksporMonitoring
from .base import DataMonitoring, akun, masuk


@override_settings(MONITORING_EKSPOR_AKTIF=True, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class RetensiTests(DataMonitoring, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        cls.pengajuan = cls.rs(cls.rs_1)
        cls.user = akun()
        cls.user.user_permissions.add(Permission.objects.get(content_type__app_label="monitoring", codename="ekspor_nasional"))

    def setUp(self):
        masuk(self.client)

    def mulai(self):
        return self.client.post(reverse("monitoring:ekspor_mulai"), {})

    def test_batas_aktif_dan_expired_tidak_terhitung(self):
        for _ in range(8):
            response = self.mulai()
            self.assertEqual(response.status_code, 200)
            EksporMonitoring.objects.filter(pk=response.json()["id"]).update(waktu=timezone.now() - timedelta(minutes=1))
            LogEksporMonitoring.objects.filter(aksi="PERMOHONAN").update(waktu=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.mulai().status_code, 429)
        job = EksporMonitoring.objects.first()
        job.berakhir = timezone.now() - timedelta(seconds=1)
        job.save(update_fields=["berakhir"])
        self.assertEqual(self.mulai().status_code, 200)

    def test_cleanup_hanya_inventaris_kedaluwarsa_dan_bukan_audit(self):
        first, second = self.mulai().json(), self.mulai().json()
        expired = EksporMonitoring.objects.get(pk=first["id"])
        expired.berakhir = timezone.now() - timedelta(seconds=1)
        expired.save(update_fields=["berakhir"])
        self.assertEqual(self.client.get(first["bagian"][0]["url"]).status_code, 404)
        audits = LogEksporMonitoring.objects.count()
        out = StringIO()
        call_command("bersihkan_inventaris_ekspor", stdout=out)
        self.assertFalse(EksporMonitoring.objects.filter(pk=expired.pk).exists())
        self.assertFalse(BagianEksporMonitoring.objects.filter(ekspor_id=expired.pk).exists())
        self.assertTrue(EksporMonitoring.objects.filter(pk=second["id"]).exists())
        self.assertEqual(LogEksporMonitoring.objects.count(), audits)
        call_command("bersihkan_inventaris_ekspor", stdout=StringIO())
        self.assertEqual(LogEksporMonitoring.objects.count(), audits)
        self.assertTrue(EksporMonitoring.objects.filter(pk=second["id"]).exists())
        self.pengajuan.refresh_from_db()
        self.assertEqual(self.pengajuan.status, "DRAFT")

    def test_lock_mencegah_permintaan_bersamaan(self):
        from apps.monitoring.ekspor_views import _klaim, _lepas
        first = _klaim(self.user.pk)
        self.assertIsNotNone(first)
        self.assertIsNone(_klaim(self.user.pk))
        self.assertEqual(self.mulai().status_code, 429)
        _lepas(self.user.pk, first)
        self.assertEqual(self.mulai().status_code, 200)

    def test_permohonan_invalid_dibatasi_per_akun(self):
        url = reverse("monitoring:ekspor_mulai")
        for _ in range(6):
            self.assertEqual(self.client.post(url, {"jenis": "invalid"}).status_code, 400)
        self.assertEqual(self.client.post(url, {"jenis": "invalid"}).status_code, 429)
        user2 = akun("akun-lain")
        user2.user_permissions.add(Permission.objects.get(content_type__app_label="monitoring", codename="ekspor_nasional"))
        self.client.logout()
        masuk(self.client, username=user2.username)
        self.assertEqual(self.client.post(url, {"jenis": "invalid"}).status_code, 400)


class RetensiConcurrencyTests(TransactionTestCase):
    @skipUnless(connection.vendor == "postgresql", "Membutuhkan koneksi PostgreSQL terisolasi")
    def test_klaim_simultan_hanya_satu_berhasil(self):
        from apps.monitoring.ekspor_views import _klaim, _lepas
        from apps.monitoring.models import SlotEksporMonitoring

        user = akun()
        SlotEksporMonitoring.objects.create(akun=user)
        barrier = Barrier(2)

        def ambil():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return _klaim(user.pk)
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            hasil = list(pool.map(lambda _: ambil(), range(2)))
        self.assertEqual(sum(k is not None for k in hasil), 1)
        _lepas(user.pk, next(k for k in hasil if k is not None))
