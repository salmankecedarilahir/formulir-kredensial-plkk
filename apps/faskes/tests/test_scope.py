"""Klasifikasi cakupan rumah sakit pada master faskes.

Dataset sumber tidak memiliki kolom jenis faskes yang dapat dipercaya, sehingga
klasifikasi tidak ditebak dari nama: semua faskes diawali BELUM_DIVERIFIKASI dan
ditetapkan admin. Record tidak pernah dihapus karena klasifikasi.
"""

from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.faskes.models import Faskes, KantorCabang, ScopeRumahSakit, Wilayah

from .test_import_faskes import ROWS_DASAR, ImportFaskesTestBase


class ScopeRumahSakitModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.wilayah = Wilayah.objects.create(nama="DKI JAKARTA")

    def buat(self, kode, nama="RS X", **kwargs):
        return Faskes.objects.create(wilayah=self.wilayah, kode_faskes=kode, nama_faskes=nama, **kwargs)

    def test_tiga_status_dan_default_belum_diverifikasi(self):
        self.assertEqual(ScopeRumahSakit.values, ["RUMAH_SAKIT", "NON_RUMAH_SAKIT", "BELUM_DIVERIFIKASI"])
        self.assertEqual(self.buat("K1").scope_rumah_sakit, ScopeRumahSakit.BELUM_DIVERIFIKASI)

    def test_database_menolak_status_di_luar_pilihan(self):
        faskes = self.buat("K1")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Faskes.objects.filter(pk=faskes.pk).update(scope_rumah_sakit="TEBAKAN")

    def test_eligible_mengecualikan_hanya_yang_jelas_bukan_rumah_sakit(self):
        rs = self.buat("K1", scope_rumah_sakit=ScopeRumahSakit.RUMAH_SAKIT)
        belum = self.buat("K2")
        bukan = self.buat("K3", scope_rumah_sakit=ScopeRumahSakit.NON_RUMAH_SAKIT)

        self.assertEqual(set(Faskes.objects.eligible_kredensial_rs()), {rs, belum})
        self.assertEqual([f.eligible_kredensial_rs for f in (rs, belum, bukan)], [True, True, False])

    def test_mode_ketat_hanya_rumah_sakit_terverifikasi(self):
        rs = self.buat("K1", scope_rumah_sakit=ScopeRumahSakit.RUMAH_SAKIT)
        self.buat("K2")
        self.buat("K3", scope_rumah_sakit=ScopeRumahSakit.NON_RUMAH_SAKIT)

        with override_settings(KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI=False):
            self.assertEqual(list(Faskes.objects.eligible_kredensial_rs()), [rs])

    def test_klasifikasi_tidak_menghapus_record_dan_tidak_menggabungkan_kode(self):
        a = self.buat("3204", "RS TEBET")
        b = self.buat("7113", "RS TEBET", scope_rumah_sakit=ScopeRumahSakit.NON_RUMAH_SAKIT)

        self.assertEqual(Faskes.objects.count(), 2)
        self.assertEqual({a.kode_faskes, b.kode_faskes}, {"3204", "7113"})  # tidak ada kode "utama"


class ScopeApiDropdownTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_user("admin", password="x", is_staff=True)
        cls.wilayah = Wilayah.objects.create(nama="DKI JAKARTA")
        cls.kantor = KantorCabang.objects.create(wilayah=cls.wilayah, nama="JAKARTA UJI")
        cls.a = Faskes.objects.create(wilayah=cls.wilayah, kantor=cls.kantor, kode_faskes="3204", nama_faskes="RS TEBET")
        cls.b = Faskes.objects.create(
            wilayah=cls.wilayah,
            kantor=cls.kantor,
            kode_faskes="7113",
            nama_faskes="RS TEBET",
            scope_rumah_sakit=ScopeRumahSakit.NON_RUMAH_SAKIT,
        )
        cls.klinik = Faskes.objects.create(
            wilayah=cls.wilayah,
            kantor=cls.kantor,
            kode_faskes="9001",
            nama_faskes="KLINIK Y",
            scope_rumah_sakit=ScopeRumahSakit.NON_RUMAH_SAKIT,
        )

    def test_api_hanya_faskes_eligible_dan_label_kode_tetap_stabil(self):
        self.client.force_login(self.admin)

        response = self.client.get(reverse("faskes:api_faskes"), {"wilayah": self.wilayah.pk})

        # Kembarannya (7113) tidak ditampilkan, tetapi label 3204 tetap membawa kode.
        self.assertEqual(
            [(f["kode"], f["label"]) for f in response.json()["results"]],
            [("3204", "RS TEBET (3204)")],
        )


class ImportTidakMengubahKlasifikasiTests(ImportFaskesTestBase):
    def test_import_ulang_mempertahankan_klasifikasi_dan_faskes_baru_belum_diverifikasi(self):
        self.import_dasar()
        Faskes.objects.filter(kode_faskes="K001").update(scope_rumah_sakit=ScopeRumahSakit.RUMAH_SAKIT)
        Faskes.objects.filter(kode_faskes="K002").update(scope_rumah_sakit=ScopeRumahSakit.NON_RUMAH_SAKIT)

        self.import_dasar(rows=[*ROWS_DASAR, [7, "K777", "RS Baru"]])

        scope = dict(Faskes.objects.values_list("kode_faskes", "scope_rumah_sakit"))
        self.assertEqual(scope["K001"], ScopeRumahSakit.RUMAH_SAKIT)
        self.assertEqual(scope["K002"], ScopeRumahSakit.NON_RUMAH_SAKIT)
        self.assertEqual(scope["K777"], ScopeRumahSakit.BELUM_DIVERIFIKASI)
        self.assertEqual(scope["1234"], ScopeRumahSakit.BELUM_DIVERIFIKASI)
        self.assertEqual(Faskes.objects.count(), 4)  # tidak ada yang terhapus

    def test_import_baru_tidak_mengklasifikasikan_berdasarkan_kata_pada_nama(self):
        rows = [["KODE", "NAMA"], ["K1", "KLINIK KECIL"], ["K2", "RS BESAR"], ["K3", "RUMAH SAKIT UMUM X"]]
        self.import_dasar(rows=rows)
        self.assertEqual(
            set(Faskes.objects.values_list("scope_rumah_sakit", flat=True)), {ScopeRumahSakit.BELUM_DIVERIFIKASI}
        )


@override_settings(ROOT_URLCONF="apps.core.tests.urls_admin")
class FaskesAdminKlasifikasiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.root = get_user_model().objects.create_superuser("root", password="x")
        cls.wilayah = Wilayah.objects.create(nama="DKI JAKARTA")
        cls.a = Faskes.objects.create(wilayah=cls.wilayah, kode_faskes="K1", nama_faskes="RS A")
        cls.b = Faskes.objects.create(wilayah=cls.wilayah, kode_faskes="K2", nama_faskes="KLINIK B")

    def setUp(self):
        self.client.force_login(self.root)
        self.url = reverse("admin:faskes_faskes_changelist")

    @staticmethod
    def pesan(response):
        return [str(m) for m in response.context["messages"]]

    def jalankan(self, aksi, *faskes):
        # "index" wajib ada agar Django menjalankan aksi (tombol "Buka" pada halaman daftar).
        return self.client.post(
            self.url, {"action": aksi, "index": 0, "_selected_action": [f.pk for f in faskes]}, follow=True
        )

    def test_admin_menandai_dan_mencatat_log_perubahan(self):
        response = self.jalankan("tandai_bukan_rumah_sakit", self.b)

        self.b.refresh_from_db()
        self.assertEqual(self.b.scope_rumah_sakit, ScopeRumahSakit.NON_RUMAH_SAKIT)
        self.a.refresh_from_db()
        self.assertEqual(self.a.scope_rumah_sakit, ScopeRumahSakit.BELUM_DIVERIFIKASI)  # tidak ikut berubah
        self.assertIn('1 faskes ditandai "Bukan rumah sakit" (0 sudah berstatus sama).', self.pesan(response))
        log = LogEntry.objects.get(object_id=str(self.b.pk), action_flag=CHANGE)
        self.assertEqual(log.user, self.root)
        self.assertIn('"Belum diverifikasi" -> "Bukan rumah sakit"', log.change_message)

    def test_tandai_rumah_sakit_dan_kembalikan_ke_belum_diverifikasi(self):
        self.jalankan("tandai_rumah_sakit", self.a, self.b)
        self.assertEqual(
            set(Faskes.objects.values_list("scope_rumah_sakit", flat=True)), {ScopeRumahSakit.RUMAH_SAKIT}
        )

        response = self.jalankan("tandai_belum_diverifikasi", self.a)
        self.a.refresh_from_db()
        self.assertEqual(self.a.scope_rumah_sakit, ScopeRumahSakit.BELUM_DIVERIFIKASI)
        self.assertIn('1 faskes ditandai "Belum diverifikasi" (0 sudah berstatus sama).', self.pesan(response))

    def test_menandai_ulang_status_yang_sama_tidak_membuat_log(self):
        response = self.jalankan("tandai_belum_diverifikasi", self.a)

        self.assertIn('0 faskes ditandai "Belum diverifikasi" (1 sudah berstatus sama).', self.pesan(response))
        self.assertFalse(LogEntry.objects.filter(object_id=str(self.a.pk)).exists())

    def test_daftar_dapat_difilter_berdasarkan_klasifikasi(self):
        Faskes.objects.filter(pk=self.b.pk).update(scope_rumah_sakit=ScopeRumahSakit.NON_RUMAH_SAKIT)

        response = self.client.get(self.url, {"scope_rumah_sakit__exact": "NON_RUMAH_SAKIT"})

        self.assertContains(response, "KLINIK B")
        self.assertNotContains(response, "RS A")
