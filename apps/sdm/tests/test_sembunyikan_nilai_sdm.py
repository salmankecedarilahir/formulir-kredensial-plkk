"""SDM: halaman pengisian (baru dan lama) tidak membocorkan nilai scoring; nilai internal tetap SAMA.

Yang disembunyikan hanya TAMPILAN: nilai Ya/Tidak, kolom Nilai, mapping jumlah dokter -> nilai, subtotal,
maksimum, bobot, dan ringkasan nilai. Scoring server-side, penyimpanan, Review, snapshot, dan PDF tidak berubah.
"""

import re

from django.test import Client
from django.urls import reverse

from apps.kredensial import review
from apps.kredensial.tests.test_review import ReviewTestBase
from apps.sdm import services as sdm_services
from apps.sdm.tests.base import jawaban_manual
from apps.sdm.tests.test_jumlah import JUMLAH_MAKS, JUMLAH_STANDAR, JumlahTestBase

# Frasa/elemen yang membocorkan nilai, mapping nilai, subtotal, maksimum, bobot, atau rumus pada halaman pengisian.
BOCOR_SDM = (
    "Nilai:", "Ringkasan Nilai", "Nilai Aspek", "Pembobotan", "subtotal", "Subtotal", "maks.", "dari 33", "/ 33",
    "1&ndash;5 dokter umum = 1", "1–5 dokter umum = 1", "lebih dari 6 = 2", "nilai-pilihan", "nilai-aspek",
)  # fmt: skip


def hidden_inputs(html):
    return re.findall(r'<input[^>]*type="hidden"[^>]*name="([^"]+)"', html)


class SDMBaruTanpaNilaiTests(JumlahTestBase):
    def assertBersih(self, html):
        for teks in BOCOR_SDM:
            self.assertNotIn(teks, html)
        self.assertNotIn("<th>Nilai</th>", html)
        self.assertNotRegex(html, r"data-(nilai|skor|score|poin|bobot)")
        self.assertEqual(set(hidden_inputs(html)), {"csrfmiddlewaretoken"})  # tidak ada hidden input skor baru
        self.assertNotIn("application/json", html)
        self.assertNotRegex(html, r"<script[^>]*>[^<]*(nilai|skor)")  # tidak ada JS inline pembawa skor

    def test_halaman_kosong_dan_terisi_bersih(self):
        self.assertBersih(self.client.get(self.url_sdm).content.decode())
        self.lengkapi_baru()  # nilai internal tercatat; tampilan tetap bersih
        self.assertBersih(self.client.get(self.url_sdm).content.decode())
        self.assertEqual(self.aspek().nilai_aspek_a, 17)  # nilai internal tetap tercatat

    def test_radio_ya_tidak_label_saja_dan_value_kode_internal(self):
        html = self.client.get(self.url_sdm).content.decode()
        for nama, label_ya in (("apoteker", "Ada"), ("tenaga_keamanan", "Ya"), ("sertifikasi_acls", "Ya")):
            radios = re.findall(rf'name="sdm-{nama}" value="([^"]+)"', html)
            self.assertEqual(radios, ["YA", "TIDAK"])  # value tetap kode internal, bukan angka
            self.assertRegex(html, rf'name="sdm-{nama}" value="YA"[^>]*> <span>{label_ya}</span></label>')
            self.assertRegex(html, rf'name="sdm-{nama}" value="TIDAK"[^>]*> <span>Tidak</span></label>')

    def test_peringatan_perlu_konfirmasi_tetap_operasional_tanpa_angka_nilai(self):
        self.lengkapi_baru()
        sdm_services.simpan_aspek_sdm(self.segar(), jawaban_manual(), oleh=self.admin, lengkap=False, jumlah={"jumlah_dokter_umum": 6})
        html = self.client.get(self.url_sdm).content.decode()
        self.assertIn("PERLU KONFIRMASI", html)  # alasan Simpan & Lanjutkan ditolak tetap terlihat
        self.assertBersih(html)

    def test_penolakan_6_dan_0_tetap_dengan_pesan(self):
        self.upload_rekap()
        response = self.post_sdm("simpan_lanjut", jumlah={**JUMLAH_STANDAR, "jumlah_dokter_umum": 6})
        self.assertContains(response, "perlu dikonfirmasi sebelum dapat dilanjutkan")
        self.assertBersih(response.content.decode())

    def test_csrf_tetap_403_tanpa_token(self):
        self.assertEqual(Client(enforce_csrf_checks=True).post(self.url_sdm, {"aksi": "simpan_draft"}).status_code, 403)


class SDMLamaTanpaNilaiTests(ReviewTestBase):
    def test_kolom_dan_ringkasan_nilai_tidak_tampil_pada_sdm_lama(self):
        self.lengkapi()  # alur lama: daftar dokter FINAL
        self.assertTrue(self.segar().aspek_sdm.memakai_daftar_dokter)
        response = self.client.get(reverse("sdm:sdm", args=[self.kredensial.pk]))
        html = response.content.decode()
        self.assertEqual(response.status_code, 200)
        for teks in BOCOR_SDM:
            self.assertNotIn(teks, html)
        self.assertNotIn("<th>Nilai</th>", html)
        self.assertNotIn('data-label="Nilai"', html)
        self.assertEqual(set(hidden_inputs(html)), {"csrfmiddlewaretoken"})
        # label Ya/Tidak (Ada/Tidak) dan jumlah tetap tampil
        self.assertIn("<span>Ada</span></label>", html)
        self.assertIn("<span>Tidak</span></label>", html)
        self.assertIn("dokter &rarr; <strong>Ada</strong>", html)

    def test_review_final_daftar_dokter_tanpa_angka_nilai_per_kategori(self):
        self.lengkapi()
        html = self.client.get(reverse("sdm:review", args=[self.kredensial.pk])).content.decode()
        self.assertNotRegex(html, r"<strong>(Ada|Tidak)</strong>\s*\(\d+\)")
        self.assertIn("<strong>Ada</strong>", html)
        self.assertIn("<strong>Tidak</strong>", html)
        self.assertNotIn("Nilai Aspek SDM (a)", html)

    def test_nilai_internal_sdm_lama_tidak_berubah(self):
        self.lengkapi()
        self.assertEqual(self.segar().aspek_sdm.nilai_aspek_a, 17)


class NilaiInternalSDMTidakBerubahTests(JumlahTestBase):
    NAMA = ("apoteker", "perawat", "tenaga_keamanan", "sertifikasi_hiperkes", "sertifikasi_btls")

    def butir(self):
        return {b.kode: b for b in sdm_services.evaluasi_sdm(self.segar()).butir}

    def test_ya_tetap_nilai_katalog_dan_tidak_tetap_nol(self):
        self.upload_rekap()
        self.simpan(manual=jawaban_manual("YA"))
        butir = self.butir()
        for nama in self.NAMA:
            self.assertEqual((butir[nama].nilai, butir[nama].keterangan), (1, "Ada" if nama in ("apoteker", "perawat") else "Ya"))
        self.simpan(manual=jawaban_manual("TIDAK"))
        butir = self.butir()
        for nama in self.NAMA:
            self.assertEqual((butir[nama].nilai, butir[nama].keterangan), (0, "Tidak"))

    def test_hasil_lengkap_standar_a17_b57_c8_total_255_persentase_kategori(self):
        self.lengkapi_baru(JUMLAH_STANDAR)
        h = review.susun_review(self.segar()).hasil
        self.assertEqual((h.a, h.b, h.c, h.total, h.maksimum), (17, 57, 8, 255, 319))
        self.assertEqual(str(h.persentase_tampil).replace(".", ","), "79,94")
        self.assertEqual(h.kategori, "A")
        self.assertEqual({k.kode: k.bobot for k in h.komponen}, {"a": 4, "b": 3, "c": 2})
        self.assertEqual(self.aspek().nilai_aspek_a, 17)

    def test_maksimum_33_57_8_total_319(self):
        self.lengkapi_baru(JUMLAH_MAKS)
        h = review.susun_review(self.segar()).hasil
        self.assertEqual((h.a, h.b, h.c, h.total), (33, 57, 8, 319))
        self.assertEqual(h.kategori, "A")

    def test_review_dan_snapshot_tetap_memuat_nilai(self):
        from apps.export_pdf import snapshot

        self.lengkapi_baru(JUMLAH_STANDAR)
        html = self.client.get(reverse("kredensial:review", args=[self.kredensial.pk])).content.decode()
        for potongan in ('<span class="nilai-aspek__angka">17</span> / 33', "data-total>255 / 319<", "data-persentase>79,94%<", "data-kategori>A<"):
            self.assertIn(potongan, html)
        snap = snapshot.susun_snapshot(self.segar(), review.susun_review(self.segar()), tanggal_acuan=self.hari_ini)
        self.assertEqual(snap["sdm"]["nilai_aspek"], 17)
        self.assertEqual(snap["sdm"]["dokter_umum"], {"jumlah": 3, "nilai": 1, "pilihan": "1_5"})
        self.assertEqual({v["nilai"] for v in snap["sdm"]["manual"].values()}, {1})
        self.assertEqual(snap["nilai"]["total"], 255)
