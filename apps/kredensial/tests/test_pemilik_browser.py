"""Kredensial per browser (mode demo tanpa login, KREDENSIAL_PER_BROWSER_AKTIF). Beberapa Client = beberapa browser. Data fiktif."""

import re

from django.test import Client, TestCase, override_settings
from django.urls import URLResolver, get_resolver, reverse

from apps.faskes import faskes_baru
from apps.faskes.models import Faskes, JenisFaskes, KantorCabang, Wilayah
from apps.kredensial import pemilik, services
from apps.kredensial.models import IdentitasPLKK, Kredensial
from apps.kredensial.tests.base import IDENTITAS_LENGKAP

PRODUCTION = dict(
    KLASIFIKASI_FASKES_AKTIF=True, FORMULIR_PRATAMA_AKTIF=True, ROUTING_NAMA_FASKES_AKTIF=True, AUTH_WAJIB=False,
    FASKES_BARU_AKTIF=True,
)
PER_BROWSER = dict(PRODUCTION, KREDENSIAL_PER_BROWSER_AKTIF=True)


def rute_kredensial():
    """(nama url, route) untuk SEMUA route di bawah kredensial/<int:pk>/, dibaca dari URLconf (route baru ikut teruji)."""
    hasil = []

    def jalan(pola, awalan, ns):
        for p in pola:
            if isinstance(p, URLResolver):
                jalan(p.url_patterns, awalan + str(p.pattern), ns + [p.namespace] if p.namespace else ns)
            elif p.name and (awalan + str(p.pattern)).startswith(pemilik.PREFIKS_ROUTE):
                hasil.append((":".join(ns + [p.name]), awalan + str(p.pattern)))

    jalan(get_resolver().url_patterns, "", [])
    return hasil


def url_untuk(nama, route, pk):
    kwargs = {}
    for konverter, arg in re.findall(r"<(?:(\w+):)?(\w+)>", route):
        kwargs[arg] = pk if arg == "pk" else ("izin-operasional" if konverter == "slug" else 1)
    return reverse(nama, kwargs=kwargs)


class PemilikBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.w = Wilayah.objects.create(nama="WILAYAH SINTETIS")
        cls.kantor = KantorCabang.objects.create(wilayah=cls.w, nama="KANTOR SINTETIS")

        def f(kode, nama, jenis=JenisFaskes.BELUM_DIVERIFIKASI):
            return Faskes.objects.create(wilayah=cls.w, kantor=cls.kantor, kode_faskes=kode, nama_faskes=nama, jenis_faskes=jenis)

        cls.rs = f("SIN-0001", "RS SINTETIS ALFA", JenisFaskes.RUMAH_SAKIT)
        cls.klinik = f("SIN-0002", "KLINIK SINTETIS BETA", JenisFaskes.KLINIK)
        cls.rsud = f("SIN-0003", "RSUD SINTETIS KOTA")  # belum diverifikasi: routing nama -> RS
        cls.klinik_nama = f("SIN-0004", "KLINIK UTAMA SINTETIS ZETA")  # belum diverifikasi: routing nama -> Pratama
        # Kredensial lama (sebelum fitur): tanpa pemilik.
        cls.lama = services.buat_kredensial(faskes=cls.rsud, periode=2024)

    def setUp(self):
        self.a, self.b = Client(), Client()

    def buat(self, klien, faskes, periode=2027, **ubah):
        data = dict(wilayah=self.w.pk, kantor=self.kantor.pk, faskes=faskes.pk if faskes else faskes_baru.NILAI_PILIHAN,
                    periode=periode, **ubah)
        return klien.post(reverse("kredensial:baru"), data)

    def dashboard(self, klien):
        return klien.get(reverse("kredensial:dashboard"))


@override_settings(**PER_BROWSER)
class LintasBrowserTests(PemilikBase):
    def test_skenario_dua_browser(self):
        # 1. Browser A membuat draft A.
        r = self.buat(self.a, self.rs)
        draft_a = Kredensial.objects.get(faskes=self.rs)
        self.assertRedirects(r, reverse("kredensial:identitas", args=[draft_a.pk]), fetch_redirect_response=False)
        cookie = r.cookies[pemilik.NAMA_COOKIE]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertEqual(int(cookie["max-age"]), pemilik.MASA_BERLAKU_HARI * 24 * 3600)
        token = cookie.value
        self.assertRegex(token, r"^[A-Za-z0-9_-]{43}$")
        self.assertEqual(draft_a.pemilik_browser, pemilik.hash_token(token))
        self.assertFalse(Kredensial.objects.filter(pemilik_browser=token).exists())  # token asli tidak disimpan

        # 2. Browser B tidak melihat draft A.
        r = self.dashboard(self.b)
        self.assertContains(r, "Kredensial Saya")
        self.assertContains(r, "Belum ada kredensial yang Anda buat.")
        self.assertNotContains(r, "RS SINTETIS ALFA")
        self.assertNotContains(r, "RSUD SINTETIS KOTA")  # kredensial lama juga tidak tampil
        self.assertNotIn(pemilik.NAMA_COOKIE, r.cookies)  # hanya melihat: tidak diberi identitas

        # 3. Browser B membuat draft B (Pratama).
        r = self.buat(self.b, self.klinik)
        draft_b = Kredensial.objects.get(faskes=self.klinik)
        self.assertRedirects(r, reverse("pratama:formulir", args=[draft_b.pk]), fetch_redirect_response=False)
        self.assertNotEqual(draft_b.pemilik_browser, draft_a.pemilik_browser)

        # 4. Browser A hanya melihat draft A; B hanya draft B.
        r = self.dashboard(self.a)
        self.assertEqual([k.pk for k in r.context["kredensial_terbaru"]], [draft_a.pk])
        self.assertEqual(r.context["jumlah_kredensial"], 1)
        self.assertEqual([k.pk for k in self.dashboard(self.b).context["kredensial_terbaru"]], [draft_b.pk])

        # 5. Browser A membuka kembali draft A dan menyimpan isian.
        for nama in ("kredensial:detail", "kredensial:identitas", "kredensial:legalitas", "kredensial:review"):
            with self.subTest(nama=nama):
                self.assertIn(self.a.get(reverse(nama, args=[draft_a.pk])).status_code, (200, 302))
        r = self.a.post(reverse("kredensial:identitas", args=[draft_a.pk]), {"aksi": "simpan_lanjut", **IDENTITAS_LENGKAP})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(IdentitasPLKK.objects.get(kredensial=draft_a).alamat, IDENTITAS_LENGKAP["plkk-alamat"])
        self.assertEqual(self.b.get(reverse("pratama:formulir", args=[draft_b.pk])).status_code, 200)

        # 6. Browser B tidak dapat membuka / mengubah draft A lewat URL langsung.
        sebelum = IdentitasPLKK.objects.filter(kredensial=draft_a).values().get()
        r = self.b.post(reverse("kredensial:identitas", args=[draft_a.pk]), {"aksi": "simpan_lanjut", **IDENTITAS_LENGKAP,
                                                                                 "plkk-alamat": "Alamat Penyusup"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(IdentitasPLKK.objects.filter(kredensial=draft_a).values().get(), sebelum)
        for nama in ("pratama:formulir", "pratama:hasil", "pratama:pdf"):
            with self.subTest(nama=nama):
                self.assertEqual(self.a.get(reverse(nama, args=[draft_b.pk])).status_code, 404)

        # 7. Browser baru: daftar kosong.
        self.assertEqual(list(self.dashboard(Client()).context["kredensial_terbaru"]), [])

        # 8. Data historis tetap tersimpan.
        self.assertTrue(Kredensial.objects.filter(pk=self.lama.pk, pemilik_browser__isnull=True).exists())

    def test_semua_route_kredensial_404_untuk_browser_lain_tanpa_cookie_dan_kredensial_lama(self):
        self.buat(self.a, self.rs)
        draft_a = Kredensial.objects.get(faskes=self.rs)
        self.buat(self.b, self.klinik)
        rute = rute_kredensial()
        self.assertGreaterEqual(len(rute), 30, rute)  # RS, Pratama, dokumen, SDM, sarpras, aspek lainnya, export, hapus
        rusak = Client()
        rusak.cookies[pemilik.NAMA_COOKIE] = "bukan-token"
        palsu = Client()
        palsu.cookies[pemilik.NAMA_COOKIE] = draft_a.pemilik_browser[:43]  # hash yang bocor bukan token
        for nama, route in rute:
            for pk, klien, label in [(draft_a.pk, self.b, "browser lain"), (draft_a.pk, Client(), "tanpa cookie"),
                                     (draft_a.pk, rusak, "cookie rusak"), (draft_a.pk, palsu, "hash sebagai cookie"),
                                     (self.lama.pk, self.a, "kredensial lama tanpa pemilik")]:
                url = url_untuk(nama, route, pk)
                for metode in ("get", "post"):
                    with self.subTest(url=url, label=label, metode=metode):
                        self.assertEqual(getattr(klien, metode)(url).status_code, 404)
        self.assertEqual(Kredensial.objects.count(), 3)

    def test_id_yang_tidak_ada_dan_milik_orang_lain_tidak_dapat_dibedakan(self):
        self.buat(self.a, self.rs)
        draft_a = Kredensial.objects.get(faskes=self.rs)
        self.buat(self.b, self.klinik)
        self.dashboard(self.b)  # habiskan pesan flash "Draft berhasil dibuat" milik B
        lain = self.b.get(reverse("kredensial:detail", args=[draft_a.pk]))
        tidak_ada = self.b.get(reverse("kredensial:detail", args=[99999]))
        self.assertEqual((lain.status_code, tidak_ada.status_code), (404, 404))
        self.assertEqual(lain.content, tidak_ada.content)

    def test_kehilangan_cookie(self):
        self.buat(self.a, self.rs)
        draft_a = Kredensial.objects.get(faskes=self.rs)
        self.a.cookies.clear()  # cookie dihapus / browser lain / mode penyamaran ditutup
        self.assertEqual(self.a.get(reverse("kredensial:detail", args=[draft_a.pk])).status_code, 404)
        self.assertEqual(list(self.dashboard(self.a).context["kredensial_terbaru"]), [])
        # Draft lama tetap tersimpan; faskes + periode yang sama TETAP dapat diajukan ulang (pengajuan baru, bukan
        # akses ke draft lama). Pengajuan baru memakai identitas browser baru, draft lama tetap milik identitas lama.
        r = self.buat(self.a, self.rs)
        self.assertEqual(r.status_code, 302)
        ulang = Kredensial.objects.get(faskes=self.rs, versi=2)
        self.assertNotEqual(ulang.pemilik_browser, draft_a.pemilik_browser)
        self.assertEqual(ulang.pemilik_browser, pemilik.hash_token(r.cookies[pemilik.NAMA_COOKIE].value))
        self.assertEqual(Kredensial.objects.filter(faskes=self.rs).count(), 2)
        self.assertEqual(self.a.get(reverse("kredensial:detail", args=[draft_a.pk])).status_code, 404)
        self.assertEqual(self.a.get(reverse("kredensial:detail", args=[ulang.pk])).status_code, 200)
        # Draft berikutnya memakai identitas browser yang baru itu (bukan identitas lama).
        r = self.buat(self.a, self.klinik)
        baru = Kredensial.objects.get(faskes=self.klinik)
        self.assertNotEqual(baru.pemilik_browser, draft_a.pemilik_browser)
        self.assertEqual(baru.pemilik_browser, ulang.pemilik_browser)

    def test_pengajuan_ulang_milik_sendiri_membuat_pengajuan_baru_dan_keduanya_terbuka(self):
        self.buat(self.a, self.rs)
        draft_a = Kredensial.objects.get(faskes=self.rs)
        r = self.buat(self.a, self.rs)
        kedua = Kredensial.objects.get(faskes=self.rs, versi=2)
        self.assertRedirects(r, reverse("kredensial:identitas", args=[kedua.pk]), fetch_redirect_response=False)
        self.assertEqual(kedua.pemilik_browser, draft_a.pemilik_browser)
        for k in (draft_a, kedua):
            self.assertEqual(self.a.get(reverse("kredensial:detail", args=[k.pk])).status_code, 200)
        self.assertEqual({k.pk for k in self.dashboard(self.a).context["kredensial_terbaru"]}, {draft_a.pk, kedua.pk})

    def test_cookie_diperpanjang_saat_membuat_draft_berikutnya_dengan_token_sama(self):
        token = self.buat(self.a, self.rs).cookies[pemilik.NAMA_COOKIE].value
        r = self.buat(self.a, self.klinik)
        self.assertEqual(r.cookies[pemilik.NAMA_COOKIE].value, token)
        self.assertEqual(set(Kredensial.objects.exclude(pemilik_browser=None).values_list("pemilik_browser", flat=True)),
                         {pemilik.hash_token(token)})

    def test_routing_dan_faskes_baru_tetap_berfungsi(self):
        harapan = [(self.rs, "RS", "kredensial:identitas"), (self.klinik, "PRATAMA", "pratama:formulir"),
                   (self.klinik_nama, "PRATAMA", "pratama:formulir")]
        for faskes, formulir, tujuan in harapan:
            with self.subTest(faskes=faskes.nama_faskes):
                r = self.buat(self.a, faskes, periode=2027)
                k = Kredensial.objects.get(faskes=faskes, periode=2027)
                self.assertRedirects(r, reverse(tujuan, args=[k.pk]), fetch_redirect_response=False)
                self.assertEqual(k.jenis_formulir, formulir)
        r = self.buat(self.a, None, periode=2027, nama_faskes_baru="Klinik Anggrek Sintetis", jenis_faskes_baru="KLINIK",
                      formulir_faskes_baru="PRATAMA")
        k = Kredensial.objects.get(nama_faskes_snapshot="Klinik Anggrek Sintetis")
        self.assertRedirects(r, reverse("pratama:formulir", args=[k.pk]), fetch_redirect_response=False)
        self.assertTrue(k.kode_faskes_snapshot.startswith("BARU-"))
        self.assertEqual(self.a.get(reverse("pratama:formulir", args=[k.pk])).status_code, 200)
        self.assertEqual(self.b.get(reverse("pratama:formulir", args=[k.pk])).status_code, 404)
        self.assertEqual(len(self.dashboard(self.a).context["kredensial_terbaru"]), 4)

    def test_halaman_tidak_disimpan_cache_bersama(self):
        self.buat(self.a, self.rs)
        for url in (reverse("kredensial:dashboard"), reverse("kredensial:detail", args=[Kredensial.objects.get(faskes=self.rs).pk])):
            with self.subTest(url=url):
                r = self.a.get(url)
                self.assertIn("no-store", r["Cache-Control"])
                self.assertIn("Cookie", r["Vary"])

    def test_route_lain_tidak_terpengaruh(self):
        self.assertEqual(self.b.get(reverse("kredensial:baru")).status_code, 200)
        r = self.b.get(reverse("faskes:api_faskes"), {"wilayah": self.w.pk, "kantor": self.kantor.pk})
        self.assertEqual(len(r.json()["results"]), 4)


class SaklarTests(PemilikBase):
    @override_settings(**PRODUCTION)
    def test_saklar_mati_perilaku_lama(self):
        r = self.buat(self.a, self.rs)
        self.assertNotIn(pemilik.NAMA_COOKIE, r.cookies)
        k = Kredensial.objects.get(faskes=self.rs)
        self.assertIsNone(k.pemilik_browser)
        r = self.dashboard(self.b)
        self.assertContains(r, "Daftar kredensial")
        self.assertNotContains(r, "Kredensial Saya")
        self.assertEqual({x.pk for x in r.context["kredensial_terbaru"]}, {k.pk, self.lama.pk})
        self.assertEqual(self.b.get(reverse("kredensial:detail", args=[k.pk])).status_code, 200)
        self.assertEqual(self.b.get(reverse("kredensial:detail", args=[self.lama.pk])).status_code, 200)

    @override_settings(**dict(PER_BROWSER, AUTH_WAJIB=True))
    def test_tidak_berlaku_dengan_login(self):
        self.assertFalse(pemilik.fitur_aktif())

    @override_settings(**PER_BROWSER)
    def test_mematikan_saklar_kembali_ke_perilaku_lama_tanpa_kehilangan_data(self):
        self.buat(self.a, self.rs)
        k = Kredensial.objects.get(faskes=self.rs)
        with override_settings(KREDENSIAL_PER_BROWSER_AKTIF=False):
            self.assertEqual(self.b.get(reverse("kredensial:detail", args=[k.pk])).status_code, 200)
        self.assertEqual(self.b.get(reverse("kredensial:detail", args=[k.pk])).status_code, 404)
        self.assertEqual(Kredensial.objects.get(pk=k.pk).pemilik_browser, k.pemilik_browser)
