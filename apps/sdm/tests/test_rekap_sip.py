"""Revisi mentor (November 2026): SIP gabungan -> Rekap SIP Dokter -> jumlah dokter, bukti jawaban Ya, satu tombol Simpan.

Semua data fiktif: PDF sintetis ber-text layer (satu SIP per halaman), file Excel dibuat openpyxl di memori, storage
temporary, tanpa OCR engine nyata (halaman tanpa text layer memakai OcrDinonaktifkan).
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
from apps.ocr.pipeline import EkstraktorLokal, HasilHalaman, HasilPerHalaman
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


def excel(*baris, judul=("No", "Nama Dokter", "Nomor SIP", "Berlaku Sampai", "Spesialisasi")):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["REKAP SIP DOKTER RS ALFA (FIKTIF)"])
    ws.append(list(judul))
    for i, b in enumerate(baris, start=1):
        ws.append([i, *b])
    buffer = io.BytesIO()
    wb.save(buffer)
    return unggah("rekap.xlsx", buffer.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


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


class BacaSipTests(RekapTestBase):
    def test_upload_sip_gabungan_membuat_satu_baris_per_halaman_bernama(self):
        response = self.upload_sip_view(follow=True)
        self.assertContains(response, "4 dari 4 halaman dibaca, 3 SIP terbaca.")
        baris = self.baris()
        self.assertEqual([b.halaman for b in baris], [1, 2, 4])
        self.assertEqual([b.sumber for b in baris], [SumberRekap.SIP] * 3)
        self.assertEqual(baris[0].nama, "dr. Andi Fiktif")
        self.assertEqual(baris[0].nomor_sip, "446/0001/SIP/UJI/2024")
        self.assertEqual(baris[0].berlaku_sampai, date(2029, 6, 30))
        self.assertEqual(baris[0].kategori, katalog.DOKTER_UMUM)
        self.assertEqual((baris[1].kategori, baris[1].spesialisasi), (katalog.DOKTER_SPESIALIS, "PENYAKIT_DALAM"))
        self.assertEqual(baris[2].kategori, katalog.DOKTER_LAINNYA)
        info = rekap.info_baca(self.sip())
        self.assertEqual((info["total"], info["dibaca"], info["terbaca"], info["halaman_gagal"]), (4, 4, 3, [3]))
        self.assertTrue(HasilEkstraksi.objects.filter(dokumen=self.sip(), parser=rekap.PARSER_HALAMAN).exists())
        # Hasil baca belum terkonfirmasi: SIP belum menjadi dasar jawaban Ya.
        self.assertFalse(legalitas.evaluasi_sip(self.segar()).dasar_ya)

    def test_baca_bertahap_melanjutkan_tanpa_menggandakan(self):
        self.ekstraktor = EkstraktorSatuHalaman(engine_ocr=OcrDinonaktifkan())
        response = self.upload_sip_view()
        self.assertIn(f"?baca={self.sip().pk}", response["Location"])
        self.assertEqual(rekap.info_baca(self.sip())["sisa"], 3)
        url = reverse("documents:baca_sip", args=[self.kredensial.pk, self.sip().pk])
        for _ in range(3):
            self.client.post(url)
        info = rekap.info_baca(Dokumen.objects.prefetch_related("hasil_ekstraksi").get(pk=self.sip().pk))
        self.assertTrue(info["selesai"])
        self.assertEqual(len(self.baris()), 3)
        response = self.client.post(url)  # tidak ada halaman tersisa: berhenti tanpa baris baru
        self.assertNotIn("?baca=", response["Location"])
        self.assertEqual(len(self.baris()), 3)

    def test_ganti_file_sip_menghapus_baris_file_lama(self):
        self.upload_sip_view()
        lama = self.sip()
        self.client.post(reverse("documents:ganti", args=[self.kredensial.pk, lama.pk]),
                         {f"ganti{lama.pk}-berkas": unggah_sip(HALAMAN_STANDAR[0])})
        self.assertEqual([b.dokumen_id for b in self.baris()], [self.sip().pk])

    def test_ocr_tidak_tersedia_tidak_menghapus_dokumen(self):
        response = self.upload_sip_view(unggah("scan.pdf", pdf_tanpa_teks(), "application/pdf"), follow=True)
        self.assertContains(response, "0 SIP terbaca")
        self.assertEqual(self.baris(), [])
        self.assertTrue(self.sip().pk)


class KonfirmasiRekapTests(RekapTestBase):
    def setUp(self):
        super().setUp()
        self.upload_sip_view()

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

    def test_impor_excel_menggantikan_seluruh_baris(self):
        berkas = excel(
            ("dr. Fajar Fiktif, Sp.M", "446/0101/SIP/UJI", date(2030, 1, 31), "Spesialis Mata"),
            ("Gita Contoh", "446/0102/SIP/UJI", "31-12-2029", "Spesialis Penyakit Dalam"),
            ("dr. Hadi Uji", 4460103, None, "Dokter Umum"),
        )
        response = self.client.post(reverse("sdm:upload_rekap_sip", args=[self.kredensial.pk]), {"rekap-berkas": berkas},
                                    follow=True)
        self.assertContains(response, "3 dokter mengisi tabel rekap")
        baris = self.baris()
        self.assertEqual([b.sumber for b in baris], [SumberRekap.EXCEL] * 3)
        self.assertEqual((baris[0].spesialisasi, baris[0].berlaku_sampai), ("MATA", date(2030, 1, 31)))
        self.assertEqual((baris[1].spesialisasi, baris[1].berlaku_sampai), ("PENYAKIT_DALAM", date(2029, 12, 31)))
        self.assertEqual((baris[2].kategori, baris[2].nomor_sip), (katalog.DOKTER_UMUM, "4460103"))

    def test_excel_tanpa_kolom_nama_ditolak_tanpa_menyimpan(self):
        berkas = excel(("x", "y"), judul=("No", "Keterangan"))
        response = self.client.post(reverse("sdm:upload_rekap_sip", args=[self.kredensial.pk]), {"rekap-berkas": berkas},
                                    follow=True)
        self.assertContains(response, "Kolom &quot;Nama&quot; tidak ditemukan")
        self.assertFalse(Dokumen.objects.filter(kredensial=self.kredensial, jenis=JenisDokumen.REKAP_SIP_DOKTER).exists())
        self.assertEqual(len(self.baris()), 3)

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
            self.assertNotContains(response, "Simpan Draft", msg_prefix=nama)
            self.assertNotContains(response, "formulir resmi)", msg_prefix=nama)

    def test_simpan_otomatis_tidak_menambah_pesan(self):
        url = reverse("kredensial:legalitas", args=[self.kredensial.pk])
        self.client.post(url, {"aksi": "simpan_draft", "otomatis": "1", "legalitas-npwp": "TIDAK"})
        response = self.client.get(url)
        self.assertNotContains(response, "Draft legalitas berhasil disimpan.")
        self.assertEqual(self.segar().aspek_legalitas.npwp, JawabanLegalitas.TIDAK)
