"""Saklar pengelolaan klasifikasi (KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF) terpisah dari routing (KLASIFIKASI_FASKES_AKTIF)
dan Formulir Pratama (FORMULIR_PRATAMA_AKTIF): matriks saklar, akses, alur bertahap dengan routing lama tetap berjalan,
routing Pratama, dan kebijakan Hapus Draft. Semua data fiktif.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse

from apps.faskes import checks, klasifikasi
from apps.faskes.models import NAMA_WILAYAH_DEMO, Faskes, JenisFaskes, LogKlasifikasiFaskes, ScopeRumahSakit, Wilayah
from apps.kredensial import services as kredensial_services
from apps.kredensial.models import Kredensial

from .test_klasifikasi import BuatKredensialBase, petugas

SEMUA_MATI = override_settings(
    KLASIFIKASI_FASKES_AKTIF=False, KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=False, FORMULIR_PRATAMA_AKTIF=False
)
# Pengelolaan hidup + login wajib, routing dan Pratama MATI: klasifikasi bertahap tanpa memutus alur lama.
PENGELOLAAN_SAJA = override_settings(
    KLASIFIKASI_FASKES_AKTIF=False, KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=True, FORMULIR_PRATAMA_AKTIF=False, AUTH_WAJIB=True
)
ROUTING_SAJA = override_settings(KLASIFIKASI_FASKES_AKTIF=True, KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=False, AUTH_WAJIB=True)


class PengelolaanBase(BuatKredensialBase):
    def get_daftar(self, **query):
        return self.client.get(reverse("faskes:daftar_klasifikasi"), query)

    def tetapkan(self, faskes, jenis, **ubah):
        """POST lewat halaman klasifikasi (jalur HTTP sungguhan), asal halaman pengelolaan."""
        data = self.data(jenis, faskes=faskes, asal=klasifikasi.ASAL_PENGELOLAAN, **ubah)
        return self.client.post(f"{self.url(faskes)}?asal={klasifikasi.ASAL_PENGELOLAAN}", data)


# ---------------------------------------------------------------------------------------------------------------
# Matriks saklar
# ---------------------------------------------------------------------------------------------------------------


class SaklarDefaultTests(PengelolaanBase):
    def test_default_ketiga_saklar_mati(self):
        from django.conf import settings

        # Nilai efektif di bawah test runner = default settings (tidak bergantung .env).
        self.assertFalse(settings.KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF)
        self.assertFalse(settings.KLASIFIKASI_FASKES_AKTIF)
        self.assertFalse(settings.FORMULIR_PRATAMA_AKTIF)

    @SEMUA_MATI
    def test_off_off_off_pengelolaan_404_alur_lama_utuh(self):
        for auth in (False, True):
            with self.subTest(auth_wajib=auth), override_settings(AUTH_WAJIB=auth):
                self.client.force_login(petugas(f"p-{auth}"))
                self.assertEqual(self.get_daftar().status_code, 404)
                self.assertEqual(self.client.get(self.url()).status_code, 404)
                self.assertEqual(self.tetapkan(self.faskes, JenisFaskes.RUMAH_SAKIT).status_code, 404)
                self.assertNotContains(self.client.get(reverse("kredensial:dashboard")), "Klasifikasi Faskes")
                self.client.logout()
        # Alur lama: faskes belum diverifikasi tetap dapat dibuatkan kredensial RS; respons API bentuk lama.
        self.assertEqual({tuple(sorted(r)) for r in self.api()}, {("id", "kode", "label", "nama")})
        self.assertEqual(self.kirim(self.faskes).status_code, 302)
        self.assertEqual(Kredensial.objects.get().jenis_formulir, "RS")
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())

    @override_settings(KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=True, AUTH_WAJIB=False)
    def test_pengelolaan_hidup_tanpa_login_wajib_gagal_tertutup_dan_system_check_memperingatkan(self):
        self.assertFalse(klasifikasi.pengelolaan_aktif())
        user = petugas()
        self.client.force_login(user)
        self.assertEqual(self.get_daftar().status_code, 404)
        self.assertEqual(self.tetapkan(self.faskes, JenisFaskes.KLINIK).status_code, 404)
        with self.assertRaises(klasifikasi.KlasifikasiDitolak):
            self.klasifikasikan(user, JenisFaskes.KLINIK)
        self.assertEqual(self.segar().jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)
        self.assertEqual([w.id for w in checks.cek_pengelolaan_klasifikasi(None)], ["faskes.W001"])

    def test_system_check_diam_bila_konfigurasi_konsisten(self):
        for pengelolaan, auth in ((False, False), (False, True), (True, True)):
            with self.subTest(pengelolaan=pengelolaan, auth=auth), override_settings(
                KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=pengelolaan, AUTH_WAJIB=auth
            ):
                self.assertEqual(checks.cek_pengelolaan_klasifikasi(None), [])

    @ROUTING_SAJA
    def test_routing_hidup_tidak_membuka_pengelolaan(self):
        self.client.force_login(petugas())
        self.assertEqual(self.get_daftar().status_code, 404)
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        self.assertTrue(all("url_klasifikasi" not in r for r in self.api()))
        with self.assertRaises(klasifikasi.KlasifikasiDitolak):
            self.klasifikasikan(petugas("lain"), JenisFaskes.KLINIK)
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())


# ---------------------------------------------------------------------------------------------------------------
# Akses pengelolaan: anonim, tanpa izin, superuser, bypass endpoint
# ---------------------------------------------------------------------------------------------------------------


@PENGELOLAAN_SAJA
class AksesPengelolaanTests(PengelolaanBase):
    def test_anonim_dialihkan_ke_login_untuk_semua_endpoint_tanpa_perubahan(self):
        for response in (self.get_daftar(), self.client.get(self.url()), self.tetapkan(self.faskes, JenisFaskes.KLINIK),
                         self.client.post(reverse("faskes:daftar_klasifikasi"), {})):
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("accounts:masuk"), response["Location"])
        self.assertEqual(self.segar().jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)

    def test_anonim_tanpa_middleware_tetap_ditolak_view(self):
        """Lapisan kedua: bila middleware login tidak terpasang, view sendiri menolak (403), bukan membuka."""
        from django.conf import settings

        middleware = [m for m in settings.MIDDLEWARE if not m.endswith("LoginDiperlukanMiddleware")]
        with self.settings(MIDDLEWARE=middleware):
            self.assertEqual(self.get_daftar().status_code, 403)
            self.assertEqual(self.tetapkan(self.faskes, JenisFaskes.KLINIK).status_code, 403)
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())

    def test_tanpa_izin_staff_dan_superuser_tanpa_izin_eksplisit_403(self):
        User = get_user_model()
        for user in (
            User.objects.create_user("biasa", password="x"),
            User.objects.create_user("staff", password="x", is_staff=True),
            User.objects.create_superuser("root", password="x"),
        ):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.get_daftar().status_code, 403)
                self.assertEqual(self.client.get(self.url()).status_code, 403)
                self.assertEqual(self.tetapkan(self.faskes, JenisFaskes.RUMAH_SAKIT).status_code, 403)
                self.assertNotContains(self.client.get(reverse("kredensial:dashboard")), "Klasifikasi Faskes")
        self.assertEqual(self.segar().jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())

    def test_petugas_berizin_melihat_daftar_dan_tautan_navigasi(self):
        self.client.force_login(petugas())
        response = self.get_daftar(jenis="SEMUA")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Klasifikasi Faskes")
        kode = {f.kode_faskes for f in response.context["halaman"].object_list}
        self.assertEqual(kode, {"UJI-001", "UJI-RS", "UJI-NON"})  # faskes legacy (tanpa kantor) tidak tampil
        self.assertContains(response, f'{self.url()}?asal={klasifikasi.ASAL_PENGELOLAAN}')

    def test_filter_kanwil_tanpa_wilayah_demo(self):
        demo = Wilayah.objects.create(nama=NAMA_WILAYAH_DEMO)
        self.client.force_login(petugas())
        response = self.get_daftar()
        self.assertNotIn(demo, list(response.context["daftar_wilayah"]))
        self.assertIn(self.wilayah, list(response.context["daftar_wilayah"]))
        self.assertNotContains(response, NAMA_WILAYAH_DEMO)
        self.assertTrue(Wilayah.objects.filter(pk=demo.pk).exists())

    def test_daftar_hanya_get(self):
        self.client.force_login(petugas())
        self.assertEqual(self.client.post(reverse("faskes:daftar_klasifikasi"), {}).status_code, 405)

    def test_asal_audit_hanya_dari_daftar_tetap(self):
        self.client.force_login(petugas())
        response = self.client.post(self.url(), self.data(JenisFaskes.KLINIK, asal="dipalsukan"))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.segar().jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)

    def test_izin_dicabut_atau_akun_nonaktif_langsung_ditolak(self):
        user = petugas()
        self.client.force_login(user)
        self.assertEqual(self.get_daftar().status_code, 200)
        user.user_permissions.clear()
        self.assertEqual(self.get_daftar().status_code, 403)
        self.assertEqual(self.tetapkan(self.faskes, JenisFaskes.KLINIK).status_code, 403)
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())


# ---------------------------------------------------------------------------------------------------------------
# Pengelolaan hidup, routing mati: klasifikasi bertahap, alur lama tidak terputus
# ---------------------------------------------------------------------------------------------------------------


@PENGELOLAAN_SAJA
class PengelolaanTanpaRoutingTests(PengelolaanBase):
    def setUp(self):
        self.user = petugas()
        self.client.force_login(self.user)

    def test_klasifikasi_tercatat_dengan_asal_pengelolaan(self):
        response = self.tetapkan(self.faskes, JenisFaskes.PUSKESMAS)
        self.assertRedirects(response, f"{self.url()}?asal={klasifikasi.ASAL_PENGELOLAAN}")
        log = LogKlasifikasiFaskes.objects.get()
        self.assertEqual((log.aktor, log.asal, log.jenis_sesudah), (self.user, klasifikasi.ASAL_PENGELOLAAN, JenisFaskes.PUSKESMAS))
        self.assertEqual((log.alasan, log.dasar_verifikasi), ("Izin operasional klinik fiktif diperiksa.", "IO-FIKTIF-001"))
        self.assertContains(self.client.get(f"{self.url()}?asal={klasifikasi.ASAL_PENGELOLAAN}"), "Kembali ke Klasifikasi Faskes")

    def test_faskes_belum_diverifikasi_tetap_bisa_kredensial_rs_lewat_alur_lama(self):
        response = self.kirim(self.faskes)
        kredensial = Kredensial.objects.get()
        self.assertRedirects(response, reverse("kredensial:identitas", args=[kredensial.pk]))
        self.assertEqual(kredensial.jenis_formulir, "RS")
        # Respons API tetap bentuk lama (routing mati), walau pengguna petugas berizin.
        self.assertEqual({tuple(sorted(r)) for r in self.api()}, {("id", "kode", "label", "nama")})

    def test_rumah_sakit_terklasifikasi_tetap_rs_dan_klinik_langsung_keluar_dari_alur_rs(self):
        self.tetapkan(self.faskes, JenisFaskes.RUMAH_SAKIT)
        self.tetapkan(self.rs, JenisFaskes.KLINIK)
        self.assertEqual(self.segar(self.rs).scope_rumah_sakit, ScopeRumahSakit.NON_RUMAH_SAKIT)
        self.assertEqual({r["kode"] for r in self.api()}, {"UJI-001"})  # klinik tidak lagi ditawarkan untuk form RS
        self.assertEqual(self.kirim(self.faskes).status_code, 302)
        response = self.kirim(self.rs)
        self.assertEqual(response.status_code, 200)
        self.assertIn("faskes", response.context["form"].errors)
        self.assertEqual(list(Kredensial.objects.values_list("faskes__kode_faskes", "jenis_formulir")), [("UJI-001", "RS")])

    def test_kredensial_rs_existing_tetap_terbuka_setelah_klasifikasi(self):
        kredensial = kredensial_services.buat_kredensial(faskes=self.faskes, periode=2025)
        sebelum = Kredensial.objects.filter(pk=kredensial.pk).values().get()
        self.tetapkan(self.faskes, JenisFaskes.KLINIK)
        for nama in ("kredensial:detail", "kredensial:identitas", "kredensial:legalitas", "kredensial:review"):
            self.assertEqual(self.client.get(reverse(nama, args=[kredensial.pk])).status_code, 200, nama)
        self.assertEqual(Kredensial.objects.filter(pk=kredensial.pk).values().get(), sebelum)

    def test_daftar_filter_kanwil_kantor_jenis_dan_pencarian_tanpa_menebak(self):
        self.tetapkan(self.rs, JenisFaskes.RUMAH_SAKIT)
        bawaan = {f.kode_faskes for f in self.get_daftar().context["halaman"].object_list}
        self.assertEqual(bawaan, {"UJI-001", "UJI-NON"})  # default: hanya Belum diverifikasi
        rs = self.get_daftar(jenis=JenisFaskes.RUMAH_SAKIT, wilayah=self.wilayah.pk, kantor=self.kantor.pk)
        self.assertEqual([f.kode_faskes for f in rs.context["halaman"].object_list], ["UJI-RS"])
        self.assertEqual(self.get_daftar(wilayah=999999).context["halaman"].paginator.count, 0)
        # Pencarian nama hanya menemukan baris; jenis tidak berubah dan tidak ada saran jenis.
        cari = self.get_daftar(q="non rs")
        self.assertEqual([f.kode_faskes for f in cari.context["halaman"].object_list], ["UJI-NON"])
        self.assertEqual(self.get_daftar(q="UJI-001").context["halaman"].paginator.count, 1)
        self.assertEqual(self.get_daftar(jenis="TEBAKAN").context["filter"]["jenis"], JenisFaskes.BELUM_DIVERIFIKASI)
        self.assertEqual(self.segar(self.bukan_rs).jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)
        self.assertEqual(LogKlasifikasiFaskes.objects.count(), 1)

    def test_nama_faskes_tidak_pernah_menentukan_jenis(self):
        nama_menyesatkan = Faskes.objects.create(
            wilayah=self.wilayah, kantor=self.kantor, kode_faskes="UJI-NAMA", nama_faskes="KLINIK PRATAMA RS PUSKESMAS"
        )
        self.get_daftar(q="KLINIK")
        response = self.client.get(self.url(nama_menyesatkan))
        self.assertIsNone(response.context["form"]["jenis"].value())  # tidak ada pilihan terisi otomatis
        self.assertEqual(self.segar(nama_menyesatkan).jenis_faskes, JenisFaskes.BELUM_DIVERIFIKASI)
        self.assertEqual(self.segar(nama_menyesatkan).scope_rumah_sakit, ScopeRumahSakit.BELUM_DIVERIFIKASI)

    def test_jalur_service_tetap_memeriksa_izin(self):
        tanpa_izin = get_user_model().objects.create_user("biasa", password="x")
        with self.assertRaises(klasifikasi.KlasifikasiDitolak):
            self.klasifikasikan(tanpa_izin, JenisFaskes.KLINIK)
        self.assertFalse(LogKlasifikasiFaskes.objects.exists())


# ---------------------------------------------------------------------------------------------------------------
# Routing hidup dengan faskes terverifikasi: RS ke RS, Klinik/Puskesmas ke Pratama hanya bila syarat terpenuhi
# ---------------------------------------------------------------------------------------------------------------


class RoutingTerverifikasiTests(PengelolaanBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.klinik = Faskes.objects.create(wilayah=cls.wilayah, kantor=cls.kantor, kode_faskes="UJI-KLN", nama_faskes="FASKES A")
        cls.puskesmas = Faskes.objects.create(wilayah=cls.wilayah, kantor=cls.kantor, kode_faskes="UJI-PKM", nama_faskes="FASKES B")

    def setUp(self):
        self.user = petugas()
        self.client.force_login(self.user)
        with PENGELOLAAN_SAJA:
            for faskes, jenis in ((self.rs, JenisFaskes.RUMAH_SAKIT), (self.klinik, JenisFaskes.KLINIK),
                                  (self.puskesmas, JenisFaskes.PUSKESMAS)):
                self.assertEqual(self.tetapkan(faskes, jenis).status_code, 302)

    def routing(self, pratama):
        return override_settings(
            KLASIFIKASI_FASKES_AKTIF=True, FORMULIR_PRATAMA_AKTIF=pratama, KLASIFIKASI_FASKES_PENGELOLAAN_AKTIF=False,
            AUTH_WAJIB=True,
        )

    def test_rs_terverifikasi_membuka_formulir_rs(self):
        with self.routing(pratama=True):
            response = self.kirim(self.rs)
        kredensial = Kredensial.objects.get()
        self.assertRedirects(response, reverse("kredensial:identitas", args=[kredensial.pk]))
        self.assertEqual((kredensial.jenis_formulir, kredensial.jenis_faskes_snapshot), ("RS", JenisFaskes.RUMAH_SAKIT))

    def test_klinik_puskesmas_ditolak_saat_pratama_mati_atau_routing_mati(self):
        for routing_aktif, pratama in ((False, True), (True, False), (False, False)):
            with self.subTest(routing=routing_aktif, pratama=pratama), override_settings(
                KLASIFIKASI_FASKES_AKTIF=routing_aktif, FORMULIR_PRATAMA_AKTIF=pratama, AUTH_WAJIB=True
            ):
                for faskes in (self.klinik, self.puskesmas):
                    response = self.kirim(faskes)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn("faskes", response.context["form"].errors)
        self.assertFalse(Kredensial.objects.exists())

    def test_klinik_dan_puskesmas_membuka_satu_formulir_pratama_dengan_jenis_terkunci(self):
        with self.routing(pratama=True):
            for faskes, label in ((self.klinik, "Klinik"), (self.puskesmas, "Pusat kesehatan masyarakat")):
                with self.subTest(faskes=faskes.kode_faskes):
                    response = self.kirim(faskes)
                    kredensial = Kredensial.objects.get(faskes=faskes)
                    self.assertRedirects(response, reverse("pratama:formulir", args=[kredensial.pk]))
                    self.assertEqual(kredensial.jenis_formulir, "PRATAMA")
                    self.assertEqual(kredensial.jenis_faskes_snapshot, self.segar(faskes).jenis_faskes)
                    form = self.client.get(reverse("pratama:formulir", args=[kredensial.pk])).context["form"]
                    self.assertTrue(form.fields["jenis"].disabled)
                    self.assertEqual(dict(form.fields["jenis"].choices)[form["jenis"].value()], label)
                    # Endpoint RS menolak record Pratama.
                    self.assertEqual(self.client.get(reverse("kredensial:identitas", args=[kredensial.pk])).status_code, 404)

    def test_belum_diverifikasi_ditolak_walau_scope_lama_rumah_sakit(self):
        with self.routing(pratama=True):
            for faskes in (self.faskes, self.bukan_rs):
                self.assertEqual(self.kirim(faskes).status_code, 200)
        self.assertFalse(Kredensial.objects.exists())


# ---------------------------------------------------------------------------------------------------------------
# Hapus Draft: mode login (AUTH_WAJIB=True) memakai izin, bukan PIN; izin klasifikasi tidak memberi hak hapus
# ---------------------------------------------------------------------------------------------------------------


@override_settings(AUTH_WAJIB=True, HAPUS_KREDENSIAL_AKTIF=True, HAPUS_DRAFT_SECRET="")
class HapusDraftModeLoginTests(PengelolaanBase):
    def setUp(self):
        self.kredensial = kredensial_services.buat_kredensial(faskes=self.faskes, periode=2026)
        self.url_hapus = reverse("kredensial:hapus", args=[self.kredensial.pk])

    def test_mode_login_tidak_memakai_pin(self):
        self.assertFalse(kredensial_services.mode_pin())
        self.assertTrue(kredensial_services.hapus_aktif())  # tidak bergantung pada HAPUS_DRAFT_SECRET

    def test_petugas_klasifikasi_tanpa_izin_hapus_ditolak(self):
        self.client.force_login(petugas())
        self.assertEqual(self.client.get(self.url_hapus).status_code, 403)
        self.assertEqual(self.client.post(self.url_hapus, {"pin": "0012345678"}).status_code, 403)
        self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())

    def test_izin_hapus_eksplisit_menghapus_draft_rs_tanpa_pin(self):
        user = get_user_model().objects.create_user("penghapus", password="x")
        user.user_permissions.add(Permission.objects.get(content_type__app_label="kredensial", codename="delete_kredensial"))
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.url_hapus).status_code, 200)
        self.assertRedirects(self.client.post(self.url_hapus), reverse("kredensial:dashboard"))
        self.assertFalse(Kredensial.objects.filter(pk=self.kredensial.pk).exists())

    def test_anonim_dialihkan_ke_login(self):
        response = self.client.post(self.url_hapus)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:masuk"), response["Location"])
        self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())

    def test_kredensial_pratama_tidak_dapat_dihapus(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(jenis_formulir="PRATAMA", jenis_faskes_snapshot="KLINIK")
        self.kredensial.refresh_from_db()
        self.assertIn("Pratama", kredensial_services.alasan_tidak_bisa_dihapus(self.kredensial))
        with self.assertRaises(kredensial_services.KredensialTidakBisaDihapus):
            kredensial_services.hapus_kredensial(self.kredensial.pk)
        self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())
