"""Keamanan dashboard monitoring: anonim, kredensial salah, tanpa izin, sesi, logout, CSRF, pembatas, log, header, pemisahan dari
cookie plkk_pemilik dan dari login Google. Semua akun dan sandi fiktif."""

import re
import time
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db import DatabaseError
from django.test import Client, TestCase, override_settings
from django.urls import URLResolver, get_resolver, reverse

from apps.kredensial import pemilik
from apps.monitoring import akses, pembatas
from apps.monitoring.models import PercobaanLoginMonitoring

from .base import SANDI_BIASA, SANDI_UJI, USERNAME_MONITOR, DataMonitoring, akun, masuk

PRODUCTION = dict(AUTH_WAJIB=False, KREDENSIAL_PER_BROWSER_AKTIF=True, PLKB_AKTIF=True)


def _pola_monitoring():
    """Nama URL semua pola di bawah awalan monitoring, dibaca dari URLconf (view baru ikut teruji otomatis)."""
    from django.conf import settings

    nama = []
    for p in get_resolver().url_patterns:
        if isinstance(p, URLResolver) and str(p.pattern) == f"{settings.MONITORING_URL_PREFIKS}/":
            nama = [f"{p.namespace}:{q.name}" for q in p.url_patterns if q.name]
    return nama


def _url_contoh(nama):
    """URL untuk nama pola; pola berparameter (aksi draft, rincian Kanwil/cabang) diisi contoh yang sah."""
    if nama.startswith("monitoring:draft_"):
        return reverse(nama, kwargs={"sumber": "kredensial", "objek_id": "1"})
    if nama in ("monitoring:kanwil", "monitoring:cabang_belum_terpetakan"):
        return reverse(nama, kwargs={"wilayah_id": 1})
    if nama == "monitoring:cabang":
        return reverse(nama, kwargs={"wilayah_id": 1, "kantor_id": 1})
    return reverse(nama)


class IzinTests(TestCase):
    def test_izin_monitoring_ada_di_database_uji(self):
        """Model tanpa tabel tetap menghasilkan baris Permission lewat post_migrate (dipakai provisioning dan otorisasi)."""
        self.assertTrue(Permission.objects.filter(content_type__app_label="monitoring", codename="akses_monitoring").exists())
        # Tidak ada izin add/change/delete/view bawaan untuk penanda ini.
        self.assertEqual(Permission.objects.filter(content_type__app_label="monitoring", content_type__model="aksesmonitoring").count(), 1)


@override_settings(**PRODUCTION)
class AnonimTests(TestCase):
    def test_semua_url_monitoring_tertutup_untuk_anonim(self):
        nama_url = _pola_monitoring()
        self.assertGreaterEqual(len(nama_url), 3, nama_url)  # dashboard, masuk, keluar
        for nama in nama_url:
            url = _url_contoh(nama)
            for metode in ("get", "head", "post"):
                with self.subTest(url=url, metode=metode):
                    r = getattr(self.client, metode)(url, {"x": "1"} if metode == "post" else {})
                    if nama == "monitoring:masuk":
                        # Halaman masuk sendiri: form kosong (200) atau penolakan; tidak pernah data.
                        self.assertIn(r.status_code, (200, 403))
                        if metode == "get":
                            self.assertNotContains(r, "Faskes unik")
                    elif nama == "monitoring:keluar":
                        self.assertIn(r.status_code, (302, 405))
                    else:
                        self.assertRedirects(r, reverse("monitoring:masuk"), fetch_redirect_response=False)
                    self.assertNotIn(b"Faskes unik", r.content)

    def test_url_di_bawah_awalan_yang_tidak_dikenal_404_tanpa_data(self):
        r = self.client.get("/bpjstkoklokem/tidak-ada/")
        self.assertEqual(r.status_code, 404)
        self.assertNotContains(r, "Faskes unik", status_code=404)

    def test_dashboard_anonim_tidak_membocorkan_isi(self):
        r = self.client.get(reverse("monitoring:dashboard"), follow=True)
        self.assertEqual(r.redirect_chain[-1][0], reverse("monitoring:masuk"))
        self.assertNotContains(r, "Faskes unik")
        self.assertContains(r, "Masuk")


@override_settings(**PRODUCTION)
class MasukTests(DataMonitoring, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        cls.pemantau = akun()

    def test_masuk_berhasil_membuka_dashboard(self):
        r = masuk(self.client)
        self.assertRedirects(r, reverse("monitoring:dashboard"), fetch_redirect_response=False)
        d = self.client.get(reverse("monitoring:dashboard"))
        self.assertEqual(d.status_code, 200)
        self.assertContains(d, "Monitoring Nasional")

    def test_kredensial_salah_ditolak_dengan_pesan_yang_sama(self):
        akun("pengguna-biasa", SANDI_BIASA, izin=False)
        pesan = set()
        for nama, sandi in [(USERNAME_MONITOR, "salah"), ("tidak-ada", SANDI_UJI), ("pengguna-biasa", SANDI_BIASA),
                            ("", ""), (USERNAME_MONITOR, "")]:
            with self.subTest(nama=nama):
                klien = Client()
                r = masuk(klien, nama, sandi)
                self.assertEqual(r.status_code, 200)
                self.assertNotIn("_auth_user_id", klien.session)
                self.assertRedirects(klien.get(reverse("monitoring:dashboard")), reverse("monitoring:masuk"), fetch_redirect_response=False)
                if nama and sandi:  # field kosong dijawab validasi form, bukan pesan gagal-masuk
                    pesan.add(r.context["pesan_tolak"])
        self.assertEqual(pesan, {"Username atau password salah."})  # tidak membedakan: salah sandi / tak ada akun / tanpa izin

    def test_pengguna_biasa_dengan_sandi_benar_tetap_ditolak_dan_tidak_masuk_dashboard(self):
        akun("pengguna-biasa", SANDI_BIASA, izin=False)
        r = masuk(self.client, "pengguna-biasa", SANDI_BIASA)
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_lewat_jalur_lain_tanpa_izin_tidak_membuka_dashboard(self):
        """Sesi sah milik akun tanpa izin (mis. dari login Google bila AUTH_WAJIB dinyalakan) tidak cukup."""
        biasa = akun("pengguna-biasa", SANDI_BIASA, izin=False)
        self.client.force_login(biasa)
        self.assertRedirects(self.client.get(reverse("monitoring:dashboard")), reverse("monitoring:masuk"), fetch_redirect_response=False)

    def test_superuser_tanpa_izin_eksplisit_ditolak_dan_dengan_izin_diterima(self):
        root = get_user_model().objects.create_superuser("root-uji", password=SANDI_BIASA)
        self.assertEqual(masuk(self.client, "root-uji", SANDI_BIASA).status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        root.user_permissions.add(Permission.objects.get(content_type__app_label="monitoring", codename="akses_monitoring"))
        self.assertEqual(masuk(self.client, "root-uji", SANDI_BIASA).status_code, 302)

    def test_izin_lewat_grup_diterima(self):
        grup = Group.objects.create(name="Pemantau Uji")
        grup.permissions.add(Permission.objects.get(content_type__app_label="monitoring", codename="akses_monitoring"))
        anggota = akun("anggota-grup", SANDI_BIASA, izin=False)
        anggota.groups.add(grup)
        self.assertEqual(masuk(self.client, "anggota-grup", SANDI_BIASA).status_code, 302)

    def test_akun_nonaktif_ditolak(self):
        akun("nonaktif", SANDI_BIASA, is_active=False)
        r = masuk(self.client, "nonaktif", SANDI_BIASA)
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_akun_dinonaktifkan_saat_sesi_berjalan_langsung_kehilangan_akses(self):
        masuk(self.client)
        self.assertEqual(self.client.get(reverse("monitoring:dashboard")).status_code, 200)
        get_user_model().objects.filter(pk=self.pemantau.pk).update(is_active=False)
        self.assertRedirects(self.client.get(reverse("monitoring:dashboard")), reverse("monitoring:masuk"), fetch_redirect_response=False)

    def test_izin_dicabut_saat_sesi_berjalan_langsung_kehilangan_akses(self):
        masuk(self.client)
        self.pemantau.user_permissions.clear()
        self.assertRedirects(self.client.get(reverse("monitoring:dashboard")), reverse("monitoring:masuk"), fetch_redirect_response=False)

    def test_ganti_sandi_mengakhiri_sesi_lama(self):
        masuk(self.client)
        self.pemantau.set_password("Sandi-Baru-Fiktif-Panjang-2468!")
        self.pemantau.save()
        self.assertRedirects(self.client.get(reverse("monitoring:dashboard")), reverse("monitoring:masuk"), fetch_redirect_response=False)

    def test_sandi_di_url_tidak_pernah_dipakai(self):
        r = self.client.get(reverse("monitoring:masuk"), {"username": USERNAME_MONITOR, "password": SANDI_UJI})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertRedirects(self.client.get(reverse("monitoring:dashboard")), reverse("monitoring:masuk"), fetch_redirect_response=False)

    def test_form_masuk_memakai_post_csrf_dan_tidak_menampilkan_ulang_sandi(self):
        r = self.client.get(reverse("monitoring:masuk"))
        self.assertContains(r, 'method="post"')
        self.assertContains(r, "csrfmiddlewaretoken")
        self.assertContains(r, 'type="password"')
        gagal = masuk(self.client, USERNAME_MONITOR, "sandi-yang-salah-123")
        self.assertNotContains(gagal, "sandi-yang-salah-123")

    def test_csrf_login_wajib(self):
        klien = Client(enforce_csrf_checks=True)
        r = klien.post(reverse("monitoring:masuk"), {"username": USERNAME_MONITOR, "password": SANDI_UJI})
        self.assertEqual(r.status_code, 403)
        self.assertNotIn("_auth_user_id", klien.session)

    def test_sudah_masuk_membuka_halaman_masuk_dialihkan_ke_dashboard(self):
        masuk(self.client)
        self.assertRedirects(self.client.get(reverse("monitoring:masuk")), reverse("monitoring:dashboard"), fetch_redirect_response=False)

    def test_tidak_ada_parameter_next_pengalihan_terbuka(self):
        r = self.client.post(reverse("monitoring:masuk") + "?next=https://contoh-jahat.example/",
                             {"username": USERNAME_MONITOR, "password": SANDI_UJI, "next": "https://contoh-jahat.example/"})
        self.assertRedirects(r, reverse("monitoring:dashboard"), fetch_redirect_response=False)


@override_settings(**PRODUCTION)
class KeluarDanSesiTests(DataMonitoring, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        cls.pemantau = akun()

    def test_keluar_mengakhiri_sesi_di_server_dan_cookie_lama_tidak_berlaku(self):
        masuk(self.client)
        cookie_lama = self.client.cookies["sessionid"].value
        r = self.client.post(reverse("monitoring:keluar"))
        self.assertRedirects(r, reverse("monitoring:masuk"), fetch_redirect_response=False)
        self.assertRedirects(self.client.get(reverse("monitoring:dashboard")), reverse("monitoring:masuk"), fetch_redirect_response=False)
        # Memutar ulang cookie sesi yang lama (mis. disalin sebelum keluar) tidak membuka apa pun.
        penyusup = Client()
        penyusup.cookies["sessionid"] = cookie_lama
        self.assertRedirects(penyusup.get(reverse("monitoring:dashboard")), reverse("monitoring:masuk"), fetch_redirect_response=False)

    def test_keluar_hanya_post_dan_wajib_csrf(self):
        masuk(self.client)
        self.assertEqual(self.client.get(reverse("monitoring:keluar")).status_code, 405)
        self.assertEqual(self.client.get(reverse("monitoring:dashboard")).status_code, 200)  # GET tidak mengeluarkan
        klien = Client(enforce_csrf_checks=True)
        klien.force_login(self.pemantau)
        self.assertEqual(klien.post(reverse("monitoring:keluar")).status_code, 403)

    def test_sesi_berakhir_setelah_tidak_aktif(self):
        masuk(self.client)
        sesi = self.client.session
        sesi[akses.KUNCI_AKTIVITAS] = time.time() - (31 * 60)
        sesi.save()
        r = self.client.get(reverse("monitoring:dashboard"))
        self.assertRedirects(r, reverse("monitoring:masuk"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_aktivitas_memperpanjang_sesi_idle_tetapi_tidak_batas_mutlak(self):
        masuk(self.client)
        sesi = self.client.session
        sesi[akses.KUNCI_AKTIVITAS] = time.time() - (20 * 60)
        sesi.save()
        self.assertEqual(self.client.get(reverse("monitoring:dashboard")).status_code, 200)  # 20 menit < batas 30
        self.assertGreater(self.client.session[akses.KUNCI_AKTIVITAS], time.time() - 60)
        sesi = self.client.session
        sesi[akses.KUNCI_MASUK_PADA] = time.time() - (8 * 3600 + 60)
        sesi.save()
        self.assertRedirects(self.client.get(reverse("monitoring:dashboard")), reverse("monitoring:masuk"), fetch_redirect_response=False)

    def test_sesi_tanpa_penanda_waktu_dianggap_kedaluwarsa(self):
        self.client.force_login(self.pemantau)  # sesi sah tetapi bukan dari halaman masuk monitoring
        self.assertRedirects(self.client.get(reverse("monitoring:dashboard")), reverse("monitoring:masuk"), fetch_redirect_response=False)

    @override_settings(SESSION_COOKIE_SECURE=True)
    def test_atribut_cookie_sesi(self):
        masuk(self.client)
        cookie = self.client.cookies["sessionid"]
        self.assertTrue(cookie["httponly"])
        self.assertTrue(cookie["secure"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertEqual(cookie["max-age"], "")  # berakhir saat browser ditutup

    def test_kunci_sesi_diputar_saat_masuk(self):
        self.client.get(reverse("monitoring:masuk"))
        self.client.session.save()
        sebelum = self.client.cookies.get("sessionid")
        sebelum = sebelum.value if sebelum else None
        masuk(self.client)
        self.assertNotEqual(self.client.cookies["sessionid"].value, sebelum)


@override_settings(**PRODUCTION)
class HeaderTests(DataMonitoring, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        akun()

    def assertAman(self, r):
        cc = r["Cache-Control"]
        for bagian in ("no-store", "no-cache", "private"):
            self.assertIn(bagian, cc)
        self.assertEqual(r["X-Robots-Tag"], "noindex, nofollow, noarchive")
        self.assertIn("Cookie", r["Vary"])

    def test_header_pada_semua_respons_monitoring(self):
        self.assertAman(self.client.get(reverse("monitoring:masuk")))
        self.assertAman(self.client.get(reverse("monitoring:dashboard")))  # pengalihan anonim
        self.assertAman(masuk(self.client, USERNAME_MONITOR, "salah"))  # gagal
        masuk(self.client)
        r = self.client.get(reverse("monitoring:dashboard"))
        self.assertAman(r)
        self.assertContains(r, 'name="robots" content="noindex')
        self.assertAman(self.client.post(reverse("monitoring:keluar")))

    def test_sandi_ditandai_sensitif_untuk_laporan_galat(self):
        r = masuk(self.client)
        self.assertIn("password", r.wsgi_request.sensitive_post_parameters)


@override_settings(**PRODUCTION)
class PembatasTests(DataMonitoring, TestCase):
    @classmethod
    def setUpTestData(cls):
        akun()

    def test_enam_percobaan_dari_satu_klien_diblokir_walau_sandi_benar(self):
        for _ in range(pembatas.MAKS_PERCOBAAN_KLIEN):
            self.assertEqual(masuk(self.client, USERNAME_MONITOR, "salah").status_code, 200)
        r = masuk(self.client)  # sandi BENAR, tetapi sudah melewati batas
        self.assertEqual(r.status_code, 429)
        self.assertContains(r, "Terlalu banyak percobaan", status_code=429)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_klien_lain_tidak_ikut_terkunci(self):
        for _ in range(pembatas.MAKS_PERCOBAAN_KLIEN + 1):
            masuk(self.client, USERNAME_MONITOR, "salah")
        r = masuk(Client(), headers={"x-real-ip": "203.0.113.77"})
        self.assertEqual(r.status_code, 302)

    def test_percobaan_berhasil_tidak_menghabiskan_kuota(self):
        for _ in range(4):
            masuk(self.client, USERNAME_MONITOR, "salah")
        self.assertEqual(masuk(self.client).status_code, 302)
        self.assertEqual(PercobaanLoginMonitoring.objects.count(), 4)

    def test_hanya_hmac_klien_yang_disimpan(self):
        masuk(self.client, "nama-yang-diketik", "sandi-yang-diketik-1234")
        # Dua baris sejak hardening 2026-11-25: HMAC klien + HMAC akun (pembatas per akun). Keduanya hanya HMAC.
        semua = list(PercobaanLoginMonitoring.objects.all())
        self.assertEqual(len(semua), 2)
        for baris in semua:
            self.assertEqual(len(baris.kunci), 64)
            self.assertNotIn("127.0.0.1", baris.kunci)
            for nilai in (str(baris.kunci), str(baris.waktu)):
                self.assertNotIn("nama-yang-diketik", nilai)
                self.assertNotIn("sandi-yang-diketik-1234", nilai)

    def test_gagal_tertutup_bila_penyimpanan_pembatas_bermasalah(self):
        with mock.patch.object(PercobaanLoginMonitoring.objects, "create", side_effect=DatabaseError("tabel belum ada")):
            r = masuk(self.client)
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_alamat_klien_memakai_aturan_pin_sehingga_ikut_aturan_vps(self):
        """Pembatas memanggil apps.kredensial.pin.kunci_klien (bukan salinan): aturan IP VPS di RC otomatis berlaku."""
        with mock.patch("apps.monitoring.pembatas.kunci_klien", return_value="k" * 64) as m:
            masuk(self.client, USERNAME_MONITOR, "salah")
        m.assert_called_once()
        self.assertEqual(PercobaanLoginMonitoring.objects.filter(kunci="k" * 64).count(), 1)  # baris lain = HMAC akun


@override_settings(**PRODUCTION)
class LogTests(DataMonitoring, TestCase):
    @classmethod
    def setUpTestData(cls):
        akun()

    def test_log_tidak_memuat_username_atau_sandi(self):
        with self.assertLogs("apps.monitoring", level="DEBUG") as cm:
            masuk(self.client, "orang-asing-xyz", "Sandi-Salah-Fiktif-98765")
            masuk(self.client, USERNAME_MONITOR, "Sandi-Salah-Fiktif-11111")
            masuk(self.client)
            self.client.post(reverse("monitoring:keluar"))
        keluaran = "\n".join(cm.output)
        self.assertIn("Login monitoring gagal", keluaran)
        self.assertIn("Login monitoring berhasil", keluaran)
        for rahasia in ("orang-asing-xyz", "Sandi-Salah-Fiktif-98765", "Sandi-Salah-Fiktif-11111", SANDI_UJI, USERNAME_MONITOR):
            self.assertNotIn(rahasia, keluaran)


@override_settings(**PRODUCTION)
class TersembunyiDanTerpisahTests(DataMonitoring, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        akun()

    def test_tidak_ada_tautan_atau_petunjuk_di_halaman_publik(self):
        for url in ("/", reverse("kredensial:baru"), reverse("plkb:baru"), "/halaman-tidak-ada/"):
            with self.subTest(url=url):
                r = self.client.get(url)
                self.assertNotIn(b"bpjstkoklokem", r.content)
                self.assertNotIn(b"monitoring", r.content.lower())
        for url in ("/robots.txt", "/sitemap.xml"):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_halaman_monitoring_tidak_menautkan_menu_publik(self):
        masuk(self.client)
        r = self.client.get(reverse("monitoring:dashboard"))
        self.assertNotContains(r, reverse("kredensial:baru"))
        self.assertNotContains(r, "Navigasi utama")

    def test_dashboard_tidak_memakai_atau_menetapkan_cookie_pemilik_browser(self):
        # Browser dengan cookie plkk_pemilik yang valid tetap tidak masuk tanpa login monitoring.
        tamu = Client()
        tamu.cookies[pemilik.NAMA_COOKIE] = "A" * 43
        self.assertRedirects(tamu.get(reverse("monitoring:dashboard")), reverse("monitoring:masuk"), fetch_redirect_response=False)
        masuk(self.client)
        r = self.client.get(reverse("monitoring:dashboard"))
        self.assertEqual(r.status_code, 200)
        self.assertNotIn(pemilik.NAMA_COOKIE, r.cookies)
        self.assertNotIn(pemilik.NAMA_COOKIE, self.client.cookies)

    def test_login_monitoring_tidak_membuka_kredensial_milik_browser_lain(self):
        rs = self.rs(self.rs_1)
        masuk(self.client)
        self.assertEqual(self.client.get(reverse("kredensial:detail", args=[rs.pk])).status_code, 404)  # perlindungan lama utuh

    @override_settings(AUTH_WAJIB=True, GOOGLE_OAUTH_CLIENT_ID="id-uji", GOOGLE_OAUTH_CLIENT_SECRET="rahasia-uji")
    def test_bila_login_google_dinyalakan_monitoring_tetap_memakai_loginnya_sendiri(self):
        # Halaman publik dialihkan ke login Google, halaman masuk monitoring tidak.
        self.assertEqual(self.client.get(reverse("kredensial:dashboard")).headers["Location"].split("?")[0], reverse("accounts:masuk"))
        self.assertEqual(self.client.get(reverse("monitoring:masuk")).status_code, 200)
        self.assertRedirects(self.client.get(reverse("monitoring:dashboard")), reverse("monitoring:masuk"), fetch_redirect_response=False)
        masuk(self.client)
        self.assertEqual(self.client.get(reverse("monitoring:dashboard")).status_code, 200)

    @override_settings(MONITORING_URL_PREFIKS="bpjstkoklokem")
    def test_awalan_tersembunyi_sesuai_permintaan(self):
        self.assertEqual(reverse("monitoring:dashboard"), "/bpjstkoklokem/")
        self.assertEqual(reverse("monitoring:masuk"), "/bpjstkoklokem/masuk/")


@override_settings(**PRODUCTION)
class OriginBrowserTests(DataMonitoring, TestCase):
    """Regresi: browser SUNGGUHAN mengirim header Origin pada POST form, sedangkan klien test biasa tidak.

    Halaman monitoring pernah memasang <meta name="referrer" content="no-referrer">. Dengan kebijakan itu browser mengirim
    "Origin: null" (dan tanpa Referer) pada POST same-origin, sehingga CSRF Django menjawab 403 "Sesi formulir kedaluwarsa" dan
    login tidak pernah berhasil di browser, padahal semua test lain lulus. Dibuktikan di Edge headless (CDP), bukan hanya di sini.
    """

    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        akun()

    def test_halaman_monitoring_tidak_memasang_kebijakan_referrer_yang_membuat_origin_null(self):
        halaman = [self.client.get(reverse("monitoring:masuk"))]
        masuk(self.client)
        halaman.append(self.client.get(reverse("monitoring:dashboard")))
        for r in halaman:
            self.assertNotContains(r, 'name="referrer"')
            self.assertEqual(r["Referrer-Policy"], "same-origin")  # bawaan SecurityMiddleware: Origin tetap dikirim pada form same-origin

    def _kirim_login(self, origin):
        klien = Client(enforce_csrf_checks=True)
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', klien.get(reverse("monitoring:masuk")).content.decode()).group(1)
        return klien, klien.post(reverse("monitoring:masuk"), {"csrfmiddlewaretoken": token, "username": USERNAME_MONITOR, "password": SANDI_UJI},
                                 HTTP_ORIGIN=origin)

    def test_login_dengan_origin_sama_seperti_browser_berhasil(self):
        klien, r = self._kirim_login("http://testserver")
        self.assertRedirects(r, reverse("monitoring:dashboard"), fetch_redirect_response=False)
        self.assertEqual(klien.get(reverse("monitoring:dashboard")).status_code, 200)

    def test_origin_null_dan_origin_asing_ditolak_csrf(self):
        for origin in ("null", "https://contoh-jahat.example"):
            with self.subTest(origin=origin):
                klien, r = self._kirim_login(origin)
                self.assertEqual(r.status_code, 403)
                self.assertNotIn("_auth_user_id", klien.session)
