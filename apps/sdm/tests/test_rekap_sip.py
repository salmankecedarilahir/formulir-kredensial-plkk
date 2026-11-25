"""Revisi mentor (November 2026): Rekap SIP Dokter -> jumlah dokter, bukti jawaban Ya, satu tombol Simpan.

Revisi November 2026 (arahan reviewer): SIP pada Aspek Legalitas hanya lampiran bukti, TANPA OCR. Data dokter diisi lewat
Template Excel (apps/sdm/tests/test_excel_rekap.py) atau manual. Baris lama bersumber SIP (hasil baca otomatis sebelum
revisi) tetap tersimpan dan tampil.

Semua data fiktif: PDF sintetis ber-text layer, storage temporary, tanpa OCR engine nyata.
"""

import io
from datetime import date

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from apps.documents import services as dokumen_services
from apps.documents.models import Dokumen, HasilEkstraksi, JenisDokumen
from apps.documents.tests.fixtures import pdf_tanpa_teks, unggah, unggah_pdf
from apps.kredensial import legalitas
from apps.kredensial.models import ITEM_LEGALITAS, JawabanLegalitas, Kredensial
from apps.kredensial.tests.base import IDENTITAS_LENGKAP
from apps.ocr.engines import OcrDinonaktifkan
from apps.ocr.pipeline import EkstraktorLokal, HasilPerHalaman
from apps.sdm import katalog, rekap, services
from apps.sdm.models import AspekSDM, DokterRekapSIP, JawabanSDM, SumberRekap

from .base import SDMTestMixin, jawaban_manual, pdf_halaman


def halaman_sip(nama, nomor, berakhir="30-06-2029"):
    return ["SURAT IZIN PRAKTIK DOKTER (FIKTIF)", f"Nomor SIP : {nomor}", f"Nama : {nama}",
            "Tempat praktik : RS Alfa (fiktif)", f"Berlaku s.d. {berakhir}"]


HALAMAN_STANDAR = (
    halaman_sip("dr. Andi Fiktif", "446/0001/SIP/UJI/2024"),
    halaman_sip("dr. Budi Contoh, Sp.PD", "446/0002/SIP/UJI/2024"),
    ["LAMPIRAN TANPA DATA DOKTER (FIKTIF)", "Halaman ini hanya berisi keterangan umum tanpa nama."],
    halaman_sip("drg. Citra Uji", "446/0003/SIP/UJI/2024", "01-01-2020"),
)


def unggah_sip(*halaman, nama="sip-gabungan.pdf"):
    return unggah(nama, pdf_halaman(*(halaman or HALAMAN_STANDAR)), "application/pdf")


def ekstraktor_teks():
    """Ekstraktor lokal nyata untuk text layer PDF; halaman scan tidak di-OCR (OCR dinonaktifkan)."""
    return EkstraktorLokal(engine_ocr=OcrDinonaktifkan())


class EkstraktorSatuHalaman(EkstraktorLokal):
    """Meniru batas waktu server: setiap panggilan hanya menyelesaikan satu halaman."""

    def ekstrak_per_halaman(self, path, tipe_file, halaman, *, batas_waktu):
        hasil = super().ekstrak_per_halaman(path, tipe_file, halaman[:1], batas_waktu=batas_waktu)
        return HasilPerHalaman(hasil.halaman, hasil.engine)


class PipelinePerHalamanTests(SimpleTestCase):
    def test_text_layer_per_halaman_dan_halaman_scan_tanpa_ocr(self):
        import tempfile, os

        isi = pdf_halaman(*HALAMAN_STANDAR[:2])
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            f.write(isi)
        self.addCleanup(os.remove, f.name)
        hasil = ekstraktor_teks().ekstrak_per_halaman(f.name, "PDF", [1, 2], batas_waktu=10)
        self.assertEqual([h.nomor for h in hasil.halaman], [1, 2])
        self.assertIn("Budi Contoh", hasil.halaman[1].teks)
        self.assertEqual({h.metode for h in hasil.halaman}, {"TEXT_LAYER_PDF"})

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as g:
            g.write(pdf_tanpa_teks())
        self.addCleanup(os.remove, g.name)
        scan = ekstraktor_teks().ekstrak_per_halaman(g.name, "PDF", [1], batas_waktu=10)
        self.assertEqual(scan.halaman[0].teks, "")
        self.assertIn("OCR otomatis tidak tersedia", scan.halaman[0].pesan)

    def test_jenis_dropdown_bolak_balik(self):
        for jenis in ("DOKTER_UMUM", "DOKTER_LAINNYA", "SP:PENYAKIT_DALAM", "SP:LAINNYA"):
            kategori, sp, lain = rekap.klasifikasi_dari_jenis(jenis, "Anak")
            baris = DokterRekapSIP(kategori=kategori, spesialisasi=sp, spesialisasi_lainnya=lain)
            self.assertEqual(rekap.nilai_jenis(baris), jenis)
        self.assertEqual(rekap.klasifikasi_dari_jenis("SP:BUKAN")[0], katalog.BELUM_TERKLASIFIKASI)

    def test_label_jenis_singkatan_tetap_kapital(self):
        def label(jenis):
            kategori, sp, lain = rekap.klasifikasi_dari_jenis(jenis, "Anak")
            return DokterRekapSIP(kategori=kategori, spesialisasi=sp, spesialisasi_lainnya=lain).label_jenis

        self.assertEqual(label("SP:THT_KL"), "Spesialis telinga hidung tenggorokan-bedah kepala leher (THT-KL)")
        self.assertEqual(label("SP:PENYAKIT_DALAM"), "Spesialis penyakit dalam")
        self.assertEqual(label("SP:LAINNYA"), "Spesialis Anak")


class RekapTestBase(SDMTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)
        self.ekstraktor = ekstraktor_teks()

    def segar(self):
        return Kredensial.objects.get(pk=self.kredensial.pk)

    def upload_sip_view(self, berkas=None, **kwargs):
        return self.client.post(
            reverse("documents:upload", args=[self.kredensial.pk, "sip"]), {"sip-berkas": berkas or unggah_sip()}, **kwargs
        )

    def sip(self):
        return Dokumen.objects.get(kredensial=self.kredensial, jenis=JenisDokumen.SIP, is_current=True)

    def baris(self):
        return list(DokterRekapSIP.objects.filter(kredensial=self.kredensial).order_by("pk"))

    def jawaban_tanpa_sertifikat(self):
        return jawaban_manual(**{nama: JawabanSDM.TIDAK for nama, _ in katalog.SERTIFIKASI})


def baris_sip_lama(kredensial, dokumen, halaman, nama, nomor, berakhir, kategori, spesialisasi=""):
    """Baris rekap bersumber SIP seperti hasil baca otomatis SEBELUM OCR SIP ditiadakan (data historis)."""
    return DokterRekapSIP.objects.create(kredensial=kredensial, dokumen=dokumen, halaman=halaman, sumber=SumberRekap.SIP,
                                         nama=nama, nomor_sip=nomor, berlaku_sampai=berakhir, kategori=kategori,
                                         spesialisasi=spesialisasi)


class SipTanpaOcrTests(RekapTestBase):
    """Upload / ganti SIP = lampiran bukti; tidak ada OCR, status baca, jumlah halaman, maupun baris otomatis."""

    def test_upload_sip_gabungan_hanya_lampiran_tanpa_ocr(self):
        response = self.upload_sip_view(follow=True)
        self.assertContains(response, "File SIP berhasil diupload sebagai lampiran bukti.")
        sip = self.sip()
        self.assertEqual(sip.status_proses, "UPLOADED")
        self.assertFalse(HasilEkstraksi.objects.filter(dokumen=sip).exists())
        self.assertEqual(self.baris(), [])
        for teks in ("halaman dibaca", "SIP terbaca", "Lanjutkan membaca", "Baca ulang", "Sedang dibaca", "Selesai dibaca",
                     "Baca SIP", "Jalankan ulang ekstraksi", "Paksa OCR"):
            self.assertNotContains(response, teks)
        self.assertContains(response, "Lampiran bukti")
        self.assertContains(response, reverse("documents:unduh", args=[self.kredensial.pk, sip.pk]))
        # SIP belum menjadi dasar jawaban Ya sampai Rekap SIP Dokter dikonfirmasi.
        self.assertFalse(legalitas.evaluasi_sip(self.segar()).dasar_ya)

    def test_ganti_file_sip_tidak_ocr_dan_data_lama_tetap(self):
        self.upload_sip_view()
        lama = self.sip()
        hasil_lama = HasilEkstraksi.objects.create(dokumen=lama, status="BERHASIL", metode="TEXT_LAYER_PDF",
                                                   parser=rekap.PARSER_HALAMAN, field_terparsing={"total": 1, "halaman": []})
        baris = baris_sip_lama(self.kredensial, lama, 1, "dr. Andi Fiktif", "446/0001/SIP/UJI/2024", date(2029, 6, 30),
                               katalog.DOKTER_UMUM)
        response = self.client.post(reverse("documents:ganti", args=[self.kredensial.pk, lama.pk]),
                                    {f"ganti{lama.pk}-berkas": unggah_sip(HALAMAN_STANDAR[0])}, follow=True)
        self.assertContains(response, "lampiran bukti")
        baru = self.sip()
        self.assertNotEqual(baru.pk, lama.pk)
        self.assertFalse(HasilEkstraksi.objects.filter(dokumen=baru).exists())
        self.assertTrue(HasilEkstraksi.objects.filter(pk=hasil_lama.pk).exists())  # hasil OCR historis tidak dihapus
        self.assertEqual([b.pk for b in self.baris()], [baris.pk])  # baris lama tidak dihapus
        self.assertTrue(Dokumen.objects.filter(pk=lama.pk, is_current=False).exists())  # file lama tetap tersimpan

    def test_baca_sip_dan_proses_ulang_sip_tidak_tersedia(self):
        self.upload_sip_view()
        sip = self.sip()
        self.assertEqual(self.client.post(f"/kredensial/{self.kredensial.pk}/legalitas/dokumen/{sip.pk}/baca-sip/").status_code,
                         404)
        response = self.client.post(reverse("documents:proses", args=[self.kredensial.pk, sip.pk]), follow=True)
        self.assertContains(response, "pembacaan otomatis (OCR) SIP tidak dipakai lagi")
        self.assertFalse(HasilEkstraksi.objects.filter(dokumen=sip).exists())
        with self.assertRaises(dokumen_services.DokumenError):
            dokumen_services.proses_ekstraksi(sip)

    def test_pdf_scan_diterima_sebagai_lampiran(self):
        response = self.upload_sip_view(unggah("scan.pdf", pdf_tanpa_teks(), "application/pdf"), follow=True)
        self.assertContains(response, "lampiran bukti")
        self.assertEqual(self.baris(), [])
        self.assertTrue(self.sip().pk)

    def test_unduh_sip_tetap_tersedia(self):
        self.upload_sip_view()
        response = self.client.get(reverse("documents:unduh", args=[self.kredensial.pk, self.sip().pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        response.close()

    def test_baris_hasil_ocr_lama_tetap_tampil_dengan_sumber_halaman(self):
        self.upload_sip_view()
        baris_sip_lama(self.kredensial, self.sip(), 2, "dr. Budi Contoh, Sp.PD", "446/0002/SIP/UJI/2024",
                       date(2029, 6, 30), katalog.DOKTER_SPESIALIS, "PENYAKIT_DALAM")
        response = self.client.get(reverse("sdm:sdm", args=[self.kredensial.pk]))
        self.assertContains(response, "SIP hal. 2")
        self.assertContains(response, "446/0002/SIP/UJI/2024")
        self.assertNotContains(response, "SIP terbaca")


class KonfirmasiRekapTests(RekapTestBase):
    def setUp(self):
        super().setUp()
        self.upload_sip_view()
        sip = self.sip()
        baris_sip_lama(self.kredensial, sip, 1, "dr. Andi Fiktif", "446/0001/SIP/UJI/2024", date(2029, 6, 30),
                       katalog.DOKTER_UMUM)
        baris_sip_lama(self.kredensial, sip, 2, "dr. Budi Contoh, Sp.PD", "446/0002/SIP/UJI/2024", date(2029, 6, 30),
                       katalog.DOKTER_SPESIALIS, "PENYAKIT_DALAM")
        baris_sip_lama(self.kredensial, sip, 4, "drg. Citra Uji", "446/0003/SIP/UJI/2024", date(2020, 1, 1),
                       katalog.DOKTER_LAINNYA)

    def post_rekap(self, aksi="simpan", **data):
        isian = {}
        for b in self.baris():
            isian.update({f"r{b.pk}-nama": b.nama, f"r{b.pk}-jenis": rekap.nilai_jenis(b),
                          f"r{b.pk}-nomor_sip": b.nomor_sip,
                          f"r{b.pk}-berlaku_sampai": b.berlaku_sampai.isoformat() if b.berlaku_sampai else ""})
        isian.update(data)
        return self.client.post(reverse("sdm:simpan_rekap_sip", args=[self.kredensial.pk]), {"aksi": aksi, **isian})

    def test_konfirmasi_mengisi_jumlah_dokter_dari_rekap(self):
        response = self.post_rekap(
            "konfirmasi",
            **{"baru0-nama": "dr. Dewi Sintetis, Sp.A", "baru0-jenis": "SP:LAINNYA", "baru0-spesialisasi_lainnya": "Anak",
               "baru0-nomor_sip": "446/0901/SIP/UJI", "baru1-nama": "dr. Eka Uji", "baru1-jenis": "DOKTER_UMUM",
               "baru1-nomor_sip": "446/0902/SIP/UJI"},
        )
        self.assertRedirects(response, reverse("sdm:sdm", args=[self.kredensial.pk]) + "#jumlah-dokter",
                             fetch_redirect_response=False)
        aspek = AspekSDM.objects.get(kredensial=self.kredensial)
        self.assertIsNotNone(aspek.rekap_dikonfirmasi_pada)
        self.assertEqual(aspek.jumlah_dokter_umum, 2)
        self.assertEqual(aspek.jumlah_penyakit_dalam, 1)
        self.assertEqual(sum(v for k, v in aspek.jumlah().items() if k != "jumlah_dokter_umum"), 1)
        self.assertEqual(len(self.baris()), 5)
        # SIP berlaku pada rekap terkonfirmasi menjadi dasar jawaban Ya butir 2.
        self.assertTrue(legalitas.evaluasi_sip(self.segar()).dasar_ya)

    def test_nomor_sip_kosong_menolak_konfirmasi(self):
        pertama = self.baris()[0]
        response = self.post_rekap("konfirmasi", **{f"r{pertama.pk}-nomor_sip": ""})
        self.assertIsNone(AspekSDM.objects.get(kredensial=self.kredensial).rekap_dikonfirmasi_pada)
        self.assertIn("Rekap belum dapat dikonfirmasi: 1 baris belum berisi Nomor SIP.",
                      [str(m) for m in response.wsgi_request._messages])
        self.post_rekap("konfirmasi", **{f"r{pertama.pk}-nomor_sip": "446/0903/SIP/UJI"})
        self.assertIsNotNone(AspekSDM.objects.get(kredensial=self.kredensial).rekap_dikonfirmasi_pada)

    def test_masalah_rekap_mensyaratkan_nomor_sip(self):
        baris = [DokterRekapSIP(nama="dr. Uji", kategori=katalog.DOKTER_UMUM, nomor_sip=" "),
                 DokterRekapSIP(nama="dr. Uji Dua", kategori=katalog.DOKTER_UMUM, nomor_sip="446/1/SIP/UJI")]
        self.assertEqual(rekap.masalah_rekap(baris), ["1 baris belum berisi Nomor SIP."])
        baris[0].nomor_sip = "446/2/SIP/UJI"
        self.assertEqual(rekap.masalah_rekap(baris), [])

    def test_jenis_belum_dipilih_menolak_konfirmasi_dan_edit_mereset(self):
        pertama = self.baris()[0]
        self.post_rekap("konfirmasi", **{f"r{pertama.pk}-jenis": ""})
        self.assertIsNone(AspekSDM.objects.get(kredensial=self.kredensial).rekap_dikonfirmasi_pada)
        self.post_rekap("konfirmasi", **{f"r{pertama.pk}-jenis": "DOKTER_UMUM"})
        self.assertIsNotNone(AspekSDM.objects.get(kredensial=self.kredensial).rekap_dikonfirmasi_pada)
        self.post_rekap("simpan", **{f"r{pertama.pk}-hapus": "on"})
        self.assertIsNone(AspekSDM.objects.get(kredensial=self.kredensial).rekap_dikonfirmasi_pada)
        self.assertEqual(len(self.baris()), 2)

    def test_simpan_lanjut_sdm_mewajibkan_rekap_dikonfirmasi(self):
        jumlah = {nama: 1 for nama in katalog.FIELD_JUMLAH}
        errors = services.validasi_jawaban(self.jawaban_tanpa_sertifikat(), self.segar(), lengkap=True, jumlah=jumlah)
        self.assertIn(services.PESAN_REKAP_BELUM_DIKONFIRMASI, errors["__all__"])
        rekap.konfirmasi(self.segar(), oleh=self.admin)
        errors = services.validasi_jawaban(self.jawaban_tanpa_sertifikat(), self.segar(), lengkap=True, jumlah=jumlah)
        self.assertEqual(errors, {})

    def test_lampiran_pdf_memuat_tabel_rekap(self):
        from pypdf import PdfReader

        from apps.export_pdf.lampiran import rekap_tabel

        item = rekap_tabel(self.segar())
        teks = PdfReader(io.BytesIO(item.dokumen.data)).pages[0].extract_text()
        self.assertIn("REKAP SIP DOKTER", teks)
        self.assertIn("446/0002/SIP/UJI/2024", teks)
        self.assertIn("Spesialis penyakit dalam", teks)


class BuktiJawabanYaTests(RekapTestBase):
    def test_sertifikasi_ya_wajib_file_sertifikat(self):
        rekap.konfirmasi(self.segar(), oleh=self.admin) if self.baris() else None
        jawaban = jawaban_manual(**{nama: JawabanSDM.TIDAK for nama, _ in katalog.SERTIFIKASI})
        jawaban["sertifikasi_acls"] = JawabanSDM.YA
        errors = services.validasi_jawaban(jawaban, self.segar(), lengkap=True, jumlah={n: 1 for n in katalog.FIELD_JUMLAH})
        self.assertEqual(errors["sertifikasi_acls"], [services.PESAN_BUKTI_SERTIFIKASI])
        response = self.client.post(reverse("documents:upload_bukti", args=[self.kredensial.pk, "acls"]),
                                    {"berkas": unggah_pdf("acls.pdf")})
        self.assertRedirects(response, reverse("sdm:sdm", args=[self.kredensial.pk]) + "#bukti-acls",
                             fetch_redirect_response=False)
        errors = services.validasi_jawaban(jawaban, self.segar(), lengkap=True, jumlah={n: 1 for n in katalog.FIELD_JUMLAH})
        self.assertNotIn("sertifikasi_acls", errors)

    def test_npwp_dan_bpjs_ya_wajib_file_tanpa_ocr(self):
        jawaban = {nama: JawabanLegalitas.TIDAK for nama in ITEM_LEGALITAS}
        jawaban.update(npwp=JawabanLegalitas.YA, peserta_bpjs_ketenagakerjaan=JawabanLegalitas.YA)
        errors = legalitas.validasi_jawaban(jawaban, self.segar(), lengkap=True)
        self.assertIn("npwp", errors)
        self.assertIn("peserta_bpjs_ketenagakerjaan", errors)
        for slug in ("npwp", "bpjs-ketenagakerjaan"):
            self.client.post(reverse("documents:upload_bukti", args=[self.kredensial.pk, slug]),
                             {"berkas": unggah_pdf(f"{slug}.pdf")})
        self.assertEqual(legalitas.validasi_jawaban(jawaban, self.segar(), lengkap=True), {})
        bukti = Dokumen.objects.filter(kredensial=self.kredensial, jenis__in=[JenisDokumen.NPWP, JenisDokumen.BPJS_KETENAGAKERJAAN])
        self.assertEqual(bukti.count(), 2)
        self.assertFalse(HasilEkstraksi.objects.filter(dokumen__in=bukti).exists())  # tanpa OCR

    def test_upload_bukti_ulang_menggantikan_file_lama(self):
        url = reverse("documents:upload_bukti", args=[self.kredensial.pk, "hiperkes"])
        self.client.post(url, {"berkas": unggah_pdf("a.pdf")})
        self.client.post(url, {"berkas": unggah_pdf("b.pdf")})
        current = Dokumen.objects.filter(kredensial=self.kredensial, jenis=JenisDokumen.SERTIFIKAT_HIPERKES, is_current=True)
        self.assertEqual([d.nama_file_asli for d in current], ["b.pdf"])


class SimpanSatuTombolTests(RekapTestBase):
    def test_identitas_belum_lengkap_tersimpan_sebagai_draft(self):
        url = reverse("kredensial:identitas", args=[self.kredensial.pk])
        response = self.client.post(url, {"aksi": "simpan", "plkk-alamat": "Jl. Draft Fiktif"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "tersimpan, tetapi belum lengkap")
        self.assertEqual(self.segar().identitas_plkk.alamat, "Jl. Draft Fiktif")

    def test_identitas_lengkap_langsung_lanjut(self):
        url = reverse("kredensial:identitas", args=[self.kredensial.pk])
        response = self.client.post(url, {"aksi": "simpan", **IDENTITAS_LENGKAP})
        self.assertRedirects(response, reverse("kredensial:legalitas", args=[self.kredensial.pk]), fetch_redirect_response=False)

    def test_halaman_hanya_satu_tombol_simpan_tanpa_teks_pelengkap(self):
        for nama in ("kredensial:identitas", "kredensial:legalitas", "sdm:sdm", "sarpras:sarpras", "aspek_lainnya:aspek_lainnya"):
            response = self.client.get(reverse(nama, args=[self.kredensial.pk]))
            self.assertContains(response, 'value="simpan" class="btn btn--primary">Simpan</button>', msg_prefix=nama)
            if nama == "kredensial:legalitas":
                self.assertContains(response, 'value="simpan_draft"', msg_prefix=nama)
            else:
                self.assertNotContains(response, "Simpan Draft", msg_prefix=nama)
            self.assertNotContains(response, "formulir resmi)", msg_prefix=nama)

    def test_simpan_otomatis_tidak_menambah_pesan(self):
        url = reverse("kredensial:legalitas", args=[self.kredensial.pk])
        self.client.post(url, {"aksi": "simpan_draft", "otomatis": "1", "legalitas-npwp": "TIDAK"})
        response = self.client.get(url)
        self.assertNotContains(response, "Draft legalitas berhasil disimpan.")
        self.assertEqual(self.segar().aspek_legalitas.npwp, JawabanLegalitas.TIDAK)
