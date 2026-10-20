"""Hapus draft dengan PIN 10 digit pada mode tanpa login (AUTH_WAJIB=False).

PIN di test ini DUMMY khusus test (bukan PIN Production) dan sengaja diawali angka nol. Rate limiting disimpan di
database (`PercobaanPinHapus`). Race nyata PostgreSQL ada di test_hapus_konkurensi. Semua data fiktif.
"""

from datetime import timedelta
from unittest import mock, skipUnless

from django.db import ProgrammingError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.export_pdf.models import ExportPDF
from apps.export_pdf.tests.base import TEMPLATE_ADA, ExportTestBase
from apps.kredensial import pin, services
from apps.kredensial.models import Kredensial, PercobaanPinHapus, StatusKredensial
from apps.sdm.models import AspekSDM
from apps.sdm.tests.base import SDMTestMixin

from .test_hapus_draft import penghapus

PIN_UJI = "0012345678"  # dummy, diawali nol
MODE_PIN = override_settings(HAPUS_KREDENSIAL_AKTIF=True, AUTH_WAJIB=False, HAPUS_DRAFT_SECRET=PIN_UJI)


def pesan(response):
    return [str(m) for m in response.context["messages"]]


class PinBase(SDMTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.url = reverse("kredensial:hapus", args=[self.kredensial.pk])

    def post_pin(self, nilai, client=None, ip="198.51.100.7", **kwargs):
        return (client or self.client).post(self.url, {"pin": nilai}, HTTP_X_REAL_IP=ip, **kwargs)

    def assert_utuh(self):
        self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())
        self.assertTrue(AspekSDM.objects.filter(kredensial=self.kredensial).exists())


@MODE_PIN
class PinAlurTests(PinBase):
    def test_tombol_dan_halaman_konfirmasi_dengan_input_pin(self):
        isi = self.client.get("/").content.decode()
        self.assertIn(f'href="{self.url}"', isi)
        self.assertIn(">Hapus Draft</a>", isi)
        response = self.client.get(self.url)
        for teks in ("RS Alfa", "K001", "2026", "Draft", 'type="password"', 'inputmode="numeric"', 'name="pin"',
                     "Hapus Draft</button>", ">Batal</a>"):
            self.assertContains(response, teks)
        self.assertNotContains(response, PIN_UJI)
        self.assert_utuh()

    def test_pin_benar_menghapus_dan_kembali_ke_dashboard(self):
        with self.assertLogs("apps.kredensial", level="INFO") as log:
            response = self.post_pin(PIN_UJI, follow=True)
        self.assertEqual(response.redirect_chain, [(reverse("kredensial:dashboard"), 302)])
        self.assertTrue(any("berhasil dihapus" in m for m in pesan(response)))
        self.assertFalse(Kredensial.objects.filter(pk=self.kredensial.pk).exists())
        teks_log = "\n".join(log.output)
        self.assertIn("dihapus permanen", teks_log)
        self.assertIn("PIN (klien ", teks_log)  # jejak audit tanpa PIN maupun IP mentah
        self.assertNotIn(PIN_UJI, teks_log)
        self.assertNotIn("198.51.100.7", teks_log)
        self.assertEqual(PercobaanPinHapus.objects.count(), 0)  # percobaan yang berhasil tidak menghabiskan kuota

    def test_pin_salah_ditolak_data_utuh(self):
        with self.assertLogs("apps.kredensial.pin", level="WARNING") as log:
            response = self.post_pin("0012345679")
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, pin.PESAN_SALAH, status_code=403)
        self.assertNotContains(response, PIN_UJI, status_code=403)
        self.assertNotIn(PIN_UJI, "\n".join(log.output))
        self.assertNotIn("0012345679", "\n".join(log.output))
        self.assert_utuh()

    def test_format_pin_tidak_valid_ditolak(self):
        nilai_salah = ("", "001234567", "00123456789", "00123456a8", "0012 45678", " 0012345678", "0012345678 ",
                       "١٢٣٤٥٦٧٨٩٠", "001234567８", "-012345678", "+012345678", "12345678.0")
        for i, nilai in enumerate(nilai_salah):  # alamat berbeda: yang diuji format, bukan batas per klien
            with self.subTest(nilai=nilai):
                response = self.post_pin(nilai, ip=f"203.0.113.{i}")
                self.assertEqual(response.status_code, 400)
                self.assertContains(response, pin.PESAN_FORMAT, status_code=400)
                self.assert_utuh()
        response = self.client.post(self.url, HTTP_X_REAL_IP="203.0.113.99")  # field pin tidak dikirim
        self.assertEqual(response.status_code, 400)
        self.assert_utuh()

    def test_angka_nol_di_depan_berarti(self):
        self.assertEqual(self.post_pin("12345678").status_code, 400)  # tanpa nol: bukan 10 digit
        self.assertEqual(self.post_pin("1012345678", ip="198.51.100.8").status_code, 403)
        self.assert_utuh()
        self.assertEqual(self.post_pin(PIN_UJI, ip="198.51.100.9").status_code, 302)
        self.assertFalse(Kredensial.objects.filter(pk=self.kredensial.pk).exists())

    def test_perbandingan_waktu_konstan(self):
        with mock.patch("apps.kredensial.pin.hmac.compare_digest", return_value=False) as banding:
            self.assertEqual(self.post_pin(PIN_UJI).status_code, 403)
        banding.assert_called_once_with(PIN_UJI.encode("ascii"), PIN_UJI.encode("ascii"))
        self.assert_utuh()

    def test_get_tidak_pernah_menghapus(self):
        for url in (self.url, f"{self.url}?pin={PIN_UJI}"):
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assert_utuh()
        self.assertEqual(PercobaanPinHapus.objects.count(), 0)

    def test_pin_benar_tetap_wajib_csrf(self):
        klien = Client(enforce_csrf_checks=True)
        self.assertEqual(self.post_pin(PIN_UJI, client=klien).status_code, 403)
        self.assert_utuh()

    def test_pin_tidak_tersimpan_di_session_atau_cookie(self):
        self.post_pin("0012345679")
        self.client.get(self.url)
        self.assertNotIn(PIN_UJI, str(dict(self.client.session)))
        self.assertNotIn("0012345679", str(dict(self.client.session)))
        self.assertFalse(any(PIN_UJI in m.value for m in self.client.cookies.values()))

    def test_status_final_tetap_ditolak_walau_pin_benar(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.COMPLETED)
        response = self.post_pin(PIN_UJI, follow=True)
        self.assertEqual(response.redirect_chain, [(reverse("kredensial:detail", args=[self.kredensial.pk]), 302)])
        self.assertTrue(any("tidak dapat dihapus" in m for m in pesan(response)))
        self.assert_utuh()

    def test_kunci_klien_tidak_menyimpan_ip_mentah(self):
        self.post_pin("0012345679", ip="198.51.100.77")
        kunci = PercobaanPinHapus.objects.get().kunci
        self.assertEqual(len(kunci), 64)
        self.assertNotIn("198.51.100.77", kunci)


@MODE_PIN
class PinRateLimitTests(PinBase):
    def test_batas_per_klien_lalu_pin_benar_pun_ditolak(self):
        for _ in range(pin.MAKS_PERCOBAAN_KLIEN):
            self.assertEqual(self.post_pin("9999999999").status_code, 403)
        with self.assertLogs("apps.kredensial.pin", level="WARNING") as log:
            response = self.post_pin(PIN_UJI)
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, pin.PESAN_TERLALU_BANYAK, status_code=429)
        self.assertIn("rate limit", "\n".join(log.output))
        self.assert_utuh()
        self.assertEqual(self.post_pin(PIN_UJI, ip="198.51.100.200").status_code, 302)  # klien lain belum dibatasi

    def test_batas_global_lintas_alamat_ip(self):
        for i in range(pin.MAKS_PERCOBAAN_GLOBAL):
            self.assertEqual(self.post_pin("9999999999", ip=f"192.0.2.{i}").status_code, 403)
        self.assertEqual(self.post_pin(PIN_UJI, ip="192.0.2.250").status_code, 429)
        self.assert_utuh()

    def test_percobaan_di_luar_jendela_tidak_dihitung_dan_dibersihkan(self):
        lama = timezone.now() - pin.JENDELA - timedelta(seconds=1)
        kunci = pin.kunci_klien(type("R", (), {"headers": {"x-real-ip": "198.51.100.7"}, "META": {}})())
        PercobaanPinHapus.objects.bulk_create([PercobaanPinHapus(waktu=lama, kunci=kunci) for _ in range(10)])
        PercobaanPinHapus.objects.create(waktu=timezone.now() - timedelta(days=2), kunci=kunci)
        self.assertEqual(self.post_pin(PIN_UJI).status_code, 302)
        self.assertFalse(PercobaanPinHapus.objects.filter(waktu__lt=timezone.now() - pin.SIMPAN_JEJAK).exists())

    def test_penyimpanan_rate_limit_gagal_maka_tertutup(self):
        with mock.patch.object(PercobaanPinHapus.objects, "create", side_effect=ProgrammingError("relation does not exist")):
            with self.assertLogs("apps.kredensial.pin", level="ERROR"):
                response = self.post_pin(PIN_UJI)
        self.assertEqual(response.status_code, 503)
        self.assertContains(response, pin.PESAN_TIDAK_SIAP, status_code=503)
        self.assert_utuh()


class PinKonfigurasiTests(PinBase):
    def assert_mati(self):
        with mock.patch.object(services, "hapus_kredensial") as hapus:
            self.assertEqual(self.client.get(self.url).status_code, 404)
            self.assertEqual(self.post_pin(PIN_UJI).status_code, 404)
        hapus.assert_not_called()
        self.assertNotIn("/hapus/", self.client.get("/").content.decode())
        self.assert_utuh()

    @override_settings(HAPUS_KREDENSIAL_AKTIF=True, AUTH_WAJIB=False, HAPUS_DRAFT_SECRET="")
    def test_secret_tidak_dikonfigurasi_fitur_mati_dan_tercatat(self):
        self.assertFalse(services.hapus_aktif())
        with self.assertLogs("apps.kredensial.views", level="ERROR") as log:
            self.assert_mati()
        self.assertIn("HAPUS_DRAFT_SECRET", "\n".join(log.output))

    def test_secret_salah_format_fitur_mati(self):
        for nilai in ("12345", "00123456789", "abcdefghij", "0012 45678", "١٢٣٤٥٦٧٨٩٠"):
            with self.subTest(nilai=nilai):
                with override_settings(HAPUS_KREDENSIAL_AKTIF=True, AUTH_WAJIB=False, HAPUS_DRAFT_SECRET=nilai):
                    self.assertFalse(pin.pin_terkonfigurasi())
                    self.assertFalse(pin.cocok(nilai))  # secret tidak valid tidak pernah "cocok"
                    with self.assertLogs("apps.kredensial.views", level="ERROR"):
                        self.assert_mati()

    @override_settings(HAPUS_KREDENSIAL_AKTIF=False, AUTH_WAJIB=False, HAPUS_DRAFT_SECRET=PIN_UJI)
    def test_saklar_darurat_mati_walau_pin_ada(self):
        self.assertFalse(services.hapus_aktif())
        self.assert_mati()

    def test_default_tanpa_konfigurasi_mati(self):
        self.assertEqual(self.client.get(self.url).status_code, 404)


@override_settings(HAPUS_KREDENSIAL_AKTIF=True, AUTH_WAJIB=True, HAPUS_DRAFT_SECRET=PIN_UJI)
class ModeLoginTidakBerubahTests(PinBase):
    """Saat login wajib, jalur izin Django tetap berlaku; PIN tidak membuka akses."""

    def test_pin_benar_tanpa_izin_tetap_403(self):
        from django.contrib.auth import get_user_model

        self.client.force_login(get_user_model().objects.create_user("biasa", password="x"))
        with mock.patch.object(services, "hapus_kredensial") as hapus:
            self.assertEqual(self.post_pin(PIN_UJI).status_code, 403)
        hapus.assert_not_called()
        self.assert_utuh()

    def test_anonim_dengan_pin_diarahkan_login(self):
        response = self.post_pin(PIN_UJI)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith(reverse("accounts:masuk")))
        self.assert_utuh()

    def test_berizin_menghapus_tanpa_pin_dan_tanpa_input_pin(self):
        self.client.force_login(penghapus())
        self.assertNotContains(self.client.get(self.url), 'name="pin"')
        self.assertEqual(self.client.post(self.url).status_code, 302)
        self.assertFalse(Kredensial.objects.filter(pk=self.kredensial.pk).exists())
        self.assertEqual(PercobaanPinHapus.objects.count(), 0)


@skipUnless(TEMPLATE_ADA, "template PDF resmi belum tersedia")
@MODE_PIN
class PinRiwayatPdfTests(ExportTestBase):
    def test_pin_benar_tidak_menghapus_kredensial_yang_pernah_punya_pdf(self):
        self.lengkapi()
        self.generate()
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.IN_PROGRESS)
        url = reverse("kredensial:hapus", args=[self.kredensial.pk])
        response = self.client.post(url, {"pin": PIN_UJI}, HTTP_X_REAL_IP="198.51.100.7")
        self.assertRedirects(response, reverse("kredensial:detail", args=[self.kredensial.pk]), fetch_redirect_response=False)
        self.assertTrue(Kredensial.objects.filter(pk=self.kredensial.pk).exists())
        self.assertEqual(ExportPDF.objects.count(), 1)
        self.assertNotIn(url, self.client.get("/").content.decode())
