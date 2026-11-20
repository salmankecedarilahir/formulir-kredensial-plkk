"""Isi dashboard monitoring: statistik, penanganan duplikasi/pengajuan ulang, filter, pencarian, pagination, privasi, read-only.
Data sintetis; alur nyata (form publik) dipakai pada kelas terakhir."""

import re
from datetime import timedelta

from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.faskes.models import Faskes
from apps.kredensial.models import IdentitasPemilik, IdentitasPLKK, Kredensial, StatusKredensial
from apps.monitoring import queries
from apps.plkb.models import KredensialPLKB

from .base import DataMonitoring, akun, masuk

PRODUCTION = dict(AUTH_WAJIB=False, KREDENSIAL_PER_BROWSER_AKTIF=True, PLKB_AKTIF=True, FASKES_BARU_AKTIF=True,
                  FORMULIR_PRATAMA_AKTIF=True, KLASIFIKASI_FASKES_AKTIF=True, ROUTING_NAMA_FASKES_AKTIF=True)
CEPAT = dict(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])  # hanya mempercepat test; hasher asli diuji di test_perintah


class DasborBase(DataMonitoring, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        akun()

    def setUp(self):
        masuk(self.client)

    def buka(self, **parameter):
        r = self.client.get(reverse("monitoring:dashboard"), parameter)
        self.assertEqual(r.status_code, 200)
        return r

    def stat(self, **parameter):
        return self.buka(**parameter).context["statistik"]

    def nama_baris(self, **parameter):
        return {b["m_nama"] for b in self.buka(**parameter).context["baris"]}


@override_settings(**PRODUCTION, **CEPAT)
class StatistikTests(DasborBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # RS Alfa: 3 pengajuan (1 asli + 2 ulang) = 1 faskes unik. RS Beta: 1. Klinik: 1 Pratama + 1 Pratama ulang.
        cls.rs(cls.rs_1, 1, status=StatusKredensial.COMPLETED)
        cls.rs(cls.rs_1, 2)
        cls.rs(cls.rs_1, 3, status=StatusKredensial.IN_PROGRESS)
        cls.rs(cls.rs_2, 1, periode=2026)
        cls.pratama(cls.klinik, 1)
        cls.pratama(cls.klinik, 2)
        # Faskes baru: satu entri, 2 pengajuan (formulir RS dan Pratama berbeda per pengajuan).
        cls.faskes_baru(cls.baru, 1, formulir="RS")
        cls.faskes_baru(cls.baru, 2, formulir="PRATAMA")
        # PLKB: nama sama di kantor sama (2 pengajuan) + nama lain + kantor lain.
        cls.plkb(cls.w_a, cls.k_a1, "PLKB Sintetis Satu", 1, revisi=2)
        cls.plkb(cls.w_a, cls.k_a1, "  plkb   SINTETIS satu ", 2, selesai=True)
        cls.plkb(cls.w_a, cls.k_a2, "PLKB Sintetis Dua", 1)
        cls.plkb(cls.w_b, cls.k_b1, "PLKB Sintetis Satu", 1)  # nama sama, kantor lain = entitas lain
        # Wilayah demo fiktif tidak boleh ikut terhitung.
        cls.rs(cls.demo, 1)
        cls.plkb(cls.w_demo, cls.k_demo, "PLKB Demo", 1)

    def test_pengajuan_ulang_tidak_menambah_faskes_unik(self):
        s = self.stat()
        # Faskes unik: RS Alfa, RS Beta, Klinik, entri Faskes Baru = 4 (bukan 8 pengajuan).
        self.assertEqual(s["faskes_unik"], 4)
        # PLKB unik: (A1, "plkb sintetis satu") dihitung SATU walau 2 pengajuan, + (A2, dua) + (B1, satu) = 3.
        self.assertEqual(s["plkb_unik"], 3)
        self.assertEqual(s["entitas_unik"], 7)
        self.assertEqual(s["total_pengajuan"], 8 + 4)
        # Pengajuan ulang: RS Alfa v2,v3; Klinik v2; Faskes Baru v2; PLKB A1 nomor 2 = 5.
        self.assertEqual(s["pengajuan_ulang"], 5)

    def test_rincian_per_jenis_saling_lepas_dan_berjumlah_total(self):
        s = self.stat()
        per = {k: angka for k, _, angka in s["per_kategori"]}
        self.assertEqual(per["RS"], {"pengajuan": 4, "unik": 2, "ulang": 2})
        self.assertEqual(per["PRATAMA"], {"pengajuan": 2, "unik": 1, "ulang": 1})
        self.assertEqual(per["FASKES_BARU"], {"pengajuan": 2, "unik": 1, "ulang": 1})  # formulir RS dan Pratama sama-sama Faskes Baru
        self.assertEqual(per["PLKB"], {"pengajuan": 4, "unik": 3, "ulang": 1})
        self.assertEqual(sum(a["pengajuan"] for a in per.values()), s["total_pengajuan"])
        self.assertEqual(sum(a["ulang"] for a in per.values()), s["pengajuan_ulang"])

    def test_status_dihitung_dari_field_aktual_termasuk_status_turunan_plkb(self):
        s = {kode: n for kode, _, n in self.stat()["per_status"]}
        # Kredensial: COMPLETED 1, IN_PROGRESS 1, DRAFT sisanya (4 RS/Pratama + 2 Faskes Baru = 6 - ... hitung eksplisit di bawah).
        kredensial = list(Kredensial.objects.exclude(faskes__wilayah=self.w_demo).values_list("status", flat=True))
        self.assertEqual(s["COMPLETED"], kredensial.count("COMPLETED"))
        # PLKB: revisi>0 -> IN_PROGRESS; selesai -> READY_FOR_EXPORT; lainnya DRAFT (properti model KredensialPLKB.status).
        plkb = [p.status for p in KredensialPLKB.objects.exclude(wilayah=self.w_demo)]
        self.assertEqual(s["READY_FOR_EXPORT"], plkb.count("READY_FOR_EXPORT"))
        self.assertEqual(s["IN_PROGRESS"], kredensial.count("IN_PROGRESS") + plkb.count("IN_PROGRESS"))
        self.assertEqual(s["DRAFT"], kredensial.count("DRAFT") + plkb.count("DRAFT"))
        self.assertEqual(sum(s.values()), 12)

    def test_status_sql_plkb_sama_dengan_properti_model(self):
        for p in KredensialPLKB.objects.exclude(wilayah=self.w_demo):
            baris = [b for b in queries.daftar(Kredensial.objects.none(), KredensialPLKB.objects.filter(pk=p.pk))]
            self.assertEqual(baris[0]["m_status"], p.status)

    def test_wilayah_demo_tidak_dihitung_dan_tidak_ditawarkan(self):
        html = self.buka().content.decode()
        self.assertNotIn("DEMO (Data Fiktif)", html)
        self.assertNotIn("RS Demo Fiktif", html)
        self.assertNotIn("PLKB Demo", html)

    def test_dashboard_hanya_membaca_data(self):
        sebelum = (list(Kredensial.objects.order_by("pk").values()), list(KredensialPLKB.objects.order_by("pk").values()),
                   list(Faskes.objects.order_by("pk").values()))
        for parameter in ({}, {"q": "alfa"}, {"jenis": "PLKB"}, {"periode": "2026"}, {"halaman": "9"}):
            self.buka(**parameter)
        sesudah = (list(Kredensial.objects.order_by("pk").values()), list(KredensialPLKB.objects.order_by("pk").values()),
                   list(Faskes.objects.order_by("pk").values()))
        self.assertEqual(sebelum, sesudah)

    def test_jumlah_query_tetap_tidak_bergantung_pada_jumlah_baris(self):
        with CaptureQueriesContext(connection) as sedikit:
            self.buka()
        for i in range(60):
            self.rs(self.rs_2, 10 + i)
        with CaptureQueriesContext(connection) as banyak:
            self.buka()
        self.assertEqual(len(banyak), len(sedikit))  # tidak ada N+1
        self.assertLess(len(banyak), 45)


@override_settings(**PRODUCTION, **CEPAT)
class DaftarDanFilterTests(DasborBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.k1 = cls.rs(cls.rs_1, 1, status=StatusKredensial.COMPLETED)
        cls.rs(cls.rs_1, 2)
        cls.rs(cls.rs_2, 1, periode=2026)
        cls.pratama(cls.klinik, 1)
        cls.faskes_baru(cls.baru, 1)
        cls.plkb(cls.w_a, cls.k_a1, "PLKB Sintetis Satu", 1, revisi=1)

    def test_kolom_yang_diminta_tampil_dengan_nilai_yang_benar(self):
        baris = {(b["m_nama"], b["m_nomor"]): b for b in self.buka().context["baris"]}
        b = baris[("RS Sintetis Alfa", 2)]
        self.assertEqual((b["m_kode"], b["m_wilayah"], b["m_kantor"], b["kategori_label"], b["formulir_label"], b["m_periode"]),
                         ("RS-001", "KANWIL UJI A", "CABANG UJI A1", "RS", "Formulir RS", 2027))
        self.assertEqual((b["status_label"], b["ulang"], b["id_tampil"]), ("Draft", True, f"#{b['m_id']}"))
        self.assertEqual(baris[("RS Sintetis Alfa", 1)]["status_label"], "Selesai")
        self.assertFalse(baris[("RS Sintetis Alfa", 1)]["ulang"])
        fb = baris[("Klinik Baru Sintetis", 1)]
        self.assertEqual((fb["kategori_label"], fb["formulir_label"]), ("Faskes Baru", "Formulir RS"))
        self.assertEqual(baris[("Klinik Sintetis Gamma", 1)]["kategori_label"], "Pratama")
        pl = baris[("PLKB Sintetis Satu", 1)]
        self.assertEqual((pl["kategori_label"], pl["m_kantor"], pl["status_label"], pl["formulir_label"]),
                         ("PLKB", "CABANG UJI A1", "Sedang diisi", "Formulir PLKB"))
        self.assertTrue(pl["id_tampil"].startswith("PLKB-") and len(pl["id_tampil"]) == 13)

    def test_urutan_terbaru_dulu(self):
        sekarang = timezone.now()
        Kredensial.objects.filter(pk=self.k1.pk).update(created_at=sekarang + timedelta(days=1))
        self.assertEqual(self.buka().context["baris"][0]["m_id"], str(self.k1.pk))

    def test_terakhir_disimpan_memperhitungkan_isian_formulir(self):
        nanti = timezone.now() + timedelta(days=2)
        IdentitasPLKK.objects.create(kredensial=self.k1)
        IdentitasPLKK.objects.filter(kredensial=self.k1).update(updated_at=nanti)
        baris = {b["m_id"]: b for b in self.buka().context["baris"]}
        self.assertEqual(baris[str(self.k1.pk)]["terakhir_disimpan"], nanti)
        lain = [b for b in baris.values() if b["m_id"] != str(self.k1.pk) and b["m_sumber"] == "KREDENSIAL"][0]
        self.assertEqual(lain["terakhir_disimpan"], lain["m_diubah"])  # tanpa isian: waktu baris itu sendiri

    def test_pencarian_nama_kode_dan_kantor(self):
        self.assertEqual(self.nama_baris(q="alfa"), {"RS Sintetis Alfa"})
        self.assertEqual(self.nama_baris(q="KL-001"), {"Klinik Sintetis Gamma"})
        self.assertEqual(self.nama_baris(q="cabang uji a2"), {"RS Sintetis Beta"})
        self.assertEqual(self.nama_baris(q="plkb sintetis"), {"PLKB Sintetis Satu"})
        self.assertEqual(self.nama_baris(q="tidak-ada-sama-sekali"), set())

    def test_pencarian_karakter_khusus_diperlakukan_sebagai_teks(self):
        for q in ("%", "_", "'; DROP TABLE kredensial_kredensial; --", "\\", "<script>x</script>"):
            with self.subTest(q=q):
                self.assertEqual(self.nama_baris(q=q), set())
        self.assertEqual(Kredensial.objects.count(), 5)
        self.assertNotContains(self.buka(q="<script>x</script>"), "<script>x</script>")  # di-escape

    def test_filter_wilayah_dan_kantor_cabang(self):
        self.assertEqual(self.nama_baris(wilayah=self.w_a.pk), {"RS Sintetis Alfa", "RS Sintetis Beta", "PLKB Sintetis Satu"})
        self.assertEqual(self.nama_baris(wilayah=self.w_b.pk), {"Klinik Sintetis Gamma", "Klinik Baru Sintetis"})
        self.assertEqual(self.nama_baris(kantor=self.k_a1.pk), {"RS Sintetis Alfa", "PLKB Sintetis Satu"})
        self.assertEqual(self.nama_baris(kantor=self.k_a2.pk), {"RS Sintetis Beta"})
        self.assertEqual(self.nama_baris(wilayah=self.w_a.pk, kantor=self.k_a2.pk), {"RS Sintetis Beta"})

    def test_kantor_di_luar_wilayah_terpilih_ditolak_dan_diabaikan(self):
        r = self.buka(wilayah=self.w_a.pk, kantor=self.k_b1.pk)
        self.assertIn("kantor", r.context["form"].errors)
        self.assertContains(r, "tidak berada pada wilayah")
        # Kantor yang tidak valid diabaikan, wilayah yang valid tetap dipakai.
        self.assertEqual({b["m_nama"] for b in r.context["baris"]}, {"RS Sintetis Alfa", "RS Sintetis Beta", "PLKB Sintetis Satu"})

    def test_filter_jenis(self):
        self.assertEqual(self.nama_baris(jenis="RS"), {"RS Sintetis Alfa", "RS Sintetis Beta"})
        self.assertEqual(self.nama_baris(jenis="PRATAMA"), {"Klinik Sintetis Gamma"})
        self.assertEqual(self.nama_baris(jenis="FASKES_BARU"), {"Klinik Baru Sintetis"})
        self.assertEqual(self.nama_baris(jenis="PLKB"), {"PLKB Sintetis Satu"})
        self.assertEqual(len(self.buka().context["baris"]), 6)

    def test_filter_periode_dan_status(self):
        self.assertEqual(self.nama_baris(periode=2026), {"RS Sintetis Beta"})
        self.assertEqual(self.nama_baris(status="COMPLETED"), {"RS Sintetis Alfa"})
        self.assertEqual(self.nama_baris(status="IN_PROGRESS"), {"PLKB Sintetis Satu"})  # status turunan PLKB ikut terfilter
        self.assertEqual(len(self.buka(status="DRAFT").context["baris"]), 4)

    def test_filter_digabung_dan_statistik_mengikuti_filter(self):
        s = self.stat(jenis="RS", wilayah=self.w_a.pk, q="alfa")
        self.assertEqual((s["faskes_unik"], s["plkb_unik"], s["total_pengajuan"], s["pengajuan_ulang"]), (1, 0, 2, 1))
        s = self.stat(jenis="PLKB")
        self.assertEqual((s["faskes_unik"], s["plkb_unik"], s["total_pengajuan"]), (0, 1, 1))

    def test_nilai_filter_tidak_valid_diabaikan_tanpa_galat(self):
        for parameter in ({"wilayah": "abc"}, {"wilayah": "999999"}, {"kantor": "-1"}, {"jenis": "XYZ"}, {"periode": "1990"},
                          {"status": "HACK"}, {"q": "x" * 500}, {"halaman": "abc"}, {"halaman": "-5"}, {"halaman": "99999"}):
            with self.subTest(parameter=parameter):
                r = self.buka(**parameter)
                self.assertEqual(len(r.context["baris"]), 6)
                if "halaman" not in parameter:
                    self.assertTrue(r.context["filter_tidak_valid"])

    def test_pilihan_filter_hanya_wilayah_nyata_dan_dikelompokkan_per_wilayah(self):
        form = self.buka().context["form"]
        wilayah = [nama for _, nama in form.fields["wilayah"].choices]
        self.assertEqual(wilayah, ["Semua wilayah", "KANWIL UJI A", "KANWIL UJI B"])
        kelompok = {nama: [k for _, k in daftar] for nama, daftar in form.fields["kantor"].choices if isinstance(daftar, list)}
        self.assertEqual(kelompok, {"KANWIL UJI A": ["CABANG UJI A1", "CABANG UJI A2"], "KANWIL UJI B": ["CABANG UJI B1"]})
        self.assertEqual([p for p, _ in form.fields["periode"].choices], ["", "2027", "2026"])


@override_settings(**PRODUCTION, **CEPAT)
class PaginationTests(DasborBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for i in range(1, 121):  # 120 pengajuan RS (nomor 1..120) + 30 PLKB
            cls.rs(cls.rs_1 if i % 2 else cls.rs_2, i if i % 2 else i, periode=2027)
        for i in range(1, 31):
            cls.plkb(cls.w_a, cls.k_a1, f"PLKB Banyak {i}", 1)

    def test_pagination_50_per_halaman_lintas_dua_sumber_tanpa_duplikat(self):
        semua = []
        for nomor in (1, 2, 3):
            r = self.buka(halaman=nomor)
            semua.extend((b["m_sumber"], b["m_id"]) for b in r.context["baris"])
            self.assertLessEqual(len(r.context["baris"]), 50)
        self.assertEqual(len(semua), 150)
        self.assertEqual(len(set(semua)), 150)  # setiap pengajuan tepat sekali
        self.assertEqual(self.buka().context["page"].paginator.num_pages, 3)

    def test_tautan_halaman_mempertahankan_filter(self):
        r = self.buka(jenis="RS", wilayah=self.w_a.pk, halaman=1)
        self.assertContains(r, "jenis=RS")
        self.assertRegex(r.content.decode(), r"\?(?:[^\"]*&amp;)?halaman=2")
        self.assertNotContains(r, "halaman=1&amp;halaman")  # parameter halaman lama tidak digandakan

    def test_halaman_di_luar_rentang_menampilkan_halaman_terakhir(self):
        self.assertEqual(self.buka(halaman=999).context["page"].number, 3)


@override_settings(**PRODUCTION, **CEPAT)
class PrivasiTests(DasborBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.k = cls.rs(cls.rs_1, 1)
        IdentitasPLKK.objects.create(kredensial=cls.k, alamat="Jl. Rahasia 99", email="rahasia-rs@contoh.test",
                                     nomor_telepon="0800-RAHASIA", npwp="99.999.999.9-999.999")
        IdentitasPemilik.objects.create(kredensial=cls.k, nama_pemilik_pimpinan="Pemilik Rahasia", email="pemilik-rahasia@contoh.test")
        cls.p = cls.plkb(cls.w_a, cls.k_a1, "PLKB Privasi", 1)
        KredensialPLKB.objects.filter(pk=cls.p.pk).update(identitas={"alamat": "Alamat PLKB Rahasia", "email": "plkb-rahasia@contoh.test"},
                                                          jawaban={"x": "jawaban-rahasia"})

    def test_data_pribadi_tidak_pernah_tampil(self):
        html = self.buka().content.decode()
        for rahasia in ("rahasia-rs@contoh.test", "pemilik-rahasia@contoh.test", "plkb-rahasia@contoh.test", "Jl. Rahasia 99",
                        "0800-RAHASIA", "99.999.999.9-999.999", "Pemilik Rahasia", "Alamat PLKB Rahasia", "jawaban-rahasia"):
            self.assertNotIn(rahasia, html)
        r = self.buka(q="rahasia")  # pencarian tidak boleh menjangkau data pribadi
        self.assertEqual(r.context["baris"], [])

    def test_tidak_ada_tautan_ke_kredensial_dokumen_atau_unduhan(self):
        html = self.buka().content.decode()
        self.assertNotRegex(html, r"/kredensial/\d+")
        self.assertNotRegex(html, r"/plkb/[0-9a-f-]{20,}")
        # Kata "export" hanya boleh muncul sebagai label status ("Siap export PDF"), tidak pernah di tautan/aksi.
        tujuan = re.findall(r'(?:href|action|src)="([^"]*)"', html)
        for url in tujuan:
            # Tab daftar (?tab=dihapus) diizinkan; tautan aksi draft hanya untuk akun berizin kelola (lihat test_hapus_draft_monitoring).
            # Tautan rincian Kanwil/Kantor Cabang (hanya ID numerik master wilayah/kantor) juga diizinkan.
            self.assertRegex(url, r"^(/bpjstkoklokem/(kanwil/\d+/(cabang/\d+/|belum-terpetakan/)?|[a-z]*/?)(\?[^\s]*)?|/static/[^\s]+|\?[^\s]*|data:,|)$", url)
        gabungan = " ".join(tujuan).lower()
        for kata in ("unduh", "dokumen-akhir", "/pdf", "ekspor", "media"):
            self.assertNotIn(kata, gabungan)

    def test_uuid_plkb_penuh_tidak_ditampilkan(self):
        html = self.buka().content.decode()
        self.assertNotIn(str(self.p.pk), html)
        self.assertNotIn(self.p.pk.hex, html)
        self.assertIn(f"PLKB-{self.p.pk.hex[:8]}", html)


@override_settings(**PRODUCTION, **CEPAT)
class AlurNyataTests(DataMonitoring, TestCase):
    """Pengajuan dibuat lewat form publik (RS dua kali dari dua browser, PLKB dua kali) lalu dibaca dashboard monitoring."""

    @classmethod
    def setUpTestData(cls):
        cls.siapkan_data()
        akun()

    def kirim_rs(self, klien):
        return klien.post(reverse("kredensial:baru"), {"wilayah": self.w_a.pk, "kantor": self.k_a1.pk, "faskes": self.rs_1.pk, "periode": 2027})

    def kirim_plkb(self, klien):
        return klien.post(reverse("plkb:baru"), {"wilayah": self.w_a.pk, "kantor": self.k_a1.pk, "nama": "PLKB Alur Nyata", "periode": 2027})

    def test_pengajuan_ulang_dari_browser_lain_dihitung_benar(self):
        a, b = Client(), Client()
        self.assertEqual(self.kirim_rs(a).status_code, 302)
        self.assertEqual(self.kirim_rs(b).status_code, 302)  # browser lain, faskes + periode sama
        self.assertEqual(self.kirim_rs(a).status_code, 302)
        self.assertEqual(self.kirim_plkb(a).status_code, 302)
        self.assertEqual(self.kirim_plkb(b).status_code, 302)

        pemantau = Client()
        masuk(pemantau)
        s = pemantau.get(reverse("monitoring:dashboard")).context["statistik"]
        self.assertEqual((s["faskes_unik"], s["plkb_unik"], s["total_pengajuan"], s["pengajuan_ulang"]), (1, 1, 5, 3))
        baris = pemantau.get(reverse("monitoring:dashboard")).context["baris"]
        self.assertEqual(sorted((b_["m_kategori"], b_["m_nomor"]) for b_ in baris),
                         [("PLKB", 1), ("PLKB", 2), ("RS", 1), ("RS", 2), ("RS", 3)])
        # Monitoring tidak membuka milik siapa pun: pemantau tetap 404 pada kredensial milik browser a.
        pk = Kredensial.objects.order_by("pk").first().pk
        self.assertEqual(pemantau.get(reverse("kredensial:detail", args=[pk])).status_code, 404)
        self.assertEqual(a.get(reverse("kredensial:detail", args=[pk])).status_code, 200)

    def test_dashboard_tidak_mengubah_data_lama(self):
        a = Client()
        self.kirim_rs(a)
        self.kirim_plkb(a)
        sebelum = (list(Kredensial.objects.values()), list(KredensialPLKB.objects.values()))
        pemantau = Client()
        masuk(pemantau)
        for _ in range(3):
            pemantau.get(reverse("monitoring:dashboard"), {"q": "alur"})
        self.assertEqual((list(Kredensial.objects.values()), list(KredensialPLKB.objects.values())), sebelum)
