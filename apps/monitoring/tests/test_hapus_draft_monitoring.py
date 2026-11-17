"""Hapus Draft (SOFT DELETE) + Pulihkan dari dashboard monitoring. Semua data, akun, dan sandi FIKTIF.

Mencakup: izin eksplisit, anonim, CSRF, GET tidak mengubah, hanya status Draft, RS/Pratama/Faskes Baru/PLKB/pengajuan ulang,
statistik + rekonsiliasi, audit log, penjaga route cabang (pemilik 410, bukan pemilik 404), dokumen di Blob sintetis tidak
tersentuh, pulihkan, hapus permanen lama tetap berfungsi, perintah pemberian izin, dan balapan (PostgreSQL).
"""

import re
import threading
import time
import uuid
from io import StringIO
from unittest import mock, skipUnless

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.kredensial import pemilik
from apps.kredensial.models import Kredensial, StatusKredensial
from apps.monitoring import draft
from apps.monitoring.models import DraftDihapus, LogDraftMonitoring
from apps.plkb.models import KredensialPLKB

from .base import SANDI_BIASA, DataMonitoring, akun, masuk

PRODUCTION = dict(AUTH_WAJIB=False, KREDENSIAL_PER_BROWSER_AKTIF=True, PLKB_AKTIF=True)
TOKEN_CABANG = "C" * 43  # format token_urlsafe(32); fiktif
TOKEN_LAIN = "L" * 43


def izin_kelola():
    return Permission.objects.get(content_type__app_label="monitoring", codename="kelola_draft")


def pengelola(username="pengelola-uji", **kwargs):
    """Akun monitoring + izin kelola draft eksplisit."""
    user = akun(username, **kwargs)
    user.user_permissions.add(izin_kelola())
    return user


def url_hapus(objek):
    sumber = "plkb" if isinstance(objek, KredensialPLKB) else "kredensial"
    return reverse("monitoring:draft_hapus", args=[sumber, str(objek.pk)])


def url_pulihkan(objek):
    sumber = "plkb" if isinstance(objek, KredensialPLKB) else "kredensial"
    return reverse("monitoring:draft_pulihkan", args=[sumber, str(objek.pk)])


class Dasar(DataMonitoring):
    def masuk_pengelola(self, klien=None, username="pengelola-uji"):
        klien = klien or self.client
        r = masuk(klien, username)
        self.assertEqual(r.status_code, 302)
        return klien

    def hapus(self, objek, klien=None, **data):
        klien = klien or self.client
        return klien.post(url_hapus(objek), {"konfirmasi": "on", **data})

    def pulihkan(self, objek, klien=None):
        klien = klien or self.client
        return klien.post(url_pulihkan(objek), {"konfirmasi": "on"})

    def dashboard(self, **param):
        return self.client.get(reverse("monitoring:dashboard"), param)


@override_settings(**PRODUCTION)
class IzinTests(Dasar, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        cls.d = cls.rs(cls.rs_1)

    def test_izin_kelola_ada_dan_tidak_diberikan_ke_siapa_pun_secara_bawaan(self):
        izin = izin_kelola()
        self.assertFalse(izin.user_set.exists())
        self.assertFalse(izin.group_set.exists())
        # Provisioning akun monitoring (siapkan_akun_monitoring) hanya memberi izin akses, bukan izin kelola.
        call_command("siapkan_akun_monitoring", "--username", "baru-uji", "--sandi-dari-env", "SANDI_UJI_KELOLA", stdout=StringIO())
        user = get_user_model().objects.get(username="baru-uji")
        self.assertTrue(draft.punya_izin(user))
        self.assertFalse(draft.boleh_kelola(user))
        self.assertEqual(set(user.user_permissions.values_list("codename", flat=True)), {"akses_monitoring"})

    def setUp(self):
        patch = mock.patch.dict("os.environ", {"SANDI_UJI_KELOLA": "Fiktif-Kuat-Sekali-Q7#z9!Lm2"})
        patch.start()
        self.addCleanup(patch.stop)

    def test_akun_monitoring_tanpa_izin_kelola_tidak_melihat_tombol_dan_ditolak_403(self):
        akun()
        masuk(self.client)
        d = self.dashboard()
        self.assertEqual(d.status_code, 200)
        self.assertNotContains(d, "Hapus Draft")
        self.assertNotContains(d, ">Aksi<")
        for metode in ("get", "post"):
            with self.subTest(metode=metode):
                r = getattr(self.client, metode)(url_hapus(self.d), {"konfirmasi": "on"} if metode == "post" else {})
                self.assertEqual(r.status_code, 403)
                self.assertNotContains(r, self.d.nama_faskes_snapshot, status_code=403)
        self.assertFalse(DraftDihapus.objects.exists())
        self.assertFalse(LogDraftMonitoring.objects.exists())

    def test_superuser_dengan_akses_monitoring_tetap_butuh_izin_kelola_eksplisit(self):
        root = get_user_model().objects.create_superuser("root-uji", password=SANDI_BIASA)
        root.user_permissions.add(Permission.objects.get(content_type__app_label="monitoring", codename="akses_monitoring"))
        self.assertEqual(masuk(self.client, "root-uji", SANDI_BIASA).status_code, 302)
        self.assertEqual(self.hapus(self.d).status_code, 403)
        self.assertFalse(DraftDihapus.objects.exists())

    def test_izin_kelola_tanpa_izin_monitoring_tidak_berguna(self):
        user = akun("kelola-saja", SANDI_BIASA, izin=False)
        user.user_permissions.add(izin_kelola())
        self.assertFalse(draft.boleh_kelola(user))
        self.assertEqual(masuk(self.client, "kelola-saja", SANDI_BIASA).status_code, 200)  # tidak bisa masuk sama sekali
        self.assertRedirects(self.hapus(self.d), reverse("monitoring:masuk"), fetch_redirect_response=False)

    def test_izin_lewat_grup_diterima(self):
        grup = Group.objects.create(name="Pengelola Draft Uji")
        grup.permissions.add(izin_kelola())
        user = akun()
        user.groups.add(grup)
        masuk(self.client)
        self.assertRedirects(self.hapus(self.d), reverse("monitoring:dashboard"), fetch_redirect_response=False)
        self.assertTrue(DraftDihapus.objects.filter(kredensial=self.d).exists())

    def test_anonim_dialihkan_ke_halaman_masuk_untuk_semua_metode(self):
        for url in (url_hapus(self.d), url_pulihkan(self.d)):
            for metode in ("get", "head", "post"):
                with self.subTest(url=url, metode=metode):
                    r = getattr(self.client, metode)(url, {"konfirmasi": "on"} if metode == "post" else {})
                    self.assertRedirects(r, reverse("monitoring:masuk"), fetch_redirect_response=False)
        self.assertFalse(DraftDihapus.objects.exists())

    def test_izin_dicabut_saat_sesi_berjalan_langsung_ditolak(self):
        user = pengelola()
        self.masuk_pengelola()
        user.user_permissions.remove(izin_kelola())
        self.assertEqual(self.hapus(self.d).status_code, 403)
        self.assertFalse(DraftDihapus.objects.exists())

    def test_cabang_dengan_cookie_pemilik_tidak_dapat_menghapus(self):
        Kredensial.objects.filter(pk=self.d.pk).update(pemilik_browser=pemilik.hash_token(TOKEN_CABANG))
        self.client.cookies[pemilik.NAMA_COOKIE] = TOKEN_CABANG
        self.assertRedirects(self.hapus(self.d), reverse("monitoring:masuk"), fetch_redirect_response=False)
        self.assertFalse(DraftDihapus.objects.exists())


@override_settings(**PRODUCTION)
class CsrfDanMetodeTests(Dasar, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        cls.d = cls.rs(cls.rs_1)
        cls.user = pengelola()

    def test_post_tanpa_token_csrf_ditolak(self):
        klien = Client(enforce_csrf_checks=True)
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', klien.get(reverse("monitoring:masuk")).content.decode()).group(1)
        klien.post(reverse("monitoring:masuk"), {"csrfmiddlewaretoken": token, "username": "pengelola-uji", "password": "Sandi-Uji-Fiktif-Panjang-7391!"})
        self.assertEqual(klien.get(reverse("monitoring:dashboard")).status_code, 200)
        r = klien.post(url_hapus(self.d), {"konfirmasi": "on"})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(DraftDihapus.objects.exists())
        # Dengan token dari halaman konfirmasi + Origin sama (seperti browser): berhasil.
        halaman = klien.get(url_hapus(self.d)).content.decode()
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', halaman).group(1)
        r = klien.post(url_hapus(self.d), {"csrfmiddlewaretoken": token, "konfirmasi": "on"}, HTTP_ORIGIN="http://testserver")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(DraftDihapus.objects.filter(kredensial=self.d).exists())

    def test_origin_asing_ditolak(self):
        klien = Client(enforce_csrf_checks=True)
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', klien.get(reverse("monitoring:masuk")).content.decode()).group(1)
        klien.post(reverse("monitoring:masuk"), {"csrfmiddlewaretoken": token, "username": "pengelola-uji", "password": "Sandi-Uji-Fiktif-Panjang-7391!"})
        halaman = klien.get(url_hapus(self.d)).content.decode()
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', halaman).group(1)
        for origin in ("null", "https://contoh-jahat.example"):
            r = klien.post(url_hapus(self.d), {"csrfmiddlewaretoken": token, "konfirmasi": "on"}, HTTP_ORIGIN=origin)
            self.assertEqual(r.status_code, 403, origin)
        self.assertFalse(DraftDihapus.objects.exists())

    def test_get_dan_head_hanya_konfirmasi_tanpa_perubahan(self):
        self.masuk_pengelola()
        for _ in range(2):
            r = self.client.get(url_hapus(self.d))
            self.assertEqual(r.status_code, 200)
            self.assertEqual(self.client.head(url_hapus(self.d)).status_code, 200)
        for teks in (self.d.nama_faskes_snapshot, "RS", "2027", "ke-1", f"#{self.d.pk}", 'method="post"', "csrfmiddlewaretoken"):
            self.assertContains(r, teks)
        self.assertFalse(DraftDihapus.objects.exists())
        self.assertFalse(LogDraftMonitoring.objects.exists())
        self.assertNotContains(r, 'name="referrer"')
        for bagian in ("no-store", "no-cache", "private"):
            self.assertIn(bagian, r["Cache-Control"])
        self.assertEqual(r["X-Robots-Tag"], "noindex, nofollow, noarchive")

    def test_post_tanpa_centang_konfirmasi_tidak_menghapus(self):
        self.masuk_pengelola()
        r = self.client.post(url_hapus(self.d), {"alasan": "uji"})
        self.assertEqual(r.status_code, 400)
        self.assertContains(r, "Centang konfirmasi", status_code=400)
        self.assertFalse(DraftDihapus.objects.exists())

    def test_metode_lain_ditolak(self):
        self.masuk_pengelola()
        for metode in ("put", "delete", "patch"):
            self.assertEqual(getattr(self.client, metode)(url_hapus(self.d)).status_code, 405)
        self.assertFalse(DraftDihapus.objects.exists())


@override_settings(**PRODUCTION)
class HapusDanPulihkanTests(Dasar, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        cls.user = pengelola()

    def setUp(self):
        self.masuk_pengelola()

    def _cek_hapus_lalu_pulihkan(self, objek, label_jenis):
        sebelum = type(objek).objects.filter(pk=objek.pk).values().get()
        r = self.hapus(objek, alasan="  draft   ganda  uji ")
        self.assertRedirects(r, reverse("monitoring:dashboard"), fetch_redirect_response=False)
        tujuan = {"plkb": objek} if isinstance(objek, KredensialPLKB) else {"kredensial": objek}
        penanda = DraftDihapus.objects.get(**tujuan)
        self.assertEqual(penanda.dihapus_oleh, self.user)
        self.assertEqual(penanda.alasan, "draft ganda uji")
        # Pengajuan TIDAK berubah sedikit pun (status, nomor, updated_at, pemilik, isian).
        self.assertEqual(type(objek).objects.filter(pk=objek.pk).values().get(), sebelum)
        log = LogDraftMonitoring.objects.get()
        self.assertEqual((log.aksi, log.objek_id, log.kategori, log.akun_username), (LogDraftMonitoring.HAPUS, str(objek.pk), label_jenis, "pengelola-uji"))
        self.assertEqual(len(log.klien), 64)
        self.assertEqual(self.dashboard().context["baris"], [])  # hilang dari daftar aktif
        t = self.dashboard(tab="dihapus")
        self.assertEqual(len(t.context["baris"]), 1)
        self.assertContains(t, "Pulihkan")
        self.assertContains(t, "draft ganda uji")
        # Pulihkan
        r = self.pulihkan(objek)
        self.assertRedirects(r, reverse("monitoring:dashboard") + "?tab=dihapus", fetch_redirect_response=False)
        self.assertFalse(DraftDihapus.objects.exists())
        self.assertEqual(type(objek).objects.filter(pk=objek.pk).values().get(), sebelum)
        self.assertEqual(list(LogDraftMonitoring.objects.order_by("pk").values_list("aksi", flat=True)), ["HAPUS", "PULIHKAN"])
        self.assertEqual(len(self.dashboard().context["baris"]), type(self).jumlah_awal)

    jumlah_awal = 1

    def test_rs(self):
        self._cek_hapus_lalu_pulihkan(self.rs(self.rs_1), "RS")

    def test_pratama(self):
        self._cek_hapus_lalu_pulihkan(self.pratama(self.klinik), "PRATAMA")

    def test_faskes_baru(self):
        self._cek_hapus_lalu_pulihkan(self.faskes_baru(self.baru), "FASKES_BARU")

    def test_plkb(self):
        self._cek_hapus_lalu_pulihkan(self.plkb(self.w_a, self.k_a1, "PLKB Sintetis"), "PLKB")

    def test_hanya_status_draft_yang_dapat_dihapus(self):
        bukan_draft = [
            self.rs(self.rs_1, status=StatusKredensial.IN_PROGRESS),
            self.rs(self.rs_1, versi=2, status=StatusKredensial.WAITING_SIGNED_DOCUMENT),
            self.rs(self.rs_1, versi=3, status=StatusKredensial.COMPLETED),
            self.pratama(self.klinik, status=StatusKredensial.IN_PROGRESS),
            self.plkb(self.w_a, self.k_a1, "PLKB Disimpan", revisi=1),
            self.plkb(self.w_a, self.k_a1, "PLKB Selesai", selesai=True, revisi=2),
        ]
        d = self.dashboard()
        self.assertNotContains(d, "Hapus Draft")  # tidak ada satu pun baris Draft
        for objek in bukan_draft:
            with self.subTest(objek=str(objek.pk)):
                g = self.client.get(url_hapus(objek))
                self.assertContains(g, "Hanya pengajuan berstatus Draft")
                self.assertNotContains(g, 'type="submit">Hapus Draft')
                r = self.hapus(objek)
                self.assertRedirects(r, reverse("monitoring:dashboard"), fetch_redirect_response=False)
                self.assertIn("Hanya pengajuan berstatus Draft", " ".join(m.message for m in r.wsgi_request._messages))
        self.assertFalse(DraftDihapus.objects.exists())
        self.assertFalse(LogDraftMonitoring.objects.exists())

    def test_uuid_plkb_penuh_hanya_di_tautan_aksi_untuk_akun_berizin_kelola(self):
        p = self.plkb(self.w_a, self.k_a1, "PLKB Tautan")
        html = self.dashboard().content.decode()
        self.assertEqual(html.count(str(p.pk)), 1)
        self.assertIn(f'href="{url_hapus(p)}"', html)
        biasa = Client()
        akun("pemantau-biasa")
        masuk(biasa, "pemantau-biasa")
        html = biasa.get(reverse("monitoring:dashboard")).content.decode()
        self.assertNotIn(str(p.pk), html)
        self.assertNotIn(p.pk.hex, html)

    def test_tombol_hanya_pada_baris_draft(self):
        draft_ = self.rs(self.rs_1)
        self.rs(self.rs_2, status=StatusKredensial.IN_PROGRESS)
        d = self.dashboard()
        self.assertContains(d, "Hapus Draft", count=1)
        self.assertContains(d, url_hapus(draft_))

    def test_hapus_dua_kali_satu_penanda_satu_log(self):
        d = self.rs(self.rs_1)
        self.hapus(d)
        r = self.hapus(d)
        self.assertIn("sudah dihapus", " ".join(m.message for m in r.wsgi_request._messages))
        self.assertEqual(DraftDihapus.objects.count(), 1)
        self.assertEqual(LogDraftMonitoring.objects.count(), 1)

    def test_pulihkan_yang_tidak_dihapus_ditolak_tanpa_log(self):
        d = self.rs(self.rs_1)
        self.assertContains(self.client.get(url_pulihkan(d)), "tidak berada di daftar Draft Dihapus")
        r = self.pulihkan(d)
        self.assertIn("tidak berada di daftar Draft Dihapus", " ".join(m.message for m in r.wsgi_request._messages))
        self.assertFalse(LogDraftMonitoring.objects.exists())

    def test_pengajuan_ulang_hanya_nomor_yang_dipilih_terhapus(self):
        p1 = self.rs(self.rs_1, versi=1, status=StatusKredensial.IN_PROGRESS)
        p2 = self.rs(self.rs_1, versi=2)
        p3 = self.rs(self.rs_1, versi=3)
        stat_awal = self.dashboard().context["statistik"]
        self.assertEqual((stat_awal["total_pengajuan"], stat_awal["pengajuan_ulang"], stat_awal["faskes_unik"]), (3, 2, 1))
        self.hapus(p2)
        stat = self.dashboard().context["statistik"]
        self.assertEqual((stat["total_pengajuan"], stat["pengajuan_ulang"], stat["faskes_unik"]), (2, 1, 1))
        self.assertEqual((stat["draft_dihapus"], stat["total_tercatat"]), (1, 3))
        aktif = {b["m_id"] for b in self.dashboard().context["baris"]}
        self.assertEqual(aktif, {str(p1.pk), str(p3.pk)})
        # Nomor pengajuan berikutnya tetap melanjutkan (tidak memakai ulang nomor draft yang dihapus).
        from apps.kredensial.services import nomor_pengajuan_berikutnya
        self.assertEqual(nomor_pengajuan_berikutnya(self.rs_1, 2027), 4)

    def test_statistik_per_jenis_dan_status_tidak_menghitung_draft_dihapus(self):
        rs = self.rs(self.rs_1)
        pr = self.pratama(self.klinik)
        fb = self.faskes_baru(self.baru)
        pl = self.plkb(self.w_b, self.k_b1, "PLKB Statistik")
        self.rs(self.rs_2, status=StatusKredensial.IN_PROGRESS)
        for objek in (rs, pr, fb, pl):
            self.hapus(objek)
        stat = self.dashboard().context["statistik"]
        self.assertEqual(stat["total_pengajuan"], 1)
        self.assertEqual(stat["draft_dihapus"], 4)
        self.assertEqual(stat["total_tercatat"], 5)
        self.assertEqual(dict((k, v["pengajuan"]) for k, _, v in stat["per_kategori"]), {"RS": 1, "PRATAMA": 0, "FASKES_BARU": 0, "PLKB": 0})
        self.assertEqual(dict((k, n) for k, _, n in stat["per_status"])["DRAFT"], 0)
        # Filter berlaku juga pada tab Draft Dihapus dan hitungannya.
        t = self.dashboard(tab="dihapus", jenis="PLKB")
        self.assertEqual(len(t.context["baris"]), 1)
        self.assertEqual(t.context["statistik"]["draft_dihapus"], 1)

    def test_wilayah_demo_dan_id_tidak_sah_404(self):
        demo = self.rs(self.demo)
        for url in (url_hapus(demo), reverse("monitoring:draft_hapus", args=["kredensial", "abc"]),
                    reverse("monitoring:draft_hapus", args=["plkb", "bukan-uuid"]), reverse("monitoring:draft_hapus", args=["faskes", "1"]),
                    reverse("monitoring:draft_hapus", args=["kredensial", "999999"]), reverse("monitoring:draft_hapus", args=["plkb", str(uuid.uuid4())])):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)
                self.assertEqual(self.client.post(url, {"konfirmasi": "on"}).status_code, 404)
        self.assertFalse(DraftDihapus.objects.exists())

    def test_log_audit_tanpa_data_pribadi_dan_alasan_dibatasi(self):
        d = self.rs(self.rs_1)
        self.assertEqual(self.hapus(d, alasan="x" * 201).status_code, 400)  # form menolak > 200 karakter, tidak ada perubahan
        self.assertFalse(DraftDihapus.objects.exists())
        self.hapus(d, alasan="x" * 200)
        log = LogDraftMonitoring.objects.get()
        self.assertEqual(len(log.alasan), 200)
        self.assertNotIn("127.0.0.1", log.klien)
        self.assertEqual((log.nama, log.kode, log.periode, log.nomor, log.status), (d.nama_faskes_snapshot, d.kode_faskes_snapshot, 2027, 1, "DRAFT"))
        self.assertEqual(log.sumber, "KREDENSIAL")

    def test_log_tetap_ada_bila_kredensial_kelak_dihapus_permanen_dan_penanda_ikut_cascade(self):
        d = self.rs(self.rs_1)
        self.hapus(d)
        from apps.kredensial import services
        services.hapus_kredensial(d.pk)
        self.assertFalse(DraftDihapus.objects.exists())
        self.assertEqual(LogDraftMonitoring.objects.count(), 1)

    def test_log_tidak_mencatat_data_ke_logger_selain_id(self):
        d = self.rs(self.rs_1)
        with self.assertLogs("apps.monitoring", level="INFO") as cm:
            self.hapus(d, alasan="alasan-rahasia-xyz")
        keluaran = "\n".join(cm.output)
        self.assertIn(f"kredensial {d.pk} dihapus", keluaran)
        self.assertNotIn("alasan-rahasia-xyz", keluaran)
        self.assertNotIn(d.nama_faskes_snapshot, keluaran)


@override_settings(**PRODUCTION)
class SisiCabangTests(Dasar, TestCase):
    """Draft yang dihapus tidak dapat dilihat/diubah dari formulir cabang; bukan pemilik tetap 404; pulihkan membuka lagi."""

    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        cls.user = pengelola()
        h = pemilik.hash_token(TOKEN_CABANG)
        cls.d = Kredensial.objects.create(faskes=cls.rs_1, periode=2027, versi=1, status=StatusKredensial.DRAFT, pemilik_browser=h)
        cls.lain = Kredensial.objects.create(faskes=cls.rs_1, periode=2027, versi=2, status=StatusKredensial.DRAFT, pemilik_browser=h)
        cls.p = KredensialPLKB.objects.create(wilayah=cls.w_a, kantor=cls.k_a1, nama="PLKB Cabang Sintetis", periode=2027, pemilik_browser=h)

    def setUp(self):
        self.admin = Client()
        self.masuk_pengelola(self.admin)
        self.cabang = Client()
        self.cabang.cookies[pemilik.NAMA_COOKIE] = TOKEN_CABANG
        self.asing = Client()
        self.asing.cookies[pemilik.NAMA_COOKIE] = TOKEN_LAIN

    def test_kredensial_dihapus_410_untuk_pemilik_404_untuk_lain_dan_pulih_kembali(self):
        url = reverse("kredensial:identitas", args=[self.d.pk])
        self.assertEqual(self.cabang.get(url).status_code, 200)
        self.hapus(self.d, klien=self.admin)
        r = self.cabang.get(url)
        self.assertEqual(r.status_code, 410)
        self.assertContains(r, "Draft ini sudah dihapus", status_code=410)
        self.assertIn("no-store", r["Cache-Control"])
        self.assertEqual(self.asing.get(url).status_code, 404)
        # Semua route kredensial/<pk>/... tertutup, termasuk hapus permanen milik cabang dan dokumen.
        for nama in ("kredensial:detail", "kredensial:legalitas", "kredensial:review", "kredensial:hapus"):
            with self.subTest(nama=nama):
                self.assertEqual(self.cabang.get(reverse(nama, args=[self.d.pk])).status_code, 410)
        self.assertEqual(self.cabang.get(f"/kredensial/{self.d.pk}/sdm/").status_code, 410)
        # Pengajuan lain dari faskes yang sama tetap normal.
        self.assertEqual(self.cabang.get(reverse("kredensial:identitas", args=[self.lain.pk])).status_code, 200)
        self.pulihkan(self.d, klien=self.admin)
        self.assertEqual(self.cabang.get(url).status_code, 200)

    def test_post_ubah_ke_draft_dihapus_ditolak_tanpa_perubahan(self):
        self.hapus(self.d, klien=self.admin)
        sebelum = Kredensial.objects.filter(pk=self.d.pk).values().get()
        r = self.cabang.post(reverse("kredensial:identitas", args=[self.d.pk]), {"alamat": "Jl. Uji Fiktif"})
        self.assertEqual(r.status_code, 410)
        self.assertEqual(Kredensial.objects.filter(pk=self.d.pk).values().get(), sebelum)

    def test_dashboard_cabang_menyembunyikan_draft_dihapus_dan_hitungannya(self):
        awal = self.cabang.get(reverse("kredensial:dashboard"))
        self.assertEqual(awal.context["jumlah_kredensial"], 3)
        self.hapus(self.d, klien=self.admin)
        self.hapus(self.p, klien=self.admin)
        r = self.cabang.get(reverse("kredensial:dashboard"))
        self.assertEqual([k.pk for k in r.context["kredensial_terbaru"]], [self.lain.pk])
        self.assertEqual(list(r.context["plkb_halaman"]), [])
        self.assertEqual(r.context["jumlah_kredensial"], 1)

    def test_plkb_dihapus_410_untuk_pemilik_404_untuk_lain(self):
        for nama in ("plkb:formulir", "plkb:hasil", "plkb:detail", "plkb:pdf"):
            self.assertNotEqual(self.cabang.get(reverse(nama, args=[self.p.pk])).status_code, 410)
        self.hapus(self.p, klien=self.admin)
        for nama in ("plkb:formulir", "plkb:hasil", "plkb:detail", "plkb:pdf"):
            with self.subTest(nama=nama):
                self.assertEqual(self.cabang.get(reverse(nama, args=[self.p.pk])).status_code, 410)
                self.assertEqual(self.asing.get(reverse(nama, args=[self.p.pk])).status_code, 404)
        sebelum = KredensialPLKB.objects.filter(pk=self.p.pk).values().get()
        r = self.cabang.post(reverse("plkb:formulir", args=[self.p.pk]), {"aksi": "draft", "revisi": "0"})
        self.assertEqual(r.status_code, 410)
        self.assertEqual(KredensialPLKB.objects.filter(pk=self.p.pk).values().get(), sebelum)

    def test_simpan_plkb_yang_kalah_balapan_ditolak_setelah_mengunci_baris(self):
        """Simulasi: middleware sudah lolos (penanda belum ada), lalu Hapus Draft menang sebelum simpan mengunci baris."""
        from apps.plkb import services as plkb_services
        from django.test import RequestFactory

        DraftDihapus.objects.create(plkb=self.p, dihapus_oleh=self.user)
        req = RequestFactory().post("/")
        req._pemilik_browser = pemilik.hash_token(TOKEN_CABANG)
        with self.assertRaises(draft.DraftSudahDihapus):
            plkb_services.simpan(pk=self.p.pk, data={"revisi": "0"}, request=req, lengkap=False)
        self.assertEqual(KredensialPLKB.objects.get(pk=self.p.pk).revisi, 0)

    def test_monitoring_tidak_membuka_formulir_cabang(self):
        """Login monitoring tidak memberi akses ke formulir cabang (pemisahan lama tetap)."""
        self.assertEqual(self.admin.get(reverse("kredensial:identitas", args=[self.d.pk])).status_code, 404)


@override_settings(**PRODUCTION)
class DokumenBlobTests(Dasar, TestCase):
    """Lampiran di storage Blob SINTETIS tidak dihapus/diubah oleh hapus maupun pulihkan."""

    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        cls.user = pengelola()

    def test_dokumen_dan_objek_blob_tetap_utuh(self):
        from apps.documents import services as dokumen_services
        from apps.documents.models import Dokumen
        from apps.documents.tests.blob_palsu import pasang_blob_palsu
        from apps.documents.tests.fixtures import EkstraktorPalsu, teks_izin, unggah_pdf

        store, _ = pasang_blob_palsu(self)
        patch = mock.patch("apps.documents.services.buat_ekstraktor", side_effect=lambda *a, **k: EkstraktorPalsu(teks=teks_izin()))
        patch.start()
        self.addCleanup(patch.stop)
        d = self.rs(self.rs_1)
        dokumen_services.upload_dokumen(kredensial=d, jenis="IZIN_OPERASIONAL", berkas=unggah_pdf("izin-uji.pdf"), oleh=None)
        dokumen_services.upload_dokumen(kredensial=d, jenis="NPWP", berkas=unggah_pdf("npwp-uji.pdf"), oleh=None)
        objek_awal = dict(store.objek)
        dokumen_awal = list(Dokumen.objects.filter(kredensial=d).values().order_by("pk"))
        self.assertEqual(len(objek_awal), 2)
        self.masuk_pengelola()
        jumlah_panggilan = len(store.panggilan)
        self.hapus(d)
        self.pulihkan(d)
        self.hapus(d)
        self.assertEqual(store.objek, objek_awal)
        self.assertEqual(list(Dokumen.objects.filter(kredensial=d).values().order_by("pk")), dokumen_awal)
        self.assertFalse([p for p in store.panggilan[jumlah_panggilan:] if p[0] in ("delete", "put")])


@override_settings(**PRODUCTION)
class PerintahIzinTests(TestCase):
    def setUp(self):
        self.user = akun("plkkmonitor")

    def _jalankan(self, *argumen):
        out = StringIO()
        call_command("izin_kelola_draft_monitoring", *argumen, stdout=out)
        return out.getvalue()

    def test_beri_cek_cabut(self):
        hash_awal = get_user_model().objects.get(pk=self.user.pk).password
        self.assertIn("izin kelola draft langsung=False", self._jalankan("--cek"))
        self.assertIn("diberikan", self._jalankan("--beri"))
        self.assertTrue(draft.boleh_kelola(get_user_model().objects.get(pk=self.user.pk)))
        self.assertIn("izin kelola draft langsung=True", self._jalankan("--cek"))
        self.assertIn("dicabut", self._jalankan("--cabut"))
        u = get_user_model().objects.get(pk=self.user.pk)
        self.assertFalse(draft.boleh_kelola(u))
        self.assertTrue(draft.punya_izin(u))  # izin akses tidak ikut dicabut
        self.assertEqual(u.password, hash_awal)  # sandi tidak disentuh
        self.assertEqual(set(u.user_permissions.values_list("codename", flat=True)), {"akses_monitoring"})

    def test_menolak_akun_tidak_layak(self):
        get_user_model().objects.create_superuser("root-uji", password=SANDI_BIASA)
        akun("tanpa-akses", SANDI_BIASA, izin=False)
        akun("nonaktif-uji", SANDI_BIASA, is_active=False)
        for username in ("root-uji", "tanpa-akses", "nonaktif-uji", "tidak-ada"):
            with self.subTest(username=username):
                with self.assertRaises(CommandError):
                    self._jalankan("--beri", "--username", username)
        self.assertFalse(izin_kelola().user_set.exists())

    def test_wajib_memilih_satu_aksi(self):
        with self.assertRaises(CommandError):
            self._jalankan()


@skipUnless(connection.vendor == "postgresql", "uji balapan butuh PostgreSQL (row lock sungguhan)")
@override_settings(**PRODUCTION)
class BalapanPostgresTests(DataMonitoring, TransactionTestCase):
    def test_empat_hapus_bersamaan_satu_penanda_satu_log(self):
        self.siapkan_data()
        user = pengelola()
        d = self.rs(self.rs_1)
        hasil, galat = [], []
        penghalang = threading.Barrier(4)

        def kerja():
            from django.db import connection as conn
            from django.test import RequestFactory
            try:
                req = RequestFactory().post("/")
                req.user = user
                penghalang.wait(timeout=10)
                try:
                    draft.hapus(req, "kredensial", str(d.pk))
                    hasil.append("ok")
                except draft.AksiDitolak:
                    hasil.append("ditolak")
            except Exception as exc:  # pragma: no cover - dilaporkan di assert
                galat.append(repr(exc))
            finally:
                conn.close()

        utas = [threading.Thread(target=kerja) for _ in range(4)]
        for u in utas:
            u.start()
        for u in utas:
            u.join(30)
        self.assertEqual(galat, [])
        self.assertEqual(sorted(hasil), ["ditolak", "ditolak", "ditolak", "ok"])
        self.assertEqual(DraftDihapus.objects.count(), 1)
        self.assertEqual(LogDraftMonitoring.objects.count(), 1)

    def test_hapus_dan_simpan_plkb_bersamaan_tidak_menyunting_draft_dihapus(self):
        """Simpan PLKB menunggu kunci baris yang dipegang Hapus Draft, lalu ditolak (bukan menyimpan ke draft yang dihapus)."""
        from django.db import transaction
        from django.test import RequestFactory
        from apps.plkb import services as plkb_services

        self.siapkan_data()
        user = pengelola()
        h = pemilik.hash_token(TOKEN_CABANG)
        p = KredensialPLKB.objects.create(wilayah=self.w_a, kantor=self.k_a1, nama="PLKB Balapan", periode=2027, pemilik_browser=h)
        hasil = {}
        terkunci = threading.Event()
        lanjut = threading.Event()

        def admin():
            from django.db import connection as conn
            try:
                req = RequestFactory().post("/")
                req.user = user
                with transaction.atomic():
                    KredensialPLKB.objects.select_for_update().get(pk=p.pk)
                    terkunci.set()
                    lanjut.wait(10)
                    time.sleep(1.5)  # simpan cabang kini sudah berjalan dan MENUNGGU kunci baris ini
                    draft.hapus(req, "plkb", str(p.pk))
                hasil["admin"] = "ok"
            finally:
                conn.close()

        def cabang():
            from django.db import connection as conn
            try:
                terkunci.wait(10)
                req = RequestFactory().post("/")
                req._pemilik_browser = h
                req.user = mock.Mock(is_authenticated=False)
                lanjut.set()
                try:
                    plkb_services.simpan(pk=p.pk, data={"revisi": "0"}, request=req, lengkap=False)
                    hasil["cabang"] = "tersimpan"
                except draft.DraftSudahDihapus:
                    hasil["cabang"] = "ditolak"
            finally:
                conn.close()

        a, c = threading.Thread(target=admin), threading.Thread(target=cabang)
        a.start(); c.start(); a.join(30); c.join(30)
        self.assertEqual(hasil, {"admin": "ok", "cabang": "ditolak"})
        self.assertEqual(KredensialPLKB.objects.get(pk=p.pk).revisi, 0)
