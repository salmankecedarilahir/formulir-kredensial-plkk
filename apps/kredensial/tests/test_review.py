"""Review keseluruhan + nilai kredensial (Tahap 7): halaman /kredensial/<pk>/review/, prasyarat hasil FINAL,
rumus (a x 4 + b x 3 + c x 2) / 319, kategori, keamanan, stepper, dan regresi alur Tahap 1-6.

Semua data fiktif: nama dokter fiktif, dokumen sintetis di storage temporary, ekstraktor palsu, dan
HARI_INI tetap (2026-10-07).
"""

from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.aspek_lainnya import services as lainnya_services
from apps.aspek_lainnya.models import AspekLainnya
from apps.aspek_lainnya.tests.base import jawaban_maks as lainnya_maks
from apps.aspek_lainnya.tests.base import jawaban_min as lainnya_min
from apps.documents import services as dokumen_services
from apps.documents.models import JenisDokumen
from apps.documents.tests.fixtures import HARI_INI, teks_izin, unggah_pdf
from apps.kredensial import legalitas, review
from apps.kredensial.models import (
    ITEM_LEGALITAS,
    AspekLegalitas,
    IdentitasPemilik,
    IdentitasPLKK,
    JawabanLegalitas,
    Kredensial,
    StatusKredensial,
)
from apps.kredensial.steps import susun_langkah
from apps.sarpras import services as sarpras_services
from apps.sarpras.models import AspekSarpras
from apps.sarpras.tests.base import jawaban_maks as sarpras_maks
from apps.sarpras.tests.base import jawaban_min as sarpras_min
from apps.scoring import kredensial as aturan
from apps.sdm import services as sdm_services
from apps.sdm.models import AspekSDM, JawabanSDM
from apps.sdm.tests.base import TEKS_DAFTAR_STANDAR, SDMTestMixin, daftar_dokter_umum, jawaban_manual, teks_daftar

from .base import IDENTITAS_LENGKAP

# Daftar standar SDMTestMixin: 3 dokter umum (nilai 1) + spesialis Penyakit dalam & Mata (2 kategori resmi)
# + 14 pilihan manual "Ya" -> a = 1 + 2 + 14 = 17. Sarpras maks. b = 57, Aspek Lainnya maks. c = 8.
A_STANDAR, B_MAKS, C_MAKS = 17, 57, 8
TOTAL_STANDAR = 17 * 4 + 57 * 3 + 8 * 2  # 68 + 171 + 16 = 255

# 7 dokter umum (nilai 2) + satu dokter per 17 kategori spesialis resmi -> a = 2 + 17 + 14 = 33.
GELAR_17 = ("PD", "B", "M", "THT-KL", "N", "JP", "KJ", "P", "OT", "U", "BS", "BTKV", "BM", "An", "KFR", "Rad", "GK")
NAMA_FIKTIF_17 = ("Agus", "Bella", "Candra", "Dewi", "Erwin", "Fitri", "Galih", "Hesti", "Iwan", "Joko", "Kirana",
                  "Lukman", "Mega", "Nanda", "Oki", "Putri", "Rizal")  # fmt: skip
TEKS_DAFTAR_MAKS = daftar_dokter_umum(
    7, spesialis=tuple(f"dr. {nama} Fiktif, Sp.{gelar}" for nama, gelar in zip(NAMA_FIKTIF_17, GELAR_17))
)


def pesan(response):
    return [m.message for m in response.context["messages"]]


class ReviewTestBase(SDMTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.url = reverse("kredensial:review", args=[self.kredensial.pk])

    # --- pengisian tiap bagian lewat service/halaman Tahap 2-6 (aturan tidak ditulis ulang) ----------
    def isi_identitas(self):
        response = self.client.post(
            reverse("kredensial:identitas", args=[self.kredensial.pk]), {"aksi": "simpan_lanjut", **IDENTITAS_LENGKAP}
        )
        self.assertEqual(response.status_code, 302)

    def isi_legalitas(self, **ubah):
        jawaban = {nama: JawabanLegalitas.TIDAK for nama in ITEM_LEGALITAS}
        jawaban.update(ubah)
        legalitas.simpan_legalitas(self.segar(), jawaban, oleh=self.admin, lengkap=True)

    def isi_sdm(self, teks=None):
        self.finalkan(teks)
        sdm_services.simpan_aspek_sdm(self.segar(), jawaban_manual(), oleh=self.admin, lengkap=True)

    def isi_sarpras(self, jawaban=None, lengkap=True):
        sarpras_services.simpan_aspek_sarpras(self.segar(), jawaban or sarpras_maks(), oleh=self.admin, lengkap=lengkap)

    def isi_lainnya(self, jawaban=None, lengkap=True):
        lainnya_services.simpan_aspek_lainnya(self.segar(), jawaban or lainnya_maks(), oleh=self.admin, lengkap=lengkap)

    def lengkapi(self, *, teks_sdm=None, sarpras=None, lainnya=None):
        self.isi_identitas()
        self.isi_legalitas()
        self.isi_sdm(teks_sdm)
        self.isi_sarpras(sarpras)
        self.isi_lainnya(lainnya)

    # --- pembacaan -------------------------------------------------------------------------------------
    def segar(self, kredensial=None):
        return Kredensial.objects.get(pk=(kredensial or self.kredensial).pk)

    def review(self, kredensial=None):
        return review.susun_review(self.segar(kredensial))

    def buka(self, url=None):
        response = self.client.get(url or self.url)
        self.assertEqual(response.status_code, 200)
        return response

    def assertBelumFinal(self, hasil, *potongan_alasan):
        self.assertFalse(hasil.is_final)
        self.assertIsNone(hasil.total)
        self.assertIsNone(hasil.persentase_exact)
        self.assertIsNone(hasil.kategori)
        semua = " | ".join(hasil.alasan_belum_siap)
        for potongan in potongan_alasan:
            self.assertIn(potongan, semua)

    def assertHalamanBelumSiap(self, response):
        self.assertContains(response, "BELUM SIAP DINILAI")
        self.assertNotContains(response, "data-kategori")
        self.assertNotContains(response, "data-total")
        self.assertNotContains(response, "Siap untuk proses dokumen akhir")
        self.assertNotContains(response, "kriteria--terpilih")


# ---------------------------------------------------------------------------
# Keamanan
# ---------------------------------------------------------------------------


class KeamananReviewTests(ReviewTestBase):
    def test_url_review(self):
        self.assertEqual(self.url, f"/kredensial/{self.kredensial.pk}/review/")

    def test_anonim_diarahkan_ke_login(self):
        self.client.logout()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)

    def test_user_bukan_admin_ditolak(self):
        user = get_user_model().objects.create_user("biasa", password="x", is_staff=False)
        self.client.force_login(user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)

    def test_kredensial_tidak_ada_404(self):
        url = reverse("kredensial:review", args=[self.kredensial.pk + 999])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {"total": 319}).status_code, 405)  # metode ditolak sebelum data dibaca

    def test_url_menentukan_kredensial_data_tidak_tercampur(self):
        self.lengkapi()
        lain = self.buat_kredensial(faskes=self.buat_faskes("K999", "RS Beta Fiktif"))
        url_lain = reverse("kredensial:review", args=[lain.pk])
        response = self.buka(url_lain)
        self.assertEqual(response.context["kredensial"], lain)
        self.assertFalse(response.context["hasil"].is_final)
        self.assertHalamanBelumSiap(response)
        self.assertContains(response, "RS Beta Fiktif")
        # Kredensial pertama tetap final dengan datanya sendiri.
        self.assertEqual(self.buka().context["hasil"].total, TOTAL_STANDAR)

    def test_post_nilai_palsu_ditolak_dan_tidak_dipercaya(self):
        self.lengkapi(sarpras=sarpras_min(), lainnya=lainnya_min())  # total = 17*4 + 0 + 0 = 68 -> C
        sebelum = (
            AspekSDM.objects.get(kredensial=self.kredensial).nilai_aspek_a,
            AspekSarpras.objects.get(kredensial=self.kredensial).nilai_aspek_b,
            AspekLainnya.objects.get(kredensial=self.kredensial).nilai_aspek_c,
            self.segar().status,
        )
        palsu = {"a": 33, "b": 57, "c": 8, "total": 319, "persentase": "100", "kategori": "A", "category": "A", "is_final": "1"}
        for metode in (self.client.post, self.client.put, self.client.patch, self.client.delete):
            with self.subTest(metode=metode.__name__):
                self.assertEqual(metode(self.url, palsu).status_code, 405)
        sesudah = (
            AspekSDM.objects.get(kredensial=self.kredensial).nilai_aspek_a,
            AspekSarpras.objects.get(kredensial=self.kredensial).nilai_aspek_b,
            AspekLainnya.objects.get(kredensial=self.kredensial).nilai_aspek_c,
            self.segar().status,
        )
        self.assertEqual(sebelum, sesudah)
        # Query string juga tidak dipercaya: nilai tetap dihitung server.
        hasil = self.buka(self.url + "?total=319&kategori=A&a=33").context["hasil"]
        self.assertEqual((hasil.total, hasil.kategori), (68, aturan.KATEGORI_C))

    def test_post_halaman_aspek_dengan_skor_palsu_tidak_dipakai(self):
        self.isi_identitas()
        self.isi_legalitas()
        self.isi_sdm()
        self.isi_sarpras(sarpras_min())
        data = {f"lainnya-{k}": v for k, v in lainnya_min().items()}
        self.client.post(
            reverse("aspek_lainnya:aspek_lainnya", args=[self.kredensial.pk]),
            {"aksi": "simpan_lanjut", **data, "nilai_aspek_c": 8, "total": 319, "kategori": "A"},
        )
        hasil = self.buka().context["hasil"]
        self.assertEqual((hasil.c, hasil.total, hasil.kategori), (0, 68, aturan.KATEGORI_C))


# ---------------------------------------------------------------------------
# Review saat data belum lengkap
# ---------------------------------------------------------------------------


class ReviewBelumLengkapTests(ReviewTestBase):
    def test_review_dapat_dibuka_saat_kosong_dan_menampilkan_alasan(self):
        response = self.buka()
        self.assertHalamanBelumSiap(response)
        hasil = response.context["hasil"]
        self.assertBelumFinal(
            hasil,
            "Identitas PLKK belum lengkap",
            "Identitas Pemilik belum lengkap",
            "Legalitas: 8 dari 8 butir belum dijawab.",
            "Daftar dokter aktif belum FINAL",
            "Sarana dan Prasarana: 42 dari 42 butir belum dijawab.",
            "Aspek Lainnya: 4 dari 4 butir belum dijawab.",
        )
        for alasan in hasil.alasan_belum_siap:
            self.assertContains(response, alasan)
        for judul in ("A. Identitas", "B. Aspek Legalitas", "C. Sumber Daya Manusia", "D. Sarana dan Prasarana",
                      "E. Aspek Lainnya", "F. Hasil Akhir"):  # fmt: skip
            self.assertContains(response, judul)

    def test_bagian_belum_lengkap_tidak_dianggap_0(self):
        response = self.buka()
        hasil = response.context["hasil"]
        self.assertEqual((hasil.a, hasil.b, hasil.c), (None, None, None))
        self.assertEqual((hasil.weighted_a, hasil.weighted_b, hasil.weighted_c), (None, None, None))
        self.assertContains(response, "Belum final", count=3)
        self.assertContains(response, "tidak</strong> dianggap bernilai 0", html=False)

    def test_tiga_aspek_lengkap_tetapi_identitas_dan_legalitas_belum_tetap_tidak_final(self):
        self.isi_sdm()
        self.isi_sarpras()
        self.isi_lainnya()
        hasil = self.review()
        self.assertEqual((hasil.hasil.a, hasil.hasil.b, hasil.hasil.c), (A_STANDAR, B_MAKS, C_MAKS))
        self.assertBelumFinal(hasil.hasil, "Identitas PLKK belum lengkap", "Legalitas")
        response = self.buka()
        self.assertHalamanBelumSiap(response)
        self.assertContains(response, '<span class="nilai-aspek__angka">17</span> / 33', html=False)

    def test_identitas_plkk_belum_lengkap_menahan_hasil_akhir(self):
        self.lengkapi()
        IdentitasPLKK.objects.filter(kredensial=self.kredensial).update(npwp="", alamat="")
        hasil = self.review().hasil
        self.assertBelumFinal(hasil, "Identitas PLKK belum lengkap: Alamat, NPWP.")
        self.assertEqual(len(hasil.alasan_belum_siap), 1)
        self.assertHalamanBelumSiap(self.buka())

    def test_identitas_pemilik_belum_lengkap_menahan_hasil_akhir(self):
        self.lengkapi()
        IdentitasPemilik.objects.filter(kredensial=self.kredensial).update(nama_pemilik_pimpinan="")
        self.assertBelumFinal(self.review().hasil, "Identitas Pemilik belum lengkap: Nama Pemilik/Pimpinan.")

    def test_legalitas_belum_lengkap_menahan_hasil_akhir(self):
        self.lengkapi()
        AspekLegalitas.objects.filter(kredensial=self.kredensial).update(npwp=JawabanLegalitas.BELUM_DIJAWAB)
        hasil = self.review().hasil
        self.assertBelumFinal(hasil, "Legalitas: 1 dari 8 butir belum dijawab.")
        self.assertEqual((hasil.a, hasil.b, hasil.c), (A_STANDAR, B_MAKS, C_MAKS))  # aspek bernilai tetap utuh

    def test_legalitas_ya_tanpa_dokumen_terverifikasi_menahan_hasil_akhir(self):
        self.lengkapi()
        # Jawaban Ya draft (sementara) pada Izin Operasional tanpa dokumen terverifikasi: aturan Tahap 3.
        AspekLegalitas.objects.filter(kredensial=self.kredensial).update(izin_operasional=JawabanLegalitas.YA)
        self.assertFalse(legalitas.legalitas_lengkap(self.segar()))
        self.assertBelumFinal(self.review().hasil, "Legalitas butir 1 (Surat Izin Operasional): Jawaban Ya memerlukan")

    def test_legalitas_izin_kedaluwarsa_menahan_hasil_akhir(self):
        izin = dokumen_services.upload_dokumen(
            kredensial=self.kredensial, jenis=JenisDokumen.IZIN_OPERASIONAL, berkas=unggah_pdf(), oleh=self.admin
        )
        self.ekstraktor.teks = teks_izin()
        dokumen_services.proses_ekstraksi(izin)
        dokumen_services.konfirmasi_dokumen(
            izin, {"nomor": "1/UJI/2025", "tanggal_berakhir": HARI_INI + timedelta(days=30)}, oleh=self.admin
        )
        self.isi_identitas()
        self.isi_legalitas(izin_operasional=JawabanLegalitas.YA)
        self.ekstraktor.teks = TEKS_DAFTAR_STANDAR
        self.isi_sdm()
        self.isi_sarpras()
        self.isi_lainnya()
        hasil = self.review()
        self.assertTrue(hasil.hasil.is_final)
        self.assertEqual(hasil.per_kode["legalitas"].peringatan, [])

        # Waktu berjalan: izin yang dulu berlaku kini kedaluwarsa (aturan Tahap 3, tanggal acuan hari ini).
        nanti = HARI_INI + timedelta(days=31)
        with mock.patch("apps.documents.masa_berlaku.hari_ini", return_value=nanti):
            hasil = self.review()
            self.assertBelumFinal(hasil.hasil, "Legalitas butir 1 (Surat Izin Operasional)", "kedaluwarsa")
            self.assertTrue(any("Kedaluwarsa" in p for p in hasil.per_kode["legalitas"].peringatan))
            response = self.buka()
            self.assertHalamanBelumSiap(response)
            self.assertContains(response, "Peringatan dokumen")
            self.assertEqual(response.context["langkah"][5]["keterangan"], "Belum siap dinilai")

    def test_dokumen_belum_terverifikasi_dengan_jawaban_tidak_hanya_peringatan(self):
        self.lengkapi()
        dokumen_services.upload_dokumen(kredensial=self.kredensial, jenis=JenisDokumen.SIP, berkas=unggah_pdf(), oleh=self.admin)
        hasil = self.review()
        self.assertTrue(hasil.hasil.is_final)  # jawaban SIP "Tidak": aturan Tahap 3 tetap valid
        self.assertEqual(len(hasil.per_kode["legalitas"].peringatan), 1)
        self.assertIn("Surat Izin Praktik", hasil.per_kode["legalitas"].peringatan[0])
        self.assertContains(self.buka(), "Peringatan dokumen")

    def test_sdm_belum_final_menahan_hasil_akhir(self):
        self.lengkapi()
        sdm_services.kembali_ke_tahap_1(self.segar(), oleh=self.admin)
        self.assertBelumFinal(self.review().hasil, "SDM: Daftar dokter aktif belum FINAL")

    def test_sdm_pilihan_manual_belum_dijawab_menahan_hasil_akhir(self):
        self.lengkapi()
        AspekSDM.objects.filter(kredensial=self.kredensial).update(sertifikasi_hiperkes=JawabanSDM.BELUM_DIJAWAB)
        self.assertBelumFinal(self.review().hasil, "SDM: 1 dari 14 pilihan")

    def _sdm_dokter_umum(self, jumlah):
        self.isi_identitas()
        self.isi_legalitas()
        self.finalkan(daftar_dokter_umum(jumlah))
        # Simpan & Lanjutkan SDM ditolak (aturan Tahap 4); pilihan manual hanya dapat disimpan sebagai draft.
        with self.assertRaises(sdm_services.SDMTidakValid):
            sdm_services.simpan_aspek_sdm(self.segar(), jawaban_manual(), oleh=self.admin, lengkap=True)
        sdm_services.simpan_aspek_sdm(self.segar(), jawaban_manual(), oleh=self.admin, lengkap=False)
        self.isi_sarpras()
        self.isi_lainnya()
        return self.review()

    def test_dokter_umum_0_perlu_konfirmasi_menahan_hasil_akhir(self):
        hasil = self._sdm_dokter_umum(0)
        sdm = hasil.per_kode["sdm"]
        self.assertEqual(sdm.status, review.STATUS_PERLU_KONFIRMASI)
        self.assertIsNone(sdm.nilai)  # tidak ada nilai otomatis
        self.assertBelumFinal(hasil.hasil, "SDM PERLU KONFIRMASI", "dokter umum 0")
        self.assertIsNone(hasil.hasil.a)
        response = self.buka()
        self.assertHalamanBelumSiap(response)
        self.assertContains(response, "PERLU KONFIRMASI")

    def test_dokter_umum_6_perlu_konfirmasi_menahan_hasil_akhir(self):
        hasil = self._sdm_dokter_umum(6)
        self.assertEqual(hasil.per_kode["sdm"].status, review.STATUS_PERLU_KONFIRMASI)
        self.assertBelumFinal(hasil.hasil, "SDM PERLU KONFIRMASI", "dokter umum tepat 6")
        self.assertIsNone(hasil.hasil.a)
        self.assertHalamanBelumSiap(self.buka())

    def test_dokter_umum_5_dan_7_tetap_final(self):
        for jumlah, nilai_umum in ((5, 1), (7, 2)):
            with self.subTest(jumlah=jumlah):
                kredensial = self.buat_kredensial(periode=2030 + jumlah)
                self.kredensial = kredensial
                self.lengkapi(teks_sdm=daftar_dokter_umum(jumlah))
                hasil = self.review().hasil
                self.assertTrue(hasil.is_final)
                self.assertEqual(hasil.a, nilai_umum + 1 + 14)  # + Penyakit dalam + 14 pilihan manual

    def test_sarpras_belum_lengkap_menahan_hasil_akhir(self):
        self.lengkapi()
        self.isi_sarpras(sarpras_maks(genset="BELUM_DIJAWAB"), lengkap=False)
        hasil = self.review().hasil
        self.assertBelumFinal(hasil, "Sarana dan Prasarana: 1 dari 42 butir belum dijawab.")
        self.assertIsNone(hasil.b)

    def test_aspek_lainnya_belum_lengkap_menahan_hasil_akhir(self):
        self.lengkapi()
        self.isi_lainnya(lainnya_maks(standar_pelayanan="BELUM_DIJAWAB"), lengkap=False)
        hasil = self.review().hasil
        self.assertBelumFinal(hasil, "Aspek Lainnya: 1 dari 4 butir belum dijawab.")
        self.assertIsNone(hasil.c)

    def test_nilai_belum_dicatat_lewat_simpan_lanjutkan_menahan_hasil_akhir(self):
        # Semua butir terjawab tetapi hanya lewat Simpan Draft: nilai b/c belum dicatat (belum dikonfirmasi admin).
        self.lengkapi()
        self.isi_sarpras(lengkap=False)
        self.isi_lainnya(lengkap=False)
        hasil = self.review()
        self.assertTrue(sarpras_services.sarpras_lengkap(self.segar()))
        self.assertBelumFinal(
            hasil.hasil,
            "Nilai Aspek Sarana dan Prasarana (b) belum dicatat",
            "Nilai Aspek Lainnya (c) belum dicatat",
        )
        self.isi_sarpras()
        self.isi_lainnya()
        self.assertTrue(self.review().hasil.is_final)

    def test_review_tidak_menulis_ke_database_dan_status_tetap(self):
        self.lengkapi()
        kredensial = self.segar()
        status, diubah = kredensial.status, kredensial.updated_at
        jumlah = (AspekSDM.objects.count(), AspekSarpras.objects.count(), AspekLainnya.objects.count())
        self.buka()
        kredensial = self.segar()
        self.assertEqual((kredensial.status, kredensial.updated_at), (status, diubah))
        self.assertEqual(kredensial.status, StatusKredensial.IN_PROGRESS)
        self.assertEqual(jumlah, (AspekSDM.objects.count(), AspekSarpras.objects.count(), AspekLainnya.objects.count()))


# ---------------------------------------------------------------------------
# Review lengkap: nilai kredensial
# ---------------------------------------------------------------------------


class ReviewLengkapTests(ReviewTestBase):
    def test_lengkap_menghasilkan_nilai_kredensial_final(self):
        self.lengkapi()
        response = self.buka()
        hasil = response.context["hasil"]
        self.assertTrue(hasil.is_final)
        self.assertEqual(hasil.alasan_belum_siap, ())
        # a x 4, b x 3, c x 2
        self.assertEqual((hasil.a, hasil.weighted_a), (A_STANDAR, A_STANDAR * 4))
        self.assertEqual((hasil.b, hasil.weighted_b), (B_MAKS, B_MAKS * 3))
        self.assertEqual((hasil.c, hasil.weighted_c), (C_MAKS, C_MAKS * 2))
        self.assertEqual(hasil.total, TOTAL_STANDAR)
        self.assertEqual(hasil.maksimum, 319)
        self.assertEqual(hasil.persentase_exact, Fraction(TOTAL_STANDAR * 100, 319))
        self.assertEqual(hasil.persentase_tampil, Decimal("79.94"))
        self.assertEqual(hasil.kategori, aturan.KATEGORI_A)
        # Nilai yang dipakai sama dengan nilai yang dicatat tiap bagian saat Simpan & Lanjutkan.
        self.assertEqual(AspekSDM.objects.get(kredensial=self.kredensial).nilai_aspek_a, hasil.a)
        self.assertEqual(AspekSarpras.objects.get(kredensial=self.kredensial).nilai_aspek_b, hasil.b)
        self.assertEqual(AspekLainnya.objects.get(kredensial=self.kredensial).nilai_aspek_c, hasil.c)

        html = response.content.decode()
        self.assertIn('data-total>255 / 319<', html)
        self.assertIn("data-persentase>79,94%<", html)  # locale Indonesia: koma desimal
        self.assertIn("data-kategori>A<", html)
        self.assertContains(response, "Siap untuk proses dokumen akhir")
        self.assertNotContains(response, "BELUM SIAP DINILAI")
        self.assertContains(response, '<span class="nilai-aspek__angka">17</span> / 33', html=False)
        self.assertContains(response, "<strong>68</strong>", html=False)
        self.assertContains(response, "<strong>171</strong>", html=False)
        self.assertContains(response, "<strong>16</strong>", html=False)
        self.assertContains(response, 'class="kriteria--terpilih"', count=1)
        # Tidak ada export/tanda tangan/finalisasi permanen pada Tahap 7.
        for teks in ("Export PDF</a>", "Finalisasi", f'action="{self.url}"', "Upload PDF bertanda tangan"):
            self.assertNotContains(response, teks)

    def test_ringkasan_bagian_untuk_admin(self):
        self.lengkapi()
        hasil = self.review()
        sdm = dict(hasil.per_kode["sdm"].ringkasan)
        self.assertEqual(sdm["Dokter umum"], 3)
        self.assertEqual(sdm["Dokter spesialis kategori resmi"], 3)  # PD x2 + Mata (Sp.A = spesialisasi lain)
        self.assertEqual(sdm["Dokter spesialis (semua)"], 4)
        self.assertEqual(sdm["Kategori spesialis resmi yang ada"], "2 / 17")
        self.assertEqual(dict(hasil.per_kode["sarana"].ringkasan)["Butir terjawab"], "42 / 42")
        self.assertEqual(dict(hasil.per_kode["lainnya"].ringkasan)["Butir terjawab"], "4 / 4")
        legal = dict(hasil.per_kode["legalitas"].ringkasan)
        self.assertEqual((legal["Butir terjawab"], legal["Ya"], legal["Tidak"]), ("8 / 8", 0, 8))
        self.assertEqual(len(hasil.per_kode["legalitas"].butir), 8)
        self.assertTrue(all(b.siap for b in hasil.bagian))

    def test_maksimum_a_33_b_57_c_8_total_319_kategori_a(self):
        self.lengkapi(teks_sdm=TEKS_DAFTAR_MAKS)
        aspek = AspekSDM.objects.get(kredensial=self.kredensial)
        self.assertEqual(aspek.daftar_final.ringkasan["dokter_umum"], 7)
        self.assertTrue(all(aspek.daftar_final.ringkasan["per_spesialisasi"].values()))
        hasil = self.review().hasil
        self.assertEqual((hasil.a, hasil.b, hasil.c), (33, 57, 8))
        self.assertEqual((hasil.weighted_a, hasil.weighted_b, hasil.weighted_c), (132, 171, 16))
        self.assertEqual(hasil.total, 319)
        self.assertEqual(hasil.persentase_exact, 100)
        self.assertEqual(hasil.persentase_tampil, Decimal("100.00"))
        self.assertEqual(hasil.kategori, aturan.KATEGORI_A)
        self.assertContains(self.buka(), "data-total>319 / 319<", html=False)

    def test_nilai_minimum_lengkap_0_bukan_kosong(self):
        # Dokter umum 1-5 = 1 (tidak ada nilai 0 yang final untuk SDM); jawaban Tidak semuanya.
        self.isi_identitas()
        self.isi_legalitas()
        self.finalkan(teks_daftar("dr. Andi Fiktif"))
        sdm_services.simpan_aspek_sdm(self.segar(), jawaban_manual(JawabanSDM.TIDAK), oleh=self.admin, lengkap=True)
        self.isi_sarpras(sarpras_min())
        self.isi_lainnya(lainnya_min())
        hasil = self.review().hasil
        self.assertTrue(hasil.is_final)
        self.assertEqual((hasil.a, hasil.b, hasil.c), (1, 0, 0))
        self.assertEqual((hasil.total, hasil.kategori), (4, aturan.KATEGORI_C))

    def test_legalitas_tidak_masuk_pembilang_maupun_pembagi(self):
        self.lengkapi()
        semua_tidak = self.review().hasil
        # Ubah jawaban Legalitas butir 3-8 menjadi Ya (tetap valid tanpa dokumen): nilai tidak berubah sama sekali.
        self.isi_legalitas(**{nama: JawabanLegalitas.YA for nama in ITEM_LEGALITAS[2:]})
        sebagian_ya = self.review().hasil
        self.assertTrue(semua_tidak.is_final and sebagian_ya.is_final)
        self.assertEqual(semua_tidak.total, sebagian_ya.total)
        self.assertEqual(semua_tidak.total, A_STANDAR * 4 + B_MAKS * 3 + C_MAKS * 2)  # tanpa komponen legalitas
        self.assertEqual(semua_tidak.maksimum, sebagian_ya.maksimum)
        self.assertEqual(semua_tidak.maksimum, 319)
        self.assertEqual(semua_tidak.persentase_exact, sebagian_ya.persentase_exact)
        self.assertEqual([k.kode for k in semua_tidak.komponen], ["a", "b", "c"])
        response = self.buka()
        self.assertContains(response, "tidak memiliki bobot nilai")

    def test_batas_kategori_dari_data_nyata(self):
        # b dipilih agar total melewati batas praktis 159/160 (C/B) dan 239/240 (B/A); a = 17, c via jawaban.
        def total_dengan(b_jawaban, c_jawaban):
            self.isi_sarpras(b_jawaban)
            self.isi_lainnya(c_jawaban)
            return self.review().hasil

        self.lengkapi()
        hasil = total_dengan(sarpras_min(), lainnya_min())  # 68
        self.assertEqual((hasil.total, hasil.kategori), (68, aturan.KATEGORI_C))
        hasil = total_dengan(sarpras_maks(), lainnya_min())  # 68 + 171 = 239 -> 74.92% -> B
        self.assertEqual((hasil.total, hasil.persentase_tampil, hasil.kategori), (239, Decimal("74.92"), aturan.KATEGORI_B))
        hasil = total_dengan(sarpras_maks(), lainnya_min(standar_pelayanan="YA"))  # 239 + 4 = 243 -> A
        self.assertEqual((hasil.total, hasil.kategori), (243, aturan.KATEGORI_A))


# ---------------------------------------------------------------------------
# Navigasi & stepper
# ---------------------------------------------------------------------------


class NavigasiReviewTests(ReviewTestBase):
    def test_stepper_review_aktif(self):
        response = self.buka()
        langkah = response.context["langkah"]
        self.assertEqual(
            [l["label"] for l in langkah], ["Identitas", "Legalitas", "SDM", "Sarana & Prasarana", "Aspek Lainnya", "Review"]
        )
        self.assertEqual([l["aktif"] for l in langkah], [False] * 5 + [True])
        self.assertEqual([l["tersedia"] for l in langkah], [True] * 6)
        self.assertEqual(langkah[5]["keterangan"], "Belum siap dinilai")
        self.assertContains(response, 'aria-current="step"', count=1)
        self.assertNotContains(response, "Belum tersedia")
        self.assertNotContains(response, 'aria-disabled="true"')

    def test_stepper_review_siap_dinilai_saat_lengkap(self):
        self.lengkapi()
        langkah = self.buka().context["langkah"]
        self.assertEqual([l["selesai"] for l in langkah], [True] * 6)
        self.assertEqual(langkah[5]["keterangan"], "Siap dinilai")
        # Stepper di halaman lain menghitung hal yang sama.
        langkah_lain = susun_langkah(self.segar(), aktif="identitas")
        self.assertEqual(langkah_lain[5]["keterangan"], "Siap dinilai")
        self.assertContains(self.client.get(reverse("kredensial:detail", args=[self.kredensial.pk])), "siap dinilai")

    def test_aspek_lainnya_valid_simpan_lanjutkan_menuju_review(self):
        self.isi_identitas()
        self.isi_legalitas()
        self.isi_sdm()
        self.isi_sarpras()
        data = {f"lainnya-{k}": v for k, v in lainnya_maks().items()}
        response = self.client.post(
            reverse("aspek_lainnya:aspek_lainnya", args=[self.kredensial.pk]), {"aksi": "simpan_lanjut", **data}, follow=True
        )
        self.assertEqual(response.redirect_chain, [(self.url, 302)])
        self.assertEqual(pesan(response)[-1], "Data Aspek Lainnya berhasil disimpan. Lanjutkan ke Review.")
        self.assertTrue(response.context["hasil"].is_final)
        self.assertNotContains(response, "Review belum tersedia")

    def test_aspek_lainnya_tidak_valid_tetap_di_halaman_aspek_lainnya(self):
        url = reverse("aspek_lainnya:aspek_lainnya", args=[self.kredensial.pk])
        response = self.client.post(url, {"aksi": "simpan_lanjut"})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "aspek_lainnya/aspek_lainnya.html")

    def test_tautan_edit_tiap_bagian(self):
        pk = self.kredensial.pk
        harapan = {
            "identitas": reverse("kredensial:identitas", args=[pk]),
            "legalitas": reverse("kredensial:legalitas", args=[pk]),
            "sdm": reverse("sdm:sdm", args=[pk]),
            "sarana": reverse("sarpras:sarpras", args=[pk]),
            "lainnya": reverse("aspek_lainnya:aspek_lainnya", args=[pk]),
        }
        response = self.buka()
        for kode, url in harapan.items():
            with self.subTest(bagian=kode):
                self.assertContains(response, f'data-edit="{kode}" href="{url}"', count=1)
        self.assertContains(response, "Perbaiki Identitas")  # belum lengkap -> "Perbaiki"
        self.lengkapi()
        response = self.buka()
        self.assertContains(response, "Edit Aspek Sumber Daya Manusia")  # lengkap -> "Edit"
        self.assertNotContains(response, "Perbaiki ")
        for kode, url in harapan.items():
            self.assertContains(response, f'data-edit="{kode}" href="{url}"', count=1)

    def test_kredensial_terkunci_review_tetap_dapat_dibuka_tanpa_tautan_edit(self):
        self.lengkapi()
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.READY_FOR_EXPORT)
        response = self.buka()
        self.assertNotContains(response, "data-edit=")
        self.assertTrue(response.context["hasil"].is_final)
        self.assertEqual(self.segar().status, StatusKredensial.READY_FOR_EXPORT)

    def test_detail_menautkan_review(self):
        response = self.client.get(reverse("kredensial:detail", args=[self.kredensial.pk]))
        self.assertContains(response, f'href="{self.url}"')
        self.assertContains(response, "Buka Review")


# ---------------------------------------------------------------------------
# Regresi aturan Tahap 3-6 (rincian tetap diuji di app masing-masing)
# ---------------------------------------------------------------------------


class RegresiTahap1Sampai6Tests(ReviewTestBase):
    def test_aturan_bagian_tidak_berubah(self):
        from apps.aspek_lainnya import katalog as katalog_lainnya
        from apps.sarpras import katalog as katalog_sarpras
        from apps.scoring import sdm as aturan_sdm

        self.assertEqual(len(ITEM_LEGALITAS), 8)
        self.assertEqual(len(katalog_sarpras.ITEM), 42)
        self.assertEqual(katalog_sarpras.NILAI_MAKS, 57)
        self.assertEqual([p.nilai for p in katalog_sarpras.BUTIR["tempat_parkir"].pilihan], [0, 1, 1, 2])
        self.assertEqual(len(katalog_lainnya.ITEM), 4)
        self.assertEqual(katalog_lainnya.NILAI_MAKS, 8)
        for b in katalog_lainnya.SEMUA_BUTIR:
            self.assertEqual([(p.label, p.nilai) for p in b.pilihan], [("Tidak", 0), ("Ya", 2)])
        for jumlah, harapan in ((0, None), (1, 1), (5, 1), (6, None), (7, 2)):
            self.assertEqual(aturan_sdm.nilai_jumlah_dokter_umum(jumlah)[0], harapan)

    def test_drg_bukan_dokter_umum_dan_sp_bm_bedah_mulut_di_review(self):
        self.lengkapi(teks_sdm=teks_daftar("dr. Andi Fiktif", "drg. Gigi Contoh", "drg. Bayu Sintetis, Sp.BM"))
        hasil = self.review()
        sdm = dict(hasil.per_kode["sdm"].ringkasan)
        self.assertEqual(sdm["Dokter umum"], 1)
        self.assertEqual(sdm["Dokter spesialis kategori resmi"], 1)
        self.assertEqual(hasil.hasil.a, 1 + 1 + 14)  # dokter umum 1-5 + Bedah mulut + 14 pilihan manual

    def test_post_ganda_sarpras_dan_aspek_lainnya_tetap_ditolak(self):
        dasar = {f"sarpras-{k}": v for k, v in sarpras_min().items()}
        response = self.client.post(
            reverse("sarpras:sarpras", args=[self.kredensial.pk]),
            {**dasar, "aksi": "simpan_lanjut", "sarpras-tempat_parkir": ["RODA_DUA", "RODA_EMPAT"]},
        )
        self.assertEqual(response.context["form"].errors, {"tempat_parkir": ["Pilihan tidak valid."]})
        dasar = {f"lainnya-{k}": v for k, v in lainnya_min().items()}
        response = self.client.post(
            reverse("aspek_lainnya:aspek_lainnya", args=[self.kredensial.pk]),
            {**dasar, "aksi": "simpan_lanjut", "lainnya-standar_pelayanan": ["TIDAK", "YA"]},
        )
        self.assertEqual(response.context["form"].errors, {"standar_pelayanan": ["Pilihan tidak valid."]})
        self.assertFalse(self.review().hasil.is_final)
