"""Nilai scoring disembunyikan dari halaman PENGISIAN (Sarpras, Aspek Lainnya), tetapi scoring tidak berubah.

Review, ringkasan, dan PDF tetap menampilkan/memakai nilai yang sama persis seperti sebelumnya (a=17, b=57,
c=8 -> total 255 / 319 = 79,94% -> A untuk data lengkap standar ReviewTestBase).
"""

import re

from django.urls import reverse

from apps.aspek_lainnya import katalog as katalog_lainnya
from apps.kredensial import review
from apps.sarpras import katalog as katalog_sarpras
from apps.sarpras import services as sarpras_services
from apps.aspek_lainnya import services as lainnya_services

from .test_review import ReviewTestBase


class FormPengisianTanpaNilaiTests(ReviewTestBase):
    def halaman(self, nama):
        return self.client.get(reverse(nama, args=[self.kredensial.pk]))

    def test_sarpras_dan_lainnya_tidak_menampilkan_nilai_scoring(self):
        self.lengkapi()  # semua terisi (nilai tertinggi) agar subtotal/nilai final ada di backend
        for nama, kode in (("sarpras:sarpras", "sarpras"), ("aspek_lainnya:aspek_lainnya", "lainnya")):
            with self.subTest(halaman=nama):
                response = self.halaman(nama)
                html = response.content.decode()
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("nilai-pilihan", html)
                self.assertNotIn("<th>Nilai</th>", html)
                self.assertNotIn('data-label="Nilai"', html)
                for teks in ("Subtotal", "subtotal", "maks.", "Nilai Aspek", "Ringkasan Nilai", "Tercatat saat", "angka di samping", "nilai sesuai formulir"):
                    self.assertNotIn(teks, html)
                # radio, value, dan label tetap ada
                self.assertGreater(len(re.findall(rf'name="{kode}-[a-z_]+" value="(?:YA|TIDAK)"', html)), 0)
                self.assertIn("<span>Ya</span></label>", html)
                self.assertIn("<span>Tidak</span></label>", html)
                self.assertIn('value="simpan" class="btn btn--primary">Simpan</button>', html)
                self.assertIn("checked", html)  # jawaban tersimpan tetap terpilih

    def test_riwayat_penyimpanan_tidak_memuat_nilai(self):
        self.lengkapi()
        for nama in ("sarpras:sarpras", "aspek_lainnya:aspek_lainnya"):
            html = self.halaman(nama).content.decode()
            self.assertIn("Riwayat penyimpanan", html)
            self.assertNotRegex(html, r"Nilai \([bc]\)")

    def test_sdm_baru_pilihan_ya_tidak_tetap_tanpa_angka(self):
        html = self.halaman("sdm:sdm").content.decode()
        self.assertNotIn("nilai-pilihan", html)
        self.assertIn('name="sdm-apoteker"', html)


class ScoringTidakBerubahTests(ReviewTestBase):
    def test_nilai_internal_dan_hasil_review_identik(self):
        self.lengkapi()

        sarpras = sarpras_services.evaluasi_sarpras(aspek=self.segar().aspek_sarpras)
        lainnya = lainnya_services.evaluasi_aspek_lainnya(aspek=self.segar().aspek_lainnya)
        self.assertEqual((sarpras.nilai_aspek, sarpras.nilai_maks), (57, 57))
        self.assertEqual((lainnya.nilai_aspek, lainnya.nilai_maks), (8, 8))
        self.assertEqual(katalog_sarpras.NILAI_MAKS, 57)
        self.assertEqual(katalog_lainnya.NILAI_MAKS, 8)

        hasil = review.susun_review(self.segar()).hasil
        self.assertTrue(hasil.is_final)
        self.assertEqual((hasil.a, hasil.b, hasil.c), (17, 57, 8))
        self.assertEqual({k.kode: k.bobot for k in hasil.komponen}, {"a": 4, "b": 3, "c": 2})
        self.assertEqual((hasil.total, hasil.maksimum), (255, 319))
        self.assertEqual(hasil.kategori, "A")

    def test_membuka_halaman_pengisian_tidak_mengubah_nilai_tersimpan(self):
        self.lengkapi()
        sebelum = (
            self.segar().aspek_sarpras.nilai_aspek_b,
            self.segar().aspek_lainnya.nilai_aspek_c,
            self.segar().aspek_sdm.nilai_aspek_a,
        )
        self.client.get(reverse("sarpras:sarpras", args=[self.kredensial.pk]))
        self.client.get(reverse("aspek_lainnya:aspek_lainnya", args=[self.kredensial.pk]))
        sesudah = (
            self.segar().aspek_sarpras.nilai_aspek_b,
            self.segar().aspek_lainnya.nilai_aspek_c,
            self.segar().aspek_sdm.nilai_aspek_a,
        )
        self.assertEqual(sebelum, sesudah)
        self.assertEqual(sebelum, (57, 8, 17))

    def test_review_tetap_menampilkan_skor_bobot_total_persentase_kategori(self):
        self.lengkapi()
        response = self.client.get(reverse("kredensial:review", args=[self.kredensial.pk]))
        html = response.content.decode()
        for potongan in (
            '<span class="nilai-aspek__angka">17</span> / 33',
            '<span class="nilai-aspek__angka">57</span> / 57',
            '<span class="nilai-aspek__angka">8</span> / 8',
            "data-total>255 / 319<",
            "data-persentase>79,94%<",
            "data-kategori>A<",
            "Bobot",
        ):
            self.assertIn(potongan, html)
        self.assertContains(response, "(nilai 2)")  # rincian per butir Aspek Lainnya di Review tidak berubah

    def test_snapshot_export_memakai_nilai_yang_sama(self):
        from apps.export_pdf import snapshot

        self.lengkapi()
        review_ = review.susun_review(self.segar())
        snap = snapshot.susun_snapshot(self.segar(), review_, tanggal_acuan=self.hari_ini)
        self.assertEqual(snap["nilai"]["total"], 255)
        self.assertEqual(snap["nilai"]["maksimum"], 319)
        self.assertEqual(snap["sarpras"]["nilai_aspek"], 57)
        self.assertEqual(snap["aspek_lainnya"]["nilai_aspek"], 8)
        self.assertEqual({v["nilai"] for v in snap["aspek_lainnya"]["butir"].values()}, {2})
