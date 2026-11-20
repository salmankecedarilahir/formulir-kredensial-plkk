"""Monitoring bertingkat Nasional -> Kanwil -> Kantor Cabang: angka, rekonsiliasi, data tak terpetakan, filter, pagination,
navigasi, keamanan, kinerja (tanpa N+1), dan read-only. SEMUA data sintetis (nama/kode/akun fiktif)."""

import re

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.faskes.models import KantorCabang, Wilayah
from apps.kredensial.models import StatusKredensial
from apps.monitoring import kanwil
from apps.monitoring.models import DraftDihapus, LogDraftMonitoring

from .base import SANDI_BIASA, DataMonitoring, akun, masuk

PRODUCTION = dict(AUTH_WAJIB=False, KREDENSIAL_PER_BROWSER_AKTIF=True, PLKB_AKTIF=True, FASKES_BARU_AKTIF=True,
                  FORMULIR_PRATAMA_AKTIF=True, KLASIFIKASI_FASKES_AKTIF=True, ROUTING_NAMA_FASKES_AKTIF=True)
CEPAT = dict(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])


def url_kanwil(w, **q):
    return reverse("monitoring:kanwil", args=[w.pk if hasattr(w, "pk") else w])


def url_cabang(w, k):
    return reverse("monitoring:cabang", args=[w.pk if hasattr(w, "pk") else w, k.pk if hasattr(k, "pk") else k])


def url_belum(w):
    return reverse("monitoring:cabang_belum_terpetakan", args=[w.pk])


class DataBertingkat(DataMonitoring):
    """Kanwil A (A1, A2) / B (B1) / C (C1, tanpa pengajuan) + data lama dan data silang (tidak konsisten).

    Aktif:  A1 = RS Alfa v1 (Selesai) + v3 (Sedang diisi) + PLKB Satu ke-1 (Sedang diisi) + ke-2 (Siap export)       = 4
            A2 = RS Beta v1 (Draft, periode 2026) + PLKB Dua (Draft)                                                = 2
            A belum terpetakan = RS Lama tanpa cabang + RS Silang (cabang B1) + PLKB Silang (cabang B1)             = 3
            B1 = Klinik Pratama v1 + v2 + Faskes Baru v1 (RS) + v2 (Pratama)                                         = 4
    Dihapus (soft delete): RS Alfa v2 (A1) dan PLKB Satu di B1. Demo fiktif tidak dihitung.  Nasional = 13 aktif, 2 dihapus.
    """

    @classmethod
    def siapkan_bertingkat(cls):
        cls.siapkan_data()
        cls.w_c = Wilayah.objects.create(nama="KANWIL UJI C")
        cls.k_c1 = KantorCabang.objects.create(wilayah=cls.w_c, nama="CABANG UJI C1")
        cls.lama = cls.faskes("LAMA-001", "RS Lama Sintetis", cls.w_a, None)          # faskes lama: tanpa Kantor Cabang
        cls.silang = cls.faskes("SLG-001", "RS Silang Sintetis", cls.w_a, cls.k_b1)   # tidak konsisten: cabang milik Kanwil B
        S = StatusKredensial
        cls.alfa_1 = cls.rs(cls.rs_1, 1, status=S.COMPLETED)
        cls.alfa_2 = cls.rs(cls.rs_1, 2)
        cls.alfa_3 = cls.rs(cls.rs_1, 3, status=S.IN_PROGRESS)
        cls.beta = cls.rs(cls.rs_2, 1, periode=2026)
        cls.rs_lama = cls.rs(cls.lama, 1)
        cls.rs_silang = cls.rs(cls.silang, 1)
        cls.pratama(cls.klinik, 1)
        cls.pratama(cls.klinik, 2)
        cls.fb_1 = cls.faskes_baru(cls.baru, 1, formulir="RS")
        cls.fb_2 = cls.faskes_baru(cls.baru, 2, formulir="PRATAMA")
        cls.plkb(cls.w_a, cls.k_a1, "PLKB Sintetis Satu", 1, revisi=2)
        cls.plkb(cls.w_a, cls.k_a1, "PLKB Sintetis Satu", 2, selesai=True)
        cls.plkb(cls.w_a, cls.k_a2, "PLKB Sintetis Dua", 1)
        cls.plkb_silang = cls.plkb(cls.w_a, cls.k_b1, "PLKB Sintetis Silang", 1)  # create() tidak menjalankan clean(): data lama/rusak
        cls.plkb_b = cls.plkb(cls.w_b, cls.k_b1, "PLKB Sintetis Satu", 1)
        cls.rs(cls.demo, 1)
        cls.plkb(cls.w_demo, cls.k_demo, "PLKB Demo", 1)
        DraftDihapus.objects.create(kredensial=cls.alfa_2)
        DraftDihapus.objects.create(plkb=cls.plkb_b)


class Dasar(DataBertingkat, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_bertingkat()
        akun()

    def setUp(self):
        masuk(self.client)

    def get(self, url, **param):
        r = self.client.get(url, param)
        self.assertEqual(r.status_code, 200, url)
        return r

    def rekap_nasional(self, **param):
        return self.get(reverse("monitoring:dashboard"), **param).context["rekap"]

    def baris_per_nama(self, rekap):
        return {b["nama"]: b["angka"] for b in rekap["baris"]}


@override_settings(**PRODUCTION, **CEPAT)
class NasionalTests(Dasar):
    def test_angka_per_kanwil(self):
        rekap = self.rekap_nasional()
        per = self.baris_per_nama(rekap)
        self.assertEqual(per["KANWIL UJI A"].total, 9)
        self.assertEqual(per["KANWIL UJI B"].total, 4)
        self.assertEqual(per["KANWIL UJI C"].total, 0)
        self.assertNotIn("DEMO (Data Fiktif)", per)
        # Faskes unik A: Alfa, Beta, Lama, Silang = 4; PLKB unik A: (A1, satu), (A2, dua), (B1, silang) = 3.
        self.assertEqual((per["KANWIL UJI A"].faskes_unik, per["KANWIL UJI A"].plkb_unik), (4, 3))
        # B: Klinik + entri Faskes Baru = 2 faskes unik; PLKB B satu-satunya sedang dihapus = 0.
        self.assertEqual((per["KANWIL UJI B"].faskes_unik, per["KANWIL UJI B"].plkb_unik), (2, 0))
        # Pengajuan ulang: A = Alfa v3 + PLKB Satu ke-2 (Alfa v2 dihapus); B = Pratama v2 + Faskes Baru v2.
        self.assertEqual((per["KANWIL UJI A"].ulang, per["KANWIL UJI B"].ulang), (2, 2))
        self.assertEqual((per["KANWIL UJI A"].dihapus, per["KANWIL UJI B"].dihapus, per["KANWIL UJI C"].dihapus), (1, 1, 0))

    def test_draft_dan_status_per_kanwil(self):
        per = self.baris_per_nama(self.rekap_nasional())
        a, b = per["KANWIL UJI A"], per["KANWIL UJI B"]
        # A aktif: Selesai 1 (Alfa v1), Sedang diisi 2 (Alfa v3, PLKB ke-1), Siap export 1 (PLKB ke-2), Draft 5 (Beta, Lama, Silang,
        # PLKB Dua, PLKB Silang). Alfa v2 (Draft) sedang dihapus: TIDAK dihitung sebagai Draft aktif.
        self.assertEqual(a.status, {"DRAFT": 5, "IN_PROGRESS": 2, "READY_FOR_EXPORT": 1, "WAITING_SIGNED_DOCUMENT": 0, "COMPLETED": 1})
        self.assertEqual(a.draft, 5)
        self.assertEqual(sum(a.status.values()), a.total)
        self.assertEqual(b.status["DRAFT"], 4)

    def test_urutan_bawaan_terbanyak_lalu_nama(self):
        rekap = self.rekap_nasional()
        self.assertEqual([b["nama"] for b in rekap["baris"]], ["KANWIL UJI A", "KANWIL UJI B", "KANWIL UJI C"])
        self.assertEqual(rekap["urut"], "jumlah")
        Wilayah.objects.create(nama="AAA KANWIL KOSONG")
        nama = [b["nama"] for b in self.rekap_nasional(urut="nama")["baris"]]
        self.assertEqual(nama, sorted(nama, key=str.lower))
        self.assertEqual(self.rekap_nasional(urut="<script>")["urut"], "jumlah")  # nilai tak dikenal diabaikan

    def test_rekonsiliasi_kanwil_sama_dengan_nasional(self):
        r = self.get(reverse("monitoring:dashboard"))
        rekap, stat = r.context["rekap"], r.context["statistik"]
        self.assertEqual(stat["total_pengajuan"], 13)
        self.assertEqual(stat["draft_dihapus"], 2)
        self.assertEqual(rekap["jumlah"].total, stat["total_pengajuan"])
        self.assertEqual(rekap["jumlah"].dihapus, stat["draft_dihapus"])
        self.assertEqual(rekap["jumlah"].ulang, stat["pengajuan_ulang"])
        self.assertEqual(rekap["jumlah"].faskes_unik, stat["faskes_unik"])
        self.assertEqual(rekap["jumlah"].plkb_unik, stat["plkb_unik"])
        self.assertEqual(rekap["jumlah"].status, {k: n for k, _, n in stat["per_status"]})
        self.assertTrue(rekap["cocok"])
        self.assertEqual(rekap["tidak_terpetakan"], 0)
        self.assertContains(r, "Tidak terpetakan ke Kanwil: 0")

    def test_setiap_kanwil_sama_dengan_filter_wilayah_dashboard(self):
        """Angka per Kanwil = statistik dashboard dengan filter Wilayah (dihitung lewat jalur lama yang terpisah)."""
        per = self.baris_per_nama(self.rekap_nasional())
        for w in (self.w_a, self.w_b, self.w_c):
            with self.subTest(kanwil=w.nama):
                stat = self.get(reverse("monitoring:dashboard"), wilayah=w.pk).context["statistik"]
                self.assertEqual(per[w.nama].total, stat["total_pengajuan"])
                self.assertEqual(per[w.nama].dihapus, stat["draft_dihapus"])
                self.assertEqual(per[w.nama].faskes_unik, stat["faskes_unik"])
                self.assertEqual(per[w.nama].plkb_unik, stat["plkb_unik"])

    def test_filter_dashboard_ikut_berlaku_dan_tetap_rekonsiliasi(self):
        for param in ({"periode": 2026}, {"jenis": "PLKB"}, {"jenis": "FASKES_BARU"}, {"status": "DRAFT"}, {"q": "Sintetis"},
                      {"wilayah": self.w_b.pk}, {"kantor": self.k_a1.pk}):
            with self.subTest(param=param):
                r = self.get(reverse("monitoring:dashboard"), **param)
                self.assertEqual(r.context["rekap"]["jumlah"].total, r.context["statistik"]["total_pengajuan"])
                self.assertTrue(r.context["rekap"]["cocok"])
        per = self.baris_per_nama(self.rekap_nasional(periode=2026))
        self.assertEqual((per["KANWIL UJI A"].total, per["KANWIL UJI B"].total), (1, 0))
        per = self.baris_per_nama(self.rekap_nasional(jenis="FASKES_BARU"))
        self.assertEqual((per["KANWIL UJI A"].total, per["KANWIL UJI B"].total), (0, 2))

    def test_tabel_dan_tautan_kanwil_di_halaman(self):
        r = self.get(reverse("monitoring:dashboard"), periode=2027, jenis="RS", wilayah=self.w_a.pk, halaman=2)
        html = r.content.decode()
        self.assertIn("Pengajuan per Kanwil", html)
        # Tautan membawa filter yang VALID saja (tanpa wilayah/kantor/halaman).
        self.assertIn(f'href="{url_kanwil(self.w_a)}?jenis=RS&amp;periode=2027"', html)
        self.assertIn(f'href="{url_kanwil(self.w_c)}?jenis=RS&amp;periode=2027"', html)

    def test_kanwil_tanpa_pengajuan_tetap_tampil(self):
        html = self.get(reverse("monitoring:dashboard")).content.decode()
        self.assertIn(f'href="{url_kanwil(self.w_c)}">KANWIL UJI C</a>', html)

    def test_selisih_nasional_dilaporkan_bila_ada_kanwil_tak_terpetakan(self):
        """Pertahanan: bila suatu saat ada pengajuan di Kanwil di luar daftar, selisihnya tampil eksplisit (bukan hilang diam-diam)."""
        stat = self.get(reverse("monitoring:dashboard")).context["statistik"]
        palsu = kanwil.ringkas(stat, stat["draft_dihapus"])
        palsu.total += 2
        rekap = kanwil.rekap_nasional(kanwil.queries.Filter(), total_nasional=palsu)
        self.assertFalse(rekap["cocok"])
        self.assertEqual(rekap["tidak_terpetakan"], 2)


@override_settings(**PRODUCTION, **CEPAT)
class KanwilTests(Dasar):
    def rekap(self, w=None, **param):
        return self.get(url_kanwil(w or self.w_a), **param).context["rekap"]

    def test_rincian_cabang_dan_belum_terpetakan(self):
        rekap = self.rekap()
        per = self.baris_per_nama(rekap)
        self.assertEqual(set(per), {"CABANG UJI A1", "CABANG UJI A2"})  # hanya cabang Kanwil A (B1 tidak ikut walau ada data silang)
        self.assertEqual((per["CABANG UJI A1"].total, per["CABANG UJI A2"].total), (4, 2))
        self.assertEqual(rekap["belum_terpetakan"].total, 3)
        self.assertEqual(rekap["gabungan"].total, 9)
        self.assertEqual(rekap["total"].total, 9)
        self.assertTrue(rekap["cocok"])

    def test_faskes_unik_ulang_draft_dihapus_per_cabang(self):
        per = self.baris_per_nama(self.rekap())
        a1 = per["CABANG UJI A1"]
        self.assertEqual((a1.faskes_unik, a1.plkb_unik, a1.unik), (1, 1, 2))  # Alfa (3 pengajuan) = 1; PLKB Satu (2 pengajuan) = 1
        self.assertEqual(a1.ulang, 2)
        self.assertEqual(a1.draft, 0)
        self.assertEqual(a1.dihapus, 1)
        a2 = per["CABANG UJI A2"]
        self.assertEqual((a2.draft, a2.ulang, a2.dihapus), (2, 0, 0))

    def test_rekonsiliasi_setiap_kanwil(self):
        nasional = self.baris_per_nama(self.rekap_nasional())
        for w in (self.w_a, self.w_b, self.w_c):
            with self.subTest(kanwil=w.nama):
                rekap = self.rekap(w)
                jumlah = sum(b["angka"].total for b in rekap["baris"]) + rekap["belum_terpetakan"].total
                self.assertEqual(jumlah, rekap["total"].total)
                self.assertEqual(rekap["total"].total, nasional[w.nama].total)
                self.assertEqual(sum(b["angka"].dihapus for b in rekap["baris"]) + rekap["belum_terpetakan"].dihapus,
                                 nasional[w.nama].dihapus)
                self.assertEqual(rekap["total"].faskes_unik, nasional[w.nama].faskes_unik)
                self.assertTrue(rekap["cocok"])

    def test_faskes_baru_masuk_cabangnya(self):
        rekap = self.rekap(self.w_b)
        b1 = self.baris_per_nama(rekap)["CABANG UJI B1"]
        self.assertEqual(b1.total, 4)
        self.assertEqual(rekap["belum_terpetakan"].total, 0)
        r = self.get(url_cabang(self.w_b, self.k_b1), jenis="FASKES_BARU")
        self.assertEqual({b["m_id"] for b in r.context["baris"]}, {str(self.fb_1.pk), str(self.fb_2.pk)})

    def test_kanwil_kosong_menampilkan_cabang_nol(self):
        rekap = self.rekap(self.w_c)
        self.assertEqual([(b["nama"], b["angka"].total) for b in rekap["baris"]], [("CABANG UJI C1", 0)])
        self.assertEqual(rekap["total"].total, 0)

    def test_halaman_kanwil_judul_breadcrumb_dan_tombol(self):
        r = self.get(url_kanwil(self.w_a), periode=2027)
        self.assertContains(r, "Rincian Pengajuan Kanwil KANWIL UJI A")
        self.assertContains(r, 'aria-label="Lokasi halaman"')
        self.assertContains(r, "Kembali ke Nasional")
        self.assertNotContains(r, "Kembali ke Kanwil")
        self.assertContains(r, f'href="{reverse("monitoring:dashboard")}?periode=2027#rekap-kanwil"')
        self.assertContains(r, f'href="{url_cabang(self.w_a, self.k_a1)}?periode=2027"')
        self.assertContains(r, f'href="{url_belum(self.w_a)}?periode=2027"')
        self.assertContains(r, "belum dapat dipetakan ke Kantor Cabang")

    def test_filter_kanwil(self):
        self.assertEqual(self.rekap(jenis="PLKB")["total"].total, 4)
        self.assertEqual(self.rekap(status="COMPLETED")["total"].total, 1)
        self.assertEqual(self.rekap(q="Silang")["belum_terpetakan"].total, 2)
        # Parameter wilayah/kantor di GET tidak dapat membelokkan halaman ke Kanwil/cabang lain.
        self.assertEqual(self.rekap(wilayah=self.w_b.pk, kantor=self.k_b1.pk)["total"].total, 9)
        r = self.get(url_kanwil(self.w_a), periode="abc", status="BUKAN")
        self.assertTrue(r.context["filter_tidak_valid"])
        self.assertEqual(r.context["rekap"]["total"].total, 9)  # filter tidak valid diabaikan


@override_settings(**PRODUCTION, **CEPAT)
class CabangTests(Dasar):
    def daftar(self, url, **param):
        return self.get(url, **param).context

    def test_daftar_cabang_setiap_pengajuan_satu_baris(self):
        k = self.daftar(url_cabang(self.w_a, self.k_a1))
        self.assertEqual(k["total"].total, 4)
        self.assertEqual(k["page"].paginator.count, 4)
        nama = sorted(b["m_nama"] for b in k["baris"])
        self.assertEqual(nama, ["PLKB Sintetis Satu", "PLKB Sintetis Satu", "RS Sintetis Alfa", "RS Sintetis Alfa"])
        self.assertEqual(sorted(b["m_nomor"] for b in k["baris"] if b["m_nama"] == "RS Sintetis Alfa"), [1, 3])
        self.assertNotIn(str(self.alfa_2.pk), {b["m_id"] for b in k["baris"]})  # draft dihapus tidak tampil
        self.assertEqual(k["total"].dihapus, 1)

    def test_kolom_yang_ditampilkan(self):
        r = self.get(url_cabang(self.w_a, self.k_a1))
        html = r.content.decode()
        self.assertIn("Daftar Pengajuan Kantor Cabang CABANG UJI A1", html)
        for kolom in ("Nama faskes", "Kode faskes", "Jenis", "Periode", "Pengajuan", "Status", "Dibuat", "Terakhir disimpan", "ID"):
            self.assertIn(f"<th>{kolom}</th>", html)
        self.assertIn("RS-001", html)
        self.assertIn(f"#{self.alfa_3.pk}", html)
        self.assertIn("ke-3", html)
        self.assertIn('badge--ulang">ulang', html)
        self.assertIn("Kembali ke Kanwil", html)
        self.assertIn("Kembali ke Nasional", html)
        self.assertRegex(html, r'<li aria-current="page">CABANG UJI A1</li>')
        # Tidak ada aksi tulis di halaman rincian (hanya form Keluar).
        self.assertEqual(len(re.findall(r'<form[^>]*method="post"', html)), 1)
        self.assertNotIn("Hapus Draft</a>", html)

    def test_belum_terpetakan_dan_data_silang_tidak_masuk_cabang_lain(self):
        k = self.daftar(url_belum(self.w_a))
        self.assertEqual({b["m_nama"] for b in k["baris"]}, {"RS Lama Sintetis", "RS Silang Sintetis", "PLKB Sintetis Silang"})
        self.assertEqual(k["total"].total, 3)
        b1 = {b["m_nama"] for b in self.daftar(url_cabang(self.w_b, self.k_b1))["baris"]}
        self.assertNotIn("RS Silang Sintetis", b1)
        self.assertNotIn("PLKB Sintetis Silang", b1)
        self.assertContains(self.client.get(url_belum(self.w_a)), "Belum terpetakan ke Kantor Cabang")

    def test_pencarian_dan_filter_cabang(self):
        u = url_cabang(self.w_a, self.k_a1)
        self.assertEqual({b["m_nama"] for b in self.daftar(u, q="plkb")["baris"]}, {"PLKB Sintetis Satu"})
        self.assertEqual({b["m_kode"] for b in self.daftar(u, q="RS-001")["baris"]}, {"RS-001"})
        self.assertEqual([b["m_status"] for b in self.daftar(u, status="READY_FOR_EXPORT")["baris"]], ["READY_FOR_EXPORT"])
        self.assertEqual(self.daftar(u, jenis="RS")["total"].total, 2)
        self.assertEqual(self.daftar(url_cabang(self.w_a, self.k_a2), periode=2026)["total"].total, 1)
        self.assertEqual(self.daftar(u, q="tidak-ada-yang-cocok")["page"].paginator.count, 0)

    def test_pencarian_xss_di_escape(self):
        r = self.get(url_cabang(self.w_a, self.k_a1), q='<script>alert(1)</script>')
        self.assertNotContains(r, "<script>alert(1)</script>")
        self.assertContains(r, "&lt;script&gt;")

    def test_pagination_50_baris_server_side(self):
        for i in range(115):
            self.rs(self.rs_1, 10 + i)
        u = url_cabang(self.w_a, self.k_a1)
        k = self.daftar(u)
        self.assertEqual(k["total"].total, 119)
        self.assertEqual(len(k["baris"]), 50)
        self.assertEqual(k["page"].paginator.num_pages, 3)
        k3 = self.daftar(u, halaman=3)
        self.assertEqual(len(k3["baris"]), 19)
        ids = {b["m_id"] for b in k["baris"]} | {b["m_id"] for b in self.daftar(u, halaman=2)["baris"]} | {b["m_id"] for b in k3["baris"]}
        self.assertEqual(len(ids), 119)  # tidak ada baris ganda/hilang antarhalaman
        self.assertEqual(self.daftar(u, halaman=99)["page"].number, 3)
        self.assertEqual(self.daftar(u, halaman="x")["page"].number, 1)
        r = self.get(u, q="Alfa", halaman=2)
        self.assertContains(r, "?q=Alfa&amp;halaman=3")

    def test_tidak_ada_data_pribadi_atau_url_blob(self):
        from apps.kredensial.models import IdentitasPemilik, IdentitasPLKK
        from apps.plkb.models import KredensialPLKB

        IdentitasPLKK.objects.create(kredensial=self.alfa_1, alamat="Jl. Rahasia 99", email="rahasia-rs@contoh.test",
                                     nomor_telepon="0800-RAHASIA", npwp="99.999.999.9-999.999")
        IdentitasPemilik.objects.create(kredensial=self.alfa_1, nama_pemilik_pimpinan="Pemilik Rahasia", email="pemilik@contoh.test")
        KredensialPLKB.objects.filter(kantor=self.k_a1).update(identitas={"alamat": "Alamat PLKB Rahasia"}, jawaban={"x": "jawaban-rahasia"})
        for u in (reverse("monitoring:dashboard"), url_kanwil(self.w_a), url_cabang(self.w_a, self.k_a1)):
            html = self.get(u).content.decode()
            for rahasia in ("contoh.test", "Jl. Rahasia 99", "0800-RAHASIA", "99.999.999.9-999.999", "Pemilik Rahasia",
                            "Alamat PLKB Rahasia", "jawaban-rahasia", "blob.vercel-storage", "/media/", "pemilik_browser"):
                self.assertNotIn(rahasia, html, u)
            self.assertNotRegex(html, r"/kredensial/\d+")
            self.assertNotRegex(html, r"/plkb/[0-9a-f-]{20,}")
        self.assertEqual(self.get(url_cabang(self.w_a, self.k_a1), q="rahasia").context["baris"], [])  # pencarian tak menjangkau isian


@override_settings(**PRODUCTION, **CEPAT)
class KeamananTests(DataBertingkat, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_bertingkat()
        akun()

    def urls(self):
        return [url_kanwil(self.w_a), url_cabang(self.w_a, self.k_a1), url_belum(self.w_a)]

    def test_anonim_dialihkan_tanpa_data(self):
        for u in self.urls():
            with self.subTest(url=u):
                r = self.client.get(u)
                self.assertRedirects(r, reverse("monitoring:masuk"), fetch_redirect_response=False)
                self.assertNotIn(b"Sintetis", r.content)

    def test_pengguna_tanpa_izin_ditolak(self):
        User = get_user_model()
        biasa = User.objects.create_user("biasa-uji", password=SANDI_BIASA)
        su = User.objects.create_superuser("super-uji", password=SANDI_BIASA)
        for user in (biasa, su):
            klien = Client()
            klien.force_login(user)
            for u in self.urls():
                with self.subTest(user=user.username, url=u):
                    r = klien.get(u)
                    self.assertRedirects(r, reverse("monitoring:masuk"), fetch_redirect_response=False)
                    self.assertNotIn(b"Sintetis", r.content)

    def test_izin_dicabut_langsung_kehilangan_akses(self):
        masuk(self.client)
        self.assertEqual(self.client.get(url_kanwil(self.w_a)).status_code, 200)
        user = get_user_model().objects.get(username="pemantau-uji")
        user.user_permissions.remove(Permission.objects.get(content_type__app_label="monitoring", codename="akses_monitoring"))
        self.assertRedirects(self.client.get(url_kanwil(self.w_a)), reverse("monitoring:masuk"), fetch_redirect_response=False)

    def test_404_untuk_kanwil_atau_cabang_tidak_sah(self):
        masuk(self.client)
        tidak_ada = [
            url_kanwil(999999), url_kanwil(self.w_demo),                       # tidak ada / wilayah demo fiktif
            url_cabang(self.w_a, self.k_b1),                                   # cabang milik Kanwil lain
            url_cabang(self.w_a, 999999), url_cabang(999999, self.k_a1),
            url_cabang(self.w_demo, self.k_demo), url_belum(self.w_demo),
            f"{url_kanwil(self.w_a)}../",
            reverse("monitoring:kanwil", args=[10 ** 30]),                      # di luar batas integer: 404, bukan galat database
            reverse("monitoring:cabang", args=[self.w_a.pk, 10 ** 30]),
        ]
        for u in tidak_ada:
            with self.subTest(url=u):
                r = self.client.get(u)
                self.assertEqual(r.status_code, 404)
                self.assertNotIn(b"Sintetis", r.content)
        for u in ("/bpjstkoklokem/kanwil/abc/", "/bpjstkoklokem/kanwil/1/cabang/x/", "/bpjstkoklokem/kanwil/-1/"):
            self.assertEqual(self.client.get(u).status_code, 404, u)

    def test_hanya_get_head(self):
        masuk(self.client)
        for u in self.urls():
            with self.subTest(url=u):
                self.assertEqual(self.client.head(u).status_code, 200)
                self.assertEqual(self.client.post(u, {"x": "1"}).status_code, 405)

    def test_header_keamanan(self):
        masuk(self.client)
        for u in self.urls():
            r = self.client.get(u)
            self.assertIn("no-store", r["Cache-Control"])
            self.assertIn("noindex", r["X-Robots-Tag"])

    def test_read_only_tidak_menulis_ke_tabel_data(self):
        masuk(self.client)
        with CaptureQueriesContext(connection) as q:
            for u in [reverse("monitoring:dashboard"), *self.urls()]:
                self.client.get(u, {"q": "Sintetis", "periode": 2027})
        tulis = [x["sql"] for x in q.captured_queries
                 if re.match(r"\s*(INSERT|UPDATE|DELETE)", x["sql"], re.I) and "django_session" not in x["sql"]]
        self.assertEqual(tulis, [])


@override_settings(**PRODUCTION, **CEPAT)
class KinerjaTests(Dasar):
    def jumlah_query(self, url):
        with CaptureQueriesContext(connection) as q:
            self.get(url)
        return len(q)

    def test_tanpa_n_plus_1_saat_kanwil_cabang_dan_pengajuan_bertambah(self):
        u_nas, u_kw, u_cb = reverse("monitoring:dashboard"), url_kanwil(self.w_a), url_cabang(self.w_a, self.k_a1)
        sebelum = [self.jumlah_query(u) for u in (u_nas, u_kw, u_cb)]
        for i in range(8):
            w = Wilayah.objects.create(nama=f"KANWIL TAMBAHAN {i}")
            for j in range(3):
                k = KantorCabang.objects.create(wilayah=w, nama=f"CABANG TAMBAHAN {i}-{j}")
                f = self.faskes(f"TMB-{i}-{j}", f"RS Tambahan {i}-{j}", w, k)
                self.rs(f, 1)
                self.plkb(w, k, f"PLKB Tambahan {i}-{j}", 1)
        for j in range(10):
            KantorCabang.objects.create(wilayah=self.w_a, nama=f"CABANG A EKSTRA {j}")
        for i in range(60):
            self.rs(self.rs_1, 10 + i)
        sesudah = [self.jumlah_query(u) for u in (u_nas, u_kw, u_cb)]
        self.assertEqual(sesudah, sebelum)
        self.assertLess(max(sesudah), 45)


@override_settings(**PRODUCTION, **CEPAT)
class HapusDraftTerpaduTests(Dasar):
    """Regresi: hapus/pulihkan lewat jalur resmi (POST + CSRF + izin kelola) langsung tercermin di angka Kanwil/cabang."""

    def test_hapus_lalu_pulihkan_mengubah_angka_aktif_dan_dihapus(self):
        pengelola = akun("pengelola-kanwil")
        pengelola.user_permissions.add(Permission.objects.get(content_type__app_label="monitoring", codename="kelola_draft"))
        klien = Client(enforce_csrf_checks=False)
        self.assertEqual(masuk(klien, "pengelola-kanwil").status_code, 302)

        def a2():
            return self.baris_per_nama(klien.get(url_kanwil(self.w_a)).context["rekap"])["CABANG UJI A2"]

        self.assertEqual((a2().total, a2().draft, a2().dihapus), (2, 2, 0))
        r = klien.post(reverse("monitoring:draft_hapus", args=["kredensial", self.beta.pk]), {"konfirmasi": "on", "alasan": "uji"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual((a2().total, a2().draft, a2().dihapus), (1, 1, 1))
        nasional = klien.get(reverse("monitoring:dashboard")).context
        self.assertEqual(nasional["rekap"]["jumlah"].total, nasional["statistik"]["total_pengajuan"])
        self.assertTrue(nasional["rekap"]["cocok"])
        klien.post(reverse("monitoring:draft_pulihkan", args=["kredensial", self.beta.pk]), {"konfirmasi": "on"})
        self.assertEqual((a2().total, a2().draft, a2().dihapus), (2, 2, 0))
        self.assertEqual(LogDraftMonitoring.objects.count(), 2)
