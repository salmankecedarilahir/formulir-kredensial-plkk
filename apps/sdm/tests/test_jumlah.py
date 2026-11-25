"""Aspek SDM alur baru (input jumlah + Rekap SIP Dokter): penyederhanaan sesuai masukan mentor.

Semua data fiktif: dokumen sintetis di storage temporary, ekstraktor palsu, HARI_INI tetap. Yang diuji:
jumlah dokter tanpa batas atas, validasi angka, scoring tidak berubah (0/6 tetap PERLU KONFIRMASI), Rekap SIP
sebagai satu dokumen, OCR hanya informasi pendukung (tidak membuat dokter, tidak menilai), Review tanpa
Verifikasi Tahap 1/2, serta kompatibilitas credential lama.
"""

import re

from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.aktor import get_system_actor
from apps.documents.models import Dokumen, HasilEkstraksi, JenisDokumen, StatusEkstraksi, StatusProses
from apps.documents.tests.fixtures import EkstraktorPalsu, gambar, unggah, unggah_bukti
from apps.kredensial import review
from apps.kredensial.steps import susun_langkah
from apps.kredensial.tests.test_review import ReviewTestBase
from apps.ocr.engines import EngineTidakTersedia
from apps.scoring import kredensial as aturan_kredensial
from apps.scoring import sdm as aturan
from apps.sdm import katalog, services
from apps.sdm.models import (
    AspekSDM,
    DokterTerverifikasi,
    JawabanSDM,
    KandidatDokter,
    VerifikasiDaftarDokter,
)

from .base import TEKS_DAFTAR_STANDAR, jawaban_manual, pdf_halaman, unggah_pdf_daftar


def isian_jumlah(umum=3, **spesialis):
    """{nama field jumlah: int}. Spesialis tidak disebut = 0 (tidak ada); kunci = kode spesialisasi huruf besar."""
    data = {katalog.FIELD_JUMLAH_DOKTER_UMUM: umum}
    for kode, nama in katalog.FIELD_JUMLAH_SPESIALIS.items():
        data[nama] = spesialis.get(kode, 0)
    return data


# Isian standar: 3 dokter umum (nilai 1) + Penyakit dalam & Mata ada (2) + 14 pilihan Ya -> a = 17.
JUMLAH_STANDAR = isian_jumlah(3, PENYAKIT_DALAM=2, MATA=1)
# 7 dokter umum (nilai 2) + seluruh 17 spesialis ada -> a = 2 + 17 + 14 = 33.
JUMLAH_MAKS = isian_jumlah(7, **{kode: 1 for kode, _ in katalog.SPESIALISASI_RESMI})


def unggah_rekap(nama="rekap-sip.pdf", halaman=2):
    isi = pdf_halaman(*[[f"REKAP SIP DOKTER (FIKTIF) halaman {i + 1}", "dr. Andi Fiktif  446/0001/SIP/UJI/2024"] for i in range(halaman)])
    return unggah(nama, isi, "application/pdf")


class JumlahTestBase(ReviewTestBase):
    """ReviewTestBase + helper alur baru (tanpa daftar dokter)."""

    def setUp(self):
        super().setUp()
        self.url_sdm = reverse("sdm:sdm", args=[self.kredensial.pk])

    def u(self, nama, *args):
        return reverse(f"sdm:{nama}", args=[self.kredensial.pk, *args])

    def aspek(self):
        return AspekSDM.objects.get(kredensial=self.kredensial)

    def upload_rekap(self, **kwargs):
        return services.upload_rekap_sip(kredensial=self.segar(), berkas=unggah_rekap(**kwargs), oleh=self.admin)

    def simpan(self, jumlah=None, manual=None, lengkap=True):
        if lengkap:
            unggah_bukti(self.segar(), oleh=self.admin)  # sertifikasi Ya wajib disertai file sertifikat (fiktif)
        return services.simpan_aspek_sdm(
            self.segar(), manual or jawaban_manual(), oleh=self.admin, lengkap=lengkap, jumlah=JUMLAH_STANDAR if jumlah is None else jumlah
        )

    def isi_sdm_baru(self, jumlah=None):
        self.upload_rekap()
        return self.simpan(jumlah)

    def lengkapi_baru(self, jumlah=None):
        self.isi_identitas()
        self.isi_legalitas()
        self.isi_sdm_baru(jumlah)
        self.isi_sarpras()
        self.isi_lainnya()

    def post_sdm(self, aksi, jumlah=None, manual=None, **kwargs):
        unggah_bukti(self.segar(), oleh=self.admin)  # sertifikasi Ya wajib disertai file sertifikat (fiktif)
        data = {"aksi": aksi}
        data.update({f"sdm-{k}": "" if v is None else str(v) for k, v in (JUMLAH_STANDAR if jumlah is None else jumlah).items()})
        data.update({f"sdm-{k}": v for k, v in (manual or jawaban_manual()).items()})
        return self.client.post(self.url_sdm, data, **kwargs)


class HalamanBaruTests(JumlahTestBase):
    def test_halaman_baru_sederhana_tanpa_istilah_daftar_dokter(self):
        response = self.client.get(self.url_sdm)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "sdm/sdm_jumlah.html")
        for teks in ("Rekap SIP Dokter", "Jumlah dokter umum", "Penyakit dalam", "Gizi klinik", "Tenaga Kesehatan Lain",
                     "Tenaga Lainnya", "Sertifikasi", 'name="aksi" value="simpan"'):  # fmt: skip
            self.assertContains(response, teks)
        for teks in ("Verifikasi Tahap", "Review Final", "Tambah dokter", "Daftar Dokter Aktif", "Daftar dokter aktif",
                     "kandidat", "maks."):  # fmt: skip
            self.assertNotContains(response, teks)

    def test_sdm_tanpa_dropdown_dan_input_jumlah_numerik_tanpa_max(self):
        html = self.client.get(self.url_sdm).content.decode()

        # Dropdown hanya pada tabel Rekap SIP Dokter (jenis dokter); isian SDM utama tanpa dropdown.
        self.assertNotRegex(html, r'<select[^>]*name="sdm-')
        inputs = re.findall(r'<input[^>]*name="sdm-jumlah_[a-z_]+"[^>]*>', html)
        self.assertEqual(len(inputs), 18)  # dokter umum + 17 spesialis
        for tag in inputs:
            self.assertIn('type="number"', tag)
            self.assertIn('inputmode="numeric"', tag)
            self.assertIn('min="0"', tag)
            self.assertNotRegex(tag, r"\smax=")  # tidak ada batas maksimum di HTML
        self.assertIn('name="sdm-apoteker"', html)  # butir Ya/Tidak tetap radio, bukan dropdown

    def test_label_17_spesialis_resmi_ada(self):
        response = self.client.get(self.url_sdm)
        self.assertEqual(len(response.context["field_spesialis"]), 17)
        for _kode, label in katalog.SPESIALISASI_RESMI:
            self.assertContains(response, label)

    def test_butir_ya_tidak_item_existing_dipertahankan(self):
        response = self.client.get(self.url_sdm)
        for label in ("Apoteker", "Perawat", "Perawat rehabilitasi medik", "Fisioterapis", "Terapis okupasi",
                      "Dokter di Ruang gawat darurat", "Tenaga administrasi", "Tenaga keamanan", "Tenaga kebersihan",
                      "Hiperkes", "AK3", "ACLS", "ATLS", "BTLS"):  # fmt: skip
            self.assertContains(response, label)
        self.assertContains(response, "Ada")  # tenaga kesehatan: Ada/Tidak
        self.assertContains(response, "Ya")  # tenaga lainnya & sertifikasi: Ya/Tidak


class SimpanJumlahTests(JumlahTestBase):
    def test_simpan_draft_menyimpan_jumlah_dokter(self):
        self.simpan(lengkap=False)

        aspek = self.aspek()
        self.assertEqual(aspek.jumlah_dokter_umum, 3)
        self.assertEqual(aspek.jumlah_penyakit_dalam, 2)
        self.assertEqual(aspek.jumlah_mata, 1)
        self.assertEqual(aspek.jumlah_bedah, 0)
        self.assertEqual(sum(v for k, v in aspek.jumlah().items() if k != "jumlah_dokter_umum"), 3)
        self.assertIsNone(aspek.nilai_aspek_a)  # draft tidak mencatat nilai

    def test_draft_boleh_kosong_dan_none_berarti_belum_diisi(self):
        services.simpan_aspek_sdm(self.segar(), {}, oleh=self.admin, lengkap=False, jumlah={"jumlah_dokter_umum": 2})
        aspek = self.aspek()
        self.assertEqual(aspek.jumlah_dokter_umum, 2)
        self.assertIsNone(aspek.jumlah_bedah)
        ringkasan = services.ringkasan_final(aspek)
        self.assertIsNone(ringkasan["dokter_spesialis"])
        self.assertIsNone(ringkasan["total"])

    def test_lanjut_menyimpan_dan_mencatat_nilai_a(self):
        self.upload_rekap()

        aspek = self.simpan()

        self.assertEqual(aspek.nilai_aspek_a, 17)
        self.assertIsNone(aspek.daftar_final_id)
        self.assertEqual(aspek.rincian_nilai["nilai_aspek"], 17)
        self.assertTrue(services.sdm_lengkap(self.segar()))

    def test_lanjut_wajib_semua_jumlah_terisi(self):
        self.upload_rekap()
        jumlah = {**JUMLAH_STANDAR, "jumlah_radiologi": None}

        with self.assertRaises(services.SDMTidakValid) as ctx:
            self.simpan(jumlah)

        self.assertIn("jumlah_radiologi", ctx.exception.errors)
        self.assertIsNone(self.aspek().nilai_aspek_a)

    def test_lanjut_wajib_rekap_sip(self):
        with self.assertRaises(services.SDMTidakValid) as ctx:
            self.simpan()

        self.assertIn(services.PESAN_REKAP_BELUM_ADA, ctx.exception.errors["__all__"])
        self.assertFalse(services.sdm_lengkap(self.segar()))

    def test_lanjut_wajib_semua_pilihan_ya_tidak(self):
        self.upload_rekap()
        with self.assertRaises(services.SDMTidakValid) as ctx:
            self.simpan(manual=jawaban_manual(apoteker=JawabanSDM.BELUM_DIJAWAB))
        self.assertIn("apoteker", ctx.exception.errors)

    def test_nilai_negatif_ditolak_service(self):
        for nilai in (-1, -100):
            with self.subTest(nilai=nilai), self.assertRaises(services.SDMTidakValid) as ctx:
                services.simpan_aspek_sdm(self.segar(), {}, oleh=self.admin, lengkap=False, jumlah={"jumlah_bedah": nilai})
            self.assertEqual(ctx.exception.errors["jumlah_bedah"], ["Jumlah tidak boleh negatif."])
        self.assertIsNone(self.aspek().jumlah_bedah)

    def test_bukan_bilangan_bulat_ditolak_service(self):
        for nilai in ("5", 5.5, True, [3]):
            with self.subTest(nilai=nilai), self.assertRaises(services.SDMTidakValid):
                services.simpan_aspek_sdm(self.segar(), {}, oleh=self.admin, lengkap=False, jumlah={"jumlah_bedah": nilai})

    def test_field_jumlah_tidak_dikenal_ditolak(self):
        with self.assertRaises(services.SDMTidakValid):
            services.simpan_aspek_sdm(self.segar(), {}, oleh=self.admin, lengkap=False, jumlah={"jumlah_dokter_gigi": 3})

    def test_tanpa_batas_maksimum_angka_besar_tersimpan_dan_dinilai(self):
        for besar in (100, 10_000, 10**6, 10**12):
            with self.subTest(besar=besar):
                jumlah = {**JUMLAH_STANDAR, "jumlah_dokter_umum": besar, "jumlah_penyakit_dalam": besar}
                self.upload_rekap() if not services.rekap_sip_current(self.segar()) else None
                aspek = self.simpan(jumlah)
                self.assertEqual(aspek.jumlah_dokter_umum, besar)
                self.assertEqual(aspek.jumlah_penyakit_dalam, besar)
                self.assertEqual(services.evaluasi_sdm(self.segar(), aspek=aspek).nilai_aspek, 2 + 2 + 14)  # umum>6 -> 2; PD, Mata ada

    def test_melewati_batas_teknis_penyimpanan_ditolak_dengan_pesan_bukan_galat(self):
        with self.assertRaises(services.SDMTidakValid) as ctx:
            services.simpan_aspek_sdm(
                self.segar(), {}, oleh=self.admin, lengkap=False, jumlah={"jumlah_bedah": services.JUMLAH_BATAS_TEKNIS + 1}
            )
        self.assertEqual(ctx.exception.errors["jumlah_bedah"], ["Angka terlalu besar untuk disimpan."])
        aspek = services.simpan_aspek_sdm(
            self.segar(), {}, oleh=self.admin, lengkap=False, jumlah={"jumlah_bedah": services.JUMLAH_BATAS_TEKNIS}
        )
        self.assertEqual(aspek.jumlah_bedah, services.JUMLAH_BATAS_TEKNIS)


class FormulirHttpTests(JumlahTestBase):
    def test_post_draft_menyimpan_jumlah_lewat_halaman(self):
        response = self.post_sdm("simpan_draft")

        self.assertRedirects(response, self.url_sdm)
        aspek = self.aspek()
        self.assertEqual((aspek.jumlah_dokter_umum, aspek.jumlah_penyakit_dalam), (3, 2))
        response = self.client.get(self.url_sdm)
        self.assertContains(response, 'value="3"')  # nilai tersimpan tampil lagi

    def test_post_lanjut_lengkap_pindah_ke_sarpras(self):
        self.upload_rekap()

        response = self.post_sdm("simpan_lanjut")

        self.assertRedirects(response, reverse("sarpras:sarpras", args=[self.kredensial.pk]))
        self.assertEqual(self.aspek().nilai_aspek_a, 17)

    def test_post_nilai_negatif_ditolak(self):
        response = self.post_sdm("simpan_draft", jumlah={**JUMLAH_STANDAR, "jumlah_bedah": -3})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Jumlah tidak boleh negatif.")
        self.assertIsNone(self.aspek().jumlah_dokter_umum)  # tidak ada yang tersimpan

    def test_post_non_numerik_ditolak(self):
        for nilai in ("abc", "1.000", "1,5", "5.5", "1e3", "5 6", "--1", "+3", "Ù£"):
            with self.subTest(nilai=nilai):
                response = self.post_sdm("simpan_draft", jumlah={**JUMLAH_STANDAR, "jumlah_mata": nilai})
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors.get("jumlah_mata"))
                self.assertIsNone(self.aspek().jumlah_mata)

    def test_post_angka_di_atas_batas_teknis_pesan_jelas(self):
        response = self.post_sdm("simpan_draft", jumlah={**JUMLAH_STANDAR, "jumlah_mata": 10**30})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Angka terlalu besar untuk disimpan.")

    def test_post_angka_besar_diterima(self):
        response = self.post_sdm("simpan_draft", jumlah={**JUMLAH_STANDAR, "jumlah_dokter_umum": 5_000_000})
        self.assertRedirects(response, self.url_sdm)
        self.assertEqual(self.aspek().jumlah_dokter_umum, 5_000_000)

    def test_lanjut_jumlah_kosong_ditolak_dengan_pesan_per_field(self):
        self.upload_rekap()
        response = self.post_sdm("simpan_lanjut", jumlah={**JUMLAH_STANDAR, "jumlah_dokter_umum": None})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Isi jumlah (isi 0 bila tidak ada).")
        self.assertIsNone(self.aspek().nilai_aspek_a)

    def test_lanjut_tanpa_rekap_ditolak_dengan_pesan(self):
        response = self.post_sdm("simpan_lanjut")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Rekap SIP Dokter belum ada")
        self.assertIsNone(self.aspek().nilai_aspek_a)

    def test_lanjut_dokter_umum_0_dan_0_tetap_perlu_konfirmasi(self):
        self.upload_rekap()
        for umum in (0,):
            with self.subTest(umum=umum):
                response = self.post_sdm("simpan_lanjut", jumlah={**JUMLAH_STANDAR, "jumlah_dokter_umum": umum})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "perlu dikonfirmasi sebelum dapat dilanjutkan")
                self.assertIsNone(self.aspek().nilai_aspek_a)

    def test_draft_dokter_umum_0_boleh_tersimpan_tetapi_ditandai_perlu_konfirmasi(self):
        response = self.post_sdm("simpan_draft", jumlah={**JUMLAH_STANDAR, "jumlah_dokter_umum": 0}, follow=True)
        self.assertEqual(self.aspek().jumlah_dokter_umum, 0)
        self.assertContains(response, "PERLU KONFIRMASI")


class AturanDokterUmumTests(JumlahTestBase):
    """Aturan nilai dokter umum TIDAK berubah: 1-5 -> 1; lebih dari 6 -> 2; tepat 6 dan 0 -> PERLU KONFIRMASI."""

    def evaluasi(self, umum):
        self.simpan(jumlah={**JUMLAH_STANDAR, "jumlah_dokter_umum": umum}, lengkap=False)
        hasil = services.evaluasi_sdm(self.segar())
        return {b.kode: b for b in hasil.butir}["jumlah_dokter_umum"]

    def test_nilai_dokter_umum_0_1_5_6_7_dan_angka_besar(self):
        harapan = {
            0: (None, aturan.STATUS_PERLU_KONFIRMASI),
            1: (1, aturan.STATUS_FINAL),
            5: (1, aturan.STATUS_FINAL),
            6: (2, aturan.STATUS_FINAL),  # keputusan pemilik produk: >= 6 bernilai 2
            7: (2, aturan.STATUS_FINAL),
            100: (2, aturan.STATUS_FINAL),
            10**9: (2, aturan.STATUS_FINAL),
        }
        for umum, (nilai, status) in harapan.items():
            with self.subTest(umum=umum):
                butir = self.evaluasi(umum)
                self.assertEqual((butir.nilai, butir.status), (nilai, status))

    def test_dokter_umum_0_membuat_nilai_a_tidak_final(self):
        self.evaluasi(0)
        hasil = services.evaluasi_sdm(self.segar())
        self.assertEqual(hasil.status, aturan.STATUS_PERLU_KONFIRMASI)
        self.assertIsNone(hasil.nilai_aspek)

    def test_spesialis_nol_tidak_ada_dan_lebih_dari_nol_ada(self):
        jumlah = isian_jumlah(3, PENYAKIT_DALAM=1, BEDAH=250_000, MATA=0)
        self.simpan(jumlah, lengkap=False)
        butir = {b.kode: b for b in services.evaluasi_sdm(self.segar()).butir}

        self.assertEqual((butir["spesialis_PENYAKIT_DALAM"].nilai, butir["spesialis_PENYAKIT_DALAM"].keterangan), (1, "Ada"))
        self.assertEqual(butir["spesialis_BEDAH"].nilai, 1)  # jumlah berapa pun > 0 = Ada
        self.assertEqual((butir["spesialis_MATA"].nilai, butir["spesialis_MATA"].keterangan), (0, "Tidak"))
        self.assertEqual(butir["spesialis_GIZI_KLINIK"].nilai, 0)

    def test_spesialis_belum_diisi_bukan_tidak(self):
        services.simpan_aspek_sdm(self.segar(), {}, oleh=self.admin, lengkap=False, jumlah={"jumlah_dokter_umum": 3})
        butir = {b.kode: b for b in services.evaluasi_sdm(self.segar()).butir}
        self.assertEqual(butir["spesialis_BEDAH"].status, aturan.STATUS_BELUM_LENGKAP)
        self.assertIsNone(butir["spesialis_BEDAH"].nilai)


class RekapSipTests(JumlahTestBase):
    def test_upload_satu_dokumen_rekap_multi_halaman_lewat_halaman(self):
        response = self.client.post(self.u("upload_rekap_sip"), {"rekap-berkas": unggah_rekap(halaman=3)})

        self.assertRedirects(response, self.url_sdm + "#rekap-sip", fetch_redirect_response=False)
        dokumen = Dokumen.objects.get(kredensial=self.kredensial, jenis=JenisDokumen.REKAP_SIP_DOKTER)
        self.assertTrue(dokumen.is_current)
        self.assertEqual(dokumen.tipe_file, "PDF")
        self.assertRegex(dokumen.file.name, r"^rekap_sip_dokter/[0-9a-f]{32}\.pdf$")
        self.assertEqual(dokumen.status_proses, StatusProses.UPLOADED)  # tidak diekstraksi otomatis
        self.assertFalse(HasilEkstraksi.objects.exists())
        halaman = self.client.get(self.url_sdm)
        self.assertContains(halaman, "File rekap diupload")
        self.assertContains(halaman, dokumen.nama_file_asli)

    def test_upload_gambar_png_dan_jpeg_diterima(self):
        for nama, format_, tipe in (("rekap.png", "PNG", "image/png"), ("rekap.jpg", "JPEG", "image/jpeg"), ("rekap.jpeg", "JPEG", "image/jpeg")):
            with self.subTest(nama=nama):
                response = self.client.post(self.u("upload_rekap_sip"), {"rekap-berkas": unggah(nama, gambar(format_), tipe)})
                self.assertEqual(response.status_code, 302)
        self.assertEqual(Dokumen.objects.filter(jenis=JenisDokumen.REKAP_SIP_DOKTER).count(), 3)
        self.assertEqual(Dokumen.objects.filter(jenis=JenisDokumen.REKAP_SIP_DOKTER, is_current=True).count(), 1)

    def test_upload_ulang_menggantikan_dan_menyimpan_histori(self):
        pertama = self.upload_rekap(nama="rekap-1.pdf")
        kedua = self.upload_rekap(nama="rekap-2.pdf")

        pertama.refresh_from_db()
        self.assertFalse(pertama.is_current)
        self.assertEqual(kedua.menggantikan_id, pertama.pk)
        self.assertEqual(services.rekap_sip_current(self.segar()).pk, kedua.pk)
        self.assertContains(self.client.get(self.url_sdm), "Rekap sebelumnya (1)")

    def test_format_tidak_didukung_ditolak(self):
        response = self.client.post(self.u("upload_rekap_sip"), {"rekap-berkas": unggah("rekap.docx", b"PK\x03\x04 palsu", "application/msword")})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Dokumen.objects.filter(jenis=JenisDokumen.REKAP_SIP_DOKTER).exists())

    def test_tidak_ada_upload_sip_per_dokter_di_halaman_sdm(self):
        html = self.client.get(self.url_sdm).content.decode()
        # Kolom upload: Rekap SIP Dokter (Excel template + PDF/gambar lampiran, satu field yang sama) + lima file
        # sertifikat (tampil saat sertifikasi dijawab Ya). SIP per dokter diupload pada Aspek Legalitas.
        self.assertEqual(html.count('type="file"'), 7)
        self.assertEqual(html.count('name="rekap-berkas"'), 2)
        self.assertNotIn("/legalitas/dokumen/sip/upload/", html)

    def test_unggah_rekap_tidak_membuat_dokter_individual_dan_tidak_menilai(self):
        self.upload_rekap()
        self.assertFalse(KandidatDokter.objects.exists())
        self.assertFalse(VerifikasiDaftarDokter.objects.exists())
        self.assertIsNone(self.aspek().nilai_aspek_a)

    def test_rekap_tidak_memengaruhi_status_legalitas_upload_sip(self):
        self.upload_rekap()
        self.assertFalse(Dokumen.objects.filter(jenis=JenisDokumen.SIP).exists())

    def test_download_rekap_lewat_view_dokumen(self):
        dokumen = self.upload_rekap()
        response = self.client.get(reverse("documents:unduh", args=[self.kredensial.pk, dokumen.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))
        response.close()

    def test_upload_rekap_ditolak_pada_kredensial_terkunci(self):
        from apps.kredensial.models import Kredensial, StatusKredensial

        Kredensial.objects.filter(pk=self.kredensial.pk).update(status=StatusKredensial.READY_FOR_EXPORT)
        response = self.client.post(self.u("upload_rekap_sip"), {"rekap-berkas": unggah_rekap()})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Dokumen.objects.filter(jenis=JenisDokumen.REKAP_SIP_DOKTER).exists())


class OcrRekapTests(JumlahTestBase):
    def baca(self, dokumen, **data):
        return self.client.post(self.u("baca_teks_rekap_sip", dokumen.pk), data, follow=True)

    def test_ocr_tidak_membuat_dokter_individual_dan_tidak_menentukan_nilai(self):
        dokumen = self.upload_rekap()
        self.simpan(lengkap=True)
        nilai_sebelum = self.aspek().nilai_aspek_a
        self.ekstraktor = EkstraktorPalsu(teks=TEKS_DAFTAR_STANDAR)  # teks berisi baris dokter, tetap tidak diparsing

        response = self.baca(dokumen)

        self.assertEqual(response.status_code, 200)
        hasil = HasilEkstraksi.objects.get(dokumen=dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.BERHASIL)
        self.assertEqual(hasil.teks_mentah, TEKS_DAFTAR_STANDAR)
        self.assertTrue(hasil.parser.startswith("rekap_sip_dokter/"))
        self.assertEqual(list(hasil.field_terparsing), ["catatan"])  # tidak ada dokter/nomor SIP terparsing
        self.assertEqual(KandidatDokter.objects.count(), 0)
        self.assertEqual(DokterTerverifikasi.objects.count(), 0)
        self.assertEqual(self.aspek().nilai_aspek_a, nilai_sebelum)
        self.assertEqual(services.evaluasi_sdm(self.segar()).nilai_aspek, nilai_sebelum)
        self.assertContains(response, "hanya informasi pendukung")
        self.assertNotContains(response, "memengaruhi nilai")  # tidak menyinggung mekanisme penilaian

    def test_raw_ocr_append_only_setiap_percobaan_baris_baru(self):
        dokumen = self.upload_rekap()
        self.ekstraktor = EkstraktorPalsu(teks=TEKS_DAFTAR_STANDAR)
        self.baca(dokumen)
        self.baca(dokumen)
        self.assertEqual(HasilEkstraksi.objects.filter(dokumen=dokumen).count(), 2)

    def test_ocr_nonaktif_upload_dan_alur_manual_tetap_berjalan(self):
        self.isi_identitas()
        self.isi_legalitas()
        dokumen = self.upload_rekap(nama="rekap.pdf")
        self.ekstraksi_gagal("OCR dinonaktifkan pada deployment ini.")

        response = self.baca(dokumen)

        hasil = HasilEkstraksi.objects.get(dokumen=dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.GAGAL)
        self.assertContains(response, "Tidak masalah")
        self.assertContains(response, "Teks tidak terbaca otomatis")
        # Alur manual tetap bisa diselesaikan sampai nilai tercatat dan Review.
        self.simpan()
        self.isi_sarpras()
        self.isi_lainnya()
        self.assertTrue(review.nilai_kredensial_final(self.segar()))

    def test_ocr_dinonaktifkan_setting_asli_gambar_gagal_dengan_rapi(self):
        from django.test import override_settings

        from apps.ocr.pipeline import EkstraktorLokal

        with override_settings(OCR_DINONAKTIFKAN=True):
            self.ekstraktor = EkstraktorLokal()  # ekstraktor asli (bukan palsu) dengan OCR dinonaktifkan
            response = self.client.post(self.u("upload_rekap_sip"), {"rekap-berkas": unggah("rekap.png", gambar("PNG"), "image/png")})
            self.assertEqual(response.status_code, 302)
            dokumen = services.rekap_sip_current(self.segar())
            self.assertIsNotNone(dokumen)  # upload tetap berhasil walau OCR nonaktif
            self.baca(dokumen)

        hasil = HasilEkstraksi.objects.get(dokumen=dokumen)
        self.assertEqual(hasil.status, StatusEkstraksi.GAGAL)
        self.assertEqual(KandidatDokter.objects.count(), 0)
        dokumen.refresh_from_db()
        self.assertEqual(dokumen.status_proses, StatusProses.FAILED)
        self.assertTrue(services.rekap_sip_current(self.segar()))  # rekap tetap sah sebagai syarat

    def test_baca_teks_hanya_untuk_rekap_milik_kredensial_ini(self):
        lain = self.buat_kredensial(faskes=self.buat_faskes("K002", "RS Beta"))
        dokumen_lain = services.upload_rekap_sip(kredensial=lain, berkas=unggah_rekap(), oleh=self.admin)
        response = self.client.post(self.u("baca_teks_rekap_sip", dokumen_lain.pk))
        self.assertEqual(response.status_code, 404)
        self.assertFalse(HasilEkstraksi.objects.exists())

    def test_baca_teks_dokumen_bukan_rekap_404(self):
        from apps.documents import services as dokumen_services

        izin = dokumen_services.upload_dokumen(
            kredensial=self.kredensial, jenis=JenisDokumen.IZIN_OPERASIONAL, berkas=unggah_rekap(nama="izin.pdf"), oleh=self.admin
        )
        self.assertEqual(self.client.post(self.u("baca_teks_rekap_sip", izin.pk)).status_code, 404)


class ReviewBaruTests(JumlahTestBase):
    def test_review_tidak_menunggu_verifikasi_tahap_1_atau_2(self):
        self.lengkapi_baru()

        hasil = review.susun_review(self.segar())

        self.assertTrue(hasil.hasil.is_final)
        self.assertEqual(hasil.per_kode["sdm"].status, review.STATUS_SIAP)
        self.assertEqual(hasil.per_kode["sdm"].nilai, 17)
        aspek = self.aspek()
        self.assertIsNone(aspek.daftar_final_id)
        self.assertIsNone(aspek.verifikasi_tahap_1_id)
        self.assertFalse(VerifikasiDaftarDokter.objects.exists())
        self.assertFalse(KandidatDokter.objects.exists())
        html = self.client.get(reverse("kredensial:review", args=[self.kredensial.pk])).content.decode()
        for teks in ("Verifikasi Tahap", "Daftar dokter aktif", "Daftar Dokter Aktif"):
            self.assertNotIn(teks, html)  # frasa alur daftar-dokter lama tidak muncul

    def test_review_sdm_belum_siap_menyebut_syarat_baru_bukan_daftar_final(self):
        self.isi_identitas()
        self.isi_legalitas()
        bagian = review.susun_review(self.segar()).per_kode["sdm"]
        self.assertEqual(bagian.status, review.STATUS_BELUM_LENGKAP)
        teks = " ".join(bagian.alasan)
        self.assertIn("Rekap SIP Dokter belum ada", teks)
        self.assertIn("jumlah dokter belum diisi", teks)
        self.assertNotIn("Verifikasi", teks)
        self.assertNotIn("daftar dokter", teks.lower())

    def test_review_dokter_umum_0_perlu_konfirmasi_tetap(self):
        self.lengkapi_baru()
        services.simpan_aspek_sdm(self.segar(), jawaban_manual(), oleh=self.admin, lengkap=False, jumlah={"jumlah_dokter_umum": 0})
        bagian = review.susun_review(self.segar()).per_kode["sdm"]
        self.assertEqual(bagian.status, review.STATUS_PERLU_KONFIRMASI)
        self.assertIsNone(bagian.nilai)

    def test_review_nilai_harus_dicatat_ulang_setelah_jumlah_berubah(self):
        self.lengkapi_baru()
        services.simpan_aspek_sdm(self.segar(), jawaban_manual(), oleh=self.admin, lengkap=False, jumlah={"jumlah_dokter_umum": 9})
        bagian = review.susun_review(self.segar()).per_kode["sdm"]
        self.assertEqual(bagian.status, review.STATUS_BELUM_LENGKAP)  # draft mengosongkan nilai tercatat
        self.assertIn("lalu tekan Simpan.", " ".join(bagian.alasan))
        self.simpan({**JUMLAH_STANDAR, "jumlah_dokter_umum": 9})
        self.assertEqual(review.susun_review(self.segar()).per_kode["sdm"].nilai, 18)  # 2 + 2 + 14

    def test_rekap_diganti_tetap_lengkap(self):
        self.lengkapi_baru()
        self.upload_rekap(nama="rekap-baru.pdf")
        self.assertTrue(review.nilai_kredensial_final(self.segar()))

    def test_stepper_sdm_lengkap_tanpa_daftar_final(self):
        self.lengkapi_baru()
        sdm = next(l for l in susun_langkah(self.segar()) if l["kode"] == "sdm")
        self.assertTrue(sdm["selesai"])
        self.assertTrue(next(l for l in susun_langkah(self.segar()) if l["kode"] == "review")["selesai"])

    def test_detail_kredensial_tampil_rekap_dan_jumlah(self):
        self.lengkapi_baru()
        html = self.client.get(reverse("kredensial:detail", args=[self.kredensial.pk])).content.decode()
        self.assertIn("Rekap SIP Dokter", html)
        self.assertNotIn("Daftar dokter aktif", html)

    def test_halaman_review_final_lama_dialihkan_untuk_kredensial_baru(self):
        response = self.client.get(self.u("review"))
        self.assertRedirects(response, self.url_sdm)


class ScoringTetapTests(JumlahTestBase):
    def test_total_319_bobot_4_3_2_dan_kategori(self):
        self.lengkapi_baru(JUMLAH_MAKS)

        hasil = review.susun_review(self.segar()).hasil

        self.assertTrue(hasil.is_final)
        self.assertEqual(hasil.a, 33)
        self.assertEqual((hasil.b, hasil.c), (57, 8))
        self.assertEqual(hasil.maksimum, 319)
        self.assertEqual({k.kode: k.bobot for k in hasil.komponen}, {"a": 4, "b": 3, "c": 2})
        self.assertEqual(hasil.total, 33 * 4 + 57 * 3 + 8 * 2)
        self.assertEqual(hasil.total, 319)
        self.assertEqual(hasil.kategori, "A")
        self.assertEqual(hasil.persentase_tampil, aturan_kredensial.bulatkan_persentase(hasil.persentase_exact))

    def test_standar_a17_total_255_kategori_a(self):
        self.lengkapi_baru(JUMLAH_STANDAR)
        hasil = review.susun_review(self.segar()).hasil
        self.assertEqual((hasil.a, hasil.total), (17, 255))
        self.assertEqual(hasil.kategori, "A")  # 79,94 persen

    def test_ambang_kategori_a_b_c(self):
        kategori = aturan_kredensial.kategori_kredensial
        self.assertEqual(kategori(75), "B")  # tepat 75 -> B
        self.assertEqual(kategori(50), "B")  # tepat 50 -> B
        self.assertEqual(kategori(76), "A")
        self.assertEqual(kategori(49), "C")
        from fractions import Fraction

        self.assertEqual(kategori(Fraction(7501, 100)), "A")
        self.assertEqual(kategori(Fraction(4999, 100)), "C")

    def test_nilai_sdm_maks_internal_33(self):
        self.upload_rekap()
        aspek = self.simpan(JUMLAH_MAKS)
        self.assertEqual(aspek.nilai_aspek_a, 33)

    def test_nilai_sdm_minimum_semua_tidak(self):
        self.upload_rekap()
        aspek = self.simpan(isian_jumlah(1), manual=jawaban_manual(JawabanSDM.TIDAK))
        self.assertEqual(aspek.nilai_aspek_a, 1)  # hanya dokter umum 1-5 -> 1


class AlurLamaTests(JumlahTestBase):
    """Credential lama (daftar dokter + Verifikasi Tahap 1/2) tetap berfungsi penuh."""

    def test_klasifikasi_alur_baru_dan_lama(self):
        self.assertFalse(self.aspek().memakai_daftar_dokter)  # kredensial kosong -> alur baru
        self.upload_daftar(TEKS_DAFTAR_STANDAR)
        self.assertTrue(self.aspek().memakai_daftar_dokter)  # ada dokumen/kandidat daftar dokter -> alur lama

    def test_kredensial_lama_penuh_tetap_dinilai_dari_daftar_final(self):
        self.lengkapi()

        aspek = self.aspek()
        self.assertTrue(aspek.memakai_daftar_dokter)
        self.assertIsNotNone(aspek.daftar_final_id)
        self.assertEqual(aspek.nilai_aspek_a, 17)
        self.assertTrue(review.nilai_kredensial_final(self.segar()))
        data = review.susun_review(self.segar()).per_kode["sdm"].data
        self.assertEqual(data["mode_input"], "DAFTAR_DOKTER")
        self.assertIsNone(data["rekap_sip"])
        self.assertEqual(data["daftar_final_id"], aspek.daftar_final_id)

    def test_halaman_sdm_lama_masih_tampil_untuk_kredensial_lama(self):
        self.lengkapi()
        response = self.client.get(self.url_sdm)
        self.assertTemplateUsed(response, "sdm/sdm.html")
        self.assertContains(response, "Daftar dokter FINAL")
        self.assertEqual(self.client.get(self.u("review")).status_code, 200)  # riwayat daftar final dapat dilihat

    def test_layanan_alur_lama_ditolak_bila_alur_jumlah_sudah_dipakai(self):
        self.upload_rekap()
        with self.assertRaises(services.SDMError):
            services.upload_daftar_dokter(kredensial=self.segar(), berkas=unggah_pdf_daftar(), oleh=self.admin)
        with self.assertRaises(services.SDMError):
            services.tambah_dokter_manual(self.segar(), {"nama": "dr. Fiktif", "kategori": katalog.DOKTER_UMUM}, oleh=self.admin)
        self.assertFalse(self.aspek().memakai_daftar_dokter)

    def test_rekap_dan_jumlah_ditolak_pada_kredensial_lama(self):
        self.upload_daftar(TEKS_DAFTAR_STANDAR)
        with self.assertRaises(services.SDMError):
            self.upload_rekap()
        with self.assertRaises(services.SDMError):
            services.simpan_aspek_sdm(self.segar(), {}, oleh=self.admin, lengkap=False, jumlah={"jumlah_dokter_umum": 3})

    def test_histori_daftar_final_tidak_terpengaruh_input_jumlah_kredensial_lain(self):
        self.lengkapi()
        lain = self.buat_kredensial(faskes=self.buat_faskes("K009", "RS Gamma"))
        services.simpan_aspek_sdm(lain, {}, oleh=self.admin, lengkap=False, jumlah={"jumlah_dokter_umum": 4})
        self.assertTrue(self.aspek().memakai_daftar_dokter)
        self.assertEqual(self.aspek().nilai_aspek_a, 17)


class LegalitasTanpaReferensiTests(JumlahTestBase):
    def test_referensi_identitas_tidak_muncul_di_legalitas(self):
        self.isi_identitas()  # NPWP, dokter penanggung jawab, jenis terisi

        response = self.client.get(reverse("kredensial:legalitas", args=[self.kredensial.pk]))

        self.assertEqual(response.status_code, 200)
        for teks in ("Referensi", "NPWP pada Identitas", "Dokter penanggung jawab pada Identitas", "Jenis pada Identitas",
                     "keputusan butir ini tetap dipilih manual", "01.234.567.8-901.000"):  # fmt: skip
            self.assertNotContains(response, teks)

    def test_aturan_bisnis_legalitas_dan_item_npwp_tetap_ada(self):
        response = self.client.get(reverse("kredensial:legalitas", args=[self.kredensial.pk]))
        # Aturan dokumen tetap tampil sebagai keterangan per butir (teks pengantar halaman dihapus).
        self.assertContains(response, "Belum ada dokumen Surat Izin Operasional yang diupload.")
        self.assertContains(response, "NPWP")  # butir Legalitas NPWP (Ya/Tidak) tetap
        self.assertContains(response, 'name="legalitas-npwp"')
        self.assertContains(response, 'id="bukti-npwp"')  # upload file NPWP saat dijawab Ya

    def test_npwp_di_identitas_tetap_ada(self):
        response = self.client.get(reverse("kredensial:identitas", args=[self.kredensial.pk]))
        self.assertContains(response, 'name="plkk-npwp"')


class KeamananTests(JumlahTestBase):
    def test_tanpa_autentikasi_bisa_membuka_dan_menyimpan(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url_sdm).status_code, 200)

        response = self.post_sdm("simpan_draft")

        self.assertRedirects(response, self.url_sdm)
        self.assertEqual(self.aspek().diperbarui_oleh, get_system_actor())
        self.assertNotIn("login", response.url)

    def test_post_tanpa_token_csrf_403(self):
        klien = Client(enforce_csrf_checks=True)
        for url, data in (
            (self.url_sdm, {"aksi": "simpan_draft", "sdm-jumlah_dokter_umum": "3"}),
            (self.u("upload_rekap_sip"), {}),
            (self.u("baca_teks_rekap_sip", 1), {}),
        ):
            with self.subTest(url=url):
                self.assertEqual(klien.post(url, data).status_code, 403)
        self.assertIsNone(self.aspek().jumlah_dokter_umum)

    def test_post_dengan_token_csrf_diterima(self):
        klien = Client(enforce_csrf_checks=True)
        halaman = klien.get(self.url_sdm)
        token = halaman.cookies["csrftoken"].value
        data = {"aksi": "simpan_draft", "csrfmiddlewaretoken": token, "sdm-jumlah_dokter_umum": "3"}
        self.assertEqual(klien.post(self.url_sdm, data).status_code, 302)
        self.assertEqual(self.aspek().jumlah_dokter_umum, 3)

    def test_get_aksi_rekap_tidak_diizinkan(self):
        self.assertEqual(self.client.get(self.u("upload_rekap_sip")).status_code, 405)

    def test_kredensial_lain_tidak_bisa_dimanipulasi_lewat_post(self):
        lain = self.buat_kredensial(faskes=self.buat_faskes("K003", "RS Delta"))
        self.post_sdm("simpan_draft", jumlah={**JUMLAH_STANDAR, "kredensial": lain.pk})
        self.assertIsNone(AspekSDM.objects.get(kredensial=lain).jumlah_dokter_umum)


class MigrasiTests(TestCase):
    def test_makemigrations_check_bersih(self):
        call_command("makemigrations", check=True, dry_run=True, verbosity=0)
