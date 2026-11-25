"""Mode pemeliharaan: akun `plkkmonitor` memakai aplikasi Kredensialing PLKK + Monitoring Nasional dengan SATU akun/sesi.

Semua akun, sandi, cookie, dan data FIKTIF (data uji di database test sementara). Pengguna lain tetap diblokir.

Dua bagian:
1. Uji langsung: alihan setelah masuk, daftar rute (daftar emas), penolakan rute terlarang, akun lain, sesi, nav, kepemilikan.
2. Uji ulang alur NYATA yang sudah ada (RS, Faskes Baru, Pratama, PLKB, unggah dokumen, Export PDF) dengan klien = plkkmonitor
   yang masuk lewat halaman pemeliharaan sementara PLKK_MAINTENANCE_MODE=True. Sebuah uji harness memastikan bahwa pengunjung
   lain memang sedang diblokir selama alur itu berjalan, sehingga lulusnya alur membuktikan akses plkkmonitor.
"""

import re
import time
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import URLResolver, get_resolver, reverse

from apps.core import pemeliharaan
from apps.core.tests.test_pemeliharaan import ADMIN, HIDUP, JUDUL, MATI, TOKEN_CABANG, Dasar, izin, masuk_pemeliharaan, sidik, token_dari
from apps.export_pdf.models import ExportPDF
from apps.faskes import faskes_baru
from apps.kredensial import pemilik
from apps.kredensial.models import Kredensial
from apps.kredensial.tests.base import IDENTITAS_LENGKAP
from apps.monitoring.akses import KUNCI_AKTIVITAS, KUNCI_MASUK_PADA
from apps.monitoring.models import DraftDihapus, PercobaanLoginMonitoring
from apps.monitoring.tests.base import SANDI_UJI, akun
from apps.plkb.models import KredensialPLKB

# Daftar emas rute aplikasi yang dibuka untuk plkkmonitor selama pemeliharaan. Menambah namespace/rute baru ke URLconf TIDAK
# otomatis membukanya (default-deny): uji ini gagal sampai daftar ini dan apps.core.pemeliharaan.NAMESPACE_APLIKASI ditinjau.
RUTE_DIIZINKAN = frozenset({
    "aspek_lainnya:aspek_lainnya",
    "documents:ganti", "documents:konfirmasi", "documents:proses", "documents:unduh", "documents:upload",
    "documents:upload_bukti",
    "export_pdf:generate", "export_pdf:unduh", "export_pdf:unduh_ttd", "export_pdf:upload_ttd",
    "faskes:api_faskes", "faskes:api_kantor",
    "kredensial:baru", "kredensial:dashboard", "kredensial:detail", "kredensial:identitas", "kredensial:legalitas", "kredensial:review",
    "plkb:api_kantor", "plkb:baru", "plkb:detail", "plkb:formulir", "plkb:hasil", "plkb:pdf",
    "pratama:formulir", "pratama:hasil", "pratama:pdf", "pratama:simpan_rekap_sip", "pratama:upload_rekap_sip",
    "sarpras:sarpras",
    "sdm:baca_teks_rekap_sip", "sdm:gabung", "sdm:hapus", "sdm:kandidat", "sdm:keluarkan", "sdm:kembali_tahap_1", "sdm:pisah",
    "sdm:proses", "sdm:pulihkan", "sdm:review", "sdm:sdm", "sdm:simpan_rekap_sip", "sdm:tambah", "sdm:template_rekap_sip",
    "sdm:upload", "sdm:upload_rekap_sip",
})
# Rute yang SENGAJA tetap tertutup bagi plkkmonitor (bukan bagian dari izin pemeliharaan).
RUTE_DITOLAK_PENTING = frozenset({
    "kredensial:hapus", "faskes:daftar_klasifikasi", "faskes:klasifikasi", "accounts:masuk", "accounts:keluar",
    "accounts:google_mulai", "accounts:google_callback",
})
KONVERTER = {"int": "1", "uuid": "00000000-0000-0000-0000-000000000001", "slug": "izin-operasional", "str": "x", None: "x"}


def semua_rute():
    """[(nama url lengkap dengan namespace, path contoh)] untuk SEMUA rute di URLconf (rute baru ikut teruji)."""
    hasil = []

    def jalan(pola, awalan, ns):
        for p in pola:
            if isinstance(p, URLResolver):
                jalan(p.url_patterns, awalan + str(p.pattern), ns + [p.namespace] if p.namespace else ns)
            else:
                route = awalan + str(p.pattern)
                path = "/" + re.sub(r"<(?:(\w+):)?(\w+)>", lambda m: KONVERTER[m.group(1)], route)
                hasil.append((":".join(ns + [p.name or "?"]), path))

    jalan(get_resolver().url_patterns, "", [])
    return hasil


def hanya(*nama_uji):
    """Dekorator kelas: jalankan hanya uji bernama ini dari kelas induk (yang lain dinonaktifkan pada subkelas ini)."""

    def dekorator(kelas):
        for nama in dir(kelas):
            if nama.startswith("test_") and nama not in nama_uji:
                setattr(kelas, nama, None)
        return kelas

    return dekorator


class SebagaiAdminPemeliharaan:
    """Mixin: setelah setUp induk selesai, nyalakan pemeliharaan dan ganti sesi `self.client` menjadi plkkmonitor.

    Pengisian data awal oleh setUp induk berjalan normal (pemeliharaan belum hidup). Selanjutnya SEMUA request HTTP uji
    melewati middleware pemeliharaan yang nyata; hanya sesi plkkmonitor (masuk lewat halaman pemeliharaan) yang lolos.
    """

    def setUp(self):
        super().setUp()
        pengatur = override_settings(PLKK_MAINTENANCE_MODE=True)
        pengatur.enable()
        self.addCleanup(pengatur.disable)
        self.admin_pemeliharaan = akun(ADMIN)
        self.client.logout()
        self.client.cookies.pop("sessionid", None)
        respons = masuk_pemeliharaan(self.client)
        assert respons.status_code == 302 and respons.url == reverse("kredensial:dashboard"), respons.status_code

    def test_harness_pengunjung_lain_diblokir_dan_plkkmonitor_lolos(self):
        # Klien ini = plkkmonitor (lolos); pengunjung lain pada saat yang sama diblokir -> pemeliharaan sungguh hidup.
        self.assertEqual(self.client.get(reverse("kredensial:dashboard")).status_code, 200)
        for klien in (Client(), self._klien_akun_lain()):
            self.assertEqual(klien.get(reverse("kredensial:dashboard")).status_code, 503)
            self.assertEqual(klien.get(reverse("plkb:baru")).status_code, 503)

    def _klien_akun_lain(self):
        klien = Client()
        klien.force_login(akun("pemantau-harness"))
        return klien


# ---------------------------------------------------------------------------------------------------------------------
# 1. Uji langsung
# ---------------------------------------------------------------------------------------------------------------------

@override_settings(**HIDUP)
class AdminAplikasiTests(Dasar, TestCase):
    def masuk_admin(self, csrf=True):
        klien = Client(enforce_csrf_checks=csrf)
        r = masuk_pemeliharaan(klien)
        self.assertRedirects(r, reverse("kredensial:dashboard"), fetch_redirect_response=False)
        return klien

    @staticmethod
    def _prefiks():
        from django.conf import settings
        return settings.MONITORING_URL_PREFIKS

    def data_baru(self, **ubah):
        return {"wilayah": self.w_a.pk, "kantor": self.k_a2.pk, "faskes": self.rs_2.pk, "periode": 2027, **ubah}

    # --- login dan teks -------------------------------------------------------------------------------------------
    def test_masuk_lewat_pemeliharaan_mengarah_ke_halaman_utama_kredensialing(self):
        klien = Client(enforce_csrf_checks=True)
        r = masuk_pemeliharaan(klien)
        self.assertRedirects(r, "/", fetch_redirect_response=False)
        self.assertIn("no-store", r["Cache-Control"])
        r = klien.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, JUDUL)
        self.assertContains(r, "Buat Kredensial Baru")
        self.assertIn("Cookie", r["Vary"])
        # Membuka lagi halaman masuk saat sudah masuk -> langsung ke halaman utama (bukan Monitoring).
        self.assertRedirects(klien.get(reverse("pemeliharaan:masuk")), "/", fetch_redirect_response=False)

    def test_teks_pemeliharaan_untuk_administrator_kredensialing_plkk(self):
        r = self.client.get("/")
        self.assertContains(r, "Akses sementara hanya dibuka untuk Administrator Kredensialing PLKK.", status_code=503)
        self.assertNotContains(r, "Administrator Monitoring Nasional", status_code=503)
        r = self.client.get(reverse("pemeliharaan:masuk"))
        self.assertContains(r, "hanya Administrator Kredensialing PLKK yang dapat masuk")
        self.assertNotContains(r, "Administrator Monitoring Nasional")

    def test_halaman_pemeliharaan_akun_masuk_menawarkan_kedua_area(self):
        klien = self.masuk_admin()
        r = klien.get(reverse("pemeliharaan:halaman"))
        self.assertEqual(r.status_code, 503)
        self.assertContains(r, "Buka Kredensialing PLKK", status_code=503)
        self.assertContains(r, "Buka Monitoring Nasional", status_code=503)
        self.assertContains(r, ADMIN, status_code=503)

    def test_kegagalan_masuk_dan_pembatas_tidak_berubah(self):
        r = masuk_pemeliharaan(Client(), ADMIN, "sandi-salah")
        self.assertContains(r, "Username atau password salah")
        for _ in range(5):
            Client().post(reverse("pemeliharaan:masuk"), {"username": ADMIN, "password": "salah-salah"})
        self.assertEqual(masuk_pemeliharaan(Client()).status_code, 429)
        self.assertTrue(PercobaanLoginMonitoring.objects.exists())

    # --- satu akun, dua area --------------------------------------------------------------------------------------
    def test_satu_akun_membuka_aplikasi_dan_monitoring_nasional(self):
        klien = self.masuk_admin()
        for url in ("/", reverse("kredensial:baru"), reverse("plkb:baru"), reverse("faskes:api_kantor") + f"?wilayah={self.w_a.pk}",
                    reverse("monitoring:dashboard"), reverse("monitoring:kanwil", args=[self.w_a.pk])):
            with self.subTest(url=url):
                self.assertEqual(klien.get(url).status_code, 200)
        # Rute ekspor Monitoring tetap lolos middleware (keputusan izin/flag ada di view, bukan 503 pemeliharaan).
        for nama in ("monitoring:ekspor", "monitoring:ekspor_semua"):
            self.assertNotEqual(klien.get(reverse(nama)).status_code, 503, nama)
        token = klien.cookies["csrftoken"].value
        for nama in ("monitoring:ekspor_mulai", "monitoring:ekspor_semua_mulai"):
            r = klien.post(reverse(nama), {"csrfmiddlewaretoken": token}, HTTP_ACCEPT="application/json")
            self.assertNotEqual(r.status_code, 503, nama)

    def test_halaman_aplikasi_untuk_administrator_tidak_boleh_di_cache(self):
        klien = self.masuk_admin()
        for url in ("/", reverse("kredensial:baru"), reverse("plkb:baru")):
            r = klien.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertIn("no-store", r["Cache-Control"], url)
            self.assertIn("Cookie", r["Vary"], url)

    def test_nav_dan_banner_untuk_sesi_administrator(self):
        r = self.masuk_admin().get("/")
        self.assertContains(r, "MODE PEMELIHARAAN")
        self.assertContains(r, f'href="{reverse("monitoring:dashboard")}"')
        self.assertContains(r, f'action="{reverse("pemeliharaan:keluar")}"')
        self.assertNotContains(r, reverse("accounts:keluar"))  # tombol Keluar Google (/akun/) tertutup selama pemeliharaan
        self.assertContains(r, ADMIN)

    def test_nav_dan_banner_tidak_muncul_saat_pemeliharaan_mati(self):
        with override_settings(**MATI):
            klien = Client()
            klien.force_login(get_user_model().objects.get(username=ADMIN))
            self.assertNotContains(klien.get("/"), "MODE PEMELIHARAAN")
            self.assertNotContains(Client().get("/"), "MODE PEMELIHARAAN")

    def test_keluar_dari_halaman_aplikasi(self):
        klien = self.masuk_admin()
        halaman = klien.get("/")
        self.assertEqual(klien.post(reverse("pemeliharaan:keluar")).status_code, 403)  # tanpa CSRF
        r = klien.post(reverse("pemeliharaan:keluar"), {"csrfmiddlewaretoken": token_dari(halaman)})
        self.assertRedirects(r, reverse("pemeliharaan:halaman"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", klien.session)
        self.assertEqual(klien.get("/").status_code, 503)
        self.assertEqual(klien.get(reverse("monitoring:dashboard")).status_code, 503)

    # --- alur RS / Faskes Baru lewat HTTP nyata, kepemilikan per browser, aktor audit ------------------------------
    def test_membuat_dan_mengisi_formulir_rs_dengan_kepemilikan_dan_audit(self):
        klien = self.masuk_admin()
        self.assertEqual(klien.post(reverse("kredensial:baru"), self.data_baru()).status_code, 403)  # CSRF tetap ditegakkan
        self.assertFalse(Kredensial.objects.filter(faskes=self.rs_2).exists())
        token = token_dari(klien.get(reverse("kredensial:baru")))
        r = klien.post(reverse("kredensial:baru"), {**self.data_baru(), "csrfmiddlewaretoken": token})
        draf = Kredensial.objects.get(faskes=self.rs_2, periode=2027)
        self.assertRedirects(r, reverse("kredensial:identitas", args=[draf.pk]), fetch_redirect_response=False)
        self.assertTrue(r.cookies[pemilik.NAMA_COOKIE]["httponly"])
        self.assertEqual(draf.dibuat_oleh.get_username(), ADMIN)  # aktor audit = akun yang login
        self.assertEqual(draf.pemilik_browser, pemilik.hash_token(klien.cookies[pemilik.NAMA_COOKIE].value))
        url = reverse("kredensial:identitas", args=[draf.pk])
        self.assertEqual(klien.get(url).status_code, 200)
        token = token_dari(klien.get(url))
        r = klien.post(url, {"aksi": "simpan_lanjut", "csrfmiddlewaretoken": token, **IDENTITAS_LENGKAP})
        self.assertEqual(r.status_code, 302)
        # Simpan otomatis (fetch JSON) diteruskan ke view, bukan dijawab 503 pemeliharaan.
        r = klien.post(url, {"aksi": "simpan", "csrfmiddlewaretoken": token, **IDENTITAS_LENGKAP}, HTTP_X_REQUESTED_WITH="XMLHttpRequest",
                       HTTP_ACCEPT="application/json")
        self.assertIn(r.status_code, (200, 302))
        for nama in ("legalitas", "review"):
            self.assertEqual(klien.get(reverse(f"kredensial:{nama}", args=[draf.pk])).status_code, 200, nama)
        for nama in ("sdm:sdm", "sarpras:sarpras", "aspek_lainnya:aspek_lainnya"):
            self.assertEqual(klien.get(reverse(nama, args=[draf.pk])).status_code, 200, nama)

    def test_faskes_baru_manual_dan_plkb_dibuat_lewat_http(self):
        klien = self.masuk_admin(csrf=False)
        with override_settings(**_faskes_baru.PRODUCTION):  # tiga saklar Pratama/routing + FASKES_BARU_AKTIF seperti Production
            r = klien.post(reverse("kredensial:baru"), {
                "wilayah": self.w_b.pk, "kantor": self.k_b1.pk, "faskes": faskes_baru.NILAI_PILIHAN, "periode": 2027,
                "nama_faskes_baru": "Klinik Pemeliharaan Sintetis", "jenis_faskes_baru": "KLINIK", "formulir_faskes_baru": "PRATAMA",
            })
            self.assertEqual(r.status_code, 302)
            k = Kredensial.objects.get(dasar_formulir="FASKES_BARU")
            self.assertEqual(klien.get(reverse("pratama:formulir", args=[k.pk])).status_code, 200)
        r = klien.post(reverse("plkb:baru"), {"wilayah": self.w_a.pk, "kantor": self.k_a1.pk, "nama": "PLKB Pemeliharaan", "periode": 2027})
        baru = KredensialPLKB.objects.get(nama="PLKB Pemeliharaan")
        self.assertRedirects(r, reverse("plkb:formulir", args=[baru.pk]), fetch_redirect_response=False)
        self.assertEqual(klien.get(reverse("plkb:formulir", args=[baru.pk])).status_code, 200)

    def test_kepemilikan_per_browser_tetap_memisahkan_pengajuan(self):
        klien = self.masuk_admin(csrf=False)
        klien.post(reverse("kredensial:baru"), self.data_baru())
        draf = Kredensial.objects.get(faskes=self.rs_2, periode=2027)
        # Pengunjung lain (anonim, atau cookie pemilik cabang) tetap diblokir pemeliharaan.
        lain = Client()
        lain.cookies[pemilik.NAMA_COOKIE] = TOKEN_CABANG
        self.assertEqual(lain.get(reverse("kredensial:detail", args=[draf.pk])).status_code, 503)
        # Setelah pemeliharaan selesai, pemisahan per browser tetap berlaku: browser lain 404, browser plkkmonitor boleh.
        with override_settings(**MATI):
            self.assertEqual(lain.get(reverse("kredensial:detail", args=[draf.pk])).status_code, 404)
            self.assertIn(klien.get(reverse("kredensial:detail", args=[draf.pk])).status_code, (200, 302))

    # --- rute: daftar emas dan rute terlarang ---------------------------------------------------------------------
    def test_rute_aplikasi_sesuai_daftar_emas(self):
        rute = semua_rute()
        self.assertGreater(len(rute), 50)
        dibuka = {nama for nama, path in rute if pemeliharaan.rute_aplikasi_diizinkan(path)}
        self.assertEqual(dibuka, RUTE_DIIZINKAN, "Daftar rute aplikasi yang dibuka berubah: tinjau izin pemeliharaan dan daftar emas.")
        ditutup = {nama for nama, path in rute if not pemeliharaan.rute_aplikasi_diizinkan(path)}
        self.assertTrue(RUTE_DITOLAK_PENTING <= ditutup, RUTE_DITOLAK_PENTING - ditutup)
        # Tidak ada rute Monitoring/pemeliharaan yang lolos lewat jalur aplikasi (aturannya terpisah dan lebih ketat).
        self.assertFalse({n for n in dibuka if n.startswith(("monitoring:", "pemeliharaan:", "accounts:"))})

    def test_rute_terlarang_tetap_503_untuk_plkkmonitor_dan_tidak_mengubah_data(self):
        klien = self.masuk_admin(csrf=False)
        klien.post(reverse("kredensial:baru"), self.data_baru())
        draf = Kredensial.objects.get(faskes=self.rs_2, periode=2027)
        awal = sidik(self)
        terlarang = [
            ("get", reverse("kredensial:hapus", args=[draf.pk])), ("post", reverse("kredensial:hapus", args=[draf.pk])),
            ("get", reverse("faskes:daftar_klasifikasi")), ("get", reverse("faskes:klasifikasi", args=[self.rs_1.pk])),
            ("post", reverse("faskes:klasifikasi", args=[self.rs_1.pk])),
            ("get", reverse("accounts:masuk")), ("get", reverse("accounts:google_mulai")), ("post", reverse("accounts:keluar")),
            ("get", "/admin/"), ("get", "/admin/login/"), ("get", "/tidak-ada/"), ("get", "/static/../kredensial/baru/"),
            ("post", reverse("monitoring:draft_hapus", args=["kredensial", str(draf.pk)])),
            ("post", reverse("monitoring:draft_pulihkan", args=["kredensial", str(draf.pk)])),
        ]
        for metode, url in terlarang:
            with self.subTest(url=url, metode=metode):
                self.assertEqual(getattr(klien, metode)(url, {"konfirmasi": "on"} if metode == "post" else {}).status_code, 503)
        self.assertTrue(Kredensial.objects.filter(pk=draf.pk).exists())
        self.assertFalse(DraftDihapus.objects.exists())
        self.assertEqual(sidik(self)[1:], awal[1:])  # PLKB/dokumen/draft-dihapus/akun/izin tidak berubah (Kredensial memang bertambah)

    def test_plkkmonitor_tidak_menjadi_superuser_dan_tidak_mendapat_izin_baru(self):
        user = get_user_model().objects.get(username=ADMIN)
        izin_awal = sorted(user.user_permissions.values_list("codename", flat=True))
        jumlah_akun = get_user_model().objects.count()
        klien = self.masuk_admin(csrf=False)
        klien.post(reverse("kredensial:baru"), self.data_baru())
        klien.get(reverse("plkb:baru"))
        user.refresh_from_db()
        self.assertEqual((user.is_superuser, user.is_staff, user.is_active), (False, False, True))
        self.assertEqual(sorted(user.user_permissions.values_list("codename", flat=True)), izin_awal)
        self.assertEqual(get_user_model().objects.count(), jumlah_akun)
        self.assertFalse(user.has_perm("kredensial.delete_kredensial"))
        self.assertEqual(pemeliharaan.settings.PLKK_MAINTENANCE_AKUN, ("plkkmonitor",))

    # --- pengguna lain tetap diblokir -----------------------------------------------------------------------------
    def test_semua_pengguna_selain_plkkmonitor_tetap_diblokir_di_aplikasi(self):
        User = get_user_model()
        superuser = User.objects.create_superuser("admin-uji", password=SANDI_UJI)
        superuser.user_permissions.add(izin("akses_monitoring"))
        nonaktif = akun("plkkmonitor-x", is_active=False)
        calon = [
            self.monitor_lain, superuser, nonaktif, akun("PLKKMONITOR"), akun("plkkmonitor2"), akun("xplkkmonitor"),
            akun("tanpa-izin-x", izin=False),
        ]
        tanpa_izin = akun("plkkmonitor-tanpa-izin", izin=False)  # username mirip, tetapi bukan allowlist
        calon.append(tanpa_izin)
        awal = sidik(self)
        for user in calon:
            klien = Client()
            klien.force_login(user)
            for metode, url in (("get", "/"), ("get", reverse("kredensial:baru")), ("post", reverse("kredensial:baru")),
                                ("post", reverse("plkb:baru")), ("get", reverse("monitoring:dashboard")), ("get", reverse("export_pdf:unduh", args=[1, 1]))):
                with self.subTest(akun=user.get_username(), url=url):
                    r = getattr(klien, metode)(url, self.data_baru() if metode == "post" else {})
                    self.assertEqual(r.status_code, 503)
        # Klien JSON (simpan otomatis) pun ditolak dengan galat PEMELIHARAAN, view tidak dijalankan.
        klien = Client()
        klien.force_login(self.monitor_lain)
        r = klien.post(reverse("kredensial:identitas", args=[self.rs_cabang.pk]), {"aksi": "simpan"}, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertPemeliharaan(r, json=True)
        self.assertEqual(sidik(self), awal)

    def test_plkkmonitor_tanpa_izin_eksplisit_nonaktif_atau_superuser_tanpa_izin_ditolak(self):
        user = get_user_model().objects.get(username=ADMIN)
        klien = self.masuk_admin()
        self.assertEqual(klien.get("/").status_code, 200)
        user.user_permissions.remove(izin("akses_monitoring"))
        self.assertEqual(klien.get("/").status_code, 503)  # izin dicabut -> sesi yang sama langsung ditolak
        user.user_permissions.add(izin("akses_monitoring"))
        self.assertEqual(klien.get("/").status_code, 200)
        get_user_model().objects.filter(pk=user.pk).update(is_active=False)
        self.assertEqual(klien.get("/").status_code, 503)

    def test_sesi_lama_sebelum_pemeliharaan_tidak_membuka_aplikasi(self):
        with override_settings(**MATI):
            lama = Client()
            lama.force_login(self.monitor_lain)
            self.assertEqual(lama.get("/").status_code, 200)
        self.assertEqual(lama.get("/").status_code, 503)

    # --- sesi -----------------------------------------------------------------------------------------------------
    def test_aktivitas_aplikasi_menyegarkan_jam_diam_monitoring_paling_sering_sekali_per_menit(self):
        klien = self.masuk_admin()
        sesi = klien.session
        sesi[KUNCI_AKTIVITAS] = time.time() - 600
        sesi.save()
        sebelum = klien.session[KUNCI_AKTIVITAS]
        klien.get("/")
        setelah = klien.session[KUNCI_AKTIVITAS]
        self.assertGreater(setelah, sebelum + 500)  # disegarkan
        klien.get("/")
        self.assertEqual(klien.session[KUNCI_AKTIVITAS], setelah)  # < 60 detik: tidak menulis sesi lagi

    def kedaluwarsakan(self, klien, *, diam=None, masuk_pada=None):
        sesi = klien.session
        if diam is not None:
            sesi[KUNCI_AKTIVITAS] = time.time() - diam
        if masuk_pada is not None:
            sesi[KUNCI_MASUK_PADA] = time.time() - masuk_pada
        sesi.save()

    def test_sesi_melewati_batas_diam_tidak_memberi_akses_aplikasi(self):
        klien = self.masuk_admin(csrf=False)
        self.kedaluwarsakan(klien, diam=31 * 60)  # lewat MONITORING_IDLE_MENIT (30)
        jumlah = Kredensial.objects.count()
        r = klien.post(reverse("kredensial:baru"), self.data_baru())  # request pertama setelah sesi habis: ditolak, view tidak jalan
        self.assertPemeliharaan(r)
        self.assertContains(r, "Sesi administrator berakhir", status_code=503)
        self.assertEqual(Kredensial.objects.count(), jumlah)
        self.assertNotIn("_auth_user_id", klien.session)  # sesi dihapus di server
        for url in ("/", reverse("kredensial:baru"), reverse("plkb:baru")):
            self.assertPemeliharaan(klien.get(url))  # tetap tertutup sampai masuk ulang
        self.assertEqual(Kredensial.objects.count(), jumlah)

    def test_sesi_melewati_batas_mutlak_tidak_memberi_akses_aplikasi(self):
        klien = self.masuk_admin()
        self.kedaluwarsakan(klien, masuk_pada=9 * 3600)  # lewat MONITORING_SESI_MAKS_JAM (8)
        r = klien.get("/")
        self.assertPemeliharaan(r)
        self.assertContains(r, "Sesi administrator berakhir", status_code=503)

    def test_sesi_tanpa_penanda_waktu_tidak_memberi_akses_aplikasi(self):
        klien = Client()
        klien.force_login(get_user_model().objects.get(username=ADMIN))  # tidak lewat mulai_sesi: tanpa penanda
        r = klien.get("/")
        self.assertPemeliharaan(r)
        self.assertContains(r, "Sesi administrator berakhir", status_code=503)

    def test_sesi_berakhir_klien_json_mendapat_penanda_sesi_dan_view_tidak_jalan(self):
        klien = self.masuk_admin(csrf=False)
        self.kedaluwarsakan(klien, diam=31 * 60)
        awal = sidik(self)
        r = klien.post(reverse("kredensial:identitas", args=[self.rs_cabang.pk]), {"aksi": "simpan", "plkk-alamat": "x"},
                       HTTP_X_REQUESTED_WITH="XMLHttpRequest", HTTP_ACCEPT="application/json")
        self.assertPemeliharaan(r, json=True)
        self.assertEqual(r.json()["sesi"], "BERAKHIR")
        self.assertEqual(sidik(self), awal)

    def test_monitoring_tetap_meminta_masuk_ulang_pada_sesi_berakhir(self):
        klien = self.masuk_admin()
        self.kedaluwarsakan(klien, diam=31 * 60)
        r = klien.get(reverse("monitoring:dashboard"))
        self.assertRedirects(r, reverse("monitoring:masuk"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", klien.session)

    def test_masuk_ulang_kembali_ke_halaman_asal(self):
        klien = Client(enforce_csrf_checks=True)
        masuk_pemeliharaan(klien)
        url = reverse("kredensial:identitas", args=[self.rs_cabang.pk])
        self.kedaluwarsakan(klien, diam=31 * 60)
        r = klien.get(url)
        self.assertContains(r, f'href="{reverse("pemeliharaan:masuk")}?next={url}"', status_code=503)
        # Halaman masuk membawa tujuan sebagai kolom tersembunyi, dan setelah masuk pengguna kembali ke halaman itu.
        halaman = klien.get(f'{reverse("pemeliharaan:masuk")}?next={url}')
        self.assertContains(halaman, f'name="next" value="{url}"')
        r = klien.post(reverse("pemeliharaan:masuk"), {"csrfmiddlewaretoken": token_dari(halaman), "username": ADMIN, "password": SANDI_UJI, "next": url})
        self.assertRedirects(r, url, fetch_redirect_response=False)
        self.assertEqual(klien.get(url).status_code, 404)  # ownership per browser tetap berlaku (bukan milik browser ini)

    def test_masuk_ulang_dari_post_memakai_referer_halaman_bukan_url_aksi(self):
        klien = self.masuk_admin(csrf=False)
        self.kedaluwarsakan(klien, diam=31 * 60)
        halaman = reverse("sdm:sdm", args=[self.rs_cabang.pk])
        aksi = reverse("sdm:simpan_rekap_sip", args=[self.rs_cabang.pk])
        r = klien.post(aksi, {"aksi": "simpan"}, HTTP_REFERER=f"http://testserver{halaman}")
        self.assertContains(r, f'href="{reverse("pemeliharaan:masuk")}?next={halaman}"', status_code=503)
        # Referer lintas-situs atau tanpa Referer: tidak ada tujuan (halaman utama).
        klien2 = self.masuk_admin(csrf=False)
        self.kedaluwarsakan(klien2, diam=31 * 60)
        r = klien2.post(aksi, {"aksi": "simpan"}, HTTP_REFERER="https://evil.example/kredensial/1/")
        self.assertNotContains(r, "next=", status_code=503)
        self.assertContains(r, f'href="{reverse("pemeliharaan:masuk")}"', status_code=503)

    def test_tujuan_setelah_masuk_hanya_rute_aplikasi_sehost(self):
        pk = self.rs_cabang.pk
        sah = ["/", f"/kredensial/{pk}/identitas/", f"/kredensial/{pk}/sdm/", "/plkb/baru/", f"/kredensial/{pk}/identitas/?x=1"]
        tolak = ["", "https://evil.example/", "//evil.example/x", "/\\evil.example/", "javascript:alert(1)", "http://testserver/kredensial/baru/",
                 f"/{self._prefiks()}/", f"/{self._prefiks()}/masuk/", f"/kredensial/{pk}/hapus/", "/akun/masuk/", "/admin/", "/pemeliharaan/ping/",
                 "/kredensial/../kredensial/baru/", f"/kredensial/{pk}/identitas/%2e%2e/", "/tidak-ada/", "/" + "a" * 400, "  "]
        for nilai in sah:
            with self.subTest(sah=nilai):
                request = RequestFactory().get("/pemeliharaan/masuk/", {"next": nilai})
                self.assertEqual(pemeliharaan._tujuan_setelah_masuk(request), nilai)
        for nilai in tolak:
            with self.subTest(tolak=nilai):
                request = RequestFactory().get("/pemeliharaan/masuk/", {"next": nilai})
                self.assertEqual(pemeliharaan._tujuan_setelah_masuk(request), "/")
                request = RequestFactory().post("/pemeliharaan/masuk/", {"next": nilai})
                self.assertEqual(pemeliharaan._tujuan_setelah_masuk(request), "/")

    def test_masuk_dengan_next_berbahaya_tetap_ke_halaman_utama(self):
        for nilai in ("https://evil.example/", "//evil.example/", f"/{self._prefiks()}/", "/kredensial/1/hapus/"):
            with self.subTest(next=nilai):
                PercobaanLoginMonitoring.objects.all().delete()
                klien = Client()
                token = token_dari(klien.get(reverse("pemeliharaan:masuk")))
                r = klien.post(reverse("pemeliharaan:masuk"), {"csrfmiddlewaretoken": token, "username": ADMIN, "password": SANDI_UJI, "next": nilai})
                self.assertRedirects(r, "/", fetch_redirect_response=False)
        halaman = Client().get(f'{reverse("pemeliharaan:masuk")}?next=https://evil.example/')
        self.assertNotContains(halaman, "evil.example")
        self.assertNotContains(halaman, 'name="next"')

    def test_tautan_masuk_pengunjung_biasa_tidak_membocorkan_awalan_monitoring(self):
        r = Client().get("/kredensial/baru/")
        self.assertContains(r, f'href="{reverse("pemeliharaan:masuk")}?next=/kredensial/baru/"', status_code=503)
        r = Client().get(f"/{self._prefiks()}/")
        self.assertNotContains(r, "next=", status_code=503)
        self.assertNotContains(r, self._prefiks(), status_code=503)

    def test_halaman_503_rute_aplikasi_memuat_penanda_pemulihan_isian_tetapi_bukan_rute_lain(self):
        """Sesi yang hilang di server membuat request anonim: halaman 503 rute aplikasi tetap menandai salinan isian untuk dipulihkan."""
        for url in ("/", reverse("kredensial:baru"), reverse("kredensial:identitas", args=[self.rs_cabang.pk])):
            with self.subTest(url=url):
                r = Client().get(url)
                self.assertContains(r, 'id="info-pulih"', status_code=503)
                self.assertContains(r, "plkk_isian:", status_code=503)
        r = Client().post(reverse("kredensial:identitas", args=[self.rs_cabang.pk]), {"aksi": "simpan"})
        self.assertContains(r, 'id="info-pulih"', status_code=503)
        for url in (f"/{self._prefiks()}/", "/tidak-ada/", "/akun/masuk/", "/pemeliharaan/"):
            with self.subTest(url=url):
                self.assertNotContains(Client().get(url), "info-pulih", status_code=503)

    def test_halaman_monitoring_punya_tautan_kembali_ke_aplikasi_hanya_untuk_sesi_administrator(self):
        self.admin.user_permissions.add(izin("ekspor_nasional"))  # seperti akun plkkmonitor di Production
        klien = self.masuk_admin()
        for url in (reverse("monitoring:dashboard"), reverse("monitoring:kanwil", args=[self.w_a.pk]),
                    reverse("monitoring:cabang", args=[self.w_a.pk, self.k_a1.pk]), reverse("monitoring:ekspor_semua"),
                    reverse("monitoring:ekspor")):
            with self.subTest(url=url), override_settings(MONITORING_EKSPOR_AKTIF=True):
                r = klien.get(url)
                self.assertEqual(r.status_code, 200)
                self.assertContains(r, f'href="{reverse("kredensial:dashboard")}"')
                self.assertContains(r, f'href="{reverse("kredensial:baru")}"')
                self.assertContains(r, "Kredensialing PLKK</a>")
        # Tautan itu benar-benar membawa kembali ke aplikasi dengan sesi yang sama.
        self.assertEqual(klien.get(reverse("kredensial:baru")).status_code, 200)

    def test_tautan_kembali_tidak_muncul_di_luar_sesi_administrator_sah(self):
        # Sesi berakhir: halaman masuk Monitoring tidak menautkan aplikasi.
        klien = self.masuk_admin()
        self.kedaluwarsakan(klien, diam=31 * 60)
        r = klien.get(reverse("monitoring:dashboard"))
        self.assertRedirects(r, reverse("monitoring:masuk"), fetch_redirect_response=False)
        self.assertNotContains(klien.get(reverse("monitoring:masuk")), reverse("kredensial:baru"))
        # Pemeliharaan mati: Monitoring tetap mandiri (tanpa tautan ke situs publik), walau akunnya plkkmonitor.
        with override_settings(**MATI):
            lain = Client()
            lain.force_login(get_user_model().objects.get(username=ADMIN))
            sesi = lain.session
            sesi[KUNCI_MASUK_PADA] = sesi[KUNCI_AKTIVITAS] = time.time()
            sesi.save()
            r = lain.get(reverse("monitoring:dashboard"))
            self.assertEqual(r.status_code, 200)
            self.assertNotContains(r, reverse("kredensial:baru"))
            self.assertNotContains(r, "Kredensialing PLKK</a>")
        # Akun Monitoring lain (bukan allowlist) tidak pernah mendapat tautan dan tetap 503 selama pemeliharaan.
        lain = Client()
        lain.force_login(self.monitor_lain)
        self.assertPemeliharaan(lain.get(reverse("monitoring:dashboard")))

    def test_context_processor_tahan_request_tanpa_sesi(self):
        """Request sintetis (RequestFactory) tanpa atribut session tidak boleh membuat render halaman gagal."""
        from apps.core.context import pemeliharaan_admin

        request = RequestFactory().get("/")
        request.user = get_user_model().objects.get(username=ADMIN)
        self.assertFalse(pemeliharaan_admin(request)["pemeliharaan_tautan_aplikasi"])
        request.user = None
        self.assertFalse(pemeliharaan_admin(request)["pemeliharaan_tautan_aplikasi"])
        self.assertFalse(pemeliharaan_admin(RequestFactory().get("/"))["pemeliharaan_admin"])

    # --- ping (jaga sesi selama pengguna aktif) ---------------------------------------------------------------------
    def test_ping_menyegarkan_jam_diam_hanya_untuk_sesi_sah(self):
        klien = self.masuk_admin()
        self.kedaluwarsakan(klien, diam=20 * 60)
        r = klien.post(reverse("pemeliharaan:ping"), HTTP_X_CSRFTOKEN=klien.cookies["csrftoken"].value)
        self.assertEqual((r.status_code, r.json()), (200, {"ok": True}))
        self.assertIn("no-store", r["Cache-Control"])
        self.assertLess(time.time() - klien.session[KUNCI_AKTIVITAS], 5)
        self.assertEqual(klien.get("/").status_code, 200)

    def test_ping_pada_sesi_berakhir_atau_tanpa_sesi_401_dan_logout(self):
        klien = self.masuk_admin()
        token = klien.cookies["csrftoken"].value
        self.kedaluwarsakan(klien, diam=31 * 60)
        r = klien.post(reverse("pemeliharaan:ping"), HTTP_X_CSRFTOKEN=token)
        self.assertEqual((r.status_code, r.json()["galat"]), (401, "SESI_BERAKHIR"))
        self.assertNotIn("_auth_user_id", klien.session)
        self.assertEqual(klien.get("/").status_code, 503)
        # Tanpa sesi sama sekali, dan akun non-allowlist: 401 yang sama (tidak membocorkan apa pun).
        anonim = Client(enforce_csrf_checks=True)
        anonim.get(reverse("pemeliharaan:masuk"))
        r = anonim.post(reverse("pemeliharaan:ping"), HTTP_X_CSRFTOKEN=anonim.cookies["csrftoken"].value)
        self.assertEqual(r.status_code, 401)
        lain = Client()
        lain.force_login(self.monitor_lain)
        self.assertEqual(lain.post(reverse("pemeliharaan:ping")).status_code, 401)

    def test_ping_wajib_post_ber_csrf_dan_tidak_ada_saat_pemeliharaan_mati(self):
        klien = self.masuk_admin()
        self.assertEqual(klien.get(reverse("pemeliharaan:ping")).status_code, 405)
        self.assertEqual(klien.post(reverse("pemeliharaan:ping")).status_code, 403)  # tanpa token CSRF
        with override_settings(**MATI):
            self.assertEqual(Client().post(reverse("pemeliharaan:ping")).status_code, 404)

    def test_skrip_sesi_dan_jeda_ping_hanya_untuk_halaman_administrator(self):
        klien = self.masuk_admin()
        r = klien.get("/")
        self.assertContains(r, "js/pemeliharaan_sesi.js")
        self.assertContains(r, f'data-ping="{reverse("pemeliharaan:ping")}"')
        self.assertContains(r, 'data-interval="300"')  # sepertiga batas diam 30 menit, dibatasi 300 detik
        with override_settings(MONITORING_IDLE_MENIT=1):
            self.assertContains(klien.get("/"), 'data-interval="20"')
        with override_settings(**MATI):
            self.assertNotContains(Client().get("/"), "pemeliharaan_sesi.js")

    def test_middleware_menolak_path_tidak_kanonik_walau_plkkmonitor(self):
        """PATH_INFO tanpa decode (perilaku Vercel) dan segmen `.`/`..`/`//` ditolak walau pemakainya plkkmonitor sah."""
        lewat = []
        mw = pemeliharaan.PemeliharaanMiddleware(lambda request: lewat.append(request.path_info))
        user = get_user_model().objects.get(username=ADMIN)
        for path in ("/kredensial/baru/..%2f", "/%6bredensial/baru/", "/kredensial//baru/", "/kredensial/./baru/", "//kredensial/baru/",
                     "/kredensial/baru/../baru/", "/kredensial/1/hapus/%2e%2e/", "/plkb/baru%2f"):
            with self.subTest(path=path):
                request = RequestFactory().get("/")
                request.path_info = request.path = path
                request.user = user
                self.assertEqual(mw(request).status_code, 503)
        self.assertEqual(lewat, [])


@override_settings(**MATI)
class AdminAplikasiSaklarMatiTests(Dasar, TestCase):
    def test_saklar_mati_tidak_ada_perubahan_perilaku(self):
        self.assertEqual(Client().get("/").status_code, 200)
        self.assertEqual(self.client.get(reverse("pemeliharaan:masuk")).status_code, 404)
        klien = Client()
        klien.force_login(self.monitor_lain)
        self.assertEqual(klien.get(reverse("kredensial:baru")).status_code, 200)
        self.assertEqual(Client().get("/sehat/").json(), {"status": "ok"})


# ---------------------------------------------------------------------------------------------------------------------
# 2. Alur nyata yang sudah ada, dijalankan sebagai plkkmonitor selama pemeliharaan hidup
# ---------------------------------------------------------------------------------------------------------------------

# Modul uji diimpor SEBAGAI MODUL (bukan nama kelas) agar runner tidak menjalankan ulang kelas aslinya dari berkas ini.
from apps.documents.tests import test_views as _dokumen_views  # noqa: E402
from apps.export_pdf.tests import test_export as _export  # noqa: E402
from apps.kredensial.tests import test_faskes_baru as _faskes_baru  # noqa: E402
from apps.plkb.tests import test_workflow as _plkb  # noqa: E402
from apps.pratama.tests import test_dokumen as _pratama_dokumen  # noqa: E402
from apps.pratama.tests import test_pdf as _pratama_pdf  # noqa: E402


@hanya("test_upload_pdf_valid_lalu_ekstraksi_dan_tampil_untuk_review", "test_upload_jpg_dan_png_valid", "test_upload_ulang_menyimpan_histori")
class RsUnggahLampiranSebagaiAdmin(SebagaiAdminPemeliharaan, _dokumen_views.UploadViewTests):
    """Unggah lampiran RS (PDF/JPG/PNG, ekstraksi, upload ulang) oleh plkkmonitor selama pemeliharaan."""


@hanya("test_review_siap_membuat_export", "test_status_kredensial_mengikuti_dokumen_akhir")
class RsExportPdfSebagaiAdmin(SebagaiAdminPemeliharaan, _export.KesiapanExportTests):
    """Isi lengkap lewat halaman RS + Export PDF resmi + unggah PDF bertanda tangan oleh plkkmonitor."""


@hanya("test_export_pertama_v1", "test_export_kedua_v2_dan_v1_tetap")
class RsExportVersiSebagaiAdmin(SebagaiAdminPemeliharaan, _export.VersiExportTests):
    """Export ulang (versi baru) dan unduh versi lama oleh plkkmonitor."""


@hanya("test_pratama_klinik_sampai_pdf", "test_rumah_sakit_dengan_formulir_pratama_sampai_pdf",
       "test_rs_simpan_buka_kembali_dan_formulir_tidak_berubah")
class FaskesBaruSebagaiAdmin(SebagaiAdminPemeliharaan, _faskes_baru.AlurBEndToEndTests):
    """Faskes Baru (manual): buat, isi, simpan, buka kembali, hasil, Export PDF oleh plkkmonitor."""


@hanya("test_simpan_otomatis_kembali_ke_formulir_tanpa_pesan", "test_alur_lengkap_dengan_dokumen_sampai_pdf_berlampiran")
class PratamaDokumenSebagaiAdmin(SebagaiAdminPemeliharaan, _pratama_dokumen.DokumenPratamaTests):
    """Pratama: simpan otomatis, unggah lampiran (izin, SIP, NPWP, BPJS), rekap SIP, hasil, PDF berlampiran oleh plkkmonitor."""


@hanya("test_klinik_dan_puskesmas_alur_lengkap_sampai_pdf")
class PratamaPdfSebagaiAdmin(SebagaiAdminPemeliharaan, _pratama_pdf.PdfPratamaTests):
    """Pratama (Klinik/Puskesmas): Buat Draft -> formulir -> hasil -> Export PDF oleh plkkmonitor."""


@hanya("test_nav_order_and_manual_creation_fields")
class PlkbBuatSebagaiAdmin(SebagaiAdminPemeliharaan, _plkb.CreationTests):
    """PLKB: halaman buat + pembuatan manual (alur lain PLKB lewat PlkbPdfSebagaiAdmin)."""


@hanya("test_all_pdf_pages_are_monochrome", "test_multipage_address_preserves_text_and_signatures_together")
class PlkbPdfSebagaiAdmin(SebagaiAdminPemeliharaan, _plkb.WorkflowTests):
    """PLKB: isi lengkap -> Export PDF individual oleh plkkmonitor."""
