"""Regresi dokter gigi: saran parser, dua verifikasi, nilai, dan ringkasan UI.

Semua nama fiktif; database test dan storage temporary dari SDMTestCase.
"""

from django.urls import reverse

from apps.sdm import katalog, services
from apps.sdm.models import JawabanSDM, StatusDaftarDokter, VerifikasiDaftarDokter

from .base import BELUM, LAINNYA, SPESIALIS, UMUM, SDMTestCase, jawaban_manual, teks_daftar


class DokterGigiRegressionTests(SDMTestCase):
    def _nilai(self, kredensial):
        return services.evaluasi_sdm(kredensial, jawaban=jawaban_manual(JawabanSDM.TIDAK))

    def _konfirmasi_dua_tahap(self, kredensial):
        # Kandidat dan snapshot Tahap 1 belum menjadi sumber penilaian.
        for tahap in (StatusDaftarDokter.TAHAP_1, StatusDaftarDokter.MENUNGGU_REVIEW):
            self.assertEqual(self.aspek(kredensial).status_daftar_dokter, tahap)
            hasil = self._nilai(kredensial)
            self.assertIsNone(hasil.nilai_aspek)
            self.assertTrue(all(b.nilai is None for b in hasil.butir if b.kode.startswith("spesialis_")))
            if tahap == StatusDaftarDokter.TAHAP_1:
                snapshot = services.konfirmasi_tahap_1(kredensial, oleh=self.admin)
        final = services.konfirmasi_final(kredensial, tahap_1=snapshot.pk, oleh=self.admin)
        self.assertEqual(final.berdasarkan_id, snapshot.pk)
        return final

    def _uji_bedah_mulut(self, nama, gelar):
        for nomor, variasi in enumerate((f"Sp.{gelar}", f"Sp{gelar}"), start=2027):
            with self.subTest(gelar=variasi):
                kredensial = self.buat_kredensial(periode=nomor)
                _, _, kandidat = self.upload_daftar(
                    teks_daftar("dr. Fiktif Empat", f"drg. {nama}, {variasi}"), kredensial=kredensial
                )
                gigi = kandidat[1]
                self.assertEqual((gigi.kategori_saran, gigi.spesialisasi_saran), (SPESIALIS, "BEDAH_MULUT"))
                self.assertFalse(VerifikasiDaftarDokter.objects.filter(kredensial=kredensial).exists())
                final = self._konfirmasi_dua_tahap(kredensial)
                self.assertEqual(final.ringkasan["dokter_umum"], 1)
                self.assertEqual(final.ringkasan["per_spesialisasi"]["BEDAH_MULUT"], 1)
                self.assertEqual(final.ringkasan["total"], 2)
                hasil = self._nilai(kredensial)
                butir = {b.kode: b for b in hasil.butir}
                self.assertEqual(butir["jumlah_dokter_umum"].nilai, 1)
                self.assertEqual(
                    (butir["spesialis_BEDAH_MULUT"].nilai, butir["spesialis_BEDAH_MULUT"].keterangan),
                    (1, "Ada"),
                )
                self.assertTrue(hasil.final)
                self.assertEqual(hasil.nilai_aspek, 2)
                aspek = services.simpan_aspek_sdm(
                    kredensial, jawaban_manual(JawabanSDM.TIDAK), oleh=self.admin, lengkap=True
                )
                self.assertEqual(aspek.nilai_aspek_a, 2)

    def test_drg_tanpa_spesialisasi_resmi_tidak_menambah_nilai(self):
        _, _, kandidat = self.upload_daftar(teks_daftar("dr. Fiktif Empat", "drg. Fiktif Satu"))
        self.assertEqual((kandidat[1].kategori_saran, kandidat[1].spesialisasi_saran), (LAINNYA, ""))
        self.assertNotEqual(kandidat[1].kategori_saran, UMUM)
        final = self._konfirmasi_dua_tahap(self.kredensial)
        self.assertEqual(
            (final.ringkasan["dokter_umum"], final.ringkasan["dokter_lainnya"], final.ringkasan["total"]),
            (1, 1, 2),
        )
        self.assertTrue(all(n == 0 for n in final.ringkasan["per_spesialisasi"].values()))
        hasil = self._nilai(self.kredensial)
        self.assertEqual(hasil.butir[0].nilai, 1)
        self.assertEqual(sum(b.nilai for b in hasil.butir if b.kode.startswith("spesialis_")), 0)
        self.assertEqual(hasil.nilai_aspek, 1)

    def test_drg_sp_bm_boleh_dinilai_setelah_final(self):
        self._uji_bedah_mulut("Fiktif Dua", "BM")

    def test_drg_sp_bmm_boleh_dinilai_setelah_final(self):
        self._uji_bedah_mulut("Fiktif Tiga", "BMM")

    def test_spesialisasi_gigi_lain_direview_tanpa_dipaksa_ke_kategori_resmi(self):
        _, _, kandidat = self.upload_daftar(teks_daftar("dr. Fiktif Empat", "drg. Fiktif Lima, Sp.Ort"))
        gigi = kandidat[1]
        self.assertEqual((gigi.kategori_saran, gigi.spesialisasi_saran), (BELUM, ""))
        self.assertTrue(gigi.catatan_parser)
        with self.assertRaises(services.SDMTidakValid):
            services.konfirmasi_tahap_1(self.kredensial, oleh=self.admin)
        self.ubah(
            gigi, kategori=SPESIALIS, spesialisasi=katalog.SPESIALISASI_LAINNYA,
            spesialisasi_lainnya="Sp.Ort (di luar kategori resmi)",
        )
        final = self._konfirmasi_dua_tahap(self.kredensial)
        self.assertEqual(final.ringkasan["dokter_umum"], 1)
        self.assertEqual(final.ringkasan["spesialis_lain"], 1)
        self.assertEqual(final.ringkasan["total"], 2)
        self.assertTrue(all(n == 0 for n in final.ringkasan["per_spesialisasi"].values()))
        self.assertEqual(self._nilai(self.kredensial).nilai_aspek, 1)

    def test_dokter_medis_sp_b_tetap_dinilai_sebagai_bedah(self):
        _, _, kandidat = self.upload_daftar(teks_daftar("dr. Umum Sintetis", "dr. Fiktif Empat, Sp.B"))
        self.assertEqual((kandidat[1].kategori_saran, kandidat[1].spesialisasi_saran), (SPESIALIS, "BEDAH"))
        final = self._konfirmasi_dua_tahap(self.kredensial)
        self.assertEqual(final.ringkasan["dokter_umum"], 1)
        self.assertEqual(final.ringkasan["per_spesialisasi"]["BEDAH"], 1)
        hasil = self._nilai(self.kredensial)
        bedah = next(b for b in hasil.butir if b.kode == "spesialis_BEDAH")
        self.assertEqual((bedah.nilai, bedah.keterangan), (1, "Ada"))
        self.assertEqual(hasil.nilai_aspek, 2)

    def test_ringkasan_ui_memisahkan_kategori_resmi_dan_lainnya_tanpa_hitung_ganda(self):
        self.upload_daftar(teks_daftar(
            "dr. Fiktif Empat", "drg. Fiktif Dua, Sp.BM", "drg. Fiktif Tiga, Sp.BMM",
            "drg. Fiktif Satu", "dr. Beda Sintetis, Sp.A",
        ))
        self.client.force_login(self.admin)
        snapshot = services.konfirmasi_tahap_1(self.kredensial, oleh=self.admin)
        url_review = reverse("sdm:review", args=[self.kredensial.pk])
        for final in (False, True):
            with self.subTest(final=final):
                if final:
                    services.konfirmasi_final(self.kredensial, tahap_1=snapshot.pk, oleh=self.admin)
                response = self.client.get(url_review)
                self.assertEqual(response.status_code, 200)
                ringkasan = response.context["ringkasan"]
                self.assertEqual(
                    (ringkasan["dokter_umum"], ringkasan["dokter_spesialis_resmi"],
                     ringkasan["dokter_lainnya_tampilan"], ringkasan["total"]),
                    (1, 2, 2, 5),
                )
                self.assertEqual(sum(ringkasan[n] for n in (
                    "dokter_umum", "dokter_spesialis_resmi", "dokter_lainnya_tampilan"
                )), ringkasan["total"])
                self.assertContains(response, "Dokter Spesialis Kategori Resmi")
                self.assertContains(response, "Dokter Lainnya / Dokter Gigi / Spesialisasi di Luar Kategori Resmi")
        # Tambahan key UI tidak masuk snapshot dan tidak mengubah scoring.
        snapshot.refresh_from_db()
        self.assertNotIn("dokter_spesialis_resmi", snapshot.ringkasan)
        self.assertNotIn("dokter_lainnya_tampilan", snapshot.ringkasan)
        self.assertEqual(self._nilai(self.kredensial).nilai_aspek, 2)
        response = self.client.get(reverse("sdm:sdm", args=[self.kredensial.pk]))
        self.assertEqual(response.context["ringkasan_final"]["dokter_spesialis_resmi"], 2)
        self.assertEqual(response.context["ringkasan_final"]["dokter_lainnya_tampilan"], 2)
        self.assertContains(response, "Dokter Spesialis Kategori Resmi")
