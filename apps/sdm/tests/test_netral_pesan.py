"""Warning dokter umum (0/6) dinetralkan: kondisi backend sama, redaksi tidak menyebut angka batas atau alasan penilaian.

Review, Detail, dan Arsip TIDAK diubah (skor akhir tetap tampil di sana); yang diuji hanya redaksi pesan, bahwa kondisi
peringatan tidak berubah, dan bahwa backend scoring tetap sama.
"""

import re

from django.urls import reverse

from apps.kredensial import review
from apps.scoring import sdm as aturan
from apps.sdm import services
from apps.sdm.tests.base import jawaban_manual
from apps.sdm.tests.test_jumlah import JUMLAH_STANDAR, JumlahTestBase
from apps.kredensial.tests.test_review import ReviewTestBase
from apps.sdm.tests.base import daftar_dokter_umum

NETRAL = services.PESAN_JUMLAH_UMUM_KONFIRMASI
KATA_TERLARANG = ("tepat 6", "tepat 0", "penilaian", "aturan", "score", "skor", "kategori", "dokter umum 0", "dokter umum 6")


def teks_alert(html):
    """Teks seluruh blok peringatan/error (bukan seluruh halaman) agar angka lain di halaman tidak ikut terhitung."""
    blok = re.findall(r'<(?:div|p)[^>]*class="[^"]*alert[^"]*"[^>]*>(.*?)</(?:div|p)>', html, flags=re.S)
    return re.sub(r"<[^>]+>", " ", " ".join(blok))


class WarningDokterUmumBaruTests(JumlahTestBase):
    def simpan_draft(self, umum):
        services.simpan_aspek_sdm(self.segar(), jawaban_manual(), oleh=self.admin, lengkap=False, jumlah={**JUMLAH_STANDAR, "jumlah_dokter_umum": umum})

    def test_pesan_netral_dan_muncul_pada_kondisi_yang_sama(self):
        for umum, harus_muncul in ((0, True), (1, False), (5, False), (6, False), (7, False), (1000, False)):
            with self.subTest(umum=umum):
                self.simpan_draft(umum)
                html = self.client.get(self.url_sdm).content.decode()
                self.assertEqual("PERLU KONFIRMASI" in html, harus_muncul)
                self.assertEqual(NETRAL in html, harus_muncul)
                for kata in KATA_TERLARANG:
                    self.assertNotIn(kata, teks_alert(html).lower())

    def test_penolakan_simpan_lanjutkan_netral_dan_tetap_menolak(self):
        self.upload_rekap()
        for umum in (0,):
            with self.subTest(umum=umum):
                response = self.post_sdm("simpan_lanjut", jumlah={**JUMLAH_STANDAR, "jumlah_dokter_umum": umum})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, NETRAL)
                self.assertIsNone(self.aspek().nilai_aspek_a)  # kondisi backend tidak berubah: tetap ditolak
                for kata in KATA_TERLARANG:
                    self.assertNotIn(kata, teks_alert(response.content.decode()).lower())

    def test_service_menolak_dengan_pesan_netral(self):
        self.upload_rekap()
        for umum in (0,):
            with self.assertRaises(services.SDMTidakValid) as ctx:
                self.simpan({**JUMLAH_STANDAR, "jumlah_dokter_umum": umum})
            self.assertEqual(ctx.exception.errors["__all__"], [NETRAL])

    def test_review_dan_detail_memakai_pesan_netral_kondisi_tetap(self):
        self.lengkapi_baru()
        self.simpan_draft(0)
        bagian = review.susun_review(self.segar()).per_kode["sdm"]
        self.assertEqual(bagian.status, review.STATUS_PERLU_KONFIRMASI)  # kondisi backend sama
        self.assertTrue(any(NETRAL in a for a in bagian.alasan))
        self.assertFalse(any("tepat 6" in a for a in bagian.alasan))
        for nama in ("kredensial:review", "kredensial:detail"):
            html = self.client.get(reverse(nama, args=[self.kredensial.pk])).content.decode()
            self.assertIn(NETRAL, html)
            self.assertNotIn("tepat 6", html)

    def test_backend_scoring_dan_katalog_pesan_tidak_berubah(self):
        # Kondisi dan teks di lapisan scoring TIDAK diubah; hanya redaksi yang tampil ke pengguna.
        self.assertEqual(aturan.nilai_jumlah_dokter_umum(0)[1], aturan.STATUS_PERLU_KONFIRMASI)
        self.assertEqual(aturan.nilai_jumlah_dokter_umum(0)[1], aturan.STATUS_PERLU_KONFIRMASI)
        self.assertEqual(aturan.nilai_jumlah_dokter_umum(0)[2], aturan.PESAN_DOKTER_UMUM_0)
        self.assertEqual(aturan.PESAN_DOKTER_UMUM_0, "Perlu konfirmasi aturan jumlah dokter umum 0 (belum ada aturan penilaian)")
        self.assertEqual([aturan.nilai_jumlah_dokter_umum(n)[0] for n in (1, 5, 7, 10**9)], [1, 1, 2, 2])


class WarningDokterUmumLamaTests(ReviewTestBase):
    def test_sdm_lama_dan_review_final_daftar_netral(self):
        self.finalkan(daftar_dokter_umum(0))
        for nama in ("sdm:sdm", "sdm:review"):
            html = self.client.get(reverse(nama, args=[self.kredensial.pk])).content.decode()
            self.assertIn("PERLU KONFIRMASI", html)  # kondisi sama
            self.assertIn(NETRAL, html)
            for kata in KATA_TERLARANG:
                self.assertNotIn(kata, teks_alert(html).lower())
        # frasa lunak pada daftar dokter lama dihapus
        self.assertNotIn("tidak memengaruhi nilai", self.client.get(reverse("sdm:review", args=[self.kredensial.pk])).content.decode())

    def test_lanjut_ditolak_netral_alur_lama(self):
        self.finalkan(daftar_dokter_umum(0))
        with self.assertRaises(services.SDMTidakValid) as ctx:
            services.simpan_aspek_sdm(self.segar(), jawaban_manual(), oleh=self.admin, lengkap=True)
        self.assertEqual(ctx.exception.errors["__all__"], [NETRAL])

    def test_tidak_muncul_untuk_jumlah_lain(self):
        self.finalkan(daftar_dokter_umum(3))
        html = self.client.get(reverse("sdm:sdm", args=[self.kredensial.pk])).content.decode()
        self.assertNotIn(NETRAL, html)
        self.assertNotIn("PERLU KONFIRMASI", html)
