"""Klasifikasi jenis faskes (fondasi multi-form): kategori, otorisasi default-deny, audit log, form basi, CSRF,
integrasi Buat Kredensial, dan kompatibilitas dengan alur lama (saklar mati). Semua data fiktif.

Konkurensi sungguhan (dua transaksi PostgreSQL) ada di test_klasifikasi_konkurensi.py.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.accounts.aktor import get_system_actor
from apps.faskes import klasifikasi
from apps.faskes.models import (
    Faskes,
    JenisFaskes,
    KantorCabang,
    LogKlasifikasiAppendOnlyError,
    LogKlasifikasiFaskes,
    ScopeRumahSakit,
    Wilayah,
)
from apps.kredensial import services as kredensial_services
from apps.kredensial.models import PERIODE_KREDENSIAL_BARU, Kredensial

from .test_import_faskes import ImportFaskesTestBase

# Pengelolaan klasifikasi aktif (saklar pengelolaan + login wajib) DAN routing berdasarkan jenis aktif. Pengguna tetap
# butuh izin eksplisit (`petugas`). Kombinasi pengelolaan aktif + routing mati diuji di test_pengelolaan_klasifikasi.py.
PENGELOLAAN_AKTIF = override_settings(KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=True, AUTH_WAJIB=True)
KLASIFIKASI_AKTIF = override_settings(KLASIFIKASI_FASKES_AKTIF=True, KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=True, AUTH_WAJIB=True)


def izin_klasifikasi():
    return Permission.objects.get(content_type__app_label="faskes", codename="klasifikasi_jenis_faskes")


def petugas(username="petugas", **kwargs):
    """Pengguna login (bukan staff/superuser) yang diberi izin klasifikasi secara eksplisit."""
    user = get_user_model().objects.create_user(username, password="x", email=f"{username}@contoh.test", **kwargs)
    user.user_permissions.add(izin_klasifikasi())
    return user


class KlasifikasiBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.wilayah = Wilayah.objects.create(nama="WILAYAH UJI")
        cls.kantor = KantorCabang.objects.create(wilayah=cls.wilayah, nama="KANTOR UJI")
        cls.faskes = Faskes.objects.create(
            wilayah=cls.wilayah, kantor=cls.kantor, kode_faskes="UJI-001", nama_faskes="FASKES FIKTIF SATU"
        )
        cls.legacy = Faskes.objects.create(wilayah=cls.wilayah, kode_faskes="UJI-LAMA", nama_faskes="FASKES LAMA")

    def segar(self, faskes=None):
        return Faskes.objects.get(pk=(faskes or self.faskes).pk)

    def url(self, faskes=None):
        return reverse("faskes:klasifikasi", args=[(faskes or self.faskes).pk])

    def data(self, jenis=JenisFaskes.KLINIK, faskes=None, **ubah):
        faskes = self.segar(faskes)
        data = {
            "jenis": jenis,
            "alasan": "Izin operasional klinik fiktif diperiksa.",
            "dasar_verifikasi": "IO-FIKTIF-001",
            "jenis_diharapkan": faskes.jenis_faskes,
            "log_diharapkan": klasifikasi.log_terakhir_id(faskes),
        }
        data.update(ubah)
        return {k: v for k, v in data.items() if v is not None}

    def klasifikasikan(self, user, jenis=JenisFaskes.KLINIK, faskes=None, **ubah):
        faskes = self.segar(faskes)
        argumen = {
            "faskes_id": faskes.pk,
            "jenis_baru": jenis,
            "alasan": "Alasan uji.",
            "dasar_verifikasi": "",
            "user": user,
            "jenis_diharapkan": faskes.jenis_faskes,
            "log_diharapkan": klasifikasi.log_terakhir_id(faskes),
            "asal": klasifikasi.ASAL_BUAT_KREDENSIAL,
        }
        argumen.update(ubah)
        return klasifikasi.klasifikasikan(**argumen)


# ---------------------------------------------------------------------------------------------------------------
# Kategori & model
# ---------------------------------------------------------------------------------------------------------------


class KategoriJenisFaskesTests(KlasifikasiBase):
    def test_tujuh_kategori_dan_default_belum_diverifikasi(self):
        self.assertEqual(
            JenisFaskes.values,
            [
                "RUMAH_SAKIT",
                "KLINIK",
                "PUSKESMAS",
                "BALAI_PENGOBATAN",
                "PRAKTIK_DOKTER_BERSAMA",
                "LAINNYA",
                "BELUM_DIVERIFIKASI",
            ],
        )
        self.assertEqual(self.faskes.jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)

    def test_database_menolak_jenis_di_luar_pilihan(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Faskes.objects.filter(pk=self.faskes.pk).update(jenis_faskes="TEBAKAN")

    def test_insert_tanpa_kolom_jenis_mendapat_default_database(self):
        """Kode versi lama (belum mengenal jenis_faskes) yang masih berjalan setelah migrate tetap dapat menambah faskes."""
        from django.db import connection

        with connection.cursor() as c:
            c.execute(
                "insert into faskes_faskes (wilayah_id, kantor_id, kode_faskes, nama_faskes, scope_rumah_sakit, created_at, updated_at) "
                "values (%s, %s, 'UJI-SQL', 'FASKES SQL LAMA', 'RUMAH_SAKIT', %s, %s)",
                [self.wilayah.pk, self.kantor.pk, "2026-01-01 00:00:00+00:00", "2026-01-01 00:00:00+00:00"],
            )
        self.assertEqual(Faskes.objects.get(kode_faskes="UJI-SQL").jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)

    def test_pemetaan_jenis_ke_formulir(self):
        harapan = {
            JenisFaskes.RUMAH_SAKIT: klasifikasi.FORMULIR_RS,
            JenisFaskes.KLINIK: klasifikasi.FORMULIR_PRATAMA,
            JenisFaskes.PUSKESMAS: klasifikasi.FORMULIR_PRATAMA,
            JenisFaskes.BALAI_PENGOBATAN: klasifikasi.FORMULIR_PRATAMA,
            JenisFaskes.PRAKTIK_DOKTER_BERSAMA: klasifikasi.FORMULIR_PRATAMA,
            JenisFaskes.LAINNYA: None,
            JenisFaskes.BELUM_DIVERIFIKASI: None,
        }
        for jenis, formulir in harapan.items():
            with self.subTest(jenis=jenis):
                self.assertEqual(klasifikasi.formulir_untuk(jenis), formulir)
        self.assertEqual(klasifikasi.FORMULIR_TERSEDIA, frozenset({klasifikasi.FORMULIR_RS}))

    @override_settings(KLASIFIKASI_FASKES_AKTIF=True)
    def test_saklar_hidup_hanya_rumah_sakit_terverifikasi_yang_bisa_dibuat(self):
        for jenis in JenisFaskes.values:
            with self.subTest(jenis=jenis):
                f = Faskes(wilayah=self.wilayah, kode_faskes="X", nama_faskes="X", jenis_faskes=jenis)
                alasan = klasifikasi.alasan_tidak_bisa_dibuat(f)
                if jenis == JenisFaskes.RUMAH_SAKIT:
                    self.assertIsNone(alasan)
                else:
                    self.assertTrue(alasan)
        f = Faskes(wilayah=self.wilayah, kode_faskes="X", nama_faskes="X", jenis_faskes=JenisFaskes.PUSKESMAS)
        self.assertIn("Formulir Kredensial PLKK Pratama", klasifikasi.alasan_tidak_bisa_dibuat(f))
        f.jenis_faskes = JenisFaskes.BELUM_DIVERIFIKASI
        self.assertIn("belum diverifikasi", klasifikasi.alasan_tidak_bisa_dibuat(f))

    @override_settings(KLASIFIKASI_FASKES_AKTIF=True)
    def test_belum_diverifikasi_tidak_pernah_dianggap_rumah_sakit_walau_scope_lama_rumah_sakit(self):
        f = Faskes(
            wilayah=self.wilayah, kode_faskes="X", nama_faskes="RS X", scope_rumah_sakit=ScopeRumahSakit.RUMAH_SAKIT
        )
        self.assertIn("belum diverifikasi", klasifikasi.alasan_tidak_bisa_dibuat(f))

    def test_saklar_mati_memakai_aturan_scope_lama_dengan_pesan_sama(self):
        f = Faskes(wilayah=self.wilayah, kode_faskes="K9", nama_faskes="KLINIK Z")  # jenis BELUM_DIVERIFIKASI
        self.assertIsNone(klasifikasi.alasan_tidak_bisa_dibuat(f))  # BELUM_DIVERIFIKASI scope: boleh (aturan lama)
        f.scope_rumah_sakit = ScopeRumahSakit.NON_RUMAH_SAKIT
        self.assertEqual(
            klasifikasi.alasan_tidak_bisa_dibuat(f),
            "KLINIK Z (K9) ditandai bukan rumah sakit sehingga tidak dapat dipakai untuk Kredensial PLKK Rumah Sakit.",
        )

    def test_klasifikasi_tidak_ditebak_dari_nama(self):
        for nama in ("RS UMUM", "KLINIK PRATAMA", "PUSKESMAS KECAMATAN"):
            f = Faskes.objects.create(wilayah=self.wilayah, kantor=self.kantor, kode_faskes=nama, nama_faskes=nama)
            self.assertEqual(f.jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)


class ImportTidakMengubahJenisTests(ImportFaskesTestBase):
    def test_import_ulang_mempertahankan_jenis_dan_faskes_baru_belum_diverifikasi(self):
        self.import_dasar()
        # Mensimulasikan hasil klasifikasi sebelumnya (jalur resmi diuji di test lain).
        Faskes.objects.filter(kode_faskes__in=["K001", "K002"]).update(jenis_faskes=JenisFaskes.KLINIK)

        self.import_dasar(
            rows=[["KODE", "NAMA"], ["K001", "RS Alfa"], ["K002", "RS Beta Ganti Nama"], ["K777", "RS Baru"]], perbarui_nama=True
        )

        jenis = dict(Faskes.objects.values_list("kode_faskes", "jenis_faskes"))
        self.assertEqual(jenis["K001"], JenisFaskes.KLINIK)
        self.assertEqual(jenis["K002"], JenisFaskes.KLINIK)  # nama berubah lewat import, jenis tetap
        self.assertEqual(jenis["K777"], JenisFaskes.BELUM_DIVERIFIKASI)


# ---------------------------------------------------------------------------------------------------------------
# Otorisasi (default deny)
# ---------------------------------------------------------------------------------------------------------------


class OtorisasiServiceTests(KlasifikasiBase):
    def test_saklar_pengelolaan_mati_selalu_ditolak_walau_superuser(self):
        root = get_user_model().objects.create_superuser("root", password="x")
        with override_settings(AUTH_WAJIB=True):
            self.assertFalse(klasifikasi.boleh_mengklasifikasi(root))
            self.assertFalse(klasifikasi.boleh_mengklasifikasi(petugas()))

    @override_settings(KLASIFIKASI_FASKES_AKTIF=True, KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=True, AUTH_WAJIB=False)
    def test_mode_demo_tanpa_login_selalu_ditolak(self):
        user = petugas()
        self.assertFalse(klasifikasi.pengelolaan_aktif())
        self.assertFalse(klasifikasi.boleh_mengklasifikasi(user))
        with self.assertRaises(klasifikasi.KlasifikasiDitolak):
            self.klasifikasikan(user)
        self.assertEqual(self.segar().jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())

    @KLASIFIKASI_AKTIF
    def test_matriks_pengguna(self):
        from django.contrib.auth.models import AnonymousUser

        User = get_user_model()
        tanpa_izin = User.objects.create_user("biasa", password="x")
        staff_tanpa_izin = User.objects.create_user("staff", password="x", is_staff=True)
        nonaktif = petugas("nonaktif", is_active=False)
        lewat_grup = User.objects.create_user("grup", password="x")
        grup = Group.objects.create(name="Petugas klasifikasi")
        grup.permissions.add(izin_klasifikasi())
        lewat_grup.groups.add(grup)
        sistem = get_system_actor()
        sistem.user_permissions.add(izin_klasifikasi())  # bahkan bila diberi izin, aktor sistem bukan petugas
        root = User.objects.create_superuser("root", password="x")
        root_berizin = User.objects.create_superuser("root2", password="x")
        root_berizin.user_permissions.add(izin_klasifikasi())

        harapan = {
            "anonim": (AnonymousUser(), False),
            "None": (None, False),
            "tanpa izin": (tanpa_izin, False),
            "staff tanpa izin": (staff_tanpa_izin, False),
            "nonaktif": (nonaktif, False),
            "aktor sistem": (User.objects.get(pk=sistem.pk), False),
            "izin langsung": (petugas(), True),
            "izin lewat grup": (lewat_grup, True),
            # Izin harus diberikan EKSPLISIT: status superuser saja tidak cukup.
            "superuser tanpa izin eksplisit": (root, False),
            "superuser dengan izin eksplisit": (root_berizin, True),
        }
        for nama, (user, boleh) in harapan.items():
            with self.subTest(pengguna=nama):
                self.assertEqual(klasifikasi.boleh_mengklasifikasi(user), boleh)
                if not boleh:
                    with self.assertRaises(klasifikasi.KlasifikasiDitolak):
                        self.klasifikasikan(user)
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())


@KLASIFIKASI_AKTIF
class HalamanKlasifikasiAksesTests(KlasifikasiBase):
    def test_saklar_pengelolaan_mati_404_untuk_get_dan_post_walau_berizin_dan_routing_hidup(self):
        self.client.force_login(petugas())
        with override_settings(KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=False):
            self.assertEqual(self.client.get(self.url()).status_code, 404)
            self.assertEqual(self.client.post(self.url(), self.data()).status_code, 404)
        self.assertEqual(self.segar().jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)

    def test_mode_demo_tanpa_login_404(self):
        with override_settings(AUTH_WAJIB=False):
            self.assertEqual(self.client.get(self.url()).status_code, 404)
            self.assertEqual(self.client.post(self.url(), self.data()).status_code, 404)
            # Sesi berizin yang tersisa pun tidak membuka fitur selama login tidak wajib.
            self.client.force_login(petugas())
            self.assertEqual(self.client.post(self.url(), self.data()).status_code, 404)
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())

    def test_anonim_diarahkan_ke_login_dan_tidak_mengubah_data(self):
        for response in (self.client.get(self.url()), self.client.post(self.url(), self.data())):
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("accounts:masuk"), response["Location"])
        self.assertEqual(self.segar().jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)

    def test_login_tanpa_izin_403_get_dan_post_langsung(self):
        self.client.force_login(get_user_model().objects.create_user("biasa", password="x", is_staff=True))
        self.assertEqual(self.client.get(self.url()).status_code, 403)
        # POST langsung (tanpa membuka halaman), termasuk mencoba menyisipkan identitas petugas lain.
        lain = petugas("lain")
        response = self.client.post(self.url(), self.data(aktor=lain.pk, aktor_id=lain.pk, aktor_username="lain"))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.segar().jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())

    def test_faskes_legacy_dan_tidak_ada_404(self):
        self.client.force_login(petugas())
        self.assertEqual(self.client.get(self.url(self.legacy)).status_code, 404)
        self.assertEqual(self.client.post(self.url(self.legacy), self.data(faskes=self.legacy)).status_code, 404)
        self.assertEqual(self.client.get(reverse("faskes:klasifikasi", args=[999999])).status_code, 404)

    def test_csrf_wajib(self):
        klien = Client(enforce_csrf_checks=True)
        klien.force_login(petugas())
        self.assertEqual(klien.post(self.url(), self.data()).status_code, 403)
        self.assertEqual(self.segar().jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)
        # Dengan token dari halaman, POST yang sama berhasil (CSRF bukan pengganti izin; keduanya diperiksa).
        klien.get(self.url())
        response = klien.post(self.url(), {**self.data(), "csrfmiddlewaretoken": klien.cookies["csrftoken"].value})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.segar().jenis_faskes, JenisFaskes.KLINIK)


# ---------------------------------------------------------------------------------------------------------------
# Klasifikasi berhasil + audit
# ---------------------------------------------------------------------------------------------------------------


@KLASIFIKASI_AKTIF
class KlasifikasiBerhasilTests(KlasifikasiBase):
    def setUp(self):
        self.user = petugas()
        self.client.force_login(self.user)

    def test_halaman_menampilkan_form_tanpa_pilihan_belum_diverifikasi(self):
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(JenisFaskes.BELUM_DIVERIFIKASI, dict(response.context["form"].fields["jenis"].choices))
        self.assertContains(response, "Belum pernah diklasifikasikan")

    def test_klasifikasi_menyimpan_jenis_scope_dan_log_dengan_aktor_dari_sesi(self):
        lain = petugas("lain")
        response = self.client.post(
            self.url(), self.data(JenisFaskes.PUSKESMAS, aktor=lain.pk, aktor_id=lain.pk, aktor_username="lain")
        )
        self.assertRedirects(response, self.url())
        f = self.segar()
        self.assertEqual((f.jenis_faskes, f.scope_rumah_sakit), (JenisFaskes.PUSKESMAS, ScopeRumahSakit.NON_RUMAH_SAKIT))

        log = LogKlasifikasiFaskes.objects.get()
        self.assertEqual(log.faskes, f)
        self.assertEqual((log.kode_faskes, log.nama_faskes), ("UJI-001", "FASKES FIKTIF SATU"))
        self.assertEqual((log.jenis_sebelum, log.jenis_sesudah), (JenisFaskes.BELUM_DIVERIFIKASI, JenisFaskes.PUSKESMAS))
        self.assertEqual((log.scope_sebelum, log.scope_sesudah), (ScopeRumahSakit.BELUM_DIVERIFIKASI, ScopeRumahSakit.NON_RUMAH_SAKIT))
        # Aktor = pengguna login, bukan nilai yang disisipkan di POST.
        self.assertEqual((log.aktor, log.aktor_username, log.aktor_email), (self.user, "petugas", "petugas@contoh.test"))
        self.assertEqual(log.alasan, "Izin operasional klinik fiktif diperiksa.")
        self.assertEqual(log.dasar_verifikasi, "IO-FIKTIF-001")
        self.assertEqual(log.asal, klasifikasi.ASAL_BUAT_KREDENSIAL)
        self.assertIsNotNone(log.waktu)

    def test_rumah_sakit_menyelaraskan_scope_rumah_sakit(self):
        self.client.post(self.url(), self.data(JenisFaskes.RUMAH_SAKIT))
        self.assertEqual(self.segar().scope_rumah_sakit, ScopeRumahSakit.RUMAH_SAKIT)

    def test_semua_jenis_pasti_dapat_ditetapkan(self):
        for jenis, _ in klasifikasi.JENIS_PILIHAN:
            with self.subTest(jenis=jenis):
                f = Faskes.objects.create(wilayah=self.wilayah, kantor=self.kantor, kode_faskes=f"J-{jenis}", nama_faskes=jenis)
                self.assertEqual(self.client.post(self.url(f), self.data(jenis, faskes=f)).status_code, 302)
                self.assertEqual(self.segar(f).jenis_faskes, jenis)

    def test_klasifikasi_berulang_mencatat_riwayat_utuh(self):
        self.client.post(self.url(), self.data(JenisFaskes.KLINIK, alasan="Pertama."))
        kedua = petugas("kedua")
        self.client.force_login(kedua)
        self.client.post(self.url(), self.data(JenisFaskes.RUMAH_SAKIT, alasan="Koreksi: izin RS."))

        pertama, terakhir = LogKlasifikasiFaskes.objects.order_by("pk")
        self.assertEqual((pertama.jenis_sebelum, pertama.jenis_sesudah, pertama.aktor), (JenisFaskes.BELUM_DIVERIFIKASI, JenisFaskes.KLINIK, self.user))
        self.assertEqual((terakhir.jenis_sebelum, terakhir.jenis_sesudah, terakhir.aktor), (JenisFaskes.KLINIK, JenisFaskes.RUMAH_SAKIT, kedua))
        self.assertEqual((pertama.alasan, terakhir.alasan), ("Pertama.", "Koreksi: izin RS."))
        self.assertEqual(self.segar().scope_rumah_sakit, ScopeRumahSakit.RUMAH_SAKIT)
        response = self.client.get(self.url())
        self.assertEqual(len(response.context["riwayat"]), 2)

    def test_isian_tidak_sah_ditolak_tanpa_perubahan(self):
        kasus = {
            "alasan kosong": self.data(alasan="   "),
            "alasan hilang": self.data(alasan=None),
            "alasan terlalu panjang": self.data(alasan="x" * (klasifikasi.ALASAN_MAKS + 1)),
            "jenis belum diverifikasi": self.data(JenisFaskes.BELUM_DIVERIFIKASI),
            "jenis tebakan": self.data("RSUD"),
            "jenis kosong": self.data(""),
            "penanda versi hilang": self.data(log_diharapkan=None),
            "penanda versi bukan angka": self.data(log_diharapkan="x"),
        }
        for nama, data in kasus.items():
            with self.subTest(kasus=nama):
                self.assertEqual(self.client.post(self.url(), data).status_code, 400)
        self.assertEqual(self.segar().jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())

    def test_jenis_sama_dengan_saat_ini_ditolak(self):
        self.client.post(self.url(), self.data(JenisFaskes.KLINIK))
        response = self.client.post(self.url(), self.data(JenisFaskes.KLINIK))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(LogKlasifikasiFaskes.objects.count(), 1)

    def test_form_basi_ditolak_409_tanpa_perubahan(self):
        basi = self.data(JenisFaskes.PUSKESMAS)  # dibuka sebelum petugas lain menyimpan
        self.client.post(self.url(), self.data(JenisFaskes.KLINIK))

        response = self.client.post(self.url(), basi)
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, "sudah diubah petugas lain", status_code=409)
        self.assertEqual(self.segar().jenis_faskes, JenisFaskes.KLINIK)
        self.assertEqual(LogKlasifikasiFaskes.objects.count(), 1)
        # Halaman 409 membawa penanda versi terbaru: kirim ulang setelah diperiksa berhasil.
        form = response.context["form"]
        self.assertEqual(form.initial["log_diharapkan"], LogKlasifikasiFaskes.objects.get().pk)

    def test_form_basi_aba_terdeteksi_lewat_penanda_log(self):
        """Jenis kembali ke nilai semula (KLINIK -> RS -> KLINIK): jenis sama, tetapi form tetap basi."""
        self.client.post(self.url(), self.data(JenisFaskes.KLINIK))
        basi = self.data(JenisFaskes.PUSKESMAS)
        self.client.post(self.url(), self.data(JenisFaskes.RUMAH_SAKIT))
        self.client.post(self.url(), self.data(JenisFaskes.KLINIK))
        self.assertEqual(self.client.post(self.url(), basi).status_code, 409)
        self.assertEqual(self.segar().jenis_faskes, JenisFaskes.KLINIK)

    def test_izin_dicabut_setelah_halaman_dibuka_post_ditolak(self):
        data = self.data()
        self.user.user_permissions.remove(izin_klasifikasi())
        self.assertEqual(self.client.post(self.url(), data).status_code, 403)
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())

    def test_akun_dinonaktifkan_setelah_login_ditolak(self):
        data = self.data()
        get_user_model().objects.filter(pk=self.user.pk).update(is_active=False)
        response = self.client.post(self.url(), data)
        self.assertIn(response.status_code, (302, 403))  # sesi pengguna nonaktif tidak lagi terautentikasi
        self.assertEqual(self.segar().jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())


# ---------------------------------------------------------------------------------------------------------------
# Log append-only & durable
# ---------------------------------------------------------------------------------------------------------------


@KLASIFIKASI_AKTIF
class LogAppendOnlyTests(KlasifikasiBase):
    def setUp(self):
        self.user = petugas()
        self.log = self.klasifikasikan(self.user, JenisFaskes.KLINIK, alasan="Awal.")

    def test_log_tidak_dapat_diubah_atau_dihapus_lewat_aplikasi(self):
        self.log.alasan = "Diubah"
        with self.assertRaises(LogKlasifikasiAppendOnlyError):
            self.log.save()
        with self.assertRaises(LogKlasifikasiAppendOnlyError):
            self.log.delete()
        with self.assertRaises(LogKlasifikasiAppendOnlyError):
            LogKlasifikasiFaskes.objects.update(alasan="x")
        with self.assertRaises(LogKlasifikasiAppendOnlyError):
            LogKlasifikasiFaskes.objects.all().delete()
        self.assertEqual(LogKlasifikasiFaskes.objects.get().alasan, "Awal.")

    def test_constraint_database_log(self):
        dasar = {
            "faskes": self.faskes,
            "kode_faskes": "UJI-001",
            "nama_faskes": "X",
            "scope_sebelum": ScopeRumahSakit.BELUM_DIVERIFIKASI,
            "scope_sesudah": ScopeRumahSakit.NON_RUMAH_SAKIT,
            "alasan": "a",
            "aktor": self.user,
            "aktor_username": "petugas",
            "asal": "uji",
        }
        salah = {
            "kembali ke belum diverifikasi": {"jenis_sebelum": JenisFaskes.KLINIK, "jenis_sesudah": JenisFaskes.BELUM_DIVERIFIKASI},
            "tidak berubah": {"jenis_sebelum": JenisFaskes.KLINIK, "jenis_sesudah": JenisFaskes.KLINIK},
            "jenis tebakan": {"jenis_sebelum": JenisFaskes.KLINIK, "jenis_sesudah": "RSUD"},
            "alasan kosong": {"jenis_sebelum": JenisFaskes.KLINIK, "jenis_sesudah": JenisFaskes.PUSKESMAS, "alasan": ""},
            "aktor kosong": {"jenis_sebelum": JenisFaskes.KLINIK, "jenis_sesudah": JenisFaskes.PUSKESMAS, "aktor_username": ""},
        }
        for nama, ubah in salah.items():
            with self.subTest(kasus=nama), self.assertRaises(IntegrityError), transaction.atomic():
                LogKlasifikasiFaskes.objects.create(**{**dasar, **ubah})

    def test_log_bertahan_saat_diklasifikasikan_ulang_dan_master_berganti_nama(self):
        self.klasifikasikan(self.user, JenisFaskes.PUSKESMAS)
        Faskes.objects.filter(pk=self.faskes.pk).update(nama_faskes="NAMA BARU")
        awal = LogKlasifikasiFaskes.objects.get(pk=self.log.pk)
        self.assertEqual((awal.jenis_sebelum, awal.jenis_sesudah, awal.nama_faskes), (JenisFaskes.BELUM_DIVERIFIKASI, JenisFaskes.KLINIK, "FASKES FIKTIF SATU"))
        self.assertEqual(LogKlasifikasiFaskes.objects.count(), 2)

    def test_faskes_dan_petugas_dengan_log_tidak_dapat_dihapus(self):
        with self.assertRaises(ProtectedError):
            Faskes.objects.get(pk=self.faskes.pk).delete()
        with self.assertRaises(ProtectedError):
            get_user_model().objects.get(pk=self.user.pk).delete()
        self.assertTrue(LogKlasifikasiFaskes.objects.filter(pk=self.log.pk).exists())


# ---------------------------------------------------------------------------------------------------------------
# Integrasi "Buat Kredensial Baru"
# ---------------------------------------------------------------------------------------------------------------


class BuatKredensialBase(KlasifikasiBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.rs = Faskes.objects.create(
            wilayah=cls.wilayah, kantor=cls.kantor, kode_faskes="UJI-RS", nama_faskes="RS FIKTIF",
            scope_rumah_sakit=ScopeRumahSakit.RUMAH_SAKIT,
        )
        cls.bukan_rs = Faskes.objects.create(
            wilayah=cls.wilayah, kantor=cls.kantor, kode_faskes="UJI-NON", nama_faskes="FASKES NON RS",
            scope_rumah_sakit=ScopeRumahSakit.NON_RUMAH_SAKIT,
        )

    def kirim(self, faskes, periode=PERIODE_KREDENSIAL_BARU):
        return self.client.post(
            reverse("kredensial:baru"),
            {"wilayah": self.wilayah.pk, "kantor": self.kantor.pk, "faskes": faskes.pk, "kode_faskes": faskes.kode_faskes, "periode": periode},
        )

    def api(self):
        return self.client.get(reverse("faskes:api_faskes"), {"wilayah": self.wilayah.pk, "kantor": self.kantor.pk}).json()["results"]


class BuatKredensialSaklarMatiTests(BuatKredensialBase):
    """Kompatibilitas: saklar mati (default) = perilaku lama persis."""

    def test_api_bentuk_respons_dan_isi_sama_seperti_sebelumnya(self):
        hasil = self.api()
        self.assertEqual({tuple(sorted(r)) for r in hasil}, {("id", "kode", "label", "nama")})
        self.assertEqual({r["kode"] for r in hasil}, {"UJI-001", "UJI-RS"})  # NON_RUMAH_SAKIT tetap disembunyikan

    def test_faskes_belum_diverifikasi_tetap_dapat_dibuat_kredensial_seperti_sebelumnya(self):
        response = self.kirim(self.faskes)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Kredensial.objects.filter(faskes=self.faskes).exists())

    def test_halaman_tidak_menampilkan_jenis_faskes(self):
        response = self.client.get(reverse("kredensial:baru"))
        self.assertNotContains(response, 'id="jenis-faskes"')
        self.assertNotContains(response, 'id="info-jenis-faskes"')
        response = self.kirim(self.bukan_rs)  # ditolak (galat) -> opsi dirender server
        self.assertNotContains(response, "data-jenis-label")


@override_settings(KLASIFIKASI_FASKES_AKTIF=True)
class BuatKredensialSaklarHidupTests(BuatKredensialBase):
    def test_api_menampilkan_jenis_tanpa_tautan_untuk_pengguna_tanpa_izin(self):
        hasil = {r["kode"]: r for r in self.api()}
        self.assertEqual(set(hasil), {"UJI-001", "UJI-RS", "UJI-NON"})  # semua jenis terlihat
        self.assertEqual(hasil["UJI-001"]["jenis"], JenisFaskes.BELUM_DIVERIFIKASI)
        self.assertFalse(hasil["UJI-001"]["terverifikasi"])
        self.assertFalse(hasil["UJI-001"]["bisa_dibuat"])
        self.assertTrue(all("url_klasifikasi" not in r for r in hasil.values()))

    @PENGELOLAAN_AKTIF
    def test_api_tautan_klasifikasi_hanya_untuk_petugas_berwenang(self):
        self.client.force_login(get_user_model().objects.create_user("biasa", password="x"))
        self.assertTrue(all("url_klasifikasi" not in r for r in self.api()))
        self.client.force_login(petugas())
        self.assertTrue(all(r["url_klasifikasi"] == reverse("faskes:klasifikasi", args=[r["id"]]) for r in self.api()))

    def test_faskes_belum_diverifikasi_ditolak_walau_scope_lama_rumah_sakit(self):
        for faskes in (self.faskes, self.rs):
            with self.subTest(faskes=faskes.kode_faskes):
                response = self.kirim(faskes)
                self.assertEqual(response.status_code, 200)
                self.assertIn("belum diverifikasi", " ".join(response.context["form"].errors["faskes"]))
        self.assertFalse(Kredensial.objects.exists())

    def test_jenis_tanpa_formulir_tersedia_ditolak(self):
        for jenis in (JenisFaskes.KLINIK, JenisFaskes.PUSKESMAS, JenisFaskes.BALAI_PENGOBATAN,
                      JenisFaskes.PRAKTIK_DOKTER_BERSAMA, JenisFaskes.LAINNYA):
            with self.subTest(jenis=jenis):
                Faskes.objects.filter(pk=self.faskes.pk).update(jenis_faskes=jenis)
                response = self.kirim(self.faskes)
                self.assertEqual(response.status_code, 200)
                self.assertIn("faskes", response.context["form"].errors)
        self.assertFalse(Kredensial.objects.exists())

    def test_rumah_sakit_terverifikasi_membuat_kredensial_rs(self):
        Faskes.objects.filter(pk=self.rs.pk).update(jenis_faskes=JenisFaskes.RUMAH_SAKIT)
        response = self.kirim(self.rs)
        kredensial = Kredensial.objects.get()
        self.assertRedirects(response, reverse("kredensial:identitas", args=[kredensial.pk]))
        self.assertEqual(kredensial.faskes, self.rs)

    def test_service_dan_model_clean_ikut_menolak_tanpa_melewati_form(self):
        with self.assertRaises(kredensial_services.FaskesTidakEligible):
            kredensial_services.buat_kredensial(faskes=self.faskes, periode=2026)
        from django.core.exceptions import ValidationError

        with self.assertRaises(ValidationError):
            Kredensial(faskes=self.faskes, periode=2026).full_clean()
        self.assertFalse(Kredensial.objects.exists())

    def test_service_memeriksa_jenis_dari_database_bukan_objek_basi(self):
        basi = Faskes.objects.get(pk=self.rs.pk)
        basi.jenis_faskes = JenisFaskes.RUMAH_SAKIT  # objek di memori "mengira" RS; database masih belum diverifikasi
        with self.assertRaises(kredensial_services.FaskesTidakEligible):
            kredensial_services.buat_kredensial(faskes=basi, periode=2026)

    def test_tanpa_catatan_pengantar_jenis_faskes(self):
        # Catatan "Jenis faskes menentukan formulir kredensial ... belum diverifikasi jenisnya ..." dihapus (permintaan
        # pengguna 2026-11-10), baik routing nama aktif maupun tidak; catatan cakupan RS lama juga tidak muncul.
        url = reverse("kredensial:baru")
        for routing in (False, True):
            with self.subTest(routing_nama=routing), override_settings(ROUTING_NAMA_FASKES_AKTIF=routing):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                for teks in ('id="info-jenis-faskes"', 'id="info-scope"', "Jenis faskes menentukan formulir kredensial",
                             "belum diverifikasi jenisnya", "Klasifikasi hanya dapat dilakukan petugas"):
                    self.assertNotContains(response, teks)

    def test_halaman_menampilkan_tautan_klasifikasi_hanya_untuk_berwenang(self):
        response = self.kirim(self.faskes)  # galat -> opsi dirender server
        self.assertContains(response, 'data-jenis-label="Belum diverifikasi"')
        self.assertNotContains(response, "data-url-klasifikasi")
        with override_settings(AUTH_WAJIB=True):
            self.client.force_login(petugas("tanpa-pengelolaan"))
            self.assertNotContains(self.kirim(self.faskes), "data-url-klasifikasi")  # pengelolaan mati: tanpa tautan
        with PENGELOLAAN_AKTIF:
            self.client.force_login(petugas())
            response = self.kirim(self.faskes)
            self.assertContains(response, f'data-url-klasifikasi="{reverse("faskes:klasifikasi", args=[self.faskes.pk])}"')


@KLASIFIKASI_AKTIF
class AlurKlasifikasiLaluBuatTests(BuatKredensialBase):
    def test_petugas_mengklasifikasikan_rumah_sakit_lalu_kredensial_rs_dapat_dibuat(self):
        self.client.force_login(petugas())
        self.assertEqual(self.kirim(self.faskes).status_code, 200)  # belum diverifikasi: ditolak
        self.client.post(self.url(), self.data(JenisFaskes.RUMAH_SAKIT))
        self.assertEqual(self.kirim(self.faskes).status_code, 302)
        self.assertEqual(Kredensial.objects.get().faskes, self.faskes)

    def test_klinik_terklasifikasi_tidak_bisa_memakai_form_rs_walau_saklar_dimatikan(self):
        self.client.force_login(petugas())
        self.client.post(self.url(), self.data(JenisFaskes.KLINIK))
        with override_settings(KLASIFIKASI_FASKES_AKTIF=False):
            response = self.kirim(self.faskes)
            self.assertEqual(response.status_code, 200)
            self.assertIn("faskes", response.context["form"].errors)
        self.assertFalse(Kredensial.objects.exists())


# ---------------------------------------------------------------------------------------------------------------
# Kredensial historis
# ---------------------------------------------------------------------------------------------------------------


class KredensialHistorisTests(BuatKredensialBase):
    def test_klasifikasi_tidak_mengubah_kredensial_yang_sudah_ada(self):
        # Kredensial dibuat lewat alur lama (saklar mati) untuk faskes yang belum diverifikasi.
        kredensial = kredensial_services.buat_kredensial(faskes=self.faskes, periode=2025)
        sebelum = Kredensial.objects.filter(pk=kredensial.pk).values().get()

        with PENGELOLAAN_AKTIF:
            self.klasifikasikan(petugas(), JenisFaskes.KLINIK)

        self.assertEqual(Kredensial.objects.filter(pk=kredensial.pk).values().get(), sebelum)
        self.assertEqual(Kredensial.objects.count(), 1)
        self.assertEqual(self.client.get(reverse("kredensial:detail", args=[kredensial.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("kredensial:identitas", args=[kredensial.pk])).status_code, 200)


# ---------------------------------------------------------------------------------------------------------------
# Regresi: jenis non-RS definitif tidak pernah memakai formulir RS, juga saat saklar mati & scope tidak sinkron
# ---------------------------------------------------------------------------------------------------------------

JENIS_NON_RS = [
    JenisFaskes.KLINIK,
    JenisFaskes.PUSKESMAS,
    JenisFaskes.BALAI_PENGOBATAN,
    JenisFaskes.PRAKTIK_DOKTER_BERSAMA,
    JenisFaskes.LAINNYA,
]
SEMUA_SCOPE = [ScopeRumahSakit.BELUM_DIVERIFIKASI, ScopeRumahSakit.RUMAH_SAKIT, ScopeRumahSakit.NON_RUMAH_SAKIT]
FLAG_MATI = override_settings(KLASIFIKASI_FASKES_AKTIF=False)
FLAG_HIDUP = override_settings(KLASIFIKASI_FASKES_AKTIF=True)
SEMUA_FLAG = [(False, FLAG_MATI), (True, FLAG_HIDUP)]


class JenisNonRsTidakPernahFormulirRsTests(BuatKredensialBase):
    """Guard di SERVICE (`buat_kredensial`), model (`Kredensial.clean`), form, dan dropdown/API."""

    def faskes_uji(self, jenis, scope, kode="UJI-REG"):
        return Faskes.objects.create(
            wilayah=self.wilayah, kantor=self.kantor, kode_faskes=kode, nama_faskes="FASKES REGRESI", jenis_faskes=jenis,
            scope_rumah_sakit=scope,
        )

    def assertServiceMenolak(self, faskes):
        with self.assertRaises(kredensial_services.FaskesTidakEligible):
            kredensial_services.buat_kredensial(faskes=faskes, periode=2026)
        self.assertFalse(Kredensial.objects.exists())

    def test_service_menolak_jenis_non_rs_saklar_mati_untuk_semua_scope(self):
        """Termasuk scope BELUM_DIVERIFIKASI dan RUMAH_SAKIT yang tidak sinkron dengan jenis (celah yang diperbaiki)."""
        for jenis in JENIS_NON_RS:
            for scope in SEMUA_SCOPE:
                with self.subTest(jenis=jenis, scope=scope), FLAG_MATI:
                    faskes = self.faskes_uji(jenis, scope)
                    self.assertServiceMenolak(faskes)
                    self.assertIn("bukan rumah sakit", klasifikasi.alasan_tidak_bisa_dibuat(faskes))
                    faskes.delete()

    def test_klinik_dan_puskesmas_dengan_scope_belum_atau_rs_saklar_mati_ditolak(self):
        for jenis in (JenisFaskes.KLINIK, JenisFaskes.PUSKESMAS):
            for scope in (ScopeRumahSakit.BELUM_DIVERIFIKASI, ScopeRumahSakit.RUMAH_SAKIT):
                with self.subTest(jenis=jenis, scope=scope), FLAG_MATI:
                    faskes = self.faskes_uji(jenis, scope)
                    self.assertServiceMenolak(faskes)
                    faskes.delete()

    def test_service_menolak_jenis_non_rs_saklar_hidup_untuk_semua_scope(self):
        for jenis in JENIS_NON_RS:
            for scope in SEMUA_SCOPE:
                with self.subTest(jenis=jenis, scope=scope), FLAG_HIDUP:
                    faskes = self.faskes_uji(jenis, scope)
                    self.assertServiceMenolak(faskes)
                    faskes.delete()

    def test_service_memeriksa_jenis_dari_database_bukan_objek_di_memori(self):
        """Objek faskes basi (masih BELUM/RS di memori) tidak boleh melewati guard saat database sudah non-RS."""
        for aktif, flag in SEMUA_FLAG:
            with self.subTest(saklar=aktif), flag:
                faskes = self.faskes_uji(JenisFaskes.BELUM_DIVERIFIKASI, ScopeRumahSakit.BELUM_DIVERIFIKASI)
                basi = Faskes.objects.get(pk=faskes.pk)
                Faskes.objects.filter(pk=faskes.pk).update(jenis_faskes=JenisFaskes.KLINIK)
                self.assertServiceMenolak(basi)
                faskes.delete()

    def test_model_clean_menolak_jenis_non_rs_saklar_mati(self):
        from django.core.exceptions import ValidationError

        for jenis in JENIS_NON_RS:
            with self.subTest(jenis=jenis), FLAG_MATI:
                faskes = self.faskes_uji(jenis, ScopeRumahSakit.BELUM_DIVERIFIKASI)
                with self.assertRaises(ValidationError):
                    Kredensial(faskes=faskes, periode=2026).full_clean()
                faskes.delete()

    def test_form_menolak_dan_dropdown_tidak_menampilkan_jenis_non_rs_saklar_mati(self):
        faskes = self.faskes_uji(JenisFaskes.KLINIK, ScopeRumahSakit.BELUM_DIVERIFIKASI)
        with FLAG_MATI:
            self.assertNotIn("UJI-REG", {r["kode"] for r in self.api()})
            response = self.kirim(faskes)
        self.assertEqual(response.status_code, 200)
        self.assertIn("faskes", response.context["form"].errors)
        self.assertFalse(Kredensial.objects.exists())

    def test_belum_diverifikasi_saklar_mati_perilaku_legacy_tetap(self):
        """Jenis BELUM_DIVERIFIKASI + saklar mati: hanya `scope_rumah_sakit` + setting existing yang menentukan."""
        kasus = [
            (ScopeRumahSakit.BELUM_DIVERIFIKASI, True, True),
            (ScopeRumahSakit.RUMAH_SAKIT, True, True),
            (ScopeRumahSakit.NON_RUMAH_SAKIT, True, False),
            (ScopeRumahSakit.BELUM_DIVERIFIKASI, False, False),  # mode ketat KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI=False
            (ScopeRumahSakit.RUMAH_SAKIT, False, True),
        ]
        for scope, izinkan_belum, boleh in kasus:
            with self.subTest(scope=scope, izinkan_belum=izinkan_belum), FLAG_MATI, override_settings(
                KREDENSIAL_IZINKAN_BELUM_DIVERIFIKASI=izinkan_belum
            ):
                faskes = self.faskes_uji(JenisFaskes.BELUM_DIVERIFIKASI, scope)
                if boleh:
                    kredensial = kredensial_services.buat_kredensial(faskes=faskes, periode=2026)
                    self.assertEqual(kredensial.faskes, faskes)
                    kredensial.delete()
                else:
                    self.assertServiceMenolak(faskes)
                    # Pesan lama tetap dipakai (bukan pesan jenis baru): jenis memang belum ditetapkan.
                    self.assertEqual(
                        klasifikasi.alasan_tidak_bisa_dibuat(faskes),
                        "FASKES REGRESI (UJI-REG) ditandai bukan rumah sakit sehingga tidak dapat dipakai untuk "
                        "Kredensial PLKK Rumah Sakit.",
                    )
                faskes.delete()

    def test_belum_diverifikasi_saklar_hidup_wajib_klasifikasi_walau_scope_rs(self):
        for scope in SEMUA_SCOPE:
            with self.subTest(scope=scope), FLAG_HIDUP:
                faskes = self.faskes_uji(JenisFaskes.BELUM_DIVERIFIKASI, scope)
                self.assertServiceMenolak(faskes)
                self.assertIn("belum diverifikasi", klasifikasi.alasan_tidak_bisa_dibuat(faskes))
                faskes.delete()

    def test_rumah_sakit_valid_tetap_bisa_membuat_kredensial_rs(self):
        for aktif, flag in SEMUA_FLAG:
            with self.subTest(saklar=aktif), flag:
                faskes = self.faskes_uji(JenisFaskes.RUMAH_SAKIT, ScopeRumahSakit.RUMAH_SAKIT)
                kredensial = kredensial_services.buat_kredensial(faskes=faskes, periode=2026)
                self.assertEqual((kredensial.faskes, kredensial.status), (faskes, "DRAFT"))
                kredensial.delete()
                faskes.delete()

    def test_jenis_rs_dengan_scope_bukan_rs_saklar_mati_tetap_mengikuti_aturan_lama(self):
        """Jenis RS + scope NON_RUMAH_SAKIT: aturan lama (scope) tetap menolak (konservatif); tidak dilonggarkan."""
        with FLAG_MATI:
            faskes = self.faskes_uji(JenisFaskes.RUMAH_SAKIT, ScopeRumahSakit.NON_RUMAH_SAKIT)
            self.assertServiceMenolak(faskes)

    def test_semua_jalur_pembuatan_lewat_service_yang_sama(self):
        """Penjaga: tidak ada jalur lain (view, seed_demo) yang membuat Kredensial tanpa `buat_kredensial`."""
        import inspect

        from apps.core.management.commands import seed_demo
        from apps.kredensial import views

        self.assertIn("services.buat_kredensial(", inspect.getsource(views.KredensialBaruView))
        sumber = inspect.getsource(seed_demo)
        self.assertIn("kredensial_services.buat_kredensial(", sumber)
        self.assertNotIn("Kredensial.objects.create(", sumber)


class KredensialHistorisTidakBerubahTests(BuatKredensialBase):
    """Klasifikasi/scope berubah SETELAH kredensial dibuat: kredensial historis tetap utuh dan dapat dibuka."""

    HALAMAN = ("kredensial:detail", "kredensial:identitas", "kredensial:legalitas", "kredensial:review")

    def test_kredensial_historis_utuh_dan_terbuka_walau_faskes_menjadi_non_rs_dan_scope_direset(self):
        kredensial = kredensial_services.buat_kredensial(faskes=self.faskes, periode=2025)  # alur lama
        sebelum = Kredensial.objects.filter(pk=kredensial.pk).values().get()

        with PENGELOLAAN_AKTIF:
            self.klasifikasikan(petugas(), JenisFaskes.KLINIK)
        Faskes.objects.filter(pk=self.faskes.pk).update(scope_rumah_sakit=ScopeRumahSakit.BELUM_DIVERIFIKASI)

        self.assertEqual(Kredensial.objects.filter(pk=kredensial.pk).values().get(), sebelum)
        for aktif, flag in SEMUA_FLAG:
            with self.subTest(saklar=aktif), flag:
                for nama in self.HALAMAN:
                    self.assertEqual(self.client.get(reverse(nama, args=[kredensial.pk])).status_code, 200, nama)
        # Faskes yang sama tidak bisa dibuatkan kredensial RS baru (periode lain), tetapi yang lama tidak disentuh.
        with FLAG_MATI:
            with self.assertRaises(kredensial_services.FaskesTidakEligible):
                kredensial_services.buat_kredensial(faskes=self.faskes, periode=2026)
        self.assertEqual(Kredensial.objects.count(), 1)
        self.assertEqual(Kredensial.objects.filter(pk=kredensial.pk).values().get(), sebelum)
