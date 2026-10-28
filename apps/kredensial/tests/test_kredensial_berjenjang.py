"""Buat Kredensial Baru: Wilayah -> Kantor Cabang -> Faskes -> Kode. Validasi SERVER (JavaScript tidak dipercaya)."""

from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.faskes.models import NAMA_WILAYAH_DEMO, Faskes, KantorCabang, ScopeRumahSakit, Wilayah
from apps.kredensial.models import Kredensial, StatusKredensial


class BerjenjangBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.dki = Wilayah.objects.create(nama="DKI JAKARTA")
        cls.jabar = Wilayah.objects.create(nama="JAWA BARAT")
        cls.pusat = KantorCabang.objects.create(wilayah=cls.dki, nama="JAKARTA PUSAT")
        cls.barat = KantorCabang.objects.create(wilayah=cls.dki, nama="JAKARTA BARAT")
        cls.bandung = KantorCabang.objects.create(wilayah=cls.jabar, nama="BANDUNG")
        cls.alfa = Faskes.objects.create(wilayah=cls.dki, kantor=cls.pusat, kode_faskes="FJ09190104693", nama_faskes="RS Alfa")
        cls.beta = Faskes.objects.create(wilayah=cls.dki, kantor=cls.barat, kode_faskes="K002", nama_faskes="RS Beta")
        cls.delta = Faskes.objects.create(wilayah=cls.jabar, kantor=cls.bandung, kode_faskes="8011", nama_faskes="KLINIK DELTA")
        cls.lama = Faskes.objects.create(wilayah=cls.dki, kode_faskes="LAMA-1", nama_faskes="RS Lama Tanpa Kantor")
        cls.url = reverse("kredensial:baru")

    def kirim(self, **ubah):
        data = {"wilayah": self.dki.pk, "kantor": self.pusat.pk, "faskes": self.alfa.pk, "kode_faskes": "FJ09190104693", "periode": 2026}
        data.update(ubah)
        return self.client.post(self.url, {k: v for k, v in data.items() if v is not None})

    def assertDitolak(self, response, field):
        self.assertEqual(response.status_code, 200)
        self.assertIn(field, response.context["form"].errors)
        self.assertFalse(Kredensial.objects.exists())


class AlurBerjenjangValidTests(BerjenjangBase):
    def test_rantai_valid_membuat_kredensial_dengan_kode_dari_master(self):
        response = self.kirim()
        kredensial = Kredensial.objects.get()
        self.assertRedirects(response, reverse("kredensial:identitas", args=[kredensial.pk]))
        self.assertEqual((kredensial.faskes, kredensial.kode_faskes_snapshot), (self.alfa, "FJ09190104693"))
        self.assertEqual(kredensial.status, StatusKredensial.DRAFT)

    def test_kode_boleh_tidak_dikirim_kode_tetap_dari_master(self):
        self.kirim(kode_faskes=None)
        self.assertEqual(Kredensial.objects.get().kode_faskes_snapshot, "FJ09190104693")

    def test_wilayah_lain_kantor_dan_faskes_sesuai_valid(self):
        self.kirim(wilayah=self.jabar.pk, kantor=self.bandung.pk, faskes=self.delta.pk, kode_faskes="8011")
        self.assertEqual(Kredensial.objects.get().faskes, self.delta)


class ValidasiServerTests(BerjenjangBase):
    def test_kantor_milik_wilayah_lain_ditolak(self):
        self.assertDitolak(self.kirim(kantor=self.bandung.pk), "kantor")

    def test_faskes_milik_kantor_lain_ditolak(self):
        self.assertDitolak(self.kirim(faskes=self.beta.pk, kode_faskes="K002"), "faskes")  # beta di JAKARTA BARAT, kantor = PUSAT

    def test_faskes_milik_wilayah_lain_ditolak_walau_kantor_dan_wilayah_sah(self):
        self.assertDitolak(self.kirim(faskes=self.delta.pk, kode_faskes="8011"), "faskes")

    def test_kode_tidak_sesuai_faskes_ditolak(self):
        self.assertDitolak(self.kirim(kode_faskes="8011"), "kode_faskes")
        self.assertDitolak(self.kirim(kode_faskes="PALSU"), "kode_faskes")

    def test_wilayah_tidak_valid_ditolak(self):
        self.assertDitolak(self.kirim(wilayah=999999), "wilayah")
        self.assertDitolak(self.kirim(wilayah="abc"), "wilayah")

    def test_kantor_tidak_ada_atau_bukan_angka_ditolak(self):
        self.assertDitolak(self.kirim(kantor=999999), "kantor")
        self.assertDitolak(self.kirim(kantor="1; DROP TABLE"), "kantor")
        self.assertDitolak(self.kirim(kantor=None), "kantor")

    def test_faskes_tidak_ada_atau_hilang_ditolak(self):
        self.assertDitolak(self.kirim(faskes=999999), "faskes")
        self.assertDitolak(self.kirim(faskes=None), "faskes")

    def test_faskes_lama_tanpa_kantor_tidak_bisa_dipilih(self):
        self.assertDitolak(self.kirim(faskes=self.lama.pk, kode_faskes="LAMA-1"), "faskes")

    def test_faskes_bukan_rumah_sakit_ditolak(self):
        Faskes.objects.filter(pk=self.alfa.pk).update(scope_rumah_sakit=ScopeRumahSakit.NON_RUMAH_SAKIT)
        self.assertDitolak(self.kirim(), "faskes")

    def test_tanpa_wilayah_kantor_dan_faskes_tidak_tersedia(self):
        response = self.kirim(wilayah=None, kantor=self.pusat.pk)
        self.assertEqual(response.status_code, 200)
        self.assertIn("wilayah", response.context["form"].errors)
        self.assertFalse(Kredensial.objects.exists())

    def test_form_tidak_memberi_kombinasi_lintas_tingkat_pada_pilihan(self):
        form = self.client.post(self.url, {"wilayah": self.dki.pk, "kantor": self.pusat.pk, "periode": 1990}).context["form"]
        self.assertEqual(list(form.fields["kantor"].queryset), [self.barat, self.pusat])  # hanya kantor DKI
        self.assertEqual(list(form.fields["faskes"].queryset), [self.alfa])  # hanya faskes kantor PUSAT

    def test_csrf_tetap_aktif(self):
        klien = Client(enforce_csrf_checks=True)
        self.assertEqual(klien.post(self.url, {"wilayah": self.dki.pk}).status_code, 403)


class TampilanBerjenjangTests(BerjenjangBase):
    def test_awal_kantor_dan_faskes_kosong_kode_kosong(self):
        html = self.client.get(self.url).content.decode()
        self.assertNotIn('data-kode="', html)  # belum ada faskes sebelum kantor cabang dipilih
        self.assertIn("-- Pilih kantor cabang --", html)
        self.assertIn('id="kode-faskes"', html)
        self.assertIn('data-kantor-url="/faskes/api/kantor/"', html)
        self.assertIn('data-faskes-url="/faskes/api/faskes/"', html)

    def test_render_ulang_setelah_galat_mempertahankan_pilihan_berjenjang(self):
        response = self.kirim(periode=1990)
        html = response.content.decode()
        self.assertEqual(response.status_code, 200)
        self.assertIn(f'<option value="{self.pusat.pk}" selected>JAKARTA PUSAT</option>', html)
        self.assertIn(f'value="{self.alfa.pk}"', html)
        self.assertIn('data-kode="FJ09190104693"', html)
        self.assertNotIn("RS Beta", html)  # faskes kantor lain tidak ditawarkan
        self.assertNotIn("KLINIK DELTA", html)

    def test_catatan_cakupan_hanya_menghitung_master_aktif_bukan_legacy(self):
        # Fixture: 3 faskes master aktif + 1 legacy tanpa kantor (tidak dapat dipilih, jadi tidak dihitung).
        response = self.client.get(self.url)
        self.assertEqual(response.context["jumlah_belum_diverifikasi"], 3)
        self.assertFalse(response.context["master_faskes_kosong"])

    def test_hanya_legacy_dianggap_master_kosong(self):
        Faskes.objects.filter(kantor__isnull=False).delete()
        response = self.client.get(self.url)
        self.assertTrue(response.context["master_faskes_kosong"])

    def test_skrip_berjenjang_dimuat(self):
        self.assertContains(self.client.get(self.url), "js/kredensial_baru.js")


class RegresiKredensialLamaTests(BerjenjangBase):
    """Alur kredensial yang sudah ada tidak terpengaruh oleh hirarki baru."""

    def test_kredensial_lama_tetap_dapat_dibuka_dengan_data_faskes_dari_snapshot(self):
        from django.contrib.auth import get_user_model

        admin = get_user_model().objects.create_user("admin", password="x", is_staff=True)
        kredensial = Kredensial.objects.create(faskes=self.lama, periode=2025, dibuat_oleh=admin)
        for nama in ("kredensial:detail", "kredensial:identitas", "kredensial:review"):
            with self.subTest(nama=nama):
                self.assertEqual(self.client.get(reverse(nama, args=[kredensial.pk])).status_code, 200)
        self.assertEqual((kredensial.kode_faskes_snapshot, kredensial.nama_faskes_snapshot), ("LAMA-1", "RS Lama Tanpa Kantor"))

    def test_faskes_dan_periode_yang_sudah_ada_tetap_ditolak(self):
        self.kirim()
        response = self.kirim()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "sudah ada (versi 1)")
        self.assertEqual(Kredensial.objects.count(), 1)


class WilayahDemoTests(BerjenjangBase):
    """Wilayah demo fiktif (seed_demo) tidak ditawarkan pada pilihan Wilayah / Kanwil; datanya tetap utuh dan dapat dibuka."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.demo = Wilayah.objects.create(nama=NAMA_WILAYAH_DEMO)
        cls.kantor_demo = KantorCabang.objects.create(wilayah=cls.demo, nama="DEMO (Kantor Fiktif)")
        cls.faskes_demo = Faskes.objects.create(
            wilayah=cls.demo, kantor=cls.kantor_demo, kode_faskes="DEMO-001", nama_faskes="RS Demo Alfa (Fiktif)"
        )

    def test_demo_tidak_tampil_di_pilihan_wilayah(self):
        response = self.client.get(self.url)
        pilihan = list(response.context["form"].fields["wilayah"].queryset)
        self.assertEqual(pilihan, [self.dki, self.jabar])
        self.assertNotContains(response, "DEMO (Data Fiktif)")
        self.assertContains(response, f'<option value="{self.dki.pk}">DKI JAKARTA</option>', html=True)

    def test_wilayah_demo_dikirim_manual_ditolak_tanpa_mengubah_data(self):
        response = self.kirim(wilayah=self.demo.pk, kantor=self.kantor_demo.pk, faskes=self.faskes_demo.pk, kode_faskes="DEMO-001")
        self.assertDitolak(response, "wilayah")
        self.assertTrue(Faskes.objects.filter(pk=self.faskes_demo.pk, wilayah=self.demo, kantor=self.kantor_demo).exists())
        self.assertEqual(Wilayah.objects.count(), 3)

    def test_kredensial_demo_lama_tetap_dapat_dibuka(self):
        from django.contrib.auth import get_user_model

        admin = get_user_model().objects.create_user("admin", password="x", is_staff=True)
        kredensial = Kredensial.objects.create(faskes=self.faskes_demo, periode=2025, dibuat_oleh=admin)
        self.assertContains(self.client.get(reverse("kredensial:detail", args=[kredensial.pk])), "RS Demo Alfa (Fiktif)")
        self.assertContains(self.client.get(reverse("kredensial:dashboard")), "RS Demo Alfa (Fiktif)")

    def test_statistik_dashboard_tanpa_wilayah_dan_faskes_demo(self):
        # Seperti Production: faskes demo tanpa Kantor Cabang juga tidak dihitung.
        Faskes.objects.create(wilayah=self.demo, kode_faskes="DEMO-002", nama_faskes="RS Demo Beta (Fiktif)")
        response = self.client.get(reverse("kredensial:dashboard"))
        self.assertEqual(response.context["jumlah_wilayah"], 2)
        self.assertEqual(response.context["jumlah_faskes"], 4)  # alfa, beta, delta, faskes lama DKI; tanpa 2 faskes demo
        self.assertEqual((Wilayah.objects.count(), Faskes.objects.count()), (3, 6))  # data demo tetap tersimpan

    @override_settings(AUTH_WAJIB=False, KREDENSIAL_PER_BROWSER_AKTIF=True)
    def test_statistik_kredensial_tetap_milik_browser(self):
        Kredensial.objects.create(faskes=self.faskes_demo, periode=2025)
        Kredensial.objects.create(faskes=self.alfa, periode=2025)
        response = self.client.get(reverse("kredensial:dashboard"))
        self.assertEqual(
            [response.context[k] for k in ("jumlah_wilayah", "jumlah_faskes", "jumlah_kredensial")], [2, 4, 0]
        )
        self.assertNotContains(response, "RS Demo Alfa (Fiktif)")

    def test_satu_satunya_wilayah_selain_demo_dipilih_otomatis(self):
        Faskes.objects.exclude(wilayah=self.dki).exclude(wilayah=self.demo).delete()
        KantorCabang.objects.filter(wilayah=self.jabar).delete()
        self.jabar.delete()
        response = self.client.get(self.url)
        self.assertEqual(response.context["form"]["wilayah"].value(), self.dki.pk)
