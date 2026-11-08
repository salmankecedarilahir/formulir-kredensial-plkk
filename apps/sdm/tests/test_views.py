"""Halaman Aspek SDM & aksi daftar dokter lewat HTTP: alur, pesan, otorisasi, manipulasi POST."""

from unittest import mock

from django.test import TestCase
from django.urls import reverse

from apps.accounts.aktor import get_system_actor
from apps.documents.models import Dokumen, HasilEkstraksi, JenisDokumen
from apps.documents.tests.fixtures import unggah, unggah_pdf
from apps.kredensial.models import Kredensial, StatusKredensial
from apps.sdm import services
from apps.sdm.views import PESAN_BUKAN_ALUR_LAMA
from apps.sdm.models import AspekSDM, JawabanSDM, KandidatDokter, StatusDaftarDokter, StatusKandidat, VerifikasiDaftarDokter

from .base import SPESIALIS, TEKS_DAFTAR_STANDAR, UMUM, SDMTestMixin, daftar_dokter_umum, jawaban_manual, teks_daftar, unggah_pdf_daftar

PESAN_LANJUT = "Data SDM berhasil disimpan. Lanjutkan pengisian Aspek Sarana dan Prasarana."


def pesan(response):
    return [m.message for m in response.context["messages"]]


def semua_pesan(response):
    return " ".join(pesan(response))


class SDMViewTestBase(SDMTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.url = reverse("sdm:sdm", args=[self.kredensial.pk])
        self.url_review = reverse("sdm:review", args=[self.kredensial.pk])
        self.url_detail = reverse("kredensial:detail", args=[self.kredensial.pk])

    def u(self, nama, *args, kredensial=None):
        return reverse(f"sdm:{nama}", args=[(kredensial or self.kredensial).pk, *args])

    def upload_view(self, berkas=None, kredensial=None, **kwargs):
        return self.client.post(self.u("upload", kredensial=kredensial), {"daftar-berkas": berkas or unggah_pdf_daftar()}, **kwargs)

    def kirim_sdm(self, aksi, jawaban=None, **kwargs):
        data = {f"sdm-{k}": v for k, v in (jawaban or {}).items() if v != JawabanSDM.BELUM_DIJAWAB}
        return self.client.post(self.url, {"aksi": aksi, **data}, **kwargs)

    def data_kandidat(self, *kandidat, ubah=None):
        ubah = ubah or {}
        data = {}
        for k in kandidat:
            nilai = {"nama": k.nama, "kategori": k.kategori, "spesialisasi": k.spesialisasi, "spesialisasi_lainnya": k.spesialisasi_lainnya}
            nilai.update(ubah.get(k.pk, {}))
            data.update({f"k{k.pk}-{nama}": v for nama, v in nilai.items()})
            if ubah.get(k.pk, {}).get("status_aktif", k.status_aktif):
                data[f"k{k.pk}-status_aktif"] = "on"
        return data


class HalamanSDMTests(SDMViewTestBase):
    def test_halaman_daftar_dokter_lama_menampilkan_section_a_sampai_e_dan_stepper(self):
        # Alur LAMA (daftar dokter + Verifikasi Tahap 1/2) tampil untuk credential yang sudah memulai daftar dokter.
        # Credential baru/kosong memakai halaman input jumlah (apps/sdm/tests/test_jumlah.py).
        services.upload_daftar_dokter(kredensial=self.kredensial, berkas=unggah_pdf_daftar(), oleh=self.admin)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        for teks in ("A. Daftar Dokter Aktif", "B. Tenaga Kesehatan", "C. Tenaga Lainnya", "D. Sertifikasi",
                     "Tambah file daftar dokter", "Menunggu daftar dokter final",
                     "Apoteker", "Dokter di Ruang gawat darurat", "Tenaga administrasi", "Basic Life Support (BTLS)",
                     "Telinga hidung tenggorokan-bedah kepala leher (THT-KL)", "Anastesi",
                     'name="aksi" value="simpan"'):  # fmt: skip
            self.assertContains(response, teks)
        langkah = response.context["langkah"]
        self.assertEqual([l["label"] for l in langkah][:3], ["Identitas", "Legalitas", "SDM"])
        self.assertEqual([l["aktif"] for l in langkah], [False, False, True, False, False, False])
        self.assertEqual([l["tersedia"] for l in langkah], [True] * 6)  # Tahap 7: Review tersedia
        self.assertNotContains(response, "Belum tersedia")
        # Jumlah dokter TIDAK diinput manual: tidak ada field jumlah dokter.
        self.assertNotContains(response, 'name="sdm-jumlah_dokter_umum"')
        self.assertContains(response, 'name="sdm-apoteker"', count=2)
        self.assertContains(response, 'name="sdm-dokter_ruang_gawat_darurat" value="YA"')
        self.assertContains(response, 'enctype="multipart/form-data"', count=1)

    def test_tidak_ada_halaman_dummy_tahap_berikutnya(self):
        self.assertEqual(self.client.get(f"{self.url_detail}sarana/").status_code, 404)
        self.assertEqual(self.client.get(f"{self.url_detail}lainnya/").status_code, 404)

    def mode_alur_lama(self):
        """Kredensial LAMA (sudah memakai daftar dokter): aksi daftar dokter hanya berlaku untuk kredensial seperti ini."""
        patcher = mock.patch.object(AspekSDM, "memakai_daftar_dokter", new_callable=mock.PropertyMock, return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_aksi_daftar_dokter_ditolak_pada_kredensial_alur_baru(self):
        """Kredensial baru (Rekap SIP + jumlah) tidak boleh berpindah ke alur lama lewat request manual/tab basi."""
        k = self.kredensial.pk
        for nama, url, data in (
            ("tambah dokter", reverse("sdm:tambah", args=[k]), {"baru-nama": "dr. Fiktif Satu", "baru-kategori": "DOKTER_UMUM", "baru-status_aktif": "on"}),
            ("upload daftar", reverse("sdm:upload", args=[k]), {"daftar-berkas": unggah_pdf_daftar()}),
            ("simpan kandidat", reverse("sdm:kandidat", args=[k]), {"aksi": "simpan"}),
            ("kembali tahap 1", reverse("sdm:kembali_tahap_1", args=[k]), {}),
        ):
            with self.subTest(nama):
                response = self.client.post(url, data, follow=True)
                self.assertEqual(response.redirect_chain, [(reverse("sdm:sdm", args=[k]), 302)])
                self.assertIn(PESAN_BUKAN_ALUR_LAMA, pesan(response))
        self.assertFalse(KandidatDokter.objects.filter(kredensial=self.kredensial).exists())
        self.assertFalse(Dokumen.objects.filter(kredensial=self.kredensial).exists())
        self.assertFalse(AspekSDM.objects.get(kredensial=self.kredensial).memakai_daftar_dokter)

    def test_upload_lalu_kandidat_tampil_untuk_verifikasi_tahap_1(self):
        self.mode_alur_lama()
        response = self.upload_view(follow=True)

        dokumen = Dokumen.objects.get(jenis=JenisDokumen.DAFTAR_DOKTER_AKTIF)
        self.assertEqual(response.redirect_chain, [(f"{self.url}#daftar-dokter", 302)])
        self.assertIn("8 kandidat dokter terbaca", " ".join(pesan(response)))
        self.assertEqual(dokumen.diupload_oleh, self.admin)
        k = KandidatDokter.objects.filter(kredensial=self.kredensial).first()
        self.assertContains(response, f'name="k{k.pk}-nama" value="dr. Andi Fiktif"')
        self.assertContains(response, "Konfirmasi Verifikasi Tahap 1")
        self.assertContains(response, "Teks mentah hasil ekstraksi")
        self.assertContains(response, reverse("documents:unduh", args=[self.kredensial.pk, dokumen.pk]))

    def test_upload_file_invalid_ditolak_dengan_pesan(self):
        self.mode_alur_lama()
        response = self.upload_view(berkas=unggah("daftar.exe", b"MZ\x90\x00"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Format file tidak didukung")
        self.assertFalse(Dokumen.objects.exists())

    def test_upload_ocr_gagal_pesan_isi_manual(self):
        self.mode_alur_lama()
        self.ekstraksi_gagal()
        response = self.upload_view(follow=True)
        self.assertIn(
            "OCR belum tersedia pada server. Engine uji tidak tersedia. Tambahkan dokter secara manual dari dokumen asli.",
            " ".join(pesan(response)),
        )
        self.assertContains(response, "Tambah dokter yang tidak terbaca OCR")


class VerifikasiTahap1ViewTests(SDMViewTestBase):
    def setUp(self):
        super().setUp()
        self.upload_daftar()
        self.k = list(KandidatDokter.objects.filter(kredensial=self.kredensial).order_by("pk"))

    def test_simpan_perubahan_nama_kategori_spesialisasi(self):
        a, d = self.k[0], self.k[3]
        data = self.data_kandidat(*self.k, ubah={
            a.pk: {"nama": "dr. Andi Fiktif Benar", "kategori": SPESIALIS, "spesialisasi": "MATA"},
            d.pk: {"spesialisasi": "PARU"},
        })  # fmt: skip
        response = self.client.post(self.u("kandidat"), {**data, "aksi": "simpan"}, follow=True)

        self.assertIn("2 baris berubah", semua_pesan(response))
        a.refresh_from_db()
        d.refresh_from_db()
        self.assertEqual((a.nama, a.kategori, a.spesialisasi, a.nama_ocr), ("dr. Andi Fiktif Benar", SPESIALIS, "MATA", "dr. Andi Fiktif"))
        self.assertEqual(d.spesialisasi, "PARU")
        self.assertContains(response, "OCR: dr. Andi Fiktif")
        self.assertContains(response, "Diedit manual")

    def test_baris_invalid_tidak_menyimpan_apa_pun(self):
        data = self.data_kandidat(*self.k, ubah={self.k[0].pk: {"nama": ""}, self.k[1].pk: {"nama": "dr. Ganti"}})
        response = self.client.post(self.u("kandidat"), {**data, "aksi": "simpan"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Nama dokter wajib diisi.")
        self.k[1].refresh_from_db()
        self.assertEqual(self.k[1].nama, "dr. Budi Contoh")

    def test_tambah_hapus_dan_pulihkan_lewat_view(self):
        response = self.client.post(
            self.u("tambah"), {"baru-nama": "dr. Joko Manual Fiktif", "baru-kategori": UMUM, "baru-status_aktif": "on"}, follow=True
        )
        self.assertIn("ditambahkan secara manual", semua_pesan(response))
        baru = KandidatDokter.objects.get(nama="dr. Joko Manual Fiktif")
        self.assertTrue(baru.status_aktif)

        self.client.post(self.u("hapus", self.k[0].pk))
        self.k[0].refresh_from_db()
        self.assertEqual(self.k[0].status, StatusKandidat.DIHAPUS)
        response = self.client.get(self.url)
        self.assertContains(response, "Kandidat dihapus / digabung (1)")
        self.client.post(self.u("pulihkan", self.k[0].pk))
        self.k[0].refresh_from_db()
        self.assertEqual(self.k[0].status, StatusKandidat.DIPAKAI)

    def test_duplikat_tampil_lalu_gabung_dan_tetap_pisah(self):
        services.tambah_dokter_manual(self.kredensial, {"nama": "DR.  ANDI  FIKTIF", "kategori": UMUM, "status_aktif": True}, oleh=self.admin)
        services.tambah_dokter_manual(self.kredensial, {"nama": "dr. Budi Contoh, Sp.PD", "kategori": SPESIALIS, "spesialisasi": "PENYAKIT_DALAM", "status_aktif": True}, oleh=self.admin)
        andi2 = KandidatDokter.objects.get(nama="DR. ANDI FIKTIF")
        budi2 = KandidatDokter.objects.get(nama="dr. Budi Contoh, Sp.PD")

        response = self.client.get(self.url)
        self.assertContains(response, "Kemungkinan duplikat (2)")
        self.assertContains(response, "Gabungkan")
        self.assertContains(response, "Tetap pisah")

        self.client.post(self.u("gabung"), {"a": self.k[0].pk, "b": andi2.pk, "pertahankan": self.k[0].pk})
        andi2.refresh_from_db()
        self.assertEqual((andi2.status, andi2.digabung_ke), (StatusKandidat.DIGABUNG, self.k[0]))
        self.client.post(self.u("pisah"), {"a": self.k[1].pk, "b": budi2.pk})
        self.assertEqual(services.duplikat_belum_diputuskan(self.kredensial), [])
        # Gabung tanpa memilih data yang dipertahankan ditolak.
        response = self.client.post(self.u("gabung"), {"a": self.k[1].pk, "b": budi2.pk}, follow=True)
        self.assertIn("Pilih data yang dipertahankan", semua_pesan(response))

    def test_konfirmasi_tahap_1_lalu_review_lalu_final(self):
        response = self.client.post(self.u("kandidat"), {**self.data_kandidat(*self.k), "aksi": "konfirmasi_tahap_1"}, follow=True)
        self.assertEqual(response.redirect_chain, [(self.url_review, 302)])
        self.assertContains(response, "KONFIRMASI DAFTAR DOKTER FINAL")
        self.assertContains(response, "Dokter Umum")
        self.assertContains(response, "Total Dokter Aktif")
        self.assertEqual(response.context["ringkasan"]["total"], 8)
        tahap_1 = VerifikasiDaftarDokter.objects.get()
        self.assertContains(response, f'name="tahap_1" value="{tahap_1.pk}"')

        response = self.client.post(self.url_review, {"tahap_1": tahap_1.pk}, follow=True)
        self.assertIn("Daftar dokter FINAL berhasil dikonfirmasi", semua_pesan(response))
        aspek = AspekSDM.objects.get(kredensial=self.kredensial)
        self.assertEqual(aspek.status_daftar_dokter, StatusDaftarDokter.FINAL)
        self.assertContains(response, "Daftar dokter FINAL")
        self.assertEqual(response.context["ringkasan_final"]["dokter_umum"], 3)
        # Review final kini menampilkan daftar final tanpa tombol konfirmasi.
        response = self.client.get(self.url_review)
        self.assertContains(response, "Daftar Dokter Aktif FINAL")
        self.assertNotContains(response, 'name="tahap_1"')

    def test_review_belum_tersedia_sebelum_tahap_1(self):
        response = self.client.get(self.url_review, follow=True)
        self.assertIn("Review Final tersedia setelah Verifikasi Tahap 1", semua_pesan(response))
        response = self.client.post(self.url_review, {"tahap_1": "1"}, follow=True)
        self.assertIn("Verifikasi Tahap 1 belum dikonfirmasi", semua_pesan(response))
        self.assertFalse(VerifikasiDaftarDokter.objects.exists())

    def test_kembali_ke_tahap_1_dari_review(self):
        tahap_1 = services.konfirmasi_tahap_1(self.kredensial, oleh=self.admin)
        response = self.client.post(self.u("kembali_tahap_1"), follow=True)
        self.assertIn("Kembali ke Verifikasi Tahap 1", semua_pesan(response))
        self.assertEqual(AspekSDM.objects.get(kredensial=self.kredensial).status_daftar_dokter, StatusDaftarDokter.TAHAP_1)
        self.assertTrue(VerifikasiDaftarDokter.objects.filter(pk=tahap_1.pk).exists())

    def test_post_kandidat_ditolak_setelah_tahap_1(self):
        services.konfirmasi_tahap_1(self.kredensial, oleh=self.admin)
        data = self.data_kandidat(self.k[0], ubah={self.k[0].pk: {"nama": "dr. Diubah Setelah Tahap 1"}})
        response = self.client.post(self.u("kandidat"), {**data, "aksi": "simpan"}, follow=True)
        self.assertIn("Kembali ke Verifikasi Tahap 1", semua_pesan(response))
        self.k[0].refresh_from_db()
        self.assertEqual(self.k[0].nama, "dr. Andi Fiktif")


class SimpanSDMViewTests(SDMViewTestBase):
    def test_simpan_draft_belum_lengkap(self):
        response = self.kirim_sdm("simpan_draft", {"apoteker": "YA"}, follow=True)
        self.assertEqual(response.redirect_chain, [(self.url, 302)])
        self.assertEqual(pesan(response), ["Draft SDM berhasil disimpan."])
        aspek = AspekSDM.objects.get(kredensial=self.kredensial)
        self.assertEqual((aspek.apoteker, aspek.perawat), (JawabanSDM.YA, JawabanSDM.BELUM_DIJAWAB))

    def test_lanjut_tanpa_daftar_final_ditolak(self):
        services.upload_daftar_dokter(kredensial=self.kredensial, berkas=unggah_pdf_daftar(), oleh=self.admin)  # alur lama
        response = self.kirim_sdm("simpan_lanjut", jawaban_manual())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Daftar dokter aktif belum FINAL")
        self.assertEqual(AspekSDM.objects.get(kredensial=self.kredensial).apoteker, JawabanSDM.BELUM_DIJAWAB)

    def test_lanjut_tanpa_semua_pilihan_ditolak(self):
        self.finalkan()
        response = self.kirim_sdm("simpan_lanjut", jawaban_manual(perawat=JawabanSDM.BELUM_DIJAWAB))
        self.assertContains(response, "Pilih Ada atau Tidak.")
        self.assertIn("Data SDM belum disimpan", semua_pesan(response))

    def test_lanjut_lolos_menghitung_nilai_a_dan_menuju_sarpras(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.IN_PROGRESS)
        self.finalkan()
        response = self.kirim_sdm("simpan_lanjut", jawaban_manual(), follow=True)

        self.assertEqual(response.redirect_chain, [(reverse("sarpras:sarpras", args=[self.kredensial.pk]), 302)])
        self.assertEqual(pesan(response), [PESAN_LANJUT])
        aspek = AspekSDM.objects.get(kredensial=self.kredensial)
        # 3 dokter umum -> 1; PD + Mata -> 2; 6 + 3 + 5 manual -> 14
        self.assertEqual(aspek.nilai_aspek_a, 17)
        self.assertEqual(Kredensial.objects.get(pk=self.kredensial.pk).status, StatusKredensial.IN_PROGRESS)
        self.assertTrue(response.context["langkah"][2]["selesai"])
        self.assertEqual(response.context["langkah"][3]["aktif"], True)  # halaman Sarana & Prasarana
        detail = self.client.get(self.url_detail)
        self.assertContains(detail, "Aspek SDM")
        self.assertContains(detail, "Ubah SDM")

    def test_lanjut_ditolak_bila_dokter_umum_0_dan_ui_perlu_konfirmasi(self):
        self.finalkan(daftar_dokter_umum(0))
        response = self.kirim_sdm("simpan_lanjut", jawaban_manual())
        self.assertContains(response, "Jumlah dokter umum perlu dikonfirmasi sebelum dapat dilanjutkan.")
        self.assertNotContains(response, "tepat 6")  # pesan tidak menyebut angka batas
        self.assertNotContains(response, "penilaian")
        self.assertIsNone(AspekSDM.objects.get(kredensial=self.kredensial).nilai_aspek_a)
        response = self.client.get(self.url)
        self.assertContains(response, "Jumlah dokter umum perlu dikonfirmasi sebelum dapat dilanjutkan.")
        self.assertNotContains(response, "tepat 6")
        self.assertContains(response, "PERLU KONFIRMASI")
        self.assertIsNone(response.context["hasil_nilai"].nilai_aspek)
        self.assertFalse(response.context["langkah"][2]["selesai"])


class KeamananTests(SDMViewTestBase):
    def setUp(self):
        super().setUp()
        self.lain = self.buat_kredensial(faskes=self.buat_faskes("K002", "RS Beta"))
        self.upload_daftar(teks_daftar("dr. Kandidat Milik Lain"), kredensial=self.lain)
        self.milik_lain = KandidatDokter.objects.get(kredensial=self.lain)
        self.dokumen_lain = Dokumen.objects.get(kredensial=self.lain)
        self.upload_daftar(TEKS_DAFTAR_STANDAR)
        self.milik_sendiri = KandidatDokter.objects.filter(kredensial=self.kredensial).first()

    def test_tanpa_login_halaman_dan_aksi_sdm_bisa(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 200)
        review = self.client.get(self.url_review)
        self.assertNotIn("login", getattr(review, "url", ""))
        response = self.client.post(self.u("hapus", self.milik_sendiri.pk))
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("login", response.url)
        self.milik_sendiri.refresh_from_db()
        self.assertEqual(self.milik_sendiri.status, StatusKandidat.DIHAPUS)
        self.assertEqual(self.milik_sendiri.diubah_oleh, get_system_actor())

    def test_kandidat_kredensial_lain_404(self):
        for nama in ("hapus", "pulihkan"):
            with self.subTest(aksi=nama):
                self.assertEqual(self.client.post(self.u(nama, self.milik_lain.pk)).status_code, 404)
        self.assertEqual(self.client.post(self.u("gabung"), {"a": self.milik_sendiri.pk, "b": self.milik_lain.pk, "pertahankan": self.milik_sendiri.pk}).status_code, 404)
        self.assertEqual(self.client.post(self.u("pisah"), {"a": self.milik_sendiri.pk, "b": self.milik_lain.pk}).status_code, 404)
        self.milik_lain.refresh_from_db()
        self.assertEqual(self.milik_lain.status, StatusKandidat.DIPAKAI)

    def test_field_kandidat_lain_pada_tabel_diabaikan(self):
        data = {
            **self.data_kandidat(self.milik_sendiri),
            f"k{self.milik_lain.pk}-nama": "dr. Disusupkan",
            f"k{self.milik_lain.pk}-kategori": SPESIALIS,
            "kredensial": self.lain.pk,
            "aksi": "simpan",
        }
        self.client.post(self.u("kandidat"), data)
        self.milik_lain.refresh_from_db()
        self.assertEqual(self.milik_lain.nama, "dr. Kandidat Milik Lain")
        self.assertEqual(KandidatDokter.objects.filter(kredensial=self.kredensial).count(), 8)

    def test_dokumen_kredensial_lain_404_dan_tidak_bisa_diunduh_lewat_kredensial_ini(self):
        for nama in ("proses", "keluarkan"):
            with self.subTest(aksi=nama):
                self.assertEqual(self.client.post(self.u(nama, self.dokumen_lain.pk)).status_code, 404)
        self.assertEqual(self.client.get(reverse("documents:unduh", args=[self.kredensial.pk, self.dokumen_lain.pk])).status_code, 404)
        self.dokumen_lain.refresh_from_db()
        self.assertTrue(self.dokumen_lain.is_current)

    def test_unduh_daftar_dokter_tanpa_login_dan_tidak_ada_url_publik(self):
        dokumen = Dokumen.objects.get(kredensial=self.kredensial)
        response = self.client.get(reverse("documents:unduh", args=[self.kredensial.pk, dokumen.pk]))
        self.addCleanup(response.close)  # Close download before Windows TEMP cleanup.
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store, private")
        self.client.logout()
        tanpa_login = self.client.get(reverse("documents:unduh", args=[self.kredensial.pk, dokumen.pk]))
        self.addCleanup(tanpa_login.close)
        self.assertEqual(tanpa_login.status_code, 200)
        with self.assertRaises(NotImplementedError):
            dokumen.file.url

    def test_aksi_legalitas_menolak_dokumen_daftar_dokter(self):
        dokumen = Dokumen.objects.get(kredensial=self.kredensial)
        for nama in ("konfirmasi", "proses", "ganti"):
            with self.subTest(aksi=nama):
                url = reverse(f"documents:{nama}", args=[self.kredensial.pk, dokumen.pk])
                self.assertEqual(self.client.post(url, {"ganti-berkas": unggah_pdf()} if nama == "ganti" else {}).status_code, 404)
        self.assertEqual(HasilEkstraksi.objects.filter(dokumen=dokumen).count(), 1)

    def test_snapshot_kredensial_lain_tidak_dapat_difinalkan(self):
        services.konfirmasi_tahap_1(self.lain, oleh=self.admin)
        snapshot_lain = VerifikasiDaftarDokter.objects.get(kredensial=self.lain)
        services.konfirmasi_tahap_1(self.kredensial, oleh=self.admin)
        response = self.client.post(self.url_review, {"tahap_1": snapshot_lain.pk}, follow=True)
        self.assertIn("sudah berubah", semua_pesan(response))
        self.assertIsNone(AspekSDM.objects.get(kredensial=self.kredensial).daftar_final)
        self.assertIsNone(AspekSDM.objects.get(kredensial=self.lain).daftar_final)

    def test_kredensial_terkunci_dialihkan_ke_detail(self):
        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.READY_FOR_EXPORT)
        for response in (
            self.client.get(self.url),
            self.client.post(self.url, {"aksi": "simpan_draft"}),
            self.client.post(self.u("upload"), {"daftar-berkas": unggah_pdf_daftar()}),
            self.client.post(self.u("hapus", self.milik_sendiri.pk)),
            self.client.post(self.u("kandidat"), {"aksi": "konfirmasi_tahap_1"}),
        ):
            self.assertRedirects(response, self.url_detail)
        self.assertEqual(Dokumen.objects.filter(kredensial=self.kredensial).count(), 1)

    def test_kredensial_tidak_ada_404(self):
        self.assertEqual(self.client.get(reverse("sdm:sdm", args=[99999])).status_code, 404)
